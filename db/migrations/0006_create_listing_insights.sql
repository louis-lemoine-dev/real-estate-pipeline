-- 0006_create_listing_insights.sql
-- One row per AI insight attempt for a listing (roadmap 5.4.1). Rows are never
-- updated or deleted: the newest row with status 'ok' is the listing's current
-- insight and the older rows are its history. A failed attempt is kept too,
-- with its reason and the tokens it cost.
--
-- fingerprint is a hash of what the model was given about the listing (its
-- details, its tidied description, its photo links and the sales figures). The
-- code compares it with the latest insight to decide whether to regenerate.
--
-- The price figures are computed by code, never by the model. The judgement
-- columns hold the model's answer once checked, one column per Notion field.
-- strengths and weaknesses are lists of {"text", "source"} objects.

CREATE TABLE listing_insights (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    listing_id           text NOT NULL REFERENCES listings(id) ON DELETE RESTRICT,
    created_at           timestamptz NOT NULL DEFAULT now(),
    status               text NOT NULL CHECK (status IN ('ok', 'failed')),
    error                text,
    fingerprint          text NOT NULL,
    model                text NOT NULL,
    effort               text NOT NULL,
    prompt_version       text NOT NULL,
    request_id           text,
    stop_reason          text,
    input_tokens         integer NOT NULL DEFAULT 0,
    output_tokens        integer NOT NULL DEFAULT 0,
    cost_usd             numeric,
    price_analysed       integer NOT NULL,
    surface_m2           numeric NOT NULL,
    comparable_count     integer NOT NULL,
    median_price_m2      numeric,
    range_low_price_m2   numeric,
    range_high_price_m2  numeric,
    gap_pct              numeric,
    low_sample           boolean NOT NULL,
    sales_from           date NOT NULL,
    sales_to             date NOT NULL,
    verdict              text CHECK (verdict IN ('attractive', 'fair', 'expensive', 'cannot_judge')),
    suggested_action     text CHECK (suggested_action IN ('visit', 'ask_questions', 'watch', 'skip')),
    action_reason        text,
    strengths            jsonb,
    weaknesses           jsonb,
    quartier             text,
    quartier_quote       text,
    photos_sent          integer NOT NULL DEFAULT 0,
    photos_seen          integer,
    raw_answer           text,
    CONSTRAINT listing_insights_ok_has_answer CHECK (
        status <> 'ok' OR (
            verdict IS NOT NULL AND suggested_action IS NOT NULL
            AND action_reason IS NOT NULL AND strengths IS NOT NULL
            AND weaknesses IS NOT NULL AND quartier IS NOT NULL
            AND quartier_quote IS NOT NULL AND photos_seen IS NOT NULL
        )
    ),
    CONSTRAINT listing_insights_failed_has_error CHECK (status <> 'failed' OR error IS NOT NULL)
);

CREATE INDEX idx_listing_insights_listing_created
    ON listing_insights (listing_id, created_at DESC);

-- Locked to the API roles like every other table (see 0002_enable_rls.sql).
ALTER TABLE listing_insights ENABLE ROW LEVEL SECURITY;
