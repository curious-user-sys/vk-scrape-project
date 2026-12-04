# app/services/sources.py
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.exceptions.exceptions import DuplicateSourceError
from app.models.vk import Source, UserFollower
from app.scraper.vk_client import VkClient


def get_source(db: Session, source_id: int) -> Source:
    """ID'ye göre kaynağı döner; bulunamazsa LookupError fırlatır."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")
    return source

def list_source_followers(
    db: Session,
    source_id: int,
    *,
    q: str | None = None,
    only_unfollowed: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    """Bir kaynağın takipçilerini filtrelenmiş ve sayfalanmış olarak döner."""
    query = db.query(UserFollower).filter(UserFollower.source_id == source_id)

    if only_unfollowed:
        query = query.filter(UserFollower.is_following.is_(False))
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            (UserFollower.full_name.ilike(term))
            | (UserFollower.screen_name.ilike(term))
            | (UserFollower.profile_url.ilike(term))
        )

    total = query.count()
    items = (
        query.order_by(UserFollower.is_following.desc(), UserFollower.last_seen_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "items": [
            {
                "id": r.vk_user_id,
                "name": r.full_name,
                "screen_name": r.screen_name,
                "photo": r.photo_url,
                "url": r.profile_url,
                "is_following": r.is_following,
                "first_seen_at": r.first_seen_at.isoformat() if r.first_seen_at else None,
                "last_seen_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
                "unfollowed_at": r.unfollowed_at.isoformat() if r.unfollowed_at else None,
            }
            for r in items
        ],
    }

def create_source(
    db: Session,
    *,
    input_ref: str,
    source_type: str = "community",
    client: VkClient | None = None,
) -> Source:
    """VK kaynağını çözümler, mükerrer değilse veritabanına kaydeder."""
    vk_client = client or VkClient()

    if source_type == "user":
        info = vk_client.resolve_user(input_ref)
    else:
        info = vk_client.resolve_community(input_ref)
        info["source_type"] = "community"

    existing = db.query(Source).filter(Source.vk_owner_id == info["vk_owner_id"]).first()
    if existing:
        raise DuplicateSourceError("Bu VK kaynağı zaten kayıtlı.")

    source = Source(input_ref=input_ref.strip(), **info)
    db.add(source)
    db.commit()
    db.refresh(source)
    return source

def update_source(db: Session, source_id: int, *, is_active: bool) -> Source:
    """Kaynağın aktif/pasif durumunu günceller."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")
    source.is_active = is_active
    db.commit()
    db.refresh(source)
    return source

def delete_source(db: Session, source_id: int) -> None:
    """Kaynağı veritabanından siler."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")
    db.delete(source)
    db.commit()

def list_sources(db: Session) -> list[Source]:
    """Tüm kaynakları en yeni eklenenden eskiye doğru döner."""
    return db.query(Source).order_by(desc(Source.created_at)).all()

