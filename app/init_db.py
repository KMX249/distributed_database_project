"""
Create the database, tables and sample data:  python -m app.init_db
Safe to run again; add --reset to drop everything first.
"""
import re
import sys
import time
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

from .db import DSN

SQL_DIR = Path(__file__).resolve().parent.parent / "db"

# A new table is one range on one node. We cut each of these into SPLIT_PIECES
# ranges up front (UUIDs are evenly spread, so equal slices of the first hex digit
# are equal slices of the data) and scatter them over the nodes.
SPLIT_PIECES = 8
DISTRIBUTED = ["accounts", "transfers", "ledger_entries", "ledger_entries@one_entry_per_side"]


def statements(filename):
    text = re.sub(r"--[^\n]*", "", (SQL_DIR / filename).read_text(encoding="utf-8"))
    return [s.strip() for s in text.split(";") if s.strip()]


def split_points(pieces=SPLIT_PIECES):
    return [f"{i * 16 // pieces:x}0000000-0000-0000-0000-000000000000" for i in range(1, pieces)]


def distribute(conn):
    values = ", ".join(f"('{p}')" for p in split_points())
    for target in DISTRIBUTED:
        kind = "INDEX" if "@" in target else "TABLE"
        conn.execute(f"ALTER {kind} {target} SPLIT AT VALUES {values}")
        if kind == "TABLE":
            conn.execute(f"ALTER TABLE {target} SCATTER")


def wait_for_cluster(seconds=120):
    deadline = time.time() + seconds
    while True:
        try:
            return psycopg.connect(make_conninfo(DSN, dbname="defaultdb"), autocommit=True, connect_timeout=3)
        except psycopg.OperationalError:
            if time.time() > deadline:
                raise
            time.sleep(1)


def wait_for_replication(conn, seconds=300):
    """A new cluster starts with 1 copy of everything. Wait until it is 3."""
    deadline = time.time() + seconds
    while True:
        missing = conn.execute("SELECT count(*) FROM crdb_internal.ranges_no_leases "
                               "WHERE array_length(replicas, 1) < 3").fetchone()[0]
        if missing == 0:
            return
        if time.time() > deadline:
            raise SystemExit(f"{missing} ranges still have fewer than 3 replicas. Are all 3 nodes up?")
        print(f"  waiting for replication, {missing} ranges left")
        time.sleep(5)


def main():
    print("connecting ...")
    with wait_for_cluster() as conn:
        if "--reset" in sys.argv:
            conn.execute("DROP DATABASE IF EXISTS bank CASCADE")
        conn.execute("CREATE DATABASE IF NOT EXISTS bank")
    with psycopg.connect(DSN, autocommit=True) as conn:
        for stmt in statements("schema.sql"):
            conn.execute(stmt)
        print("schema created")
        wait_for_replication(conn)
        distribute(conn)
        wait_for_replication(conn)
        print("tables split and scattered over the nodes")
        for stmt in statements("seed.sql"):
            conn.execute(stmt)
        n = conn.execute("SELECT count(*) FROM accounts").fetchone()[0]
        print(f"ready, {n} accounts")


if __name__ == "__main__":
    main()
