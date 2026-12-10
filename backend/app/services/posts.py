# app/services/posts.py
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import math
import threading
from typing import Callable

from sqlalchemy import asc, desc, func
from sqlalchemy.orm import Session, joinedload

from app.db.session import SessionLocal
from app.exceptions.exceptions import VkNotFoundError
from app.models.vk import Comment, Post, Source, utcnow
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_all_comments, fetch_comments
from app.services.jsonl_exporter import append_comments_jsonl

logger = logging.getLogger(__name__)

# Aynı comments_count değeri için zaten tam tarama yapılmış postları takip eder
_synced_comment_counts_lock = threading.Lock()
_synced_comment_counts: dict[int, int] = {}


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

    if (post.comments_count or 0) <= 0:
        return {
            "post_id": post.id,
            "total_count": 0,
            "page": page,
            "page_size": page_size,
            "has_more": False,
            "added_count": 0,
            "updated_count": 0,
            "items": [],
        }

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

def _sync_single_post_all_comments(
    post_id: int,
    vk_client: VkClient,
    export_dir: str | None = None,
) -> tuple[int, int]:
    """Tek bir gönderinin tüm yorumlarını kendi DB oturumuyla çekip kaydeder."""
    db = SessionLocal()
    reported_count = 0
    try:
        post = (
            db.query(Post)
            .options(joinedload(Post.source))
            .filter(Post.id == post_id)
            .first()
        )
        if not post or not post.source:
            return 0, 0

        reported_count = int(post.comments_count or 0)
        if reported_count <= 0:
            return 0, 0
        fetched = fetch_all_comments(
            vk_client,
            owner_id=post.source.vk_owner_id,
            post_id=post.vk_post_id,
            page_size=100,
            thread_items_count=10,
        )

        flat_items = fetched["flat_comments"]
        added, updated = upsert_comments(db, post.id, flat_items)
        db.commit()

        if export_dir and flat_items:
            vk_cids = [c["vk_comment_id"] for c in flat_items]
            saved_comments = (
                db.query(Comment)
                .filter(Comment.post_id == post.id, Comment.vk_comment_id.in_(vk_cids))
                .all()
            )
            append_comments_jsonl(export_dir, saved_comments, post=post)

        with _synced_comment_counts_lock:
            _synced_comment_counts[post.id] = reported_count

        return added, updated
    except VkNotFoundError as exc:
        db.rollback()
        with _synced_comment_counts_lock:
            _synced_comment_counts[post_id] = reported_count
        logger.info("Post #%s yorumlara kapalı veya silinmiş, atlanıyor: %s", post_id, exc)
        return 0, 0
    except Exception as exc:
        db.rollback()
        logger.warning("Post #%s yorumları çekilemedi: %s", post_id, exc)
        return 0, 0
    finally:
        db.close()


def sync_missing_comments_batch(
    db: Session,
    *,
    source_type: str | None = None,
    export_dir: str | None = None,
    max_workers: int = 6,
    batch_limit: int = 250,
    should_stop: Callable[[], bool] | None = None,
) -> dict:
    """
    Yorumu hiç çekilmemiş veya eksik kalmış (DB yorum sayısı < post.comments_count)
    gönderileri bulur ve paralel worker'larla yorumlarını tamamlar.
    """
    vk_client = VkClient(request_delay=0.0, max_retries=2)
    total_posts_processed = 0
    total_added = 0
    total_updated = 0

    while True:
        if should_stop is not None and should_stop():
            break

        comment_counts_subq = (
            db.query(
                Comment.post_id.label("post_id"),
                func.count(Comment.id).label("db_count"),
            )
            .group_by(Comment.post_id)
            .subquery()
        )

        q = (
            db.query(
                Post.id,
                Post.comments_count,
                func.coalesce(comment_counts_subq.c.db_count, 0).label("db_count"),
            )
            .join(Source, Post.source_id == Source.id)
            .outerjoin(comment_counts_subq, Post.id == comment_counts_subq.c.post_id)
            .filter(Post.comments_count > 0)
            .filter(func.coalesce(comment_counts_subq.c.db_count, 0) < Post.comments_count)
        )
        if source_type in ("community", "user"):
            q = q.filter(Source.source_type == source_type)

        candidates = q.order_by(desc(Post.published_at)).limit(batch_limit * 2).all()

        with _synced_comment_counts_lock:
            target_post_ids = [
                int(pid)
                for pid, c_count, _ in candidates
                if _synced_comment_counts.get(int(pid)) != int(c_count or 0)
            ][:batch_limit]

        if not target_post_ids:
            break

        workers = max(1, min(max_workers, len(target_post_ids)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_sync_single_post_all_comments, pid, vk_client, export_dir)
                for pid in target_post_ids
            ]
            for fut in as_completed(futures):
                added, updated = fut.result()
                total_posts_processed += 1
                total_added += added
                total_updated += updated

        db.expire_all()

    return {
        "posts_processed": total_posts_processed,
        "added": total_added,
        "updated": total_updated,
    }