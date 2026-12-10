# app/api/routes.py
from datetime import datetime
import threading

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.exceptions.exceptions import DuplicateSourceError, VkNotFoundError, VkScraperError
from app.models.vk import ScrapeRun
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
from app.services import jsonl_exporter
from app.services import overview as overview_service
from app.services import posts as posts_service
from app.services import sources as sources_service
from app.services import translator
from app.services.collector import request_stop_collection
from app.services.jsonl_exporter import export_all_db_to_jsonl
from app.tasks.manager import enqueue_collection, enqueue_user_source_sync

_active_profile_sync_events: dict[int, threading.Event] = {}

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
            enqueue_user_source_sync(source.id)
            return source
        return sources_service.create_community_source(
            db, input_ref=payload.input_ref, export_dir=payload.export_dir
        )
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


# Aktif-Pasif kaynak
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
def sync_source_profile(
    source_id: int,
    export_dir: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    ev = threading.Event()
    _active_profile_sync_events[source_id] = ev
    try:
        return sources_service.sync_user_profile(
            db, source_id, export_dir=export_dir, stop_event=ev
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        _active_profile_sync_events.pop(source_id, None)


# ---- Toplama İşlemi ----


@router.get("/scrape/progress")
def get_scrape_progress():
    return {"items": collector_service.get_scrape_progress()}


@router.get("/collect/status/{task_id}")
def get_collection_status(task_id: str, db: Session = Depends(get_db)):
    clean_task_id = task_id.strip().strip('"').strip("'")
    run = db.query(ScrapeRun).filter(ScrapeRun.task_id == clean_task_id).first()

    if not run:
        return {
            "task_id": clean_task_id,
            "run_id": None,
            "run_status": None,
            "stop_requested": False,
            "state": "PENDING",
            "ready": False,
        }

    state_map = {
        "queued": "PENDING",
        "running": "STARTED",
        "completed": "SUCCESS",
        "partial": "SUCCESS",
        "failed": "FAILURE",
    }
    is_ready = run.status in ("completed", "partial", "failed")

    data = {
        "task_id": clean_task_id,
        "run_id": run.id,
        "run_status": run.status,
        "stop_requested": bool(run.stop_requested),
        "state": state_map.get(run.status, "PENDING"),
        "ready": is_ready,
    }
    if run.status == "failed" and run.error_summary:
        data["error"] = run.error_summary
    return data


@router.post("/scrape/stop")
def stop_collection(
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    run_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return request_stop_collection(db, run_id, source_type)


@router.post("/scrape/run")
def trigger_scrape(
    limit: int | None = Query(default=None, ge=1, le=5000),
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    start_date: str | None = Query(default=None, description="YYYY-MM-DD"),
    start_time: str | None = Query(default=None, description="HH:MM"),
    end_date: str | None = Query(default=None, description="YYYY-MM-DD"),
    end_time: str | None = Query(default=None, description="HH:MM"),
    export_dir: str | None = Query(default=None, description="JSONL çıktı dizini"),
    db: Session = Depends(get_db),
):
    try:
        date_from, date_to = collector_service.resolve_date_range(
            start_date=start_date,
            start_time=start_time,
            end_date=end_date,
            end_time=end_time,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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

    task_id = enqueue_collection(
        run_id=run.id,
        limit=limit,
        source_type=source_type,
        date_from=date_from,
        date_to=date_to,
        export_dir=export_dir,
    )

    run.task_id = task_id
    db.commit()
    db.refresh(run)

    return {
        "run_id": run.id,
        "task_id": task_id,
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
    export_dir: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    try:
        data = posts_service.sync_comments(
            db,
            post_id,
            page=page,
            page_size=page_size,
            export_dir=export_dir,
        )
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


# ---- Tüm verileri jsonl dosyaya yazma ----

@router.get("/export/stats")
def get_export_stats(
    source_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func
    from app.models.vk import Comment, Post, Source, UserFollower

    comm_q = db.query(func.count(Source.id)).filter(Source.source_type != "user")
    user_q = db.query(func.count(Source.id)).filter(Source.source_type == "user")
    post_q = db.query(func.count(Post.id))
    comment_q = db.query(func.count(Comment.id))
    follower_q = db.query(func.count(UserFollower.id))

    if source_id is not None:
        comm_q = comm_q.filter(Source.id == source_id)
        user_q = user_q.filter(Source.id == source_id)
        post_q = post_q.filter(Post.source_id == source_id)
        comment_q = comment_q.join(Post, Comment.post_id == Post.id).filter(Post.source_id == source_id)
        follower_q = follower_q.filter(UserFollower.source_id == source_id)

    return {
        "communities": int(comm_q.scalar() or 0),
        "users": int(user_q.scalar() or 0),
        "posts": int(post_q.scalar() or 0),
        "comments": int(comment_q.scalar() or 0),
        "followers": int(follower_q.scalar() or 0),
    }

@router.post("/export/jsonl")
def export_db_to_jsonl(
    export_dir: str = Query(..., min_length=1, description="Örn: /home/Desktop/vk_exports"),
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    source_ids: list[int] | None = Query(default=None),
    collections: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
):
    try:
        return export_all_db_to_jsonl(
            db,
            export_dir=export_dir,
            source_type=source_type,
            source_ids=source_ids,
            collections=collections,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Dizine yazılamadı: {exc}") from exc

@router.get("/export/progress")
def get_jsonl_export_progress():
    return jsonl_exporter.get_export_progress()

@router.post("/export/cancel")
def cancel_jsonl_export():
    jsonl_exporter.request_cancel_export()
    return {"cancelled": True, "message": "Dışa aktarım durdurma sinyali gönderildi."}


@router.post("/sources/{source_id}/cancel-sync")
def cancel_source_profile_sync(source_id: int):
    ev = _active_profile_sync_events.get(source_id)
    if ev:
        ev.set()
        return {"cancelled": True, "source_id": source_id}
    return {"cancelled": False, "message": "Aktif profil senkronizasyonu bulunamadı."}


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