# app/services/collector.py
import threading

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.vk import Post, ScrapeRun, Source, utcnow
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_posts
from app.services.common import source_exists as _source_exists

# Aktif tarama oturumunu thread-safe şekilde takip eden global durum
_active_run_id: int | None = None
_active_stop_event: threading.Event | None = None
_state_lock = threading.Lock()
_bg_stop_event = threading.Event()


def list_scrape_runs(db: Session, limit: int = 20) -> list[ScrapeRun]:
    """Son tarama geçmişini en yeniden eskiye doğru döner."""
    return (
        db.query(ScrapeRun)
        .order_by(desc(ScrapeRun.started_at))
        .limit(limit)
        .all()
    )


def is_collection_running(db: Session) -> bool:
    """Veritabanında şu an 'running' durumunda bir tarama olup olmadığını döner."""
    return db.query(ScrapeRun.id).filter(ScrapeRun.status == "running").first() is not None


def is_stop_requested(stop_event: threading.Event | None = None) -> bool:
    """İlgili event veya aktif global durdurma sinyali set edilmiş mi kontrol eder."""
    if stop_event is not None and stop_event.is_set():
        return True
    with _state_lock:
        return bool(_active_stop_event is not None and _active_stop_event.is_set())


def request_stop_collection(db: Session) -> dict:
    """Çalışan taramaya durdurma sinyali gönderir veya asılı kaydı kapatır."""
    with _state_lock:
        ev = _active_stop_event
        run_id = _active_run_id

    if ev is not None:
        ev.set()
        return {"stopped": True, "run_id": run_id, "message": "Durdurma sinyali gönderildi."}

    stale_run = (
        db.query(ScrapeRun)
        .filter(ScrapeRun.status == "running")
        .order_by(ScrapeRun.id.desc())
        .first()
    )
    if stale_run:
        stale_run.finished_at = utcnow()
        stale_run.status = "partial"
        note = "Kullanıcı tarafından yarıda kesildi."
        stale_run.error_summary = (
            f"{stale_run.error_summary}\n{note}".strip()
            if stale_run.error_summary
            else note
        )
        db.commit()
        return {"stopped": True, "run_id": stale_run.id, "message": "Asılı kalan tarama kaydı kapatıldı."}

    return {"stopped": False, "run_id": None, "message": "Durdurulacak aktif toplama işlemi bulunamadı."}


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


def _query_active_sources(db: Session, source_type: str | None) -> list[Source]:
    """Taranacak aktif kaynakları isteğe bağlı kaynak tipi filtresiyle döner."""
    q = db.query(Source).filter(Source.is_active.is_(True))
    if source_type in ("community", "user"):
        q = q.filter(Source.source_type == source_type)
    return q.all()


def _decide_run_status(
    was_stopped: bool,
    errors: list[str],
    total_added: int,
    total_updated: int,
    total_sources: int,
) -> str:
    """Tarama sonu durumunu (partial/completed/failed) mevcut kurallara göre belirler."""
    if was_stopped or (errors and (total_added > 0 or total_updated > 0 or len(errors) < total_sources)):
        return "partial"
    if not errors:
        return "completed"
    return "failed"


def run_collection(
    db: Session,
    limit: int | None = None,
    source_type: str | None = None,
    client: VkClient | None = None,
    stop_event: threading.Event | None = None,
) -> ScrapeRun:
    """Aktif kaynakların duvar gönderilerini tarar ve özeti scrape_runs tablosuna yazar."""
    global _active_run_id, _active_stop_event

    post_limit = limit or settings.default_post_limit
    vk_client = client or VkClient()
    active_event = stop_event or threading.Event()

    run = ScrapeRun(started_at=utcnow(), status="running", added_count=0, updated_count=0)
    db.add(run)
    db.commit()
    db.refresh(run)

    with _state_lock:
        _active_run_id = run.id
        _active_stop_event = active_event

    errors: list[str] = []
    total_added = 0
    total_updated = 0
    was_stopped = False

    try:
        sources = _query_active_sources(db, source_type)

        for source in sources:
            if active_event.is_set():
                was_stopped = True
                break

            source_id = source.id
            source_owner_id = source.vk_owner_id
            source_label = f"{source.title} ({source_owner_id})"

            if not _source_exists(db, source_id):
                continue
            if source.source_type not in ("user", "community"):
                continue
            if bool(getattr(source, "is_closed", False)):
                continue

            try:
                posts_data = fetch_posts(vk_client, source_owner_id, limit=post_limit)
                added, updated = upsert_posts(db, source_id, posts_data)

                if active_event.is_set():
                    was_stopped = True
                    db.rollback()
                    break

                if not _source_exists(db, source_id):
                    db.rollback()
                    continue

                db.commit()
                total_added += added
                total_updated += updated
            except Exception as exc:
                db.rollback()
                errors.append(f"{source_label}: {exc}")

        if was_stopped:
            errors.append("Toplama kullanıcı tarafından durduruldu.")

        run.finished_at = utcnow()
        run.added_count = total_added
        run.updated_count = total_updated
        run.error_summary = "\n".join(errors) if errors else None
        run.status = _decide_run_status(
            was_stopped, errors, total_added, total_updated, len(sources)
        )

        db.commit()
        db.refresh(run)
        return run
    finally:
        with _state_lock:
            if _active_run_id == run.id:
                _active_run_id = None
                _active_stop_event = None


def run_collection_bg(limit: int | None = None, source_type: str | None = None) -> None:
    """Arka plan görevi için izole DB oturumu açar, taramayı çalıştırır ve oturumu kapatır."""
    _bg_stop_event.clear()
    db = SessionLocal()
    try:
        run_collection(db, limit=limit, source_type=source_type, stop_event=_bg_stop_event)
    finally:
        db.close()
