import os
import sys
from pathlib import Path
import psycopg2

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from src.config import config

MIGRATIONS_DIR = Path(__file__).resolve().parent


def get_conn():
    return psycopg2.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        database=config.DB_NAME,
        user=os.getenv("DB_ADMIN_USER", config.DB_USER),
        password=os.getenv("DB_ADMIN_PASSWORD", config.DB_PASSWORD),
    )


def ensure_table(cur):
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    VARCHAR(64) PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )


def upgrade():
    files = sorted(MIGRATIONS_DIR.glob("*_up.sql"))
    with get_conn() as conn:
        with conn.cursor() as cur:
            ensure_table(cur)
            cur.execute("SELECT version FROM schema_migrations;")
            applied = {r[0] for r in cur.fetchall()}

            for path in files:
                version = path.stem.replace("_up", "")
                if version in applied:
                    continue
                sql = path.read_text(encoding="utf-8")
                cur.execute(sql)
                cur.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s);",
                    (version,),
                )
                print(f"Applied: {version}")


def downgrade(steps: int = 1):
    with get_conn() as conn:
        with conn.cursor() as cur:
            ensure_table(cur)
            cur.execute(
                "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT %s;",
                (steps,),
            )
            versions = [r[0] for r in cur.fetchall()]

            for version in versions:
                down_path = MIGRATIONS_DIR / f"{version}_down.sql"
                if not down_path.exists():
                    raise RuntimeError(f"Нет файла отката для {version}")
                sql = down_path.read_text(encoding="utf-8")
                cur.execute(sql)
                cur.execute("DELETE FROM schema_migrations WHERE version = %s;", (version,))
                print(f"Reverted: {version}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "upgrade"
    if cmd == "upgrade":
        upgrade()
    elif cmd == "downgrade":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 1
        downgrade(n)
