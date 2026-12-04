# app/services/sources.py
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.exceptions.exceptions import DuplicateSourceError
from app.models.vk import Source, UserFollower
from app.scraper.vk_client import VkClient
from app.services.collector import upsert_user_followers
from app.scraper.s_user_profile import iter_resolve_user
from app.scraper.s_user_profile import fetch_user_followers_pageinated, iter_resolve_user
from app.exceptions.exceptions import VkScraperError 

def list_users_followers(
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

def stream_create_source(
    db: Session,
    *,
    input_ref: str,
    source_type: str = "community",
    client: VkClient | None = None,
    max_follower_pages: int = 10,
    follower_page_size: int = 200,
):
    """
    Kullanıcı kaynağını aşamalı oluşturur ve her adımda güncel `Source` kaydını yield eder:
    - 'card'    : kart anında DB'ye yazılır ve ekrana düşer
    - 'profile' : profil detay alanları güncellenir
    - 'extras'  : takipçiler hariç foto/video/abonelikler güncellenir
    - 'followers' : extras'tan sonra takipçiler sayfalı çekilip UserFollower tablosuna yazılır
    Topluluk kaynağı için tek aşamada 'complete' üretir.
    """
    vk_client = client or VkClient()
    cleaned_ref = input_ref.strip()

    if source_type != "user":
        source = create_source(
            db,
            input_ref=cleaned_ref,
            source_type="community",
            client=vk_client,
        )
        yield {"stage": "complete", "data": source}
        return

    source: Source | None = None

    for event in iter_resolve_user(vk_client, cleaned_ref):
        stage = event.get("stage")
        payload = event.get("data") or {}

        if stage == "card":
            existing = (
                db.query(Source)
                .filter(Source.vk_owner_id == payload["vk_owner_id"])
                .first()
            )
            if existing:
                raise DuplicateSourceError("Bu VK kaynağı zaten kayıtlı.")

            source = Source(input_ref=cleaned_ref, **payload)
            db.add(source)
            db.commit()
            db.refresh(source)
            yield {"stage": "card", "data": source}
            continue

        if source is None:
            continue

        current = db.query(Source).filter(Source.id == source.id).first()
        if not current:
            return

        current.title = payload.get("title", current.title)
        current.screen_name = payload.get("screen_name", current.screen_name)
        current.url = payload.get("url", current.url)
        current.is_closed = bool(payload.get("is_closed", current.is_closed))

        existing_profile = dict(current.profile_data or {})
        incoming_profile = dict(payload.get("profile_data") or {})
        merged_profile = {**existing_profile, **incoming_profile}

        if "extras" in existing_profile and "followers" in (existing_profile["extras"] or {}):
            merged_extras = dict(merged_profile.get("extras") or {})
            merged_extras["followers"] = existing_profile["extras"]["followers"]
            merged_profile["extras"] = merged_extras

        current.profile_data = merged_profile
        db.commit()
        db.refresh(current)
        source = current
        yield {"stage": stage, "data": source}

    if source is None:
        return

    # extras yield edildikten sonra takipçileri sayfalı çekip DB'ye kademeli yaz
    offset = 0
    total_reported: int | None = None
    fetched_count = 0

    for _ in range(max_follower_pages):
        current = db.query(Source).filter(Source.id == source.id).first()
        if not current:
            return

        try:
            f_total, batch = fetch_user_followers_pageinated(
                vk_client, current.vk_owner_id, offset=offset, count=follower_page_size
            )
        except VkScraperError as exc:
            profile_dict = dict(current.profile_data or {})
            extras_dict = dict(profile_dict.get("extras") or {})
            extras_dict["followers"] = {
                "accessible": False,
                "total": total_reported,
                "stored_total": db.query(UserFollower).filter(UserFollower.source_id == current.id).count(),
                "fetched_in_run": fetched_count,
                "error": str(exc),
            }
            profile_dict["extras"] = extras_dict
            current.profile_data = profile_dict
            db.commit()
            db.refresh(current)
            source = current
            yield {"stage": "followers", "data": source}
            break

        if total_reported is None and f_total is not None:
            total_reported = f_total

        if not batch:
            break

        fetched_count += len(batch)
        followers_summary = upsert_user_followers(
            db,
            current.id,
            batch,
            total_reported=total_reported,
            fetched_in_run=fetched_count,
        )

        profile_dict = dict(current.profile_data or {})
        extras_dict = dict(profile_dict.get("extras") or {})
        extras_dict["followers"] = followers_summary
        profile_dict["extras"] = extras_dict
        current.profile_data = profile_dict

        db.commit()
        db.refresh(current)
        source = current
        yield {"stage": "followers", "data": source}

        if len(batch) < follower_page_size:
            break
        offset += len(batch)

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
    db.flush()

    if source.source_type == "user":
        extras = (source.profile_data or {}).get("extras") or {}
        followers_block = extras.get("followers") or {}
        initial_followers = followers_block.get("items") or followers_block.get("sample") or []
        if initial_followers:
            upsert_user_followers(
                db,
                source.id,
                initial_followers,
                total_reported=followers_block.get("total"),
                fetched_in_run=followers_block.get("fetched"),
            )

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