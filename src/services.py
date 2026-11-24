from __future__ import annotations

import inspect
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

from src import auth, backup, reports
from src.config import config
from src.models import BookCopy, Edition, LibraryCard, Loan, Reader, Reservation

logger = logging.getLogger("library_service")


class ServiceError(Exception):
    pass

class LibraryService:
    def __init__(self, session_factory: sessionmaker | None = None) -> None:
        if session_factory is None:
            engine          = create_engine(config.DATABASE_URL)
            session_factory = sessionmaker(bind=engine, 
                                           autoflush=False, 
                                           autocommit=False)
        
        self._session_factory = session_factory
        self.current_user     = None

    def get_session(self) -> Session:
        return self._session_factory()

    def login(self, username: str,
                    password: str) -> dict[str, Any]:
        user_obj = None
        for fn_name in ("authenticate_user",
                        "login",
                        "verify_user",
                        "authenticate"):
            fn = getattr(auth, fn_name, None)
            if not callable(fn):
                continue

            params = list(inspect.signature(fn).parameters.values())
            first_name = params[0].name if params else ""
            if first_name in ("session", "db", "s", "conn", "engine") or len(params) >= 3:
                with self.get_session() as session:
                    user_obj = fn(session, username, password)
            else:
                user_obj = fn(username, password)
            break

        if not user_obj:
            raise ServiceError("Неверный логин или пароль.")

        if isinstance(user_obj, dict):
            role        = str(user_obj.get("role", "reader")).lower()
            uname       = str(user_obj.get("username", username))
            card_number =     user_obj.get("card_number")
        else:
            role        = str(getattr(user_obj, "role", "reader")).lower()
            uname       = str(getattr(user_obj, "username", username))
            card_number =     getattr(user_obj, "card_number", None)

        self.current_user = {
            "username":    uname,
            "role":        role,
            "card_number": card_number,
        }
        logger.info("Вход выполнен: user=%s, role=%s", 
                    uname, role)
        return self.current_user

    def logout(self) -> None:
        if self.current_user:
            logger.info("Выход из системы: user=%s", 
                        self.current_user.get("username"))
        self.current_user = None

    def _require_role(self, 
                      allowed_roles: tuple[str, ...]) -> dict[str, Any]:
        if not self.current_user:
            raise ServiceError("Требуется вход в систему.")

        role = self.current_user.get("role", "").lower()
        if role not in allowed_roles:
            raise ServiceError(
                f"Недостаточно прав для роли '{role}'." 
                f" Требуется: {', '.join(allowed_roles)}."
            )
        return self.current_user

    def list_editions(self, search: str | None = None, 
                      limit: int = 20) -> list[dict[str, Any]]:
        with self.get_session() as session:
            query = session.query(Edition)
            if search:
                pattern = f"%{search.strip()}%"
                query   = query.filter(Edition.title.ilike(pattern))
            rows = query.order_by(Edition.id).limit(limit).all()
            return [
                {
                    "id":    e.id,
                    "title": getattr(e, "title", ""),
                    "year":  getattr(e, "publication_year", 
                             getattr(e, "year", None)),
                }
                for e in rows
            ]

    def issue_loan(self, card_number: str, 
                         inventory_number: str, 
                         days: int = 14) -> dict[str, Any]:
        self._require_role(("admin", "librarian"))
        if days <= 0:
            raise ServiceError(
                  "Срок выдачи должен быть положительным числом дней"
            )

        with self.get_session() as session:
            try:
                card = (
                       session
                       .query(LibraryCard)
                       .filter(LibraryCard.card_number == card_number)
                       .first()
                       )
                if not card:
                    raise ServiceError(
                          f"Читательский билет '{card_number}'"
                          " не найден"
                    )

                copy = (
                    session.query(BookCopy)
                    .filter(BookCopy.inventory_number == inventory_number)
                    .with_for_update()
                    .first()
                )
                if not copy:
                    raise ServiceError(
                          f"Экземпляр с инв. номером '{inventory_number}'"
                          " не найден"
                    )

                status = getattr(copy, "status", None)
                if status and status != "свободен":
                    raise ServiceError("Экземпляр недоступен для выдачи"
                                       f" (текущий статус: {status})")

                now_date = datetime.now().date()
                due_date = now_date + timedelta(days=days)

                loan = Loan(
                    library_card_id=card.id,
                    book_copy_id=copy.id,
                    issue_date=now_date,
                    due_date=due_date,
                    return_date=None,
                )
                if hasattr(copy, "status"):
                    copy.status = "выдан"

                session.add(loan)
                session.commit()
                session.refresh(loan)
                logger.info("Выдана книга: card=%s, inv=%s, loan_id=%s", 
                            card_number, inventory_number, loan.id)
                return {
                    "loan_id":          loan.id,
                    "card_number":      card_number,
                    "inventory_number": inventory_number,
                    "due_date":         str(due_date),
                }
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(
                      f"Ошибка при оформлении выдачи: {exc}"
                ) from exc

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
                    raise ServiceError(f"Выдача #{loan_id} уже закрыта"
                                       f" ({loan.return_date}).")

                today = datetime.now().date()
                loan.return_date = today

                copy = (
                        session.query(BookCopy)
                        .filter(BookCopy.id == loan.book_copy_id)
                        .first()
                       )
                if copy and hasattr(copy, "status"):
                    copy.status = "свободен"

                session.commit()
                logger.info("Возврат оформлен: loan_id=%s", loan_id)
                return {"loan_id": loan_id, "return_date": str(today)}
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(
                      f"Ошибка при оформлении возврата: {exc}"
                ) from exc

    def create_reservation(self, card_number: str, 
                                 edition_id: int) -> dict[str, Any]:
        user = self._require_role(("admin", "librarian", "reader"))
        if (
            user["role"] == "reader" and 
            user.get("card_number") and
            user["card_number"] != card_number
            ):
            raise ServiceError(
                  "Читатель может оформлять бронь только на свой читательский билет."
            )

        with self.get_session() as session:
            try:
                card = (session.query(LibraryCard)
                        .filter(LibraryCard.card_number == card_number)
                        .first()
                       )
                if not card:
                    raise ServiceError(
                          f"Читательский билет '{card_number}' не найден."
                    )

                edition = session.query(Edition).filter(Edition.id == edition_id).first()
                if not edition:
                    raise ServiceError(
                          f"Издание #{edition_id} не найдено."
                    )

                reservation = Reservation(
                    library_card_id  = card.id,
                    edition_id       = edition.id,
                    reservation_date = datetime.now().date(),
                    status           = "активно",
                )

                session.add(reservation)
                session.commit()
                session.refresh(reservation)
                return {
                    "reservation_id": reservation.id,
                    "card_number":    card_number,
                    "edition_id":     edition_id,
                }
            except ServiceError:
                session.rollback()
                raise
            except Exception as exc:
                session.rollback()
                raise ServiceError(
                      f"Ошибка при бронировании: {exc}"
                ) from exc

    def run_report(self, report_key: str, 
                         export_format: str | None = None, **kwargs: Any) -> Any:
        self._require_role(("admin", "librarian"))
        rep = reports.LibraryReports()
        try:
            mapping = {
                "debtors":  rep.report_debtors,
                "popular":  rep.report_popular_editions,
                "storage":  rep.report_storage_load,
                "supplies": rep.report_supplies_by_supplier,
                "history":  rep.report_reader_history,
            }
            if report_key not in mapping:
                raise ServiceError(
                      f"Неизвестный отчёт '{report_key}'."
                )
            return mapping[report_key](export_format=export_format, **kwargs)
        finally:
            rep.close()

    def run_backup(self) -> Path:
        self._require_role(("admin",))
        log       = backup.setup_logger()
        retention = int(getattr(config, "BACKUP_RETENTION_DAYS", 7))
        created   = backup.create_backup(log)
        if not created:
            raise ServiceError(
                  "Не удалось создать резервную копию."
                  " Подробности в backups/backup.log."
                  )

        backup.rotate_backups(log, retention_days=retention)
        return created
