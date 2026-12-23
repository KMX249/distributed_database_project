"""
Stress test: many insertions at the same moment. The cases are listed in CASES.

  python -m bench.concurrent_inserts --workers 50
"""
import argparse
import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app import db
from .common import balance, check, get, new_account, save, send_transfer, stats_delta

WORKERS, REQUESTS = 50, 500
# (case, what could go wrong). {w} = clients, {n} = requests.
CASES = [
    ("A. {n} new accounts opened at once", "Some inserts get lost"),
    ("B. {n} transfers of 1.00 between the same two accounts", "Two transfers read the same balance and one update is lost"),
    ("C. One transfer sent {w} times at once with one key", "The money moves more than once"),
    ("D. {w} withdrawals of 10.00 from an account holding 100.00", "The balance goes below zero"),
    ("E. Two transactions read the same row, then both write", "One overwrites the other. This one always causes a 40001"),
]


def all_at_once(workers, jobs):
    """Run the jobs in threads that all wait at a barrier and start together."""
    barrier = threading.Barrier(workers)

    def run(chunk):
        barrier.wait()
        return [job() for job in chunk]

    with ThreadPoolExecutor(workers) as ex:
        return [r for rs in ex.map(run, [jobs[i::workers] for i in range(workers)]) for r in rs]


def forced_conflict():
    """
    Two transactions read the same balance, wait for each other, then both write.
    There is no FOR UPDATE here, so SERIALIZABLE has to reject one of them.
    """
    account = uuid.UUID(new_account(100))
    barrier = threading.Barrier(2)
    attempts = Counter()

    def deposit(name):
        def tx(conn):
            attempts[name] += 1
            old = conn.execute("SELECT balance FROM accounts WHERE id = %s", (account,)).fetchone()[0]
            if attempts[name] == 1:
                barrier.wait(30)
            conn.execute("UPDATE accounts SET balance = %s, opening_balance = %s WHERE id = %s",
                         (old + 10, old + 10, account))
        db.run_transaction(tx)

    db.open_pool()
    before = dict(db.stats)
    threads = [threading.Thread(target=deposit, args=(n,)) for n in ("first", "second")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    delta = stats_delta(before, dict(db.stats))
    db.close_pool()
    return balance(account), dict(attempts), delta


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--workers", type=int, default=WORKERS)
    p.add_argument("--requests", type=int, default=REQUESTS)
    a = p.parse_args()
    w, n = a.workers, a.requests
    checks, before = [], get("/stats")

    print(CASES[0][0].format(w=w, n=n))
    ids = all_at_once(w, [lambda: new_account(0)] * n)
    checks.append(check("A. all accounts created", len(set(ids)) == n, f"{len(set(ids))} of {n}"))

    print(CASES[1][0].format(w=w, n=n))
    source, target = new_account(n), new_account(0)
    got = Counter(r[0] for r in all_at_once(w, [lambda: send_transfer(source, target, 1)] * n))
    checks.append(check("B. no lost update", got[201] == n and balance(source) == 0 and balance(target) == n,
                        f"HTTP {dict(got)}, balances {balance(source)} and {balance(target)}"))

    print(CASES[2][0].format(w=w, n=n))
    source, target, key = new_account(1000), new_account(0), str(uuid.uuid4())
    got = Counter(r[0] for r in all_at_once(w, [lambda: send_transfer(source, target, 100, key)] * w))
    checks.append(check("C. applied exactly once", got[201] == 1 and got[200] == w - 1 and balance(target) == 100,
                        f"HTTP {dict(got)}, money moved {balance(target)}"))

    print(CASES[3][0].format(w=w, n=n))
    source, target = new_account(100), new_account(0)
    got = Counter(r[0] for r in all_at_once(w, [lambda: send_transfer(source, target, 10)] * w))
    checks.append(check("D. no overdraft", got[201] == 10 and got[422] == w - 10 and balance(source) == 0,
                        f"HTTP {dict(got)}, balance left {balance(source)}"))

    print(CASES[4][0].format(w=w, n=n))
    final, attempts, retry_stats = forced_conflict()
    checks.append(check("E. 40001 was retried and both deposits count",
                        final == Decimal(120) and retry_stats.get("retry_serialization", 0) >= 1,
                        f"attempts {attempts}, retries {retry_stats.get('retry_serialization', 0)}, balance {final}"))

    books = get("/audit")
    checks.append(check("the books balance", books["ok"]))
    delta = stats_delta(before, get("/stats"))
    print(f"  database layer of the API: {delta}")
    save("concurrent_inserts", {"workers": w, "requests": n, "db_stats": delta,
                                "conflict_stats": retry_stats, "checks": checks})


if __name__ == "__main__":
    main()
