# app/services/collector.py
"""Gönderi toplama motoru: aktif kaynakları paralel tarar, gönderileri DB+JSONL'e, yorumları doğrudan JSONL'e yazar."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, time as dt_time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.session import session_scope
from app.models.vk import Post, ScrapeRun, Source, utcnow
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_post_batches
from app.services.jsonl_exporter import (
    append_posts_jsonl,
    append_scrape_run_jsonl,
    append_source_jsonl,
    make_run_export_dir,
)
from app.services.posts import collect_posts_comments_to_jsonl
from app.services.progress import ProgressTracker
from app.services.sources import is_source_deleted_signal
from app.services.upserts import upsert_posts
import time

logger = logging.getLogger(__name__)

_TR_TZ = ZoneInfo("Europe/Istanbul")
ACTIVE_STATUSES = ("queued", "running")
STOP_NOTE = "Kullanıcı tarafından durdurma isteği gönderildi."

progress = ProgressTracker()


class CollectionAlreadyRunning(Exception):
    """Aynı tipte zaten çalışan/kuyruktaki bir tarama varken yenisi istenirse."""


@dataclass
class SourceResult:
    added: int = 0
    updated: int = 0
    error: str | None = None
    stopped: bool = False


# ---------------------------------------------------------------- yardımcılar

def resolve_date_range(
    start_date: str | None = None,
    start_time: str | None = None,
    end_date: str | None = None,
    end_time: str | None = None,
) -> tuple[datetime | None, datetime | None]:
    """'YYYY-MM-DD' + 'HH:MM' girdilerini İstanbul saatine göre yorumlayıp UTC aralığına çevirir."""
    if not start_date and not end_date:
        return None, None
    start_date = start_date or end_date

    s_date = datetime.strptime(start_date.strip(), "%Y-%m-%d").date()
    e_date = datetime.strptime(end_date.strip(), "%Y-%m-%d").date() if end_date and end_date.strip() else s_date

    def _parse(t: str | None, default: dt_time, default_sec: int) -> dt_time:
        if not t or not t.strip():
            return default
        parts = [int(p) for p in t.strip().split(":")]
        return dt_time(parts[0], parts[1], parts[2] if len(parts) > 2 else default_sec)

    date_from = datetime.combine(s_date, _parse(start_time, dt_time(0, 0, 0), 0), tzinfo=_TR_TZ)
    date_to = datetime.combine(e_date, _parse(end_time, dt_time(23, 59, 59), 59), tzinfo=_TR_TZ)
    if date_from > date_to:
        raise ValueError("Başlangıç tarihi/saati, bitiş tarihinden büyük olamaz.")
    return date_from.astimezone(timezone.utc), date_to.astimezone(timezone.utc)


def effective_post_limit(limit: int | None, date_from, date_to) -> int | None:
    """Tarih modunda limit verilmediyse sınırsız (None), değilse limit ya da varsayılan."""
    if date_from is not None or date_to is not None:
        return limit
    return limit or settings.default_post_limit


def decide_run_status(*, stopped: bool, errors: list[str], had_progress: bool, source_count: int) -> str:
    """Saf fonksiyon: run'ın son durumunu belirler."""
    if stopped:
        return "partial"
    if not errors:
        return "completed"
    if had_progress or len(errors) < source_count:
        return "partial"
    return "failed"


def is_run_stop_requested(db: Session, run_id: int) -> bool:
    db.expire_all()
    return bool(db.scalar(select(ScrapeRun.stop_requested).where(ScrapeRun.id == run_id)))


def is_collection_running(db: Session, source_type: str | None = None) -> bool:
    q = select(ScrapeRun.id).where(ScrapeRun.status.in_(ACTIVE_STATUSES))
    if source_type in ("community", "user"):
        q = q.where(ScrapeRun.source_type.in_([source_type, "all"]))
    return db.scalar(q.limit(1)) is not None


def _source_exists(db: Session, source_id: int) -> bool:
    if is_source_deleted_signal(source_id):
        return False
    return db.scalar(select(Source.id).where(Source.id == source_id)) is not None


def _append_note(current: str | None, note: str) -> str:
    return f"{current}\n{note}".strip() if current else note


# ---------------------------------------------------------------- run yönetimi

def create_run(db: Session, source_type: str | None) -> ScrapeRun:
    """Yeni 'queued' run oluşturur; aynı tipte aktif run varsa hata verir."""
    if is_collection_running(db, source_type):
        raise CollectionAlreadyRunning("Zaten devam eden bir toplama işlemi var.")
    run = ScrapeRun(
        status="queued",
        source_type=source_type or "all",
        stop_requested=False,
        added_count=0,
        updated_count=0,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def list_scrape_runs(db: Session, limit: int = 20) -> list[ScrapeRun]:
    return db.query(ScrapeRun).order_by(desc(ScrapeRun.started_at)).limit(limit).all()


def get_scrape_progress() -> dict[int, dict]:
    return progress.snapshot()


def request_stop_collection(db: Session, run_id: int | None = None, source_type: str | None = None) -> dict:
    """Durdurma bayrağını DB'ye yazar; tarama thread'leri bu bayrağı okuyup kendileri çıkar."""
    q = db.query(ScrapeRun).filter(ScrapeRun.status.in_(ACTIVE_STATUSES))
    if run_id is not None:
        q = q.filter(ScrapeRun.id == run_id)
    elif source_type in ("community", "user"):
        q = q.filter(ScrapeRun.source_type == source_type)

    run = q.order_by(ScrapeRun.id.desc()).first()
    if not run:
        return {
            "stopped": False,
            "run_id": None,
            "message": "Durdurulacak aktif toplama işlemi bulunamadı.",
        }

    run.stop_requested = True
    if run.status == "queued":
        run.status = "partial"
        run.finished_at = utcnow()
        run.error_summary = _append_note(run.error_summary, STOP_NOTE)
    db.commit()
    db.refresh(run)
    progress.clear_run(run.id)
    return {
        "stopped": True,
        "run_id": run.id,
        "task_id": run.task_id,
        "status": run.status,
        "stop_requested": run.stop_requested,
        "message": "Durdurma sinyali veritabanına işlendi.",
    }


def cleanup_stale_runs(reason: str = "Uygulama kapatıldığı için yarım kalan çalışma sonlandırıldı.") -> int:
    """Açılış/kapanışta asılı kalmış run ve kullanıcı senkronizasyonlarını kapatır."""
    with session_scope() as db:
        now = utcnow()
        stale = db.query(ScrapeRun).filter(ScrapeRun.status.in_(ACTIVE_STATUSES)).all()
        for run in stale:
            had_progress = (run.added_count or 0) > 0 or (run.updated_count or 0) > 0
            run.status = "partial" if had_progress else "failed"
            run.stop_requested = False
            run.finished_at = run.finished_at or now
            run.error_summary = _append_note(run.error_summary, reason)

        for src in db.query(Source).filter(Source.sync_status.in_(["pending", "processing"])):
            src.sync_status, src.sync_error = "failed", reason
        db.commit()
    progress.stop_open(reason)
    return len(stale)


# ---------------------------------------------------------------- tarama

def _collect_single_source(
    session_factory: sessionmaker,
    source_id: int,
    run_id: int,
    post_limit: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    run_export_dir: str | None,
    client: VkClient,
) -> SourceResult:
    """Tek kaynağı tarar. Thread içinde çalışır -> KENDİ session'ını açar."""
    result = SourceResult()
    fetched = 0
    with session_factory() as db:
        try:
            src = db.get(Source, source_id)
            if src is None:
                return result
            if src.is_closed:
                progress.update(source_id, status="failed", error="Kapalı profil")
                return result

            owner_id = src.vk_owner_id
            progress.update(source_id, status="running")
            if run_export_dir:
                append_source_jsonl(run_export_dir, src)

            last_stop_ts = 0.0
            cached_stop = False

            def stop_check(rid: int = run_id, sid: int = source_id) -> bool:
                nonlocal last_stop_ts, cached_stop
                if is_source_deleted_signal(sid):
                    return True
                now = time.monotonic()
                if now - last_stop_ts >= 0.4:
                    last_stop_ts = now
                    cached_stop = is_run_stop_requested(db, rid)
                return cached_stop

            for batch in fetch_post_batches(
                client,
                owner_id,
                limit=post_limit,
                date_from=date_from,
                date_to=date_to,
                should_stop=stop_check,
            ):
                
                if is_source_deleted_signal(source_id) or not _source_exists(db, source_id):
                    db.rollback()
                    result.stopped = True
                    return result

                added, updated = upsert_posts(db, source_id, batch)
                db.commit()
                result.added += added
                result.updated += updated

                if run_export_dir:
                    ids = [p["vk_post_id"] for p in batch]
                    saved = db.query(Post).filter(Post.source_id == source_id, Post.vk_post_id.in_(ids)).all()
                    append_posts_jsonl(run_export_dir, saved, source=src)
                    # Yorumları DB'ye yazmadan çoklu işçiyle o anda çekip doğrudan comments.jsonl'e yaz
                    # t_c = time.monotonic()
                    # logger.info("run=%s src=%s (%s) batch=%s yorumlar başlıyor", run_id, source_id, src.title, len(batch))
                    collect_posts_comments_to_jsonl(
                        client,
                        src,
                        batch,
                        run_export_dir,
                        should_stop=stop_check,
                    )
                    #logger.info("run=%s src=%s (%s) yorumlar bitti (%.2fs)", run_id, source_id, src.title, time.monotonic() - t_c)
                fetched += len(batch)
                computed_pct = (
                    min(99, fetched * 100 // post_limit)
                    if post_limit
                    else min(90, 15 + fetched * 5)
                )
                progress.update(
                    source_id,
                    status="running",
                    fetched=fetched,
                    added=result.added,
                    updated=result.updated,
                    percent=computed_pct,
                )
            else:
                progress.update(source_id, status="completed", percent=100)
        except Exception as exc:
            db.rollback()
            logger.warning("Kaynak #%s taranamadı: %s", source_id, exc)
            result.error = str(exc)
            progress.update(source_id, status="failed", error=str(exc))
    return result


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
    """Aktif kaynakları en fazla `collection_workers` thread ile paralel tarar."""
    run = db.get(ScrapeRun, run_id) if run_id is not None else create_run(db, source_type)
    if run is None:
        return None

    if run.stop_requested or run.status not in ACTIVE_STATUSES:
        if run.status in ACTIVE_STATUSES:
            run.status, run.finished_at = "partial", utcnow()
            run.error_summary = _append_note(run.error_summary, STOP_NOTE)
            db.commit()
        return run

    run.status = "running"
    run.started_at = run.started_at or utcnow()
    run_export_dir = str(make_run_export_dir(export_dir or settings.default_export_dir, prefix=f"run_{run.id}"))
    db.commit()

    post_limit = effective_post_limit(limit, date_from, date_to)
    vk_client = client or VkClient()
    session_factory = sessionmaker(bind=db.get_bind(), autoflush=False)

    q = db.query(Source).filter(Source.is_active.is_(True))
    if source_type in ("community", "user"):
        q = q.filter(Source.source_type == source_type)
    sources = {s.id: s.title for s in q.all()}

    for sid in sources:
        progress.update(
            sid,
            run_id=run.id,
            status="queued",
            fetched=0,
            target=post_limit,
            added=0,
            updated=0,
            percent=0,
            error=None,
        )

    errors: list[str] = []
    total_added = total_updated = 0
    stopped = False

    if sources:
        with ThreadPoolExecutor(
            max_workers=min(settings.collection_workers, len(sources)),
            thread_name_prefix="collect",
        ) as pool:
            futures = {
                pool.submit(
                    _collect_single_source,
                    session_factory,
                    sid,
                    run.id,
                    post_limit,
                    date_from,
                    date_to,
                    run_export_dir,
                    vk_client,
                ): sid
                for sid in sources
            }
            for fut in as_completed(futures):
                res = fut.result()
                total_added += res.added
                total_updated += res.updated
                stopped |= res.stopped
                if res.error:
                    errors.append(f"{sources[futures[fut]]}: {res.error}")

    if stopped:
        errors.append("Toplama kullanıcı tarafından durduruldu.")

    db.expire_all()
    run = db.get(ScrapeRun, run.id)
    if run is None:
        return None
    run.finished_at = utcnow()
    run.added_count, run.updated_count = total_added, total_updated
    run.error_summary = "\n".join(errors) or None
    run.status = decide_run_status(
        stopped=stopped,
        errors=errors,
        had_progress=bool(total_added or total_updated),
        source_count=len(sources),
    )
    db.commit()
    db.refresh(run)

    if run_export_dir:
        append_scrape_run_jsonl(run_export_dir, run)
    progress.clear_run(run.id)
    return run