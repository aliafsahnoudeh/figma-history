"""Figma REST API client for fetching file versions and metadata."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterator
from urllib.parse import urlencode

import requests

API_BASE = "https://api.figma.com/v1"
FILE_KEY_PATTERN = re.compile(
    r"(?:figma\.com/(?:file|design|proto)/)([A-Za-z0-9]+)"
)
NODE_ID_URL_PATTERN = re.compile(r"node-id=([0-9]+[-:][0-9]+)")
NODE_ID_BARE_PATTERN = re.compile(r"^\d+[-:]\d+$")


class FigmaAPIError(Exception):
    """Raised when the Figma API returns an unrecoverable error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def parse_node_id(url_or_id: str) -> str:
    """Extract a node id from a Figma URL or bare id.

    Figma URLs use `node-id=1421-44198`; the REST API expects `1421:44198`.
    Accepts either separator and returns the API form.
    """
    raw = url_or_id.strip()
    match = NODE_ID_URL_PATTERN.search(raw)
    if match:
        raw = match.group(1)
    if not NODE_ID_BARE_PATTERN.match(raw):
        raise ValueError(
            f"Could not parse a Figma node id from: {url_or_id!r}. "
            "Expected a Figma URL with `node-id=` or a bare id like "
            "`1421-44198` / `1421:44198`."
        )
    return raw.replace("-", ":")


def parse_file_key(url_or_key: str) -> str:
    """Extract the file key from a Figma URL or return the key directly."""
    url_or_key = url_or_key.strip()
    match = FILE_KEY_PATTERN.search(url_or_key)
    if match:
        return match.group(1)
    if re.fullmatch(r"[A-Za-z0-9]+", url_or_key):
        return url_or_key
    raise ValueError(
        f"Could not parse a Figma file key from: {url_or_key!r}. "
        "Provide a Figma URL (e.g. https://www.figma.com/design/XXXX/...) "
        "or a raw file key."
    )


def _parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp to an aware UTC datetime."""
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc)


class FigmaClient:
    """Figma REST API wrapper with retry and pagination support."""

    def __init__(
        self,
        token: str,
        max_retries: int = 3,
        timeout: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        if not token:
            raise ValueError("Figma access token is required.")
        self._token = token
        self._max_retries = max_retries
        self._timeout = timeout
        self._session = session or requests.Session()
        self._session.headers.update({"X-FIGMA-TOKEN": token})

    def _request(self, url: str) -> dict[str, Any]:
        backoff = 2.0
        for attempt in range(self._max_retries + 1):
            response = self._session.get(url, timeout=self._timeout)
            if response.status_code == 429:
                if attempt >= self._max_retries:
                    raise FigmaAPIError(
                        "Rate limited by Figma API after retries (HTTP 429).",
                        status_code=429,
                    )
                retry_after = response.headers.get("Retry-After")
                wait = float(retry_after) if retry_after else backoff
                time.sleep(wait)
                backoff *= 2
                continue
            if response.status_code == 403:
                raise FigmaAPIError(
                    "Figma API returned 403: access token is invalid "
                    "or lacks permission to read this file.",
                    status_code=403,
                )
            if response.status_code == 404:
                raise FigmaAPIError(
                    "Figma API returned 404: the file key does not exist "
                    "or is not accessible to this token.",
                    status_code=404,
                )
            if response.status_code >= 500:
                if attempt >= self._max_retries:
                    code = response.status_code
                    raise FigmaAPIError(
                        f"Figma API server error (HTTP {code}).",
                        status_code=code,
                    )
                time.sleep(backoff)
                backoff *= 2
                continue
            if not response.ok:
                body = response.text[:200]
                raise FigmaAPIError(
                    f"Figma API returned HTTP {response.status_code}: "
                    f"{body}",
                    status_code=response.status_code,
                )
            return response.json()
        raise FigmaAPIError("Exhausted retries without a successful response.")

    def fetch_node_at_version(
        self,
        file_key: str,
        node_id: str,
        version_id: str,
        depth: int | None = None,
    ) -> dict[str, Any] | None:
        """Return a node's `document` at a specific file version.

        Returns None if the node does not exist at that version.
        """
        params: dict[str, str] = {"ids": node_id, "version": version_id}
        if depth is not None:
            params["depth"] = str(depth)
        url = f"{API_BASE}/files/{file_key}/nodes?{urlencode(params)}"
        data = self._request(url)
        node = (data.get("nodes") or {}).get(node_id)
        if node is None:
            return None
        return node.get("document")

    def fetch_metadata(self, file_key: str) -> dict[str, Any]:
        """Fetch file metadata (name, last modified, etc.)."""
        data = self._request(f"{API_BASE}/files/{file_key}/metadata")
        return data.get("file", data)

    def iter_versions(
        self,
        file_key: str,
        from_date: datetime | None = None,
        on_page: Callable[[int, int], None] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield versions one at a time, handling pagination.

        If `from_date` is provided, stops paginating once a version older than
        that date is seen (versions are returned newest-first by Figma).
        """
        url: str | None = f"{API_BASE}/files/{file_key}/versions"
        page_num = 0
        total = 0
        while url:
            data = self._request(url)
            page_num += 1
            versions: list[dict[str, Any]] = data.get("versions", [])
            stop_pagination = False
            for version in versions:
                created_at = _parse_iso(version["created_at"])
                if from_date is not None and created_at < from_date:
                    stop_pagination = True
                    continue
                total += 1
                yield version
            if on_page is not None:
                on_page(page_num, total)
            if stop_pagination:
                break
            pagination = data.get("pagination") or {}
            url = pagination.get("next_page")
