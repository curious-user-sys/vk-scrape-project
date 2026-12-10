# app/services/collector.py
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.vk import Post, ScrapeRun, Source, utcnow
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_post_batches
from app.services.jsonl_exporter import (
    append_posts_jsonl,
    append_scrape_run_jsonl,
    append_source_jsonl,
)

import threading
from datetime import datetime, time as dt_time, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed

_TR_TZ = ZoneInfo("Europe/Istanbul")

_progress_lock = threading.Lock()
_source_progress: dict[int, dict] = {}

# app/services/collector.py (run_collection içindeki çoklu kaynak paralel yürütme bloğu)
from concurrent.futures import ThreadPoolExecutor, as_completed

def _collect_single_source(
    source_id: int,
    run_id: int,
    post_limit: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    export_dir: str | None,
    vk_client: VkClient,
) -> tuple[int, int, str | None, bool]:
    """Tek bir kaynağı kendi DB oturumuyla tarar -> (added, updated, error_msg, stopped)."""
    db = SessionLocal()
    added_sum = 0
    updated_sum = 0
    fetched_sum = 0
    try:
        src = db.query(Source).filter(Source.id == source_id).first()
        if not src or not _source_exists(db, source_id):
            return 0, 0, None, False
        if src.source_type not in ("user", "community"):
            return 0, 0, None, False
        if bool(getattr(src, "is_closed", False)):
            _set_source_progress(source_id, status="failed", error="Kapalı profil")
            return 0, 0, None, False

        owner_id = src.vk_owner_id
        label = f"{src.title} ({owner_id})"
        _set_source_progress(source_id, status="running", fetched=0, target=post_limit, percent=0)
        if export_dir:
            append_source_jsonl(export_dir, src)

        for batch in fetch_post_batches(
            vk_client,
            owner_id,
            limit=post_limit,
            date_from=date_from,
            date_to=date_to,
            should_stop=lambda rid=run_id: _is_run_stop_requested(db, rid),
        ):
            if not _source_exists(db, source_id):
                db.rollback()
                return added_sum, updated_sum, None, True

            b_added, b_updated = upsert_posts(db, source_id, batch)
            db.commit()

            if any((item.get("comments_count") or 0) > 0 for item in batch):
             from app.tasks.manager import enqueue_missing_comments_sync
             enqueue_missing_comments_sync(
                 source_type=src.source_type,
                 export_dir=export_dir,
                 run_id=run_id,
             )

            if export_dir and batch:
                vk_post_ids = [item["vk_post_id"] for item in batch]
                persisted = (
                    db.query(Post)
                    .filter(Post.source_id == source_id, Post.vk_post_id.in_(vk_post_ids))
                    .all()
                )
                append_posts_jsonl(export_dir, persisted, source=src)

            added_sum += b_added
            updated_sum += b_updated
            fetched_sum += len(batch)
            pct = min(100, int((fetched_sum / post_limit) * 100)) if post_limit else 50
            _set_source_progress(
                source_id,
                status="running",
                fetched=fetched_sum,
                target=post_limit,
                added=added_sum,
                updated=updated_sum,
                percent=pct,
            )

            if _is_run_stop_requested(db, run_id):
                return added_sum, updated_sum, None, True

        _set_source_progress(
            source_id,
            status="completed",
            fetched=fetched_sum,
            added=added_sum,
            updated=updated_sum,
            percent=100,
        )
        return added_sum, updated_sum, None, False
    except Exception as exc:
        db.rollback()
        return added_sum, updated_sum, f"{source_id}: {exc}", False
    finally:
        db.close()

def _clear_run_progress(run_id: int) -> None:
    with _progress_lock:
        to_delete = [
            sid for sid, info in _source_progress.items()
            if info.get("run_id") == run_id
        ]
        for sid in to_delete:
            _source_progress.pop(sid, None)

def _set_source_progress(source_id: int, **fields) -> None:
    with _progress_lock:
        current = _source_progress.get(source_id, {"source_id": source_id})
        current.update(fields)
        _source_progress[source_id] = current


def get_scrape_progress() -> dict[int, dict]:
    with _progress_lock:
        return {sid: dict(info) for sid, info in _source_progress.items()}

def cleanup_stale_runs(
    reason: str = "Uygulama kapatıldığı için yarım kalan çalışma sonlandırıldı.",
    task_id: str | None = None,
) -> int:
    """Açık kalmış running/queued ScrapeRun kayıtlarını partial veya failed yapar."""
    db = SessionLocal()
    try:
        now = utcnow()
        query = db.query(ScrapeRun).filter(ScrapeRun.status.in_(["running", "queued"]))
        if task_id:
            query = query.filter(ScrapeRun.task_id == task_id)
        stale_runs = query.all()

        for run in stale_runs:
            has_progress = (run.added_count or 0) > 0 or (run.updated_count or 0) > 0
            run.status = "partial" if has_progress else "failed"
            if hasattr(run, "stop_requested"):
                run.stop_requested = False
            if run.finished_at is None:
                run.finished_at = now
            run.error_summary = (
                f"{run.error_summary}\n{reason}".strip() if run.error_summary else reason
            )

        # Yarım kalmış kullanıcı profili senkronizasyonlarını da kapat
        stale_sources = (
            db.query(Source)
            .filter(Source.sync_status.in_(["pending", "processing"]))
            .all()
        )
        for src in stale_sources:
            src.sync_status = "failed"
            src.sync_error = reason

        db.commit()

        # Bellek içi progress bar durumlarında açık kalanları stopped yap
        with _progress_lock:
            for info in _source_progress.values():
                if info.get("status") in ("running", "queued"):
                    info["status"] = "stopped"
                    info["error"] = reason

        return len(stale_runs)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def _source_exists(db: Session, source_id: int) -> bool:
    """Kaynağın veritabanında hâlâ mevcut olup olmadığını kontrol eder."""
    return db.query(Source.id).filter(Source.id == source_id).first() is not None

def list_scrape_runs(db: Session, limit: int = 20) -> list[ScrapeRun]:
    """Son tarama geçmişini en yeniden eskiye doğru döner."""
    return (
        db.query(ScrapeRun)
        .order_by(desc(ScrapeRun.started_at))
        .limit(limit)
        .all()
    )

def _is_run_stop_requested(db: Session, run_id: int) -> bool:
    db.expire_all()
    flag = (
        db.query(ScrapeRun.stop_requested)
        .filter(ScrapeRun.id == run_id)
        .scalar()
    )
    return bool(flag)
def is_collection_running(db: Session, source_type: str | None = None) -> bool:
    """Belirtilen kaynak tipinde (veya genel olarak) aktif tarama olup olmadığını döner."""
    q = db.query(ScrapeRun.id).filter(ScrapeRun.status.in_(["running", "queued"]))
    if source_type in ("community", "user"):
        q = q.filter(ScrapeRun.source_type == source_type)
    return q.first() is not None

def request_stop_collection(
    db: Session,
    run_id: int | None = None,
    source_type: str | None = None,
) -> dict:
    """Çalışan veya kuyruktaki taramaya DB üzerinden durdurma sinyali gönderir."""
    q = db.query(ScrapeRun).filter(ScrapeRun.status.in_(["running", "queued"]))
    if run_id is not None:
        q = q.filter(ScrapeRun.id == run_id)
    elif source_type in ("community", "user"):
        q = q.filter(ScrapeRun.source_type == source_type)

    active_run = q.order_by(ScrapeRun.id.desc()).first()
    if not active_run:
        return {
            "stopped": False,
            "run_id": None,
            "message": "Durdurulacak aktif toplama işlemi bulunamadı.",
        }

    active_run.stop_requested = True
    note = "Kullanıcı tarafından durdurma isteği gönderildi."

    if active_run.status == "queued":
        active_run.status = "partial"
        active_run.finished_at = utcnow()
        active_run.error_summary = (
            f"{active_run.error_summary}\n{note}".strip()
            if active_run.error_summary
            else note
        )

    db.commit()
    db.refresh(active_run)
    _clear_run_progress(active_run.id)
    return {
        "stopped": True,
        "run_id": active_run.id,
        "task_id": active_run.task_id,
        "status": active_run.status,
        "stop_requested": active_run.stop_requested,
        "message": "Durdurma sinyali veritabanına işlendi.",
    }

def upsert_posts(db: Session, source_id: int, posts_data: list[dict]) -> tuple[int, int]:
    """Gönderileri (source_id, vk_post_id) üzerinden ekler veya günceller."""
    now = utcnow()
    added = 0
    updated = 0

    # Aynı batch içinde mükerrer vk_post_id varsa tekilleştir
    unique_posts: dict[int, dict] = {}
    for item in posts_data:
        unique_posts[item["vk_post_id"]] = item

    for vk_post_id, item in unique_posts.items():
        existing = (
            db.query(Post)
            .filter(Post.source_id == source_id, Post.vk_post_id == vk_post_id)
            .first()
        )
        if existing:
            existing.url = item["url"]
            existing.text = item.get("text")
            existing.published_at = item["published_at"]
            existing.likes_count = item.get("likes_count", 0)
            existing.comments_count = item.get("comments_count", 0)
            existing.reposts_count = item.get("reposts_count", 0)
            existing.views_count = item.get("views_count")
            existing.attachments = item.get("attachments")
            existing.last_seen_at = now
            updated += 1
        else:
            db.add(
                Post(
                    source_id=source_id,
                    vk_post_id=vk_post_id,
                    url=item["url"],
                    text=item.get("text"),
                    published_at=item["published_at"],
                    likes_count=item.get("likes_count", 0),
                    comments_count=item.get("comments_count", 0),
                    reposts_count=item.get("reposts_count", 0),
                    views_count=item.get("views_count"),
                    attachments=item.get("attachments"),
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            added += 1

    return added, updated

def resolve_date_range(
    start_date: str | None = None,
    start_time: str | None = None,
    end_date: str | None = None,
    end_time: str | None = None,
) -> tuple[datetime | None, datetime | None]:
    """
    YYYY-MM-DD ve opsiyonel HH:MM girdilerini UTC (date_from, date_to) aralığına çevirir.
    - Sadece start_date verilirse o günün tamamını (veya start_time..23:59:59) kapsar.
    - start_date + end_date verilirse saat girilmezse 00:00:00..23:59:59 alır.
    """
    if not start_date and not end_date:
        return None, None

    if not start_date and end_date:
        start_date = end_date

    s_date = datetime.strptime(start_date.strip(), "%Y-%m-%d").date()
    e_date = (
        datetime.strptime(end_date.strip(), "%Y-%m-%d").date()
        if end_date and end_date.strip()
        else s_date
    )

    if start_time and start_time.strip():
        parts = [int(p) for p in start_time.strip().split(":")]
        s_t = dt_time(parts[0], parts[1], parts[2] if len(parts) > 2 else 0)
    else:
        s_t = dt_time(0, 0, 0)

    if end_time and end_time.strip():
        parts = [int(p) for p in end_time.strip().split(":")]
        e_t = dt_time(parts[0], parts[1], parts[2] if len(parts) > 2 else 59)
    else:
        e_t = dt_time(23, 59, 59)

    date_from = datetime.combine(s_date, s_t, tzinfo=_TR_TZ).astimezone(timezone.utc)
    date_to = datetime.combine(e_date, e_t, tzinfo=_TR_TZ).astimezone(timezone.utc)

    if date_from > date_to:
        raise ValueError("Başlangıç tarihi/saati, bitiş tarihinden büyük olamaz.")

    return date_from, date_to

def run_collection(
    db: Session,
    run_id: int | None = None,
    limit: int | None = None,
    source_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    client: VkClient | None = None,
    export_dir: str | None = None,
) -> ScrapeRun | None:

    is_date_mode = date_from is not None or date_to is not None
    # Tarih modunda kullanıcı özellikle limit vermediyse tüm aralığı çek (limit=None)
    post_limit = limit if is_date_mode else (limit or settings.default_post_limit)
    vk_client = client or VkClient()

    if run_id is not None:
        run = db.query(ScrapeRun).filter(ScrapeRun.id == run_id).first()
        if run is None:
            return None
    else:
        run = ScrapeRun(
            started_at=utcnow(),
            status="running",
            source_type=source_type or "all",
            added_count=0,
            updated_count=0,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

    run.started_at = run.started_at or utcnow()
    run.status = "running"
    db.commit()
    db.refresh(run)

    errors: list[str] = []
    total_added = 0
    total_updated = 0
    was_stopped = False

    q = db.query(Source).filter(Source.is_active.is_(True))
    if source_type in ("community", "user"):
        q = q.filter(Source.source_type == source_type)
    sources = q.all()

    for s in sources:
        _set_source_progress(
            s.id,
            run_id=run.id,
            status="queued",
            fetched=0,
            target=post_limit,
            added=0,
            updated=0,
            percent=0,
            error=None,
        )

    workers = max(1, min(8, len(sources))) if sources else 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(
                _collect_single_source,
                s.id,
                run.id,
                post_limit,
                date_from,
                date_to,
                export_dir,
                vk_client,
            ): s
            for s in sources
            if not _is_run_stop_requested(db, run.id)
        }
        for fut in as_completed(future_map):
            src_obj = future_map[fut]
            s_added, s_updated, s_err, s_stopped = fut.result()
            total_added += s_added
            total_updated += s_updated
            if s_err:
                errors.append(f"{src_obj.title} ({src_obj.vk_owner_id}): {s_err}")
            if s_stopped:
                was_stopped = True
                
    if was_stopped:
        errors.append("Toplama kullanıcı tarafından durduruldu.")

    run = db.query(ScrapeRun).filter(ScrapeRun.id == run.id).first()
   

    if run is not None:
        run.finished_at = utcnow()
        run.added_count = total_added
        run.updated_count = total_updated
        run.error_summary = "\n".join(errors) if errors else None

        if was_stopped or (
            errors and (total_added > 0 or total_updated > 0 or len(errors) < len(sources))
        ):
            run.status = "partial"
        elif not errors:
            run.status = "completed"
        else:
            run.status = "failed"

        db.commit()
        db.refresh(run)

    if export_dir and run is not None:
        append_scrape_run_jsonl(export_dir, run)
    if run is not None:
        if not was_stopped:
            from app.tasks.manager import enqueue_missing_comments_sync
            enqueue_missing_comments_sync(
                source_type=source_type,
                export_dir=export_dir,
                run_id=None,
            )
        _clear_run_progress(run.id)
    return run

def run_collection_bg(
    run_id: int | None = None,
    limit: int | None = None,
    source_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    export_dir: str | None = None,
) -> None:
    db = SessionLocal()
    try:
        run_collection(
            db,
            run_id=run_id,
            limit=limit,
            source_type=source_type,
            date_from=date_from,
            date_to=date_to,
            export_dir=export_dir,
        )
    finally:
        db.close()
        