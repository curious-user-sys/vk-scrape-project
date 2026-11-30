import pytest
from app.scraper.vk_client import VkClient


@pytest.mark.integration
def test_live_vk_resolve_and_fetch_posts():
    client = VkClient(request_delay=0.2, max_retries=2)
    info = client.resolve_community("https://vk.ru/gazeta")

    assert info["vk_owner_id"] < 0
    assert info["title"]

    posts = client.fetch_wall_posts(info["vk_owner_id"], limit=3)
    assert isinstance(posts, list)
    assert len(posts) >= 1
    assert "vk_post_id" in posts[0]