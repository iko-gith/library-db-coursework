import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from src.config import config

BACKUP_DIR = BASE_DIR / "backups"
LOG_FILE   = BACKUP_DIR / "backup.log"

def setup_logger() -> logging.Logger:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("db_backup")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger


def create_backup(logger: logging.Logger) -> Path | None:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    db_name   = getattr(config, "DB_NAME", "library_db")
    filename  = BACKUP_DIR / f"{db_name}_{timestamp}.dump"

    env = os.environ.copy()
    env["PGPASSWORD"] = str(getattr(config, "DB_PASSWORD", ""))

    cmd = [
        "pg_dump",
        "-h", str(getattr(config, "DB_HOST", "localhost")),
        "-p", str(getattr(config, "DB_PORT", 5432)),
        "-U", str(getattr(config, "DB_USER", "postgres")),
        "-d", str(db_name),
        "-F", "c",
        "-f", str(filename),
    ]

    try:
        subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
        size_kb = filename.stat().st_size / 1024
        logger.info(f"Резервная копия создана: {filename.name} ({size_kb:.1f} КБ)")
        return filename
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else str(e)
        logger.error(f"Ошибка создания резервной копии: {err_msg}")
        return None
    except FileNotFoundError:
        logger.error("Утилита pg_dump не найдена. Проверьте установку postgresql-client / postgresql-contrib.")
        return None


def rotate_backups(logger: logging.Logger, retention_days: int = 7) -> None:
    cutoff = datetime.now() - timedelta(days=retention_days)
    removed = 0

    for file_path in BACKUP_DIR.glob("*.dump"):
        mtime = datetime.fromtimestamp(file_path.stat().st_mtime)
        if mtime < cutoff:
            try:
                file_path.unlink()
                removed += 1
                logger.info(f"Удалена устаревшая копия по политике ротации: {file_path.name}")
            except OSError as e:
                logger.error(f"Не удалось удалить старый бэкап {file_path.name}: {e}")

    logger.info(f"Ротация завершена (срок хранения: {retention_days} дн., удалено файлов: {removed})")


def restore_backup(dump_path: Path, target_db: str, logger: logging.Logger) -> bool:
    if not dump_path.exists():
        logger.error(f"Файл бэкапа не найден: {dump_path}")
        return False

    env = os.environ.copy()
    env["PGPASSWORD"] = str(getattr(config, "DB_PASSWORD", ""))

    cmd = [
        "pg_restore",
        "-h", str(getattr(config, "DB_HOST", "localhost")),
        "-p", str(getattr(config, "DB_PORT", 5432)),
        "-U", str(getattr(config, "DB_USER", "postgres")),
        "-d", target_db,
        "--no-owner",
        "--no-privileges",
        str(dump_path),
    ]

    try:
        subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
        logger.info(f"База данных '{target_db}' успешно восстановлена из {dump_path.name}")
        return True
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else str(e)
        logger.error(f"Ошибка восстановления в '{target_db}': {err_msg}")
        return False


if __name__ == "__main__":
    log = setup_logger()
    retention = int(getattr(config, "BACKUP_RETENTION_DAYS", 7))
    created = create_backup(log)
    if created:
        rotate_backups(log, retention_days=retention)
