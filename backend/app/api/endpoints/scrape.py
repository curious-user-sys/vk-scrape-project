# app/api/endpoints/scrape.py
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.vk import ScrapeRunOut, ScrapeTriggerRequest
from app.services import collector as collector_service

router = APIRouter()


@router.get("/scrape/runs", response_model=list[ScrapeRunOut])
def list_scrape_runs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    return collector_service.list_scrape_runs(db, limit=limit)


@router.post("/scrape/run", status_code=status.HTTP_202_ACCEPTED)
def trigger_scrape(
    background_tasks: BackgroundTasks,
    payload: ScrapeTriggerRequest | None = None,
    db: Session = Depends(get_db),
):
    if collector_service.is_collection_running(db):
        raise HTTPException(status_code=409, detail="Devam eden bir toplama işlemi zaten var.")

    limit = payload.limit if payload else None
    source_type = payload.source_type if payload else None
    background_tasks.add_task(collector_service.run_collection_bg, limit, source_type)

    return {"message": "Toplama işlemi arka planda başlatıldı."}


@router.post("/scrape/stop")
def stop_scrape(db: Session = Depends(get_db)):
    return collector_service.request_stop_collection(db)
