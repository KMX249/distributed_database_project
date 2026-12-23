"""
Show where the data lives: for each table, how many ranges there are, which node
leads them (leaseholder) and which nodes hold copies.

  python -m bench.distribution
"""
from app import db
from app.init_db import DISTRIBUTED

from .common import save


def spread(conn, table):
    one = lambda sql: dict(conn.execute(sql).fetchall())
    ranges = f"[SHOW RANGES FROM {table} WITH DETAILS]"
    return {
        "ranges": conn.execute(f"SELECT count(*) FROM {ranges}").fetchone()[0],
        "leaseholders": one(f"SELECT lease_holder, count(*) FROM {ranges} GROUP BY 1 ORDER BY 1"),
        "replicas": one(f"SELECT node, count(*) FROM (SELECT unnest(replicas) AS node FROM {ranges}) AS r GROUP BY 1 ORDER BY 1"),
    }


def main():
    db.open_pool()
    out = {}
    for target in DISTRIBUTED:
        kind = "INDEX" if "@" in target else "TABLE"
        out[target] = db.run_transaction(lambda conn: spread(conn, f"{kind} {target}"))
        d = out[target]
        print(f"  {target}: {d['ranges']} ranges, leaseholders {d['leaseholders']}, copies {d['replicas']}")
    db.close_pool()
    save("distribution", out)


if __name__ == "__main__":
    main()
