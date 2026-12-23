"""Shared pieces for the load and stress tests."""
import hashlib
import json
import re
import subprocess
import time
import uuid
from decimal import Decimal
from pathlib import Path

import requests

from app.client import send

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
NODES = {
    "roach1": "http://127.0.0.1:8080",
    "roach2": "http://127.0.0.1:8081",
    "roach3": "http://127.0.0.1:8082",
}


def send_transfer(source, target, amount, key=None, tries=8):
    """POST /transfers like a careful client. Returns (status, seconds, resends); status 0 = no answer."""
    key = key or str(uuid.uuid4())
    body = {"from_account": source, "to_account": target, "amount": str(amount)}
    start = time.perf_counter()
    r, resends = send("POST", "/transfers", key, tries=tries, json=body)
    return (r.status_code if r is not None else 0), time.perf_counter() - start, resends


def new_account(balance, name="Stress test"):
    key = str(uuid.uuid4())
    r, _ = send("POST", "/accounts", key, json={"full_name": name, "email": f"{key}@bank.test",
                                                  "opening_balance": str(balance)})
    r.raise_for_status()
    return key


def get(path):
    r, _ = send("GET", path)
    r.raise_for_status()
    return r.json()


def balance(account):
    return Decimal(get(f"/accounts/{account}")["balance"])


def account_ids():
    """The 200 accounts from seed.sql (not the ones other tests opened)."""
    seeded = (uuid.UUID(hashlib.md5(f"account-{i}".encode()).hexdigest()) for i in range(1, 201))
    return [str(a) for a in seeded]


def stats_delta(before, after):
    return {k: v - before.get(k, 0) for k, v in sorted(after.items()) if v - before.get(k, 0)}


METRICS = {
    "sql_queries": "sql_query_count",     # statements from clients this node ran as gateway
    "kv_batches": "exec_success",         # reads and writes its storage layer served
    "leaseholders": "replicas_leaseholders",
}


def node_metrics(timeout=2):
    """Read each node's own Prometheus page. A node that is down gives None."""
    out = {}
    for name, url in NODES.items():
        try:
            text = requests.get(url + "/_status/vars", timeout=timeout).text
        except requests.RequestException:
            out[name] = None
            continue
        out[name] = {
            label: sum(float(m) for m in re.findall(rf"^{metric}(?:{{[^}}]*}})? (\S+)", text, re.M))
            for label, metric in METRICS.items()
        }
    return out


def docker(*args):
    print("  $ docker compose", *args)
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True)


def percentile(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p / 100))] if values else 0.0


def save(name, data):
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    print(f"  saved {path.relative_to(ROOT)}")


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f": {detail}" if detail else ""))
    return {"check": label, "ok": bool(ok), "detail": str(detail)}


def common_checks(status, acked, applied, books):
    """The three checks every traffic test makes. status is a Counter of HTTP codes."""
    return [
        check("no request failed for good", not any(s == 0 or s >= 500 for s in status), dict(status)),
        check("each accepted transfer applied exactly once", applied == acked,
              f"{acked} accepted, {applied} in the database"),
        check("the books balance", books["ok"], f"total {books['total_balance']}"),
    ]
