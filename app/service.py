"""Business logic. Every function here runs inside run_transaction()."""
from decimal import Decimal

from psycopg.rows import dict_row

from .db import count, run_transaction


class BankError(Exception):
    """A request the bank refuses. Never retried."""
    status = 422


class NotFound(BankError):
    status = 404


class Conflict(BankError):
    status = 409


def _query(conn, sql, params=()):
    return conn.cursor(row_factory=dict_row).execute(sql, params)


def open_account(account_id, full_name, email, opening_balance=Decimal("0"), currency="EGP"):
    """Create an account. account_id comes from the client, so a resend is harmless."""
    def tx(conn):
        _query(conn, """INSERT INTO customers (full_name, email) VALUES (%s, %s)
                        ON CONFLICT (email) DO NOTHING""", (full_name, email))
        customer = _query(conn, "SELECT id FROM customers WHERE email = %s", (email,)).fetchone()
        row = _query(conn, """INSERT INTO accounts (id, customer_id, currency, opening_balance, balance)
                              VALUES (%s, %s, %s, %s, %s)
                              ON CONFLICT (id) DO NOTHING RETURNING *""",
                     (account_id, customer["id"], currency, opening_balance, opening_balance)).fetchone()
        if row:
            return row
        row = _query(conn, "SELECT * FROM accounts WHERE id = %s", (account_id,)).fetchone()
        same = (row["customer_id"], row["currency"], row["opening_balance"]) == \
               (customer["id"], currency, opening_balance)
        if not same:
            raise Conflict("this key was already used for a different account")
        return row
    return run_transaction(tx)


def transfer(key, from_account, to_account, amount, note=""):
    """
    Move money between two accounts exactly once.

    key is the client's Idempotency-Key and becomes transfers.id.
    Returns (transfer, replayed).
    """
    if from_account == to_account:
        raise BankError("cannot transfer to the same account")

    def tx(conn):
        # 1. Lock both accounts, always in id order. Competing transfers queue
        #    up here, so most conflicts never turn into a 40001.
        rows = _query(conn, """SELECT id, currency, balance, status FROM accounts
                               WHERE id = ANY(%s) ORDER BY id FOR UPDATE""",
                      ([from_account, to_account],)).fetchall()
        accounts = {r["id"]: r for r in rows}
        if len(accounts) != 2:
            raise NotFound("account not found")

        # 2. Claim the key. No row back means this transfer already happened.
        row = _query(conn, """INSERT INTO transfers (id, from_account, to_account, amount, note)
                              VALUES (%s, %s, %s, %s, %s)
                              ON CONFLICT (id) DO NOTHING RETURNING *""",
                     (key, from_account, to_account, amount, note)).fetchone()
        if row is None:
            old = _query(conn, "SELECT * FROM transfers WHERE id = %s", (key,)).fetchone()
            if (old["from_account"], old["to_account"], old["amount"]) != \
                    (from_account, to_account, amount):
                raise Conflict("this Idempotency-Key was used for a different transfer")
            return old, True

        # 3. Check the rules. Raising here rolls the key back too.
        source, target = accounts[from_account], accounts[to_account]
        if "FROZEN" in (source["status"], target["status"]):
            raise BankError("account is frozen")
        if source["currency"] != target["currency"]:
            raise BankError("accounts use different currencies")
        if source["balance"] < amount:
            raise BankError("insufficient funds")

        # 4. Move the money and write both ledger rows.
        for account, delta in ((from_account, -amount), (to_account, amount)):
            new = _query(conn, "UPDATE accounts SET balance = balance + %s WHERE id = %s RETURNING balance",
                         (delta, account)).fetchone()
            _query(conn, """INSERT INTO ledger_entries (account_id, transfer_id, amount, balance_after)
                            VALUES (%s, %s, %s, %s)""", (account, key, delta, new["balance"]))
        return row, False

    row, replayed = run_transaction(tx)
    if replayed:
        count("idempotent_replay")
    return row, replayed


def _fetch(sql, params=(), one=False):
    """Run one read-only query in a retried transaction."""
    def tx(conn):
        cur = _query(conn, sql, params)
        return cur.fetchone() if one else cur.fetchall()
    return run_transaction(tx)


def _fetch_one_or_404(sql, params, what):
    row = _fetch(sql, params, one=True)
    if row is None:
        raise NotFound(f"{what} not found")
    return row


def get_account(account_id):
    return _fetch_one_or_404("""SELECT a.*, cu.full_name, cu.email FROM accounts a
                                JOIN customers cu ON cu.id = a.customer_id WHERE a.id = %s""",
                             (account_id,), "account")


def get_transfer(key):
    return _fetch_one_or_404("SELECT * FROM transfers WHERE id = %s", (key,), "transfer")


def list_accounts(limit=20):
    return _fetch("""SELECT a.id, cu.full_name, a.currency, a.balance, a.status FROM accounts a
                     JOIN customers cu ON cu.id = a.customer_id ORDER BY a.id LIMIT %s""", (limit,))


def history(account_id, limit=20):
    return _fetch("""SELECT transfer_id, amount, balance_after, created_at FROM ledger_entries
                     WHERE account_id = %s ORDER BY created_at DESC LIMIT %s""", (account_id, limit))


def latest_transfers(limit=20):
    return _fetch("SELECT * FROM transfers ORDER BY created_at DESC LIMIT %s", (limit,))


def audit():
    """Check that the books balance. Every number except the totals must be 0."""
    def tx(conn):
        one = lambda sql: _query(conn, sql).fetchone()["n"]
        return {
            "total_opening": one("SELECT COALESCE(sum(opening_balance), 0) AS n FROM accounts"),
            "total_balance": one("SELECT COALESCE(sum(balance), 0) AS n FROM accounts"),
            "transfers": one("SELECT count(*) AS n FROM transfers"),
            "wrong_balances": one("""SELECT count(*) AS n FROM accounts a LEFT JOIN
                (SELECT account_id, sum(amount) AS s FROM ledger_entries GROUP BY account_id) l
                ON l.account_id = a.id WHERE a.balance <> a.opening_balance + COALESCE(l.s, 0)"""),
            "bad_transfers": one("""SELECT count(*) AS n FROM transfers t LEFT JOIN
                (SELECT transfer_id, count(*) AS c, sum(amount) AS s FROM ledger_entries GROUP BY transfer_id) l
                ON l.transfer_id = t.id WHERE COALESCE(l.c, 0) <> 2 OR l.s <> 0"""),
        }
    result = run_transaction(tx)
    result["ok"] = (result["total_opening"] == result["total_balance"]
                    and result["wrong_balances"] == 0 and result["bad_transfers"] == 0)
    return result
