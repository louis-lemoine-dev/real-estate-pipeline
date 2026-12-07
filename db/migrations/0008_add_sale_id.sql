-- 0008_add_sale_id.sql
-- Adds transactions.sale_id: the sale's stable number (idmutinvar, 32 hex characters). Cerema
-- renumbers id_mutation in every file release, so it cannot identify a sale over time:
-- idmutinvar is the same in the API and in every release.
-- Additive on purpose: the column starts empty, id_mutation stays the primary key, and the code
-- running today keeps working. A backfill fills sale_id, and migration 0009 then makes it the key.

ALTER TABLE transactions
    ADD COLUMN sale_id text;

CREATE UNIQUE INDEX transactions_sale_id_key ON transactions (sale_id);
