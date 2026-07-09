# Climate Intelligence Pipeline

A cloud-native pipeline that fetches NOAA's global temperature anomaly dataset, streams it through validation into BigQuery, and exposes it through a REST + natural-language query API — with a Django ops dashboard tracking the health of every run.

Everything runs as four independently deployable services on Google Cloud Run, built and deployed automatically via GitHub Actions.

## Architecture

```
                Cloud Scheduler
                      │
                      │ HTTP trigger
                      ▼
          ┌──────────────────────────┐
          │  ingestion (Cloud Run)   │
          └──────────┬───────┬───────┘
                     │       │
        reports run  │       │  archives raw file
        status       │       │
                     │       │                  ┌────────────────────────────────┐
                     │       └─────────────────▶│ GCS raw landing zone (archive) │
                     │       │                  └────────────────────────────────┘
                     │       │
                     │       │  flattens + publishes
                     │       │
                     │       │                  ┌────────────────────────────────┐
                     │       └─────────────────▶│  Pub/Sub topic (JSON batches)  │
                     │                          └───────────────┬────────────────┘
                     │                                          │
                     │                                          │ flattened batches
                     │                                          │
                     │                                          ▼
                     │                          ┌────────────────────────────────┐
                     │    reports run status     │     processing (Cloud Run)     │
                     │◀─────────────────────────┤                                │
                     │                          └───────────────┬────────────────┘
                     │                                          │
                     ▼                                          │ validated rows
          ┌──────────────────────────┐                          │
          │dashboard (Django + SQLite)│                          ▼
          └──────────────────────────┘          ┌────────────────────────────────┐
                                                │            BigQuery            │
                                                └───────────────┬────────────────┘
                                                                │
                                                                │ queried by
                                                                │
                                                                ▼
                                                ┌────────────────────────────────┐
                                                │   api (FastAPI + LangChain)    │
                                                └────────────────────────────────┘
```

`dashboard` sits outside the main data path — `ingestion` and `processing` each **POST their run outcome** (status, row counts, errors) to it after every run, so it can track pipeline health and data freshness. It never touches the NOAA data itself; `api` reads directly from BigQuery.

**Data flow:**
1. **`ingestion`** downloads the latest NOAAGlobalTemp gridded NetCDF file, archives the raw file to a GCS landing bucket, flattens the most recent time slice into normalized JSON records (timestamp, coarse region, lat/lon, temperature anomaly), and publishes them to Pub/Sub in batches.
2. **`processing`** subscribes to that Pub/Sub topic, validates each record (required fields, lat/lon bounds), streams valid rows into BigQuery, and only ACKs once the insert succeeds — so a crash mid-batch causes Pub/Sub to redeliver rather than silently drop data.
3. **`api`** serves the BigQuery data over REST, plus a natural-language endpoint backed by a LangChain SQL agent running on Gemini via Vertex AI.
4. **`dashboard`** is a Django app (backed by SQLite, run via `gunicorn`) that receives a best-effort status report from both `ingestion` and `processing` after every run, and surfaces run history, data freshness, and error logs through the Django admin.

## Repository layout

```
.
├── ingestion/           Fetches NOAA data, flattens it, publishes to Pub/Sub
│   ├── scripts/
│   │   ├── fetch_noaa.py           NOAA download → GCS archive (retries, resumable)
│   │   ├── process_and_publish.py  NetCDF → normalized JSON → Pub/Sub batches
│   │   └── main.py                 Cloud Run HTTP entrypoint (Scheduler trigger)
│   ├── tests/test_process.py       Local sanity check for the flattening logic
│   └── Dockerfile
├── processing/          Subscribes to Pub/Sub, validates, writes to BigQuery
│   ├── scripts/subscriber.py       Streaming Pub/Sub pull → validate → BQ insert
│   ├── tests/verify_bigquery.py    Ad hoc query to sanity-check ingested data
│   └── Dockerfile
├── api/                 Public-facing query layer
│   ├── main.py                     FastAPI app (REST + /ask endpoint)
│   ├── db.py                       Parameterized BigQuery queries for REST routes
│   ├── agent.py                    LangChain SQL agent (Gemini via Vertex AI)
│   ├── tests/test_endpoints.py     Manual script to hit a running instance
│   └── Dockerfile
├── dashboard/            Django ops dashboard
│   ├── monitoring/
│   │   ├── models.py               PipelineRun, DataFreshness, ErrorLog
│   │   ├── views.py                POST /api/report-run/ (called by the workers)
│   │   └── admin.py                Admin views with status/freshness badges
│   ├── ops_dashboard/              Django project settings/urls
│   ├── entrypoint.sh                Migrate, ensure superuser, launch gunicorn
│   └── Dockerfile
└── .github/workflows/deploy.yml    Builds & deploys all four services to Cloud Run
```

## Services

### `ingestion`
Downloads the NOAAGlobalTemp gridded temperature anomaly NetCDF file with a retrying `requests` session (handles connection drops and 5xx errors, resumes safely via a `.part` file, and skips the download if a complete file already exists), archives it to a GCS bucket, then opens it with `xarray`, flattens the most recent monthly slice into JSON records, buckets each point into a coarse region (`Northern/Southern/Tropical` × `East/West`, based on latitude/longitude), and publishes the records to Pub/Sub in batches of 500.

Exposed as an HTTP Cloud Function (via `functions-framework`) intended to be triggered by Cloud Scheduler.

### `processing`
A long-running Pub/Sub subscriber (not an HTTP service — it runs a background pull loop, with a minimal HTTP health-check server just to satisfy Cloud Run's startup probe). For each message it validates every record (required fields present, latitude in [-90, 90], longitude in [-180, 180]), splits the batch into valid/rejected, streams the valid rows into BigQuery with `insert_rows_json`, and only ACKs the message after BigQuery confirms the insert — a failed insert triggers a `nack()` so Pub/Sub redelivers.

### `api`
A FastAPI service with three endpoints:
- `GET /api/v1/anomalies/{region}` — raw records for a region, most recent first (parameterized BigQuery query).
- `GET /api/v1/regions/summary` — aggregate stats (avg/max anomaly, row counts, date range) per region.
- `POST /api/v1/ask` — takes a natural-language question, runs it through a LangChain SQL agent (`create_sql_agent`, tool-calling, backed by Gemini through `ChatVertexAI`) against the BigQuery dataset, and returns a plain-English answer.

### `dashboard`
A Django app whose only real feature is `POST /api/report-run/` — an internal, best-effort endpoint that `ingestion` and `processing` call after every run to log outcomes. It tracks:
- **`PipelineRun`** — one row per run (pipeline, status, rows processed/rejected, source file).
- **`DataFreshness`** — last successful run per pipeline, with an `is_stale` check against an expected run frequency.
- **`ErrorLog`** — captured error messages, linked back to the run that produced them.

There's no custom frontend — operators use the Django admin (with color-coded status/freshness badges) to inspect run history. Data is stored in SQLite on the container filesystem, so history resets on redeploy unless a persistent volume/Cloud SQL is added.

## Tech stack

| Layer | Technology |
|---|---|
| Data source | NOAAGlobalTemp gridded NetCDF |
| Storage | Google Cloud Storage (raw landing zone), BigQuery (structured records) |
| Messaging | Google Cloud Pub/Sub |
| Ingestion/processing | Python, `xarray`, `netCDF4`, `pandas`, `numpy` |
| API | FastAPI, LangChain (`langchain`, `langchain-community`, `langchain-google-vertexai`), Gemini via Vertex AI, `sqlalchemy-bigquery` |
| Ops dashboard | Django 6, SQLite, `gunicorn`, `whitenoise` |
| Compute | Google Cloud Run (all four services) |
| Scheduling | Google Cloud Scheduler (triggers `ingestion`) |
| CI/CD | GitHub Actions → Google Cloud Build → Artifact Registry → Cloud Run |

## Deployment

`.github/workflows/deploy.yml` runs on every push to `main`:
1. Authenticates to GCP using a service account key (`GCP_SA_KEY` secret).
2. For each of `ingestion`, `processing`, `api`, and `dashboard`: builds a container image with Cloud Build, tags it with the commit SHA, pushes it to Artifact Registry, and deploys it to Cloud Run.

Target project: `climate-intelligence-prod`, region: `us-central1`.

## Environment variables

Each service reads its config from environment variables (loaded from a local `.env` in dev via `python-dotenv`; `.env` is gitignored). Based on what each service references:

**`ingestion`**
- `NOAA_DATA_URL` — URL of the NOAAGlobalTemp NetCDF file
- `GCS_BUCKET` — bucket for archiving raw downloads
- `GCP_PROJECT_ID`, `PUBSUB_TOPIC`
- `DJANGO_API_URL` — dashboard's `report-run` endpoint (optional; defaults to `http://127.0.0.1:8001/api/report-run/`)

**`processing`**
- `GCP_PROJECT_ID`, `PUBSUB_SUBSCRIPTION`, `BQ_DATASET`, `BQ_TABLE`
- `DJANGO_API_URL` (optional, same default as above)

**`api`**
- `GCP_PROJECT_ID`, `BQ_DATASET`, `BQ_TABLE`
- `VERTEX_LOCATION`, `VERTEX_MODEL` — for the LangChain/Gemini SQL agent

**`dashboard`**
- `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`
- `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_PASSWORD`, `DJANGO_SUPERUSER_EMAIL` — override the defaults baked into `entrypoint.sh` before deploying anywhere real

## Running locally

Each service is self-contained with its own `requirements.txt` and `Dockerfile`. From within a given service directory:

```bash
pip install -r requirements.txt
```

- **`ingestion`**: `python scripts/main.py` runs one full fetch → flatten → publish cycle locally.
- **`processing`**: `python scripts/subscriber.py` starts the Pub/Sub pull loop.
- **`api`**: `uvicorn main:app --reload` (from `api/`), then exercise it with `python tests/test_endpoints.py`.
- **`dashboard`**: `python manage.py migrate && python manage.py runserver` (from `dashboard/`).

Or build/run any service's container directly with its `Dockerfile`.

## Testing

There's no test framework wired in yet — each `tests/` directory holds a standalone script rather than pytest suite:
- `ingestion/tests/test_process.py` — flattens a local NetCDF file and prints sample records, to sanity-check parsing before wiring up Pub/Sub.
- `processing/tests/verify_bigquery.py` — queries BigQuery directly to confirm ingested data looks right (row counts, avg/max anomaly per region).
- `api/tests/test_endpoints.py` — hits a running local API instance and prints responses for each endpoint.

## Notes / known gaps

- The dashboard's `db.sqlite3` lives on the Cloud Run container's ephemeral filesystem — run history won't survive a redeploy or scale-to-zero cycle unless this is moved to a persistent store (e.g. Cloud SQL).
- Region bucketing is a coarse latitude/longitude heuristic (`Northern/Southern/Tropical` × `East/West`), not a real geographic lookup.
- `entrypoint.sh` ships a hardcoded default superuser password; make sure `DJANGO_SUPERUSER_PASSWORD` (and `DJANGO_SECRET_KEY`) are overridden via secrets in any real deployment.
- Reporting to the dashboard is best-effort/fire-and-forget from both `ingestion` and `processing` — a dashboard outage never blocks the actual data pipeline.