# app/scraper/community.py
from app.core.config import settings
from app.exceptions.exceptions import VkNotFoundError, VkScraperError
from app.scraper.parsers import parse_community_ref
from app.core.config import settings
from app.exceptions.exceptions import VkNotFoundError, VkScraperError
from app.scraper.parsers import parse_community_ref

COMMUNITY_FIELDS = (
    "activity,addresses,age_limits,action_button,can_message,can_see_all_posts,"
    "city,clips_count,contacts,counters,country,cover,crop_photo,description,"
    "fixed_post,has_photo,links,main_album_id,main_section,market,members_count,"
    "narratives_count,phone,place,public_date_label,site,start_date,finish_date,"
    "status,trending,verified,video_live_count,vk_ticket,wall,wiki_page"
)

_IS_CLOSED_MAP = {0: "Açık", 1: "Kapalı", 2: "Özel"}
_AGE_LIMITS_MAP = {1: "Yok", 2: "16+", 3: "18+"}
_WALL_MAP = {0: "Kapalı", 1: "Açık", 2: "Sınırlı", 3: "Yalnızca Yöneticiler"}



# app/scraper/community.py
from app.core.config import settings
from app.exceptions.exceptions import VkNotFoundError, VkScraperError
from app.scraper.parsers import parse_community_ref

COMMUNITY_FIELDS = (
    "activity,addresses,age_limits,action_button,can_message,can_see_all_posts,"
    "city,clips_count,contacts,counters,country,cover,crop_photo,description,"
    "fixed_post,has_photo,links,main_album_id,main_section,market,members_count,"
    "narratives_count,phone,place,public_date_label,site,start_date,finish_date,"
    "status,trending,verified,video_live_count,vk_ticket,wall,wiki_page"
)

_IS_CLOSED_MAP = {0: "Açık", 1: "Kapalı", 2: "Özel"}
_AGE_LIMITS_MAP = {1: "Yok", 2: "16+", 3: "18+"}
_WALL_MAP = {0: "Kapalı", 1: "Açık", 2: "Sınırlı", 3: "Yalnızca Yöneticiler"}


def _best_photo_url(photo_obj: dict | None) -> str | None:
    """VK photo objesinden blur içermeyen en yüksek çözünürlüklü tek URL'yi döner."""
    if not isinstance(photo_obj, dict):
        return None
    orig = photo_obj.get("orig_photo")
    if isinstance(orig, dict) and orig.get("url") and "blur=" not in str(orig.get("url")):
        return str(orig["url"])
    sizes = [s for s in (photo_obj.get("sizes") or []) if isinstance(s, dict) and s.get("url")]
    if not sizes:
        return str(orig["url"]) if isinstance(orig, dict) and orig.get("url") else None
    best = max(
        sizes,
        key=lambda s: (
            0 if "blur=" in str(s.get("url", "")) else 1,
            int(s.get("width") or 0) * int(s.get("height") or 0),
        ),
    )
    return str(best["url"])


def _enrich_community_contacts(client, raw_contacts: list, site: str) -> list[dict]:
    """contacts listesindeki yönetici user_id'lerini isim, profil URL ve tek fotoğrafla zenginleştirir."""
    contacts = [c for c in (raw_contacts or []) if isinstance(c, dict)]
    user_ids = sorted({int(c["user_id"]) for c in contacts if c.get("user_id") is not None})

    users_map: dict[int, dict] = {}
    if user_ids:
        try:
            fetched = client.call(
                "users.get",
                {
                    "user_ids": ",".join(str(i) for i in user_ids),
                    "fields": "screen_name,domain,photo_100",
                },
            )
            if isinstance(fetched, list):
                for u in fetched:
                    if isinstance(u, dict) and u.get("id") is not None:
                        users_map[int(u["id"])] = u
        except VkScraperError:
            pass

    enriched: list[dict] = []
    for c in contacts:
        item = dict(c)
        uid = int(c["user_id"]) if c.get("user_id") is not None else None
        if uid is not None and uid in users_map:
            person = users_map[uid]
            full_name = " ".join(
                p for p in (person.get("first_name"), person.get("last_name")) if p
            ).strip()
            slug = person.get("screen_name") or person.get("domain") or f"id{uid}"
            item["name"] = full_name or f"id{uid}"
            item["url"] = f"{site}/{slug}"
            if person.get("photo_100"):
                item["photo"] = person["photo_100"]
        enriched.append(item)
    return enriched


def fetch_community_addresses(client, group_id: int, count: int = 50) -> list[dict]:
    """groups.getAddresses ile topluluğun tüm şube adreslerini, telefonlarını ve çalışma saatlerini çeker."""
    try:
        resp = client.call(
            "groups.getAddresses",
            {"group_id": abs(int(group_id)), "count": count},
        )
    except VkScraperError:
        return []

    raw_items = (resp.get("items") or []) if isinstance(resp, dict) else []
    parsed: list[dict] = []
    for a in raw_items:
        if not isinstance(a, dict):
            continue
        city_obj = a.get("city") if isinstance(a.get("city"), dict) else {}
        country_obj = a.get("country") if isinstance(a.get("country"), dict) else {}
        metro_obj = a.get("metro_station") if isinstance(a.get("metro_station"), dict) else {}
        open_st = a.get("open_status") if isinstance(a.get("open_status"), dict) else {}
        status_parts = [
            str(open_st.get("primary_text") or "").strip(),
            str(open_st.get("secondary_text") or "").strip(),
        ]
        open_status_text = " · ".join(p for p in status_parts if p) or None

        parsed.append(
            {
                "id": a.get("id"),
                "title": a.get("title"),
                "address": a.get("address"),
                "city": city_obj.get("title"),
                "country": country_obj.get("title"),
                "metro": metro_obj.get("name"),
                "phone": a.get("phone"),
                "latitude": a.get("latitude"),
                "longitude": a.get("longitude"),
                "work_info_status": a.get("work_info_status"),
                "open_status": open_status_text,
                "timetable": a.get("timetable"),
            }
        )
    return parsed


def resolve_community(client, raw_input: str) -> dict:
    """Topluluk URL/ID'sini doğrular ve sadeleştirilmiş VK meta verilerini döner."""
    site = settings.vk_api_origin
    ref = parse_community_ref(raw_input)
    group_id = ref["id"]
    if group_id is None:
        resolved = client.call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
        if not isinstance(resolved, dict) or not resolved.get("object_id"):
            raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
        if resolved.get("type") == "user":
            raise ValueError("Girilen adres bir topluluk değil, kullanıcı profili.")
        group_id = int(resolved["object_id"])

    data = client.call(
        "groups.getById",
        {"group_ids": group_id, "fields": COMMUNITY_FIELDS},
    )
    groups = data.get("groups") if isinstance(data, dict) else data
    if not groups:
        raise VkNotFoundError(f"Topluluk bulunamadı: {group_id}")

    g = groups[0]
    gid = int(g["id"])
    screen_name = g.get("screen_name")
    is_closed_code = int(g.get("is_closed") or 0)

    cover = g.get("cover") if isinstance(g.get("cover"), dict) else None
    cover_images = (cover.get("images") or []) if cover and cover.get("enabled") else []
    cover_url = (
        max(cover_images, key=lambda img: int(img.get("width") or 0) * int(img.get("height") or 0)).get("url")
        if cover_images
        else None
    )

    crop_photo_obj = (g.get("crop_photo") or {}).get("photo") if isinstance(g.get("crop_photo"), dict) else None
    photo_orig = _best_photo_url(crop_photo_obj)
    photo_card = g.get("photo_200") or g.get("photo_100") or g.get("photo_50") or photo_orig

    counters = g.get("counters") if isinstance(g.get("counters"), dict) else {}
    contacts = _enrich_community_contacts(client, g.get("contacts") or [], site)
    is_verified = bool(g.get("verified"))

    raw_addresses = g.get("addresses") if isinstance(g.get("addresses"), dict) else None
    addresses_items: list[dict] = []
    if raw_addresses and (raw_addresses.get("is_enabled") or (raw_addresses.get("count") or 0) > 0):
        addresses_items = fetch_community_addresses(client, gid)

    main_addr = (
        raw_addresses.get("main_address")
        if raw_addresses and isinstance(raw_addresses.get("main_address"), dict)
        else {}
    )
    first_addr = addresses_items[0] if addresses_items else {}

    city = (
        (g.get("city") or {}).get("title") if isinstance(g.get("city"), dict) else None
    ) or (
        (main_addr.get("city") or {}).get("title") if isinstance(main_addr.get("city"), dict) else None
    ) or first_addr.get("city")

    country = (
        (g.get("country") or {}).get("title") if isinstance(g.get("country"), dict) else None
    ) or (
        (main_addr.get("country") or {}).get("title") if isinstance(main_addr.get("country"), dict) else None
    ) or first_addr.get("country")

    phone = g.get("phone") or first_addr.get("phone")
    open_status = first_addr.get("open_status")

    profile_data = {
        "type": g.get("type"),
        "deactivated": g.get("deactivated"),
        "is_closed_code": is_closed_code,
        "privacy": _IS_CLOSED_MAP.get(is_closed_code, "Bilinmiyor"),
        "photo": photo_card,
        "photo_orig": photo_orig,
        "has_photo": bool(g.get("has_photo")),
        "cover_url": cover_url,
        "description": g.get("description") or None,
        "status": g.get("status") or None,
        "activity": g.get("activity") or None,
        "members_count": g.get("members_count"),
        "followers_count": g.get("members_count"),
        "verified": is_verified,
        "is_verified": is_verified,
        "trending": bool(g.get("trending")),
        "age_limits": _AGE_LIMITS_MAP.get(g.get("age_limits")),
        "wall_mode": _WALL_MAP.get(g.get("wall")),
        "can_see_all_posts": bool(g.get("can_see_all_posts")),
        "can_message": bool(g.get("can_message")),
        "phone": phone,
        "open_status": open_status,
        "site": g.get("site") or None,
        "wiki_page": g.get("wiki_page") or None,
        "fixed_post": g.get("fixed_post"),
        "main_album_id": g.get("main_album_id"),
        "main_section": g.get("main_section"),
        "city": city,
        "country": country,
        "addresses_count": (raw_addresses or {}).get("count") or len(addresses_items),
        "addresses_items": addresses_items,
        "place": g.get("place"),
        "contacts": contacts,
        "links": g.get("links") or [],
        "counters": counters,
        "market": g.get("market"),
        "action_button": g.get("action_button"),
        "clips_count": g.get("clips_count"),
        "narratives_count": g.get("narratives_count"),
        "video_live_count": g.get("video_live_count"),
        "vk_ticket": g.get("vk_ticket"),
        "public_date_label": g.get("public_date_label"),
        "start_date": g.get("start_date"),
        "finish_date": g.get("finish_date"),
    }

    return {
        "vk_owner_id": -gid,
        "screen_name": screen_name,
        "title": g.get("name") or f"club{gid}",
        "url": f"{site}/{screen_name}" if screen_name else f"{site}/club{gid}",
        "is_closed": is_closed_code > 0,
        "profile_data": profile_data,
    }


def fetch_community_members_page(
    client, group_id: int, offset: int = 0, count: int = 1000
) -> tuple[int | None, list[dict]]:
    """groups.getMembers çağrısını anonim token sınırlarına uyumlu sayfa boyutuyla yapar."""
    site = settings.vk_api_origin
    safe_count = max(1, min(int(count), 200))
    resp = client.call(
        "groups.getMembers",
        {
            "group_id": abs(int(group_id)),
            "offset": offset,
            "count": safe_count,
            "fields": "photo_200,screen_name",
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
                    "photo_url": item.get("photo_200"),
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


def fetch_community_media(client, group_id: int) -> dict:
    """Topluluğun fotoğraf ve video örneklerini çeker."""
    site = settings.vk_api_origin
    owner_id = -abs(int(group_id))
    extras: dict = {}

    try:
        p_resp = client.call(
            "photos.getAll",
            {"owner_id": owner_id, "offset": 0, "count": 10, "photo_sizes": 1},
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
                        "link": f"{site}/photo{owner_id}_{item.get('id')}",
                    }
                )
        extras["photos"] = {"accessible": True, "total": p_resp.get("count", 0), "sample": photos}
    except VkScraperError as exc:
        extras["photos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

    try:
        v_resp = client.call("video.get", {"owner_id": owner_id, "offset": 0, "count": 10})
        videos = [
            {
                "id": item.get("id"),
                "title": item.get("title") or "Video",
                "views": item.get("views"),
                "link": f"{site}/video{item.get('owner_id')}_{item.get('id')}",
            }
            for item in (v_resp.get("items") or [])
        ]
        extras["videos"] = {"accessible": True, "total": v_resp.get("count", 0), "sample": videos}
    except VkScraperError as exc:
        extras["videos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

    return extras


def fetch_community_members_page(
    client, group_id: int, offset: int = 0, count: int = 5
) -> tuple[int | None, list[dict]]:
    """Anonim token kısıtı nedeniyle offset göndermeden ve en fazla 5 üye ile ilk sayfayı çeker."""
    site = settings.vk_api_origin
    safe_count = max(1, min(int(count), 5))
    params: dict = {
        "group_id": abs(int(group_id)),
        "count": safe_count,
        "fields": "photo_200,screen_name",
    }
    if offset:
        params["offset"] = int(offset)

    resp = client.call("groups.getMembers", params)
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
                    "photo_url": item.get("photo_200"),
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

def search_communities(client, query: str, count: int = 8) -> list[dict]:
    """catalog.getSearchGroups ile anonim token üzerinden topluluk arar."""
    site = settings.vk_api_origin
    resp = client.call(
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
                "url": f"{site}/{screen_name}" if screen_name else f"{site}/club{gid}",
                "photo": g.get("photo_100") or g.get("photo_50"),
                "members_count": g.get("members_count"),
                "activity": g.get("activity"),
                "is_verified": bool(g.get("verified")),
            }
        )
    return results

