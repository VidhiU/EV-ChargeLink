ALTER TABLE listing_verifications
    ADD COLUMN technical_checks jsonb NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(technical_checks) = 'array');
