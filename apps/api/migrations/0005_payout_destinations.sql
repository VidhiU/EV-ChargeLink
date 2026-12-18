ALTER TABLE operator_profiles ADD COLUMN payout_destination text NOT NULL DEFAULT 'demo_wallet'
    CHECK (payout_destination IN ('demo_wallet', 'demo_bank'));

ALTER TABLE withdrawals ADD COLUMN payout_destination text NOT NULL DEFAULT 'demo_wallet'
    CHECK (payout_destination IN ('demo_wallet', 'demo_bank'));

ALTER TABLE withdrawals ADD COLUMN payout_reference text;
UPDATE withdrawals SET payout_reference = 'DEMO-' || id::text WHERE status = 'paid';
