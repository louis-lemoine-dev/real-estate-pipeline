-- 0009_make_sale_id_the_key.sql
-- Makes transactions.sale_id the primary key, after the backfill has filled every row.
-- id_mutation is kept as a nullable column for now (new rows from the Cerema file do not
-- carry the old numbers); a later migration drops it. Run in one transaction: it fails, and
-- changes nothing, if any row still has no sale_id.

ALTER TABLE transactions ALTER COLUMN sale_id SET NOT NULL;
ALTER TABLE transactions DROP CONSTRAINT transactions_pkey;
ALTER TABLE transactions ALTER COLUMN id_mutation DROP NOT NULL;
ALTER TABLE transactions ADD PRIMARY KEY USING INDEX transactions_sale_id_key;
