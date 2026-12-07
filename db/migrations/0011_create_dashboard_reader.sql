-- 0011_create_dashboard_reader.sql
-- A login for the public dashboard that can only read the three tables its
-- pages use. The repo and the hosted app are public, so the dashboard must not
-- hold the pipeline's own login, which owns the tables and can write.
--
-- The role is created without a password. Louis sets one himself in the
-- Supabase SQL editor (ALTER ROLE dashboard_reader PASSWORD ...), so it never
-- appears in this repo. Through the shared pooler the user name is
-- dashboard_reader.<project-ref>.
--
-- RLS is on for every table with no policy (0002), which hides every row from
-- any role that does not own the table. The SELECT policies below open the rows
-- to this role only, for reading. listing_insights is left out on purpose.
--
-- default_transaction_read_only makes Postgres refuse any write even if a grant
-- is added by mistake later. statement_timeout stops a runaway query.

CREATE ROLE dashboard_reader WITH LOGIN NOINHERIT;

GRANT USAGE ON SCHEMA public TO dashboard_reader;

GRANT SELECT ON public.transactions, public.listings, public.price_change_events
    TO dashboard_reader;

CREATE POLICY dashboard_reader_reads_transactions ON public.transactions
    FOR SELECT TO dashboard_reader USING (true);

CREATE POLICY dashboard_reader_reads_listings ON public.listings
    FOR SELECT TO dashboard_reader USING (true);

CREATE POLICY dashboard_reader_reads_price_change_events ON public.price_change_events
    FOR SELECT TO dashboard_reader USING (true);

ALTER ROLE dashboard_reader SET default_transaction_read_only = on;

ALTER ROLE dashboard_reader SET statement_timeout = '30s';
