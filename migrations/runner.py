import os
import sys
from pathlib import Path
import psycopg2

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from src.config import config

MIGRATIONS_DIR = Path(__file__).resolve().parent


def get_conn():
    host = os.getenv("DB_HOST") or getattr(config, "DB_HOST", "localhost")
    port = int(os.getenv("DB_PORT") or getattr(config, "DB_PORT", 5432))
    database = os.getenv("DB_NAME") or getattr(config, "DB_NAME", "library_test")
    user = (
        os.getenv("DB_ADMIN_USER")
        or os.getenv("DB_USER")
        or getattr(config, "DB_USER", "postgres")
    )
    password = (
        os.getenv("DB_ADMIN_PASSWORD")
        or os.getenv("DB_PASSWORD")
        or getattr(config, "DB_PASSWORD", "")
    )
    return psycopg2.connect(
        host=host,
        port=port,
        database=database,
        user=user,
        password=password,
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
