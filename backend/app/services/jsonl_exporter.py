# app/services/jsonl_exporter.py
from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import func, inspect as sa_inspect
from sqlalchemy.orm import Session

from app.models.vk import Post, ScrapeRun, Source
from app.core.config import settings
from uuid import uuid4


_FILE_LOCKS_GUARD = threading.Lock()
_FILE_LOCKS: dict[Path, threading.Lock] = {}
_export_cancel_event = threading.Event()

_EXPORT_PROGRESS_LOCK = threading.Lock()
_EXPORT_PROGRESS: dict[str, Any] = {
    "active": False,
    "metrics": {},
}


def make_run_export_dir(
    export_dir: str | os.PathLike[str] | None,
    prefix: str = "run",
) -> Path:
    """Her çalıştırma için '<tarihsaat>_<uuid>' adında benzersiz bir klasör oluşturur."""
    base = (
        Path(str(export_dir).strip()).expanduser()
        if export_dir and str(export_dir).strip()
        else Path(settings.default_export_dir).expanduser()
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    folder_name = f"{prefix}_{stamp}_{uuid4().hex[:8]}"
    target = (base / folder_name).resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target

def clear_source_followers_jsonl(
    export_dir: str | os.PathLike[str] | None,
    source_id: int,
    *,
    filename: str = "followers.jsonl",
) -> None:
    """Yeni takipçi/üye taraması başlamadan önce ilgili kaynağın eski satırlarını temizler."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return

    out_file = base_dir / filename
    if not out_file.exists():
        return

    lock = _get_lock(out_file)
    with lock:
        if not out_file.exists():
            return
        tmp_file = out_file.with_suffix(".jsonl.tmp")
        with out_file.open("r", encoding="utf-8") as src_f, tmp_file.open("w", encoding="utf-8") as dst_f:
            for line in src_f:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    if obj.get("target_source_id") == source_id:
                        continue
                except Exception:
                    pass
                dst_f.write(line)
        tmp_file.replace(out_file)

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
    """Kullanıcının verdiği path'i (veya VK_JSONL_EXPORT_DIR env değerini) çözümler ve oluşturur."""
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
    """SQLAlchemy modelindeki veya sözlükteki tüm alanları sözlüğe çevirir."""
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
    """Topluluk veya Kişi kaynağını JSONL'de tekilleştirerek (vk_owner_id bazında) yazar."""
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
    _upsert_jsonl_by_key(out_file, [row], key_fields=("vk_owner_id",))
    return out_file


def append_posts_jsonl(
    export_dir: str | os.PathLike[str] | None,
    posts: Iterable[Post | dict[str, Any]],
    source: Source | None = None,
) -> Path | None:
    """Post kayıtlarını doğrudan posts.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    out_file = base_dir / "posts.jsonl"
    rows: list[dict[str, Any]] = []
    for p in posts:
        src = source or (None if isinstance(p, dict) else getattr(p, "source", None))
        rows.append(
            {
                "record_type": "post",
                **_source_context(src),
                **_model_to_full_dict(p),
            }
        )

    _upsert_jsonl_by_key(out_file, rows, key_fields=("source_id", "vk_post_id"))
    return out_file

def append_followers_jsonl(
    export_dir: str | os.PathLike[str] | None,
    source: Source,
    followers: Iterable[dict[str, Any]],
) -> Path | None:
    """Kişi takipçilerini followers.jsonl, topluluk üyelerini community_members.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    is_community = source.source_type == "community"
    out_file = base_dir / ("community_members.jsonl" if is_community else "followers.jsonl")
    target_meta = {
        "target_source_id": source.id,
        "target_type": source.source_type,
        "target_title": source.title,
        "target_url": source.url,
    }
    rows = [
        {
            "record_type": "community_member" if is_community else "follower",
            **target_meta,
            **_model_to_full_dict(f),
        }
        for f in followers
    ]
    _upsert_jsonl_by_key(out_file, rows, key_fields=("target_source_id", "vk_user_id"))
    return out_file

def _copy_jsonl_collection_from_sources(
    *,
    source_base_dir: Path,
    target_base_dir: Path,
    filenames: list[str],
    record_type: str,
    allowed_source_ids: set[int] | None,
    allowed_vk_owner_ids: set[int] | None,
) -> int:
    """Diskteki mevcut JSONL dosyalarından (comments/followers/members) seçili kaynaklara uyan satırları hedefe yazar."""
    out_file = target_base_dir / ("comments.jsonl" if record_type == "comment" else "followers.jsonl")
    out_file.unlink(missing_ok=True)

    written = 0
    for fname in filenames:
        src_file = source_base_dir / fname
        if not src_file.exists():
            continue
        batch: list[dict[str, Any]] = []
        with src_file.open("r", encoding="utf-8") as f:
            for line in f:
                if is_export_cancelled():
                    return written
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue

                if allowed_source_ids is not None or allowed_vk_owner_ids is not None:
                    sid = obj.get("source_id") if obj.get("source_id") is not None else obj.get("target_source_id")
                    oid = (
                        obj.get("source_vk_owner_id")
                        if obj.get("source_vk_owner_id") is not None
                        else obj.get("vk_owner_id")
                    )
                    sid_ok = sid is not None and int(sid) in (allowed_source_ids or set())
                    oid_ok = oid is not None and int(oid) in (allowed_vk_owner_ids or set())
                    if not (sid_ok or oid_ok):
                        continue

                row = {k: v for k, v in obj.items() if k != "exported_at"}
                row["record_type"] = record_type
                batch.append(row)
                if len(batch) >= 2000:
                    written += _append_rows(out_file, batch)
                    batch.clear()

        if batch and not is_export_cancelled():
            written += _append_rows(out_file, batch)

    return written

def append_comments_jsonl(
    export_dir: str | os.PathLike[str] | None,
    comments: Iterable[dict[str, Any]],
    post: Post | dict[str, Any] | None = None,
    source: Source | None = None,
) -> Path | None:
    """Çekilen yorumları ve alt yanıtları doğrudan comments.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(export_dir)
    if base_dir is None:
        return None

    out_file = base_dir / "comments.jsonl"
    if isinstance(post, dict):
        vk_post_id = post.get("vk_post_id")
        post_url = post.get("url")
        src = source
    elif post is not None:
        vk_post_id = post.vk_post_id
        post_url = post.url
        src = source or getattr(post, "source", None)
    else:
        vk_post_id = None
        post_url = None
        src = source

    rows: list[dict[str, Any]] = []
    for c in comments:
        rows.append(
            {
                "record_type": "comment",
                "vk_post_id": vk_post_id,
                "post_url": post_url,
                **_source_context(src),
                **_model_to_full_dict(c),
            }
        )
    _upsert_jsonl_by_key(out_file, rows, key_fields=("vk_post_id", "vk_comment_id"))
    return out_file


def append_scrape_run_jsonl(
    run_export_dir: str | os.PathLike[str] | None,
    run: ScrapeRun,
) -> Path | None:
    """ScrapeRun kaydını scrape_runs.jsonl dosyasına yazar."""
    base_dir = resolve_export_dir(run_export_dir)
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
    """Veritabanındaki koleksiyonları (users, communities, posts) seçili dizine JSONL olarak aktarır."""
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

    totals = {
        "users": len(user_sources),
        "communities": len(comm_sources),
        "followers": 0,
        "posts": 0,
        "comments": 0,
    }
    if "posts" in selected and (filtered_source_ids or not has_filter):
        pq = db.query(func.count(Post.id))
        if has_filter:
            pq = pq.filter(Post.source_id.in_(filtered_source_ids))
        totals["posts"] = int(pq.scalar() or 0)

    _init_export_progress(totals, selected)

    try:
        # 1) Kullanıcılar (users.jsonl)
        if "users" in selected and not is_export_cancelled():
            _update_export_metric("users", status="running")
            out_file = base_dir / "users.jsonl"
            out_file.unlink(missing_ok=True)
            rows = [{"record_type": "user", **_model_to_full_dict(s)} for s in user_sources]
            _upsert_jsonl_by_key(out_file, rows, key_fields=("vk_owner_id",))
            counts["users"] = len(rows)
            _update_export_metric("users", written=len(rows), status="completed")

        # 2) Topluluklar (communities.jsonl)
        if "communities" in selected and not is_export_cancelled():
            _update_export_metric("communities", status="running")
            out_file = base_dir / "communities.jsonl"
            out_file.unlink(missing_ok=True)
            rows = [{"record_type": "community", **_model_to_full_dict(s)} for s in comm_sources]
            _upsert_jsonl_by_key(out_file, rows, key_fields=("vk_owner_id",))
            counts["communities"] = len(rows)
            _update_export_metric("communities", written=len(rows), status="completed")

        # 3) Gönderiler (posts.jsonl)
        if "posts" in selected and not is_export_cancelled():
            _update_export_metric("posts", status="running")
            out_file = base_dir / "posts.jsonl"
            out_file.unlink(missing_ok=True)

            if filtered_source_ids or not has_filter:
                p_q = db.query(Post)
                if has_filter:
                    p_q = p_q.filter(Post.source_id.in_(filtered_source_ids))

                buffer: list[dict[str, Any]] = []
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
                        _upsert_jsonl_by_key(out_file, buffer, key_fields=("source_id", "vk_post_id"))
                        counts["posts"] += len(buffer)
                        buffer.clear()
                        _update_export_metric("posts", written=counts["posts"], status="running")

                if buffer and not cancelled:
                    _upsert_jsonl_by_key(out_file, buffer, key_fields=("source_id", "vk_post_id"))
                    counts["posts"] += len(buffer)

            _update_export_metric(
                "posts",
                written=counts["posts"],
                status="cancelled" if cancelled else "completed",
            )

        default_src_dir = resolve_export_dir(settings.default_export_dir)
        allowed_sids = set(filtered_source_ids) if has_filter else None
        allowed_oids = (
            {int(s.vk_owner_id) for s in all_sources if s.vk_owner_id is not None}
            if has_filter
            else None
        )
        # 4) Yorumlar (comments.jsonl)
        if "comments" in selected and not is_export_cancelled():
            _update_export_metric("comments", status="running")
            out_file = base_dir / "comments.jsonl"
            out_file.unlink(missing_ok=True)
            if default_src_dir and default_src_dir != base_dir:
                counts["comments"] = _copy_jsonl_collection_from_sources(
                    source_base_dir=default_src_dir,
                    target_base_dir=base_dir,
                    filenames=["comments.jsonl"],
                    record_type="comment",
                    allowed_source_ids=allowed_sids,
                    allowed_vk_owner_ids=allowed_oids,
                )
            elif out_file.exists():
                with out_file.open("r", encoding="utf-8") as f:
                    counts["comments"] = sum(1 for l in f if l.strip())
            _update_export_metric(
                "comments",
                written=counts["comments"],
                status="cancelled" if cancelled or is_export_cancelled() else "completed",
            )

        # 5) Takipçiler / Üyeler (followers.jsonl)
        if "followers" in selected and not is_export_cancelled():
            _update_export_metric("followers", status="running")
            out_file = base_dir / "followers.jsonl"
            out_file.unlink(missing_ok=True)
            if default_src_dir and default_src_dir != base_dir:
                counts["followers"] = _copy_jsonl_collection_from_sources(
                    source_base_dir=default_src_dir,
                    target_base_dir=base_dir,
                    filenames=["followers.jsonl", "community_members.jsonl"],
                    record_type="follower",
                    allowed_source_ids=allowed_sids,
                    allowed_vk_owner_ids=allowed_oids,
                )
            elif out_file.exists():
                with out_file.open("r", encoding="utf-8") as f:
                    counts["followers"] = sum(1 for l in f if l.strip())
            _update_export_metric(
                "followers",
                written=counts["followers"],
                status="cancelled" if cancelled or is_export_cancelled() else "completed",
            )
    
    finally:
        _finish_export_progress(cancelled=cancelled or is_export_cancelled())

    return {
        "export_dir": str(base_dir),
        "cancelled": cancelled or is_export_cancelled(),
        **counts,
    }

def get_export_samples(
    db: Session,
    *,
    source_id: int | None = None,
    limit: int = 3,
) -> dict[str, list[str]]:
    """Veritabanındaki gerçek kayıtlardan users, communities ve posts için örnek JSONL satırları üretir."""
    exported_at = datetime.now(timezone.utc).isoformat()

    u_q = db.query(Source).filter(Source.source_type == "user")
    if source_id is not None:
        u_q = u_q.filter(Source.id == source_id)
    user_lines = [
        json.dumps(
            {"exported_at": exported_at, "record_type": "user", **_model_to_full_dict(s)},
            ensure_ascii=False,
            default=_json_default,
        )
        for s in u_q.order_by(Source.id.desc()).limit(limit).all()
    ]

    c_q = db.query(Source).filter(Source.source_type != "user")
    if source_id is not None:
        c_q = c_q.filter(Source.id == source_id)
    community_lines = [
        json.dumps(
            {"exported_at": exported_at, "record_type": "community", **_model_to_full_dict(s)},
            ensure_ascii=False,
            default=_json_default,
        )
        for s in c_q.order_by(Source.id.desc()).limit(limit).all()
    ]

    p_q = db.query(Post)
    if source_id is not None:
        p_q = p_q.filter(Post.source_id == source_id)
    post_items = p_q.order_by(Post.published_at.desc()).limit(limit).all()
    src_ids = {p.source_id for p in post_items}
    src_map = (
        {s.id: s for s in db.query(Source).filter(Source.id.in_(src_ids)).all()}
        if src_ids
        else {}
    )
    post_lines = [
        json.dumps(
            {
                "exported_at": exported_at,
                "record_type": "post",
                **_source_context(src_map.get(p.source_id)),
                **_model_to_full_dict(p),
            },
            ensure_ascii=False,
            default=_json_default,
        )
        for p in post_items
    ]

    return {
        "users": user_lines,
        "communities": community_lines,
        "posts": post_lines,
    }

def _upsert_jsonl_by_key(
    file_path: Path,
    rows: Iterable[dict[str, Any]],
    key_fields: tuple[str, ...],
) -> int:
    """
    file_path içindeki kayıtları key_fields bileşimine göre tekilleştirir.
    Aynı anahtara sahip eski satır varsa günceller, yoksa sona ekler.
    """
    incoming: list[dict[str, Any]] = list(rows)
    if not incoming:
        return 0

    exported_at = datetime.now(timezone.utc).isoformat()
    incoming_by_key: dict[tuple[Any, ...], str] = {}
    for row in incoming:
        payload = {"exported_at": exported_at, **row}
        k = tuple(payload.get(f) for f in key_fields)
        incoming_by_key[k] = json.dumps(payload, ensure_ascii=False, default=_json_default) + "\n"

    file_path.parent.mkdir(parents=True, exist_ok=True)
    lock = _get_lock(file_path)
    with lock:
        kept_lines: list[str] = []
        if file_path.exists():
            with file_path.open("r", encoding="utf-8") as src_f:
                for line in src_f:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        obj = json.loads(raw)
                        k = tuple(obj.get(f) for f in key_fields)
                        if k in incoming_by_key:
                            continue
                    except Exception:
                        pass
                    kept_lines.append(raw + "\n")

        kept_lines.extend(incoming_by_key.values())
        tmp_file = file_path.with_suffix(".jsonl.tmp")
        with tmp_file.open("w", encoding="utf-8") as dst_f:
            dst_f.writelines(kept_lines)
        tmp_file.replace(file_path)

    return len(incoming_by_key)