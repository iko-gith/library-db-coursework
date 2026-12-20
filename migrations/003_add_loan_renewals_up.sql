ALTER TABLE loan
    ADD COLUMN IF NOT EXISTS renewals_count INT NOT NULL DEFAULT 0;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'check_renewals_count_nonneg'
    ) THEN
        ALTER TABLE loan
            ADD CONSTRAINT check_renewals_count_nonneg CHECK (renewals_count >= 0);
    END IF;
END
$$;
