from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from src.services import LibraryService, ServiceError

app = FastAPI(title="Библиотека, ИС учёта фонда")

secret_key = os.getenv("WEB_SECRET_KEY")
if not secret_key:
    secret_key = secrets.token_hex(32)

app.add_middleware(
    SessionMiddleware,
    secret_key=secret_key,
    session_cookie="library_session",
    max_age=3600,
    same_site="lax",
    https_only=os.getenv("WEB_HTTPS_ONLY", "false").lower() == "true",
)

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


def _get_service(request: Request) -> LibraryService:
    service = LibraryService()
    user = request.session.get("user")
    if isinstance(user, dict):
        service.current_user = user
    return service


def _require_web_role(service: LibraryService, allowed_roles: tuple[str, ...]) -> None:
    if not service.current_user:
        raise ServiceError("Требуется вход в систему")
    if service.current_user.get("role") not in allowed_roles:
        raise ServiceError("Недостаточно прав для выполнения данной операции")


def _render_dashboard(
    request: Request,
    service: LibraryService,
    search: str = "",
    message: str | None = None,
    error: str | None = None,
    report_result: dict[str, Any] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    editions = service.list_editions(search=search or None, limit=50)
    users = (
        service.list_users()
        if service.current_user and service.current_user.get("role") == "admin"
        else []
    )
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "user": service.current_user,
            "editions": editions,
            "users": users,
            "search": search,
            "message": message,
            "error": error,
            "report_result": report_result,
        },
        status_code=status_code,
    )


@app.get("/", response_class=HTMLResponse)
def index(request: Request, search: str = ""):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    return _render_dashboard(request, service, search=search)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get("user"):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    service = LibraryService()
    try:
        user = service.login(username.strip(), password)
        request.session["user"] = user
        return RedirectResponse(url="/", status_code=303)
    except ServiceError as exc:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": str(exc)},
            status_code=400,
        )


@app.post("/logout")
def logout_submit(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@app.post("/reservations", response_class=HTMLResponse)
def reserve_edition(
    request: Request,
    card_number: str = Form(...),
    edition_id: int = Form(...),
    hold_days: int = Form(7),
):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _require_web_role(service, ("admin", "librarian", "reader"))
        res = service.create_reservation(
            card_number=card_number.strip(),
            edition_id=edition_id,
            hold_days=hold_days,
        )
        msg = f"Бронь #{res['reservation_id']} оформлена до {res['valid_until']}"
        return _render_dashboard(request, service, message=msg)
    except ServiceError as exc:
        code = 403 if "Недостаточно прав" in str(exc) else 400
        return _render_dashboard(request, service, error=str(exc), status_code=code)


@app.post("/loans/issue", response_class=HTMLResponse)
def issue_loan_route(
    request: Request,
    card_number: str = Form(...),
    inventory_number: str = Form(...),
    days: int = Form(14),
):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _require_web_role(service, ("admin", "librarian"))
        res = service.issue_loan(
            card_number=card_number.strip(),
            inventory_number=inventory_number.strip(),
            days=days,
        )
        msg = f"Выдача #{res['loan_id']} оформлена (срок возврата: {res['due_date']})."
        return _render_dashboard(request, service, message=msg)
    except ServiceError as exc:
        code = 403 if "Недостаточно прав" in str(exc) else 400
        return _render_dashboard(request, service, error=str(exc), status_code=code)


@app.post("/loans/return", response_class=HTMLResponse)
def return_loan_route(
    request: Request,
    loan_id: int = Form(...),
):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _require_web_role(service, ("admin", "librarian"))
        res = service.return_loan(loan_id=loan_id)
        msg = f"Возврат по выдаче #{res['loan_id']} зафиксирован ({res['return_date']})."
        return _render_dashboard(request, service, message=msg)
    except ServiceError as exc:
        code = 403 if "Недостаточно прав" in str(exc) else 400
        return _render_dashboard(request, service, error=str(exc), status_code=code)


ALLOWED_EXPORT_FORMATS = {"json", "csv", "xlsx"}
REPORTS_DIR = (BASE_DIR / "reports_out").resolve()


@app.post("/reports", response_class=HTMLResponse)
def run_report_route(
    request: Request,
    report_key: str = Form(...),
    export_format: str = Form("none"),
    card_number: str = Form(""),
    limit: int = Form(10),
):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _require_web_role(service, ("admin", "librarian"))
        fmt_clean = (export_format or "none").strip().lower()
        if fmt_clean in ("", "none"):
            target_fmt: str | None = None
        elif fmt_clean in ALLOWED_EXPORT_FORMATS:
            target_fmt = fmt_clean
        else:
            raise ServiceError(f"Неподдерживаемый формат выгрузки '{export_format}'")

        kwargs: dict[str, Any] = {}
        if report_key == "popular":
            kwargs["limit"] = limit
        elif report_key == "history":
            if not card_number.strip():
                raise ServiceError("Для отчёта по истории укажите номер читательского билета")
            kwargs["card_number"] = card_number.strip()

        result = service.run_report(
            report_key=report_key,
            export_format=target_fmt,
            **kwargs,
        )

        if target_fmt is not None:
            file_path = Path(str(result)).resolve()
            if not file_path.is_file() or REPORTS_DIR not in file_path.parents:
                raise ServiceError("Не удалось подготовить файл отчёта для скачивания")

            media_types = {
                "json": "application/json; charset=utf-8",
                "csv": "text/csv; charset=utf-8",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }
            return FileResponse(
                path=str(file_path),
                filename=file_path.name,
                media_type=media_types.get(target_fmt, "application/octet-stream"),
            )

        return _render_dashboard(request, service, report_result=result)
    except ServiceError as exc:
        code = 403 if "Недостаточно прав" in str(exc) else 400
        return _render_dashboard(request, service, error=str(exc), status_code=code)


@app.post("/backup", response_class=HTMLResponse)
def run_backup_route(request: Request):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _require_web_role(service, ("admin",))
        created = service.run_backup()
        return _render_dashboard(request, service, message=f"Резервная копия создана ({created.name})")
    except ServiceError as exc:
        code = 403 if "Недостаточно прав" in str(exc) else 400
        return _render_dashboard(request, service, error=str(exc), status_code=code)


@app.post("/users/password", response_class=HTMLResponse)
def change_password_route(
    request: Request,
    old_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        if new_password != confirm_password:
            raise ServiceError("Новый пароль и подтверждение не совпадают")
        service.change_password(
            user_id=service.current_user["id"],
            old_password=old_password,
            new_password=new_password,
        )
        return _render_dashboard(request, service, message="Пароль успешно изменён")
    except ServiceError as exc:
        return _render_dashboard(request, service, error=str(exc), status_code=400)


@app.post("/users/status", response_class=HTMLResponse)
def set_user_status_route(
    request: Request,
    target_username: str = Form(...),
    action: str = Form(...),
):
    service = _get_service(request)
    if not service.current_user:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _require_web_role(service, ("admin",))
        is_active = action == "unblock"
        res = service.set_user_active(target_username=target_username.strip(), is_active=is_active)
        status_text = "разблокирован" if res["is_active"] else "заблокирован"
        return _render_dashboard(
            request,
            service,
            message=f"Пользователь '{res['username']}' {status_text}.",
        )
    except ServiceError as exc:
        code = 403 if "Недостаточно прав" in str(exc) else 400
        return _render_dashboard(request, service, error=str(exc), status_code=code)
