-- 0010_drop_api_leftovers.sql
-- Cleanup after the switch to Cerema's file (roadmap 7.3). The per-commune API counts table
-- (migration 0007) is no longer used, and id_mutation, the old per-release number, is replaced
-- by sale_id. Both drops are one-way: the 4,870 rows loaded from the file never had id_mutation.

DROP TABLE dvf_commune_counts;

ALTER TABLE transactions DROP COLUMN id_mutation;
