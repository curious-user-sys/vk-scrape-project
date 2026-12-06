# app/services/sources.py
import threading

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.exceptions.exceptions import DuplicateSourceError, VkScraperError
from app.models.vk import Source, UserFollower
from app.scraper.community import resolve_community, search_communities
from app.scraper.user import (
    fetch_user_followers_page,
    iter_resolve_user,
    resolve_user,
)
from app.scraper.vk_client import VkClient
from app.services.common import source_exists as _source_exists
from app.services.followers import list_users_followers, upsert_user_followers


def _save_new_source(db: Session, *, input_ref: str, info: dict) -> Source:
    existing = db.query(Source).filter(Source.vk_owner_id == info["vk_owner_id"]).first()
    if existing:
        raise DuplicateSourceError("Bu VK kaynağı zaten kayıtlı.")

    source = Source(input_ref=input_ref.strip(), **info)
    db.add(source)
    db.commit()
    db.refresh(source)
    return source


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
) -> Source:
    """Topluluk kaynağını çözümler ve veritabanına kaydeder."""
    vk_client = client or VkClient()
    info = resolve_community(vk_client, input_ref)
    info["source_type"] = "community"
    return _save_new_source(db, input_ref=input_ref, info=info)


def create_user_source(
    db: Session,
    *,
    input_ref: str,
    client: VkClient | None = None,
) -> Source:
    """Kullanıcı kaynağını çözümler ve veritabanına kaydeder."""
    vk_client = client or VkClient()
    info = resolve_user(vk_client, input_ref)
    info["source_type"] = "user"
    return _save_new_source(db, input_ref=input_ref, info=info)


def create_source(
    db: Session,
    *,
    input_ref: str,
    source_type: str = "community",
    client: VkClient | None = None,
) -> Source:
    """Kaynak tipine göre uygun oluşturucu fonksiyona yönlendirir."""
    if source_type == "user":
        return create_user_source(db, input_ref=input_ref, client=client)
    return create_community_source(db, input_ref=input_ref, client=client)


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


def _stream_initial_followers(
    db: Session,
    vk_client: VkClient,
    source_id: int,
    max_follower_pages: int,
    follower_page_size: int,
):
    """Kaynak oluşturma akışında takipçileri sayfalı çekip her sayfada güncel Source kaydını yield eder."""
    offset = 0
    total_reported: int | None = None
    fetched_count = 0

    for _ in range(max_follower_pages):
        current = db.query(Source).filter(Source.id == source_id).first()
        if not current:
            return

        try:
            f_total, batch = fetch_user_followers_page(
                vk_client, current.vk_owner_id, offset=offset, count=follower_page_size
            )
        except VkScraperError as exc:
            updated = _update_source_profile_data(
                db,
                current.id,
                followers_summary={
                    "accessible": False,
                    "total": total_reported,
                    "stored_total": db.query(UserFollower).filter(UserFollower.source_id == current.id).count(),
                    "fetched_in_run": fetched_count,
                    "error": str(exc),
                },
            )
            if updated:
                yield {"stage": "followers", "data": updated}
            break

        if total_reported is None and f_total is not None:
            total_reported = f_total

        if not batch:
            break

        fetched_count += len(batch)
        # Yeni kaynak oluşturulduğu için önceki sayfaları unfollow işaretlemiyoruz
        followers_summary = upsert_user_followers(
            db,
            current.id,
            batch,
            total_reported=total_reported,
            fetched_in_run=fetched_count,
            mark_missing_as_unfollowed=False,
        )

        updated = _update_source_profile_data(db, current.id, followers_summary=followers_summary)
        if not updated:
            return
        yield {"stage": "followers", "data": updated}

        if len(batch) < follower_page_size:
            break
        offset += len(batch)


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
    - 'card'      : kart anında DB'ye yazılır ve ekrana düşer
    - 'profile'   : profil detay alanları güncellenir
    - 'extras'    : takipçiler hariç foto/video/abonelikler güncellenir
    - 'followers' : extras'tan sonra takipçiler sayfalı çekilip UserFollower tablosuna yazılır
    Topluluk kaynağı için tek aşamada 'complete' üretir.
    """
    vk_client = client or VkClient()
    cleaned_ref = input_ref.strip()

    if source_type != "user":
        source = create_community_source(db, input_ref=cleaned_ref, client=vk_client)
        yield {"stage": "complete", "data": source}
        return

    source: Source | None = None

    for event in iter_resolve_user(vk_client, cleaned_ref):
        stage = event.get("stage")
        payload = event.get("data") or {}

        if stage == "card":
            source = _save_new_source(db, input_ref=cleaned_ref, info=payload)
            yield {"stage": "card", "data": source}
            continue

        if source is None:
            continue

        updated = _update_source_profile_data(db, source.id, payload=payload)
        if not updated:
            return
        source = updated
        yield {"stage": stage, "data": source}

    if source is None:
        return

    yield from _stream_initial_followers(
        db, vk_client, source.id, max_follower_pages, follower_page_size
    )


def _fetch_all_followers(
    client: VkClient,
    source_owner_id: int,
    max_pages: int,
    page_size: int,
    active_event: threading.Event,
) -> tuple[list[dict], int | None]:
    """Kullanıcının takipçilerini durdurma sinyaline uyarak sayfalı olarak toplar."""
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

    return all_followers, total_reported


def sync_user_profile(
    db: Session,
    source_id: int,
    vk_client: VkClient | None = None,
    max_pages: int = 10,
    page_size: int = 200,
    stop_event: threading.Event | None = None,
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

    fresh = resolve_user(client, str(source_owner_id))

    if not _source_exists(db, source_id):
        db.rollback()
        raise LookupError("Kaynak işlem sırasında silindi.")

    all_followers, total_reported = _fetch_all_followers(
        client, source_owner_id, max_pages, page_size, active_event
    )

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
    return updated


def search_vk_communities(query: str, limit: int = 8) -> list[dict]:
    """VK üzerinden canlı topluluk araması yapar."""
    client = VkClient(request_delay=0.0, max_retries=1)
    return search_communities(client, query.strip(), count=limit)
