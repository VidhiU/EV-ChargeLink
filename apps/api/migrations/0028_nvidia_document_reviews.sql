CREATE TABLE nvidia_document_reviews (
    verification_id uuid NOT NULL REFERENCES listing_verifications(id),
    source text NOT NULL CHECK (source IN ('profile', 'listing')),
    document_id uuid NOT NULL,
    attempt_id uuid NOT NULL,
    requested_by uuid NOT NULL REFERENCES accounts(id),
    model text NOT NULL,
    prompt_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    observation jsonb,
    failure text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    PRIMARY KEY (verification_id, source, document_id),
    CHECK ((status = 'running' AND completed_at IS NULL AND observation IS NULL AND failure IS NULL)
        OR (status = 'completed' AND completed_at IS NOT NULL AND observation IS NOT NULL AND failure IS NULL)
        OR (status = 'failed' AND completed_at IS NOT NULL AND observation IS NULL AND failure IS NOT NULL))
);
