from app.exceptions.exceptions import VkNotFoundError
from app.scraper.parsers import VK_SITE, parse_community_ref


def resolve_community(vk_client, raw_input: str) -> dict:
    """Topluluk URL/ID'sini doğrular ve VK meta verilerini döner."""
    ref = parse_community_ref(raw_input)
    group_id = ref["id"]
    if group_id is None:
        resolved = vk_client._call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
        if not isinstance(resolved, dict) or not resolved.get("object_id"):
            raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
        if resolved.get("type") == "user":
            raise ValueError("Girilen adres bir topluluk değil, kullanıcı profili.")
        group_id = int(resolved["object_id"])

    data = vk_client._call(
        "groups.getById",
        {"group_ids": group_id, "fields": "description,members_count,screen_name"},
    )
    groups = data.get("groups") if isinstance(data, dict) else data
    if not groups:
        raise VkNotFoundError(f"Topluluk bulunamadı: {group_id}")

    g = groups[0]
    screen_name = g.get("screen_name")
    return {
        "vk_owner_id": -int(g["id"]),
        "screen_name": screen_name,
        "title": g.get("name") or f"club{g['id']}",
        "url": f"{VK_SITE}/{screen_name}" if screen_name else f"{VK_SITE}/club{g['id']}",
    }


def search_communities(vk_client, query: str, count: int = 8) -> list[dict]:
    """catalog.getSearchGroups ile anonim token üzerinden topluluk arar."""
    resp = vk_client._call(
        "catalog.getSearchGroups",
        {"q": query, "count": count, "need_blocks": 1},
    )
    groups = resp.get("groups") if isinstance(resp, dict) else []
    results = []
    for g in (groups or [])[:count]:
        gid = g.get("id")
        if not gid:
            continue
        screen_name = g.get("screen_name")
        results.append(
            {
                "id": int(gid),
                "name": g.get("name") or f"club{gid}",
                "screen_name": screen_name,
                "url": f"{VK_SITE}/{screen_name}" if screen_name else f"{VK_SITE}/club{gid}",
                "photo": g.get("photo_100") or g.get("photo_50"),
                "members_count": g.get("members_count"),
                "activity": g.get("activity"),
                "is_verified": bool(g.get("verified")),
            }
        )
    return results