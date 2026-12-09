# app/services/posts.py
from datetime import datetime
import math

from sqlalchemy import asc, desc
from sqlalchemy.orm import Session, joinedload

from app.models.vk import Comment, Post, Source, utcnow
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_comments
from app.services.jsonl_exporter import append_comments_jsonl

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


def upsert_comments(
    db: Session, post_id: int, comments_data: list[dict]
) -> tuple[int, int]:
    """Yorum ve alt yorumları (post_id, vk_comment_id) üzerinden ekler veya günceller."""
    now = utcnow()
    added = 0
    updated = 0

    for item in comments_data:
        vk_comment_id = item["vk_comment_id"]
        existing = (
            db.query(Comment)
            .filter(Comment.post_id == post_id, Comment.vk_comment_id == vk_comment_id)
            .first()
        )
        if existing:
            existing.parent_vk_comment_id = item.get("parent_vk_comment_id")
            existing.reply_to_vk_comment_id = item.get("reply_to_vk_comment_id")
            existing.reply_to_vk_user_id = item.get("reply_to_vk_user_id")
            existing.from_id = item.get("from_id")
            existing.author_name = item.get("author_name")
            existing.text = item.get("text")
            existing.published_at = item["published_at"]
            existing.likes_count = item.get("likes_count", 0)
            existing.attachments = item.get("attachments")
            existing.thread_count = item.get("thread_count", 0)
            existing.last_seen_at = now
            updated += 1
        else:
            db.add(
                Comment(
                    post_id=post_id,
                    vk_comment_id=vk_comment_id,
                    parent_vk_comment_id=item.get("parent_vk_comment_id"),
                    reply_to_vk_comment_id=item.get("reply_to_vk_comment_id"),
                    reply_to_vk_user_id=item.get("reply_to_vk_user_id"),
                    from_id=item.get("from_id"),
                    author_name=item.get("author_name"),
                    text=item.get("text"),
                    published_at=item["published_at"],
                    likes_count=item.get("likes_count", 0),
                    attachments=item.get("attachments"),
                    thread_count=item.get("thread_count", 0),
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            added += 1

    return added, updated


def sync_comments(
    db: Session,
    post_id: int,
    page: int = 1,
    page_size: int = 10,
    client: VkClient | None = None,
    export_dir: str | None = None
) -> dict:
    """Gönderi yorumlarını VK'dan çeker, DB'ye kaydeder ve sayfalanmış sonucu döner."""
    post = (
        db.query(Post)
        .options(joinedload(Post.source))
        .filter(Post.id == post_id)
        .first()
    )
    if not post or not post.source:
        raise LookupError("Gönderi bulunamadı.")

    offset = (page - 1) * page_size
    vk_client = client or VkClient(request_delay=0.0, max_retries=2)
    fetched = fetch_comments(
        vk_client,
        owner_id=post.source.vk_owner_id,
        post_id=post.vk_post_id,
        offset=offset,
        count=page_size,
        thread_items_count=page_size,
    )

    added, updated = upsert_comments(db, post.id, fetched["flat_comments"])
    db.commit()

    if export_dir and fetched["flat_comments"]:
        vk_cids = [c["vk_comment_id"] for c in fetched["flat_comments"]]
        saved_comments = (
            db.query(Comment)
            .filter(Comment.post_id == post.id, Comment.vk_comment_id.in_(vk_cids))
            .all()
        )
        append_comments_jsonl(export_dir, saved_comments, post=post)

    current_level = fetched["current_level_count"]
    total_count = fetched["total_count"]
    has_more = current_level > 0 and (offset + current_level) < total_count

    return {
        "post_id": post.id,
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "has_more": has_more,
        "added_count": added,
        "updated_count": updated,
        "items": fetched["comments"],
    }