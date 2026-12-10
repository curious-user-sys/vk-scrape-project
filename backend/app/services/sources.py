# app/services/sources.py
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.bulk import bulk_upsert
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


def _save_new_source(
    db: Session,
    *,
    input_ref: str,
    info: dict,
    export_dir: str | None = None,
) -> Source:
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
    export_dir: str | None = None,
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


def _upsert_follower_chunk(
    db: Session,
    source_id: int,
    chunk_items: list[dict],
    export_dir: str | None = None,
) -> int:
    """Takipçi bloğunu ORM yükü olmadan PostgreSQL ON CONFLICT ile toplu yazar."""
    if not chunk_items:
        return 0

    site = settings.vk_api_origin
    now = utcnow()
    fetched_map: dict[int, dict] = {}

    for item in chunk_items:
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
            "source_id": source_id,
            "vk_user_id": vk_uid,
            "full_name": full_name,
            "screen_name": screen_name,
            "photo_url": photo_url,
            "profile_url": profile_url,
            "is_following": True,
            "first_seen_at": now,
            "last_seen_at": now,
            "unfollowed_at": None,
        }

    if not fetched_map:
        return 0

    bulk_upsert(
        db,
        UserFollower,
        list(fetched_map.values()),
        conflict_cols=["source_id", "vk_user_id"],
        update_cols=["full_name", "screen_name", "photo_url", "profile_url",
                     "last_seen_at", "is_following", "unfollowed_at"],
    )
    db.commit()
    # Core INSERT nesne yüklemez; eskiden burada çağrılan expunge_all() çağıranın
    # nesnelerini de session'dan koparıyordu (DetachedInstanceError).

    if export_dir:
        src_obj = db.query(Source).filter(Source.id == source_id).first()
        if src_obj:
            saved_rows = (
                db.query(UserFollower)
                .filter(
                    UserFollower.source_id == source_id,
                    UserFollower.vk_user_id.in_(list(fetched_map.keys())),
                )
                .all()
            )
            append_followers_jsonl(export_dir, src_obj, saved_rows)
            for row in saved_rows:  # yalnızca bu blokta yüklenen satırları bellekten bırak
                db.expunge(row)

    return len(fetched_map)


def _mark_unfollowed(db: Session, source_id: int, seen_ids: set[int]) -> int:
    """Bu turda görülmeyen aktif takipçileri silmeden 'takipten çıktı' olarak işaretler."""
    now = utcnow()
    to_unfollow = [
        row_id
        for row_id, vk_uid in (
            db.query(UserFollower.id, UserFollower.vk_user_id)
            .filter(UserFollower.source_id == source_id, UserFollower.is_following.is_(True))
            .yield_per(5000)
        )
        if vk_uid not in seen_ids
    ]
    for i in range(0, len(to_unfollow), 2000):
        db.query(UserFollower).filter(UserFollower.id.in_(to_unfollow[i : i + 2000])).update(
            {"is_following": False, "unfollowed_at": now}, synchronize_session=False
        )
    if to_unfollow:
        db.commit()
    return len(to_unfollow)


def _build_followers_summary(
    db: Session,
    source_id: int,
    *,
    total_reported: int | None,
    fetched_in_run: int,
    error: str | None = None,
) -> dict:
    stored_total = db.query(UserFollower).filter(UserFollower.source_id == source_id).count()
    sample_rows = (
        db.query(UserFollower)
        .filter(UserFollower.source_id == source_id)
        .order_by(UserFollower.is_following.desc(), UserFollower.last_seen_at.desc())
        .limit(50)
        .all()
    )
    sample_list = [
        {
            "id": r.vk_user_id,
            "name": r.full_name,
            "photo": r.photo_url,
            "url": r.profile_url,
            "is_following": r.is_following,
            "unfollowed_at": r.unfollowed_at.isoformat() if r.unfollowed_at else None,
        }
        for r in sample_rows
    ]
    return {
        "accessible": error is None or stored_total > 0,
        "total": total_reported if total_reported is not None else stored_total,
        "stored_total": stored_total,
        "fetched_in_run": fetched_in_run,
        "sample": sample_list,
        "error": error,
    }


def _sync_all_followers_unbounded(
    db: Session,
    source_id: int,
    vk_owner_id: int,
    client: VkClient,
    *,
    page_size: int = 1000,
    parallel_pages: int = 10,
    stop_event: threading.Event | None = None,
    export_dir: str | None = None,
) -> dict:
    """
    Üst limit olmadan tüm takipçileri `parallel_pages` (varsayılan 10 x 1000 = 10.000)
    bloklar halinde paralel çeker ve her blokta DB'ye yazar.
    """
    seen_ids: set[int] = set()
    total_reported: int | None = None
    offset = 0
    completed_cleanly = False
    last_error: str | None = None

    while True:
        if stop_event is not None and stop_event.is_set():
            break
        if not _source_exists(db, source_id):
            break

        offsets = [offset + i * page_size for i in range(parallel_pages)]
        if total_reported is not None:
            offsets = [o for o in offsets if o < int(total_reported)]
        if not offsets:
            completed_cleanly = True
            break

        page_results: dict[int, tuple[int | None, list[dict]]] = {}
        page_errors: dict[int, str] = {}

        def _pull_page(off: int) -> tuple[int, int | None, list[dict] | None, str | None]:
            try:
                cnt, rows = fetch_user_followers_page(client, vk_owner_id, offset=off, count=page_size)
                return off, cnt, rows, None
            except VkScraperError as exc:
                return off, None, None, str(exc)

        workers = max(1, min(parallel_pages, len(offsets)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_pull_page, off) for off in offsets]
            for fut in as_completed(futures):
                off, cnt, rows, err = fut.result()
                if err is not None:
                    page_errors[off] = err
                else:
                    page_results[off] = (cnt, rows or [])

        chunk_to_save: list[dict] = []
        stop_loop = False

        for off in sorted(offsets):
            if off in page_errors:
                last_error = page_errors[off]
                stop_loop = True
                break

            cnt, rows = page_results.get(off, (None, []))
            if total_reported is None and cnt is not None:
                total_reported = int(cnt)

            if not rows:
                completed_cleanly = True
                stop_loop = True
                break

            for r in rows:
                uid = r.get("vk_user_id")
                if uid is not None:
                    uid_int = int(uid)
                    if uid_int not in seen_ids:
                        seen_ids.add(uid_int)
                        chunk_to_save.append(r)

        if chunk_to_save:
            _upsert_follower_chunk(db, source_id, chunk_to_save, export_dir=export_dir)
            src_progress = db.query(Source).filter(Source.id == source_id).first()
            if src_progress:
                p_dict = dict(src_progress.profile_data or {})
                ex_dict = dict(p_dict.get("extras") or {})
                f_dict = dict(ex_dict.get("followers") or {})
                f_dict["accessible"] = True
                f_dict["total"] = total_reported or len(seen_ids)
                f_dict["fetched_in_run"] = len(seen_ids)
                f_dict["stored_total"] = max(int(f_dict.get("stored_total") or 0), len(seen_ids))
                ex_dict["followers"] = f_dict
                p_dict["extras"] = ex_dict
                src_progress.profile_data = p_dict
                db.commit()

        if stop_loop:
            break

        offset += len(offsets) * page_size
        if total_reported is not None and offset >= int(total_reported):
            completed_cleanly = True
            break

    # Yalnızca tarama hatasız ve kesintisiz tamamlandıysa takibi bırakanları işaretle
    # Yalnızca tarama hatasız ve eksiksiz bittiyse işaretle; yarım taramada
    # çekilemeyen takipçiler yanlışlıkla "takipten çıktı" sayılmasın.
    if completed_cleanly and not last_error and seen_ids and _source_exists(db, source_id):
        _mark_unfollowed(db, source_id, seen_ids)

    return _build_followers_summary(
        db,
        source_id,
        total_reported=total_reported,
        fetched_in_run=len(seen_ids),
        error=last_error,
    )


def run_user_source_sync(
    db: Session,
    source_id: int,
    *,
    follower_page_size: int = 1000,
    export_dir: str | None = None,
) -> Source | None:
    """Kullanıcı profili, extras ve tüm takipçileri limit koymadan arka planda doldurur."""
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

    vk_client = VkClient(request_delay=0.0)
    ref_or_id = str(source.vk_owner_id)

    try:
        for event in resolve_user(vk_client, ref_or_id):
            if event.get("stage") == "card":
                continue
            if not _source_exists(db, source_id):
                db.rollback()
                return None
            updated = _update_source_profile_data(db, source_id, payload=event.get("data") or {})
            if not updated:
                return None

        current = db.query(Source).filter(Source.id == source_id).first()
        if not current:
            return None

        followers_summary = _sync_all_followers_unbounded(
            db,
            source_id,
            current.vk_owner_id,
            vk_client,
            page_size=follower_page_size,
            parallel_pages=settings.follower_parallel_pages,
            export_dir=export_dir,
        )
        _update_source_profile_data(db, source_id, followers_summary=followers_summary)
    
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
    export_dir: str | None = None,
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
    export_dir: str | None = None,
) -> dict:
    """Tek seferlik takipçi listesi güncelleme yardımcısı."""
    if not _source_exists(db, source_id):
        db.rollback()
        return {
            "accessible": False,
            "total": None,
            "stored_total": 0,
            "fetched_in_run": 0,
            "sample": [],
            "error": "Kaynak bulunamadı.",
        }
    saved_cnt = _upsert_follower_chunk(db, source_id, followers_data or [], export_dir=export_dir)
    if mark_missing_as_unfollowed:  # parametre eskiden hiç kullanılmıyordu
        seen = {int(f.get("vk_user_id") or f.get("id")) for f in followers_data or []}
        _mark_unfollowed(db, source_id, seen)
    return _build_followers_summary(
        db,
        source_id,
        total_reported=total_reported,
        fetched_in_run=fetched_in_run if fetched_in_run is not None else saved_cnt,
    )


def list_users_followers(
    db: Session,
    source_id: int,
    *,
    q: str | None = None,
    only_unfollowed: bool = False,
    status: str | None = None,  # "all" | "following" | "unfollowed"
    page: int = 1,
    page_size: int = 25,
) -> dict:
    """Bir kaynağın hem aktif takipçilerini hem takipten çıkanlarını etiketli olarak döner."""
    query = db.query(UserFollower).filter(UserFollower.source_id == source_id)

    effective_status = status or ("unfollowed" if only_unfollowed else "all")
    if effective_status == "unfollowed":
        query = query.filter(UserFollower.is_following.is_(False))
    elif effective_status == "following":
        query = query.filter(UserFollower.is_following.is_(True))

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
                "is_unfollowed": not r.is_following,
                "status": "following" if r.is_following else "unfollowed",
                "status_label": "Takipçi" if r.is_following else "Takipten Çıktı",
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
    page_size: int = 1000,
    stop_event: threading.Event | None = None,
    export_dir: str | None = None,
) -> Source:
    """Kullanıcı profilini, ekstra alanlarını ve tüm takipçilerini (sınırsız) günceller."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")
    if source.source_type != "user":
        raise ValueError("Profil ve takipçi senkronizasyonu yalnızca kullanıcı kaynakları içindir.")

    client = vk_client or VkClient(request_delay=0.0)
    active_event = stop_event or threading.Event()
    source_owner_id = source.vk_owner_id

    fresh = {}
    for event in resolve_user(client, str(source_owner_id)):
        fresh = event["data"]

    if not _source_exists(db, source_id):
        db.rollback()
        raise LookupError("Kaynak işlem sırasında silindi.")

    updated = _update_source_profile_data(db, source.id, payload=fresh)
    if not updated:
        raise LookupError("Kaynak işlem sırasında silindi.")

    if not active_event.is_set():
        followers_summary = _sync_all_followers_unbounded(
            db,
            source_id,
            int(source.vk_owner_id),
            client,
            page_size=1000,
            parallel_pages=20,
            stop_event=stop_event,
            export_dir=export_dir,
        )
        _update_source_profile_data(
            db,
            source_id,
            followers_summary=followers_summary,
        )
        updated = db.get(Source, source_id)
        if updated is None:
            raise LookupError("Kaynak işlem sırasında silindi.")

    if export_dir:
        append_source_jsonl(export_dir, updated)
    return updated


def search_vk_communities(query: str, limit: int = 8) -> list[dict]:
    """VK üzerinden canlı topluluk araması yapar."""
    client = VkClient(request_delay=0.0, max_retries=1)
    return search_communities(client, query.strip(), count=limit)

