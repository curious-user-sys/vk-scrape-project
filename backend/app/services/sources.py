# app/services/sources.py
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from sqlalchemy import delete as sa_delete, desc
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.config import settings
from app.exceptions.exceptions import DuplicateSourceError, VkScraperError
from app.models.vk import Source
from app.scraper.community import resolve_community, search_communities
from app.scraper.user import fetch_user_followers_page, resolve_user
from app.scraper.vk_client import VkClient
from app.services.jsonl_exporter import append_followers_jsonl, append_source_jsonl, clear_source_followers_jsonl, make_run_export_dir
from app.scraper.community import (
    fetch_community_media,
    fetch_community_members_page,
    resolve_community,
    search_communities,
)

_deleted_sources_lock = threading.Lock()
_deleted_source_ids: set[int] = set()
_source_stop_events: dict[int, set[threading.Event]] = {}


def mark_source_deleted(source_id: int) -> None:
    """Silinen kaynak için çalışan tüm worker ve senkronizasyon döngülerine dur sinyali gönderir."""
    with _deleted_sources_lock:
        _deleted_source_ids.add(source_id)
        events = list(_source_stop_events.get(source_id, ()))
    for ev in events:
        ev.set()


def is_source_deleted_signal(source_id: int) -> bool:
    with _deleted_sources_lock:
        return source_id in _deleted_source_ids


_user_sync_guard_lock = threading.Lock()
_running_user_sync_ids: set[int] = set()


def _try_enter_user_sync(source_id: int) -> bool:
    with _user_sync_guard_lock:
        if source_id in _running_user_sync_ids:
            return False
        _running_user_sync_ids.add(source_id)
        return True


def _leave_user_sync(source_id: int) -> None:
    with _user_sync_guard_lock:
        _running_user_sync_ids.discard(source_id)

def _source_exists(db: Session, source_id: int) -> bool:
    if is_source_deleted_signal(source_id):
        return False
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


def _sync_all_followers_unbounded(
    db: Session,
    source_id: int,
    vk_owner_id: int,
    client: VkClient,
    *,
    page_size: int = 1000,
    parallel_pages: int = 20,
    stop_event: threading.Event | None = None,
    export_dir: str | None = None,
) -> dict:
    """
    Tüm takipçileri `parallel_pages` bloklar halinde paralel çeker ve veritabanına
    yazmadan doğrudan followers.jsonl dosyasına aktarır.
    """
    seen_ids: set[int] = set()
    sample_list: list[dict] = []
    total_reported: int | None = None
    offset = 0
    last_error: str | None = None

    src_obj = db.query(Source).filter(Source.id == source_id).first()
    if not src_obj:
        return {
            "accessible": False,
            "total": None,
            "stored_total": 0,
            "fetched_in_run": 0,
            "sample": [],
            "error": "Kaynak bulunamadı.",
        }

    # Yeni tarama başlarken bu kaynağın eski takipçi satırlarını temizle (üst üste birikmesin)
    is_community = src_obj.source_type == "community"

    if export_dir:
        clear_source_followers_jsonl(
            export_dir,
            source_id,
            filename="community_members.jsonl" if is_community else "followers.jsonl",
        )

    while True:
        if is_source_deleted_signal(source_id) or (stop_event is not None and stop_event.is_set()):
            break
        if not _source_exists(db, source_id):
            break

        offsets = [offset + i * page_size for i in range(parallel_pages)]
        if total_reported is not None:
            offsets = [o for o in offsets if o < int(total_reported)]
        if not offsets:
            break

        page_results: dict[int, tuple[int | None, list[dict]]] = {}
        page_errors: dict[int, str] = {}

        def _pull_page(off: int) -> tuple[int, int | None, list[dict] | None, str | None]:
            if is_source_deleted_signal(source_id) or (stop_event is not None and stop_event.is_set()):
                return off, None, [], None
            try:
                if is_community:
                    cnt, rows = fetch_community_members_page(client, abs(vk_owner_id), offset=off, count=page_size)
                else:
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

        if is_source_deleted_signal(source_id) or (stop_event is not None and stop_event.is_set()):
            break

        chunk_to_write: list[dict] = []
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
                stop_loop = True
                break

            for r in rows:
                uid = r.get("vk_user_id")
                if uid is not None:
                    uid_int = int(uid)
                    if uid_int not in seen_ids:
                        seen_ids.add(uid_int)
                        chunk_to_write.append(r)
                        if len(sample_list) < 50:
                            sample_list.append(
                                {
                                    "id": uid_int,
                                    "name": r.get("full_name") or f"id{uid_int}",
                                    "screen_name": r.get("screen_name"),
                                    "photo": r.get("photo_url"),
                                    "url": r.get("profile_url"),
                                    "is_following": True,
                                }
                            )

        if not chunk_to_write:
            # Dönen sayfalarda hiç yeni benzersiz takipçi kalmadıysa tekrarlı çekimi durdur
            break

        if not _source_exists(db, source_id):
            break

        if export_dir:
            append_followers_jsonl(export_dir, src_obj, chunk_to_write)

        try:
            src_progress = db.query(Source).filter(Source.id == source_id).first()
            if src_progress:
                p_dict = dict(src_progress.profile_data or {})
                ex_dict = dict(p_dict.get("extras") or {})
                f_dict = dict(ex_dict.get("followers") or {})
                f_dict["accessible"] = True
                f_dict["total"] = total_reported or len(seen_ids)
                f_dict["fetched_in_run"] = len(seen_ids)
                f_dict["stored_total"] = len(seen_ids)
                f_dict["sample"] = sample_list
                ex_dict["followers"] = f_dict
                p_dict["extras"] = ex_dict
                src_progress.profile_data = p_dict
                if not _source_exists(db, source_id):
                    db.rollback()
                    stop_loop = True
                    break
                db.commit()
        except StaleDataError:
            db.rollback()
            stop_loop = True
            break

        if stop_loop:
            break

        if total_reported is not None and len(seen_ids) >= int(total_reported):
            break

        offset += len(offsets) * page_size
        if total_reported is not None and offset >= int(total_reported):
            break

    return {
        "accessible": last_error is None or len(seen_ids) > 0,
        "total": total_reported if total_reported is not None else len(seen_ids),
        "stored_total": len(seen_ids),
        "fetched_in_run": len(seen_ids),
        "sample": sample_list,
        "error": last_error,
    }

def _update_source_profile_data(
    db: Session,
    source_id: int,
    *,
    payload: dict | None = None,
    followers_summary: dict | None = None,
) -> Source | None:
    if not _source_exists(db, source_id):
        db.rollback()
        return None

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

    if not _source_exists(db, source_id):
        db.rollback()
        return None

    try:
        db.commit()
        db.refresh(current)
    except StaleDataError:
        db.rollback()
        return None

    return current


def run_source_sync(
    db: Session,
    source_id: int,
    *,
    follower_page_size: int = 200,
    run_export_dir: str | None = None,
) -> Source | None:
    run_export_dir = str(make_run_export_dir(run_export_dir or settings.default_export_dir, prefix=f"sync_{source_id}"))
    """Kişi veya topluluk profili, medya ve takipçi/üyeleri arka planda çekip JSONL'e yazar."""
    if not _source_exists(db, source_id):
        return None
    if not _try_enter_user_sync(source_id):
        return db.query(Source).filter(Source.id == source_id).first()

    try:
        source = db.query(Source).filter(Source.id == source_id).first()
        if not source:
            return None

        source.sync_status = "processing"
        source.sync_error = None
        try:
            db.commit()
        except StaleDataError:
            db.rollback()
            return None

        vk_client = VkClient(request_delay=0.0)

        if source.source_type == "community":
            gid = abs(int(source.vk_owner_id))
            fresh = resolve_community(vk_client, str(gid))
            if is_source_deleted_signal(source_id) or not _source_exists(db, source_id):
                db.rollback()
                return None

            extras = fetch_community_media(vk_client, gid)
            p_data = dict(fresh.get("profile_data") or {})
            p_data["extras"] = extras
            fresh["profile_data"] = p_data

            updated = _update_source_profile_data(db, source_id, payload=fresh)
            if not updated:
                return None

            followers_summary = _sync_all_followers_unbounded(
                db,
                source_id,
                int(updated.vk_owner_id),
                vk_client,
                page_size=follower_page_size,
                parallel_pages=settings.follower_parallel_pages,
                export_dir=run_export_dir,
            )
            if is_source_deleted_signal(source_id) or not _source_exists(db, source_id):
                db.rollback()
                return None

            _update_source_profile_data(db, source_id, followers_summary=followers_summary)
        else:
            ref_or_id = str(source.vk_owner_id)
            for event in resolve_user(vk_client, ref_or_id):
                if is_source_deleted_signal(source_id):
                    db.rollback()
                    return None
                if event.get("stage") == "card":
                    continue
                if not _source_exists(db, source_id):
                    db.rollback()
                    return None
                updated = _update_source_profile_data(db, source_id, payload=event.get("data") or {})
                if not updated:
                    return None

            if is_source_deleted_signal(source_id) or not _source_exists(db, source_id):
                db.rollback()
                return None

            current = db.query(Source).filter(Source.id == source_id).first()
            if not current:
                return None

            followers_summary = _sync_all_followers_unbounded(
                db,
                source_id,
                int(current.vk_owner_id),
                vk_client,
                page_size=follower_page_size,
                parallel_pages=settings.follower_parallel_pages,
                export_dir=run_export_dir,
            )
            if is_source_deleted_signal(source_id) or not _source_exists(db, source_id):
                db.rollback()
                return None

            _update_source_profile_data(db, source_id, followers_summary=followers_summary)

        if not _source_exists(db, source_id):
            db.rollback()
            return None

        final_src = db.query(Source).filter(Source.id == source_id).first()
        if not final_src:
            return None
        final_src.sync_status = "ready"
        final_src.sync_error = None
        db.commit()
        db.refresh(final_src)
        if run_export_dir and _source_exists(db, source_id):
            append_source_jsonl(run_export_dir, final_src)
        return final_src

    except StaleDataError:
        db.rollback()
        return None
    except Exception as exc:
        db.rollback()
        if not _source_exists(db, source_id):
            return None
        failed_src = db.query(Source).filter(Source.id == source_id).first()
        if failed_src:
            try:
                failed_src.sync_status = "failed"
                failed_src.sync_error = str(exc)
                db.commit()
            except StaleDataError:
                db.rollback()
        if is_source_deleted_signal(source_id):
            return None
        raise
    finally:
        _leave_user_sync(source_id)


# Geriye dönük uyumluluk takma adı
run_user_source_sync = run_source_sync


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
    """Kaynağı durdurur ve veritabanından siler."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")

    mark_source_deleted(source_id)
    db.expire_all()
    time.sleep(0.15)

    db.execute(sa_delete(Source).where(Source.id == source_id))
    db.commit()


def list_users_followers(
    db: Session,
    source_id: int,
    *,
    q: str | None = None,
    only_unfollowed: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    """Profil verisindeki örnek takipçi listesini arama ve sayfalama ile döner."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source or only_unfollowed:
        return {"total": 0, "page": page, "page_size": page_size, "total_pages": 1, "items": []}

    profile = source.profile_data or {}
    extras = profile.get("extras") or {}
    followers_info = extras.get("followers") or {}
    raw_items = list(followers_info.get("sample") or [])

    if q and q.strip():
        term = q.strip().lower()
        raw_items = [
            item
            for item in raw_items
            if term in str(item.get("name", "")).lower()
            or term in str(item.get("screen_name", "")).lower()
            or term in str(item.get("url", "")).lower()
        ]

    total = len(raw_items)
    start = (page - 1) * page_size
    sliced = raw_items[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "items": [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "screen_name": item.get("screen_name"),
                "photo": item.get("photo"),
                "url": item.get("url"),
                "is_following": True,
                "is_unfollowed": False,
                "status": "following",
                "status_label": "Takipçi",
            }
            for item in sliced
        ],
    }


def sync_user_profile(
    db: Session,
    source_id: int,
    vk_client: VkClient | None = None,
    page_size: int = 1000,
    stop_event: threading.Event | None = None,
    run_export_dir: str | None = None,
) -> Source:
    """Kişi veya topluluk profilini, medyasını ve tüm takipçi/üyelerini çekip JSONL'e yazar."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")

    if not _try_enter_user_sync(source_id):
        return source

    try:
        client = vk_client or VkClient(request_delay=0.0)
        active_event = stop_event or threading.Event()
        source_owner_id = source.vk_owner_id

        if source.source_type == "community":
            gid = abs(int(source_owner_id))
            fresh = resolve_community(client, str(gid))
            p_data = dict(fresh.get("profile_data") or {})
            p_data["extras"] = fetch_community_media(client, gid)
            fresh["profile_data"] = p_data
        else:
            fresh = {}
            for event in resolve_user(client, str(source_owner_id)):
                fresh = event["data"]

        if not _source_exists(db, source_id):
            db.rollback()
            raise LookupError("Kaynak işlem sırasında silindi.")

        updated = _update_source_profile_data(db, source.id, payload=fresh)
        if updated is None or not _source_exists(db, source_id):
            db.rollback()
            raise LookupError("Kaynak senkronizasyon sırasında silindi.")

        if not active_event.is_set():
            followers_summary = _sync_all_followers_unbounded(
                db,
                source_id,
                int(source.vk_owner_id),
                client,
                page_size=page_size,
                parallel_pages=settings.follower_parallel_pages,
                stop_event=stop_event,
                export_dir=run_export_dir,
            )
            _update_source_profile_data(
                db,
                source_id,
                followers_summary=followers_summary,
            )
            updated = db.get(Source, source_id)
            if updated is None:
                raise LookupError("Kaynak işlem sırasında silindi.")

        if run_export_dir:
            append_source_jsonl(run_export_dir, updated)
        return updated
    finally:
        _leave_user_sync(source_id)

        
def search_vk_communities(query: str, limit: int = 8) -> list[dict]:
    """VK üzerinden canlı topluluk araması yapar."""
    client = VkClient(request_delay=0.0, max_retries=1)
    return search_communities(client, query.strip(), count=limit)