# figma-history

Export a Figma file's full version history as a self-contained HTML report
— including per-node change tracking for a specific page, frame, or
section.

Figma shows version history in the UI but offers no built-in way to export
or filter it. This CLI fetches the history via Figma's REST API, optionally
narrows it to a single node, and produces a clean, shareable report.

![Report overview — header with filters, summary stats, contributors, and weekly timeline](docs/01.png)

*Header, summary stats, contributors, and a weekly timeline of version
activity.*

![Per-version change list with added / removed / modified counts](docs/02.png)

*With `--details`, each version row expands into a breakdown of
added / removed / modified nodes.*

## Features

- Full version history with contributors, labels, and descriptions
- Optional date-range filter (`--from YYYY-MM-DD`)
- Optional per-node filtering (`--node-id`) — only keeps versions where a
  specific page/frame/section actually changed
- Optional per-version change details (`--details`) — added / removed /
  modified nodes with old → new values on tracked fields
- Summary stats (contributors, avg. interval, most active day/hour)
- Inline SVG timeline chart, weekly or monthly granularity
- Self-contained HTML output — CSS inlined, no external dependencies
- Persistent on-disk cache, so reruns skip already-fetched versions
- Graceful handling of rate limits (429, exponential backoff with
  `Retry-After`), missing tokens, and inaccessible files

## Requirements

- Python **3.13+**
- [uv](https://docs.astral.sh/uv/) for dependency management and execution
- A Figma **personal access token** with read access to the target file
  (generate at <https://www.figma.com/settings> → **Personal access tokens**)

## Quickstart

```bash
# 1. Clone and install
git clone https://github.com/YOUR_USER/figma-history.git
cd figma-history
uv sync

# 2. Add your token
cp .env.example .env
# then edit .env and set FIGMA_ACCESS_TOKEN=<your_token>

# 3. Run it against a Figma file URL
uv run python main.py \
  "https://www.figma.com/design/4l0HUmKkks6EPqZ8yekT2J/My-Design-File"
```

The report is written to [.reports/figma_report.html](.reports/) (gitignored
by default). Open it in any browser.

### Finding the file key and node id

- **File key** — the alphanumeric segment in a Figma URL after
  `/design/` or `/file/`. You can also paste the full URL; the CLI parses
  the key automatically.
- **Node id** — when you select a frame or page in Figma, the URL updates
  with `?node-id=1421-44198`. Pass that value (either `1421-44198` or
  `1421:44198`) to `--node-id`, or hand the full URL to `--node-id`.

## Usage

```bash
# Full history from a Figma URL
uv run python main.py \
  "https://www.figma.com/design/4l0HUmKkks6EPqZ8yekT2J/My-Design-File"

# Only versions created on or after a given UTC date
uv run python main.py \
  "https://www.figma.com/design/4l0HUmKkks6EPqZ8yekT2J/My-Design-File" \
  --from 2025-01-01

# Raw file key + custom output filename (bare names go under .reports/)
uv run python main.py 4l0HUmKkks6EPqZ8yekT2J \
  --from 2025-06-01 --output my_report.html

# Also dump the raw version data as JSON
uv run python main.py 4l0HUmKkks6EPqZ8yekT2J --json

# Filter to a specific page/section + show what changed per version
uv run python main.py 4l0HUmKkks6EPqZ8yekT2J \
  --from 2025-01-01 --node-id 1421-44198 --details
```

## CLI options

| Option        | Description                                                                   |
|---------------|-------------------------------------------------------------------------------|
| `file`        | Figma URL (`…/design/KEY/…`, `…/file/KEY/…`) or raw file key. **Required.**   |
| `--from`      | Filter to versions created on or after `YYYY-MM-DD` (UTC).                    |
| `--output`    | Output HTML path (default: `.reports/figma_report.html`).                     |
| `--json`      | Also dump the raw version data as JSON. Optionally takes a path.              |
| `--node-id`   | Only include versions where a specific node changed. Slower — see below.     |
| `--details`   | (Needs `--node-id`.) Attach a per-version change list to the report.          |

Generated reports go under `.reports/` by default (gitignored). The
directory is created automatically. Pass an explicit path (containing a
directory separator or an absolute path) to `--output` / `--json` to write
elsewhere.

## Filtering to a specific page or section (`--node-id`)

Figma's version-history API is **file-level** — each version is a full
snapshot of the file, with no native per-page or per-node history. The
`--node-id` workflow works around this by fetching the node's state at
every version via `GET /v1/files/:key/nodes?ids=<id>&version=<vid>`,
hashing its content, and keeping only versions where the hash differs
from the prior version (plus the oldest version in the window as a
baseline).

This adds one API call per version, so long histories take longer and
are more exposed to rate limits. Hash results are cached under
`.reports/.cache/<file_key>_<node_id>.json`, so reruns only fetch
versions that haven't been seen yet.

`--node-id` accepts either a bare id (dash or colon form) or a full
Figma URL with `node-id=...`:

```bash
uv run python main.py KEY --node-id 1421-44198
uv run python main.py KEY --node-id 1421:44198
uv run python main.py KEY \
  --node-id "https://www.figma.com/design/KEY/name?node-id=1421-44198"
```

### `--details` — per-version change list

Figma's API doesn't offer a diff endpoint, but because the `--node-id`
path already downloads the full node subtree at each version, consecutive
kept versions can be compared locally at no extra API cost. Pass
`--details` (requires `--node-id`) to attach a collapsible change list
to each kept version:

- **Added** — nodes that didn't exist in the previous kept version.
- **Removed** — nodes present before, gone now.
- **Modified** — surviving nodes with changes on tracked fields
  (name, visibility, bounding box, layout props, fills/strokes/effects,
  corner radius, text characters + style, component id / properties,
  bound variables, …).

Full node documents are cached under
`.reports/.cache/<file_key>_<node_id>_docs/<version_id>.json`, so reruns
don't re-fetch. The baseline (oldest version in the window) is flagged
explicitly, since it has no prior version to compare against.

## What's in the report

- **Header** — file name, link back to Figma, total versions, date range,
  last modified, and any active filters shown as pills.
- **Summary stats** — total versions, unique contributors, average
  interval between versions, most active day of the week, most active
  hour of the day (UTC).
- **Contributors** — every user who saved a named version, with counts.
- **Timeline** — inline SVG bar chart of versions per week (or per month
  when history spans more than six months).
- **Version table** — every version with date/time, user, label,
  description, delta from previous — plus an expandable change list when
  `--details` is active.

All timestamps are displayed in UTC.

## How it works

1. Parses a file key (and optional node id) from the input URL.
2. Calls `GET /v1/files/:key/versions`, paginating until exhausted — or
   until a version older than `--from` is seen.
3. Calls `GET /v1/files/:key/metadata` for the file name and last-modified
   timestamp.
4. (With `--node-id`) For each version, calls
   `GET /v1/files/:key/nodes?ids=<id>&version=<vid>`, hashes the node's
   `document` field, and drops versions whose hash is unchanged.
5. (With `--details`) Diffs consecutive kept versions' documents,
   producing structured add/remove/modify lists.
6. Renders everything into a Jinja2 HTML template with inline CSS.

## Project structure

```
figma-history/
├── .env.example         # Template for FIGMA_ACCESS_TOKEN
├── .gitignore
├── LICENSE              # MIT
├── pyproject.toml       # Project metadata + dependencies
├── uv.lock
├── main.py              # CLI entry point (argparse + runtime)
├── figma_client.py      # REST API client (pagination, retries, parsing)
├── node_diff.py         # Node-subtree diff (used by --details)
├── report_generator.py  # HTML rendering via Jinja2 template
└── docs/                # Screenshots and other README assets
```

## Error handling

- Missing `.env` or `FIGMA_ACCESS_TOKEN` — clear setup message with a link
  to where to generate a token.
- `403` — token invalid or lacks permission for the file.
- `404` — file key does not exist or is not accessible to the token.
- `429` — waits and retries with exponential backoff (max 3 retries),
  honoring `Retry-After` when present.
- Invalid `--node-id` or `--from` — parse-time error with actionable
  detail.

## Limitations

- Version history is only as deep as Figma exposes via its REST API.
  Autosave / unnamed versions are included if the API returns them;
  behavior may differ across Figma plans.
- `--node-id` uses one API call per version, which can be slow and
  rate-limited for files with hundreds of versions.
- `--details` tracks a curated list of node fields — a version whose
  hash differs but whose tracked fields didn't change will show as
  "No tracked-field changes detected".
- The tool doesn't render Figma designs themselves — just the version
  metadata and structural diffs.

## Development

```bash
# Install dev environment
uv sync

# Run the CLI
uv run python main.py --help

# Quick smoke test of rendering without hitting the network
uv run python -c "from report_generator import render_html; print('ok')"
```

Pull requests welcome. Please keep the dependency surface small and the
CLI output copy-pasteable.

## License

Released under the [MIT License](LICENSE).

## Disclaimer

Not affiliated with or endorsed by Figma, Inc. "Figma" is a trademark of
Figma, Inc. This tool uses Figma's publicly documented REST API.
