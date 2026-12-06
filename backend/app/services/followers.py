# app/services/followers.py
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.vk import UserFollower, utcnow

FOLLOWERS_SAMPLE_LIMIT = 50


def _build_fetched_followers_map(
    followers_data: list[dict] | None, site: str
) -> dict[int, dict]:
    """Ham takipçi listesini `vk_user_id` anahtarlı tekilleştirilmiş sözlüğe dönüştürür."""
    fetched_map: dict[int, dict] = {}
    for item in followers_data or []:
        raw_id = item.get("vk_user_id") if item.get("vk_user_id") is not None else item.get("id")
        if raw_id is None:
            continue
        vk_uid = int(raw_id)
        screen_name = item.get("screen_name")
        full_name = item.get("full_name") or item.get("name") or f"id{vk_uid}"
        photo_url = item.get("photo_url") if item.get("photo_url") is not None else item.get("photo")
        profile_url = (
            item.get("profile_url")
            or item.get("url")
            or f"{site}/{screen_name or f'id{vk_uid}'}"
        )
        fetched_map[vk_uid] = {
            "vk_user_id": vk_uid,
            "full_name": full_name,
            "screen_name": screen_name,
            "photo_url": photo_url,
            "profile_url": profile_url,
        }
    return fetched_map


def upsert_user_followers(
    db: Session,
    source_id: int,
    followers_data: list[dict],
    total_reported: int | None = None,
    fetched_in_run: int | None = None,
    mark_missing_as_unfollowed: bool = True,
) -> dict:
    """Takipçileri (source_id, vk_user_id) üzerinden ekler/günceller ve düşenleri unfollowed_at ile işaretler."""
    site = settings.vk_api_origin
    now = utcnow()
    fetched_map = _build_fetched_followers_map(followers_data, site)

    existing_rows = (
        db.query(UserFollower)
        .filter(UserFollower.source_id == source_id)
        .all()
    )
    existing_by_vk_id = {r.vk_user_id: r for r in existing_rows}

    for vk_uid, data in fetched_map.items():
        existing = existing_by_vk_id.get(vk_uid)
        if existing:
            existing.full_name = data["full_name"]
            existing.screen_name = data["screen_name"]
            existing.photo_url = data["photo_url"]
            existing.profile_url = data["profile_url"]
            existing.last_seen_at = now
            if not existing.is_following:
                existing.is_following = True
                existing.unfollowed_at = None
        else:
            db.add(
                UserFollower(
                    source_id=source_id,
                    vk_user_id=vk_uid,
                    full_name=data["full_name"],
                    screen_name=data["screen_name"],
                    photo_url=data["photo_url"],
                    profile_url=data["profile_url"],
                    is_following=True,
                    first_seen_at=now,
                    last_seen_at=now,
                    unfollowed_at=None,
                )
            )

    if mark_missing_as_unfollowed and fetched_map:
        for existing in existing_rows:
            if existing.vk_user_id not in fetched_map and existing.is_following:
                existing.is_following = False
                existing.unfollowed_at = now

    db.flush()
    all_stored = db.query(UserFollower).filter(UserFollower.source_id == source_id).all()
    sample_list = [
        {
            "id": r.vk_user_id,
            "name": r.full_name,
            "photo": r.photo_url,
            "url": r.profile_url,
            "is_following": r.is_following,
            "unfollowed_at": r.unfollowed_at.isoformat() if r.unfollowed_at else None,
        }
        for r in all_stored[:FOLLOWERS_SAMPLE_LIMIT]
    ]

    return {
        "accessible": True,
        "total": total_reported if total_reported is not None else len(all_stored),
        "stored_total": len(all_stored),
        "fetched_in_run": fetched_in_run if fetched_in_run is not None else len(fetched_map),
        "sample": sample_list,
    }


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
