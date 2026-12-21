from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from app.database import Connection


def notify(db: Connection, account: UUID, key: str, message: str, link: str | None = None) -> None:
    db.execute("""
        WITH notice AS (
            INSERT INTO notifications (id, recipient_id, event_key, message, link) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (recipient_id, event_key) DO NOTHING RETURNING id, recipient_id
        )
        INSERT INTO push_deliveries (notification_id, subscription_id)
        SELECT notice.id, p.id FROM notice JOIN auth_sessions s ON s.account_id = notice.recipient_id
        JOIN push_subscriptions p ON p.session_hash = s.token_hash
        JOIN accounts a ON a.id = s.account_id
        WHERE s.expires_at > now() AND a.disabled_at IS NULL
        FOR KEY SHARE OF p
    """, (uuid4(), account, key, message, link))


def notify_admins(db: Connection, key: str, message: str, link: str) -> None:
    for account in db.execute("SELECT id FROM accounts WHERE role = 'admin' AND disabled_at IS NULL").fetchall():
        notify(db, account["id"], key, message, link)


def audit(db: Connection, action: str, target: UUID | None, actor: UUID | None = None,
          reason: str | None = None, data: dict | None = None, *, automated: bool = False) -> None:
    actor_type = "ai" if automated else "user" if actor else "system"
    db.execute("""
        INSERT INTO audit_log (id, actor_id, actor_type, action, target_id, reason, data)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
    """, (uuid4(), actor, actor_type, action, target, reason, Jsonb(data or {})))
