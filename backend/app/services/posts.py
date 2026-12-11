# app/services/posts.py
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import math
from typing import Any, Callable
import re

from sqlalchemy import asc, desc
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.exceptions.exceptions import VkNotFoundError
from app.models.vk import Post, Source
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_all_comments, fetch_comments
from app.services.jsonl_exporter import append_comments_jsonl

logger = logging.getLogger(__name__)


_WALL_OWNER_RE = re.compile(r"/wall(-?\d+)_\d+")

import re

_WALL_OWNER_RE = re.compile(r"/wall(-?\d+)_\d+")


def _resolve_post_owner_id(post: Post) -> int:
    if post.url:
        match = _WALL_OWNER_RE.search(post.url)
        if match:
            return int(match.group(1))
    return int(post.source.vk_owner_id)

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


def sync_comments(
    db: Session,
    post_id: int,
    page: int = 1,
    page_size: int = 10,
    client: VkClient | None = None,
    export_dir: str | None = None,
) -> dict:
    """Gönderi yorumlarını VK'dan anlık çeker, varsa JSONL'e yazar ve sayfalanmış sonucu döner."""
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
        owner_id=_resolve_post_owner_id(post),
        post_id=post.vk_post_id,
        offset=offset,
        count=page_size,
        thread_items_count=page_size,
    )

    if export_dir and fetched["flat_comments"]:
        append_comments_jsonl(export_dir, fetched["flat_comments"], post=post)

    current_level = fetched["current_level_count"]
    total_count = fetched["total_count"]
    has_more = current_level > 0 and (offset + current_level) < total_count

    return {
        "post_id": post.id,
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "has_more": has_more,
        "added_count": 0,
        "updated_count": 0,
        "items": fetched["comments"],
    }


def collect_posts_comments_to_jsonl(
    vk_client: VkClient,
    source: Source,
    posts_batch: list[dict[str, Any]],
    export_dir: str | None,
    should_stop: Callable[[], bool] | None = None,
) -> int:
    """
    Paketteki yorumlu gönderilerin yorumlarını o anda çoklu işçiyle çeker ve
    veritabanına yazmadan doğrudan comments.jsonl dosyasına aktarır.
    """
    if not export_dir:
        return 0

    target_posts = [p for p in posts_batch if (p.get("comments_count") or 0) > 0]
    if not target_posts:
        return 0

    owner_id = source.vk_owner_id
    written_total = 0

    def _pull_one(post_item: dict[str, Any]) -> int:
        if should_stop is not None and should_stop():
            return 0
        vk_post_id = int(post_item["vk_post_id"])
        post_owner_id = int(post_item.get("owner_id") or source.vk_owner_id)
        try:
            fetched = fetch_all_comments(
                vk_client,
                owner_id=post_owner_id,
                post_id=vk_post_id,
                page_size=100,
                thread_items_count=10,
                max_page_workers=settings.comment_page_workers,
            )
            flat_items = fetched["flat_comments"]
            if flat_items:
                append_comments_jsonl(export_dir, flat_items, post=post_item, source=source)
            return len(flat_items)
        except VkNotFoundError:
            return 0
        except Exception as exc:
            logger.warning("Post #%s yorumları çekilemedi: %s", vk_post_id, exc)
            return 0

    workers = max(1, min(settings.comment_post_workers, len(target_posts)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_pull_one, item) for item in target_posts]
        for fut in as_completed(futures):
            written_total += fut.result()

    return written_total