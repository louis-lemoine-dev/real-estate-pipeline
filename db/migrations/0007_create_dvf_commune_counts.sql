-- 0007_create_dvf_commune_counts.sql
-- One row per commune: how many mutations the DVF+ API reported for it when it
-- was last loaded successfully (roadmap 7.3). The monthly refresh asks the API
-- for each commune's count and reloads only the communes whose count went up,
-- so this table is what it compares against. The refresh updates a row after
-- each successful load and never deletes one.
--
-- The rows below are the counts of the second full load (4 Nov 2026), which
-- loaded every commune completely (total 125,569). The API still reported the
-- same counts on 3 Dec 2026.

CREATE TABLE dvf_commune_counts (
    commune_code    text PRIMARY KEY,
    mutation_count  integer NOT NULL CHECK (mutation_count >= 0),
    loaded_at       timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.dvf_commune_counts ENABLE ROW LEVEL SECURITY;

INSERT INTO dvf_commune_counts (commune_code, mutation_count, loaded_at) VALUES
    ('83034', 3159, '2026-11-04 23:45:00+01'),
    ('83047', 3843, '2026-11-04 23:45:00+01'),
    ('83062', 6080, '2026-11-04 23:45:00+01'),
    ('83069', 18108, '2026-11-04 23:45:00+01'),
    ('83090', 3023, '2026-11-04 23:45:00+01'),
    ('83098', 3080, '2026-11-04 23:45:00+01'),
    ('83103', 773, '2026-11-04 23:45:00+01'),
    ('83126', 17859, '2026-11-04 23:45:00+01'),
    ('83129', 13529, '2026-11-04 23:45:00+01'),
    ('83137', 47296, '2026-11-04 23:45:00+01'),
    ('83144', 6320, '2026-11-04 23:45:00+01'),
    ('83153', 2499, '2026-11-04 23:45:00+01');
