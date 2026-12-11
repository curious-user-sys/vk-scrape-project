from datetime import datetime, timezone

from app.exceptions.exceptions import VkNotFoundError, VkScraperError
from app.models.vk import Post, ScrapeRun, Source


def test_list_posts_filtering_and_sorting(client, db):
    s_comm = Source(
        input_ref="club1",
        vk_owner_id=-1,
        title="Haberler",
        url="u1",
        source_type="community",
        is_active=True,
    )
    s_user = Source(
        input_ref="id2",
        vk_owner_id=2,
        title="Emre",
        url="u2",
        source_type="user",
        is_active=True,
    )
    db.add_all([s_comm, s_user])
    db.commit()
    db.add_all(
        [
            Post(
                source_id=s_comm.id,
                vk_post_id=1,
                url="p1",
                text="Yapay zeka gelişmeleri",
                published_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            ),
            Post(
                source_id=s_comm.id,
                vk_post_id=2,
                url="p2",
                text="Ekonomi raporu",
                published_at=datetime(2026, 11, 5, tzinfo=timezone.utc),
            ),
            Post(
                source_id=s_user.id,
                vk_post_id=3,
                url="p3",
                text="Yapay zeka notlarım",
                published_at=datetime(2026, 11, 10, tzinfo=timezone.utc),
            ),
        ]
    )
    db.commit()

    r = client.get("/api/posts", params={"q": "yapay zeka", "source_type": "community"})
    assert r.status_code == 200 and r.json()["total"] == 1

    r2 = client.get(
        "/api/posts",
        params={
            "date_from": "2026-11-02T00:00:00Z",
            "date_to": "2026-11-11T00:00:00Z",
            "sort": "asc",
        },
    )
    assert [i["vk_post_id"] for i in r2.json()["items"]] == [2, 3]


def test_list_followers_from_profile_sample(client, db):
    s = Source(
        input_ref="id9",
        vk_owner_id=9,
        title="K",
        url="u",
        source_type="user",
        is_active=True,
        profile_data={
            "extras": {
                "followers": {
                    "sample": [
                        {
                            "id": 10,
                            "name": "Ahmet Yılmaz",
                            "screen_name": "ahmet",
                            "url": "https://vk.ru/ahmet",
                        },
                        {
                            "id": 11,
                            "name": "Mehmet Kaya",
                            "screen_name": "mehmet",
                            "url": "https://vk.ru/mehmet",
                        },
                    ]
                }
            }
        },
    )
    db.add(s)
    db.commit()

    r = client.get(f"/api/sources/{s.id}/followers", params={"q": "mehmet"})
    assert r.status_code == 200
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == 11


def test_create_source_error_mapping(client, db, tmp_path, monkeypatch):
    def fake_resolve(_client, raw):
        if raw == "bad://url":
            raise ValueError("Yalnızca vk.com veya vk.ru adresleri kabul edilir.")
        if raw == "yok_boyle_grup":
            raise VkNotFoundError("Bulunamadı")
        if raw == "vk_down":
            raise VkScraperError("VK erişim hatası")
        return {
            "vk_owner_id": -777,
            "screen_name": "gazeta",
            "title": "Gazeta",
            "url": "https://vk.com/gazeta",
        }

    monkeypatch.setattr("app.services.sources.resolve_community", fake_resolve)
    monkeypatch.setattr("app.services.sources.VkClient", lambda *a, **k: object())
    monkeypatch.setattr("app.api.routers.sources.enqueue_user_source_sync", lambda *a, **k: "fake-tid")

    assert client.post("/api/sources", json={"input_ref": "bad://url"}).status_code == 400
    assert client.post("/api/sources", json={"input_ref": "yok_boyle_grup"}).status_code == 404
    assert client.post("/api/sources", json={"input_ref": "vk_down"}).status_code == 502
    assert (
        client.post(
            "/api/sources", json={"input_ref": "gazeta", "export_dir": str(tmp_path)}
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/sources", json={"input_ref": "gazeta", "export_dir": str(tmp_path)}
        ).status_code
        == 409
    )
    assert (tmp_path / "communities.jsonl").exists()


def test_trigger_scrape_conflict_when_already_running(client, db):
    db.add(ScrapeRun(status="running", source_type="all", added_count=0, updated_count=0))
    db.commit()
    assert client.post("/api/scrape/run").status_code == 409


def test_trigger_scrape_returns_real_task_id(client, db, monkeypatch):
    monkeypatch.setattr("app.tasks.manager._run_collection_job", lambda *a, **k: None)
    body = client.post("/api/scrape/run").json()
    assert body["task_id"]
    status = client.get(f"/api/collect/status/{body['task_id']}").json()
    assert status["run_id"] == body["run_id"]


def test_post_detail_not_found_404(client):
    assert client.get("/api/posts/999999").status_code == 404


def test_comments_endpoint_pagination_and_jsonl(client, db, tmp_path, monkeypatch):
    src = Source(
        input_ref="c",
        vk_owner_id=-555,
        title="G",
        url="u",
        source_type="community",
        is_active=True,
    )
    db.add(src)
    db.commit()
    post = Post(
        source_id=src.id,
        vk_post_id=77,
        url="p",
        text="t",
        comments_count=5,
        published_at=datetime(2026, 11, 10, tzinfo=timezone.utc),
    )
    db.add(post)
    db.commit()

    flat = [
        {
            "vk_comment_id": 800 + i,
            "from_id": 100 + i,
            "author_name": f"K{i}",
            "text": f"Y{i}",
            "published_at": datetime(2026, 11, 10, 10, i, tzinfo=timezone.utc),
            "likes_count": i,
            "attachments": [],
            "thread_count": 0,
        }
        for i in range(1, 6)
    ]

    def fake_fetch(_client, *, owner_id, post_id, offset=0, count=10, thread_items_count=10):
        page = flat[offset : offset + count]
        return {
            "total_count": 5,
            "current_level_count": len(page),
            "flat_comments": page,
            "comments": [{**c, "replies": []} for c in page],
        }

    monkeypatch.setattr("app.services.posts.fetch_comments", fake_fetch)
    r1 = client.get(
        f"/api/posts/{post.id}/comments",
        params={"page": 1, "page_size": 2, "export_dir": str(tmp_path)},
    ).json()
    assert r1["has_more"] is True and len(r1["items"]) == 2
    assert (tmp_path / "comments.jsonl").exists()


def test_export_jsonl_allows_arbitrary_directory(client, db, tmp_path, monkeypatch):
    from app.core.config import settings

    empty_default = tmp_path / "bos_varsayilan"
    empty_default.mkdir()
    monkeypatch.setattr(settings, "default_export_dir", str(empty_default))

    src = Source(
        input_ref="c2",
        vk_owner_id=-556,
        title="G2",
        url="u2",
        source_type="community",
        is_active=True,
    )
    db.add(src)
    db.commit()
    db.add(
        Post(
            source_id=src.id,
            vk_post_id=88,
            url="p88",
            text="Merhaba",
            published_at=datetime(2026, 11, 10, tzinfo=timezone.utc),
        )
    )
    db.commit()

    custom_dir = tmp_path / "ozel_klasor"
    resp = client.post("/api/export/jsonl", params={"export_dir": str(custom_dir)})
    assert resp.status_code == 200
    assert resp.json()["posts"] == 1
    assert (custom_dir / "posts.jsonl").exists()