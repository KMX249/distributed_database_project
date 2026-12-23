"""Draw docs/erd.png and docs/architecture.png:  python scripts/make_diagrams.py"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

DOCS = Path(__file__).resolve().parent.parent / "docs"
INK, GREY, BLUE, PALE = "#191919", "#666666", "#1f5fa8", "#eaf2fc"

TABLES = {   # name: (x, top y, width, rows)
    "customers": (0, 10, 4.3, [
        ("PK", "id", "UUID"), ("", "full_name", "VARCHAR(100)"), ("UQ", "email", "VARCHAR(255)"),
        ("", "created_at", "TIMESTAMPTZ")]),
    "accounts": (6.6, 10, 4.6, [
        ("PK", "id", "UUID"), ("FK", "customer_id", "UUID"), ("", "currency", "CHAR(3)"),
        ("", "opening_balance", "DECIMAL(18,2)"), ("", "balance", "DECIMAL(18,2)"),
        ("", "status", "VARCHAR(10)"), ("", "created_at", "TIMESTAMPTZ")]),
    "transfers": (13.6, 10, 4.6, [
        ("PK", "id  (Idempotency-Key)", "UUID"), ("FK", "from_account", "UUID"), ("FK", "to_account", "UUID"),
        ("", "amount", "DECIMAL(18,2)"), ("", "note", "VARCHAR(200)"), ("", "created_at", "TIMESTAMPTZ")]),
    "ledger_entries": (6.6, 4.4, 4.6, [
        ("PK FK", "account_id", "UUID"), ("PK", "created_at", "TIMESTAMPTZ"), ("PK FK", "transfer_id", "UUID"),
        ("", "amount", "DECIMAL(18,2)"), ("", "balance_after", "DECIMAL(18,2)")]),
}
ROW, HEAD = 0.52, 0.62


def one(ax, x, y, dx, dy):
    """Two bars across the line: exactly one."""
    for d in (0.16, 0.28):
        ax.plot([x + dx * d - dy * .14, x + dx * d + dy * .14], [y + dy * d - dx * .14, y + dy * d + dx * .14], color=GREY, lw=1.4)


def many(ax, x, y, dx, dy, at_least_one=False):
    """Crow's foot, with a circle (zero or more) or a bar (at least one)."""
    for s in (-1, 0, 1):
        ax.plot([x + dx * .3, x + s * dy * .17], [y + dy * .3, y + s * dx * .17], color=GREY, lw=1.4)
    if at_least_one:
        ax.plot([x + dx * .38 - dy * .14, x + dx * .38 + dy * .14], [y + dy * .38 - dx * .14, y + dy * .38 + dx * .14], color=GREY, lw=1.4)
    else:
        ax.add_patch(plt.Circle((x + dx * .4, y + dy * .4), .09, fc="white", ec=GREY, lw=1.4, zorder=3))


def erd():
    fig, ax = plt.subplots(figsize=(12.4, 6.6))
    for name, (x, top, w, rows) in TABLES.items():
        h = HEAD + ROW * len(rows)
        ax.add_patch(Rectangle((x, top - h), w, h, fc="white", ec=BLUE, lw=1.4))
        ax.add_patch(Rectangle((x, top - HEAD), w, HEAD, fc=BLUE, ec=BLUE, lw=1.4))
        ax.text(x + w / 2, top - HEAD / 2, name, color="white", weight="bold", ha="center", va="center", fontsize=11)
        for i, (key, col, typ) in enumerate(rows):
            y = top - HEAD - ROW * (i + .5)
            if "PK" in key:
                ax.add_patch(Rectangle((x + .02, y - ROW / 2 + .01), w - .04, ROW - .02, fc=PALE, ec="none"))
            ax.text(x + .12, y, key, color=BLUE, weight="bold", va="center", fontsize=7.5)
            ax.text(x + .85, y, col, color=INK, va="center", fontsize=9)
            ax.text(x + w - .12, y, typ, color=GREY, va="center", ha="right", fontsize=7.5)

    def line(points):
        ax.plot(*zip(*points), color=GREY, lw=1.4, zorder=0)

    y = 8.6                                             # customers 1 - 0..n accounts
    line([(4.3, y), (6.6, y)]); one(ax, 4.3, y, 1, 0); many(ax, 6.6, y, -1, 0)
    ax.text(5.45, y + .15, "owns", ha="center", color=INK, fontsize=9)
    for y, label in ((8.6, "sends"), (8.08, "receives")):   # accounts 1 - 0..n transfers
        line([(11.2, y), (13.6, y)]); one(ax, 11.2, y, 1, 0); many(ax, 13.6, y, -1, 0)
        ax.text(12.4, y + .1, label, ha="center", color=INK, fontsize=9)
    bottom = 10 - HEAD - 7 * ROW                        # accounts 1 - 0..n ledger_entries
    line([(8.9, bottom), (8.9, 4.4)]); one(ax, 8.9, bottom, 0, -1); many(ax, 8.9, 4.4, 0, 1)
    ax.text(9.1, (bottom + 4.4) / 2, "has history", va="center", color=INK, fontsize=9)
    tb = 10 - HEAD - 6 * ROW                            # transfers 1 - 2 ledger_entries
    line([(15.9, tb), (15.9, 2.7), (11.2, 2.7)]); one(ax, 15.9, tb, 0, -1); many(ax, 11.2, 2.7, 1, 0, True)
    ax.text(13.5, 2.85, "writes exactly 2", ha="center", color=INK, fontsize=9)
    ax.text(0, 2.9, "PK  primary key\nFK  foreign key\nUQ  unique", color=GREY, fontsize=8.5, va="top", linespacing=1.6)
    ax.set_xlim(-.2, 18.4); ax.set_ylim(.9, 10.2); ax.set_aspect("equal"); ax.axis("off")
    fig.savefig(DOCS / "erd.png", dpi=170, bbox_inches="tight", facecolor="white")


def architecture():
    fig, ax = plt.subplots(figsize=(11, 4.6))

    def box(x, y, w, h, title, sub="", fill="white"):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=.12", fc=fill, ec=BLUE, lw=1.4, zorder=2))
        ax.text(x + w / 2, y + h / 2 + (.2 if sub else 0), title, ha="center", va="center", weight="bold", color=INK, fontsize=10, zorder=3)
        if sub:
            ax.text(x + w / 2, y + h / 2 - .24, sub, ha="center", va="center", color=GREY, fontsize=8, zorder=3)

    def arrow(a, b, dashed=False):
        ax.annotate("", b, a, arrowprops=dict(arrowstyle="-|>", color=GREY, lw=1.3, ls="--" if dashed else "-", shrinkA=0, shrinkB=0))

    box(0, 2, 2.3, 1.2, "Clients", "CLI, load tests")
    box(3.5, 2, 2.7, 1.2, "FastAPI app", "pool, retries, keys", PALE)
    box(7.4, 2, 2.6, 1.2, "HAProxy", "port 26257, leastconn")
    for i, y in enumerate((4, 2, 0), 1):
        box(11.8, y, 3, 1.2, f"roach{i}", f"SQL {26257 + i}, UI {8079 + i}", PALE)
        arrow((10, 2.6), (11.8, y + .6))
    arrow((2.3, 2.6), (3.5, 2.6)); arrow((6.2, 2.6), (7.4, 2.6))
    ax.plot([4.85, 4.85, 11.0], [2, .6, .6], color=GREY, lw=1.3, ls="--"); arrow((11, .6), (11.8, .6), True)
    ax.text(5.05, .75, "direct to the nodes if HAProxy is down", color=GREY, fontsize=8.5)
    ax.annotate("", (15.3, .6), (15.3, 4.6), arrowprops=dict(arrowstyle="<|-|>", color=BLUE, lw=1.3))
    ax.text(15.5, 2.6, "Raft\n3 copies of\nevery range", va="center", color=INK, fontsize=9)
    ax.set_xlim(-.1, 17.6); ax.set_ylim(-.15, 5.35); ax.set_aspect("equal"); ax.axis("off")
    fig.savefig(DOCS / "architecture.png", dpi=170, bbox_inches="tight", facecolor="white")


if __name__ == "__main__":
    DOCS.mkdir(exist_ok=True)
    erd()
    architecture()
    print("wrote docs/erd.png and docs/architecture.png")
