from pathlib import Path

from app.database import connect

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def migrate() -> None:
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(528330001)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        files = {path.name.split("_", 1)[0]: path for path in sorted(MIGRATIONS.glob("*.sql"))}
        applied = {row["version"] for row in db.execute("SELECT version FROM schema_migrations")}
        if not applied and db.execute("SELECT to_regclass('alembic_version') AS legacy").fetchone()["legacy"]:
            legacy = db.execute("SELECT version_num FROM alembic_version").fetchall()
            if len(legacy) != 1 or legacy[0]["version_num"] not in {"0001", "0002"}:
                raise RuntimeError("Unrecognized legacy schema version.")
            for version in files:
                if version <= legacy[0]["version_num"]:
                    db.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
                    applied.add(version)
        if not applied <= files.keys():
            raise RuntimeError("Database contains migration versions missing from this application.")
        for version, path in files.items():
            if version not in applied:
                db.execute(path.read_text(encoding="utf-8"), prepare=False)
                db.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
                print(f"Applied {path.name}")


if __name__ == "__main__":
    migrate()
