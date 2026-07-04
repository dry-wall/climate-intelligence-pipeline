"""
Loads the NetCDF file with xarray, flattens it into normalized JSON records,
and publishes them as batches to Pub/Sub.
"""
from dotenv import load_dotenv
load_dotenv()

import os
import json
import logging
from pathlib import Path

import xarray as xr
import numpy as np
from google.cloud import pubsub_v1

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
TOPIC_ID = os.environ["PUBSUB_TOPIC"]

# Coarse region buckets based on latitude bands — replace with a proper
# geo-lookup later if you need country-level granularity.
def latlon_to_region(lat: float, lon: float) -> str:
    if lat >= 23.5:
        band = "Northern"
    elif lat <= -23.5:
        band = "Southern"
    else:
        band = "Tropical"
    hemi = "East" if lon >= 0 else "West"
    return f"{band}-{hemi}"


def flatten_to_records(nc_path: Path, months_back: int = 1) -> list[dict]:
    """
    Opens the NetCDF file with xarray and flattens the most recent
    time slice(s) into normalized JSON records ready for BigQuery.
    """
    logger.info(f"Opening {nc_path} with xarray")
    ds = xr.open_dataset(nc_path, drop_variables=["time_bnds"])

    recent = ds["air"].isel(time=slice(-months_back, None))

    records = []
    for t in recent.time.values:
        slice_2d = recent.sel(time=t)
        df = slice_2d.to_dataframe().reset_index()
        df = df.dropna(subset=["air"])

        timestamp_str = np.datetime_as_string(t, unit="s") + "Z"

        for _, row in df.iterrows():
            lat = float(row["lat"])
            lon_raw = float(row["lon"])
            lon = lon_raw - 360 if lon_raw > 180 else lon_raw  # normalize to -180..180

            records.append({
                "timestamp": timestamp_str,
                "region": latlon_to_region(lat, lon),
                "latitude": lat,
                "longitude": lon,
                "temperature_anomaly": float(row["air"]),
            })

    ds.close()
    logger.info(f"Flattened {len(records)} records from {months_back} month(s)")
    return records


def publish_batch(records: list[dict], batch_size: int = 500) -> int:
    """Publishes records to Pub/Sub in batches, one message per batch."""
    publisher = pubsub_v1.PublisherClient()
    topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID)

    published = 0
    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        payload = json.dumps({"records": batch}).encode("utf-8")
        future = publisher.publish(topic_path, payload)
        future.result(timeout=30)  # block until ack'd so failures surface here
        published += len(batch)
        logger.info(f"Published batch of {len(batch)} records ({published}/{len(records)})")

    return published


def run_process(nc_path: Path, months_back: int = 1) -> int:
    records = flatten_to_records(nc_path, months_back=months_back)
    if not records:
        logger.warning("No records to publish")
        return 0
    return publish_batch(records)


if __name__ == "__main__":
    import sys
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if not path:
        raise SystemExit("Usage: python process_and_publish.py <path_to_nc_file>")
    run_process(path)