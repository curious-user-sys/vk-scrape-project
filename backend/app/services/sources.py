# app/services/sources.py
import threading

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import settings
from app.exceptions.exceptions import DuplicateSourceError, VkScraperError
from app.models.vk import Source, UserFollower, utcnow
from app.scraper.community import resolve_community, search_communities
from app.scraper.user import (
    fetch_user_followers_page,
    resolve_user,
)
from app.scraper.vk_client import VkClient
from app.services.jsonl_exporter import append_followers_jsonl, append_source_jsonl

def _source_exists(db: Session, source_id: int) -> bool:
    return db.query(Source.id).filter(Source.id == source_id).first() is not None


def _save_new_source(db: Session, *, input_ref: str, info: dict, export_dir: str | None = None,) -> Source:
    existing = db.query(Source).filter(Source.vk_owner_id == info["vk_owner_id"]).first()
    if existing:
        raise DuplicateSourceError("Bu VK kaynağı zaten kayıtlı.")

    source = Source(input_ref=input_ref.strip(), **info)
    db.add(source)
    db.commit()
    db.refresh(source)
    if export_dir:
        append_source_jsonl(export_dir, source)
    return source

def create_user_source_card(
    db: Session,
    *,
    input_ref: str,
    client: VkClient | None = None,
    export_dir: str | None = None
) -> Source:
    """Kullanıcının yalnızca ilk kart bilgisini hızlıca çözer ve sync_status='pending' ile kaydeder."""
    vk_client = client or VkClient()
    cleaned_ref = input_ref.strip()

    for event in resolve_user(vk_client, cleaned_ref):
        if event.get("stage") == "card":
            info = dict(event.get("data") or {})
            info["source_type"] = "user"
            info["sync_status"] = "pending"
            info["sync_error"] = None
            return _save_new_source(
                db,
                input_ref=cleaned_ref,
                info=info,
                export_dir=export_dir,
            )

    raise VkScraperError("Kullanıcı profili çözümlenemedi.")


def run_user_source_sync(
    db: Session,
    source_id: int,
    *,
    max_follower_pages: int = 10,
    follower_page_size: int = 200,
    export_dir: str | None = None
) -> Source | None:
    """Celery worker tarafından çağrılır: profil, extras ve takipçileri arka planda doldurur."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        return None
    if source.source_type != "user":
        source.sync_status = "ready"
        source.sync_error = None
        db.commit()
        return source

    source.sync_status = "processing"
    source.sync_error = None
    db.commit()

    vk_client = VkClient()
    ref_or_id = str(source.vk_owner_id)

    try:
        # 1) Profil ve extras aşamalı güncelleme (kartı tekrar eklemeden)
        for event in resolve_user(vk_client, ref_or_id):
            stage = event.get("stage")
            if stage == "card":
                continue
            if not _source_exists(db, source_id):
                db.rollback()
                return None
            payload = event.get("data") or {}
            updated = _update_source_profile_data(db, source_id, payload=payload)
            if not updated:
                return None

        # 2) Takipçileri sayfalı çekip UserFollower tablosuna yazma
        offset = 0
        total_reported: int | None = None
        fetched_count = 0

        for _ in range(max_follower_pages):
            current = db.query(Source).filter(Source.id == source_id).first()
            if not current:
                return None

            try:
                f_total, batch = fetch_user_followers_page(
                    vk_client, current.vk_owner_id, offset=offset, count=follower_page_size
                )
            except VkScraperError as exc:
                _update_source_profile_data(
                    db,
                    source_id,
                    followers_summary={
                        "accessible": False,
                        "total": total_reported,
                        "stored_total": db.query(UserFollower)
                        .filter(UserFollower.source_id == source_id)
                        .count(),
                        "fetched_in_run": fetched_count,
                        "error": str(exc),
                    },
                )
                break

            if total_reported is None and f_total is not None:
                total_reported = f_total
            if not batch:
                break

            fetched_count += len(batch)
            followers_summary = upsert_user_followers(
                db,
                source_id,
                batch,
                total_reported=total_reported,
                fetched_in_run=fetched_count,
                mark_missing_as_unfollowed=False,
            )

            updated = _update_source_profile_data(
                db, source_id, followers_summary=followers_summary
            )
            if not updated:
                return None

            if len(batch) < follower_page_size:
                break
            offset += len(batch)

        final_src = db.query(Source).filter(Source.id == source_id).first()
        if not final_src:
            return None
        final_src.sync_status = "ready"
        final_src.sync_error = None
        db.commit()
        db.refresh(final_src)
        if export_dir:
            append_source_jsonl(export_dir, final_src)
        return final_src

    except Exception as exc:
        db.rollback()
        failed_src = db.query(Source).filter(Source.id == source_id).first()
        if failed_src:
            failed_src.sync_status = "failed"
            failed_src.sync_error = str(exc)
            db.commit()
        raise

def _update_source_profile_data(
    db: Session,
    source_id: int,
    *,
    payload: dict | None = None,
    followers_summary: dict | None = None,
) -> Source | None:
    current = db.query(Source).filter(Source.id == source_id).first()
    if not current:
        return None

    if payload:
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

    if followers_summary is not None:
        profile_dict = dict(current.profile_data or {})
        extras_dict = dict(profile_dict.get("extras") or {})
        extras_dict["followers"] = followers_summary
        profile_dict["extras"] = extras_dict
        current.profile_data = profile_dict

    db.commit()
    db.refresh(current)
    return current


def list_sources(db: Session) -> list[Source]:
    """Tüm kaynakları en yeni eklenenden eskiye doğru döner."""
    return db.query(Source).order_by(desc(Source.created_at)).all()


def create_community_source(
    db: Session,
    *,
    input_ref: str,
    client: VkClient | None = None,
    export_dir: str | None = None,
) -> Source:
    """Topluluk kaynağını çözümler ve veritabanına kaydeder."""
    vk_client = client or VkClient()
    
    info = resolve_community(vk_client, input_ref)
    info["source_type"] = "community"

    return _save_new_source(db, input_ref=input_ref, info=info, export_dir=export_dir)


def create_user_source(
    db: Session,
    *,
    input_ref: str,
    client: VkClient | None = None,
    export_dir: str | None = None
) -> Source:
    """Kullanıcı kaynağını çözümler ve veritabanına kaydeder."""
    vk_client = client or VkClient()

    info = {}
    for event in resolve_user(vk_client, input_ref):
        info = event["data"]
    info["source_type"] = "user"
    return _save_new_source(db, input_ref=input_ref, info=info, export_dir=export_dir)


def create_source(
    db: Session,
    *,
    input_ref: str,
    source_type: str = "community",
    client: VkClient | None = None,
    export_dir: str | None = None,
) -> Source:
    """Kaynak tipine göre uygun oluşturucu fonksiyona yönlendirir."""
    if source_type == "user":
        return create_user_source(db, input_ref=input_ref, client=client, export_dir=export_dir)
    return create_community_source(db, input_ref=input_ref, client=client, export_dir=export_dir)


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


def upsert_user_followers(
    db: Session,
    source_id: int,
    followers_data: list[dict],
    total_reported: int | None = None,
    fetched_in_run: int | None = None,
    mark_missing_as_unfollowed: bool = True,
    export_dir: str | None = None
) -> dict:
    """Takipçileri (source_id, vk_user_id) üzerinden ekler/günceller ve düşenleri unfollowed_at ile işaretler."""

    if not db.query(Source.id).filter(Source.id == source_id).first():
        db.rollback()
        return {
            "accessible": False,
            "total": None,
            "stored_total": 0,
            "fetched_in_run": 0,
            "sample": [],
            "error": "Kaynak silindiği için takipçi kaydı iptal edildi.",
        }
    
    site = settings.vk_api_origin
    now = utcnow()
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


    if not db.query(Source.id).filter(Source.id == source_id).first():
        db.rollback()
        return {
            "accessible": False,
            "total": None,
            "stored_total": 0,
            "fetched_in_run": 0,
            "sample": [],
            "error": "İşlem sırasında kaynak silindi",
        }

    db.flush()
    all_stored = db.query(UserFollower).filter(UserFollower.source_id == source_id).all()

    if export_dir and fetched_map:
        src_obj = db.query(Source).filter(Source.id == source_id).first()
        if src_obj:
            batch_rows = [r for r in all_stored if r.vk_user_id in fetched_map]
            append_followers_jsonl(export_dir, src_obj, batch_rows)
            
    sample_list = [
        {
            "id": r.vk_user_id,
            "name": r.full_name,
            "photo": r.photo_url,
            "url": r.profile_url,
            "is_following": r.is_following,
            "unfollowed_at": r.unfollowed_at.isoformat() if r.unfollowed_at else None,
        }
        for r in all_stored[:50]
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


def sync_user_profile(
    db: Session,
    source_id: int,
    vk_client: VkClient | None = None,
    max_pages: int = 10,
    page_size: int = 200,
    stop_event: threading.Event | None = None,
    export_dir: str | None = None
) -> Source:
    """Kullanıcı profilini, ekstra alanlarını ve takipçilerini tek seferde günceller."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")
    if source.source_type != "user":
        raise ValueError("Profil ve takipçi senkronizasyonu yalnızca kullanıcı kaynakları içindir.")

    client = vk_client or VkClient()
    active_event = stop_event or threading.Event()
    source_owner_id = source.vk_owner_id

    fresh = {}

    for event in resolve_user(client, str(source_owner_id)):
        fresh = event["data"]

    if not _source_exists(db, source_id):
        db.rollback()
        raise LookupError("Kaynak işlem sırasında silindi.")

    all_followers: list[dict] = []
    total_reported: int | None = None
    offset = 0

    for _ in range(max_pages):
        if active_event.is_set():
            break

        f_total, batch = fetch_user_followers_page(
            client, source_owner_id, offset=offset, count=page_size
        )
        if total_reported is None and f_total is not None:
            total_reported = f_total
        if not batch:
            break

        all_followers.extend(batch)

        if len(batch) < page_size:
            break
        offset += len(batch)

    followers_summary = upsert_user_followers(
        db,
        source.id,
        all_followers,
        total_reported=total_reported,
        fetched_in_run=len(all_followers),
        mark_missing_as_unfollowed=not active_event.is_set(),
    )

    updated = _update_source_profile_data(
        db,
        source.id,
        payload=fresh,
        followers_summary=followers_summary,
    )
    if not updated:
        raise LookupError("Kaynak işlem sırasında silindi.")

    if export_dir:
            append_source_jsonl(export_dir, updated)
    return updated


def search_vk_communities(query: str, limit: int = 8) -> list[dict]:
    """VK üzerinden canlı topluluk araması yapar."""
    client = VkClient(request_delay=0.0, max_retries=1)
    return search_communities(client, query.strip(), count=limit)