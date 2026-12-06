# app/services/common.py
from sqlalchemy.orm import Session

from app.models.vk import Source


def source_exists(db: Session, source_id: int) -> bool:
    """Kaynağın veritabanında hâlâ mevcut olup olmadığını kontrol eder."""
    return db.query(Source.id).filter(Source.id == source_id).first() is not None
