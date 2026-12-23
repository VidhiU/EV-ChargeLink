CREATE TABLE listing_verification_audits (
    verification_id uuid PRIMARY KEY REFERENCES listing_verifications(id),
    reviewer_id uuid NOT NULL REFERENCES accounts(id),
    outcome text NOT NULL CHECK (outcome IN ('reviewed', 'revoked')),
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 600),
    reviewed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_listing_verifications_sampled ON listing_verifications (completed_at DESC, id DESC)
    WHERE sampled AND completed_at IS NOT NULL;
