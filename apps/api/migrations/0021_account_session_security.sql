ALTER TABLE accounts ADD COLUMN password_changed_at timestamptz;
ALTER TABLE accounts ADD COLUMN last_signed_in_at timestamptz;

ALTER TABLE auth_sessions ADD COLUMN public_id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE;
ALTER TABLE auth_sessions ADD COLUMN client_label varchar(80);

UPDATE accounts a SET last_signed_in_at = latest.created_at
FROM (SELECT account_id, max(created_at) AS created_at FROM auth_sessions GROUP BY account_id) latest
WHERE latest.account_id = a.id;
