ALTER TABLE nvidia_document_reviews
    ADD COLUMN identifier_fingerprints jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD CONSTRAINT nvidia_document_identifier_fingerprints_object CHECK (jsonb_typeof(identifier_fingerprints) = 'object');
