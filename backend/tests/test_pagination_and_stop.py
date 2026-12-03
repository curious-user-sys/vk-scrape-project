from datetime import datetime, timezone
import threading

from app.models.vk import Comment, Post, Source
from app.services.collector import run_collection

def test_comments_endpoint_server_side_pagination(client, db, monkeypatch):
    src = Source(
        input_ref="club_pag",
        vk_owner_id=-555,
        title="Sayfalama Test Grubu",
        url="https://vk.com/club_pag",
        source_type="community",
        is_active=True,
    )
    db.add(src)
    db.commit()
    db.refresh(src)

    post = Post(
        source_id=src.id,
        vk_post_id=77,
        url="https://vk.com/wall-555_77",
        text="Yorum sayfalamalı gönderi",
        published_at=datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc),
        comments_count=5,
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    class FakeCommentsClient:
        def __init__(self, request_delay=0.0, max_retries=2):
            pass

        def fetch_post_comments(self, owner_id, post_id, offset=0, count=10, thread_items_count=10):
            all_flat = [
                {
                    "vk_comment_id": 800 + i,
                    "parent_vk_comment_id": None,
                    "reply_to_vk_comment_id": None,
                    "reply_to_vk_user_id": None,
                    "from_id": 100 + i,
                    "author_name": f"Kullanıcı {i}",
                    "text": f"Yorum metni {i}",
                    "published_at": datetime(2026, 11, 10, 10, i, tzinfo=timezone.utc),
                    "likes_count": i,
                    "attachments": [],
                    "thread_count": 0,
                }
                for i in range(1, 6)
            ]
            slice_items = all_flat[offset : offset + count]
            tree_items = [
                {
                    "vk_comment_id": item["vk_comment_id"],
                    "from_id": item["from_id"],
                    "author_name": item["author_name"],
                    "text": item["text"],
                    "published_at": item["published_at"],
                    "likes_count": item["likes_count"],
                    "attachments": item["attachments"],
                    "thread_count": 0,
                    "replies": [],
                }
                for item in slice_items
            ]
            return {
                "total_count": len(all_flat),
                "current_level_count": len(slice_items),
                "flat_comments": slice_items,
                "comments": tree_items,
            }

    monkeypatch.setattr("app.services.collector.VkClient", FakeCommentsClient)

    r1 = client.get(f"/api/posts/{post.id}/comments", params={"page": 1, "page_size": 2})
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["total_count"] == 5
    assert body1["page"] == 1
    assert body1["page_size"] == 2
    assert body1["has_more"] is True
    assert len(body1["items"]) == 2
    assert db.query(Comment).count() == 2

    r2 = client.get(f"/api/posts/{post.id}/comments", params={"page": 2, "page_size": 2})
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["page"] == 2
    assert len(body2["items"]) == 2
    assert body2["items"][0]["vk_comment_id"] != body1["items"][0]["vk_comment_id"]
    assert db.query(Comment).count() == 4

def test_run_collection_respects_stop_event(db):
    s1 = Source(
        input_ref="club_s1", vk_owner_id=-201, title="Kaynak 1",
        url="https://vk.com/club_s1", source_type="community", is_active=True,
    )
    s2 = Source(
        input_ref="club_s2", vk_owner_id=-202, title="Kaynak 2",
        url="https://vk.com/club_s2", source_type="community", is_active=True,
    )
    db.add_all([s1, s2])
    db.commit()

    stop_event = threading.Event()
    visited_owners = []

    class StoppingClient:
        def fetch_wall_posts(self, vk_owner_id, limit=100):
            visited_owners.append(vk_owner_id)
            # İlk kaynaktan sonra durdurma sinyali tetiklensin
            stop_event.set()
            return [
                {
                    "vk_post_id": 1,
                    "url": f"https://vk.com/wall{vk_owner_id}_1",
                    "text": "İlk kaynak gönderisi",
                    "published_at": datetime(2026, 11, 12, tzinfo=timezone.utc),
                    "likes_count": 1,
                    "comments_count": 0,
                    "reposts_count": 0,
                    "views_count": 5,
                    "attachments": [],
                }
            ]

    run = run_collection(db, limit=10, client=StoppingClient(), stop_event=stop_event)
    assert visited_owners == [-201]
    assert run.status in {"stopped", "partial", "completed"}