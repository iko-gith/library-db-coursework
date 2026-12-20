import logging
import os
import subprocess
import sys
import json
import smtplib
import urllib.request

from email.message import EmailMessage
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
    db_host = os.getenv("DB_HOST") or str(getattr(config, "DB_HOST", "db"))
    db_port = os.getenv("DB_PORT") or str(getattr(config, "DB_PORT", 5432))
    db_name = os.getenv("DB_NAME") or str(getattr(config, "DB_NAME", "library_db"))
    db_user = os.getenv("DB_USER") or str(getattr(config, "DB_USER", "postgres"))
    db_password = os.getenv("DB_PASSWORD") or str(getattr(config, "DB_PASSWORD", ""))

    filename = BACKUP_DIR / f"{db_name}_{timestamp}.dump"

    env = os.environ.copy()
    env["PGPASSWORD"] = db_password

    cmd = [
        "pg_dump",
        "-h", db_host,
        "-p", db_port,
        "-U", db_user,
        "-d", db_name,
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


def restore_backup(
    dump_path: Path,
    target_db: str,
    logger: logging.Logger,
    db_user: str | None = None,
    db_password: str | None = None,
) -> bool:
    if not dump_path.exists():
        logger.error(f"Файл бэкапа не найден: {dump_path}")
        return False

    db_host = os.getenv("DB_HOST") or str(getattr(config, "DB_HOST", "db"))
    db_port = os.getenv("DB_PORT") or str(getattr(config, "DB_PORT", 5432))
    user = (
        db_user
        or os.getenv("DB_USER")
        or str(getattr(config, "DB_USER", "postgres"))
    )
    password = (
        db_password
        if db_password is not None
        else (os.getenv("DB_PASSWORD") or str(getattr(config, "DB_PASSWORD", "")))
    )

    env = os.environ.copy()
    if password:
        env["PGPASSWORD"] = password

    cmd = [
        "pg_restore",
        "-h", db_host,
        "-p", db_port,
        "-U", user,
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

def notify_admin_error(message: str, logger: logging.Logger) -> None:
    logger.error("Ошибка резервного копирования: %s", message)

    webhook_url = str(getattr(config, "BACKUP_ALERT_WEBHOOK_URL", "") or "").strip()
    admin_email = str(getattr(config, "BACKUP_ALERT_ADMIN_EMAIL", "") or "").strip()
    smtp_host = str(getattr(config, "SMTP_HOST", "") or "").strip()

    if webhook_url:
        try:
            payload = json.dumps({"text": f"[library_db backup error] {message}"}).encode("utf-8")
            req = urllib.request.Request(
                webhook_url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                logger.info("Уведомление администратору отправлено (HTTP %s)", resp.status)
        except Exception as exc:
            logger.error("Не удалось отправить уведомление администратору: %s", exc)

    if admin_email and smtp_host:
        try:
            smtp_port = int(getattr(config, "SMTP_PORT", 587) or 587)
            smtp_user = str(getattr(config, "SMTP_USER", "") or "").strip()
            smtp_password = str(getattr(config, "SMTP_PASSWORD", "") or "")
            smtp_from = str(getattr(config, "SMTP_FROM", "") or smtp_user or "backup@localhost").strip()

            msg = EmailMessage()
            msg["Subject"] = "Ошибка резервного копирования БД library_db"
            msg["From"] = smtp_from
            msg["To"] = admin_email
            msg.set_content(message)

            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                server.starttls()
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
            logger.info("Письмо с ошибкой бэкапа отправлено администратору на %s", admin_email)
        except Exception as exc:
            logger.error("Не удалось отправить email администратору: %s", exc)


def upload_backup_to_remote(dump_path: Path, logger: logging.Logger) -> bool:
    enabled = bool(getattr(config, "BACKUP_REMOTE_ENABLED", False))
    if not enabled:
        logger.warning(
            "Удалённая отправка отключена (BACKUP_REMOTE_ENABLED=false), файл %s оставлен локально",
            dump_path.name,
        )
        return True

    host = str(getattr(config, "BACKUP_REMOTE_HOST", "") or "").strip()
    user = str(getattr(config, "BACKUP_REMOTE_USER", "") or "").strip()
    port = int(getattr(config, "BACKUP_REMOTE_PORT", 22) or 22)
    remote_dir = str(getattr(config, "BACKUP_REMOTE_DIR", "") or "").strip()
    ssh_key = str(getattr(config, "BACKUP_SSH_KEY", "") or "").strip()

    if not host or not user or not remote_dir:
        notify_admin_error(
            "Не заданы BACKUP_REMOTE_HOST, BACKUP_REMOTE_USER или BACKUP_REMOTE_DIR при включённой отправке",
            logger,
        )
        return False

    cmd = ["scp", "-P", str(port), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if ssh_key:
        cmd.extend(["-i", ssh_key])
    cmd.extend([str(dump_path), f"{user}@{host}:{remote_dir.rstrip('/')}/{dump_path.name}"])

    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        logger.info("Резервная копия %s передана на %s@%s:%s", dump_path.name, user, host, remote_dir)
        return True
    except subprocess.CalledProcessError as exc:
        err_msg = exc.stderr.strip() if exc.stderr else str(exc)
        notify_admin_error(f"Сбой передачи {dump_path.name} на {user}@{host} ({err_msg})", logger)
        return False
    except FileNotFoundError:
        notify_admin_error("Утилита scp не найдена", logger)
        return False


if __name__ == "__main__":
    log = setup_logger()
    retention = int(getattr(config, "BACKUP_RETENTION_DAYS", 7))
    created = create_backup(log)
    if not created:
        notify_admin_error("Не удалось создать локальный дамп базы данных", log)
        sys.exit(1)

    if not upload_backup_to_remote(created, log):
        sys.exit(1)

    rotate_backups(log, retention_days=retention)
