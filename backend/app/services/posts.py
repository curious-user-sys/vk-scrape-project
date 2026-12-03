# app/services/posts.py
from datetime import datetime
import math

from sqlalchemy import asc, desc
from sqlalchemy.orm import Session, joinedload

from app.models.vk import Post, Source
from app.exceptions.exceptions import VkScraperError, VkAuthError, VkNotFoundError, VkTransientError

def list_posts(
    db: Session,
    *,
    q: str | None = None,
    source_id: int | None = None,
    source_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sort: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """Gönderileri filtrelenmiş, sıralanmış ve sayfalanmış olarak döner."""
    query = db.query(Post).join(Source).options(joinedload(Post.source))

    if source_type:
        query = query.filter(Source.source_type == source_type)
    if q and q.strip():
        query = query.filter(Post.text.ilike(f"%{q.strip()}%"))
    if source_id is not None:
        query = query.filter(Post.source_id == source_id)
    if date_from is not None:
        query = query.filter(Post.published_at >= date_from)
    if date_to is not None:
        query = query.filter(Post.published_at <= date_to)

    total = query.count()
    order_col = asc(Post.published_at) if sort == "asc" else desc(Post.published_at)
    rows = query.order_by(order_col).offset((page - 1) * page_size).limit(page_size).all()

    items = [
        {
            "id": p.id,
            "source_id": p.source_id,
            "source_title": p.source.title,
            "vk_post_id": p.vk_post_id,
            "url": p.url,
            "text_preview": (p.text[:220] + "…") if p.text and len(p.text) > 220 else p.text,
            "published_at": p.published_at,
            "likes_count": p.likes_count,
            "comments_count": p.comments_count,
            "reposts_count": p.reposts_count,
            "views_count": p.views_count,
        }
        for p in rows
    ]

    total_pages = math.ceil(total / page_size) if total else 0
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "items": items,
    }

def get_post_detail(db: Session, post_id: int) -> dict:
    """Tek bir gönderinin tüm detaylarını kaynak bilgisiyle birlikte döner."""
    post = (
        db.query(Post)
        .options(joinedload(Post.source))
        .filter(Post.id == post_id)
        .first()
    )
    if not post:
        raise LookupError("Gönderi bulunamadı.")

    return {
        "id": post.id,
        "source_id": post.source_id,
        "source_title": post.source.title,
        "source_url": post.source.url,
        "vk_post_id": post.vk_post_id,
        "url": post.url,
        "text": post.text,
        "published_at": post.published_at,
        "likes_count": post.likes_count,
        "comments_count": post.comments_count,
        "reposts_count": post.reposts_count,
        "views_count": post.views_count,
        "attachments": post.attachments,
        "first_seen_at": post.first_seen_at,
        "last_seen_at": post.last_seen_at,
    }