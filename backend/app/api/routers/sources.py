import threading

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.vk import SourceCreate, SourceOut, SourceUpdate
from app.services import sources as sources_service
from app.tasks.manager import enqueue_user_source_sync
from app.core.config import settings

router = APIRouter(prefix="/sources", tags=["sources"])

# Senkron profil yenilemelerinin iptal sinyalleri (source_id -> Event)
_active_profile_syncs: dict[int, threading.Event] = {}
_active_profile_syncs_lock = threading.Lock()


@router.get("", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return sources_service.list_sources(db)


@router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceCreate, db: Session = Depends(get_db)):
    effective_export_dir = payload.export_dir or settings.default_export_dir
    try:
        if payload.source_type == "user":
            source = sources_service.create_user_source_card(
                db, input_ref=payload.input_ref, export_dir=effective_export_dir
            )
            enqueue_user_source_sync(source.id, export_dir=effective_export_dir)
            return source
        return sources_service.create_community_source(
            db, input_ref=payload.input_ref, export_dir=effective_export_dir
        )
    except Exception:
        db.rollback()
        raise


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(source_id: int, payload: SourceUpdate, db: Session = Depends(get_db)):
    return sources_service.update_source(db, source_id, is_active=payload.is_active)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    sources_service.delete_source(db, source_id)


@router.get("/{source_id}/followers")
def list_followers(
    source_id: int,
    q: str | None = Query(default=None),
    only_unfollowed: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return sources_service.list_users_followers(
        db, source_id, q=q, only_unfollowed=only_unfollowed, page=page, page_size=page_size
    )


@router.post("/{source_id}/sync-profile", response_model=SourceOut)
def sync_source_profile(
    source_id: int,
    export_dir: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    from fastapi import HTTPException

    with _active_profile_syncs_lock:
        if source_id in _active_profile_syncs:
            raise HTTPException(status_code=409, detail="Bu profil için zaten aktif bir senkronizasyon çalışıyor.")
        ev = threading.Event()
        _active_profile_syncs[source_id] = ev

    effective_export_dir = export_dir or settings.default_export_dir
    try:
        return sources_service.sync_user_profile(
            db, source_id, export_dir=effective_export_dir, stop_event=ev
        )
    finally:
        with _active_profile_syncs_lock:
            _active_profile_syncs.pop(source_id, None)

@router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceCreate, db: Session = Depends(get_db)):
    effective_export_dir = payload.export_dir or settings.default_export_dir
    try:
        if payload.source_type == "user":
            source = sources_service.create_user_source_card(
                db, input_ref=payload.input_ref, export_dir=effective_export_dir
            )
            enqueue_user_source_sync(source.id, export_dir=effective_export_dir)
            return source

        source = sources_service.create_community_source(
            db, input_ref=payload.input_ref, export_dir=effective_export_dir
        )
        enqueue_user_source_sync(source.id, export_dir=effective_export_dir)
        return source
    except Exception:
        db.rollback()
        raise

@router.post("/{source_id}/cancel-sync")
def cancel_source_profile_sync(source_id: int):
    with _active_profile_syncs_lock:
        ev = _active_profile_syncs.get(source_id)
    if ev:
        ev.set()
        return {"cancelled": True, "source_id": source_id}
    return {"cancelled": False, "message": "Aktif profil senkronizasyonu bulunamadı."}
