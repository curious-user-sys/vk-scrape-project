from datetime import datetime, timezone
from app.models.vk import Post, ScrapeRun, Source, UserFollower
from app.scraper.vk_client import VkNotFoundError, VkScraperError
import pytest
from app.scraper.vk_client import VkClient

def test_list_posts_filtering_and_sorting(client, db):
    s_comm = Source(
        input_ref="club1", vk_owner_id=-1, title="Haberler",
        url="https://vk.com/club1", source_type="community", is_active=True,
    )
    s_user = Source(
        input_ref="id2", vk_owner_id=2, title="Emre",
        url="https://vk.com/id2", source_type="user", is_active=True,
    )
    db.add_all([s_comm, s_user])
    db.commit()

    p1 = Post(
        source_id=s_comm.id, vk_post_id=1, url="https://vk.com/wall-1_1",
        text="Yapay zeka gelişmeleri", published_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )
    p2 = Post(
        source_id=s_comm.id, vk_post_id=2, url="https://vk.com/wall-1_2",
        text="Ekonomi raporu", published_at=datetime(2026, 11, 5, tzinfo=timezone.utc),
    )
    p3 = Post(
        source_id=s_user.id, vk_post_id=3, url="https://vk.com/wall2_3",
        text="Yapay zeka notlarım", published_at=datetime(2026, 11, 10, tzinfo=timezone.utc),
    )
    db.add_all([p1, p2, p3])
    db.commit()

    # Metin + kaynak tipi filtresi
    r = client.get("/api/posts", params={"q": "yapay zeka", "source_type": "community"})
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["vk_post_id"] == 1

    # Tarih aralığı + artan sıralama
    r2 = client.get(
        "/api/posts",
        params={"date_from": "2026-11-02T00:00:00Z", "date_to": "2026-11-11T00:00:00Z", "sort": "asc"},
    )
    assert r2.status_code == 200
    ids = [item["vk_post_id"] for item in r2.json()["items"]]
    assert ids == [2, 3]


def test_list_followers_filtering(client, db):
    now = datetime(2026, 11, 10, tzinfo=timezone.utc)
    s = Source(
        input_ref="id9", vk_owner_id=9, title="Kullanıcı",
        url="https://vk.com/id9", source_type="user", is_active=True,
    )
    db.add(s)
    db.commit()

    db.add_all([
        UserFollower(
            source_id=s.id, vk_user_id=10, full_name="Ahmet Yılmaz", screen_name="ahmet",
            profile_url="https://vk.com/ahmet", is_following=True, first_seen_at=now, last_seen_at=now,
        ),
        UserFollower(
            source_id=s.id, vk_user_id=11, full_name="Mehmet Kaya", screen_name="mehmet",
            profile_url="https://vk.com/mehmet", is_following=False, first_seen_at=now, last_seen_at=now, unfollowed_at=now,
        ),
    ])
    db.commit()

    r = client.get(f"/api/sources/{s.id}/followers", params={"only_unfollowed": True, "q": "mehmet"})
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["id"] == 11


def test_create_source_error_handling_and_duplicate_409(client, monkeypatch):
    class FakeVkClient:
        def resolve_community(self, raw_input):
            if raw_input == "bad://url":
                raise ValueError("Yalnızca vk.com veya vk.ru adresleri kabul edilir.")
            if raw_input == "yok_boyle_grup":
                raise VkNotFoundError("Bulunamadı")
            if raw_input == "vk_down":
                raise VkScraperError("VK erişim hatası")
            return {
                "vk_owner_id": -777,
                "screen_name": "gazeta",
                "title": "Gazeta",
                "url": "https://vk.com/gazeta",
            }

    monkeypatch.setattr("app.services.sources.VkClient", FakeVkClient)

    assert client.post("/api/sources", json={"input_ref": "bad://url"}).status_code == 400
    assert client.post("/api/sources", json={"input_ref": "yok_boyle_grup"}).status_code == 404
    assert client.post("/api/sources", json={"input_ref": "vk_down"}).status_code == 502

    # İlk kayıt 201, aynı kaynağın tekrarı 409 dönmeli
    assert client.post("/api/sources", json={"input_ref": "gazeta"}).status_code == 201
    assert client.post("/api/sources", json={"input_ref": "gazeta"}).status_code == 409


def test_trigger_scrape_conflict_when_already_running(client, db):
    db.add(ScrapeRun(status="running", added_count=0, updated_count=0))
    db.commit()

    r = client.post("/api/scrape/run")
    assert r.status_code == 409


def test_post_detail_not_found_404(client):
    assert client.get("/api/posts/999999").status_code == 404

@pytest.mark.integration
def test_live_vk_resolve_and_fetch_posts():
    client = VkClient(request_delay=0.2, max_retries=2)
    info = client.resolve_community("https://vk.ru/gazeta")

    assert info["vk_owner_id"] < 0
    assert info["title"]

    posts = client.fetch_posts(info["vk_owner_id"], limit=3)
    assert isinstance(posts, list)
    assert len(posts) >= 1
    assert "vk_post_id" in posts[0]