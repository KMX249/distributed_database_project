"""
Stress test: kill a node while clients keep sending transfers, then bring it back.

  python -m bench.node_failure --node roach2 --seconds 90 --kill-at 20 --start-at 55
  python -m bench.node_failure --node haproxy --seconds 45 --kill-at 10 --start-at 25
"""
import argparse
import random
import threading
import time
import uuid
from collections import Counter

from .common import (NODES, account_ids, check, common_checks, docker, get, node_metrics, percentile, save,
                     send_transfer, stats_delta)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--node", default="roach2")
    p.add_argument("--workers", type=int, default=24)
    p.add_argument("--seconds", type=int, default=90)
    p.add_argument("--kill-at", type=int, default=20)
    p.add_argument("--start-at", type=int, default=55)
    a = p.parse_args()

    accounts = account_ids()
    print(f"node failure: {a.workers} workers, {a.seconds}s, kill {a.node} at {a.kill_at}s, back at {a.start_at}s")
    results, acked, samples, lock = [], [], [], threading.Lock()
    stats_before, books_before = get("/stats"), get("/audit")
    t0 = time.time()
    now = lambda: time.time() - t0

    def worker(seed):
        rnd = random.Random(1000 + seed)
        while now() < a.seconds:
            source, target = rnd.sample(accounts, 2)
            key = str(uuid.uuid4())
            status, seconds, resends = send_transfer(source, target, f"{rnd.uniform(1, 20):.2f}", key)
            with lock:
                results.append((now(), status, seconds, resends))
                if status in (200, 201):
                    acked.append(key)

    def sampler():
        """Once a second, how many SQL statements did each node run?"""
        last, last_t = node_metrics(1), now()
        while now() < a.seconds:
            time.sleep(1)
            cur, t = node_metrics(1), now()
            row = {"t": round(t, 1)}
            for name in cur:
                if cur[name] is None:
                    row[name] = 0
                elif last[name] is None:
                    row[name] = None                    # just came back, no earlier value to compare with
                else:
                    diff = cur[name]["sql_queries"] - last[name]["sql_queries"]
                    row[name] = round(max(0, diff) / (t - last_t), 1)   # counters restart at 0 with the node
            samples.append(row)
            last, last_t = cur, t

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(a.workers)]
    threads.append(threading.Thread(target=sampler))
    [t.start() for t in threads]
    time.sleep(max(0, a.kill_at - now()))
    killed = now()
    docker("kill", a.node)
    time.sleep(max(0, a.start_at - now()))
    restarted = now()
    docker("start", a.node)
    [t.join() for t in threads]

    delta = stats_delta(stats_before, get("/stats"))
    books = get("/audit")
    applied = books["transfers"] - books_before["transfers"]
    status = Counter(r[1] for r in results)
    per_second = [sum(1 for r in results if int(r[0]) == s) for s in range(a.seconds)]
    longest = max(r[2] for r in results)
    # Longest time with no finished transfer at all
    times = sorted(r[0] for r in results)
    gap = max((b - x for x, b in zip(times, times[1:])), default=0)

    phases = {}
    for name, lo, hi in (("before", 0, killed), ("down", killed, restarted), ("back", restarted, a.seconds)):
        part = [r for r in results if lo <= r[0] < hi]
        lat = [r[2] * 1000 for r in part]
        phases[name] = {"seconds": round(hi - lo, 1), "transfers": len(part), "per_second": round(len(part) / (hi - lo), 1),
                        "p50_ms": round(percentile(lat, 50), 1), "p99_ms": round(percentile(lat, 99), 1)}
        print(f"  {name:10} {phases[name]}")
    print(f"  HTTP status: {dict(status)}   database layer: {delta}")
    print(f"  longest pause {gap:.1f}s, slowest single transfer {longest:.1f}s, "
          f"client resends {sum(r[3] for r in results)}")

    checks = common_checks(status, len(acked), applied, books) + [
        check("transfers went on while it was down", phases["down"]["transfers"] > 0,
              f"{phases['down']['transfers']} transfers"),
    ]
    if a.node in NODES:
        tail = [s[a.node] for s in samples[-8:] if s[a.node] is not None]
        checks.append(check(f"{a.node} is serving SQL again at the end", bool(tail) and max(tail) > 0))
    save("node_failure" if a.node in NODES else "haproxy_failure", {
        "node": a.node, "workers": a.workers, "seconds": a.seconds, "killed_at": round(killed, 1),
        "restarted_at": round(restarted, 1), "status": dict(status), "db_stats": delta, "phases": phases,
        "longest_pause_s": round(gap, 2), "slowest_s": round(longest, 2),
        "client_resends": sum(r[3] for r in results), "per_second": per_second, "node_sql_per_second": samples,
        "checks": checks,
    })


if __name__ == "__main__":
    main()
