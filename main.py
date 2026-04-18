"""figma-history: generate an HTML report of a Figma file's version history."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    TextColumn,
    TimeElapsedColumn,
)
from rich.status import Status

from figma_client import (
    FigmaAPIError,
    FigmaClient,
    parse_file_key,
    parse_node_id,
)
from node_diff import NodeDiff, diff_nodes
from report_generator import build_report_data, render_html, _parse_iso


def _parse_from_date(raw: str) -> datetime:
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"--from must be YYYY-MM-DD (got {raw!r})"
        ) from exc
    return dt.replace(tzinfo=timezone.utc)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="figma-history",
        description=(
            "Extract the full version history of a Figma file and generate "
            "a clean HTML report."
        ),
    )
    parser.add_argument(
        "file",
        help=(
            "Figma file URL (e.g. https://www.figma.com/design/KEY/name) "
            "or raw file key."
        ),
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        type=_parse_from_date,
        default=None,
        help=(
            "Only include versions created on or after this date "
            "(YYYY-MM-DD, UTC)."
        ),
    )
    parser.add_argument(
        "--output",
        default="figma_report.html",
        help=(
            "Output HTML path. Bare filenames are written under .reports/ "
            "(default: .reports/figma_report.html)."
        ),
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        nargs="?",
        const="__derive__",
        default=None,
        help=(
            "Also dump the raw version data as JSON. Optionally pass a "
            "filename; otherwise defaults to <output>.json."
        ),
    )
    parser.add_argument(
        "--node-id",
        dest="node_id",
        default=None,
        help=(
            "Limit the report to versions where a specific node changed. "
            "Accepts a Figma URL with `node-id=` or a bare id "
            "(e.g. 1421-44198). Adds one API call per version — slower."
        ),
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help=(
            "(Requires --node-id.) For each kept version, diff the "
            "node's subtree against the previous kept version and "
            "include added/removed/modified nodes in the report. "
            "No additional API calls beyond --node-id."
        ),
    )
    return parser


def _load_token(console: Console) -> str | None:
    load_dotenv()
    token = os.environ.get("FIGMA_ACCESS_TOKEN", "").strip()
    if token:
        return token
    console.print(
        "[red]Error:[/red] FIGMA_ACCESS_TOKEN is not set.\n\n"
        "Create a [bold].env[/bold] file in the project root with:\n"
        "    FIGMA_ACCESS_TOKEN=your_personal_access_token\n\n"
        "You can generate a token at "
        "https://www.figma.com/settings ([bold]Personal access tokens[/bold])."
    )
    return None


REPORTS_DIR = Path(".reports")
CACHE_DIR = REPORTS_DIR / ".cache"


def _hash_node(node: dict[str, Any] | None) -> str:
    if node is None:
        return "ABSENT"
    payload = json.dumps(node, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cache_path(file_key: str, node_id: str) -> Path:
    safe_node = re.sub(r"[^A-Za-z0-9_-]", "_", node_id)
    return CACHE_DIR / f"{file_key}_{safe_node}.json"


def _load_node_cache(file_key: str, node_id: str) -> dict[str, str]:
    path = _cache_path(file_key, node_id)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save_node_cache(
    file_key: str, node_id: str, cache: dict[str, str]
) -> None:
    path = _cache_path(file_key, node_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(cache, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _doc_cache_dir(file_key: str, node_id: str) -> Path:
    safe_node = re.sub(r"[^A-Za-z0-9_-]", "_", node_id)
    return CACHE_DIR / f"{file_key}_{safe_node}_docs"


def _load_doc(
    cache_dir: Path, vid: str
) -> tuple[bool, dict[str, Any] | None]:
    """Return (cache_hit, doc). doc may be None even on a hit."""
    path = cache_dir / f"{vid}.json"
    if not path.exists():
        return False, None
    try:
        return True, json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False, None


def _save_doc(
    cache_dir: Path, vid: str, doc: dict[str, Any] | None
) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{vid}.json"
    path.write_text(
        json.dumps(doc, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )


def _filter_versions_by_node(
    client: FigmaClient,
    file_key: str,
    node_id: str,
    versions_newest_first: list[dict[str, Any]],
    console: Console,
    *,
    compute_details: bool = False,
) -> list[dict[str, Any]]:
    """Keep versions where the node's content differs from the prior one.

    The oldest version in the input is always included as a baseline
    (we can't know its pre-window state). Uses a persisted hash cache
    keyed by version id so reruns skip the per-version API call.

    When ``compute_details`` is True, the full node document for each
    version is also cached, and each kept version gets a ``_diff``
    attached (a NodeDiff vs. the previous kept version, or None for
    the baseline).
    """
    if not versions_newest_first:
        return []
    oldest_first = list(reversed(versions_newest_first))
    hash_cache = _load_node_cache(file_key, node_id)
    doc_dir = (
        _doc_cache_dir(file_key, node_id) if compute_details else None
    )

    kept: list[dict[str, Any]] = []
    prev_hash: str | None = None
    prev_kept_doc: dict[str, Any] | None = None

    progress = Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TextColumn("•"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    )
    description = (
        f"Comparing node [bold]{node_id}[/bold]"
        + (" (with details)" if compute_details else "")
        + " across versions"
    )
    with progress:
        task = progress.add_task(
            description, total=len(oldest_first)
        )
        for version in oldest_first:
            vid = version["id"]

            node_doc: dict[str, Any] | None = None
            need_doc = compute_details
            doc_hit = False
            if need_doc and doc_dir is not None:
                doc_hit, node_doc = _load_doc(doc_dir, vid)

            if need_doc and not doc_hit:
                node_doc = client.fetch_node_at_version(
                    file_key, node_id, vid
                )
                if doc_dir is not None:
                    _save_doc(doc_dir, vid, node_doc)

            node_hash = hash_cache.get(vid)
            if node_hash is None:
                if node_doc is None and not need_doc:
                    node_doc = client.fetch_node_at_version(
                        file_key, node_id, vid
                    )
                node_hash = _hash_node(node_doc)
                hash_cache[vid] = node_hash

            if node_hash != prev_hash:
                if compute_details:
                    version["_diff"] = (
                        diff_nodes(prev_kept_doc, node_doc)
                        if prev_kept_doc is not None
                        else None
                    )
                    prev_kept_doc = node_doc
                kept.append(version)
                prev_hash = node_hash
            progress.advance(task)

    _save_node_cache(file_key, node_id, hash_cache)
    return list(reversed(kept))


def _resolve_output_path(raw: str) -> Path:
    """Bare filenames go under .reports/; explicit paths are respected."""
    if "/" in raw or "\\" in raw or Path(raw).is_absolute():
        return Path(raw)
    return REPORTS_DIR / raw


def _derive_json_path(html_output: Path, json_arg: str) -> Path:
    if json_arg == "__derive__":
        return html_output.with_suffix(".json")
    return _resolve_output_path(json_arg)


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    console = Console()

    token = _load_token(console)
    if token is None:
        return 1

    try:
        file_key = parse_file_key(args.file)
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        return 1

    node_id: str | None = None
    if args.node_id:
        try:
            node_id = parse_node_id(args.node_id)
        except ValueError as exc:
            console.print(f"[red]Error:[/red] {exc}")
            return 1

    if args.details and not node_id:
        console.print(
            "[red]Error:[/red] --details requires --node-id."
        )
        return 1

    client = FigmaClient(token=token)
    from_date: datetime | None = args.from_date

    all_versions: list[dict[str, Any]] = []

    with Status(
        f"Fetching versions for [bold]{file_key}[/bold]…",
        console=console,
        spinner="dots",
    ) as status:
        def on_page(page_num: int, total: int) -> None:
            status.update(
                f"Fetched page {page_num} — {total} versions so far "
                f"(file key: [bold]{file_key}[/bold])"
            )

        try:
            for version in client.iter_versions(
                file_key, from_date=from_date, on_page=on_page
            ):
                all_versions.append(version)
        except FigmaAPIError as exc:
            status.stop()
            console.print(f"[red]Figma API error:[/red] {exc}")
            return 1
        except Exception as exc:  # network errors, etc.
            status.stop()
            console.print(f"[red]Error while fetching versions:[/red] {exc}")
            return 1

        status.update("Fetching file metadata…")
        try:
            metadata = client.fetch_metadata(file_key)
        except FigmaAPIError as exc:
            status.stop()
            console.print(
                f"[yellow]Warning:[/yellow] could not fetch metadata ({exc}). "
                "Using fallback file name."
            )
            metadata = {}

    file_name = metadata.get("name") or "Untitled Figma file"
    last_modified_raw = (
        metadata.get("last_touched_at") or metadata.get("lastModified")
    )
    last_modified = (
        _parse_iso(last_modified_raw) if last_modified_raw else None
    )

    if not all_versions:
        console.print(
            "[yellow]No versions returned for this file"
            + (" within the given date range." if from_date else ".")
            + "[/yellow]"
        )

    pre_filter_total = len(all_versions)
    if node_id and all_versions:
        console.print(
            f"Comparing node [bold]{node_id}[/bold] across "
            f"{pre_filter_total} versions — "
            "one API call per uncached version."
        )
        try:
            all_versions = _filter_versions_by_node(
                client,
                file_key,
                node_id,
                all_versions,
                console,
                compute_details=args.details,
            )
        except FigmaAPIError as exc:
            console.print(f"[red]Figma API error:[/red] {exc}")
            return 1
        console.print(
            f"Kept [bold]{len(all_versions)}[/bold] of "
            f"{pre_filter_total} versions where the node changed."
        )

    report_data = build_report_data(
        file_key=file_key,
        file_name=file_name,
        versions=all_versions,
        from_filter=from_date,
        last_modified=last_modified,
        node_id=node_id,
        show_details=args.details,
    )
    html = render_html(report_data)

    output_path = _resolve_output_path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")

    json_path: Path | None = None
    if args.json_output is not None:
        json_path = _derive_json_path(output_path, args.json_output)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(all_versions, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    total = len(all_versions)
    console.print()
    console.print(
        f"[green]✓[/green] Total versions: [bold]{total}[/bold]"
    )
    console.print(f"  Date range: {report_data.date_range}")
    if from_date:
        console.print(f"  Filter: from {from_date.strftime('%Y-%m-%d')}")
    if node_id:
        console.print(f"  Node:   {node_id}")
    console.print(f"  Report: [bold]{output_path.resolve()}[/bold]")
    if json_path is not None:
        console.print(f"  JSON:   [bold]{json_path.resolve()}[/bold]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
