"""
Build docs/report.pdf from team.json and results/*.json:  python scripts/make_report.py
Numbers and charts come only from the result files. A test that wasn't run yet
shows a note where its results belong.
"""
import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (Image, KeepTogether, Paragraph, Preformatted, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import db                                   # noqa: E402  retry numbers come from the real code
from app.init_db import SPLIT_PIECES                 # noqa: E402
from bench.concurrent_inserts import CASES, REQUESTS, WORKERS   # noqa: E402

RUN_ALL = "python scripts/run_all.py"
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
COCKROACH = re.search(r"cockroachdb/cockroach:v([\d.]+)", COMPOSE).group(1)
HAPROXY = re.search(r"haproxy:([\d.]+)", COMPOSE).group(1)
BACKOFF = ", then ".join(f"{min(db.MAX_DELAY, db.BASE_DELAY * 2 ** n):g} s" for n in (1, 2, 3))
DOCS, RESULTS = ROOT / "docs", ROOT / "results"
INK, GREY, BLUE = colors.HexColor("#191919"), colors.HexColor("#666666"), colors.HexColor("#1f5fa8")
SERIES = {"roach1": "#257de0", "roach2": "#f47230", "roach3": "#00b894"}
WIDTH = A4[0] - 4.4 * cm

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=11, leading=15.5, textColor=INK, spaceAfter=8)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9.5, leading=12.5, spaceAfter=0)
HEAD = ParagraphStyle("head", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Helvetica-Bold", fontSize=16, leading=20, spaceBefore=12, spaceAfter=8, textColor=BLUE, keepWithNext=1)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Helvetica-Bold", fontSize=12.5, leading=16, spaceBefore=8, spaceAfter=5, keepWithNext=1)
CAP = ParagraphStyle("cap", parent=BODY, fontSize=9.5, leading=12, textColor=GREY, alignment=TA_CENTER, spaceBefore=3, spaceAfter=10)
CODE = ParagraphStyle("code", fontName="Courier", fontSize=9, leading=12, textColor=INK, backColor=colors.HexColor("#f4f4f4"), borderPadding=6, spaceBefore=6, spaceAfter=12)
NOTE = ParagraphStyle("note", parent=BODY, borderColor=colors.HexColor("#c98500"), borderWidth=1, borderPadding=8, spaceBefore=8, spaceAfter=14)


def load(name):
    path = RESULTS / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def P(text, style=BODY):
    return Paragraph(text, style)


def table(rows, widths):
    data = [[P(c, HEAD) for c in rows[0]]] + [[P(str(c), CELL) for c in r] for r in rows[1:]]
    t = Table(data, [w * WIDTH for w in widths], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), .5, colors.HexColor("#d5d5d5")),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return KeepTogether([t, Spacer(1, 10)])


def figure(path, caption, width=WIDTH):
    w, h = ImageReader(str(path)).getSize()
    return KeepTogether([Image(str(path), width, width * h / w), P(caption, CAP)])


def missing():
    return P(f"<b>Results go here.</b> This test has not been run on the cluster yet. Run "
             f"<font name='Courier'>{RUN_ALL}</font> and build the report again.", NOTE)


def checks(data):
    return table([["Check", "Result", "Measured"]] + [
        [escape(c["check"]), "<b>PASS</b>" if c["ok"] else "<b>FAIL</b>", escape(c["detail"])] for c in data["checks"]],
        [.42, .12, .46])


# ---------- charts ----------

def axes(ax, title, ylabel):
    ax.set_title(title, loc="left", fontsize=11, weight="bold", color="#191919")
    ax.set_ylabel(ylabel, color="#666666", fontsize=9)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#cccccc")
    ax.grid(axis="y", color="#e8e8e8", lw=.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors="#666666", labelsize=9, length=0)


def chart_nodes(data):
    fig, both = plt.subplots(1, 2, figsize=(9, 3))
    names = list(data["nodes"])
    for ax, key, title in ((both[0], "sql_queries", "SQL statements per node"), (both[1], "kv_batches", "Storage requests per node")):
        values = [data["nodes"][n][key] for n in names]
        axes(ax, title, "")
        ax.bar(names, values, width=.5, color="#257de0")
        for i, v in enumerate(values):
            ax.text(i, v, f"{v:,.0f}\n({100 * v / max(1, sum(values)):.0f}%)", ha="center", va="bottom", fontsize=9, color="#191919")
        ax.set_ylim(0, max(values + [1]) * 1.28)
        ax.set_yticks([])
    fig.tight_layout()
    path = RESULTS / "chart_nodes.png"
    fig.savefig(path, dpi=170); plt.close(fig)
    return path


def chart_failure(data):
    fig, (top, low) = plt.subplots(2, 1, figsize=(9, 5.2), sharex=True)
    axes(top, "Finished transfers per second", "")
    top.plot([s + .5 for s in range(len(data["per_second"]))], data["per_second"], color="#257de0", lw=2)
    axes(low, "SQL statements per second on each node", "")
    for name, color in SERIES.items():
        rows = data["node_sql_per_second"]
        low.plot([r["t"] for r in rows], [float("nan") if r[name] is None else r[name] for r in rows], color=color, lw=2, label=name)
    low.legend(frameon=False, ncol=3, fontsize=9, loc="upper center", bbox_to_anchor=(.5, -.2))
    low.set_xlabel("seconds since the start", color="#666666", fontsize=9)
    for ax in (top, low):
        ax.set_ylim(0, ax.get_ylim()[1] * 1.15)
        for x, label in ((data["killed_at"], f"{data['node']} killed"), (data["restarted_at"], f"{data['node']} started")):
            ax.axvline(x, color="#666666", lw=1, ls="--")
            ax.text(x + .6, ax.get_ylim()[1] * .99, label, fontsize=8.5, color="#191919", va="top")
    fig.tight_layout()
    path = RESULTS / "chart_failure.png"
    fig.savefig(path, dpi=170); plt.close(fig)
    return path


# ---------- text ----------

def retries_sentence(stats, lower=False):
    names = {"retry_serialization": "serialization failures (40001)", "retry_connection": "broken connections",
             "retry_ambiguous": "unknown commit results (40003)", "retry_timeout": "statement timeouts"}
    parts = [f"{stats[k]} for {v}" for k, v in names.items() if stats.get(k)]
    text = "Retries done by the app: " + (", ".join(parts) if parts else "none were needed") + "."
    return text[0].lower() + text[1:] if lower else text


def phase_table(data):
    label = {"before": "Before", "down": f"{data['node']} down", "back": f"{data['node']} started again"}
    return table([["Phase", "Seconds", "Transfers", "Per second", "p50", "p99"]] + [
        [label[k], v["seconds"], f"{v['transfers']:,}", v["per_second"], f"{v['p50_ms']:.0f} ms", f"{v['p99_ms']:.0f} ms"]
        for k, v in data["phases"].items()], [.3, .13, .16, .15, .13, .13])


def failure_sentence(data):
    return (f"The longest moment with no finished transfer was {data['longest_pause_s']} s and the slowest single transfer took "
            f"{data['slowest_s']} s. Clients had to resend {data['client_resends']} requests. {retries_sentence(data['db_stats'])}")


def distribution_section():
    d = load("distribution")
    if not d:
        return []
    rows = [[f"<font name='Courier'>{escape(t)}</font>", v["ranges"],
             ", ".join(f"node {n}: {c}" for n, c in v["leaseholders"].items()),
             ", ".join(f"node {n}: {c}" for n, c in v["replicas"].items())] for t, v in d.items()]
    return [P("Where the data ended up", H2),
            P("After the tables were split and scattered, and the load test had written to them, we asked the cluster where each range lives."),
            table([["Table / index", "Ranges", "Leader of the ranges", "Copies held"]] + rows, [.34, .1, .28, .28])]


def story():
    team = json.loads((ROOT / "team.json").read_text(encoding="utf-8"))
    s = [Spacer(1, 1.2 * cm),
         P("Bank transfers on a distributed database", ParagraphStyle("t", parent=H1, fontSize=24, leading=29)),
         P("Final project, Distributed Database Systems, Fall 2026<br/>Faculty of Computers and Data Sciences, Alexandria University"
           "<br/>Professor: Dr. Hatem. TAs: Eng. Zeina Sherif, Aly Sewelam"),
         Spacer(1, .4 * cm)]
    s.append(table([["Team member", "Student ID", "Part"]] + [
        [escape(m["name"]) or "&nbsp;", escape(m["id"]) or "&nbsp;", escape(m["part"])] for m in team["members"]], [.38, .22, .4]))
    if team["repo"]:
        s.append(P(f"Code: <link href='{escape(team['repo'])}' color='#1f5fa8'>{escape(team['repo'])}</link>"))

    s += [P("1. What we built", H1),
          P("A small bank. Customers have accounts, and money moves between accounts through a REST API or a command line client. "
            "The data is in a CockroachDB v23.1 cluster with three nodes. We chose this topic because a bank makes mistakes easy to see: "
            "if a transfer runs twice, or only half of it is saved, the totals stop adding up."),
          figure(DOCS / "architecture.png", "Figure 1. The app talks to HAProxy, and HAProxy spreads the connections over the three nodes."),
          P("We use three nodes because Raft needs a majority of the copies to accept a write. With three copies the majority is two, "
            "so one node can die. A two-node cluster can't lose any node."),
          table([["Part", "What it is"],
                 ["Database", f"CockroachDB v{COCKROACH}, 3 nodes in Docker, 3 copies of every range"],
                 ["Load balancer", f"HAProxy {HAPROXY}. It checks /health?ready=1 on each node every second"],
                 ["App", "Python, FastAPI, psycopg 3 with a connection pool"],
                 ["Tests", "Unit tests, a load test and three stress tests, all in the repo"]], [.24, .76]),

          P("Requirements from the brief", H2),
          table([["Requirement", "Where it is covered"],
                 ["Schema suited to a distributed database", "Section 2: UUID keys, hash-sharded index, split and scatter, constraints"],
                 ["ERD", "Figure 2"],
                 ["2 to 4 nodes", "3 CockroachDB nodes, 3 copies of every range (Section 1)"],
                 ["Retry on failed serialization", "Section 3.1"],
                 ["Idempotent sends", "Section 3.2"],
                 ["Connection failover", "Section 3.3, tested in 5.1 and 5.2"],
                 ["Load test, all nodes used", "Section 4, with a check that every node ran at least 20% of the SQL"],
                 ["Take a node down while the app runs", "Section 5.1"],
                 ["Many insertions at the same time", "Section 5.3"],
                 ["Code and documentation in a GitHub repo", "README.md, with the commands to repeat every test"]], [.42, .58]),

          P("2. Schema and ERD", H1),
          figure(DOCS / "erd.png", "Figure 2. ERD of the database."),
          P("A transfer writes one row in <b>transfers</b> and two rows in <b>ledger_entries</b>: minus the amount for the sender and plus the amount "
            "for the receiver. The balance is also saved in <b>accounts</b>, so reading it is fast. Because we have both, we can always check that "
            "balance = opening balance + sum of the ledger. The audit does this check after every test."),
          P("Making it fit a distributed database", H2),
          P("CockroachDB cuts each table into ranges, sorted by primary key, and one node (the leaseholder) handles the reads and writes of each range. "
            "If all new rows land in the same range, one node does all the work. These are the choices we made because of that:"),
          table([["Choice", "Reason"],
                 ["Random UUID primary keys", "New rows go to all ranges. A serial number or a timestamp would always hit the last range."],
                 ["ledger_entries key starts with account_id", "One account's history is stored together, so reading it is one short scan. Different accounts are still spread out."],
                 ["USING HASH on the index over transfers.created_at", "Time only goes up, so a normal index on it is a hotspot. Hashing splits it into buckets."],
                 ["SPLIT AT and SCATTER after creating the tables", f"A new table is a single range on one node. We cut the tables into {SPLIT_PIECES} pieces and spread them from the start."],
                 ["CHECK (balance &gt;= 0) and other constraints", "The database refuses bad data by itself, whichever node gets the request."],
                 ["transfers.id is the client's Idempotency-Key", "The primary key makes a double transfer impossible, and we don't need an extra table."]], [.38, .62]),

          *distribution_section(),

          P("3. Handling failed transactions", H1),
          KeepTogether([P("The life of a transfer", H2),
          table([["Step", "What happens", "Why"],
                 ["1", "The client sends POST /transfers with an Idempotency-Key", "A resend after a lost answer can be recognised"],
                 ["2", "BEGIN, then SELECT ... FOR UPDATE on both accounts in id order", "Competing transfers queue up, and opposite transfers can't deadlock"],
                 ["3", "INSERT the transfer with the key, ON CONFLICT DO NOTHING", "No row back means it was already done: return it, move nothing"],
                 ["4", "Check the rules: frozen, currency, enough money", "A refusal rolls the key back too, so the client can try again later"],
                 ["5", "UPDATE both balances and INSERT two ledger rows", "Balance and ledger always change together"],
                 ["6", "COMMIT. On 40001 or a dead connection, go back to step 2", "Section 3.1 and 3.3"]], [.08, .5, .42])]),
          P("3.1 Retry on failed serialization", H2),
          P("CockroachDB runs transactions as SERIALIZABLE. When two of them conflict and can't both be right, it cancels one with SQLSTATE 40001 and "
            "expects the app to run it again. <font name='Courier'>run_transaction()</font> in app/db.py does that. It runs the whole transaction from the start, "
            "because the values it read before may be old. Between tries it waits a random time that grows (up to " + BACKOFF + f", at most {db.MAX_DELAY:g} s), so the same two "
            f"transactions don't meet again. After {db.MAX_RETRIES} retries it gives up and the API answers 503."),
          table([["Error", "Meaning", "What we do"],
                 ["40001", "Lost a conflict, rolled back", "Retry"],
                 ["40003", "The node died during COMMIT, result unknown", "Retry. Safe because of the idempotency key"],
                 ["08xxx, 57P0x, broken socket", "Connection lost or node shutting down", "Drop the dead connections, retry on another node"],
                 ["57014", f"Statement took more than {db.STATEMENT_TIMEOUT_S} s", "Retry"],
                 ["Anything else, for example 23514", "A real error, like a broken rule", "No retry, return the error"]], [.27, .37, .36]),
          P("We also try to have fewer conflicts. A transfer starts with SELECT ... FOR UPDATE on both accounts, always in id order. Transfers on the same "
            "account then wait in line, and two opposite transfers (A to B and B to A) can't deadlock."),
          P("3.2 Idempotent sends", H2),
          P("Say the client sends a transfer and the connection drops before the answer comes. Did the money move? The client can't know, so it has to send again, "
            "and that must not move the money twice. Every POST has an Idempotency-Key header with a UUID made by the client. The key is the primary key of the transfer:"),
          Preformatted("INSERT INTO transfers (id, from_account, to_account, amount, note)\nVALUES (...) ON CONFLICT (id) DO NOTHING RETURNING *", CODE),
          P("If a row comes back, this is a new transfer and we continue. If nothing comes back, it was already done, so we return the saved transfer with status 200 and touch no balance. "
            "The key is inserted in the same transaction as the money, so either both are saved or neither is. The same key with a different amount or account gets 409."),
          P("3.3 Connection failover", H2),
          P("HAProxy stops sending connections to a node after two failed health checks, about two seconds, and cuts the sessions that are still open to it. "
            "The app gets an error right away and retries through a healthy node. HAProxy could also die, so the connection string has all "
            "four addresses, HAProxy first and then the three nodes, and the driver takes the first one that answers."),
          P("The course template tested each connection with <font name='Courier'>check=ConnectionPool.check_connection</font>. When many connections die together, "
            f"that check waits 1 s, 2 s, 4 s and so on between the bad ones, so a request can hang for more than {db.STATEMENT_TIMEOUT_S} s. We replaced it: the first broken connection makes the app "
            "test all the idle ones and replace the dead ones at once."),

          P("4. Load test", H1)]

    d = load("load_test")
    if d:
        s += [P(f"{d['workers']} clients sent random transfers between {d['accounts']} accounts for {d['seconds']} seconds. {d['duplicate_rate']:.0%} of the transfers were sent twice with the same key on purpose."),
              table([["Requests", "Per second", "p50", "p95", "p99"],
                     [f"{d['requests']:,}", d["per_second"], f"{d['p50_ms']} ms", f"{d['p95_ms']} ms", f"{d['p99_ms']} ms"]], [.2] * 5),
              P(retries_sentence(d["db_stats"]))]
        if d["nodes"]:
            s += [figure(chart_nodes(d), "Figure 3. Work done by each node, read from the metrics page of the node itself."),
                  P("SQL statements show how HAProxy spread the connections. Storage requests show where the data is: they depend on which node is leaseholder of the ranges. "
                    "Ranges led by each node at the end: " + ", ".join(f"{n} {v['leaseholders']:.0f}" for n, v in d["nodes"].items()) + ".")]
        s.append(checks(d))
    else:
        s.append(missing())

    s += [P("5. Stress tests", H1), P("5.1 Taking a node down", H2)]
    d = load("node_failure")
    if d:
        s += [P(f"{d['workers']} clients kept sending transfers for {d['seconds']} seconds. At second {d['killed_at']:.0f} we killed {d['node']} with "
                f"<font name='Courier'>docker compose kill</font>, which gives it no time to say goodbye, and at second {d['restarted_at']:.0f} we started it again."),
              figure(chart_failure(d), "Figure 4. Transfers per second and the work of each node while one node is down."),
              phase_table(d), P(failure_sentence(d)), checks(d),
              P("When a node dies, the ranges it was leading have to wait until its lease ends and another copy takes over. Our clients all hit those ranges quickly, so transfers stopped for a few seconds, "
                "then went on with no loss. When the node comes back it copies what it missed from the other two.")]
    else:
        s.append(missing())

    s.append(P("5.2 Taking HAProxy down", H2))
    d = load("haproxy_failure")
    if d:
        s += [P(f"The same test, but we killed HAProxy at second {d['killed_at']:.0f} and started it again at second {d['restarted_at']:.0f}. In between, the app connects straight to the nodes."),
              phase_table(d), P(failure_sentence(d)), checks(d)]
    else:
        s.append(missing())

    s.append(P("5.3 Many insertions at the same time", H2))
    d = load("concurrent_inserts")
    s.append(P("All the clients wait at a barrier and then start together. The five cases are:"))
    s.append(table([["Case", "What could go wrong"]] + [[c.format(w=WORKERS, n=REQUESTS), bad] for c, bad in CASES], [.5, .5]))
    if d:
        s += [checks(d), P(f"In cases A to D, {retries_sentence(d['db_stats'], lower=True)}")]
    else:
        s.append(missing())

    s += [P("6. Limits", H1),
          P("The cluster survives one dead node, not two: with one copy left there is no majority, and it stops until a second node is back. "
            "All three nodes run on one machine, so the test shows how the cluster behaves but not how fast it would be on real machines with a network between them. "
            "The cluster runs with --insecure and the API has no login, which is fine for a demo only. When HAProxy is down, new connections all go to the first node that answers, so the load isn't balanced until HAProxy is back."),
          P("Trade-offs we accepted: the balance is stored twice (in accounts and as the sum of the ledger), which costs one extra write per side but makes reads fast and lets the audit catch bugs. "
            "A very busy single account is a bottleneck by design, because transfers on it wait in line for its row lock; spreading accounts over many ranges helps the whole bank, not one account. "
            "When a node dies, the ranges it led pause until another copy takes over its lease, so some transfers are slow for a few seconds even though none are lost."),
          P("7. How to run it", H1),
          Preformatted("pip install -r requirements.txt\npython scripts/run_all.py          # cluster, tests and this report\n\n"
                       "# or step by step\ndocker compose up -d\npython -m app.init_db\nuvicorn app.api:app --port 8000     # API docs at /docs\n"
                       "python -m app.cli accounts\npython -m bench.load_test", CODE),
          P("References", H1),
          P("Course template: github.com/LinlyBoi/dist-db-template<br/>CockroachDB docs, Transaction Retry Error Reference and Example<br/>"
            "psycopg 3 docs, Transactions management and Errors<br/>HAProxy 3.4 docs, Introduction<br/>The Raft site: raft.github.io")]
    return s


def footer(canvas, doc):
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(GREY)
    canvas.drawRightString(A4[0] - 2.2 * cm, 1.2 * cm, str(doc.page))


if __name__ == "__main__":
    out = DOCS / "report.pdf"
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=2.2 * cm, rightMargin=2.2 * cm, topMargin=1.9 * cm, bottomMargin=2 * cm,
                      title="Bank transfers on a distributed database", author="").build(story(), onFirstPage=footer, onLaterPages=footer)
    print(f"wrote {out.relative_to(ROOT)}")
