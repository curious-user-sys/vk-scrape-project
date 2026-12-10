# app/services/json_exporter.py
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
_export_cancel_event = threading.Event()

_EXPORT_PROGRESS_LOCK = threading.Lock()
_EXPORT_PROGRESS: dict[str, Any] = {
    "active": False,
    "metrics": {},
}


def _init_export_progress(totals: dict[str, int], selected: set[str]) -> None:
    with _EXPORT_PROGRESS_LOCK:
        metrics: dict[str, dict[str, Any]] = {}
        for key, total in totals.items():
            if key not in selected:
                continue
            metrics[key] = {
                "status": "completed" if total == 0 else "pending",
                "written": 0,
                "total": total,
                "percent": 100 if total == 0 else 0,
            }
        _EXPORT_PROGRESS["active"] = True
        _EXPORT_PROGRESS["metrics"] = metrics


def _update_export_metric(
    key: str,
    *,
    written: int | None = None,
    status: str | None = None,
) -> None:
    with _EXPORT_PROGRESS_LOCK:
        info = _EXPORT_PROGRESS["metrics"].get(key)
        if not info:
            return
        if written is not None:
            info["written"] = written
            total = int(info.get("total") or 0)
            info["percent"] = min(100, int((written / total) * 100)) if total > 0 else 100
        if status is not None:
            info["status"] = status
            if status == "completed":
                info["percent"] = 100


def _finish_export_progress(cancelled: bool = False) -> None:
    with _EXPORT_PROGRESS_LOCK:
        _EXPORT_PROGRESS["active"] = False
        if cancelled:
            for info in _EXPORT_PROGRESS["metrics"].values():
                if info.get("status") in ("pending", "running"):
                    info["status"] = "cancelled"


def get_export_progress() -> dict[str, Any]:
    with _EXPORT_PROGRESS_LOCK:
        return {
            "active": bool(_EXPORT_PROGRESS.get("active")),
            "metrics": {k: dict(v) for k, v in _EXPORT_PROGRESS.get("metrics", {}).items()},
        }

def request_cancel_export() -> None:
    """Devam eden sunucu tarafı JSONL dışa aktarım döngüsünü durdurur."""
    _export_cancel_event.set()


def reset_export_cancel() -> None:
    _export_cancel_event.clear()


def is_export_cancelled() -> bool:
    return _export_cancel_event.is_set()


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

    from app.core.config import settings

    base = Path(settings.export_base_dir).expanduser().resolve()
    candidate = Path(raw).expanduser()
    target = (candidate if candidate.is_absolute() else base / candidate).resolve()
    # Path traversal koruması: hedef, izin verilen ana klasörün içinde olmalı
    if target != base and base not in target.parents:
        raise ValueError(f"Dışa aktarım klasörü {base} altında olmalıdır.")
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
    """UserFollower tablosundaki TÜM kolonları ve takip durum etiketini followers.jsonl dosyasına yazar."""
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
    rows = []
    for f in followers:
        is_following = bool(getattr(f, "is_following", True))
        rows.append(
            {
                "record_type": "follower",
                "status": "following" if is_following else "unfollowed",
                "status_label": "Takipçi" if is_following else "Takipten Çıktı",
                **target_meta,
                **_model_to_full_dict(f),
            }
        )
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
    *,
    export_dir: str,
    source_type: str | None = None,
    source_ids: list[int] | None = None,
    collections: list[str] | None = None,
) -> dict[str, Any]:
    """Seçilen koleksiyonları ve (varsa) seçili kaynakların verilerini metrik bazlı ilerleme ile JSONL'e yazar."""
    from sqlalchemy import func

    reset_export_cancel()
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        raise ValueError("Geçerli bir dışa aktarım klasörü belirtilmedi.")

    selected = set(collections or ["communities", "users", "posts", "comments", "followers"])
    counts = {
        "communities": 0,
        "users": 0,
        "followers": 0,
        "posts": 0,
        "comments": 0,
    }
    cancelled = False

    sources_q = db.query(Source)
    if source_type in ("community", "user"):
        sources_q = sources_q.filter(Source.source_type == source_type)
    if source_ids:
        sources_q = sources_q.filter(Source.id.in_(source_ids))

    all_sources = sources_q.all()
    sources_map = {s.id: s for s in all_sources}
    filtered_source_ids = list(sources_map.keys())
    has_filter = bool(source_ids or source_type)

    user_sources = [s for s in all_sources if s.source_type == "user"]
    comm_sources = [s for s in all_sources if s.source_type != "user"]

    # Her seçili metrik için başlangıç toplamlarını hesapla
    totals = {
        "users": len(user_sources),
        "communities": len(comm_sources),
        "followers": 0,
        "posts": 0,
        "comments": 0,
    }
    if "followers" in selected and (filtered_source_ids or not has_filter):
        fq = db.query(func.count(UserFollower.id))
        if has_filter:
            fq = fq.filter(UserFollower.source_id.in_(filtered_source_ids))
        totals["followers"] = int(fq.scalar() or 0)

    if "posts" in selected and (filtered_source_ids or not has_filter):
        pq = db.query(func.count(Post.id))
        if has_filter:
            pq = pq.filter(Post.source_id.in_(filtered_source_ids))
        totals["posts"] = int(pq.scalar() or 0)

    if "comments" in selected and (filtered_source_ids or not has_filter):
        cq = db.query(func.count(Comment.id))
        if has_filter:
            cq = cq.join(Post, Comment.post_id == Post.id).filter(Post.source_id.in_(filtered_source_ids))
        totals["comments"] = int(cq.scalar() or 0)

    _init_export_progress(totals, selected)

    try:
        # 1) Kullanıcılar (users.jsonl)
        if "users" in selected and not is_export_cancelled():
            _update_export_metric("users", status="running")
            out_file = base_dir / "users.jsonl"
            out_file.unlink(missing_ok=True)
            rows = [{"record_type": "user", **_model_to_full_dict(s)} for s in user_sources]
            _append_rows(out_file, rows)
            counts["users"] = len(rows)
            _update_export_metric("users", written=len(rows), status="completed")

        # 2) Topluluklar (communities.jsonl)
        if "communities" in selected and not is_export_cancelled():
            _update_export_metric("communities", status="running")
            out_file = base_dir / "communities.jsonl"
            out_file.unlink(missing_ok=True)
            rows = [{"record_type": "community", **_model_to_full_dict(s)} for s in comm_sources]
            _append_rows(out_file, rows)
            counts["communities"] = len(rows)
            _update_export_metric("communities", written=len(rows), status="completed")

        # 3) Takipçiler ve Takipten Çıkanlar (followers.jsonl)
        if "followers" in selected and not is_export_cancelled():
            _update_export_metric("followers", status="running")
            out_file = base_dir / "followers.jsonl"
            out_file.unlink(missing_ok=True)

            if filtered_source_ids or not has_filter:
                f_q = db.query(UserFollower)
                if has_filter:
                    f_q = f_q.filter(UserFollower.source_id.in_(filtered_source_ids))

                buffer: list[dict[str, Any]] = []
                for f in f_q.yield_per(5000):
                    if is_export_cancelled():
                        cancelled = True
                        break
                    src = sources_map.get(f.source_id)
                    is_following = bool(getattr(f, "is_following", True))
                    buffer.append(
                        {
                            "record_type": "follower",
                            "status": "following" if is_following else "unfollowed",
                            "status_label": "Takipçi" if is_following else "Takipten Çıktı",
                            "target_source_id": f.source_id,
                            "target_vk_owner_id": src.vk_owner_id if src else None,
                            "target_screen_name": src.screen_name if src else None,
                            "target_title": src.title if src else None,
                            "target_url": src.url if src else None,
                            **_model_to_full_dict(f),
                        }
                    )
                    if len(buffer) >= 5000:
                        _append_rows(out_file, buffer)
                        counts["followers"] += len(buffer)
                        buffer.clear()
                        _update_export_metric("followers", written=counts["followers"], status="running")

                if buffer and not cancelled:
                    _append_rows(out_file, buffer)
                    counts["followers"] += len(buffer)

            _update_export_metric(
                "followers",
                written=counts["followers"],
                status="cancelled" if cancelled else "completed",
            )

        # 4) Gönderiler (posts.jsonl)
        if "posts" in selected and not cancelled and not is_export_cancelled():
            _update_export_metric("posts", status="running")
            out_file = base_dir / "posts.jsonl"
            out_file.unlink(missing_ok=True)

            if filtered_source_ids or not has_filter:
                p_q = db.query(Post)
                if has_filter:
                    p_q = p_q.filter(Post.source_id.in_(filtered_source_ids))

                buffer = []
                for p in p_q.yield_per(2000):
                    if is_export_cancelled():
                        cancelled = True
                        break
                    src = sources_map.get(p.source_id)
                    buffer.append(
                        {
                            "record_type": "post",
                            **_source_context(src),
                            **_model_to_full_dict(p),
                        }
                    )
                    if len(buffer) >= 2000:
                        _append_rows(out_file, buffer)
                        counts["posts"] += len(buffer)
                        buffer.clear()
                        _update_export_metric("posts", written=counts["posts"], status="running")

                if buffer and not cancelled:
                    _append_rows(out_file, buffer)
                    counts["posts"] += len(buffer)

            _update_export_metric(
                "posts",
                written=counts["posts"],
                status="cancelled" if cancelled else "completed",
            )

        # 5) Yorumlar (comments.jsonl)
        if "comments" in selected and not cancelled and not is_export_cancelled():
            _update_export_metric("comments", status="running")
            out_file = base_dir / "comments.jsonl"
            out_file.unlink(missing_ok=True)

            if filtered_source_ids or not has_filter:
                c_q = db.query(Comment).options(joinedload(Comment.post))
                if has_filter:
                    c_q = c_q.join(Post).filter(Post.source_id.in_(filtered_source_ids))

                buffer = []
                for c in c_q.yield_per(2000):
                    if is_export_cancelled():
                        cancelled = True
                        break
                    p = getattr(c, "post", None)
                    src = sources_map.get(p.source_id) if p is not None else None
                    buffer.append(
                        {
                            "record_type": "comment",
                            "vk_post_id": p.vk_post_id if p is not None else None,
                            "post_url": p.url if p is not None else None,
                            **_source_context(src),
                            **_model_to_full_dict(c),
                        }
                    )
                    if len(buffer) >= 2000:
                        _append_rows(out_file, buffer)
                        counts["comments"] += len(buffer)
                        buffer.clear()
                        _update_export_metric("comments", written=counts["comments"], status="running")

                if buffer and not cancelled:
                    _append_rows(out_file, buffer)
                    counts["comments"] += len(buffer)

            _update_export_metric(
                "comments",
                written=counts["comments"],
                status="cancelled" if cancelled else "completed",
            )
    finally:
        _finish_export_progress(cancelled=cancelled or is_export_cancelled())

    return {
        "export_dir": str(base_dir),
        "cancelled": cancelled or is_export_cancelled(),
        **counts,
    }

