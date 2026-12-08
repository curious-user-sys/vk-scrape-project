# app/api/routes.py
from datetime import datetime
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fastapi import APIRouter
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.models.vk import ScrapeRun, Source
from app.db.session import SessionLocal, get_db
from app.exceptions.exceptions import DuplicateSourceError, VkNotFoundError, VkScraperError
from app.schemas.vk import (
    OverviewOut,
    PaginatedCommentsOut,
    PaginatedPostsOut,
    PostDetailOut,
    ScrapeRunOut,
    SourceCreate,
    SourceOut,
    SourceUpdate,
)
from app.services import collector as collector_service
from app.services import overview as overview_service
from app.services import posts as posts_service
from app.services import sources as sources_service
from app.services import translator
from app.services.collector import run_collection_bg, celery_app, request_stop_collection
from app.tasks.source_tasks import sync_user_source_bg

from celery.result import AsyncResult

router = APIRouter(prefix="/api", tags=["vk-scrape"])

# ---- Genel Bakış ----


@router.get("/overview", response_model=OverviewOut)
def get_overview(
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    db: Session = Depends(get_db),
):
    data = overview_service.get_overview(db, source_type=source_type)
    return OverviewOut(**data)


# ---- Kaynak Yönetimi ----


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return sources_service.list_sources(db)

@router.post("/sources", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceCreate, db: Session = Depends(get_db)):
    try:
        if payload.source_type == "user":
            source = sources_service.create_user_source_card(db, input_ref=payload.input_ref)
            sync_user_source_bg.delay(source.id)
            return source
        return sources_service.create_community_source(db, input_ref=payload.input_ref)
    
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VkNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DuplicateSourceError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Bu VK kaynağı zaten kayıtlı veya eşzamanlı ekleme çakışması oluştu.",
        ) from exc
    except VkScraperError as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from exc


#Aktif-Pasif kaynak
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

# ---- Toplama İşlemi ----

@router.get("/collect/status/{task_id}")
def get_collection_status(task_id: str, db: Session = Depends(get_db)):
    clean_task_id = task_id.strip().strip('"').strip("'")
    res = AsyncResult(clean_task_id, app=celery_app)
    run = db.query(ScrapeRun).filter(ScrapeRun.task_id == clean_task_id).first()

    data = {
        "task_id": clean_task_id,
        "run_id": run.id if run else None,
        "run_status": run.status if run else None,
        "stop_requested": run.stop_requested if run else False,
        "state": res.state,
        "ready": res.ready(),
    }
    if res.failed():
        data["error"] = str(res.result)
    elif res.successful():
        data["result"] = res.result
    return data


@router.post("/scrape/stop")
def stop_collection(
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    run_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    print("DURDURMA İSTEĞİ GELDİ")
    print("run_id:", run_id)
    print("source_type:", source_type)

    result = request_stop_collection(db, run_id, source_type)

    print("SONUÇ:", result)

    return result

@router.post("/scrape/run")
def trigger_scrape(
    limit: int | None = None,
    source_type: str | None = None,
    db: Session = Depends(get_db),
):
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

    task = run_collection_bg.delay(
        run_id=run.id,
        limit=limit,
        source_type=source_type,
    )

    run.task_id = task.id
    db.commit()
    db.refresh(run)

    return {
        "run_id": run.id,
        "task_id": task.id,
        "status": run.status,
    }


@router.get("/scrape/runs", response_model=list[ScrapeRunOut])
def list_scrape_runs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    return collector_service.list_scrape_runs(db, limit=limit)

# ---- Gönderiler ----


@router.get("/posts", response_model=PaginatedPostsOut)
def list_posts(
    q: str | None = Query(default=None, description="Gönderi metninde arama"),
    source_id: int | None = Query(default=None),
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    data = posts_service.list_posts(
        db,
        q=q,
        source_id=source_id,
        source_type=source_type,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return PaginatedPostsOut(**data)


@router.get("/posts/{post_id}", response_model=PostDetailOut)
def get_post_detail(post_id: int, db: Session = Depends(get_db)):
    try:
        data = posts_service.get_post_detail(db, post_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return PostDetailOut(**data)


@router.get("/posts/{post_id}/comments", response_model=PaginatedCommentsOut)
def get_post_comments(
    post_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = posts_service.sync_comments(db, post_id, page=page, page_size=page_size)
    except (LookupError, VkNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return PaginatedCommentsOut(**data)


@router.post("/posts/{post_id}/translate")
def translate_post(post_id: int, target: str = Query(default="tr"), db: Session = Depends(get_db)):
    try:
        translated = translator.translate_post(db, post_id, target)
        return {"post_id": post_id, "translated_text": translated}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Çeviri başarısız: {exc}") from exc


# ---- Canlı Topluluk Arama ----


@router.get("/vk/search/communities")
def search_vk_communities(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(default=8, ge=1, le=20),
):
    try:
        return {"items": sources_service.search_vk_communities(q, limit=limit)}
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc