ALTER TABLE edition
    ADD COLUMN IF NOT EXISTS isbn VARCHAR(20);

CREATE INDEX IF NOT EXISTS idx_edition_isbn ON edition(isbn);
