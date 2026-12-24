import sys
from pathlib import Path
import csv
import json
from datetime import datetime
from sqlalchemy import create_engine, func, desc, case, cast, Date
from sqlalchemy.orm import sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports_out"
sys.path.append(str(BASE_DIR))

from src.config import config
from src.models import Loan, BookCopy, Edition, Reader, LibraryCard, Fine, Supplier, Supply, StorageLocation
from openpyxl import Workbook
from typing import Any

class LibraryReports:
    def __init__(self, generated_by: str | dict[str, Any] | None = None):
        engine = create_engine(config.DATABASE_URL)
        SessionLocal = sessionmaker(bind=engine)
        self.session = SessionLocal()
        if isinstance(generated_by, dict):
            self.generated_by = self._format_generated_by(generated_by)
        else:
            self.generated_by = generated_by or "Неизвестный пользователь"

    def close(self):
        self.session.close()

    def _get_header(self, report_name: str, params: dict | None = None):
        return {
            "report_name": report_name,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "parameters": params or {},
            "generated_by": self.generated_by,
        }

    @staticmethod
    def _format_generated_by(user: dict[str, Any] | None) -> str:
        if not user:
            return "Неавторизованный сеанс"
        username = user.get("username", "unknown")
        role = user.get("role", "unknown")
        return f"{username} (роль: {role})"

    def _format_params(self, params: dict | None) -> str:
        if not params:
            return "нет"
        return ", ".join(f"{k}={v}" for k, v in params.items())

    def _export_xlsx(self, report_dict: dict, filename_prefix: str) -> str:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = REPORTS_DIR / f"{filename_prefix}_{stamp}.xlsx"

        wb = Workbook()
        ws = wb.active
        ws.title = "Отчёт"

        header = report_dict.get("header", {})
        ws.append(["Наименование отчёта", header.get("report_name", "")])
        ws.append(["Дата и время формирования", header.get("generated_at", "")])
        ws.append(["Сформировал", header.get("generated_by", "")])
        ws.append(["Параметры", self._format_params(header.get("parameters"))])
        ws.append([])

        rows = report_dict.get("data", [])
        if rows:
            columns = list(rows[0].keys())
            ws.append(columns)
            for row in rows:
                ws.append([row.get(col) for col in columns])
        else:
            ws.append(["Данные отсутствуют"])

        wb.save(filepath)
        print(f"Отчет сохранен в XLSX: {filepath}")
        return str(filepath.resolve())

    def report_debtors(self, export_format=None):
        today = datetime.now().date()
        results = (
            self.session.query(
                Loan.id,
                Reader.full_name,
                Reader.phone,
                Edition.title,
                Loan.due_date,
            )
            .join(LibraryCard, Loan.library_card_id == LibraryCard.id)
            .join(Reader, LibraryCard.reader_id == Reader.id)
            .join(BookCopy, Loan.book_copy_id == BookCopy.id)
            .join(Edition, BookCopy.edition_id == Edition.id)
            .filter(Loan.return_date.is_(None), Loan.due_date < today)
            .all()
        )

        data = [
            {
                "loan_id": r.id,
                "reader_name": r.full_name,
                "phone": r.phone,
                "book_title": r.title,
                "due_date": str(r.due_date),
                "days_overdue": (today - r.due_date).days,
            }
            for r in results
        ]

        report = {"header": self._get_header("Список должников"), "data": data}
        return self._export(report, "debtors", export_format)

    def report_popular_editions(self, limit=10, export_format=None):
        results = (
            self.session.query(
                Edition.title,
                func.count(Loan.id).label('loan_count')
            )
            .join(BookCopy, BookCopy.edition_id == Edition.id)
            .join(Loan,     Loan.book_copy_id == BookCopy.id)
            .group_by(Edition.id, Edition.title)
            .order_by(desc('loan_count'))
            .limit(limit)
            .all()
        )

        data   = [{"title": r.title, "loan_count": r.loan_count} for r in results]
        report = {"header": self._get_header(f"Топ {limit} востребованных изданий", {"limit": limit}), "data": data}
        return self._export(report, "popular_editions", export_format)

    def report_storage_load(self, export_format=None):
        results = (
            self.session.query(
                StorageLocation.hall,
                StorageLocation.rack,
                StorageLocation.shelf,
                func.count(BookCopy.id).label('total_copies'),
                func.sum(case((BookCopy.status == 'выдан', 1), else_=0)).label('issued_copies')
            )
            .outerjoin(BookCopy,          BookCopy.storage_location_id == StorageLocation.id)
            .group_by(StorageLocation.id, StorageLocation.hall, StorageLocation.rack, StorageLocation.shelf)
            .all()
        )

        data = [
            {
                "hall":          r.hall,
                "rack":          r.rack,
                "shelf":         r.shelf,
                "total_copies":  int(r.total_copies or 0),
                "issued_copies": int(r.issued_copies or 0),
                "free_copies":   int(r.total_copies or 0) - int(r.issued_copies or 0),
            }
            for r in results
        ]
        report = {"header": self._get_header("Загруженность фонда по местам хранения"), "data": data}
        return self._export(report, "storage_load", export_format)

    def report_supplies_by_supplier(self, export_format=None):
        results = (
            self.session.query(
                Supplier.name,
                func.count(Supply.id).label('supply_count'),
                func.sum(Supply.total_amount).label('total_sum')
            )
            .join(Supply, Supply.supplier_id == Supplier.id)
            .group_by(Supplier.id, Supplier.name)
            .all()
        )

        data = [
            {
                "supplier_name": r.name,
                "supply_count":  r.supply_count,
                "total_sum":     float(r.total_sum or 0)
            }
            for r in results
        ]
        report = {"header": self._get_header("Поступления по поставщикам"), "data": data}
        return self._export(report, "supplies_by_supplier", export_format)

    def report_reader_history(self, card_number: str, export_format=None):
        results = (
            self.session.query(
                Loan.issue_date,
                Loan.due_date,
                Loan.return_date,
                Edition.title,
                BookCopy.inventory_number
            )
            .join(LibraryCard, Loan.library_card_id == LibraryCard.id)
            .join(BookCopy,    Loan.book_copy_id == BookCopy.id)
            .join(Edition,     BookCopy.edition_id == Edition.id)
            .filter(LibraryCard.card_number == card_number)
            .all()
        )

        data = [
            {
                "issue_date":       str(r.issue_date),
                "due_date":         str(r.due_date),
                "return_date":      str(r.return_date) if r.return_date else "Не возвращена",
                "book_title":       r.title,
                "inventory_number": r.inventory_number
            }
            for r in results
        ]
        report = {"header": self._get_header("История выдач читателя", {"card_number": card_number}), "data": data}
        return self._export(report, f"reader_history_{card_number}", export_format)

    def report_frequent_borrowers(self, min_loans: int = 2, export_format=None):
        results = (
            self.session.query(
                Reader.id,
                Reader.full_name,
                Reader.phone,
                func.count(Loan.id).label("loan_count"),
            )
            .join(LibraryCard, Loan.library_card_id == LibraryCard.id)
            .join(Reader, LibraryCard.reader_id == Reader.id)
            .group_by(Reader.id, Reader.full_name, Reader.phone)
            .having(func.count(Loan.id) >= min_loans)
            .order_by(desc("loan_count"), Reader.full_name)
            .all()
        )

        data = [
            {
                "reader_id": r.id,
                "reader_name": r.full_name,
                "phone": r.phone,
                "loan_count": int(r.loan_count),
            }
            for r in results
        ]
        report = {
            "header": self._get_header(
                f"Читатели с числом выдач не менее {min_loans}",
                {"min_loans": min_loans},
            ),
            "data": data,
        }
        return self._export(report, "frequent_borrowers", export_format)

    def _export(self, report_dict: dict, filename_prefix: str, export_format: str | None):
        if export_format is None:
            return report_dict

        fmt = export_format.strip().lower()
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        header = report_dict.get("header", {})
        params_str = self._format_params(header.get("parameters"))

        if fmt == "json":
            filepath = REPORTS_DIR / f"{filename_prefix}_{stamp}.json"
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(report_dict, f, ensure_ascii=False, indent=4)
            print(f"Отчет сохранен в JSON {filepath}")
            return str(filepath.resolve())

        if fmt == "csv":
            filepath = REPORTS_DIR / f"{filename_prefix}_{stamp}.csv"
            with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["Наименование отчёта", header.get("report_name", "")])
                writer.writerow(["Дата и время формирования", header.get("generated_at", "")])
                writer.writerow(["Сформировал", header.get("generated_by", "")])
                writer.writerow(["Параметры", params_str])
                writer.writerow([])

                rows = report_dict.get("data", [])
                if not rows:
                    writer.writerow(["Данные отсутствуют"])
                    print(f"Отчет {filename_prefix} пуст (сохранен в {filepath})")
                    return str(filepath.resolve())

                keys = list(rows[0].keys())
                dict_writer = csv.DictWriter(f, fieldnames=keys)
                dict_writer.writeheader()
                dict_writer.writerows(rows)

            print(f"Отчет сохранен в CSV, {filepath}")
            return str(filepath.resolve())

        if fmt == "xlsx":
            return self._export_xlsx(report_dict, filename_prefix)

        raise ValueError(f"Неподдерживаемый формат выгрузки: {export_format}")

if __name__ == "__main__":
    rep = LibraryReports()
    rep.report_debtors(export_format='json')
    rep.report_popular_editions(limit=5, export_format='csv')
    rep.report_storage_load(export_format='json')
    rep.report_supplies_by_supplier(export_format='json')
    rep.report_reader_history(card_number='1', export_format='json')

    rep.close()
