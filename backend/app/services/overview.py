# app/services/overview.py
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models.vk import Post, ScrapeRun, Source
from app.services.collector import is_collection_running
from app.exceptions.exceptions import VkScraperError, VkAuthError, VkNotFoundError, VkTransientError

def get_overview(db: Session, source_type: str | None = None) -> dict:
    """Panel özeti için kaynak, gönderi ve son tarama istatistiklerini hesaplar."""
    src_q = db.query(Source)
    post_q = db.query(Post).join(Source)

    if source_type:
        src_q = src_q.filter(Source.source_type == source_type)
        post_q = post_q.filter(Source.source_type == source_type)

    total_sources = src_q.count()
    active_sources = src_q.filter(Source.is_active.is_(True)).count()
    total_posts = post_q.count()
    last_run = db.query(ScrapeRun).order_by(desc(ScrapeRun.started_at)).first()
    is_running = is_collection_running(db)

    return {
        "total_sources": total_sources,
        "active_sources": active_sources,
        "total_posts": total_posts,
        "is_running": is_running,
        "last_run": last_run,
    }