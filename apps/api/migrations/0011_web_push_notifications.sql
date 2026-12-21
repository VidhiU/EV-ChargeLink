CREATE TABLE push_subscriptions (
    id uuid PRIMARY KEY,
    session_hash varchar(64) NOT NULL UNIQUE REFERENCES auth_sessions(token_hash) ON DELETE CASCADE,
    endpoint text NOT NULL UNIQUE,
    p256dh text NOT NULL,
    auth_secret text NOT NULL,
    vapid_public_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE push_deliveries (
    notification_id uuid NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    subscription_id uuid NOT NULL REFERENCES push_subscriptions(id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at timestamptz NOT NULL DEFAULT now(),
    last_http_status integer,
    sent_at timestamptz,
    PRIMARY KEY (notification_id, subscription_id)
);
CREATE INDEX ix_push_deliveries_pending ON push_deliveries(available_at) WHERE status = 'pending';
