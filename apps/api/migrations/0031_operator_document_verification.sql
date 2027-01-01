ALTER TABLE operator_documents ADD COLUMN ai_consent boolean NOT NULL DEFAULT false;

CREATE TABLE operator_ai_reviews (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES operator_documents(id),
    subject_name text NOT NULL,
    station_address text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'pass', 'manual', 'error')),
    attempt_id uuid,
    model text,
    prompt_version text,
    observation jsonb,
    findings jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz,
    UNIQUE (document_id, subject_name, station_address)
);
CREATE INDEX ix_operator_ai_review_work ON operator_ai_reviews (created_at)
    WHERE status IN ('queued', 'running');

CREATE TABLE verification_operator_ai_reviews (
    verification_id uuid NOT NULL REFERENCES listing_verifications(id),
    review_id uuid NOT NULL REFERENCES operator_ai_reviews(id),
    PRIMARY KEY (verification_id, review_id)
);

-- The new operator-document workflow publishes eligible submissions automatically.
UPDATE verification_settings SET auto_decisions = true WHERE id;
