from sqlalchemy.exc import IntegrityError

from app.tasks.celery_app import celery_app
from app.db.session import SessionLocal
from app.models.vk import Source
from app.services import sources as sources_service


@celery_app.task(name="sources.sync_user_source", bind=True)
def sync_user_source_bg(self, source_id: int) -> dict:
    db = SessionLocal()
    try:
        updated = sources_service.run_user_source_sync(db, source_id)
        if not updated:
            return {"source_id": source_id, "status": "deleted_or_missing"}
        return {"source_id": source_id, "status": updated.sync_status}
    except IntegrityError:
        db.rollback()
        return {"source_id": source_id, "status": "deleted_during_sync"}
    finally:
        db.close()