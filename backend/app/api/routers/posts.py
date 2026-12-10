from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.vk import PaginatedCommentsOut, PaginatedPostsOut, PostDetailOut
from app.services import posts as posts_service
from app.services import translator

router = APIRouter(prefix="/posts", tags=["posts"])


@router.get("", response_model=PaginatedPostsOut)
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
    return PaginatedPostsOut(**posts_service.list_posts(
        db, q=q, source_id=source_id, source_type=source_type, date_from=date_from,
        date_to=date_to, sort=sort, page=page, page_size=page_size,
    ))


@router.get("/{post_id}", response_model=PostDetailOut)
def get_post_detail(post_id: int, db: Session = Depends(get_db)):
    return PostDetailOut(**posts_service.get_post_detail(db, post_id))


@router.get("/{post_id}/comments", response_model=PaginatedCommentsOut)
def get_post_comments(
    post_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    export_dir: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return PaginatedCommentsOut(**posts_service.sync_comments(
        db, post_id, page=page, page_size=page_size, export_dir=export_dir
    ))


@router.post("/{post_id}/translate")
def translate_post(post_id: int, target: str = Query(default="tr"), db: Session = Depends(get_db)):
    try:
        return {"post_id": post_id, "translated_text": translator.translate_post(db, post_id, target)}
    except LookupError:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Çeviri başarısız: {exc}") from exc
