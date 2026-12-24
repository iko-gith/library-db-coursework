from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from src import backup, reports
from src.auth import authenticate_user, check_permission, hash_password, verify_password
from src.config import config
from src.models import (
    AppUser,
    BookCopy,
    Edition,
    Employee,
    LibraryCard,
    Loan,
    Reservation,
)

logger = logging.getLogger("library_service")


class ServiceError(Exception):
    """Ошибка бизнес-логики, валидации или доступа"""


class LibraryService:
    def __init__(self, session_factory: sessionmaker | None = None) -> None:
        if session_factory is None:
            engine = create_engine(config.DATABASE_URL)
            session_factory = sessionmaker(
                bind=engine,
                autoflush=False,
                autocommit=False,
            )
        self._session_factory = session_factory
        self.current_user: dict[str, Any] | None = None

    def get_session(self) -> Session:
        return self._session_factory()

    def login(self, username: str, password: str) -> dict[str, Any]:
        with self.get_session() as session:
            user: AppUser | None = authenticate_user(session, username, password)
            if not user:
                raise ServiceError("Неверный логин или пароль.")

            card_number: str | None = None
            if user.reader_id is not None:
                card = (
                    session.query(LibraryCard)
                    .filter(LibraryCard.reader_id == user.reader_id)
                    .first()
                )
                if card:
                    card_number = card.card_number

            self.current_user = {
                "id": user.id,
                "username": user.username,
                "role": user.role.lower(),
                "employee_id": user.employee_id,
                "reader_id": user.reader_id,
                "card_number": card_number,
            }
            logger.info("Вход выполнен: user=%s, role=%s", user.username, user.role)
            return self.current_user

    def logout(self) -> None:
        if self.current_user:
            logger.info("Выход из системы: user=%s", self.current_user.get("username"))
        self.current_user = None

    def change_password(
        self,
        user_id: int,
        old_password: str,
        new_password: str,
    ) -> dict[str, Any]:
        user_info = self._require_role(("admin", "librarian", "reader"))
        if user_info["id"] != user_id and user_info.get("role") != "admin":
            raise ServiceError("Недостаточно прав для смены пароля другого пользователя")
        if len(new_password) < 8:
            raise ServiceError("Новый пароль должен содержать не менее 8 символов")
        if old_password == new_password:
            raise ServiceError("Новый пароль должен отличаться от текущего")

        with self.get_session() as session:
            try:
                user = session.query(AppUser).filter(AppUser.id == user_id).first()
                if not user:
                    raise ServiceError("Пользователь не найден")
                if not verify_password(old_password, user.password_hash):
                    raise ServiceError("Текущий пароль указан неверно")

                user.password_hash = hash_password(new_password)
                session.commit()
                logger.info("Пароль изменён (user=%s)", user.username)
                return {
                    "user_id": user.id,
                    "username": user.username,
                    "changed": True,
                }
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(f"Ошибка при смене пароля: {exc}") from exc

    def list_users(self) -> list[dict[str, Any]]:
        self._require_role(("admin",))
        with self.get_session() as session:
            users = session.query(AppUser).order_by(AppUser.id).all()
            return [
                {
                    "id": u.id,
                    "username": u.username,
                    "role": u.role,
                    "is_active": u.is_active,
                }
                for u in users
            ]

    def set_user_active(self, target_username: str, is_active: bool) -> dict[str, Any]:
        actor = self._require_role(("admin",))
        clean_username = target_username.strip()
        if not clean_username:
            raise ServiceError("Укажите логин пользователя")
        if not is_active and clean_username == actor.get("username"):
            raise ServiceError("Администратор не может заблокировать собственную учётную запись")

        with self.get_session() as session:
            try:
                target = session.query(AppUser).filter(AppUser.username == clean_username).first()
                if not target:
                    raise ServiceError(f"Пользователь '{clean_username}' не найден")

                target.is_active = bool(is_active)
                session.commit()
                status_label = "активирована" if is_active else "заблокирована"
                logger.info(
                    "Учётная запись %s (target=%s, by=%s)",
                    status_label,
                    target.username,
                    actor.get("username"),
                )
                return {
                    "user_id": target.id,
                    "username": target.username,
                    "is_active": target.is_active,
                }
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(f"Ошибка при изменении статуса учётной записи: {exc}") from exc

    def _require_role(self, allowed_roles: tuple[str, ...]) -> dict[str, Any]:
        if not self.current_user:
            raise ServiceError("Требуется вход в систему.")
        role = str(self.current_user.get("role", "")).lower()
        if not check_permission(role, list(allowed_roles)):
            raise ServiceError(
                f"Недостаточно прав для роли '{role}'. "
                f"Требуется: {', '.join(allowed_roles)}."
            )
        return self.current_user

    def _resolve_employee_id(self, session: Session, explicit_employee_id: int | None = None) -> int:
        if explicit_employee_id is not None:
            emp = session.query(Employee).filter(Employee.id == explicit_employee_id).first()
            if not emp:
                raise ServiceError(f"Сотрудник #{explicit_employee_id} не найден.")
            return emp.id

        if self.current_user and self.current_user.get("employee_id") is not None:
            return int(self.current_user["employee_id"])

        fallback_emp = session.query(Employee).order_by(Employee.id).first()
        if fallback_emp:
            return fallback_emp.id

        raise ServiceError("Не указан сотрудник, оформляющий выдачу (employee_id).")

    def list_editions(self, search: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with self.get_session() as session:
            query = session.query(Edition)
            if search:
                pattern = f"%{search.strip()}%"
                query = query.filter(Edition.title.ilike(pattern))
            rows = query.order_by(Edition.id).limit(limit).all()
            return [
                {
                    "id": e.id,
                    "title": e.title,
                    "publish_year": e.publish_year,
                    "publisher_id": e.publisher_id,
                }
                for e in rows
            ]

    def issue_loan(
        self,
        card_number: str,
        inventory_number: str,
        days: int = 14,
        employee_id: int | None = None,
    ) -> dict[str, Any]:
        self._require_role(("admin", "librarian"))
        if days <= 0:
            raise ServiceError("Срок выдачи должен быть положительным числом дней.")

        with self.get_session() as session:
            try:
                card = (
                    session.query(LibraryCard)
                    .filter(LibraryCard.card_number == card_number)
                    .first()
                )
                if not card:
                    raise ServiceError(f"Читательский билет '{card_number}' не найден.")

                copy = (
                    session.query(BookCopy)
                    .filter(BookCopy.inventory_number == inventory_number)
                    .with_for_update()
                    .first()
                )
                if not copy:
                    raise ServiceError(f"Экземпляр с инв. номером '{inventory_number}' не найден.")

                if copy.status not in ("в фонде", "свободен"):
                    raise ServiceError(
                        f"Экземпляр недоступен для выдачи (текущий статус: '{copy.status}')."
                    )

                resolved_employee_id = self._resolve_employee_id(session, employee_id)
                now_date = datetime.now().date()
                due_date = now_date + timedelta(days=days)

                loan = Loan(
                    library_card_id=card.id,
                    book_copy_id=copy.id,
                    employee_id=resolved_employee_id,
                    issue_date=now_date,
                    due_date=due_date,
                    return_date=None,
                )
                copy.status = "выдан"

                session.add(loan)
                session.commit()
                session.refresh(loan)
                logger.info(
                    "Выдана книга: card=%s, inv=%s, loan_id=%s",
                    card_number,
                    inventory_number,
                    loan.id,
                )
                return {
                    "loan_id": loan.id,
                    "card_number": card_number,
                    "inventory_number": inventory_number,
                    "employee_id": resolved_employee_id,
                    "due_date": str(due_date),
                }
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(f"Ошибка при оформлении выдачи: {exc}") from exc

    def return_loan(self, loan_id: int) -> dict[str, Any]:
        self._require_role(("admin", "librarian"))

        with self.get_session() as session:
            try:
                loan = (
                    session.query(Loan)
                    .filter(Loan.id == loan_id)
                    .with_for_update()
                    .first()
                )
                if not loan:
                    raise ServiceError(f"Запись о выдаче #{loan_id} не найдена.")
                if loan.return_date is not None:
                    raise ServiceError(
                        f"Выдача #{loan_id} уже закрыта ({loan.return_date})."
                    )

                today = datetime.now().date()
                loan.return_date = today

                copy = (
                    session.query(BookCopy)
                    .filter(BookCopy.id == loan.book_copy_id)
                    .with_for_update()
                    .first()
                )
                if copy:
                    copy.status = "в фонде"

                session.commit()
                logger.info("Возврат оформлен: loan_id=%s", loan_id)
                return {"loan_id": loan_id, "return_date": str(today)}
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(f"Ошибка при оформлении возврата: {exc}") from exc

    def create_reservation(
        self,
        card_number: str,
        edition_id: int,
        hold_days: int = 7,
    ) -> dict[str, Any]:
        user = self._require_role(("admin", "librarian", "reader"))
        if hold_days <= 0:
            raise ServiceError("Срок действия брони должен быть положительным.")
        if user["role"] == "reader":
            if not user.get("card_number") or user["card_number"] != card_number:
                raise ServiceError(
                    "Читатель может оформлять бронь только на свой читательский билет."
                )

        with self.get_session() as session:
            try:
                card = (
                    session.query(LibraryCard)
                    .filter(LibraryCard.card_number == card_number)
                    .first()
                )
                if not card:
                    raise ServiceError(f"Читательский билет '{card_number}' не найден.")

                edition = session.query(Edition).filter(Edition.id == edition_id).first()
                if not edition:
                    raise ServiceError(f"Издание #{edition_id} не найдено.")

                now_date = datetime.now().date()
                reservation = Reservation(
                    library_card_id=card.id,
                    edition_id=edition.id,
                    reservation_date=now_date,
                    valid_until=now_date + timedelta(days=hold_days),
                    status="активна",
                )
                session.add(reservation)
                session.commit()
                session.refresh(reservation)
                return {
                    "reservation_id": reservation.id,
                    "card_number": card_number,
                    "edition_id": edition_id,
                    "valid_until": str(reservation.valid_until),
                }
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(f"Ошибка при бронировании: {exc}") from exc


    def run_report(
        self,
        report_key: str,
        export_format: str | None = None,
        **kwargs: Any,
    ) -> Any:
        user = self._require_role(("admin", "librarian"))
        generated_by = f"{user.get('username')} (роль: {user.get('role')})"
        rep = reports.LibraryReports(generated_by=generated_by)
        try:
            mapping = {
                "debtors": rep.report_debtors,
                "popular": rep.report_popular_editions,
                "storage": rep.report_storage_load,
                "supplies": rep.report_supplies_by_supplier,
                "history": rep.report_reader_history,
                "frequent": rep.report_frequent_borrowers
            }
            if report_key not in mapping:
                raise ServiceError(f"Неизвестный отчёт '{report_key}'.")
            return mapping[report_key](export_format=export_format, **kwargs)
        finally:
            rep.close()

    def run_backup(self) -> Path:
        self._require_role(("admin",))
        log = backup.setup_logger()
        retention = int(getattr(config, "BACKUP_RETENTION_DAYS", 7))
        created = backup.create_backup(log)
        if not created:
            raise ServiceError(
                "Не удалось создать резервную копию. Подробности в backups/backup.log."
            )
        if not backup.upload_backup_to_remote(created, log):
            raise ServiceError(
                "Локальный дамп создан, отправка на удалённый узел не удалась. "
                "Подробности в backups/backup.log."
            )
        backup.rotate_backups(log, retention_days=retention)
        return created
