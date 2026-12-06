# app/api/endpoints/vk_search.py
from fastapi import APIRouter, HTTPException, Query

from app.exceptions.exceptions import VkScraperError
from app.services import sources as sources_service

router = APIRouter()


@router.get("/vk/search/communities")
def search_vk_communities(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(default=8, ge=1, le=20),
):
    try:
        return {"items": sources_service.search_vk_communities(q, limit=limit)}
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
