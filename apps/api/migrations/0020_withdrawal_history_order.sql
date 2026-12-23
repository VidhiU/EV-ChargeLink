CREATE INDEX ix_withdrawals_operator_history ON withdrawals (operator_id, created_at DESC, id DESC);
CREATE INDEX ix_withdrawals_history ON withdrawals (created_at DESC, id DESC);
DROP INDEX ix_withdrawals_operator;
