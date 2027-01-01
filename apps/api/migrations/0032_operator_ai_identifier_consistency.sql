ALTER TABLE operator_ai_reviews ADD COLUMN identifier_fingerprints jsonb NOT NULL DEFAULT '{}'::jsonb;
