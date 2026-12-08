# app/services/collector.py
import threading

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.vk import Post, ScrapeRun, Source, utcnow
from app.scraper.vk_client import VkClient
from app.scraper.wall import fetch_post_batches
from app.core.config import settings

from celery import Celery

celery_app = Celery(
    "vk_scrape",
    broker="redis://localhost:6379/0",
    backend="redis://localhost:6379/1",
)


# Aktif tarama oturumunu thread-safe şekilde takip eden global durum
_active_run_id: int | None = None
_active_stop_event: threading.Event | None = None
_state_lock = threading.Lock()
_bg_stop_event = threading.Event()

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

        db.commit()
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

def run_collection(
    db: Session,
    run_id: int | None = None,
    limit: int | None = None,
    source_type: str | None = None,
    client: VkClient | None = None,
) -> ScrapeRun | None:
    post_limit = limit or settings.default_post_limit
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

    for source in sources:
        if _is_run_stop_requested(db, run.id):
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
            source_stopped = False
            for batch in fetch_post_batches(
                vk_client,
                source_owner_id,
                limit=post_limit,
                should_stop=lambda rid=run.id: _is_run_stop_requested(db, rid),
            ):
                if not _source_exists(db, source_id):
                    db.rollback()
                    source_stopped = True
                    break

                added, updated = upsert_posts(db, source_id, batch)
                db.commit()
                total_added += added
                total_updated += updated

                if _is_run_stop_requested(db, run.id):
                    was_stopped = True
                    source_stopped = True
                    break

            if source_stopped or was_stopped:
                was_stopped = True
                break
        except Exception as exc:
            db.rollback()
            errors.append(f"{source_label}: {exc}")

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

    return run


@celery_app.task
def run_collection_bg(
    run_id: int | None = None,
    limit: int | None = None,
    source_type: str | None = None,
) -> None:
    db = SessionLocal()
    try:
        run_collection(db, run_id=run_id, limit=limit, source_type=source_type)
    finally:
        db.close()
        