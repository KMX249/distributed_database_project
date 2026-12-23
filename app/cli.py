"""
Command line client for the API.

  python -m app.cli accounts
  python -m app.cli open "Sara Ali" sara@mail.com 500
  python -m app.cli balance  ACCOUNT_ID
  python -m app.cli send     FROM_ID TO_ID 25.50 --note rent
  python -m app.cli history  ACCOUNT_ID
  python -m app.cli audit
"""
import argparse
import uuid

from .client import send


def call(method, path, key=None, **kwargs):
    """Send a request. Resends use the SAME key, so nothing is done twice."""
    r, resends = send(method, path, key, **kwargs)
    if resends:
        print(f"no answer at first, sent it {resends + 1} times")
    if r is None or r.status_code >= 500:
        raise SystemExit(f"API not available. Key to reuse: {key}" if key else "API not available")
    if not r.ok:
        body = r.json()
        raise SystemExit(f"Refused: {body.get('error', body)}")
    return r


def show(rows):
    for row in rows if isinstance(rows, list) else [rows]:
        print("  ".join(f"{k}={v}" for k, v in row.items()))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("accounts")
    sub.add_parser("audit")
    s = sub.add_parser("open"); s.add_argument("name"); s.add_argument("email"); s.add_argument("amount", nargs="?", default="0")
    s = sub.add_parser("balance"); s.add_argument("account")
    s = sub.add_parser("history"); s.add_argument("account")
    s = sub.add_parser("send"); s.add_argument("source"); s.add_argument("target"); s.add_argument("amount")
    s.add_argument("--note", default=""); s.add_argument("--key", help="reuse a key to resend a transfer")
    a = p.parse_args()

    if a.cmd == "accounts":
        show(call("GET", "/accounts").json())
    elif a.cmd == "audit":
        show(call("GET", "/audit").json())
    elif a.cmd == "open":
        show(call("POST", "/accounts", str(uuid.uuid4()),
                  json={"full_name": a.name, "email": a.email, "opening_balance": a.amount}).json())
    elif a.cmd == "balance":
        show(call("GET", f"/accounts/{a.account}").json())
    elif a.cmd == "history":
        show(call("GET", f"/accounts/{a.account}/history").json())
    elif a.cmd == "send":
        r = call("POST", "/transfers", a.key or str(uuid.uuid4()),
                 json={"from_account": a.source, "to_account": a.target, "amount": a.amount, "note": a.note})
        print("already done earlier, nothing moved:" if r.status_code == 200 else "sent:")
        show(r.json())


if __name__ == "__main__":
    main()
