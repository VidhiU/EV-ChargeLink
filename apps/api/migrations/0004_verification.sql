CREATE TABLE verification_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    auto_decisions boolean NOT NULL DEFAULT false,
    approve_threshold integer NOT NULL DEFAULT 95 CHECK (approve_threshold BETWEEN 1 AND 100),
    reject_threshold integer NOT NULL DEFAULT 20 CHECK (reject_threshold BETWEEN 0 AND 99),
    audit_percent integer NOT NULL DEFAULT 10 CHECK (audit_percent BETWEEN 0 AND 100),
    prior_approvals integer NOT NULL DEFAULT 1 CHECK (prior_approvals >= 1),
    CHECK (reject_threshold < approve_threshold)
);
INSERT INTO verification_settings DEFAULT VALUES;

CREATE TABLE listing_verifications (
    id uuid PRIMARY KEY,
    station_revision_id uuid UNIQUE REFERENCES station_revisions(id),
    charger_revision_id uuid UNIQUE REFERENCES charger_revisions(id),
    outcome text NOT NULL DEFAULT 'pending' CHECK (outcome IN ('pending','pass','fail','manual','error')),
    confidence integer CHECK (confidence BETWEEN 0 AND 100),
    risk text CHECK (risk IN ('low','medium','high')),
    findings jsonb NOT NULL DEFAULT '[]'::jsonb,
    model_version text NOT NULL DEFAULT 'synthetic-fixture-v1',
    sampled boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    CHECK (num_nonnulls(station_revision_id, charger_revision_id) = 1)
);
CREATE INDEX ix_listing_verifications_pending ON listing_verifications (created_at) WHERE outcome = 'pending';

CREATE TABLE listing_appeals (
    id uuid PRIMARY KEY,
    decision_id uuid NOT NULL UNIQUE REFERENCES approval_decisions(id),
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    reason text NOT NULL,
    status text NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','approved','rejected')),
    reviewer_id uuid REFERENCES accounts(id),
    decision_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz
);
