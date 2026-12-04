# app/services/collector.py
from datetime import datetime, timezone
import threading

from sqlalchemy import desc
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.db.session import SessionLocal
from app.exceptions.exceptions import VkScraperError
from app.models.vk import Comment, Post, ScrapeRun, Source, UserFollower
from app.scraper.vk_client import VkClient

# Aktif tarama oturumunu thread-safe şekilde takip eden global durum
_active_run_id: int | None = None
_active_stop_event: threading.Event | None = None
_state_lock = threading.Lock()
_bg_stop_event = threading.Event()


# =============================================================================
# 1. Yardımcılar ve Durdurma Sinyali (State & Stop Control)
# =============================================================================

def utcnow() -> datetime:
    """UTC zaman damgası üretir."""
    return datetime.now(timezone.utc)


def _source_exists(db: Session, source_id: int) -> bool:
    """Kaynağın veritabanında hâlâ mevcut olup olmadığını kontrol eder."""
    return db.query(Source.id).filter(Source.id == source_id).first() is not None


def list_scrape_runs(db: Session, limit: int = 20) -> list[ScrapeRun]:
    """Son tarama geçmişini en yeniden eskiye doğru döner."""
    return (
        db.query(ScrapeRun)
        .order_by(desc(ScrapeRun.started_at))
        .limit(limit)
        .all()
    )


def is_collection_running(db: Session) -> bool:
    """Veritabanında şu an 'running' durumunda bir tarama olup olmadığını döner."""
    return db.query(ScrapeRun.id).filter(ScrapeRun.status == "running").first() is not None


def is_stop_requested(stop_event: threading.Event | None = None) -> bool:
    """İlgili event veya aktif global durdurma sinyali set edilmiş mi kontrol eder."""
    if stop_event is not None and stop_event.is_set():
        return True
    with _state_lock:
        return bool(_active_stop_event is not None and _active_stop_event.is_set())


def request_stop_collection(db: Session) -> dict:
    """Çalışan taramaya durdurma sinyali gönderir veya asılı kaydı kapatır."""
    with _state_lock:
        ev = _active_stop_event
        run_id = _active_run_id

    if ev is not None:
        ev.set()
        return {"stopped": True, "run_id": run_id, "message": "Durdurma sinyali gönderildi."}

    stale_run = (
        db.query(ScrapeRun)
        .filter(ScrapeRun.status == "running")
        .order_by(ScrapeRun.id.desc())
        .first()
    )
    if stale_run:
        stale_run.finished_at = utcnow()
        stale_run.status = "partial"
        note = "Kullanıcı tarafından yarıda kesildi."
        stale_run.error_summary = (
            f"{stale_run.error_summary}\n{note}".strip()
            if stale_run.error_summary
            else note
        )
        db.commit()
        return {"stopped": True, "run_id": stale_run.id, "message": "Asılı kalan tarama kaydı kapatıldı."}

    return {"stopped": False, "run_id": None, "message": "Durdurulacak aktif toplama işlemi bulunamadı."}


# =============================================================================
# 2. Veritabanı Kayıt ve Senkronizasyon (Upsert & Sync)
# =============================================================================

def upsert_posts(db: Session, source_id: int, posts_data: list[dict]) -> tuple[int, int]:
    """Gönderileri (source_id, vk_post_id) üzerinden ekler veya günceller."""
    now = utcnow()
    added = 0
    updated = 0

    for item in posts_data:
        vk_post_id = item["vk_post_id"]
        existing = (
            db.query(Post)
            .filter(Post.source_id == source_id, Post.vk_post_id == vk_post_id)
            .first()
        )
        if existing:
            existing.url = item["url"]
            existing.text = item.get("text")
            existing.published_at = item["published_at"]
            existing.likes_count = item.get("likes_count", 0)
            existing.comments_count = item.get("comments_count", 0)
            existing.reposts_count = item.get("reposts_count", 0)
            existing.views_count = item.get("views_count")
            existing.attachments = item.get("attachments")
            existing.last_seen_at = now
            updated += 1
        else:
            db.add(
                Post(
                    source_id=source_id,
                    vk_post_id=vk_post_id,
                    url=item["url"],
                    text=item.get("text"),
                    published_at=item["published_at"],
                    likes_count=item.get("likes_count", 0),
                    comments_count=item.get("comments_count", 0),
                    reposts_count=item.get("reposts_count", 0),
                    views_count=item.get("views_count"),
                    attachments=item.get("attachments"),
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            added += 1

    return added, updated


def upsert_comments(
    db: Session, post_id: int, comments_data: list[dict]
) -> tuple[int, int]:
    """Yorum ve alt yorumları (post_id, vk_comment_id) üzerinden ekler veya günceller."""
    now = utcnow()
    added = 0
    updated = 0

    for item in comments_data:
        vk_comment_id = item["vk_comment_id"]
        existing = (
            db.query(Comment)
            .filter(Comment.post_id == post_id, Comment.vk_comment_id == vk_comment_id)
            .first()
        )
        if existing:
            existing.parent_vk_comment_id = item.get("parent_vk_comment_id")
            existing.reply_to_vk_comment_id = item.get("reply_to_vk_comment_id")
            existing.reply_to_vk_user_id = item.get("reply_to_vk_user_id")
            existing.from_id = item.get("from_id")
            existing.author_name = item.get("author_name")
            existing.text = item.get("text")
            existing.published_at = item["published_at"]
            existing.likes_count = item.get("likes_count", 0)
            existing.attachments = item.get("attachments")
            existing.thread_count = item.get("thread_count", 0)
            existing.last_seen_at = now
            updated += 1
        else:
            db.add(
                Comment(
                    post_id=post_id,
                    vk_comment_id=vk_comment_id,
                    parent_vk_comment_id=item.get("parent_vk_comment_id"),
                    reply_to_vk_comment_id=item.get("reply_to_vk_comment_id"),
                    reply_to_vk_user_id=item.get("reply_to_vk_user_id"),
                    from_id=item.get("from_id"),
                    author_name=item.get("author_name"),
                    text=item.get("text"),
                    published_at=item["published_at"],
                    likes_count=item.get("likes_count", 0),
                    attachments=item.get("attachments"),
                    thread_count=item.get("thread_count", 0),
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            added += 1

    return added, updated


def sync_post_comments(
    db: Session,
    post_id: int,
    page: int = 1,
    page_size: int = 10,
) -> dict:
    """Gönderi yorumlarını VK'dan çeker, DB'ye kaydeder ve sayfalanmış sonucu döner."""
    post = (
        db.query(Post)
        .options(joinedload(Post.source))
        .filter(Post.id == post_id)
        .first()
    )
    if not post or not post.source:
        raise LookupError("Gönderi bulunamadı.")

    offset = (page - 1) * page_size
    client = VkClient(request_delay=0.0, max_retries=2)
    fetched = client.fetch_post_comments(
        owner_id=post.source.vk_owner_id,
        post_id=post.vk_post_id,
        offset=offset,
        count=page_size,
        thread_items_count=page_size,
    )

    added, updated = upsert_comments(db, post.id, fetched["flat_comments"])
    db.commit()

    current_level = fetched["current_level_count"]
    total_count = fetched["total_count"]
    has_more = current_level > 0 and (offset + current_level) < total_count

    return {
        "post_id": post.id,
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "has_more": has_more,
        "added_count": added,
        "updated_count": updated,
        "items": fetched["comments"],
    }


def sync_user_followers(
    db: Session,
    source: Source,
    vk_client: VkClient | None = None,
    max_pages: int = 10,
    page_size: int = 200,
    stop_event: threading.Event | None = None,
) -> dict:
    """Takipçileri sayfalı çeker, DB'ye yazar ve listeden düşenleri unfollowed_at ile işaretler."""
    client = vk_client or VkClient()
    now = utcnow()
    fetched_map: dict[int, dict] = {}
    total_reported: int | None = None
    offset = 0

    for _ in range(max_pages):
        if stop_event is not None and stop_event.is_set():
            break

        total_reported, batch = client.fetch_all_followers_page(
            source.vk_owner_id, offset=offset, count=page_size
        )
        if not batch:
            break
        for row in batch:
            fetched_map[row["vk_user_id"]] = row
        if len(batch) < page_size:
            break
        offset += len(batch)

    existing_rows = (
        db.query(UserFollower)
        .filter(UserFollower.source_id == source.id)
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
                    source_id=source.id,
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

    if fetched_map:
        for existing in existing_rows:
            if existing.vk_user_id not in fetched_map and existing.is_following:
                existing.is_following = False
                existing.unfollowed_at = now

    db.commit()
    all_stored = db.query(UserFollower).filter(UserFollower.source_id == source.id).all()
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
        "fetched_in_run": len(fetched_map),
        "sample": sample_list,
    }


def sync_user_profile(
    db: Session,
    source_id: int,
    vk_client: VkClient | None = None,
) -> Source:
    """Kullanıcı kaynağının profilini ve ekstra alanlarını (takipçi hariç) günceller."""
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise LookupError("Kaynak bulunamadı.")
    if source.source_type != "user":
        raise ValueError("Profil senkronizasyonu yalnızca kullanıcı kaynakları içindir.")

    client = vk_client or VkClient()
    source_owner_id = source.vk_owner_id

    fresh = client.resolve_user(str(source_owner_id))
    extras = client.fetch_user_extras(source_owner_id)

    try:
        extras["subscriptions"] = client.fetch_user_subscriptions_groups(source_owner_id)
    except VkScraperError as exc:
        extras["subscriptions"] = {
            "accessible": False,
            "groups_total": None,
            "groups_items": [],
            "groups_sample": [],
            "error": str(exc),
        }

    if not _source_exists(db, source_id):
        db.rollback()
        raise LookupError("Kaynak işlem sırasında silindi.")

    existing_profile = dict(source.profile_data or {})
    merged_profile = dict(fresh["profile_data"] or {})
    if "followers" in existing_profile:
        extras["followers"] = existing_profile["followers"]
    merged_profile["extras"] = extras

    source.title = fresh["title"]
    source.screen_name = fresh["screen_name"]
    source.is_closed = fresh["is_closed"]
    source.profile_data = merged_profile
    db.commit()
    db.refresh(source)
    return source

# =============================================================================
# 3. Ana Tarama Orkestrasyonu (Orchestration)
# =============================================================================

def _collect_and_save_user_posts(
    db: Session,
    vk_client: VkClient,
    source_id: int,
    source_owner_id: int,
    post_limit: int,
) -> tuple[int, int]:
    """Kullanıcı kaynağının duvar gönderilerini çeker ve veritabanına ekler/günceller."""
    posts_data = vk_client.fetch_wall_posts(source_owner_id, limit=post_limit)
    return upsert_posts(db, source_id, posts_data)


def _collect_and_save_community_posts(
    db: Session,
    vk_client: VkClient,
    source_id: int,
    source_owner_id: int,
    post_limit: int,
) -> tuple[int, int]:
    """Topluluk kaynağının duvar gönderilerini çeker ve veritabanına ekler/günceller."""
    posts_data = vk_client.fetch_wall_posts(source_owner_id, limit=post_limit)
    return upsert_posts(db, source_id, posts_data)


def run_collection(
    db: Session,
    limit: int | None = None,
    source_type: str | None = None,
    client: VkClient | None = None,
    stop_event: threading.Event | None = None,
) -> ScrapeRun:
    """Aktif kaynakların gönderilerini tarar ve özeti scrape_runs tablosuna yazar."""
    global _active_run_id, _active_stop_event

    # Tarama ayarlarını ve bağımlılıkları hazırla
    post_limit = limit or settings.default_post_limit
    vk_client = client or VkClient()
    active_event = stop_event or threading.Event()

    # Tarama oturum kaydını 'running' olarak başlat
    run = ScrapeRun(started_at=utcnow(), status="running", added_count=0, updated_count=0)
    db.add(run)
    db.commit()
    db.refresh(run)

    # Aktif çalışmayı durdurma mekanizmasının erişebilmesi için kaydet
    with _state_lock:
        _active_run_id = run.id
        _active_stop_event = active_event

    errors: list[str] = []
    total_added = 0
    total_updated = 0
    was_stopped = False

    try:
        # Filtreye uyan aktif kaynakları çek
        q = db.query(Source).filter(Source.is_active.is_(True))
        if source_type in ("community", "user"):
            q = q.filter(Source.source_type == source_type)
        sources = q.all()

        for source in sources:
            # Her kaynak öncesinde kullanıcı durdurma isteğini kontrol et
            if active_event.is_set():
                was_stopped = True
                break

            source_id = source.id
            source_owner_id = source.vk_owner_id
            source_label = f"{source.title} ({source_owner_id})"

            # Kaynak tarama sırasında silinmiş olabilir
            if not _source_exists(db, source_id):
                continue

            try:
                if source.source_type == "user":
                    # Kapalı kullanıcı hesaplarında duvar gönderisi çekilmez
                    if bool(getattr(source, "is_closed", False)):
                        continue
                    added, updated = _collect_and_save_user_posts(
                        db, vk_client, source_id, source_owner_id, post_limit
                    )
                elif source.source_type == "community":
                    # Kapalı topluluklarda duvar gönderisi çekilmez
                    if bool(getattr(source, "is_closed", False)):
                        continue
                    added, updated = _collect_and_save_community_posts(
                        db, vk_client, source_id, source_owner_id, post_limit
                    )
                else:
                    continue

                # Kayıt çekimi sırasında durdurma sinyali geldiyse değişiklikleri geri al
                if active_event.is_set():
                    was_stopped = True
                    db.rollback()
                    break

                # Kayıt çekimi sırasında kaynak silindiyse değişiklikleri geri al
                if not _source_exists(db, source_id):
                    db.rollback()
                    continue

                db.commit()
                total_added += added
                total_updated += updated
            except Exception as exc:
                # Tek bir kayıttaki hata tüm taramayı düşürmesin; kaydı geri alıp hatayı not et
                db.rollback()
                errors.append(f"{source_label}: {exc}")

        if was_stopped:
            errors.append("Toplama kullanıcı tarafından durduruldu.")

        # Sonuç özetini scrape_runs kaydına yaz
        run.finished_at = utcnow()
        run.added_count = total_added
        run.updated_count = total_updated
        run.error_summary = "\n".join(errors) if errors else None

        # Kısmi başarı, tam başarı veya başarısızlık durumunu belirle
        if was_stopped or (errors and (total_added > 0 or total_updated > 0 or len(errors) < len(sources))):
            run.status = "partial"
        elif not errors:
            run.status = "completed"
        else:
            run.status = "failed"

        db.commit()
        db.refresh(run)
        return run
    finally:
        # Hata veya durdurma olsa bile global aktif çalışma referansını temizle
        with _state_lock:
            if _active_run_id == run.id:
                _active_run_id = None
                _active_stop_event = None


def run_collection_bg(limit: int | None = None, source_type: str | None = None) -> None:
    """Arka plan görevi için izole DB oturumu açar, taramayı çalıştırır ve oturumu kapatır."""
    _bg_stop_event.clear()
    db = SessionLocal()
    try:
        run_collection(db, limit=limit, source_type=source_type, stop_event=_bg_stop_event)
    finally:
        db.close()