ALTER TABLE reservation
    DROP COLUMN IF EXISTS created_at;

ALTER TABLE loan
    DROP COLUMN IF EXISTS created_at;
