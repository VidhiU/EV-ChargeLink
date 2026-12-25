CREATE TABLE gateway_orders (
    booking_id uuid PRIMARY KEY REFERENCES bookings(id),
    provider text NOT NULL CHECK (provider IN ('local_test', 'razorpay_test')),
    provider_order_id text,
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    next_check_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_order_id),
    UNIQUE (booking_id, provider)
);

CREATE TABLE gateway_payments (
    id uuid PRIMARY KEY,
    booking_id uuid NOT NULL,
    provider text NOT NULL,
    provider_reference text NOT NULL,
    status text NOT NULL CHECK (status IN ('authorized', 'captured', 'failed')),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    accepted boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    local_capture_at timestamptz,
    UNIQUE (provider, provider_reference),
    FOREIGN KEY (booking_id, provider) REFERENCES gateway_orders(booking_id, provider)
);
CREATE INDEX ix_gateway_payments_booking ON gateway_payments (booking_id);
CREATE INDEX ix_gateway_payments_local_capture ON gateway_payments (local_capture_at) WHERE status = 'authorized';

ALTER TABLE payment_attempts ADD COLUMN gateway_payment_id uuid UNIQUE REFERENCES gateway_payments(id);

CREATE TABLE gateway_refunds (
    id uuid PRIMARY KEY,
    payment_id uuid NOT NULL UNIQUE REFERENCES gateway_payments(id),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    reason text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('booking', 'extra_capture')),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'processing', 'processed', 'failed')),
    provider_reference text,
    created_at timestamptz NOT NULL DEFAULT now(),
    processed_at timestamptz,
    next_check_at timestamptz NOT NULL DEFAULT now(),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0)
);
CREATE INDEX ix_gateway_refunds_work ON gateway_refunds (next_check_at) WHERE status IN ('queued', 'processing');

ALTER TABLE booking_refunds ADD COLUMN gateway_refund_id uuid UNIQUE REFERENCES gateway_refunds(id);
ALTER TABLE booking_refunds ADD COLUMN status text NOT NULL DEFAULT 'processed' CHECK (status IN ('pending', 'processed', 'failed'));
ALTER TABLE booking_refunds ADD COLUMN processed_at timestamptz DEFAULT now();
UPDATE booking_refunds SET processed_at = created_at;

ALTER TABLE withdrawals ADD COLUMN payout_provider text CHECK (payout_provider IN ('local_test', 'razorpayx_test'));
ALTER TABLE withdrawals ADD COLUMN payout_status text CHECK (payout_status IN ('queued', 'processing', 'processed', 'failed', 'reversed'));
ALTER TABLE withdrawals ADD COLUMN payout_account_number text;
ALTER TABLE withdrawals ADD COLUMN payout_fund_account_id text;
ALTER TABLE withdrawals ADD COLUMN payout_next_check_at timestamptz;
ALTER TABLE withdrawals ADD COLUMN payout_attempts integer NOT NULL DEFAULT 0 CHECK (payout_attempts >= 0);
UPDATE withdrawals SET payout_provider = 'local_test', payout_status = 'processed' WHERE status = 'paid';
CREATE INDEX ix_gateway_payout_work ON withdrawals (payout_next_check_at) WHERE payout_status IN ('queued', 'processing', 'processed');

CREATE TABLE gateway_events (
    provider text NOT NULL CHECK (provider IN ('local_test', 'razorpay_test', 'razorpayx_test')),
    event_id text NOT NULL,
    event_type text NOT NULL,
    entity_reference text,
    body_digest text NOT NULL,
    outcome text NOT NULL DEFAULT 'received',
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, event_id)
);
CREATE INDEX ix_gateway_events_recent ON gateway_events (received_at DESC, event_id);
