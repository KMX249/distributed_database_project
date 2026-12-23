-- 100 customers with 2 accounts each, 10,000.00 EGP per account.
-- The ids come from md5(), so they are spread out but the same every time,
-- and running this file twice changes nothing.

INSERT INTO customers (id, full_name, email)
SELECT md5('customer-' || i::TEXT)::UUID,
       'Customer ' || i::TEXT,
       'customer' || i::TEXT || '@bank.test'
FROM generate_series(1, 100) AS g(i)
ON CONFLICT DO NOTHING;

INSERT INTO accounts (id, customer_id, opening_balance, balance)
SELECT md5('account-' || i::TEXT)::UUID,
       md5('customer-' || (((i - 1) % 100) + 1)::TEXT)::UUID,
       10000.00, 10000.00
FROM generate_series(1, 200) AS g(i)
ON CONFLICT DO NOTHING;
