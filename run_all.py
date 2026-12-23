"""
Do everything in one go (about 6 minutes):  python scripts/run_all.py

Starts the cluster, creates the tables, starts the API, runs all the tests and
builds docs/report.pdf from the real results.
"""
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
API = "http://127.0.0.1:8000"


def step(title, *cmd, required=True):
    print(f"\n=== {title}", flush=True)
    done = subprocess.run(cmd, cwd=ROOT)
    if done.returncode and required:
        raise SystemExit(f"step failed: {title}")
    if done.returncode:
        print(f"  (skipped, the report just leaves this part out: {title})")


def api_up():
    try:
        return requests.get(API + "/health", timeout=5).ok
    except requests.RequestException:
        return False


def main():
    py = sys.executable
    if api_up():
        raise SystemExit("Something already runs on port 8000. Stop it first.")
    for old in (ROOT / "results").glob("*.json"):
        old.unlink()
    step("Unit tests", py, "-m", "pytest", "-q")
    step("Start the cluster", "docker", "compose", "up", "-d")
    step("Create a fresh database", py, "-m", "app.init_db", "--reset")

    print("\n=== Start the API", flush=True)
    api = subprocess.Popen([py, "-m", "uvicorn", "app.api:app", "--port", "8000", "--log-level", "warning"], cwd=ROOT)
    try:
        for _ in range(60):
            if api_up():
                break
            time.sleep(1)
        else:
            raise SystemExit("the API did not start")
        step("Load test", py, "-m", "bench.load_test", "--workers", "32", "--seconds", "60")
        step("Where the data lives", py, "-m", "bench.distribution", required=False)
        step("Stress test: concurrent inserts", py, "-m", "bench.concurrent_inserts")
        step("Stress test: a node goes down", py, "-m", "bench.node_failure", "--node", "roach2")
        step("Stress test: HAProxy goes down", py, "-m", "bench.node_failure", "--node", "haproxy",
             "--seconds", "45", "--kill-at", "10", "--start-at", "25")
    finally:
        api.terminate()
        api.wait()
    step("Build the report", py, "scripts/make_report.py")
    print("\nDone. Read docs/report.pdf. The cluster is still up; stop it with: docker compose down")


if __name__ == "__main__":
    main()
