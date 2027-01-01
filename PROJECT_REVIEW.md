# Project review

Review of version 1.0.0, finished on 2026-12-31, before the first publication. The reviewer also wrote the code. It is a careful self-review with tests, not an independent audit.

## Scope

- **Code:** every file that handles sign-in, permissions, uploads, storage, jobs, exports and AI requests was read again line by line after the features were finished.
- **Journeys in a real browser:** registration, CSV and Excel upload, corrections, analysis, charts, dashboard with filters, report, exports, assistant, invitation with a restricted role, password change, damaged files. Also a phone-sized screen, and automatic accessibility checks (axe, WCAG 2.2 AA) on every page.
- **Numbers:** compared with values worked out by hand and with pandas, SciPy and statsmodels.
- **Operation:** SQLite and PostgreSQL, Docker Compose with a restart, one container with 512 MB of memory and a tenth of a processor, the Windows start file in a clean copy.

## Findings

All findings below are fixed and, unless noted, covered by a test.

### Data and privacy

| Severity | Finding | Fix |
| --- | --- | --- |
| High | The hourly cleanup removed files that its database did not know. Starting the app with another database but the same data folder would have deleted the uploads of the first one | Files of unknown workspaces are left alone |
| High | With an AI provider connected, a question about outliers sent the unusual rows of the file to the provider | Rows are left out of the request |
| Medium | The name of a dataset, often a file name, was part of requests to AI providers | Left out; checked for every operation |
| Medium | The CSV download of a dashboard chart ignored the filters of the dashboard | The download uses the same definition as the chart shown |

### Accuracy

| Severity | Finding | Fix |
| --- | --- | --- |
| High | The search for unusual periods reported many normal months | Each period is compared with an estimate that leaves it out, sizes are compared as ratios, and the limit is stricter |
| Medium | Seasonal methods could not take part in the forecast test for two to three years of monthly data, so a worse method was chosen | The test uses up to four rounds and starts late enough. On the demo data the error is 54% smaller than with the last value |
| Medium | Averages of several groups were stacked, which shows a height without any meaning | Only totals and counts are stacked |
| Medium | "Why did revenue decrease in July 2025?" failed, because only July was loaded | A named period is compared with the one before and the year before. The answer names the part that changed most, and says that the data cannot show the cause |
| Medium | Old Windows files with Cyrillic or Central European text were read with wrong letters | The encoding is recognised from letter patterns, stated on the page and can be changed |

### Security and reliability

| Severity | Finding | Fix |
| --- | --- | --- |
| Medium | On Windows, a crafted address such as `//server/share/x` made the app contact another computer | The path is checked as text before the disk is touched |
| Medium | One unexpected error ended the import worker until the next restart | The worker records the error and continues |
| Medium | Many slow calculations of one person could occupy all request threads, including the one for the health check | At most 20 requests wait; others are refused at once with a clear message |
| Low | Two people could use the same invitation at the same moment | The invitation is removed first, and only one request can do that |
| Low | The last two members of a workspace could delete their accounts at the same moment and leave it without an owner | The memberships are locked first (not covered by a test) |
| Low | A short interruption of the database marked a running import as crashed | The job continues (not covered by a test) |
| Low | Requests without a stated size above the limit returned a server error | Refused with status 413 |
| Low | Charts, dashboards, reports and conversations could grow without limit, and long lists were cut silently | Limits with a clear message |
| Low | Long texts in a PDF could end with a broken character such as `&am` | Cut before the special characters are encoded |

### Interface

Percentages of ring charts were cut off in narrow cards, KPI cards lost their small line chart, and identifiers were shown with thousands separators. Fixed after looking at every page.

No control without a function was found. Example data is labelled as a demo everywhere it appears.

## How the numbers were checked

| Area | Compared with |
| --- | --- |
| Sum, mean, median, quartiles, deviation, missing values, groups, months | Worked out by hand on small tables; pandas on all 5,416 rows of the demo data |
| Large and decimal numbers | Exact fractions, including values near the limit of 64-bit integers |
| Correlation, trend test, probability functions | SciPy |
| Exponential smoothing | statsmodels, same results |
| Straight-line forecast and its range | Textbook formula |
| Range of forecasts | Simulation: the real value lies inside about as often as the range promises |
| Unusual periods | Simulated series with and without planted events; the planted drop in the demo data is the only month reported |
| Dates and time zones, percentages of zero, empty groups | Cases worked out by hand |
| Page, CSV and PDF | Same values in all three |
| The same table as CSV and Excel | Same result |

## Tests

| Suite | Tests | Result |
| --- | --- | --- |
| Backend on SQLite | 247 | passed |
| Backend on PostgreSQL (without the calculation and file tests, which do not use the database) | 163 | passed |
| Interface logic | 23 | passed |
| Browser journeys, phone and accessibility | 12 | passed |
| Smoke test against Docker Compose, before and after a restart | | passed |
| Smoke test in one container with 512 MB and 0.1 processor, with PostgreSQL and with a temporary SQLite file | | passed |
| Lint, format and types of both parts | | clean |
| `npm audit` | | no known vulnerabilities |
| `pip-audit` | | one, not reachable: see [SECURITY.md](SECURITY.md#known-limits) |

## Performance

Measured with `scripts/measure_performance.py` on a laptop with 16 processor threads:

| | |
| --- | --- |
| CSV, 20 MB, 460,000 rows | ready after 11 to 17 seconds |
| XLSX, 5 MB, 100,000 rows | ready after 6 to 14 seconds |
| Memory of the import process | up to 420 MB |
| Analyses and charts of the 460,000 rows | 30 to 300 ms the first time, then 30 to 220 ms |
| 200 charts, 20 at a time | 80 per second, 95% within 0.3 to 0.4 seconds |
| Memory of the server | 123 MB at rest, up to 830 MB under this load |

With 512 MB of memory and 0.1 processor (simulated with Docker, not measured on Render), the app starts in 20 to 60 seconds. With PostgreSQL it imported 100,000 rows in about 32 seconds, using less than 300 MB. The demo data takes 16 to 20 seconds; the first import in a new container took 85 seconds.

## Remaining risks

- **Render:** the two blueprints were checked against Render's schema and simulated locally. On 2027-01-01 the free demo (`deploy/render-demo.yaml`) was deployed on Render and passed `scripts/smoke_test.py`; the redirect to HTTPS, the session cookie, the browser console and the server logs were checked too. `render.yaml` with PostgreSQL has not been deployed there yet.
- **AI providers:** requests, refusals and errors were tested with simulated answers. A real key may still show differences, for example a model that does not support structured answers.
- **AI texts:** the number check finds wrong numbers, not wrong reasoning. Interpretations are labelled and need judgement.
- **macOS:** the start file was checked for syntax but not run on a Mac.
- **Accounts:** no two-factor authentication, no email confirmation.
- **Memory limit of imports:** checked several times a second, not enforced by the operating system.
- **Load:** tested with one server and 20 simultaneous requests, not with many users over a long time.
