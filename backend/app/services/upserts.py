# app/services/upserts.py
"""Gönderi ve yorumların toplu (N+1 sorgusuz) eklenmesi/güncellenmesi."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.bulk import bulk_upsert
from app.models.vk import Comment, Post, utcnow

_POST_FIELDS = [
    "url", "text", "published_at", "likes_count", "comments_count",
    "reposts_count", "views_count", "attachments",
]
_COMMENT_FIELDS = [
    "parent_vk_comment_id", "reply_to_vk_comment_id", "reply_to_vk_user_id",
    "from_id", "author_name", "text", "published_at", "likes_count",
    "attachments", "thread_count",
]
_DEFAULTS = {"likes_count": 0, "comments_count": 0, "reposts_count": 0, "thread_count": 0}


def _row(item: dict, fields: list[str]) -> dict:
    return {f: item.get(f, _DEFAULTS.get(f)) for f in fields}


def upsert_posts(db: Session, source_id: int, posts_data: list[dict]) -> tuple[int, int]:
    """(source_id, vk_post_id) üzerinden toplu upsert. Döner: (eklenen, güncellenen). Commit çağırana aittir."""
    unique = {item["vk_post_id"]: item for item in posts_data}  # batch içi tekrarları at
    if not unique:
        return 0, 0

    existing = set(
        db.scalars(
            select(Post.vk_post_id).where(
                Post.source_id == source_id, Post.vk_post_id.in_(list(unique))
            )
        )
    )
    now = utcnow()
    rows = [
        {"source_id": source_id, "vk_post_id": vid, **_row(item, _POST_FIELDS),
         "first_seen_at": now, "last_seen_at": now}
        for vid, item in unique.items()
    ]
    # first_seen_at güncelleme listesinde YOK -> ilk görülme zamanı korunur
    bulk_upsert(db, Post, rows, conflict_cols=["source_id", "vk_post_id"],
                update_cols=[*_POST_FIELDS, "last_seen_at"])
    return len(unique) - len(existing), len(existing)


def upsert_comments(db: Session, post_id: int, comments_data: list[dict]) -> tuple[int, int]:
    """(post_id, vk_comment_id) üzerinden toplu upsert. Döner: (eklenen, güncellenen)."""
    unique = {item["vk_comment_id"]: item for item in comments_data}
    if not unique:
        return 0, 0

    existing = set(
        db.scalars(
            select(Comment.vk_comment_id).where(
                Comment.post_id == post_id, Comment.vk_comment_id.in_(list(unique))
            )
        )
    )
    now = utcnow()
    rows = [
        {"post_id": post_id, "vk_comment_id": cid, **_row(item, _COMMENT_FIELDS),
         "first_seen_at": now, "last_seen_at": now}
        for cid, item in unique.items()
    ]
    bulk_upsert(db, Comment, rows, conflict_cols=["post_id", "vk_comment_id"],
                update_cols=[*_COMMENT_FIELDS, "last_seen_at"])
    return len(unique) - len(existing), len(existing)
