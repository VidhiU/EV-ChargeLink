CREATE TABLE charger_revision_drafts (
    id uuid PRIMARY KEY,
    charger_id uuid NOT NULL REFERENCES chargers(id),
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    base_revision_id uuid NOT NULL REFERENCES charger_revisions(id),
    content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at timestamptz NOT NULL DEFAULT now(),
    submitted_revision_id uuid UNIQUE REFERENCES charger_revisions(id),
    discarded_at timestamptz,
    CHECK (num_nonnulls(submitted_revision_id, discarded_at) <= 1)
);

CREATE INDEX ix_charger_revision_drafts_operator_charger ON charger_revision_drafts(operator_id, charger_id, updated_at DESC)
    WHERE submitted_revision_id IS NULL AND discarded_at IS NULL;
