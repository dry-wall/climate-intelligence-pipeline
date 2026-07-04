"""
Entrypoint that Cloud Scheduler hits via HTTP POST to trigger the full
ingestion -> processing -> publish sequence in one Cloud Run invocation.
Also reports each run's outcome to the Django ops dashboard.
"""
from dotenv import load_dotenv
load_dotenv()

import os
import logging
import functions_framework
import requests
from flask import jsonify

from fetch_noaa import run_fetch
from process_and_publish import run_process

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

DJANGO_API_URL = os.environ.get("DJANGO_API_URL", "http://127.0.0.1:8001/api/report-run/")


def report_to_django(status, rows_processed=0, rows_rejected=0, source_file="", error_message=None):
    """Best-effort call — a dashboard outage should never break the actual pipeline."""
    try:
        requests.post(DJANGO_API_URL, json={
            "pipeline": "ingestion",
            "status": status,
            "rows_processed": rows_processed,
            "rows_rejected": rows_rejected,
            "source_file": source_file,
            "error_message": error_message,
        }, timeout=5)
    except requests.exceptions.RequestException as e:
        logger.warning(f"Could not report to ops dashboard: {e}")


@functions_framework.http
def ingest(request):
    nc_path = None
    try:
        nc_path = run_fetch()
        published_count = run_process(nc_path, months_back=1)
        nc_path.unlink(missing_ok=True)

        report_to_django(
            status="SUCCESS",
            rows_processed=published_count,
            source_file=str(nc_path.name),
        )

        return jsonify({
            "status": "success",
            "records_published": published_count,
        }), 200

    except Exception as e:
        logger.exception("Ingestion pipeline failed")
        report_to_django(
            status="FAILURE",
            source_file=str(nc_path.name) if nc_path else "",
            error_message=str(e),
        )
        return jsonify({"status": "error", "message": str(e)}), 500


if __name__ == "__main__":
    app_result = ingest(None)
    print(app_result)