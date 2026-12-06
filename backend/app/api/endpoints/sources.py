# app/api/endpoints/sources.py
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.exceptions.exceptions import DuplicateSourceError, VkNotFoundError, VkScraperError
from app.schemas.vk import SourceCreate, SourceOut, SourceUpdate
from app.services import sources as sources_service

router = APIRouter()


def _stream_error_line(status_code: int, exc: Exception) -> str:
    """Akış (NDJSON) uç noktası için hata satırı üretir."""
    return json.dumps({"stage": "error", "status_code": status_code, "detail": str(exc)}, ensure_ascii=False) + "\n"


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return sources_service.list_sources(db)


@router.post("/sources", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceCreate, db: Session = Depends(get_db)):
    try:
        return sources_service.create_source(
            db,
            input_ref=payload.input_ref,
            source_type=payload.source_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DuplicateSourceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(source_id: int, payload: SourceUpdate, db: Session = Depends(get_db)):
    try:
        return sources_service.update_source(db, source_id, is_active=payload.is_active)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    try:
        sources_service.delete_source(db, source_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/sources/{source_id}/followers")
def list_users_followers(
    source_id: int,
    q: str | None = Query(default=None),
    only_unfollowed: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return sources_service.list_users_followers(
        db,
        source_id,
        q=q,
        only_unfollowed=only_unfollowed,
        page=page,
        page_size=page_size,
    )


@router.post("/sources/{source_id}/sync-profile", response_model=SourceOut)
def sync_source_profile(source_id: int, db: Session = Depends(get_db)):
    try:
        return sources_service.sync_user_profile(db, source_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/sources/stream")
def create_source_stream(payload: SourceCreate):
    def event_stream():
        db = SessionLocal()
        try:
            for event in sources_service.stream_create_source(
                db,
                input_ref=payload.input_ref,
                source_type=payload.source_type,
            ):
                stage = event.get("stage")
                data = event.get("data")
                serialized = (
                    SourceOut.model_validate(data).model_dump(mode="json")
                    if stage in ("card", "profile", "extras", "followers", "complete")
                    and data is not None
                    else data
                )
                yield json.dumps({"stage": stage, "data": serialized}, ensure_ascii=False) + "\n"
        except ValueError as exc:
            yield _stream_error_line(400, exc)
        except VkNotFoundError as exc:
            yield _stream_error_line(404, exc)
        except DuplicateSourceError as exc:
            yield _stream_error_line(409, exc)
        except VkScraperError as exc:
            yield _stream_error_line(502, exc)
        finally:
            db.close()

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")
