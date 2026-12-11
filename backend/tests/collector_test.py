import json
from datetime import datetime, timezone

from app.exceptions.exceptions import VkTransientError
from app.models.vk import Post, ScrapeRun, Source
from app.services.collector import decide_run_status, run_collection
from app.services.sources import _sync_all_followers_unbounded
from app.services.upserts import upsert_posts


def _make_source(db, owner_id=-1001, title="Test Topluluk", source_type="community"):
    src = Source(
        input_ref=f"club{abs(owner_id)}",
        vk_owner_id=owner_id,
        screen_name=f"src_{abs(owner_id)}",
        title=title,
        url=f"https://vk.ru/club{abs(owner_id)}",
        is_active=True,
        source_type=source_type,
        is_closed=False,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


def _post_dict(vk_post_id=10, **over):
    base = {
        "vk_post_id": vk_post_id,
        "url": f"https://vk.ru/wall-1_{vk_post_id}",
        "text": "İlk metin",
        "published_at": datetime(2026, 11, 1, 12, tzinfo=timezone.utc),
        "likes_count": 5,
        "comments_count": 1,
        "reposts_count": 0,
        "views_count": 100,
        "attachments": [],
    }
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
    assert post.first_seen_at == first_seen
    assert db.query(Post).count() == 2


def test_upsert_posts_dedupes_within_batch(db):
    src = _make_source(db)
    assert upsert_posts(db, src.id, [_post_dict(), _post_dict(likes_count=9)]) == (1, 0)


def test_followers_written_directly_to_jsonl_without_db(db, tmp_path):
    user = _make_source(db, owner_id=5001, title="Kullanıcı", source_type="user")

    class _FollowerClient:
        def call(self, method, params=None):
            assert method == "users.getFollowers"
            offset = (params or {}).get("offset", 0)
            if offset >= 3:
                return {"count": 3, "items": []}
            return {
                "count": 3,
                "items": [
                    {
                        "id": offset + 1,
                        "first_name": "Ali",
                        "last_name": f"K{offset + 1}",
                        "screen_name": f"ali{offset + 1}",
                    }
                ],
            }

    summary = _sync_all_followers_unbounded(
        db,
        user.id,
        user.vk_owner_id,
        _FollowerClient(),
        page_size=1,
        parallel_pages=3,
        export_dir=str(tmp_path),
    )

    assert summary["fetched_in_run"] == 3
    followers_file = tmp_path / "followers.jsonl"
    assert followers_file.exists()
    lines = [json.loads(line) for line in followers_file.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 3
    assert {row["vk_user_id"] for row in lines} == {1, 2, 3}
    assert all(row["record_type"] == "follower" for row in lines)


class _FakeClient:
    def __init__(self, failing_owner=None):
        self.failing_owner = failing_owner

    def call(self, method, params=None):
        owner_id = (params or {}).get("owner_id")
        if method == "wall.get":
            if owner_id == self.failing_owner:
                raise VkTransientError("VK 429 rate limit")
            return {
                "count": 1,
                "items": [
                    {
                        "id": 1,
                        "owner_id": owner_id,
                        "text": "Korunan gönderi",
                        "date": int(datetime(2026, 11, 3, tzinfo=timezone.utc).timestamp()),
                        "likes": {"count": 3},
                        "comments": {"count": 2},
                        "reposts": {"count": 0},
                        "views": {"count": 10},
                        "attachments": [],
                    }
                ],
            }
        if method == "wall.getComments":
            return {
                "count": 2,
                "current_level_count": 2,
                "profiles": [{"id": 77, "first_name": "Can", "last_name": "Demir"}],
                "groups": [],
                "items": [
                    {
                        "id": 501,
                        "from_id": 77,
                        "text": "Harika paylaşım",
                        "date": int(datetime(2026, 11, 3, 1, tzinfo=timezone.utc).timestamp()),
                        "likes": {"count": 1},
                    },
                    {
                        "id": 502,
                        "from_id": 77,
                        "text": "İkinci yorum",
                        "date": int(datetime(2026, 11, 3, 2, tzinfo=timezone.utc).timestamp()),
                        "likes": {"count": 0},
                    },
                ],
            }
        raise AssertionError(f"Beklenmeyen çağrı: {method}")


def test_run_collection_writes_posts_and_comments_jsonl_immediately(db, tmp_path):
    s1 = _make_source(db, owner_id=-101, title="Sağlam Kaynak")
    s2 = _make_source(db, owner_id=-102, title="Hatalı Kaynak")

    run = run_collection(
        db,
        limit=10,
        client=_FakeClient(failing_owner=s2.vk_owner_id),
        export_dir=str(tmp_path),
    )

    assert run.status == "partial"
    assert run.added_count == 1
    assert "Hatalı Kaynak" in run.error_summary
    assert db.query(Post).filter_by(source_id=s1.id).count() == 1

    run_dirs = sorted(tmp_path.glob("run_*"))
    assert run_dirs, "Çalışma alt klasörü oluşturulmadı."
    run_dir = run_dirs[0]

    posts_lines = [
        json.loads(line) for line in (run_dir / "posts.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    comments_lines = [
        json.loads(line) for line in (run_dir / "comments.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(posts_lines) == 1
    assert posts_lines[0]["vk_post_id"] == 1
    assert len(comments_lines) == 2
    assert {c["vk_comment_id"] for c in comments_lines} == {501, 502}


def test_run_stopped_while_queued_never_starts(db):
    _make_source(db)
    run = ScrapeRun(
        status="queued", source_type="all", stop_requested=True, added_count=0, updated_count=0
    )
    db.add(run)
    db.commit()
    result = run_collection(db, run_id=run.id, client=_FakeClient())
    assert result.status == "partial"
    assert db.query(Post).count() == 0


def test_decide_run_status():
    assert decide_run_status(stopped=False, errors=[], had_progress=False, source_count=2) == "completed"
    assert decide_run_status(stopped=True, errors=[], had_progress=False, source_count=2) == "partial"
    assert decide_run_status(stopped=False, errors=["x"], had_progress=True, source_count=1) == "partial"
    assert decide_run_status(stopped=False, errors=["x", "y"], had_progress=False, source_count=2) == "failed"