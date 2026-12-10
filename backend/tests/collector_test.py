from datetime import datetime, timezone

from app.exceptions.exceptions import VkTransientError
from app.models.vk import Comment, Post, ScrapeRun, Source, UserFollower
from app.services.collector import decide_run_status, run_collection
from app.services.sources import upsert_user_followers
from app.services.upserts import upsert_comments, upsert_posts


def _make_source(db, owner_id=-1001, title="Test Topluluk", source_type="community"):
    src = Source(input_ref=f"club{abs(owner_id)}", vk_owner_id=owner_id, screen_name=f"src_{abs(owner_id)}",
                 title=title, url=f"https://vk.ru/club{abs(owner_id)}", is_active=True,
                 source_type=source_type, is_closed=False)
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


def _post_dict(vk_post_id=10, **over):
    base = {"vk_post_id": vk_post_id, "url": f"https://vk.ru/wall-1_{vk_post_id}", "text": "İlk metin",
            "published_at": datetime(2026, 11, 1, 12, tzinfo=timezone.utc), "likes_count": 5,
            "comments_count": 1, "reposts_count": 0, "views_count": 100, "attachments": []}
    return {**base, **over}


def test_upsert_posts_bulk_insert_then_update(db):
    src = _make_source(db)
    assert upsert_posts(db, src.id, [_post_dict(), _post_dict(11)]) == (2, 0)
    db.commit()
    first_seen = db.query(Post).filter_by(vk_post_id=10).one().first_seen_at

    assert upsert_posts(db, src.id, [_post_dict(text="Güncel metin", likes_count=42)]) == (0, 1)
    db.commit()
    db.expire_all()
    post = db.query(Post).filter_by(vk_post_id=10).one()
    assert (post.text, post.likes_count) == ("Güncel metin", 42)
    assert post.first_seen_at == first_seen          # ilk görülme zamanı korunur
    assert db.query(Post).count() == 2


def test_upsert_posts_dedupes_within_batch(db):
    src = _make_source(db)
    assert upsert_posts(db, src.id, [_post_dict(), _post_dict(likes_count=9)]) == (1, 0)


def test_upsert_comments_bulk(db):
    src = _make_source(db)
    upsert_posts(db, src.id, [_post_dict(55)])
    db.commit()
    post = db.query(Post).one()
    ts = datetime(2026, 11, 2, 13, tzinfo=timezone.utc)
    assert upsert_comments(db, post.id, [{"vk_comment_id": 9001, "text": "Yorum", "published_at": ts}]) == (1, 0)
    db.commit()
    assert upsert_comments(db, post.id, [{"vk_comment_id": 9001, "text": "Düzenlendi",
                                          "published_at": ts, "likes_count": 7}]) == (0, 1)
    db.commit()
    db.expire_all()
    assert db.query(Comment).one().likes_count == 7


def test_followers_unfollow_marking(db):
    user = _make_source(db, owner_id=5001, title="Kullanıcı", source_type="user")
    ali = {"vk_user_id": 1, "full_name": "Ali", "screen_name": "ali", "photo_url": None, "profile_url": "u/ali"}
    veli = {"vk_user_id": 2, "full_name": "Veli", "screen_name": "veli", "photo_url": None, "profile_url": "u/veli"}
    upsert_user_followers(db, user.id, [ali, veli], total_reported=2)
    upsert_user_followers(db, user.id, [ali], total_reported=1)
    db.expire_all()
    assert db.query(UserFollower).count() == 2       # silinmez
    v = db.query(UserFollower).filter_by(vk_user_id=2).one()
    assert v.is_following is False and v.unfollowed_at is not None


class _FakeClient:
    def __init__(self, failing_owner=None):
        self.failing_owner = failing_owner

    def call(self, method, params=None):
        owner_id = (params or {}).get("owner_id")
        if owner_id == self.failing_owner:
            raise VkTransientError("VK 429 rate limit")
        return {"count": 1, "items": [{
            "id": 1, "owner_id": owner_id, "text": "Korunan gönderi",
            "date": int(datetime(2026, 11, 3, tzinfo=timezone.utc).timestamp()),
            "likes": {"count": 3}, "comments": {"count": 2}, "reposts": {"count": 0},
            "views": {"count": 10}, "attachments": [],
        }]}


def test_run_collection_partial_failure_keeps_saved_data(db):
    s1 = _make_source(db, owner_id=-101, title="Sağlam Kaynak")
    s2 = _make_source(db, owner_id=-102, title="Hatalı Kaynak")
    hook_calls = []
    run = run_collection(db, limit=10, client=_FakeClient(failing_owner=s2.vk_owner_id),
                         on_comments_needed=lambda *a: hook_calls.append(a))
    assert run.status == "partial"
    assert run.added_count == 1
    assert "Hatalı Kaynak" in run.error_summary
    assert db.query(Post).filter_by(source_id=s1.id).count() == 1
    assert len(hook_calls) == 1                     # yorumlu gönderi vardı -> tek tetikleme


def test_run_stopped_while_queued_never_starts(db):
    _make_source(db)
    run = ScrapeRun(status="queued", source_type="all", stop_requested=True, added_count=0, updated_count=0)
    db.add(run)
    db.commit()
    result = run_collection(db, run_id=run.id, client=_FakeClient())
    assert result.status == "partial"               # eski kodda 'completed' oluyordu
    assert db.query(Post).count() == 0


def test_decide_run_status():
    assert decide_run_status(stopped=False, errors=[], had_progress=False, source_count=2) == "completed"
    assert decide_run_status(stopped=True, errors=[], had_progress=False, source_count=2) == "partial"
    assert decide_run_status(stopped=False, errors=["x"], had_progress=True, source_count=1) == "partial"
    assert decide_run_status(stopped=False, errors=["x", "y"], had_progress=False, source_count=2) == "failed"
