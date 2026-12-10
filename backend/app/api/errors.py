# app/api/errors.py
"""Servis hatalarını HTTP kodlarına TEK yerden çevirir (route'lardaki tekrar eden try/except'lerin yerine)."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.exceptions.exceptions import DuplicateSourceError, VkNotFoundError, VkScraperError
from app.services.collector import CollectionAlreadyRunning

# Sıra önemli: alt sınıflar üst sınıflardan önce
_STATUS_MAP: list[tuple[type[Exception], int]] = [
    (VkNotFoundError, 404),
    (LookupError, 404),
    (DuplicateSourceError, 409),
    (CollectionAlreadyRunning, 409),
    (IntegrityError, 409),
    (ValueError, 400),
    (VkScraperError, 502),
]


def register_error_handlers(app: FastAPI) -> None:
    for exc_type, code in _STATUS_MAP:
        def _handler(request: Request, exc: Exception, _code: int = code) -> JSONResponse:
            detail = (
                "Bu VK kaynağı zaten kayıtlı veya eşzamanlı ekleme çakışması oluştu."
                if isinstance(exc, IntegrityError) else str(exc)
            )
            return JSONResponse(status_code=_code, content={"detail": detail})
        app.add_exception_handler(exc_type, _handler)
