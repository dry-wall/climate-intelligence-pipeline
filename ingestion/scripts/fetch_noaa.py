"""
Downloads the NOAAGlobalTemp gridded NetCDF file and archives it to GCS.
Resilient to flaky connections: retries with backoff, resumes/skips completed
downloads, and uses GCS's built-in retry for uploads.
"""
import os
import logging
from pathlib import Path
from datetime import datetime, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from google.cloud import storage
from google.cloud.storage.retry import DEFAULT_RETRY

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

NOAA_URL = os.environ["NOAA_DATA_URL"]
GCS_BUCKET = os.environ["GCS_BUCKET"]
LOCAL_RAW_DIR = Path(__file__).parent.parent / "data" / "raw"


def make_session() -> requests.Session:
    """A requests session that retries on connection drops and 5xx errors."""
    session = requests.Session()
    retry_strategy = Retry(
        total=5,
        backoff_factor=2,          # 2s, 4s, 8s, 16s, 32s between retries
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def download_netcdf(url: str, dest_path: Path, max_attempts: int = 4) -> Path:
    """
    Stream-download the NetCDF file to disk, writing to a .part file first
    so a half-finished download is never mistaken for a complete one.
    Skips the download entirely if a complete file already exists.
    """
    if dest_path.exists():
        logger.info(f"{dest_path.name} already exists locally, skipping download")
        return dest_path

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    session = make_session()

    for attempt in range(1, max_attempts + 1):
        try:
            logger.info(f"Downloading {url} (attempt {attempt}/{max_attempts})")
            with session.get(url, stream=True, timeout=(10, 60)) as r:
                r.raise_for_status()
                with open(part_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 1024):  # 1MB chunks
                        if chunk:
                            f.write(chunk)

            part_path.rename(dest_path)
            size_mb = dest_path.stat().st_size / (1024 * 1024)
            logger.info(f"Downloaded {dest_path.name} ({size_mb:.1f} MB)")
            return dest_path

        except (requests.exceptions.SSLError,
                requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError) as e:
            logger.warning(f"Attempt {attempt} failed: {e}")
            if part_path.exists():
                part_path.unlink()  # don't leave a corrupt partial file behind
            if attempt == max_attempts:
                raise
            wait = 2 ** attempt
            logger.info(f"Retrying in {wait}s...")
            import time
            time.sleep(wait)


def upload_to_gcs(local_path: Path, bucket_name: str, blob_name: str) -> str:
    """Archive the raw file to the GCS landing zone bucket, with GCS's built-in
    retry policy for transient network errors during the resumable upload."""
    client = storage.Client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(blob_name)

    # Smaller chunk size = more checkpoints = less data lost per retry
    blob.chunk_size = 5 * 1024 * 1024  # 5MB chunks

    blob.upload_from_filename(str(local_path), retry=DEFAULT_RETRY, timeout=300)

    gcs_uri = f"gs://{bucket_name}/{blob_name}"
    logger.info(f"Archived raw file to {gcs_uri}")
    return gcs_uri


def run_fetch() -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    local_file = LOCAL_RAW_DIR / f"air.mon.anom_{timestamp}.nc"

    download_netcdf(NOAA_URL, local_file)

    blob_name = f"raw/noaaglobaltemp/{local_file.name}"
    upload_to_gcs(local_file, GCS_BUCKET, blob_name)

    return local_file


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    run_fetch()