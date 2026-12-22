CREATE TABLE station_revision_drafts (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES stations(id),
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    base_revision_id uuid NOT NULL REFERENCES station_revisions(id),
    content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at timestamptz NOT NULL DEFAULT now(),
    submitted_revision_id uuid UNIQUE REFERENCES station_revisions(id),
    discarded_at timestamptz,
    CHECK (num_nonnulls(submitted_revision_id, discarded_at) <= 1)
);

CREATE INDEX ix_station_revision_drafts_station_operator ON station_revision_drafts(station_id, operator_id, updated_at DESC)
    WHERE submitted_revision_id IS NULL AND discarded_at IS NULL;
