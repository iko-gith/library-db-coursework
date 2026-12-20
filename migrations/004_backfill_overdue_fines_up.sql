ALTER TABLE loan
    ADD COLUMN IF NOT EXISTS is_overdue_snapshot BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE loan
SET is_overdue_snapshot = TRUE
WHERE return_date IS NULL
  AND due_date < CURRENT_DATE;
