from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.vk import ScrapeRun
from app.schemas.vk import ScrapeRunOut
from app.services import collector as collector_service
from app.tasks.manager import enqueue_collection, task_manager
from app.core.config import settings

router = APIRouter(tags=["scrape"])

_RUN_STATE = {"queued": "PENDING", "running": "STARTED", "completed": "SUCCESS",
              "partial": "SUCCESS", "failed": "FAILURE"}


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
    date_from, date_to = collector_service.resolve_date_range(start_date, start_time, end_date, end_time)
    run = collector_service.create_run(db, source_type)  # aktif run varsa 409
    effective_export_dir = export_dir or settings.default_export_dir
    run.task_id = enqueue_collection(run.id, limit, source_type, date_from, date_to, effective_export_dir)
    db.commit()
    return {"run_id": run.id, "task_id": run.task_id, "status": run.status}


@router.post("/scrape/stop")
def stop_collection(
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    run_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return collector_service.request_stop_collection(db, run_id, source_type)


@router.get("/scrape/progress")
def get_scrape_progress():
    return {"items": collector_service.get_scrape_progress()}


@router.get("/scrape/runs", response_model=list[ScrapeRunOut])
def list_scrape_runs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    return collector_service.list_scrape_runs(db, limit=limit)


@router.get("/collect/status/{task_id}")
def get_collection_status(task_id: str, db: Session = Depends(get_db)):
    task_id = task_id.strip().strip("\"'")
    run = db.query(ScrapeRun).filter(ScrapeRun.task_id == task_id).first()
    task = task_manager.get(task_id)
    if run is None and task is None:
        raise HTTPException(status_code=404, detail="Görev bulunamadı.")
    if run is None:  # nadir: run kaydı yazılmadan sorgulandı
        return {"task_id": task_id, "run_id": None, "run_status": None, "stop_requested": False,
                "state": "PENDING", "ready": False}

    data = {
        "task_id": task_id,
        "run_id": run.id,
        "run_status": run.status,
        "worker_state": task.state.value if task else None,
        "stop_requested": bool(run.stop_requested),
        "state": _RUN_STATE.get(run.status, "PENDING"),
        "ready": run.status in ("completed", "partial", "failed"),
    }
    if run.status == "failed" and run.error_summary:
        data["error"] = run.error_summary
    return data
