# docs/

Assets referenced from the main [README](../README.md).

## Screenshots

- [`01.png`](01.png) — report overview: header, summary stats, contributors,
  weekly timeline chart.
- [`02.png`](02.png) — version table with `--details` expanded, showing
  per-version added / removed / modified counts.

### Regenerating

To refresh either screenshot, run the CLI, open the resulting HTML in a
browser, and screenshot the relevant section:

```bash
uv run python main.py <your-file-url> --node-id <id> --details
open .reports/figma_report.html
```

Then overwrite `01.png` or `02.png`. The paths in the main README will
pick up the new images automatically.
