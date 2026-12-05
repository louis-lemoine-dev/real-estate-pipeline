-- 0005_add_photo_urls.sql
-- Adds photo_urls: the listing's photo links as shown on its ParuVendu search
-- card, in the card's order (the first is the main photo), kept exactly as
-- served (320 px wide). Links only, no image is stored.
-- Existing rows get an empty list and are filled by the next scrape, which
-- rewrites every listing it sees again. Delisted rows stay empty.

ALTER TABLE listings
    ADD COLUMN photo_urls text[] NOT NULL DEFAULT '{}';
