CREATE TABLE booking_slots (
    id UUID NOT NULL, 
    charger_id UUID NOT NULL, 
    starts_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(charger_id) REFERENCES chargers (id), 
    CONSTRAINT uq_booking_slot_charger_start UNIQUE (charger_id, starts_at)
);

CREATE TABLE bookings (
    id UUID NOT NULL, 
    slot_id UUID NOT NULL, 
    driver_id UUID NOT NULL, 
    vehicle_id UUID NOT NULL, 
    request_id UUID NOT NULL, 
    status VARCHAR(20) DEFAULT 'pending_payment' NOT NULL, 
    amount_paise BIGINT NOT NULL, 
    commission_paise BIGINT NOT NULL, 
    hold_expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    confirmed_at TIMESTAMP WITH TIME ZONE, 
    release_eligible_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    snapshot JSONB NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT booking_status CHECK (status IN ('pending_payment', 'expired', 'confirmed', 'completed', 'cancelled')), 
    CONSTRAINT booking_amounts CHECK (amount_paise > 0 AND commission_paise BETWEEN 0 AND amount_paise), 
    FOREIGN KEY(driver_id) REFERENCES accounts (id), 
    FOREIGN KEY(slot_id) REFERENCES booking_slots (id), 
    FOREIGN KEY(vehicle_id) REFERENCES vehicles (id), 
    CONSTRAINT uq_booking_driver_request UNIQUE (driver_id, request_id)
);

CREATE INDEX ix_bookings_driver_id ON bookings (driver_id);

CREATE INDEX ix_bookings_pending_expiry ON bookings (hold_expires_at) WHERE status = 'pending_payment';

CREATE INDEX ix_bookings_slot_id ON bookings (slot_id);

CREATE UNIQUE INDEX uq_bookings_occupied_slot ON bookings (slot_id) WHERE status IN ('pending_payment', 'confirmed', 'completed');

CREATE TABLE submission_proofs (
    id UUID NOT NULL, 
    station_revision_id UUID, 
    charger_revision_id UUID, 
    filename VARCHAR(120) NOT NULL, 
    content BYTEA NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT submission_proof_one_revision CHECK (num_nonnulls(station_revision_id, charger_revision_id) = 1), 
    FOREIGN KEY(charger_revision_id) REFERENCES charger_revisions (id), 
    FOREIGN KEY(station_revision_id) REFERENCES station_revisions (id), 
    UNIQUE (charger_revision_id), 
    UNIQUE (station_revision_id)
);

CREATE TABLE payment_attempts (
    id UUID NOT NULL, 
    booking_id UUID NOT NULL, 
    request_id UUID NOT NULL, 
    status VARCHAR(16) NOT NULL, 
    amount_paise BIGINT NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT test_payment_status CHECK (status IN ('captured', 'declined')), 
    CONSTRAINT test_payment_amount CHECK (amount_paise > 0), 
    FOREIGN KEY(booking_id) REFERENCES bookings (id), 
    CONSTRAINT uq_payment_attempt_request UNIQUE (booking_id, request_id)
);

CREATE UNIQUE INDEX uq_payment_attempt_capture ON payment_attempts (booking_id) WHERE status = 'captured';

ALTER TABLE charger_revisions ADD COLUMN proposed_schedule JSONB;

ALTER TABLE station_revisions ADD COLUMN public_area VARCHAR(120);
