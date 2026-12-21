CREATE INDEX ix_complaints_history ON complaints (created_at DESC, id DESC);

CREATE INDEX ix_audit_booking_cancellation ON audit_log (target_id, created_at DESC, id DESC)
WHERE action = 'booking_cancelled';
