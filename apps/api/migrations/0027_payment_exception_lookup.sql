CREATE INDEX ix_failed_gateway_refunds_history ON gateway_refunds (created_at DESC, id DESC)
    WHERE status = 'failed';
CREATE INDEX ix_pending_gateway_payouts_history ON withdrawals ((coalesce(decided_at, created_at)) DESC, id DESC)
    WHERE payout_status IN ('queued', 'processing');
CREATE INDEX ix_gateway_events_entity_history ON gateway_events (provider, entity_reference, received_at DESC, event_id DESC)
    WHERE entity_reference IS NOT NULL;
CREATE INDEX ix_payment_exception_rechecks ON audit_log (target_id, created_at DESC, id DESC)
    WHERE action = 'payment_exception_rechecked';
