# InsightForge AI

Upload a CSV or Excel file and get answers you can check: statistics, charts, dashboards, forecasts and reports, plus an assistant that understands plain questions.

**Try it: [insightforge-analytics.onrender.com](https://insightforge-analytics.onrender.com)**, a free demo whose first visit can take about a minute. All data in it is temporary, so please do not upload real data.

**The rule behind the product: a language model never calculates.** Every number comes from a tested calculation engine that reads the rows of your file. An AI provider is optional. If one is connected, it may choose which calculation fits a question and put results into words, and each sentence with a number that is not in the results is removed.

![Dashboard with key figures, revenue by month and sales channels, made from generated demo data](frontend/public/dashboard.webp)

*All screenshots show the generated demo dataset in this repository. No real company is behind it.*

## What it does

| Area | Details |
| --- | --- |
| **Import** | CSV, XLSX and XLS up to 25 MB and 500,000 rows. Finds the header row, separator, encoding, number and date formats, missing values and duplicates. Tells you what it assumed, and lets you correct types, sheet, encoding and date order. |
| **Analysis** | Overview, grouping, comparison of groups and periods, trend, unusual periods, outliers, correlation, distribution, data quality, forecast. Each result says how many rows were used and what it cannot tell you. |
| **Charts** | Bars, stacked bars, lines, areas, rings, scatter, histogram, tables and KPI cards. Every chart can be shown as a table and downloaded as CSV. |
| **Dashboards** | Arrange and resize charts with the mouse or with buttons, filter all charts by date and category, duplicate, export the filtered values. |
| **Assistant** | Answers common questions without any AI provider. With an Anthropic, OpenAI or Google Gemini key it also understands freely worded questions and adds interpretations, kept apart from the verified results. |
| **Forecasts** | Five statistical methods are tested on past data the methods have not seen; the best one is used. Shows the range, the error and the assumptions, and refuses unsuitable data with a reason. |
| **Reports** | A document with summary, figures, charts, trends, anomalies and limitations. PDF and CSV exports contain the same values as the page. |
| **Teams** | Workspaces with the roles viewer, analyst, admin and owner, invitation links and an activity log. |

![The assistant explains a drop in revenue with verified results, observations and limitations](docs/screenshots/assistant.webp)

![Forecast with history, expected values and range](docs/screenshots/forecast.webp)

## Start it

You need [Python 3.12+](https://www.python.org/downloads/) and [Node.js 22.19+](https://nodejs.org).

- **Windows:** double-click `Start App.bat`
- **macOS:** double-click `Start App (Mac).command`
- **Linux:** `python3 scripts/start.py`

The first start installs everything inside this folder, which takes a few minutes. Then the browser opens at http://localhost:8000. Create an account, and add the demo dataset with one click.

With Docker instead: see [INSTRUCTION.md](INSTRUCTION.md#docker).

## How it is built

```mermaid
flowchart LR
  B[Browser<br>React, TypeScript] -->|same origin, /api| A[FastAPI server]
  A --> E[Calculation engine<br>Polars, NumPy]
  A --> D[(PostgreSQL<br>or SQLite)]
  A --> F[(Files<br>disk or database)]
  D -->|job queue| W[Worker]
  W -->|one process per job| I[Import and reports]
  I --> F
  A -.->|optional: question, columns, results| P[AI provider]
```

- **Backend:** Python 3.12, FastAPI, SQLAlchemy, Alembic, Polars. Uploads are converted once to typed Parquet files and read from there.
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS, Recharts. The TypeScript types are generated from the API description, and CI fails if they differ.
- **Database:** SQLite for local use without any setup, PostgreSQL in Docker and production. The tests run on both.
- **Background work:** a job queue in the database. Each import runs in its own process with a time and a memory limit, so a damaged file cannot stop the server.

The reasons for these choices and the database design are in [docs/architecture.md](docs/architecture.md).

## Accuracy

The engine is tested against values worked out by hand and against pandas, SciPy and statsmodels. Totals are added up exactly, not with rounded binary fractions. What was checked, how, and which mistakes this uncovered is in [PROJECT_REVIEW.md](PROJECT_REVIEW.md).

## Privacy and AI

Without an AI key nothing leaves the server. With one, the provider receives the question, column names and types, and, unless you switch it off, calculated results, value ranges and frequent category names. **Rows of your files are never sent.** Keys are stored encrypted for each workspace. More in [SECURITY.md](SECURITY.md).

## Known limitations

- The AI connections were tested with simulated providers only, not with real paid accounts.
- The interface and the built-in analyst are in English. Data can be in any language.
- There is no email service: invitations are links that you send yourself, and a forgotten password is [reset on the server](INSTRUCTION.md#forgotten-password).
- Files are analysed one at a time; tables cannot be joined, and there is no live connection to databases or cloud drives.
- Forecasts only continue patterns of the past. They know nothing about prices, campaigns or events.
- Excel formulas are read as the value Excel saved last. They are not calculated again.

## More

[INSTRUCTION.md](INSTRUCTION.md): setup, settings, file formats, AI, tests, deployment · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [MIT licence](LICENSE)

The fonts [Onest](https://github.com/googlefonts/onest) (SIL Open Font License) and [DejaVu](backend/app/reports/fonts/LICENSE.txt) keep their own licences.
