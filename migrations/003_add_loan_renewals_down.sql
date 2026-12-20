ALTER TABLE loan
    DROP CONSTRAINT IF EXISTS check_renewals_count_nonneg;

ALTER TABLE loan
    DROP COLUMN IF EXISTS renewals_count;
