"""Quick sanity check: query BigQuery to confirm ingested data looks right."""
import os
from dotenv import load_dotenv
load_dotenv()
from google.cloud import bigquery

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
BQ_DATASET = os.environ["BQ_DATASET"]
BQ_TABLE = os.environ["BQ_TABLE"]

client = bigquery.Client(project=PROJECT_ID)

query = f"""
    SELECT
        region,
        COUNT(*) AS row_count,
        ROUND(AVG(temperature_anomaly), 2) AS avg_anomaly,
        ROUND(MAX(temperature_anomaly), 2) AS max_anomaly,
        MIN(timestamp) AS earliest,
        MAX(timestamp) AS latest
    FROM `{PROJECT_ID}.{BQ_DATASET}.{BQ_TABLE}`
    GROUP BY region
    ORDER BY row_count DESC
"""

if __name__ == "__main__":
    results = client.query(query).result()
    for row in results:
        print(dict(row))