from __future__ import annotations

import getpass
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from src.services import LibraryService, ServiceError


def prompt_int(label: str, default: int | None = None) -> int:
    while True:
        suffix = f" [{default}]" if default is not None else ""
        raw = input(f"{label}{suffix}: ").strip()
        if not raw and default is not None:
            return default
        try:
            return int(raw)
        except ValueError:
            print("Введите целое число.")


def run_cli() -> None:
    service = LibraryService()
    
    while True:
        if not service.current_user:
            print("\n1. Войти в систему")
            print("0. Выход")
            choice = input("Выберите действие: ").strip()
            if choice == "0":
                break
            if choice == "1":
                username = input("Логин: ").strip()
                password = getpass.getpass("Пароль: ")
                try:
                    user = service.login(username, password)
                    print(f"Успешный вход: {user['username']} (роль: {user['role']})")
                except ServiceError as err:
                    print(f"Ошибка: {err}")
            continue

        role = service.current_user["role"]
        print(f"\nПользователь: {service.current_user['username']}, Роль: {role}")
        print("1. Поиск изданий в каталоге")
        print("2. Оформить бронирование")
        if role in ("admin", "librarian"):
            print("3. Выдать книгу по билету")
            print("4. Принять возврат книги")
            print("5. Сформировать отчёт")
        if role == "admin":
            print("6. Создать резервную копию и выполнить ротацию")
        print("9. Выйти из учётной записи")
        print("0. Завершить работу")

        action = input("Выберите пункт: ").strip()
        try:
            if action == "0":
                break
            elif action == "9":
                service.logout()
            elif action == "1":
                query = input("Строка поиска (Enter - все): ").strip() or None
                items = service.list_editions(search=query)
                for item in items:
                    print(f"  #{item['id']}: {item['title']} ({item['publish_year']})")
                if not items:
                    print("  Ничего не найдено.")
            elif action == "2":
                card = input("Номер читательского билета: ").strip()
                ed_id = prompt_int("ID издания")
                res = service.create_reservation(card, ed_id)
                print(f"Бронь создана: #{res['reservation_id']}")
            elif action == "3" and role in ("admin", "librarian"):
                card = input("Номер читательского билета: ").strip()
                inv = input("Инвентарный номер экземпляра: ").strip()
                days = prompt_int("Срок выдачи в днях", default=14)
                res = service.issue_loan(card, inv, days=days)
                print(f"Выдача оформлена: #{res['loan_id']}, вернуть до {res['due_date']}")
            elif action == "4" and role in ("admin", "librarian"):
                loan_id = prompt_int("ID записи о выдаче")
                res = service.return_loan(loan_id)
                print(f"Возврат зафиксирован: выдача #{res['loan_id']} от {res['return_date']}")
            elif action == "5" and role in ("admin", "librarian"):
                print("Отчёты: debtors, popular, storage, supplies, history")
                r_key = input("Код отчёта: ").strip()
                fmt = input("Формат (json / csv / xlsx / none) [json]: ").strip().lower() or "json"
                export_fmt = None if fmt == "none" else fmt
                if r_key == "history":
                    card = input("Номер читательского билета: ").strip()
                    service.run_report("history", export_format=export_fmt, card_number=card)
                elif r_key == "popular":
                    lim = prompt_int("Лимит записей", default=10)
                    service.run_report("popular", export_format=export_fmt, limit=lim)
                else:
                    service.run_report(r_key, export_format=export_fmt)
            elif action == "6" and role == "admin":
                dump_path = service.run_backup()
                print(f"Резервная копия готова ({dump_path})")
            else:
                print("Неизвестная команда или недостаточно прав.")
        except ServiceError as err:
            print(f"Ошибка операции: {err}")


if __name__ == "__main__":
    run_cli()
