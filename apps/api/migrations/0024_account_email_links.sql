ALTER TABLE accounts ADD COLUMN email_verified_at timestamptz;

CREATE TABLE account_email_links (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id),
    email varchar(254) NOT NULL,
    purpose text NOT NULL CHECK (purpose IN ('verify_email', 'reset_password')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    revoked_at timestamptz,
    sent_at timestamptz,
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 4),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > created_at)
);

CREATE INDEX ix_account_email_links_requests ON account_email_links (account_id, purpose, created_at DESC);
CREATE INDEX ix_account_email_links_delivery ON account_email_links (next_attempt_at, created_at)
    WHERE sent_at IS NULL AND consumed_at IS NULL AND revoked_at IS NULL AND attempts < 4;
