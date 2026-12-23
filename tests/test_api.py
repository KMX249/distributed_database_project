"""API wiring with the database layer replaced by fakes: headers, status codes, validation."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import api, service

A, B = str(uuid.uuid4()), str(uuid.uuid4())
BODY = {"from_account": A, "to_account": B, "amount": "25.50"}


@pytest.fixture
def client():
    return TestClient(api.app)   # no `with`: the lifespan (real pool) is not started


def fake_transfer(replayed=False, error=None):
    def f(key, **kw):
        if error:
            raise error
        return {"id": key, **kw}, replayed
    return f


def test_new_transfer_is_201(client, monkeypatch):
    monkeypatch.setattr(service, "transfer", fake_transfer())
    r = client.post("/transfers", json=BODY, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 201 and r.json()["amount"] == "25.50"      # money is a string, not a float


def test_replay_is_200_and_flagged(client, monkeypatch):
    monkeypatch.setattr(service, "transfer", fake_transfer(replayed=True))
    r = client.post("/transfers", json=BODY, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 200 and r.headers["Idempotent-Replayed"] == "true"


def test_missing_or_bad_key_is_rejected(client, monkeypatch):
    monkeypatch.setattr(service, "transfer", fake_transfer())
    assert client.post("/transfers", json=BODY).status_code == 422
    assert client.post("/transfers", json=BODY, headers={"Idempotency-Key": "nope"}).status_code == 422


@pytest.mark.parametrize("amount", ["0", "-5", "1.234", "abc"])
def test_bad_amounts_are_rejected(client, monkeypatch, amount):
    monkeypatch.setattr(service, "transfer", fake_transfer())
    r = client.post("/transfers", json={**BODY, "amount": amount}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 422


@pytest.mark.parametrize("error, status", [
    (service.NotFound("account not found"), 404),
    (service.Conflict("key reused"), 409),
    (service.BankError("insufficient funds"), 422)])
def test_bank_errors_map_to_http_codes(client, monkeypatch, error, status):
    monkeypatch.setattr(service, "transfer", fake_transfer(error=error))
    r = client.post("/transfers", json=BODY, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == status and "error" in r.json()
