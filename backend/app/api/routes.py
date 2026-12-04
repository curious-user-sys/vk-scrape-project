# app/api/routes.py
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.vk import (
    OverviewOut,
    PaginatedCommentsOut,
    PaginatedPostsOut,
    PostDetailOut,
    ScrapeRunOut,
    ScrapeTriggerRequest,
    SourceCreate,
    SourceOut,
    SourceUpdate,
)
from app.scraper.vk_client import VkClient, VkNotFoundError, VkScraperError
from app.services import overview as overview_service
from app.services import posts as posts_service
from app.services import sources as sources_service
from app.services import translator
from app.services.collector import (
    is_collection_running,
    list_scrape_runs as get_scrape_runs,
    request_stop_collection,
    run_collection_bg,
    sync_comments,
    sync_user_profile,
)
import json
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from app.db.session import SessionLocal, get_db

router = APIRouter(prefix="/api", tags=["vk-scrape"])

# ---- Genel Bakış ----

# Genel panel istatistikleri getirilir
@router.get("/overview", response_model=OverviewOut)
def get_overview(
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    db: Session = Depends(get_db),
):
    data = overview_service.get_overview(db, source_type=source_type)
    return OverviewOut(**data)

# ---- Kaynak Yönetimi ----

# Kaynaklar listelenir
@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return sources_service.list_sources(db)

# Yeni kaynak oluşturulur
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
    except sources_service.DuplicateSourceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

# Kaynağın aktiflik durumu güncellenir
@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(source_id: int, payload: SourceUpdate, db: Session = Depends(get_db)):
    try:
        return sources_service.update_source(db, source_id, is_active=payload.is_active)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

# Kaynak silinir
@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    try:
        sources_service.delete_source(db, source_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

# Kaynağı takip edenler listelenir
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

# Kullanıcı kaynağının profil ve ekstra bilgilerini senkronize eder
@router.post("/sources/{source_id}/sync-profile", response_model=SourceOut)
def sync_source_profile(source_id: int, db: Session = Depends(get_db)):
    try:
        return sync_user_profile(db, source_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

# Yeni kaynak aşamalı (NDJSON) oluşturulur — kart anında, profil ve takipçisiz extras kademeli gelir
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
                    if stage in ("card", "profile", "extras", "followers") and data is not None
                    else data
                )
                yield json.dumps({"stage": stage, "data": serialized}, ensure_ascii=False) + "\n"
        except ValueError as exc:
            yield json.dumps({"stage": "error", "status_code": 400, "detail": str(exc)}, ensure_ascii=False) + "\n"
        except VkNotFoundError as exc:
            yield json.dumps({"stage": "error", "status_code": 404, "detail": str(exc)}, ensure_ascii=False) + "\n"
        except sources_service.DuplicateSourceError as exc:
            yield json.dumps({"stage": "error", "status_code": 409, "detail": str(exc)}, ensure_ascii=False) + "\n"
        except VkScraperError as exc:
            yield json.dumps({"stage": "error", "status_code": 502, "detail": str(exc)}, ensure_ascii=False) + "\n"
        finally:
            db.close()

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")
# ---- Toplama İşlemi ----

# Geçmiş tarama kayıtları listelenir
@router.get("/scrape/runs", response_model=list[ScrapeRunOut])
def list_scrape_runs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    return get_scrape_runs(db, limit=limit)

# Arka planda toplama işlemi tetiklenir
@router.post("/scrape/run", status_code=status.HTTP_202_ACCEPTED)
def trigger_scrape(
    background_tasks: BackgroundTasks,
    payload: ScrapeTriggerRequest | None = None,
    db: Session = Depends(get_db),
):
    if is_collection_running(db):
        raise HTTPException(status_code=409, detail="Devam eden bir toplama işlemi zaten var.")

    limit = payload.limit if payload else None
    source_type = payload.source_type if payload else None
    background_tasks.add_task(run_collection_bg, limit, source_type)

    return {"message": "Toplama işlemi arka planda başlatıldı."}

# Devam eden toplama işlemine durdurma sinyali gönderilir
@router.post("/scrape/stop")
def stop_scrape(db: Session = Depends(get_db)):
    return request_stop_collection(db)

# ---- Gönderiler ----

# Gönderiler filtrelenip sayfalı listelenir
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

# Gönderi detayı görüntülenir
@router.get("/posts/{post_id}", response_model=PostDetailOut)
def get_post_detail(post_id: int, db: Session = Depends(get_db)):
    try:
        data = posts_service.get_post_detail(db, post_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return PostDetailOut(**data)

# Gönderi yorumları çekilir ve senkronize edilir
@router.get("/posts/{post_id}/comments", response_model=PaginatedCommentsOut)
def get_post_comments(
    post_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = sync_comments(db, post_id, page=page, page_size=page_size)
    except (LookupError, VkNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return PaginatedCommentsOut(**data)

# Gönderi metni çevrilir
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

# VK üzerinden canlı topluluk araması yapılır
@router.get("/vk/search/communities")
def search_vk_communities(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(default=8, ge=1, le=20),
):
    client = VkClient(request_delay=0.0, max_retries=1)
    try:
        return {"items": client.search_communities(q.strip(), count=limit)}
    except VkScraperError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc