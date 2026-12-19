import os
import sys
from pathlib import Path
import psycopg2

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from src.auth import hash_password
from src.config import config


def seed_users() -> None:
    admin_pass  = os.getenv("SEED_ADMIN_PASSWORD", "AdminPass123")
    lib_pass    = os.getenv("SEED_LIB_PASSWORD", "LibPass123")
    reader_pass = os.getenv("SEED_READER_PASSWORD", "ReaderPass123")

    users = [
        ("admin", admin_pass, "admin", 1, None),
        ("librarian", lib_pass, "librarian", 2, None),
        ("reader", reader_pass, "reader", None, 1),
    ]

    conn = psycopg2.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        database=config.DB_NAME,
        user=os.getenv("DB_ADMIN_USER", config.DB_USER),
        password=os.getenv("DB_ADMIN_PASSWORD", config.DB_PASSWORD),
    )
    try:
        with conn:
            with conn.cursor() as cur:
                for username, plain, role, emp_id, reader_id in users:
                    pwd_hash = hash_password(plain)
                    cur.execute(
                        """
                        INSERT INTO app_user (username, password_hash, role, employee_id, reader_id, is_active)
                        VALUES (%s, %s, %s, %s, %s, TRUE)
                        ON CONFLICT (username) DO UPDATE
                        SET password_hash = EXCLUDED.password_hash,
                            role = EXCLUDED.role,
                            is_active = TRUE;
                        """,
                        (username, pwd_hash, role, emp_id, reader_id),
                    )
        print("Учётные записи admin / librarian / reader обновлены")
    finally:
        conn.close()


if __name__ == "__main__":
    seed_users()
