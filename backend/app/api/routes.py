# app/api/routes.py
from fastapi import APIRouter

from app.api.endpoints import overview, posts, scrape, sources, vk_search

router = APIRouter(prefix="/api", tags=["vk-scrape"])

router.include_router(overview.router)
router.include_router(sources.router)
router.include_router(scrape.router)
router.include_router(posts.router)
router.include_router(vk_search.router)
