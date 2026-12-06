# app/api/endpoints/posts.py
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.exceptions.exceptions import VkNotFoundError, VkScraperError
from app.schemas.vk import PaginatedCommentsOut, PaginatedPostsOut, PostDetailOut
from app.services import posts as posts_service
from app.services import translator

router = APIRouter()


@router.get("/posts", response_model=PaginatedPostsOut)
def list_posts(
    q: str | None = Query(default=None, description="Gönderi metninde arama"),
    source_id: int | None = Query(default=None),
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    data = posts_service.list_posts(
        db,
        q=q,
        source_id=source_id,
        source_type=source_type,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return PaginatedPostsOut(**data)


@router.get("/posts/{post_id}", response_model=PostDetailOut)
def get_post_detail(post_id: int, db: Session = Depends(get_db)):
    try:
        data = posts_service.get_post_detail(db, post_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return PostDetailOut(**data)


@router.get("/posts/{post_id}/comments", response_model=PaginatedCommentsOut)
def get_post_comments(
    post_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = posts_service.sync_comments(db, post_id, page=page, page_size=page_size)
    except (LookupError, VkNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return PaginatedCommentsOut(**data)


@router.post("/posts/{post_id}/translate")
def translate_post(post_id: int, target: str = Query(default="tr"), db: Session = Depends(get_db)):
    try:
        translated = translator.translate_post(db, post_id, target)
        return {"post_id": post_id, "translated_text": translated}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Çeviri başarısız: {exc}") from exc
