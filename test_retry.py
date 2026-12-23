"""Unit tests for the retry rules. No database needed:  python -m pytest"""
from contextlib import contextmanager

import psycopg
import pytest
from psycopg import errors
from psycopg_pool import PoolTimeout

from app import db


class FakeConn:
    @contextmanager
    def transaction(self):
        yield


@pytest.fixture(autouse=True)
def fake_pool(monkeypatch):
    @contextmanager
    def connection():
        yield FakeConn()
    monkeypatch.setattr(db.pool, "connection", connection)
    monkeypatch.setattr(db, "drop_dead_connections", lambda: None)
    monkeypatch.setattr(db.time, "sleep", lambda s: None)
    db.stats.clear()


def failing(times, exc):
    calls = []

    def fn(conn):
        calls.append(1)
        if len(calls) <= times:
            raise exc
        return "done"
    fn.calls = calls
    return fn


@pytest.mark.parametrize("exc, reason", [
    (errors.SerializationFailure(), "serialization"),
    (errors.StatementCompletionUnknown(), "ambiguous"),
    (errors.AdminShutdown(), "connection"),
    (errors.ConnectionFailure(), "connection"),
    (errors.QueryCanceled(), "timeout"),
    (psycopg.OperationalError("server closed the connection"), "connection"),
    (PoolTimeout(), "connection"),
])
def test_temporary_errors_are_retried(exc, reason):
    fn = failing(3, exc)
    assert db.run_transaction(fn) == "done"
    assert len(fn.calls) == 4
    assert db.stats[f"retry_{reason}"] == 3


@pytest.mark.parametrize("exc", [
    errors.CheckViolation(), errors.UniqueViolation(), errors.SyntaxError(), ValueError("bug")])
def test_real_errors_are_not_retried(exc):
    fn = failing(1, exc)
    with pytest.raises(type(exc)):
        db.run_transaction(fn)
    assert len(fn.calls) == 1


def test_gives_up_in_the_end():
    fn = failing(99, errors.SerializationFailure())
    with pytest.raises(errors.SerializationFailure):
        db.run_transaction(fn, max_retries=4)
    assert len(fn.calls) == 5
    assert db.stats["gave_up"] == 1
