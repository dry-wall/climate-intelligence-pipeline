"""
Direct, predefined BigQuery queries backing the REST endpoints.
No natural language involved here — just parameterized SQL for speed and predictability.
"""
from dotenv import load_dotenv
load_dotenv()

import os
from google.cloud import bigquery

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
BQ_DATASET = os.environ["BQ_DATASET"]
BQ_TABLE = os.environ["BQ_TABLE"]
TABLE_REF = f"{PROJECT_ID}.{BQ_DATASET}.{BQ_TABLE}"

bq_client = bigquery.Client(project=PROJECT_ID)


def get_anomalies_by_region(region: str, limit: int = 100) -> list[dict]:
    """
    Query anomalies for a specific region. Filtering on `region` lets BigQuery
    skip clustered blocks that don't match, keeping this fast and cheap.
    """
    query = f"""
        SELECT timestamp, region, latitude, longitude, temperature_anomaly
        FROM `{TABLE_REF}`
        WHERE region = @region
        ORDER BY timestamp DESC
        LIMIT @limit
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("region", "STRING", region),
            bigquery.ScalarQueryParameter("limit", "INT64", limit),
        ]
    )
    results = bq_client.query(query, job_config=job_config).result()
    return [dict(row) for row in results]


def get_region_summary() -> list[dict]:
    """Aggregate stats per region — powers a quick overview endpoint."""
    query = f"""
        SELECT
            region,
            COUNT(*) AS row_count,
            ROUND(AVG(temperature_anomaly), 3) AS avg_anomaly,
            ROUND(MAX(temperature_anomaly), 3) AS max_anomaly,
            MIN(timestamp) AS earliest,
            MAX(timestamp) AS latest
        FROM `{TABLE_REF}`
        GROUP BY region
        ORDER BY avg_anomaly DESC
    """
    results = bq_client.query(query).result()
    return [dict(row) for row in results]