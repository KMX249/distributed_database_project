"""
Load test: many clients send random transfers for a while, then we look at how
much work each node did.

  python -m bench.load_test --workers 32 --seconds 60
"""
import argparse
import random
import threading
import time
import uuid
from collections import Counter

from .common import (account_ids, check, common_checks, get, node_metrics, percentile, save, send_transfer,
                     stats_delta)

DUPLICATE_RATE = 0.05   # share of transfers sent twice, as if the answer was lost


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--workers", type=int, default=32)
    p.add_argument("--seconds", type=int, default=60)
    a = p.parse_args()

    accounts = account_ids()
    print(f"load test: {a.workers} workers, {a.seconds}s, {len(accounts)} accounts")
    results, lock = [], threading.Lock()
    acked = set()
    nodes_before, stats_before, books_before = node_metrics(), get("/stats"), get("/audit")
    start = time.time()

    def worker(seed):
        rnd = random.Random(seed)
        mine, keys = [], []
        while time.time() - start < a.seconds:
            source, target = rnd.sample(accounts, 2)
            amount = f"{rnd.uniform(1, 50):.2f}"
            key = str(uuid.uuid4())
            for _ in range(2 if rnd.random() < DUPLICATE_RATE else 1):
                status, seconds, resends = send_transfer(source, target, amount, key)
                mine.append((time.time() - start, status, seconds, resends))
            if status in (200, 201):
                keys.append(key)
        with lock:
            results.extend(mine)
            acked.update(keys)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(a.workers)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    elapsed = time.time() - start

    nodes_after, books = node_metrics(), get("/audit")
    delta = stats_delta(stats_before, get("/stats"))
    status = Counter(r[1] for r in results)
    lat = [r[2] * 1000 for r in results]
    nodes = {}
    for name in nodes_after:
        before, after = nodes_before[name], nodes_after[name]
        if before and after:
            nodes[name] = {"sql_queries": after["sql_queries"] - before["sql_queries"],
                           "kv_batches": after["kv_batches"] - before["kv_batches"],
                           "leaseholders": after["leaseholders"]}
    applied = books["transfers"] - books_before["transfers"]

    print(f"  {len(results)} requests, {len(results) / elapsed:.0f}/s, "
          f"p50 {percentile(lat, 50):.0f} ms, p95 {percentile(lat, 95):.0f} ms, p99 {percentile(lat, 99):.0f} ms")
    print(f"  HTTP status: {dict(status)}   database layer: {delta}")
    for name, n in nodes.items():
        share = 100 * n["sql_queries"] / max(1, sum(x["sql_queries"] for x in nodes.values()))
        print(f"  {name}: {n['sql_queries']:.0f} SQL statements ({share:.0f}%), "
              f"{n['kv_batches']:.0f} KV batches, leaseholder of {n['leaseholders']:.0f} ranges")

    total = sum(n["sql_queries"] for n in nodes.values())
    checks = common_checks(status, len(acked), applied, books) + [
        check("every node ran at least 20% of the SQL",
              len(nodes) == 3 and all(n["sql_queries"] >= 0.2 * total for n in nodes.values())),
    ]
    save("load_test", {
        "workers": a.workers, "accounts": len(accounts), "duplicate_rate": DUPLICATE_RATE, "seconds": round(elapsed, 1), "requests": len(results),
        "per_second": round(len(results) / elapsed, 1),
        "p50_ms": round(percentile(lat, 50), 1), "p95_ms": round(percentile(lat, 95), 1),
        "p99_ms": round(percentile(lat, 99), 1), "status": dict(status), "db_stats": delta,
        "nodes": nodes, "checks": checks,
    })


if __name__ == "__main__":
    main()
