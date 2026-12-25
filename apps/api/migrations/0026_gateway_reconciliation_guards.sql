ALTER TABLE gateway_payments ADD COLUMN captured_at timestamptz;
UPDATE gateway_payments SET captured_at = created_at WHERE status = 'captured';
CREATE UNIQUE INDEX uq_gateway_refund_reference ON gateway_refunds (provider_reference) WHERE provider_reference IS NOT NULL;
CREATE UNIQUE INDEX uq_gateway_payout_reference ON withdrawals (payout_provider, payout_reference)
    WHERE payout_provider IS NOT NULL AND payout_reference IS NOT NULL;
CREATE INDEX ix_gateway_orders_reconcile ON gateway_orders (next_check_at) WHERE provider = 'razorpay_test' AND provider_order_id IS NOT NULL;
