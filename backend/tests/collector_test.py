from datetime import datetime, timezone
from app.models.vk import Comment, Post, Source, UserFollower
from app.scraper.vk_client import VkTransientError
from app.services.collector import (
    run_collection,
    sync_user_followers,
    upsert_comments,
    upsert_posts,
)


def _make_source(db, owner_id=-1001, title="Test Topluluk", source_type="community"):
    src = Source(
        input_ref=f"club{abs(owner_id)}",
        vk_owner_id=owner_id,
        screen_name=f"src_{abs(owner_id)}",
        title=title,
        url=f"https://vk.com/club{abs(owner_id)}",
        is_active=True,
        source_type=source_type,
        is_closed=False,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


def test_upsert_posts_deduplication_and_update(db):
    src = _make_source(db)
    ts = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)

    first_batch = [
        {
            "vk_post_id": 10,
            "url": "https://vk.com/wall-1001_10",
            "text": "İlk metin",
            "published_at": ts,
            "likes_count": 5,
            "comments_count": 1,
            "reposts_count": 0,
            "views_count": 100,
            "attachments": [],
        }
    ]
    added, updated = upsert_posts(db, src.id, first_batch)
    db.commit()
    assert (added, updated) == (1, 0)
    assert db.query(Post).count() == 1

    # Aynı (source_id, vk_post_id) tekrar gelirse mükerrer kayıt üretmemeli, güncellemeli
    second_batch = [{**first_batch[0], "text": "Güncel metin", "likes_count": 42}]
    added2, updated2 = upsert_posts(db, src.id, second_batch)
    db.commit()
    assert (added2, updated2) == (0, 1)
    assert db.query(Post).count() == 1

    post = db.query(Post).first()
    assert post.text == "Güncel metin"
    assert post.likes_count == 42


def test_upsert_comments_deduplication_and_update(db):
    src = _make_source(db)
    post = Post(
        source_id=src.id,
        vk_post_id=55,
        url="https://vk.com/wall-1001_55",
        text="Gönderi",
        published_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    ts = datetime(2026, 11, 2, 13, 0, tzinfo=timezone.utc)
    c1 = [{"vk_comment_id": 9001, "text": "Yorum 1", "published_at": ts, "likes_count": 1}]
    assert upsert_comments(db, post.id, c1) == (1, 0)
    db.commit()

    c2 = [{"vk_comment_id": 9001, "text": "Yorum 1 (düzenlendi)", "published_at": ts, "likes_count": 7}]
    assert upsert_comments(db, post.id, c2) == (0, 1)
    db.commit()

    assert db.query(Comment).count() == 1
    assert db.query(Comment).first().likes_count == 7


def test_sync_user_followers_dedup_and_unfollow(db):
    user_src = _make_source(db, owner_id=5001, title="Test Kullanıcı", source_type="user")

    class FakeFollowerClient:
        def __init__(self, batches):
            self.batches = batches

        def fetch_all_followers_page(self, user_id, offset=0, count=200):
            return len(self.batches), self.batches

    f1 = {"vk_user_id": 1, "full_name": "Ali", "screen_name": "ali", "photo_url": None, "profile_url": "https://vk.com/ali"}
    f2 = {"vk_user_id": 2, "full_name": "Veli", "screen_name": "veli", "photo_url": None, "profile_url": "https://vk.com/veli"}

    sync_user_followers(db, user_src, FakeFollowerClient([f1, f2]))
    db.commit()
    assert db.query(UserFollower).count() == 2

    # 2. turda Veli listeden düştü -> silinmemeli, is_following=False ve unfollowed_at dolmalı
    sync_user_followers(db, user_src, FakeFollowerClient([f1]))
    db.commit()
    assert db.query(UserFollower).count() == 2

    veli = db.query(UserFollower).filter_by(vk_user_id=2).first()
    assert veli.is_following is False
    assert veli.unfollowed_at is not None


def test_run_collection_preserves_saved_data_on_partial_failure(db):
    s1 = _make_source(db, owner_id=-101, title="Sağlam Kaynak")
    s2 = _make_source(db, owner_id=-102, title="Hatalı Kaynak")

    class PartialFailClient:
        def fetch_wall_posts(self, vk_owner_id, limit=100):
            if vk_owner_id == s2.vk_owner_id:
                raise VkTransientError("VK 429 rate limit")
            return [
                {
                    "vk_post_id": 1,
                    "url": f"https://vk.com/wall{vk_owner_id}_1",
                    "text": "Korunan gönderi",
                    "published_at": datetime(2026, 11, 3, tzinfo=timezone.utc),
                    "likes_count": 3,
                    "comments_count": 0,
                    "reposts_count": 0,
                    "views_count": 10,
                    "attachments": [],
                }
            ]

    run = run_collection(db, limit=10, client=PartialFailClient())
    assert run.status == "partial"
    assert run.added_count == 1
    assert "Hatalı Kaynak" in (run.error_summary or "")
    # İlk kaynaktan gelen veri korunmuş olmalı
    assert db.query(Post).filter_by(source_id=s1.id).count() == 1