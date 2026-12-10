# app/services/overview.py
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models.vk import Post, ScrapeRun, Source
from app.services.collector import is_collection_running


def get_overview(db: Session, source_type: str | None = None) -> dict:
    """Panel özeti için kaynak, gönderi ve son tarama istatistiklerini hesaplar."""
    src_q = db.query(Source)
    post_q = db.query(Post).join(Source)
    run_q = db.query(ScrapeRun)

    if source_type in ("community", "user"):
        src_q = src_q.filter(Source.source_type == source_type)
        post_q = post_q.filter(Source.source_type == source_type)
        run_q = run_q.filter(ScrapeRun.source_type == source_type)

    total_sources = src_q.count()
    active_sources = src_q.filter(Source.is_active.is_(True)).count()
    total_posts = post_q.count()

    last_run = run_q.order_by(desc(ScrapeRun.id)).first()    
    
    is_running = is_collection_running(db, source_type=source_type)

    if last_run is not None:
        task_info = f"Run #{last_run.id} ({last_run.status})"
        stop_requested = bool(last_run.stop_requested)
        task_id = last_run.task_id
    else:
        task_info = "Henüz toplama kaydı yok"
        stop_requested = False
        task_id = None

    return {
        "source_type": source_type or "all",
        "total_sources": total_sources,
        "active_sources": active_sources,
        "total_posts": total_posts,
        "is_running": is_running,
        "last_run": last_run,
        "task_info": task_info,
        "stop_requested": stop_requested,
        "task_id": task_id,
    }

