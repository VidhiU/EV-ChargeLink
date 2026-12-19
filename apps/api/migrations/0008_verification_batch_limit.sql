ALTER TABLE verification_settings ADD COLUMN max_auto_chargers integer NOT NULL DEFAULT 3
    CHECK (max_auto_chargers BETWEEN 1 AND 10);
