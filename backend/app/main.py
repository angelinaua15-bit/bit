import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .api import assets, auth, chain, clients, forensics, misc, system, transactions
from .config import get_settings
from .db import engine
from .errors import AppError
from .logs import log, request_id, setup_logging

settings = get_settings()
setup_logging(settings.log_level)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.evidence_dir.mkdir(parents=True, exist_ok=True)
    log("app", "started", network=settings.bitcoin_network, backend=settings.chain_backend)
    yield
    await engine.dispose()


app = FastAPI(title="LOST BITCOIN RESEARCH", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
for module in (system, auth, chain, forensics, clients, assets, transactions, misc):
    app.include_router(module.router, prefix="/api/v1")


@app.middleware("http")
async def guard(request: Request, call_next):
    rid = uuid.uuid4().hex[:12]
    token, start = request_id.set(rid), time.perf_counter()
    try:
        # Захист від CSRF на додачу до SameSite=Strict: зміни приймаються лише зі своїх джерел.
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin.rstrip("/") not in settings.origins:
            resp = JSONResponse({"error": {"code": "bad_origin", "message": f"Запити з {origin} не дозволено. Додайте адресу в ALLOWED_ORIGINS"}}, 403)
        else:
            resp = await call_next(request)
        resp.headers.update({"X-Request-ID": rid, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        route = request.scope.get("route")
        if not request.url.path.endswith(("/health/live", "/health/ready")):
            log("http", "request", method=request.method, route=getattr(route, "path", None) or "-", status=resp.status_code, ms=round((time.perf_counter() - start) * 1000))
        return resp
    finally:
        request_id.reset(token)


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, **extra}}, status)


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError):
    return _error(exc.status, exc.code, exc.message, **exc.extra)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    return _error(exc.status_code, "http_error", {404: "Такої сторінки API немає", 405: "Метод не підтримується"}.get(exc.status_code, str(exc.detail)))


FIELDS = {"email": "пошта", "password": "пароль", "new": "новий пароль", "name": "ім'я", "title": "назва", "label": "назва", "address": "адреса", "destination": "адреса отримувача",
          "amount_sats": "сума", "fee_rate": "ставка комісії", "purpose": "призначення", "scope": "обсяг повноважень", "note": "примітка", "reason": "причина", "summary": "опис",
          "document": "документ", "file": "файл", "base_url": "адреса сервісу", "signature": "підпис", "destination_tail": "останні 6 символів адреси", "content": "питання", "q": "запит"}


@app.exception_handler(RequestValidationError)
async def validation(_: Request, exc: RequestValidationError):
    e = exc.errors()[0]
    field = str(e["loc"][-1]) if e.get("loc") else ""
    ctx, kind = e.get("ctx") or {}, e["type"]
    why = {"string_too_short": f"щонайменше {ctx.get('min_length')} символів", "string_too_long": f"не більше {ctx.get('max_length')} символів", "missing": "обов'язкове поле",
           "greater_than": f"має бути більше за {ctx.get('gt')}", "less_than_equal": f"не більше {ctx.get('le')}", "uuid_parsing": "недійсний ідентифікатор"}.get(kind, "недійсне значення")
    return _error(422, "validation", f"Перевірте поле «{FIELDS.get(field, field)}»: {why}", field=field)


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception):
    logging.getLogger("app").exception("unhandled", exc_info=exc)
    return _error(500, "internal", "Внутрішня помилка. Деталі записано в журнал сервера")
