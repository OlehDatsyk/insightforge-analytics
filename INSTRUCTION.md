# Instructions

- [Local use](#local-use) · [Docker](#docker) · [Settings](#settings) · [Database](#database)
- [File formats](#file-formats) · [AI providers](#ai-providers)
- [Development](#development) · [Tests](#tests) · [Deployment](#deployment) · [Problems](#problems)

## Local use

Double-click `Start App.bat` (Windows) or `Start App (Mac).command` (macOS), or run `python3 scripts/start.py`. The script

1. checks that Python 3.12+ and Node.js 22.19+ are installed,
2. installs the components into `backend/.venv` and `frontend/node_modules`, and builds the web interface (only if something changed),
3. updates the database, starts the server and opens the browser.

Your data is in the folder `data/`: the SQLite database, the uploaded files and `encryption.key`. Back up the whole folder while the app is stopped. If port 8000 is taken, the next free one is used.

macOS may refuse to open the file the first time. Right-click it and choose **Open**.

### Forgotten password

Run in the folder `backend` while the app may keep running:

```powershell
.venv\Scripts\python -m app.cli reset-password name@example.com
```

On macOS and Linux use `.venv/bin/python`, with Docker `docker compose exec web python -m app.cli reset-password name@example.com`.

## Docker

Runs PostgreSQL, the web server and a separate worker.

1. Copy `.env.example` to `.env` and fill in `POSTGRES_PASSWORD` and `ENCRYPTION_KEY`. Use long random values, and only letters, digits, `-` and `_` in the password.
2. `docker compose up --build -d`
3. Open http://localhost:8000

Data stays in the volumes `insightforge_database` and `insightforge_files`. `docker compose down` keeps them; `docker compose down -v` deletes them for good.

## Settings

All settings are environment variables or lines in `.env`. [.env.example](.env.example) lists every one with its default. The important ones:

| Setting | Meaning |
| --- | --- |
| `APP_ENV` | `production` makes `DATABASE_URL` and `ENCRYPTION_KEY` mandatory and hides the API documentation |
| `APP_URL` | Public address. With `https://`, cookies are only sent over HTTPS |
| `DATABASE_URL` | PostgreSQL address. Empty: SQLite in `DATA_DIR` |
| `ENCRYPTION_KEY` | Protects saved AI keys and sessions. Keep a copy: with another key, saved AI keys cannot be read |
| `STORAGE_BACKEND` | `local` needs a persistent disk at `DATA_DIR`. `database` keeps files in PostgreSQL |
| `WORKER_MODE` | `embedded` runs jobs beside the web server. `external` needs `python -m app.jobs.worker` |
| `ALLOW_REGISTRATION` | `false` allows new accounts only with an invitation |
| `CLIENT_IP_HEADER` | Header with the visitor's address behind a proxy. Leave it empty without a proxy, because visitors could fake it |

## Database

The tables are created and updated at every start (`python -m app.cli migrate` does only that). Migrations never delete user data. For your own PostgreSQL, create an empty database and set `DATABASE_URL=postgresql://user:password@host/name`.

## File formats

| | |
| --- | --- |
| **CSV** | Comma, semicolon, tab or vertical bar. UTF-8, UTF-16, and older Windows and Cyrillic encodings, which are recognised and can be changed |
| **XLSX, XLS** | The first visible sheet with data; you can switch the sheet. Saved values are read. Macros, formulas and links are never run |
| **Header** | Title lines above the table are skipped. Missing or repeated column names get a number, and you are told |
| **Numbers** | `1,234.50`, `1.234,50`, `1 234,50`, `(12.00)`, currency signs and percent signs |
| **Dates** | ISO dates, `31.12.2025`, `12/31/2025`, month names. If day and month cannot be told apart, you are told and can choose |
| **Missing** | Empty cells, `NA`, `N/A`, `NULL`, `-`, `?` and Excel errors such as `#N/A` |

A column gets a type only if at least 95% of its values fit. The others are counted as invalid and never silently turned into something else. Times with a time zone are converted to UTC.

## AI providers

Optional. An admin opens **Workspace**, enters a key of Anthropic, OpenAI or Google Gemini, and chooses a model from the list the provider returns. The provider bills your key. Everyone in the workspace can then ask questions with it, up to 40 in five minutes per person.

- The suggested Anthropic model, Claude Opus 5.6, requires that your organisation allows 30-day data retention at Anthropic. Otherwise choose another model.
- **Send results and category names** controls what the provider sees, see [SECURITY.md](SECURITY.md#ai-providers).
- If the provider fails, refuses or returns something invalid, the built-in analyst answers and the page says so.

## Development

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements-dev.txt
.venv\Scripts\python -m app.cli serve
```

In a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. API documentation: http://localhost:8000/api/docs.

- After a change to the API: `python -m app.cli openapi ../frontend/openapi.json`, then `npm run gen:api` in `frontend`.
- After a change to `models.py`: `python -m alembic revision --autogenerate -m "what changes"` and check the file.
- After a change to `pyproject.toml`: run the command at the top of `requirements.txt` and of `requirements-dev.txt`.

## Tests

| Command | Folder | Checks |
| --- | --- | --- |
| `python -m pytest -n auto` | `backend` | Calculations, file formats, API, roles and isolation, AI validation, security, exports |
| `ruff check .` and `mypy app` | `backend` | Code and types |
| `npm test`, `npm run lint`, `npm run typecheck` | `frontend` | Interface logic, code and types |
| `npm run build`, then `npm run e2e` | `frontend` | Complete journeys and accessibility in a real browser (once: `npx playwright install chromium`) |
| `python scripts/smoke_test.py http://localhost:8000` | main folder | The main functions of any running server; removes its test account |
| `python scripts/measure_performance.py` | main folder | Speed and memory near the limits |

To run the backend tests on PostgreSQL, set `TEST_DATABASE_URL=postgresql://user:password@host/postgres`. They create and delete only databases named `insightforge_test_…`. No test contacts an AI provider.

## Deployment

### Render

| | [`render.yaml`](render.yaml) | [`deploy/render-demo.yaml`](deploy/render-demo.yaml) |
| --- | --- | --- |
| Services | Web service and PostgreSQL, which also stores the uploaded files | Web service only, with a temporary SQLite file |
| Data | Kept | **Lost whenever the service sleeps, restarts or is updated** |
| Free plans | Yes, if the workspace has no other free database. **The free database expires after 30 days** and is deleted 14 days later unless you upgrade it | Yes |
| Good for | Real use (with paid plans) | Showing the app |

1. In the [Render Dashboard](https://dashboard.render.com), choose **New > Blueprint** and connect this repository.
2. For the demo, enter `deploy/render-demo.yaml` as **Blueprint Path**.
3. Check the resources and choose **Deploy Blueprint**. All settings, including the encryption key, are created automatically.
4. Check the result: `python scripts/smoke_test.py https://<your-service>.onrender.com`

Free web services sleep after 15 minutes without visitors, and the next visit takes about a minute. All free web services of a workspace share 750 hours a month; when they are used up, Render suspends all of them until the next month. Importing the demo data takes about 20 seconds, and up to a minute and a half right after a new start. A file of 100,000 rows takes about half a minute.

For permanent use, change both plans in `render.yaml` to paid ones, raise the limits below them, and set `DEMO_MODE` to `"false"`. Render keeps backups of paid databases.

### Elsewhere

Any host that runs a container works. The image listens on `PORT` (default 8000) and answers `/api/health`. Set `APP_ENV=production`, `APP_URL` with `https://`, `DATABASE_URL` and `ENCRYPTION_KEY`. Either mount a disk at `/data` or set `STORAGE_BACKEND=database`. Put HTTPS in front of it.

## Problems

| Message | What to do |
| --- | --- |
| *Python 3.12 or newer is not installed* | Install it from python.org and tick **Add python.exe to PATH** |
| *This step failed* during the installation | Check the internet connection. If the folder is inside OneDrive or another synchronised folder and files are locked, pause the synchronisation once |
| *The web interface is not built yet* | Run `npm run build` in `frontend`, or use the start file |
| A dataset stays **Waiting** | The worker is not running. With `WORKER_MODE=external`, start it |
| *Processing needed more memory than allowed* | Save the sheet as CSV, split the file, or raise `JOB_MEMORY_MB` |
| Numbers or dates were read wrongly | Dataset, **Import settings**: choose the type, encoding or date order |
| *The request came from another website* | `APP_URL` does not match the address in the browser |
