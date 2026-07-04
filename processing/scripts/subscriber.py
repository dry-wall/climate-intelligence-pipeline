"""
Subscriber worker: pulls batches from Pub/Sub, validates each record,
streams valid rows into BigQuery, and only ACKs the message after a
successful BigQuery insert — so a crash mid-processing means Pub/Sub
redelivers instead of silently losing data. Reports each batch's
outcome to the Django ops dashboard.
"""
from dotenv import load_dotenv
load_dotenv()

import os
import json
import logging
from concurrent.futures import TimeoutError as FutureTimeoutError

import requests
from google.cloud import pubsub_v1
from google.cloud import bigquery

def start_health_server(port: int = 8080):
    """
    Cloud Run requires the container to listen on $PORT to pass its startup
    probe, even though this worker's real job is a background Pub/Sub pull
    loop, not serving HTTP. This just satisfies that health check.
    """
    import http.server
    import socketserver
    import threading

    class HealthHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):
            pass  # silence per-request logging noise

    server = socketserver.TCPServer(("0.0.0.0", port), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
SUBSCRIPTION_ID = os.environ["PUBSUB_SUBSCRIPTION"]
BQ_DATASET = os.environ["BQ_DATASET"]
BQ_TABLE = os.environ["BQ_TABLE"]
DJANGO_API_URL = os.environ.get("DJANGO_API_URL", "http://127.0.0.1:8001/api/report-run/")

bq_client = bigquery.Client(project=PROJECT_ID)
TABLE_REF = f"{PROJECT_ID}.{BQ_DATASET}.{BQ_TABLE}"

REQUIRED_FIELDS = ["timestamp", "region", "latitude", "longitude"]


def report_to_django(status, rows_processed=0, rows_rejected=0, error_message=None):
    """Best-effort call — a dashboard outage should never break the actual pipeline."""
    try:
        requests.post(DJANGO_API_URL, json={
            "pipeline": "processing",
            "status": status,
            "rows_processed": rows_processed,
            "rows_rejected": rows_rejected,
            "error_message": error_message,
        }, timeout=5)
    except requests.exceptions.RequestException as e:
        logger.warning(f"Could not report to ops dashboard: {e}")


def validate_record(record: dict) -> tuple[bool, str]:
    """Returns (is_valid, reason). Mirrors your BigQuery schema's REQUIRED fields."""
    for field in REQUIRED_FIELDS:
        if record.get(field) is None:
            return False, f"missing required field '{field}'"

    lat, lon = record["latitude"], record["longitude"]
    if not (-90 <= lat <= 90):
        return False, f"latitude {lat} out of range"
    if not (-180 <= lon <= 180):
        return False, f"longitude {lon} out of range"

    return True, ""


def validate_batch(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Splits a batch into (valid_records, rejected_records_with_reasons)."""
    valid, rejected = [], []
    for record in records:
        is_valid, reason = validate_record(record)
        if is_valid:
            valid.append(record)
        else:
            rejected.append({"record": record, "reason": reason})
    return valid, rejected


def insert_into_bigquery(records: list[dict]) -> list[dict]:
    """
    Streams rows into BigQuery. Returns a list of BigQuery-reported errors
    (empty list means every row inserted cleanly).
    """
    if not records:
        return []
    errors = bq_client.insert_rows_json(TABLE_REF, records)
    return errors


def process_message(message: pubsub_v1.subscriber.message.Message) -> None:
    """
    Callback invoked per Pub/Sub message. Only acks after BigQuery
    confirms the insert succeeded.
    """
    try:
        payload = json.loads(message.data.decode("utf-8"))
        records = payload.get("records", [])
        logger.info(f"Received batch of {len(records)} records (message_id={message.message_id})")

        valid_records, rejected = validate_batch(records)

        if rejected:
            logger.warning(f"Rejected {len(rejected)} invalid records:")
            for item in rejected[:5]:
                logger.warning(f"  - {item['reason']}: {item['record']}")

        bq_errors = insert_into_bigquery(valid_records)

        if bq_errors:
            logger.error(f"BigQuery insert errors: {bq_errors}")
            report_to_django(status="FAILURE", rows_processed=0, rows_rejected=len(records),
                              error_message=str(bq_errors))
            message.nack()
            return

        logger.info(f"Inserted {len(valid_records)} records into {TABLE_REF} "
                     f"({len(rejected)} rejected, 0 BigQuery errors)")
        report_to_django(status="SUCCESS", rows_processed=len(valid_records), rows_rejected=len(rejected))
        message.ack()

    except json.JSONDecodeError as e:
        logger.error(f"Malformed message payload, cannot parse JSON: {e}")
        report_to_django(status="FAILURE", error_message=f"Malformed JSON: {e}")
        message.ack()

    except Exception as e:
        logger.exception(f"Unexpected error processing message: {e}")
        report_to_django(status="FAILURE", error_message=str(e))
        message.nack()


def run_subscriber():
    start_health_server(port=int(os.environ.get("PORT", 8080)))

    subscriber = pubsub_v1.SubscriberClient()
    subscription_path = subscriber.subscription_path(PROJECT_ID, SUBSCRIPTION_ID)

    flow_control = pubsub_v1.types.FlowControl(max_messages=10)
    streaming_pull_future = subscriber.subscribe(
        subscription_path, callback=process_message, flow_control=flow_control
    )
    logger.info(f"Listening for messages on {subscription_path}...")

    with subscriber:
        try:
            streaming_pull_future.result()
        except (KeyboardInterrupt, FutureTimeoutError):
            streaming_pull_future.cancel()
            streaming_pull_future.result()
            logger.info("Subscriber stopped.")


if __name__ == "__main__":
    run_subscriber()