DROP INDEX IF EXISTS idx_edition_isbn;
ALTER TABLE edition
    DROP COLUMN IF EXISTS isbn;
