CREATE TABLE station_setup_drafts (
    id uuid PRIMARY KEY,
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    content jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at timestamptz NOT NULL DEFAULT now(),
    submitted_station_id uuid UNIQUE REFERENCES stations(id),
    discarded_at timestamptz,
    CHECK (num_nonnulls(submitted_station_id, discarded_at) <= 1)
);

CREATE INDEX ix_station_setup_drafts_operator ON station_setup_drafts(operator_id, updated_at DESC)
    WHERE submitted_station_id IS NULL AND discarded_at IS NULL;
