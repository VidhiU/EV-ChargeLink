ALTER TABLE verification_settings ADD COLUMN operator_explanation_detail text NOT NULL DEFAULT 'summary'
    CHECK (operator_explanation_detail IN ('summary', 'detailed'));
