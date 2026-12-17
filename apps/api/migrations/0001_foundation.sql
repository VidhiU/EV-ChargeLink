CREATE TABLE accounts (
    id UUID NOT NULL, 
    role VARCHAR(16) NOT NULL, 
    display_name VARCHAR(120) NOT NULL, 
    phone VARCHAR(16), 
    email VARCHAR(254), 
    password_hash TEXT, 
    demo_only BOOLEAN DEFAULT false NOT NULL, 
    disabled_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT account_login_matches_role CHECK (
            (role = 'driver' AND phone IS NOT NULL AND password_hash IS NULL)
            OR (role IN ('operator', 'admin') AND email IS NOT NULL AND password_hash IS NOT NULL)
            ), 
    CONSTRAINT account_email_lowercase CHECK (email IS NULL OR email = lower(email)), 
    UNIQUE (email), 
    UNIQUE (phone)
);

CREATE TABLE auth_sessions (
    token_hash VARCHAR(64) NOT NULL, 
    account_id UUID NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (token_hash), 
    FOREIGN KEY(account_id) REFERENCES accounts (id)
);

CREATE INDEX ix_auth_sessions_account_id ON auth_sessions (account_id);

CREATE INDEX ix_auth_sessions_expires_at ON auth_sessions (expires_at);

CREATE TABLE operator_profiles (
    account_id UUID NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    operator_type VARCHAR(16) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (account_id), 
    CONSTRAINT operator_profile_type CHECK (operator_type IN ('authorized', 'private')), 
    FOREIGN KEY(account_id) REFERENCES accounts (id)
);

CREATE TABLE otp_challenges (
    id UUID NOT NULL, 
    account_id UUID NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    consumed_at TIMESTAMP WITH TIME ZONE, 
    failed_attempts SMALLINT DEFAULT 0 NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT otp_attempt_limit CHECK (failed_attempts BETWEEN 0 AND 5), 
    FOREIGN KEY(account_id) REFERENCES accounts (id)
);

CREATE INDEX ix_otp_challenges_account_id ON otp_challenges (account_id);

CREATE TABLE vehicles (
    id UUID NOT NULL, 
    driver_id UUID NOT NULL, 
    make VARCHAR(80) NOT NULL, 
    model VARCHAR(80) NOT NULL, 
    registration_number VARCHAR(32) NOT NULL, 
    battery_kwh NUMERIC(7, 2) NOT NULL, 
    connector_type VARCHAR(32) NOT NULL, 
    max_ac_kw NUMERIC(7, 2), 
    max_dc_kw NUMERIC(7, 2), 
    is_default BOOLEAN DEFAULT false NOT NULL, 
    archived_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT vehicle_charging_rates_positive CHECK ((max_ac_kw IS NULL OR max_ac_kw > 0) AND (max_dc_kw IS NULL OR max_dc_kw > 0)), 
    CONSTRAINT vehicle_battery_positive CHECK (battery_kwh > 0), 
    FOREIGN KEY(driver_id) REFERENCES accounts (id)
);

CREATE INDEX ix_vehicles_driver_id ON vehicles (driver_id);

CREATE UNIQUE INDEX uq_vehicles_active_default ON vehicles (driver_id) WHERE is_default AND archived_at IS NULL;

CREATE TABLE stations (
    id UUID NOT NULL, 
    operator_id UUID NOT NULL, 
    availability_status VARCHAR(16) DEFAULT 'active' NOT NULL, 
    archived_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT station_availability_status CHECK (availability_status IN ('active', 'paused', 'suspended', 'closed')), 
    FOREIGN KEY(operator_id) REFERENCES operator_profiles (account_id)
);

CREATE INDEX ix_stations_operator_id ON stations (operator_id);

CREATE TABLE chargers (
    id UUID NOT NULL, 
    station_id UUID NOT NULL, 
    availability_status VARCHAR(16) DEFAULT 'active' NOT NULL, 
    archived_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT charger_availability_status CHECK (availability_status IN ('active', 'paused', 'suspended')), 
    FOREIGN KEY(station_id) REFERENCES stations (id)
);

CREATE INDEX ix_chargers_station_id ON chargers (station_id);

CREATE TABLE station_revisions (
    id UUID NOT NULL, 
    station_id UUID NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    station_type VARCHAR(16) NOT NULL, 
    address TEXT NOT NULL, 
    latitude NUMERIC(9, 6) NOT NULL, 
    longitude NUMERIC(9, 6) NOT NULL, 
    facilities JSONB DEFAULT '[]'::jsonb NOT NULL, 
    approval_status VARCHAR(16) DEFAULT 'draft' NOT NULL, 
    is_published BOOLEAN DEFAULT false NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT station_published_approved CHECK (NOT is_published OR approval_status = 'approved'), 
    CONSTRAINT station_revision_approval_status CHECK (approval_status IN ('draft', 'submitted', 'under_review', 'approved', 'rejected', 'resubmitted')), 
    CONSTRAINT station_revision_type CHECK (station_type IN ('authorized', 'private')), 
    CONSTRAINT station_revision_latitude CHECK (latitude BETWEEN -90 AND 90), 
    CONSTRAINT station_revision_longitude CHECK (longitude BETWEEN -180 AND 180), 
    FOREIGN KEY(station_id) REFERENCES stations (id)
);

CREATE INDEX ix_station_revisions_station_id ON station_revisions (station_id);

CREATE UNIQUE INDEX uq_station_revisions_published ON station_revisions (station_id) WHERE is_published;

CREATE TABLE charger_operating_hours (
    id UUID NOT NULL, 
    charger_id UUID NOT NULL, 
    weekday SMALLINT NOT NULL, 
    opens_at TIME WITHOUT TIME ZONE NOT NULL, 
    closes_at TIME WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT charger_hours_ordered_times CHECK (closes_at IS NULL OR opens_at < closes_at), 
    CONSTRAINT charger_hours_valid_weekday CHECK (weekday BETWEEN 0 AND 6), 
    FOREIGN KEY(charger_id) REFERENCES chargers (id), 
    CONSTRAINT uq_charger_hours_start UNIQUE (charger_id, weekday, opens_at)
);

CREATE TABLE charger_revisions (
    id UUID NOT NULL, 
    charger_id UUID NOT NULL, 
    charger_type VARCHAR(2) NOT NULL, 
    connector_type VARCHAR(32) NOT NULL, 
    power_kw NUMERIC(7, 2) NOT NULL, 
    price_per_hour_paise BIGINT NOT NULL, 
    approval_status VARCHAR(16) DEFAULT 'draft' NOT NULL, 
    is_published BOOLEAN DEFAULT false NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT charger_published_approved CHECK (NOT is_published OR approval_status = 'approved'), 
    CONSTRAINT charger_revision_approval_status CHECK (approval_status IN ('draft', 'submitted', 'under_review', 'approved', 'rejected', 'resubmitted')), 
    CONSTRAINT charger_revision_type CHECK (charger_type IN ('AC', 'DC')), 
    CONSTRAINT charger_revision_power_positive CHECK (power_kw > 0), 
    CONSTRAINT charger_revision_price_positive CHECK (price_per_hour_paise > 0), 
    FOREIGN KEY(charger_id) REFERENCES chargers (id)
);

CREATE INDEX ix_charger_revisions_charger_id ON charger_revisions (charger_id);

CREATE UNIQUE INDEX uq_charger_revisions_published ON charger_revisions (charger_id) WHERE is_published;

CREATE TABLE approval_decisions (
    id UUID NOT NULL, 
    station_revision_id UUID, 
    charger_revision_id UUID, 
    actor_type VARCHAR(10) NOT NULL, 
    admin_id UUID, 
    decision VARCHAR(16) NOT NULL, 
    reason TEXT NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT approval_actor_matches_type CHECK ((actor_type = 'admin' AND admin_id IS NOT NULL) OR (actor_type = 'ai' AND admin_id IS NULL)), 
    CONSTRAINT approval_decision_type CHECK (decision IN ('approved', 'rejected', 'revoked')), 
    CONSTRAINT approval_reason_present CHECK (length(btrim(reason)) > 0), 
    CONSTRAINT approval_targets_one_revision CHECK (num_nonnulls(station_revision_id, charger_revision_id) = 1), 
    FOREIGN KEY(admin_id) REFERENCES accounts (id), 
    FOREIGN KEY(charger_revision_id) REFERENCES charger_revisions (id), 
    FOREIGN KEY(station_revision_id) REFERENCES station_revisions (id)
);

CREATE INDEX ix_approval_decisions_charger_revision_id ON approval_decisions (charger_revision_id);

CREATE INDEX ix_approval_decisions_station_revision_id ON approval_decisions (station_revision_id);
