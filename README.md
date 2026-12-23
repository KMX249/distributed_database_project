# Bank transfers on CockroachDB

Final project for Distributed Database Systems, Fall 2026, Alexandria University.

A small bank with a REST API and a CLI, on a 3-node CockroachDB v23.1 cluster behind HAProxy. Transfers are retried when they conflict, are never applied twice, and keep working when a node dies.

The full write-up is in [docs/report.pdf](docs/report.pdf), the schema in [db/schema.sql](db/schema.sql) and the ERD below.

![ERD](docs/erd.png)

## Run everything

You need Docker (running) and Python 3.10 or newer. Give Docker at least 4 GB of memory.

```
python -m venv .venv
.venv\Scripts\activate            # Linux and Mac: source .venv/bin/activate
pip install -r requirements.txt
python scripts/run_all.py
```

It takes around 6 minutes. It starts the cluster, creates the data, runs the load and stress tests, and builds `docs/report.pdf` from the results. Write the team names and the repo link in `team.json` first so they show in the report.

## Run it step by step

```
docker compose up -d
python -m app.init_db                       # add --reset to start clean
uvicorn app.api:app --port 8000             # keep it open, use a second terminal
```

```
python -m app.cli accounts
python -m app.cli send FROM_ID TO_ID 25.50 --note rent
python -m app.cli history FROM_ID
python -m app.cli audit
```

| Page | Address |
|---|---|
| API docs | http://localhost:8000/docs |
| CockroachDB console, one per node | http://localhost:8080, 8081, 8082 |
| HAProxy status | http://localhost:8404 |

## Tests

```
python -m pytest                                    # retry rules, client, API, no database needed
python -m bench.load_test --workers 32 --seconds 60
python -m bench.concurrent_inserts
python -m bench.distribution                        # ranges, leaders and copies per node
python -m bench.node_failure --node roach2
python -m bench.node_failure --node haproxy --seconds 45 --kill-at 10 --start-at 25
python scripts/make_report.py                       # rebuild the report
```

To show the failover by hand, start the load test and run `docker compose kill roach2`, then `docker compose start roach2`.

## Files

```
docker-compose.yml     3 nodes and HAProxy
haproxy/haproxy.cfg    health checks and balancing
db/schema.sql          tables, constraints, indexes
db/seed.sql            200 accounts to play with
app/db.py              connection pool, retries, failover
app/client.py          HTTP client with same-key resends (CLI and tests)
app/init_db.py         creates the schema, splits and scatters the tables, seeds data
app/service.py         the transfer transaction and idempotency
app/api.py, app/cli.py REST API and command line client
bench/                 load test and stress tests
scripts/               run everything, draw the diagrams, build the report
```

Stop with `docker compose down`. Add `-v` to delete the data too.
