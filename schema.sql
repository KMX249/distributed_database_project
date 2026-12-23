-- Banking transfer system: schema for CockroachDB v23.1
-- Every primary key starts with a random UUID, so inserts spread over all
-- ranges. A sequential key would send every insert to the last range, which
-- lives on one node.

CREATE TABLE IF NOT EXISTS customers (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name   VARCHAR(100) NOT NULL,
    email       VARCHAR(255) NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS accounts (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id      UUID NOT NULL REFERENCES customers (id),
    currency         CHAR(3) NOT NULL DEFAULT 'EGP',
    opening_balance  DECIMAL(18,2) NOT NULL DEFAULT 0,
    balance          DECIMAL(18,2) NOT NULL DEFAULT 0,
    status           VARCHAR(10) NOT NULL DEFAULT 'ACTIVE',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT balance_not_negative CHECK (balance >= 0),
    CONSTRAINT opening_not_negative CHECK (opening_balance >= 0),
    CONSTRAINT valid_account_status CHECK (status IN ('ACTIVE', 'FROZEN'))
);

CREATE INDEX IF NOT EXISTS accounts_by_customer ON accounts (customer_id);

-- transfers.id is the Idempotency-Key chosen by the client. The primary key
-- itself stops the same transfer from being applied twice.
CREATE TABLE IF NOT EXISTS transfers (
    id            UUID PRIMARY KEY,
    from_account  UUID NOT NULL REFERENCES accounts (id),
    to_account    UUID NOT NULL REFERENCES accounts (id),
    amount        DECIMAL(18,2) NOT NULL,
    note          VARCHAR(200) NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT amount_positive CHECK (amount > 0),
    CONSTRAINT different_accounts CHECK (from_account <> to_account)
);

-- "Latest transfers" needs an index on time. Time only goes up, so a plain
-- index would be a hotspot. USING HASH spreads it over buckets.
CREATE INDEX IF NOT EXISTS transfers_by_time ON transfers (created_at DESC) USING HASH;

-- Double-entry ledger: each transfer writes one negative and one positive row.
-- The key starts with account_id, so one account's history sits together and is
-- read with one short scan, while different accounts are spread out.
CREATE TABLE IF NOT EXISTS ledger_entries (
    account_id     UUID NOT NULL REFERENCES accounts (id),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    transfer_id    UUID NOT NULL REFERENCES transfers (id),
    amount         DECIMAL(18,2) NOT NULL,
    balance_after  DECIMAL(18,2) NOT NULL,
    PRIMARY KEY (account_id, created_at, transfer_id),
    CONSTRAINT one_entry_per_side UNIQUE (transfer_id, account_id),
    CONSTRAINT entry_not_zero CHECK (amount <> 0)
);
