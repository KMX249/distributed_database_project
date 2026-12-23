"""
Database access: connection pool, transaction retries and connection failover.

Started from the course template. What we changed:
  * the DSN lists HAProxy first and then every node, so losing HAProxy is
    survivable too
  * run_transaction() decides by SQLSTATE what is safe to retry
  * retries are counted, so the tests can show that they really happen
"""
import os
import random
import threading
import time
from collections import Counter

import psycopg
from psycopg_pool import ConnectionPool

# libpq tries the hosts from left to right: HAProxy, then roach1, roach2, roach3.
DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://root@localhost:26257,localhost:26258,localhost:26259,localhost:26260"
    "/bank?sslmode=disable",
)

MAX_RETRIES = int(os.getenv("DB_MAX_RETRIES", "10"))
BASE_DELAY = 0.05   # seconds
MAX_DELAY = 2.0
STATEMENT_TIMEOUT_S = 10

stats = Counter()
_stats_lock = threading.Lock()


def count(name):
    with _stats_lock:
        stats[name] += 1


pool = ConnectionPool(
    DSN,
    kwargs={
        "connect_timeout": 3,
        # A statement stuck on a dead node is cancelled and retried.
        "options": f"-c statement_timeout={STATEMENT_TIMEOUT_S}s",
        "application_name": "bank-api",
    },
    min_size=6,
    max_size=30,
    timeout=10,
    # Connections are recycled every 20 s, so a node that comes back gets its
    # share of them again soon.
    max_lifetime=20,
    # The template also passed check=ConnectionPool.check_connection. We removed
    # it: when many connections die together, that check waits 1s, 2s, 4s ...
    # between bad ones, and requests hung for over 10 s. See drop_dead_connections().
    open=False,
)
_cleanup_lock = threading.Lock()


def drop_dead_connections():
    """After one connection breaks, test the idle ones and replace the dead ones now."""
    if _cleanup_lock.acquire(blocking=False):   # one thread is enough
        try:
            pool.check()
        finally:
            _cleanup_lock.release()


def open_pool():
    pool.open(wait=True, timeout=30)


def close_pool():
    pool.close()


def retry_reason(exc):
    """
    Return a short label if exc is temporary, or None if it is a real error.

    serialization  40001 (and 40P01): the transaction lost a conflict and was
                   rolled back. Always safe to run again.
    ambiguous      40003: the node died around COMMIT and nobody knows if the
                   commit went through. Safe only because every write we do is
                   idempotent.
    connection     the link broke, the node is shutting down (57P0x), or no
                   connection could be opened. Same rule as ambiguous.
    timeout        57014: statement_timeout fired.
    """
    if not isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)):
        return None
    state = exc.sqlstate
    if state in ("40001", "40P01"):
        return "serialization"
    if state == "40003":
        return "ambiguous"
    if state == "57014":
        return "timeout"
    if state is None or state[:2] in ("08", "53") or state.startswith("57P0"):
        return "connection"
    return None


def run_transaction(fn, max_retries=MAX_RETRIES):
    """
    Run fn(conn) in one SERIALIZABLE transaction and return its result.

    On a temporary error the whole transaction runs again from the start, after
    exponential backoff with full jitter. fn must be idempotent.
    """
    attempt = 0
    while True:
        try:
            with pool.connection() as conn:
                with conn.transaction():
                    result = fn(conn)
            count("committed")
            return result
        except Exception as exc:
            reason = retry_reason(exc)
            if reason is None:
                raise
            attempt += 1
            count(f"retry_{reason}")
            if attempt > max_retries:
                count("gave_up")
                raise
            if reason in ("connection", "ambiguous"):
                drop_dead_connections()
            delay = min(MAX_DELAY, BASE_DELAY * 2 ** attempt)
            time.sleep(random.uniform(0, delay))
