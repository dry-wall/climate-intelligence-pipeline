"""Run this locally before wiring up Pub/Sub, to sanity-check the xarray flattening."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from process_and_publish import flatten_to_records

def test_flatten(nc_path):
    records = flatten_to_records(Path(nc_path), months_back=1)
    print(f"Total records: {len(records)}")
    print("Sample record:", records[0])
    print("Sample record:", records[-1])

if __name__ == "__main__":
    test_flatten(sys.argv[1])