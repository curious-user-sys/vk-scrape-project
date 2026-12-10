# app/api/routes.py
"""Tüm alt router'ları /api altında birleştirir. Her konu kendi dosyasında: app/api/routers/*."""
from fastapi import APIRouter

from app.api.routers import export, overview, posts, scrape, search, sources

router = APIRouter(prefix="/api")
for sub in (overview, sources, scrape, posts, export, search):
    router.include_router(sub.router)
