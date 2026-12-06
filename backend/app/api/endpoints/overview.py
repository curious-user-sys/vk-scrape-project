# app/api/endpoints/overview.py
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.vk import OverviewOut
from app.services import overview as overview_service

router = APIRouter()


@router.get("/overview", response_model=OverviewOut)
def get_overview(
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    db: Session = Depends(get_db),
):
    data = overview_service.get_overview(db, source_type=source_type)
    return OverviewOut(**data)
