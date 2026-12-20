import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from src.reports import LibraryReports
from src.services import LibraryService, ServiceError

raw_url = os.getenv("TEST_DATABASE_URL", "")
DATABASE_URL = (
    raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    if raw_url.startswith("postgresql://")
    else raw_url
)
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL не задан")


@pytest.fixture()
def db_session_factory():
    engine = create_engine(DATABASE_URL)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def test_reader_cannot_issue_loan(db_session_factory):
    svc = LibraryService(session_factory=db_session_factory)
    svc.current_user = {"id": 3, "username": "reader", "role": "reader", "card_number": "CARD-2026-0001"}

    with pytest.raises(ServiceError, match="Недостаточно прав"):
        svc.issue_loan("CARD-2026-0001", "INV-00001", days=7)


def test_issue_and_return_loan_transaction(db_session_factory):
    svc = LibraryService(session_factory=db_session_factory)
    svc.current_user = {"id": 2, "username": "librarian", "role": "librarian", "employee_id": 2}

    loan_id = None
    try:
        issued = svc.issue_loan("CARD-2026-0001", "INV-00001", days=14)
        loan_id = issued["loan_id"]

        with db_session_factory() as session:
            status = session.execute(
                text("SELECT status FROM book_copy WHERE inventory_number = 'INV-00001'")
            ).scalar_one()
            assert status == "выдан"

        returned = svc.return_loan(loan_id)
        assert returned["loan_id"] == loan_id

        with db_session_factory() as session:
            status = session.execute(
                text("SELECT status FROM book_copy WHERE inventory_number = 'INV-00001'")
            ).scalar_one()
            assert status == "в фонде"
    finally:
        if loan_id is not None:
            with db_session_factory() as session:
                session.execute(text("DELETE FROM loan WHERE id = :lid"), {"lid": loan_id})
                session.execute(
                    text("UPDATE book_copy SET status = 'в фонде' WHERE inventory_number = 'INV-00001'")
                )
                session.commit()


def test_issue_loan_rollback_on_missing_copy(db_session_factory):
    svc = LibraryService(session_factory=db_session_factory)
    svc.current_user = {"id": 2, "username": "librarian", "role": "librarian", "employee_id": 2}

    with db_session_factory() as session:
        before_count = session.execute(text("SELECT COUNT(*) FROM loan")).scalar_one()

    with pytest.raises(ServiceError):
        svc.issue_loan("CARD-2026-0001", "INV-NO-SUCH-COPY", days=7)

    with db_session_factory() as session:
        after_count = session.execute(text("SELECT COUNT(*) FROM loan")).scalar_one()
        assert after_count == before_count


def test_report_supplies_by_supplier():
    rep = LibraryReports(generated_by="admin (роль: admin)")
    try:
        report = rep.report_supplies_by_supplier(export_format=None)
        assert report["header"]["report_name"] == "Поступления по поставщикам"
        assert isinstance(report["data"], list)
    finally:
        rep.close()
