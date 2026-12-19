ALTER TABLE accounts DROP CONSTRAINT account_login_matches_role;

ALTER TABLE accounts ADD CONSTRAINT account_login_matches_role CHECK (
    (role IN ('driver', 'operator', 'admin') AND email IS NOT NULL AND password_hash IS NOT NULL)
    OR (role = 'driver' AND phone IS NOT NULL AND password_hash IS NULL)
);

-- Invalidate sessions issued before the driver switched from phone to email credentials.
DELETE FROM auth_sessions s USING accounts a
WHERE s.account_id = a.id AND a.role = 'driver' AND a.password_hash IS NULL;
