from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session, joinedload

from app.models.vk import Comment, Post, ScrapeRun, Source, UserFollower

_FILE_LOCKS_GUARD = threading.Lock()
_FILE_LOCKS: dict[Path, threading.Lock] = {}


def _get_lock(file_path: Path) -> threading.Lock:
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.get(file_path)
        if lock is None:
            lock = threading.Lock()
            _FILE_LOCKS[file_path] = lock
        return lock


def resolve_export_dir(export_dir: str | os.PathLike[str] | None) -> Path | None:
    """Kullanıcının verdiği path'i (veya VK_JSONL_EXPORT_DIR env değerini) doğrular ve oluşturur."""
    raw = (
        str(export_dir).strip()
        if export_dir is not None
        else ""
    ) or os.getenv("VK_JSONL_EXPORT_DIR", "").strip()

    if not raw:
        return None

    target = Path(raw).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target


def _json_default(val: Any) -> Any:
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, UUID):
        return str(val)
    return str(val)


def _model_to_full_dict(obj: Any) -> dict[str, Any]:
    """SQLAlchemy modelindeki TÜM veritabanı kolonlarını eksiksiz sözlüğe çevirir."""
    if isinstance(obj, dict):
        return dict(obj)
    mapper = sa_inspect(obj).mapper
    return {col.key: getattr(obj, col.key) for col in mapper.column_attrs}


def _append_rows(file_path: Path, rows: Iterable[dict[str, Any]]) -> int:
    lines: list[str] = []
    exported_at = datetime.now(timezone.utc).isoformat()

    for row in rows:
        payload = {"exported_at": exported_at, **row}
        lines.append(json.dumps(payload, ensure_ascii=False, default=_json_default) + "\n")

    if not lines:
        return 0

    file_path.parent.mkdir(parents=True, exist_ok=True)
    lock = _get_lock(file_path)
    with lock:
        with file_path.open("a", encoding="utf-8") as f:
            f.writelines(lines)
    return len(lines)


def _source_context(source: Source | None) -> dict[str, Any]:
    if source is None:
        return {}
    return {
        "source_type": source.source_type,
        "source_vk_owner_id": source.vk_owner_id,
        "source_screen_name": source.screen_name,
        "source_title": source.title,
        "source_url": source.url,
    }


def append_source_jsonl(
    export_dir: str | os.PathLike[str] | None,
    source: Source,
) -> Path | None:
    """Topluluk veya Kişi kaynağının veritabanındaki TÜM alanlarını JSONL'ye yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    data = _model_to_full_dict(source)
    is_user = source.source_type == "user"
    out_file = base_dir / ("users.jsonl" if is_user else "communities.jsonl")

    row = {
        "record_type": "user" if is_user else "community",
        **data,
    }
    _append_rows(out_file, [row])
    return out_file


def append_posts_jsonl(
    export_dir: str | os.PathLike[str] | None,
    posts: Iterable[Post],
    source: Source | None = None,
) -> Path | None:
    """Post kayıtlarının veritabanındaki TÜM kolonlarını posts.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    out_file = base_dir / "posts.jsonl"
    rows: list[dict[str, Any]] = []
    for p in posts:
        src = source or getattr(p, "source", None)
        rows.append(
            {
                "record_type": "post",
                **_source_context(src),
                **_model_to_full_dict(p),
            }
        )

    _append_rows(out_file, rows)
    return out_file


def append_followers_jsonl(
    export_dir: str | os.PathLike[str] | None,
    source: Source,
    followers: Iterable[UserFollower],
) -> Path | None:
    """UserFollower tablosundaki TÜM kolonları followers.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    out_file = base_dir / "followers.jsonl"
    target_meta = {
        "target_source_id": source.id,
        "target_vk_owner_id": source.vk_owner_id,
        "target_screen_name": source.screen_name,
        "target_title": source.title,
        "target_url": source.url,
    }
    rows = [
        {
            "record_type": "follower",
            **target_meta,
            **_model_to_full_dict(f),
        }
        for f in followers
    ]
    _append_rows(out_file, rows)
    return out_file


def append_comments_jsonl(
    export_dir: str | os.PathLike[str] | None,
    comments: Iterable[Comment],
    post: Post | None = None,
) -> Path | None:
    """Comment tablosundaki TÜM kolonları comments.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    out_file = base_dir / "comments.jsonl"
    rows: list[dict[str, Any]] = []
    for c in comments:
        p = post or getattr(c, "post", None)
        src = getattr(p, "source", None) if p is not None else None
        rows.append(
            {
                "record_type": "comment",
                "vk_post_id": p.vk_post_id if p is not None else None,
                "post_url": p.url if p is not None else None,
                **_source_context(src),
                **_model_to_full_dict(c),
            }
        )
    _append_rows(out_file, rows)
    return out_file


def append_scrape_run_jsonl(
    export_dir: str | os.PathLike[str] | None,
    run: ScrapeRun,
) -> Path | None:
    """ScrapeRun tablosundaki TÜM kolonları scrape_runs.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    out_file = base_dir / "scrape_runs.jsonl"
    _append_rows(out_file, [{"record_type": "scrape_run", **_model_to_full_dict(run)}])
    return out_file


def export_all_db_to_jsonl(
    db: Session,
    export_dir: str | os.PathLike[str],
    source_type: str | None = None,
) -> dict[str, Any]:
    """Veritabanındaki mevcut tüm kayıtları tek seferde seçilen klasöre .jsonl olarak döker."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        raise ValueError("Geçerli bir export_dir yolu belirtilmelidir.")

    src_q = db.query(Source)
    if source_type in ("community", "user"):
        src_q = src_q.filter(Source.source_type == source_type)
    sources = src_q.order_by(Source.id.asc()).all()

    communities_count = 0
    users_count = 0
    followers_count = 0
    posts_count = 0
    comments_count = 0

    for src in sources:
        append_source_jsonl(base_dir, src)
        if src.source_type == "user":
            users_count += 1
            f_rows = (
                db.query(UserFollower)
                .filter(UserFollower.source_id == src.id)
                .order_by(UserFollower.id.asc())
                .all()
            )
            if f_rows:
                append_followers_jsonl(base_dir, src, f_rows)
                followers_count += len(f_rows)
        else:
            communities_count += 1

        post_rows = (
            db.query(Post)
            .filter(Post.source_id == src.id)
            .order_by(Post.id.asc())
            .all()
        )
        if post_rows:
            append_posts_jsonl(base_dir, post_rows, source=src)
            posts_count += len(post_rows)

            post_ids = [p.id for p in post_rows]
            post_map = {p.id: p for p in post_rows}
            comment_rows = (
                db.query(Comment)
                .filter(Comment.post_id.in_(post_ids))
                .order_by(Comment.id.asc())
                .all()
            )
            for cm in comment_rows:
                p_obj = post_map.get(cm.post_id)
                if p_obj is not None:
                    p_obj.source = src
                append_comments_jsonl(base_dir, [cm], post=p_obj)
                comments_count += 1

    return {
        "export_dir": str(base_dir),
        "communities": communities_count,
        "users": users_count,
        "followers": followers_count,
        "posts": posts_count,
        "comments": comments_count,
    }