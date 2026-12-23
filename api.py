"""REST API. Run it with:  uvicorn app.api:app --port 8000   (docs at /docs)"""
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import FastAPI, Header, Query, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import db, service


@asynccontextmanager
async def lifespan(_):
    db.open_pool()
    yield
    db.close_pool()


app = FastAPI(title="Bank transfers on CockroachDB", lifespan=lifespan)


def out(data):
    """Send money as strings ("25.50"). JSON numbers are floats and lose cents."""
    return jsonable_encoder(data, custom_encoder={Decimal: str})


Money = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]   # matches DECIMAL(18,2)


class AccountIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=255)
    opening_balance: Annotated[Money, Field(ge=0)] = Decimal("0")
    currency: str = Field(default="EGP", pattern="^[A-Z]{3}$")


class TransferIn(BaseModel):
    from_account: UUID
    to_account: UUID
    amount: Annotated[Money, Field(gt=0)]
    note: str = Field(default="", max_length=200)


@app.exception_handler(service.BankError)
async def bank_error(_, exc):
    return JSONResponse({"error": str(exc)}, exc.status)


@app.exception_handler(psycopg.OperationalError)
async def database_down(_, exc):
    # All retries are used up. The client can resend with the same key.
    return JSONResponse({"error": "database unavailable, try again"}, 503, {"Retry-After": "1"})


# These are plain "def" on purpose: FastAPI runs them in threads, so a slow
# query or a backoff sleep doesn't block the other requests.

@app.get("/health")
def health():
    db.run_transaction(lambda c: c.execute("SELECT 1"), max_retries=2)
    return {"status": "ok"}


@app.get("/stats")
def stats():
    return dict(db.stats)


@app.get("/audit")
def audit():
    return out(service.audit())


@app.post("/accounts", status_code=201)
def open_account(body: AccountIn, idempotency_key: UUID = Header()):
    return out(service.open_account(idempotency_key, **body.model_dump()))


@app.get("/accounts")
def list_accounts(limit: int = Query(20, ge=1, le=500)):
    return out(service.list_accounts(limit))


@app.get("/accounts/{account_id}")
def get_account(account_id: UUID):
    return out(service.get_account(account_id))


@app.get("/accounts/{account_id}/history")
def history(account_id: UUID, limit: int = Query(20, ge=1, le=500)):
    return out(service.history(account_id, limit))


@app.post("/transfers", status_code=201)
def transfer(body: TransferIn, response: Response, idempotency_key: UUID = Header()):
    row, replayed = service.transfer(idempotency_key, **body.model_dump())
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    return out(row)


@app.get("/transfers")
def latest_transfers(limit: int = Query(20, ge=1, le=500)):
    return out(service.latest_transfers(limit))


@app.get("/transfers/{key}")
def get_transfer(key: UUID):
    return out(service.get_transfer(key))
