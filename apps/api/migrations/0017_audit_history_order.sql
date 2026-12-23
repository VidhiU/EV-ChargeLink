CREATE INDEX ix_audit_log_history ON audit_log (created_at DESC, id DESC);
DROP INDEX ix_audit_log_recent;
