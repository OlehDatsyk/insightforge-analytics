# Changelog

This project follows [Semantic Versioning](https://semver.org).

## 1.0.0 (2026-12-31)

First version.

### Added
- Import of CSV, XLSX and XLS files with detection and correction of types, encoding, separators, sheets and dates.
- Calculation engine: overview, grouping, comparisons, trend, unusual periods, outliers, correlation, distribution, data quality and forecasts.
- Eight kinds of charts, dashboards with filters, reports, and exports as PDF and CSV.
- Assistant with a built-in analyst, and optional Anthropic, OpenAI and Google Gemini connections.
- Workspaces with roles, invitation links and an activity log.
- Start files for Windows and macOS, Docker Compose, a Render blueprint and CI.

### Fixed during the review before the release
The findings and their effect are listed in [PROJECT_REVIEW.md](PROJECT_REVIEW.md#findings).
- The cleanup no longer deletes files that belong to another database.
- Rows of outliers are no longer part of requests to AI providers.
- The import worker keeps running after unexpected errors and short interruptions of the database.
- Paths with a network address no longer make a Windows computer contact that address.
- An invitation cannot be used by two people at the same moment.
- Seasonal methods take part in the forecast test, and unusual periods raise far fewer false alarms.
- Averages are no longer stacked in charts.
- Questions about a named period are compared with the period before it.
