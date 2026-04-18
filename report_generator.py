"""Generate a self-contained HTML report from Figma version history."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from jinja2 import Environment

from node_diff import NodeDiff


@dataclass
class TimelineBucket:
    label: str
    count: int


@dataclass
class ContributorStat:
    name: str
    count: int


@dataclass
class VersionRow:
    index: int
    timestamp: str
    user: str
    label: str
    description: str
    since_previous: str
    diff: NodeDiff | None = None
    is_baseline: bool = False


@dataclass
class ReportData:
    file_name: str
    file_key: str
    file_url: str
    total_versions: int
    date_range: str
    from_filter: str | None
    last_modified: str | None
    generated_at: str
    contributors: list[ContributorStat]
    avg_between: str
    most_active_day: str
    most_active_hour: str
    timeline: list[TimelineBucket]
    timeline_granularity: str
    versions: list[VersionRow]
    node_id: str | None = None
    show_details: bool = False


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Figma Version History — {{ data.file_name }}</title>
<style>
  :root {
    --bg: #f7f8fa;
    --surface: #ffffff;
    --border: #e3e6eb;
    --text: #1f2328;
    --muted: #6b7280;
    --accent: #2563eb;
    --accent-soft: #dbeafe;
    --zebra: #fafbfc;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
      "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
    line-height: 1.5;
  }
  .container {
    max-width: 1080px;
    margin: 0 auto;
    padding: 32px 24px 64px;
  }
  header.report-header {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 24px 28px;
    margin-bottom: 24px;
  }
  header.report-header h1 {
    margin: 0 0 4px;
    font-size: 22px;
    font-weight: 600;
    letter-spacing: -0.01em;
  }
  header.report-header .meta {
    color: var(--muted);
    font-size: 13px;
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    margin-top: 8px;
  }
  header.report-header .meta strong { color: var(--text); font-weight: 500; }
  header.report-header a { color: var(--accent); text-decoration: none; }
  header.report-header a:hover { text-decoration: underline; }
  .filter-pill {
    display: inline-block;
    background: var(--accent-soft);
    color: var(--accent);
    font-size: 12px;
    padding: 3px 10px;
    border-radius: 999px;
    margin-top: 10px;
    font-weight: 500;
  }
  section {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 20px 24px;
    margin-bottom: 20px;
  }
  section h2 {
    margin: 0 0 16px;
    font-size: 14px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--muted);
  }
  .stats-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 16px;
  }
  .stat {
    background: var(--zebra);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 14px 16px;
  }
  .stat .label {
    font-size: 12px;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .stat .value {
    font-size: 20px;
    font-weight: 600;
    margin-top: 4px;
    letter-spacing: -0.01em;
  }
  .stat .sub {
    font-size: 12px;
    color: var(--muted);
    margin-top: 2px;
  }
  .contributors ul {
    list-style: none;
    padding: 0;
    margin: 0;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 6px 24px;
  }
  .contributors li {
    display: flex;
    justify-content: space-between;
    padding: 6px 0;
    border-bottom: 1px dashed var(--border);
    font-size: 13px;
  }
  .contributors li .count {
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .timeline-wrap { overflow-x: auto; }
  .timeline-svg { display: block; width: 100%; height: auto; }
  .timeline-bar { fill: var(--accent); }
  .timeline-bar:hover { fill: #1d4ed8; }
  .timeline-label {
    font-size: 10px;
    fill: var(--muted);
    font-family: inherit;
  }
  .timeline-count {
    font-size: 10px;
    fill: var(--text);
    font-family: inherit;
    font-variant-numeric: tabular-nums;
  }
  table.versions {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }
  table.versions th, table.versions td {
    text-align: left;
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }
  table.versions th {
    font-weight: 600;
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
    background: var(--zebra);
  }
  table.versions tbody tr.data-row.zebra { background: var(--zebra); }
  table.versions td.num {
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    width: 44px;
  }
  table.versions td.time {
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  table.versions td.since {
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    white-space: nowrap;
  }
  .muted { color: var(--muted); }
  footer {
    text-align: center;
    font-size: 12px;
    color: var(--muted);
    margin-top: 32px;
  }
  tr.diff-row td {
    background: #fbfcfe;
    padding: 0 12px 12px;
    border-bottom: 1px solid var(--border);
  }
  tr.diff-row details {
    margin: 0;
    padding: 8px 12px;
    background: var(--zebra);
    border: 1px solid var(--border);
    border-radius: 6px;
  }
  tr.diff-row summary {
    cursor: pointer;
    font-size: 12px;
    color: var(--accent);
    font-weight: 500;
    outline: none;
  }
  tr.diff-row summary::-webkit-details-marker { color: var(--muted); }
  .diff-section { margin-top: 10px; }
  .diff-section h4 {
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
    margin: 10px 0 6px;
  }
  .diff-list { list-style: none; padding: 0; margin: 0; }
  .diff-list li {
    padding: 4px 0;
    font-size: 12px;
    border-bottom: 1px dotted var(--border);
  }
  .diff-list li:last-child { border-bottom: none; }
  .diff-node-type {
    display: inline-block;
    font-size: 10px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    background: var(--accent-soft);
    color: var(--accent);
    padding: 1px 6px;
    border-radius: 3px;
    margin-right: 6px;
    vertical-align: 1px;
  }
  .diff-node-id { color: var(--muted); font-size: 11px; }
  .diff-field-list {
    list-style: none;
    padding: 4px 0 0 16px;
    margin: 0;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 11px;
  }
  .diff-field-list li { padding: 2px 0; border: none; }
  .diff-field-name { color: var(--text); font-weight: 600; }
  .diff-old {
    color: #b91c1c;
    background: #fef2f2;
    padding: 0 4px;
    border-radius: 3px;
  }
  .diff-arrow { color: var(--muted); margin: 0 4px; }
  .diff-new {
    color: #047857;
    background: #ecfdf5;
    padding: 0 4px;
    border-radius: 3px;
  }
  .diff-empty { color: var(--muted); font-style: italic; font-size: 12px; }
  @media (max-width: 640px) {
    .container { padding: 16px 12px 48px; }
    section, header.report-header { padding: 16px; }
    table.versions th, table.versions td { padding: 8px 6px; }
    table.versions td.time { white-space: normal; }
  }
</style>
</head>
<body>
<div class="container">
  <header class="report-header">
    <h1>{{ data.file_name }}</h1>
    <div class="meta">
      <span><strong>File key:</strong>
        <a href="{{ data.file_url }}" target="_blank" rel="noopener">{{ data.file_key }}</a>
      </span>
      <span><strong>Versions:</strong> {{ data.total_versions }}</span>
      <span><strong>Range:</strong> {{ data.date_range }}</span>
      {% if data.last_modified %}
      <span><strong>Last modified:</strong> {{ data.last_modified }}</span>
      {% endif %}
    </div>
    {% if data.from_filter %}
    <div class="filter-pill">Filtered: versions on or after {{ data.from_filter }}</div>
    {% endif %}
    {% if data.node_id %}
    <div class="filter-pill">Node filter: only versions where
      <a href="{{ data.file_url }}" target="_blank" rel="noopener">{{ data.node_id }}</a>
      changed</div>
    {% endif %}
  </header>

  <section>
    <h2>Summary</h2>
    <div class="stats-grid">
      <div class="stat">
        <div class="label">Total versions</div>
        <div class="value">{{ data.total_versions }}</div>
      </div>
      <div class="stat">
        <div class="label">Contributors</div>
        <div class="value">{{ data.contributors|length }}</div>
      </div>
      <div class="stat">
        <div class="label">Avg. between versions</div>
        <div class="value">{{ data.avg_between }}</div>
      </div>
      <div class="stat">
        <div class="label">Most active day</div>
        <div class="value">{{ data.most_active_day }}</div>
      </div>
      <div class="stat">
        <div class="label">Most active hour (UTC)</div>
        <div class="value">{{ data.most_active_hour }}</div>
      </div>
    </div>
  </section>

  {% if data.contributors %}
  <section class="contributors">
    <h2>Contributors</h2>
    <ul>
      {% for c in data.contributors %}
      <li><span>{{ c.name }}</span><span class="count">{{ c.count }}</span></li>
      {% endfor %}
    </ul>
  </section>
  {% endif %}

  {% if data.timeline %}
  <section>
    <h2>Timeline — versions per {{ data.timeline_granularity }}</h2>
    <div class="timeline-wrap">
      {% set bar_width = 28 %}
      {% set bar_gap = 10 %}
      {% set chart_height = 160 %}
      {% set max_count = data.timeline|map(attribute='count')|max %}
      {% set total_width = data.timeline|length * (bar_width + bar_gap) + bar_gap %}
      <svg class="timeline-svg" viewBox="0 0 {{ total_width }} {{ chart_height + 40 }}"
           preserveAspectRatio="xMidYMid meet" role="img"
           aria-label="Versions per {{ data.timeline_granularity }}">
        {% for bucket in data.timeline %}
          {% set height = (bucket.count / max_count * chart_height) if max_count > 0 else 0 %}
          {% set x = bar_gap + loop.index0 * (bar_width + bar_gap) %}
          {% set y = chart_height - height %}
          <g>
            <rect class="timeline-bar" x="{{ x }}" y="{{ y }}"
                  width="{{ bar_width }}" height="{{ height }}" rx="2"></rect>
            {% if bucket.count > 0 %}
            <text class="timeline-count" x="{{ x + bar_width / 2 }}"
                  y="{{ y - 4 }}" text-anchor="middle">{{ bucket.count }}</text>
            {% endif %}
            <text class="timeline-label" x="{{ x + bar_width / 2 }}"
                  y="{{ chart_height + 14 }}" text-anchor="middle"
                  transform="rotate(-35 {{ x + bar_width / 2 }} {{ chart_height + 14 }})">
              {{ bucket.label }}
            </text>
          </g>
        {% endfor %}
      </svg>
    </div>
  </section>
  {% endif %}

  <section>
    <h2>All versions</h2>
    <table class="versions">
      <thead>
        <tr>
          <th>#</th>
          <th>Date &amp; Time (UTC)</th>
          <th>User</th>
          <th>Label</th>
          <th>Description</th>
          <th>Δ from previous</th>
        </tr>
      </thead>
      <tbody>
        {% for v in data.versions %}
        {% set zebra_class = 'zebra' if loop.index0 % 2 else '' %}
        <tr class="data-row {{ zebra_class }}">
          <td class="num">{{ v.index }}</td>
          <td class="time">{{ v.timestamp }}</td>
          <td>{{ v.user }}</td>
          <td>{% if v.label == '—' %}<span class="muted">—</span>{% else %}{{ v.label }}{% endif %}</td>
          <td>{% if v.description == '—' %}<span class="muted">—</span>{% else %}{{ v.description }}{% endif %}</td>
          <td class="since">{{ v.since_previous }}</td>
        </tr>
        {% if data.show_details %}
        <tr class="diff-row">
          <td colspan="6">
            {% if v.is_baseline %}
              <span class="diff-empty">Baseline — no prior version in this window to compare against.</span>
            {% elif v.diff is none %}
              <span class="diff-empty">No diff available.</span>
            {% elif v.diff.is_empty %}
              <span class="diff-empty">No tracked-field changes detected (hash changed, but no tracked field moved).</span>
            {% else %}
            <details>
              <summary>Changes — {{ v.diff.summary() }}</summary>
              {% if v.diff.added %}
              <div class="diff-section">
                <h4>Added ({{ v.diff.added|length }})</h4>
                <ul class="diff-list">
                  {% for ref in v.diff.added %}
                  <li>
                    <span class="diff-node-type">{{ ref.type or '?' }}</span>
                    {{ ref.name or '(unnamed)' }}
                    <span class="diff-node-id">({{ ref.id }})</span>
                  </li>
                  {% endfor %}
                </ul>
              </div>
              {% endif %}
              {% if v.diff.removed %}
              <div class="diff-section">
                <h4>Removed ({{ v.diff.removed|length }})</h4>
                <ul class="diff-list">
                  {% for ref in v.diff.removed %}
                  <li>
                    <span class="diff-node-type">{{ ref.type or '?' }}</span>
                    {{ ref.name or '(unnamed)' }}
                    <span class="diff-node-id">({{ ref.id }})</span>
                  </li>
                  {% endfor %}
                </ul>
              </div>
              {% endif %}
              {% if v.diff.modified %}
              <div class="diff-section">
                <h4>Modified ({{ v.diff.modified|length }})</h4>
                <ul class="diff-list">
                  {% for m in v.diff.modified %}
                  <li>
                    <span class="diff-node-type">{{ m.ref.type or '?' }}</span>
                    {{ m.ref.name or '(unnamed)' }}
                    <span class="diff-node-id">({{ m.ref.id }})</span>
                    <ul class="diff-field-list">
                      {% for c in m.changes %}
                      <li>
                        <span class="diff-field-name">{{ c.field }}:</span>
                        <span class="diff-old">{{ c.old }}</span>
                        <span class="diff-arrow">→</span>
                        <span class="diff-new">{{ c.new }}</span>
                      </li>
                      {% endfor %}
                    </ul>
                  </li>
                  {% endfor %}
                </ul>
              </div>
              {% endif %}
            </details>
            {% endif %}
          </td>
        </tr>
        {% endif %}
        {% endfor %}
      </tbody>
    </table>
  </section>

  <footer>
    All times displayed in UTC. Generated {{ data.generated_at }}.
  </footer>
</div>
</body>
</html>
"""


def _format_datetime(dt: datetime) -> str:
    return dt.strftime("%b %d, %Y — %I:%M %p UTC").replace(" 0", " ")


def _format_date(dt: datetime) -> str:
    return dt.strftime("%b %d, %Y")


def _format_duration(delta: timedelta) -> str:
    seconds = int(delta.total_seconds())
    if seconds < 0:
        seconds = 0
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        if minutes:
            return f"{hours}h {minutes}m"
        return f"{hours}h"
    days, hours = divmod(hours, 24)
    if days < 14 and hours:
        return f"{days}d {hours}h"
    return f"{days} days"


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def _most_active_hour_label(hour: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h12 = hour % 12 or 12
    return f"{h12}:00 {suffix}"


def _build_timeline(
    versions_sorted_asc: list[dict[str, Any]],
) -> tuple[list[TimelineBucket], str]:
    if not versions_sorted_asc:
        return [], "week"
    first = _parse_iso(versions_sorted_asc[0]["created_at"])
    last = _parse_iso(versions_sorted_asc[-1]["created_at"])
    span_days = (last - first).days

    if span_days > 183:
        granularity = "month"
        counts: Counter[tuple[int, int]] = Counter()
        for v in versions_sorted_asc:
            dt = _parse_iso(v["created_at"])
            counts[(dt.year, dt.month)] += 1
        start_y, start_m = first.year, first.month
        end_y, end_m = last.year, last.month
        buckets: list[TimelineBucket] = []
        y, m = start_y, start_m
        while (y, m) <= (end_y, end_m):
            label = datetime(y, m, 1).strftime("%b %Y")
            buckets.append(TimelineBucket(label=label, count=counts.get((y, m), 0)))
            m += 1
            if m > 12:
                m = 1
                y += 1
        return buckets, granularity

    granularity = "week"
    week_counts: Counter[datetime] = Counter()
    for v in versions_sorted_asc:
        dt = _parse_iso(v["created_at"])
        monday = dt - timedelta(days=dt.weekday())
        monday = monday.replace(hour=0, minute=0, second=0, microsecond=0)
        week_counts[monday] += 1
    first_monday = (first - timedelta(days=first.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    last_monday = (last - timedelta(days=last.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    buckets = []
    cursor = first_monday
    while cursor <= last_monday:
        buckets.append(
            TimelineBucket(
                label=cursor.strftime("%b %d"),
                count=week_counts.get(cursor, 0),
            )
        )
        cursor += timedelta(days=7)
    return buckets, granularity


def build_report_data(
    file_key: str,
    file_name: str,
    versions: list[dict[str, Any]],
    from_filter: datetime | None,
    last_modified: datetime | None,
    node_id: str | None = None,
    show_details: bool = False,
) -> ReportData:
    """Compute stats and prepare the render payload.

    `versions` is expected newest-first (as returned by the Figma API).
    """
    newest_first = sorted(
        versions, key=lambda v: _parse_iso(v["created_at"]), reverse=True
    )
    oldest_first = list(reversed(newest_first))

    total = len(newest_first)
    if total:
        oldest_dt = _parse_iso(oldest_first[0]["created_at"])
        newest_dt = _parse_iso(newest_first[0]["created_at"])
        date_range = f"{_format_date(oldest_dt)} → {_format_date(newest_dt)}"
    else:
        date_range = "No versions found"

    contributor_counts: Counter[str] = Counter()
    for v in newest_first:
        user = (v.get("user") or {}).get("handle") or (v.get("user") or {}).get(
            "name"
        ) or "Unknown"
        contributor_counts[user] += 1
    contributors = [
        ContributorStat(name=name, count=count)
        for name, count in contributor_counts.most_common()
    ]

    if total >= 2:
        gaps = []
        for i in range(len(oldest_first) - 1):
            a = _parse_iso(oldest_first[i]["created_at"])
            b = _parse_iso(oldest_first[i + 1]["created_at"])
            gaps.append((b - a).total_seconds())
        avg_seconds = sum(gaps) / len(gaps)
        avg_between = _format_duration(timedelta(seconds=avg_seconds))
    else:
        avg_between = "—"

    if total:
        day_counts: Counter[int] = Counter()
        hour_counts: Counter[int] = Counter()
        for v in newest_first:
            dt = _parse_iso(v["created_at"])
            day_counts[dt.weekday()] += 1
            hour_counts[dt.hour] += 1
        day_names = [
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday",
        ]
        top_day_idx, _ = day_counts.most_common(1)[0]
        most_active_day = day_names[top_day_idx]
        top_hour, _ = hour_counts.most_common(1)[0]
        most_active_hour = _most_active_hour_label(top_hour)
    else:
        most_active_day = "—"
        most_active_hour = "—"

    timeline, granularity = _build_timeline(oldest_first)

    rows: list[VersionRow] = []
    for i, v in enumerate(newest_first):
        dt = _parse_iso(v["created_at"])
        if i < len(newest_first) - 1:
            prev_dt = _parse_iso(newest_first[i + 1]["created_at"])
            since = _format_duration(dt - prev_dt)
        else:
            since = "—"
        user_obj = v.get("user") or {}
        user = user_obj.get("handle") or user_obj.get("name") or "Unknown"
        label = (v.get("label") or "").strip() or "—"
        description = (v.get("description") or "").strip() or "—"
        diff = v.get("_diff") if show_details else None
        is_baseline = (
            show_details and "_diff" in v and v.get("_diff") is None
        )
        rows.append(
            VersionRow(
                index=i + 1,
                timestamp=_format_datetime(dt),
                user=user,
                label=label,
                description=description,
                since_previous=since,
                diff=diff,
                is_baseline=is_baseline,
            )
        )

    if node_id:
        node_id_url = node_id.replace(":", "-")
        file_url = (
            f"https://www.figma.com/design/{file_key}"
            f"?node-id={node_id_url}"
        )
    else:
        file_url = f"https://www.figma.com/file/{file_key}"
    return ReportData(
        file_name=file_name or "Untitled Figma file",
        file_key=file_key,
        file_url=file_url,
        total_versions=total,
        date_range=date_range,
        from_filter=from_filter.strftime("%Y-%m-%d") if from_filter else None,
        last_modified=_format_datetime(last_modified) if last_modified else None,
        generated_at=_format_datetime(datetime.now(tz=timezone.utc)),
        contributors=contributors,
        avg_between=avg_between,
        most_active_day=most_active_day,
        most_active_hour=most_active_hour,
        timeline=timeline,
        timeline_granularity=granularity,
        versions=rows,
        node_id=node_id,
        show_details=show_details,
    )


def render_html(data: ReportData) -> str:
    env = Environment(autoescape=True)
    template = env.from_string(HTML_TEMPLATE)
    return template.render(data=data)
