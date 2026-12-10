from datetime import datetime, timezone

from app.exceptions.exceptions import VkNotFoundError, VkScraperError
from app.models.vk import Comment, Post, ScrapeRun, Source, UserFollower


def test_list_posts_filtering_and_sorting(client, db):
    s_comm = Source(input_ref="club1", vk_owner_id=-1, title="Haberler", url="u1",
                    source_type="community", is_active=True)
    s_user = Source(input_ref="id2", vk_owner_id=2, title="Emre", url="u2", source_type="user", is_active=True)
    db.add_all([s_comm, s_user])
    db.commit()
    db.add_all([
        Post(source_id=s_comm.id, vk_post_id=1, url="p1", text="Yapay zeka gelişmeleri",
             published_at=datetime(2026, 11, 1, tzinfo=timezone.utc)),
        Post(source_id=s_comm.id, vk_post_id=2, url="p2", text="Ekonomi raporu",
             published_at=datetime(2026, 11, 5, tzinfo=timezone.utc)),
        Post(source_id=s_user.id, vk_post_id=3, url="p3", text="Yapay zeka notlarım",
             published_at=datetime(2026, 11, 10, tzinfo=timezone.utc)),
    ])
    db.commit()

    r = client.get("/api/posts", params={"q": "yapay zeka", "source_type": "community"})
    assert r.status_code == 200 and r.json()["total"] == 1

    r2 = client.get("/api/posts", params={"date_from": "2026-11-02T00:00:00Z",
                                          "date_to": "2026-11-11T00:00:00Z", "sort": "asc"})
    assert [i["vk_post_id"] for i in r2.json()["items"]] == [2, 3]


def test_list_followers_filtering(client, db):
    now = datetime(2026, 11, 10, tzinfo=timezone.utc)
    s = Source(input_ref="id9", vk_owner_id=9, title="K", url="u", source_type="user", is_active=True)
    db.add(s)
    db.commit()
    db.add_all([
        UserFollower(source_id=s.id, vk_user_id=10, full_name="Ahmet Yılmaz", screen_name="ahmet",
                     profile_url="a", is_following=True, first_seen_at=now, last_seen_at=now),
        UserFollower(source_id=s.id, vk_user_id=11, full_name="Mehmet Kaya", screen_name="mehmet",
                     profile_url="m", is_following=False, first_seen_at=now, last_seen_at=now,
                     unfollowed_at=now),
    ])
    db.commit()
    r = client.get(f"/api/sources/{s.id}/followers", params={"only_unfollowed": True, "q": "mehmet"})
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == 11


def test_create_source_error_mapping(client, monkeypatch):
    def fake_resolve(_client, raw):
        if raw == "bad://url":
            raise ValueError("Yalnızca vk.com veya vk.ru adresleri kabul edilir.")
        if raw == "yok_boyle_grup":
            raise VkNotFoundError("Bulunamadı")
        if raw == "vk_down":
            raise VkScraperError("VK erişim hatası")
        return {"vk_owner_id": -777, "screen_name": "gazeta", "title": "Gazeta", "url": "https://vk.com/gazeta"}

    monkeypatch.setattr("app.services.sources.resolve_community", fake_resolve)
    monkeypatch.setattr("app.services.sources.VkClient", lambda *a, **k: object())

    assert client.post("/api/sources", json={"input_ref": "bad://url"}).status_code == 400
    assert client.post("/api/sources", json={"input_ref": "yok_boyle_grup"}).status_code == 404
    assert client.post("/api/sources", json={"input_ref": "vk_down"}).status_code == 502
    assert client.post("/api/sources", json={"input_ref": "gazeta"}).status_code == 201
    assert client.post("/api/sources", json={"input_ref": "gazeta"}).status_code == 409


def test_trigger_scrape_conflict_when_already_running(client, db):
    db.add(ScrapeRun(status="running", source_type="all", added_count=0, updated_count=0))
    db.commit()
    assert client.post("/api/scrape/run").status_code == 409


def test_trigger_scrape_returns_real_task_id(client, db, monkeypatch):
    monkeypatch.setattr("app.tasks.manager._run_collection_job", lambda *a, **k: None)
    body = client.post("/api/scrape/run").json()
    assert body["task_id"]                         # eskiden hep None idi
    status = client.get(f"/api/collect/status/{body['task_id']}").json()
    assert status["run_id"] == body["run_id"]


def test_post_detail_not_found_404(client):
    assert client.get("/api/posts/999999").status_code == 404


def test_comments_endpoint_pagination(client, db, monkeypatch):
    src = Source(input_ref="c", vk_owner_id=-555, title="G", url="u", source_type="community", is_active=True)
    db.add(src)
    db.commit()
    post = Post(source_id=src.id, vk_post_id=77, url="p", text="t", comments_count=5,
                published_at=datetime(2026, 11, 10, tzinfo=timezone.utc))
    db.add(post)
    db.commit()

    flat = [{"vk_comment_id": 800 + i, "from_id": 100 + i, "author_name": f"K{i}", "text": f"Y{i}",
             "published_at": datetime(2026, 11, 10, 10, i, tzinfo=timezone.utc), "likes_count": i,
             "attachments": [], "thread_count": 0} for i in range(1, 6)]

    def fake_fetch(_client, *, owner_id, post_id, offset=0, count=10, thread_items_count=10):
        page = flat[offset: offset + count]
        return {"total_count": 5, "current_level_count": len(page), "flat_comments": page,
                "comments": [{**c, "replies": []} for c in page]}

    monkeypatch.setattr("app.services.posts.fetch_comments", fake_fetch)
    r1 = client.get(f"/api/posts/{post.id}/comments", params={"page": 1, "page_size": 2}).json()
    assert r1["has_more"] is True and len(r1["items"]) == 2
    r2 = client.get(f"/api/posts/{post.id}/comments", params={"page": 2, "page_size": 2}).json()
    assert r2["items"][0]["vk_comment_id"] != r1["items"][0]["vk_comment_id"]
    assert db.query(Comment).count() == 4
