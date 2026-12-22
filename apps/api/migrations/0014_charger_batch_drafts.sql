CREATE TABLE charger_batch_drafts (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES stations(id),
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    chargers jsonb NOT NULL CHECK (jsonb_typeof(chargers) = 'array'),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at timestamptz NOT NULL DEFAULT now(),
    submitted_charger_ids uuid[],
    discarded_at timestamptz,
    CHECK (num_nonnulls(submitted_charger_ids, discarded_at) <= 1)
);

CREATE INDEX ix_charger_batch_drafts_station_operator ON charger_batch_drafts(station_id, operator_id, updated_at DESC)
    WHERE submitted_charger_ids IS NULL AND discarded_at IS NULL;
