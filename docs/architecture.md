# Architecture and decisions

## Parts

| Folder | Contents |
| --- | --- |
| `backend/app/api` | HTTP endpoints. They check permissions and shapes, then call the code below |
| `backend/app/datasets` | Reading files: format checks, encoding, header, types, column profiles |
| `backend/app/analytics` | The calculation engine. `specs.py` defines every allowed operation |
| `backend/app/ai` | Built-in analyst, AI planner, provider connections, check of AI texts |
| `backend/app/reports` | Report contents and PDF |
| `backend/app/jobs` | Queue, worker and job process |
| `frontend/src` | `pages`, `charts`, `spec` (forms for analyses and charts), `ui`, `lib` |

## From a file to a number

1. The upload is written to a temporary file while its size is counted, checked by content and stored under a generated name.
2. A job process reads it: unpacks Excel files with a size limit, finds encoding, separator and header, and decides the type of each column. It writes a Parquet file and saves the column profile.
3. Each request loads the dataset **through the workspace in the URL**, so a foreign or missing ID gives the same answer.
4. The engine runs one of a fixed set of operations on the Parquet file and returns facts, a table, a chart, observations and limitations. The page, the CSV and the PDF use this same result.

## Questions

A question becomes a *plan*: up to four operations from `specs.py`. The built-in analyst makes it with rules. A connected AI provider fills in a JSON form, which is checked against the schema, the allowed operations and the columns of the dataset. A plan cannot contain code or SQL. The engine runs it. Then the provider may write a summary, and each sentence with a number that the results do not contain is removed.

## Database

```mermaid
erDiagram
  users ||--o{ user_sessions : "signed in"
  users ||--o{ memberships : has
  workspaces ||--o{ memberships : has
  workspaces ||--o{ invitations : has
  workspaces ||--o| ai_settings : "encrypted key"
  workspaces ||--o{ datasets : owns
  datasets ||--o{ dataset_columns : "types, profile"
  datasets ||--o{ charts : shows
  workspaces ||--o{ dashboards : owns
  dashboards ||--o{ dashboard_widgets : places
  charts ||--o{ dashboard_widgets : "placed in"
  datasets ||--o{ reports : describes
  datasets ||--o{ analysis_sessions : "recent analyses"
  datasets ||--o{ ai_conversations : about
  ai_conversations ||--o{ ai_messages : contains
  workspaces ||--o{ jobs : queues
  workspaces ||--o{ audit_events : records
```

Also: `stored_files` and `stored_chunks` (files, if there is no disk), `rate_limits`, `worker_heartbeats`.

Charts, dashboards and reports carry the workspace ID in their foreign keys. The database itself therefore refuses a dashboard that points to a chart of another workspace, even if the code had a mistake.

## Decisions

| Decision | Reason |
| --- | --- |
| FastAPI serves the web interface itself | One address: no CORS, strict cookies, one service to run |
| Vite app instead of Next.js | Everything is behind a login, so server-side rendering would add a second server without a benefit |
| Polars and Parquet instead of tables in PostgreSQL | Uploaded tables all have different columns. Column files are fast, and no SQL is ever built from user input |
| SQLite and PostgreSQL | The start file works without a database server; production gets a proper one. All database tests run on both |
| Queue in the database instead of Redis | One service less. Jobs are few and take seconds |
| One process per job | A damaged file can crash or fill only its own process, which is stopped at a time or memory limit |
| Exact sums | Decimal columns are added as whole numbers of the smallest unit. `0.1 + 0.2` gives `0.3` |
| Simple forecasting methods with a test on unseen data | They can be explained, need few data points and say how wrong they were |
| Light theme only | One carefully checked set of contrasts and chart colours instead of two |
