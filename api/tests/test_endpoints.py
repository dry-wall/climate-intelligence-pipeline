"""Simple script to hit the running API and print results — not pytest, just a quick check."""
import requests

BASE_URL = "http://127.0.0.1:8000"

def test_health():
    r = requests.get(f"{BASE_URL}/")
    print("Health:", r.status_code, r.json())

def test_anomalies():
    r = requests.get(f"{BASE_URL}/api/v1/anomalies/Northern-East", params={"limit": 5})
    print("Anomalies:", r.status_code)
    print(r.json())

def test_summary():
    r = requests.get(f"{BASE_URL}/api/v1/regions/summary")
    print("Summary:", r.status_code)
    print(r.json())

def test_ask():
    r = requests.post(f"{BASE_URL}/api/v1/ask", json={
        "question": "Which region had the highest average temperature anomaly?"
    })
    print("Ask:", r.status_code)
    print(r.json())

if __name__ == "__main__":
    test_health()
    test_anomalies()
    test_summary()
    test_ask()