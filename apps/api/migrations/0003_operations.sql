ALTER TABLE bookings
    ADD COLUMN cancelled_at timestamptz,
    ADD COLUMN cancellation_reason text,
    ADD COLUMN settled_at timestamptz;
UPDATE bookings SET settled_at = release_eligible_at WHERE status = 'completed';

CREATE TABLE platform_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    commission_bps integer NOT NULL DEFAULT 1000 CHECK (commission_bps BETWEEN 0 AND 10000),
    hold_minutes integer NOT NULL DEFAULT 15 CHECK (hold_minutes BETWEEN 1 AND 60),
    escrow_hours integer NOT NULL DEFAULT 5 CHECK (escrow_hours BETWEEN 1 AND 168),
    advance_days integer NOT NULL DEFAULT 7 CHECK (advance_days BETWEEN 1 AND 90),
    escalation_hours integer NOT NULL DEFAULT 24 CHECK (escalation_hours BETWEEN 1 AND 168),
    minimum_withdrawal_paise bigint NOT NULL DEFAULT 10000 CHECK (minimum_withdrawal_paise > 0)
);
INSERT INTO platform_settings DEFAULT VALUES;

CREATE TABLE booking_refunds (
    booking_id uuid PRIMARY KEY REFERENCES bookings(id),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE complaints (
    id uuid PRIMARY KEY,
    booking_id uuid NOT NULL UNIQUE REFERENCES bookings(id),
    category text NOT NULL CHECK (category IN ('charger_fault', 'operator_unavailable', 'other')),
    description text NOT NULL,
    status text NOT NULL DEFAULT 'raised' CHECK (status IN ('raised','under_review','rejected','resolved','withdrawn')),
    assigned_to text NOT NULL DEFAULT 'operator' CHECK (assigned_to IN ('operator','admin')),
    appeal_until timestamptz,
    filename text,
    attachment bytea,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE complaint_events (
    id uuid PRIMARY KEY,
    complaint_id uuid NOT NULL REFERENCES complaints(id),
    actor_id uuid NOT NULL REFERENCES accounts(id),
    action text NOT NULL,
    remark text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_complaint_events_complaint_id ON complaint_events (complaint_id, created_at);

CREATE TABLE withdrawals (
    id uuid PRIMARY KEY,
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    balance_at_request_paise bigint NOT NULL,
    status text NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','paid','rejected')),
    reason text,
    decided_by uuid REFERENCES accounts(id),
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_withdrawals_operator ON withdrawals (operator_id, created_at);

CREATE TABLE station_favorites (
    driver_id uuid REFERENCES accounts(id),
    station_id uuid REFERENCES stations(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (driver_id, station_id)
);

CREATE TABLE station_reviews (
    booking_id uuid PRIMARY KEY REFERENCES bookings(id),
    station_id uuid NOT NULL REFERENCES stations(id),
    driver_id uuid NOT NULL REFERENCES accounts(id),
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    content text,
    created_at timestamptz NOT NULL DEFAULT now(),
    removed_at timestamptz
);
CREATE INDEX ix_station_reviews_station ON station_reviews (station_id, created_at) WHERE removed_at IS NULL;

CREATE TABLE notifications (
    id uuid PRIMARY KEY,
    recipient_id uuid NOT NULL REFERENCES accounts(id),
    event_key text NOT NULL,
    message text NOT NULL,
    link text,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (recipient_id, event_key)
);
CREATE INDEX ix_notifications_inbox ON notifications (recipient_id, created_at DESC);

CREATE TABLE audit_log (
    id uuid PRIMARY KEY,
    actor_id uuid REFERENCES accounts(id),
    actor_type text NOT NULL CHECK (actor_type IN ('user','system','ai')),
    action text NOT NULL,
    target_id uuid,
    reason text,
    data jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_log_recent ON audit_log (created_at DESC);

CREATE FUNCTION block_audit_log_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Audit log is append-only';
END;
$$;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
FOR EACH STATEMENT EXECUTE FUNCTION block_audit_log_rewrite();

INSERT INTO audit_log (id, actor_id, actor_type, action, target_id, reason, created_at)
SELECT id, admin_id, CASE WHEN actor_type = 'ai' THEN 'ai' ELSE 'user' END,
       'listing_' || decision, coalesce(station_revision_id, charger_revision_id), reason, created_at
FROM approval_decisions;
