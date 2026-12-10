from fastapi import APIRouter, Query

from app.services import sources as sources_service

router = APIRouter(prefix="/vk/search", tags=["search"])


@router.get("/communities")
def search_vk_communities(q: str = Query(..., min_length=2, max_length=100),
                          limit: int = Query(default=8, ge=1, le=20)):
    return {"items": sources_service.search_vk_communities(q, limit=limit)}
