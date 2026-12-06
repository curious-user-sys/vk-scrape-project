# app/scraper/user_extras.py
from app.core.config import settings
from app.exceptions.exceptions import VkScraperError


def _fetch_user_photos(client, user_id: int, site: str) -> dict:
    """Kullanıcının erişilebilen son fotoğraflarından örnek liste döner."""
    try:
        p_resp = client.call(
            "photos.getAll",
            {"owner_id": user_id, "offset": 0, "count": 10, "photo_sizes": 1},
        )
        photos = []
        for item in (p_resp.get("items") or []):
            sizes = item.get("sizes") or []
            best = max(sizes, key=lambda s: (s.get("width", 0), s.get("height", 0))) if sizes else {}
            if best.get("url"):
                photos.append(
                    {
                        "id": item.get("id"),
                        "url": best["url"],
                        "link": f"{site}/photo{user_id}_{item.get('id')}",
                    }
                )
        return {"accessible": True, "total": p_resp.get("count", 0), "sample": photos}
    except VkScraperError as exc:
        return {"accessible": False, "total": None, "sample": [], "reason": str(exc)}


def _fetch_user_videos(client, user_id: int, site: str) -> dict:
    """Kullanıcının erişilebilen videolarından örnek liste döner."""
    try:
        v_resp = client.call("video.get", {"owner_id": user_id, "offset": 0, "count": 10})
        videos = [
            {
                "id": item.get("id"),
                "title": item.get("title") or "Video",
                "views": item.get("views"),
                "link": f"{site}/video{item.get('owner_id')}_{item.get('id')}",
            }
            for item in (v_resp.get("items") or [])
        ]
        return {"accessible": True, "total": v_resp.get("count", 0), "sample": videos}
    except VkScraperError as exc:
        return {"accessible": False, "total": None, "sample": [], "reason": str(exc)}


def _fetch_user_media_and_subscriptions(client, user_id: int) -> dict:
    """Takipçiler HARİÇ fotoğraf, video ve topluluk aboneliklerini çeker."""
    site = settings.vk_api_origin
    extras: dict = {}

    extras["photos"] = _fetch_user_photos(client, user_id, site)
    extras["videos"] = _fetch_user_videos(client, user_id, site)
    extras["subscriptions"] = fetch_user_subscriptions(client, user_id)
    return extras


def fetch_user_subscriptions(
    client, user_id: int, max_items: int = 200, page_size: int = 100
) -> dict:
    """Açık bir kullanıcının üye/abone olduğu toplulukları sayfalı çeker."""
    site = settings.vk_api_origin
    groups_list: list[dict] = []
    total: int | None = None
    offset = 0

    try:
        while len(groups_list) < max_items:
            take = min(page_size, max_items - len(groups_list))
            resp = client.call(
                "groups.get",
                {
                    "user_id": int(user_id),
                    "extended": 1,
                    "fields": "members_count,activity,screen_name",
                    "offset": offset,
                    "count": take,
                },
            )
            if not isinstance(resp, dict):
                break

            if total is None and resp.get("count") is not None:
                total = int(resp["count"])

            items = resp.get("items") or []
            if not items:
                break

            for g in items:
                if not isinstance(g, dict) or g.get("id") is None:
                    continue
                gid = int(g["id"])
                screen_name = g.get("screen_name")
                groups_list.append(
                    {
                        "id": gid,
                        "name": g.get("name") or f"club{gid}",
                        "screen_name": screen_name,
                        "url": f"{site}/{screen_name}" if screen_name else f"{site}/club{gid}",
                        "members_count": g.get("members_count"),
                        "activity": g.get("activity"),
                    }
                )

            if len(items) < take or (total is not None and len(groups_list) >= total):
                break
            offset += len(items)

        return {
            "accessible": True,
            "groups_total": total if total is not None else len(groups_list),
            "groups_items": groups_list,
            "groups_sample": groups_list[:20],
            "users_total": 0,
            "users_items": [],
            "users_sample": [],
            "error": None,
        }
    except VkScraperError as exc:
        return {
            "accessible": False,
            "groups_total": None,
            "groups_items": [],
            "groups_sample": [],
            "users_total": None,
            "users_items": [],
            "users_sample": [],
            "error": str(exc),
        }


def fetch_user_followers_page(
    client, user_id: int, offset: int = 0, count: int = 200
) -> tuple[int | None, list[dict]]:
    """users.getFollowers çağrısını verilen offset ve count ile yapar."""
    site = settings.vk_api_origin
    resp = client.call(
        "users.getFollowers",
        {
            "user_id": user_id,
            "offset": offset,
            "count": count,
            "fields": "photo_50,screen_name",
        },
    )
    total = resp.get("count") if isinstance(resp, dict) else None
    raw_items = (resp.get("items") or []) if isinstance(resp, dict) else []
    parsed: list[dict] = []

    for item in raw_items:
        if isinstance(item, dict):
            uid = item.get("id")
            if uid is None:
                continue
            uid_int = int(uid)
            screen = item.get("screen_name")
            full_name = f"{item.get('first_name', '')} {item.get('last_name', '')}".strip()
            parsed.append(
                {
                    "vk_user_id": uid_int,
                    "full_name": full_name or f"id{uid_int}",
                    "screen_name": screen,
                    "photo_url": item.get("photo_50"),
                    "profile_url": f"{site}/{screen or f'id{uid_int}'}",
                }
            )
        elif isinstance(item, (int, str)) and str(item).isdigit():
            uid_int = int(item)
            parsed.append(
                {
                    "vk_user_id": uid_int,
                    "full_name": f"id{uid_int}",
                    "screen_name": None,
                    "photo_url": None,
                    "profile_url": f"{site}/id{uid_int}",
                }
            )

    return total, parsed
