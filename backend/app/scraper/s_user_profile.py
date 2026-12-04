from datetime import datetime, timezone
from app.scraper.parsers import VK_SITE, format_relative_label, parse_user_ref
from app.exceptions.exceptions import VkScraperError, VkNotFoundError

USER_FIELDS = (
    "activities,about,books,bdate,"
    "can_be_invited_group,can_post,can_see_all_posts,can_see_audio,"
    "can_send_friend_request,can_write_private_message,career,common_count,"
    "connections,contacts,city,crop_photo,domain,education,exports,"
    "followers_count,friend_status,has_photo,has_mobile,home_town,photo_100,"
    "photo_200,photo_200_orig,photo_400_orig,photo_50,sex,site,schools,"
    "screen_name,status,verified,games,interests,is_favorite,is_friend,"
    "is_hidden_from_feed,last_seen,maiden_name,military,movies,music,"
    "nickname,occupation,online,personal,photo_id,photo_max,photo_max_orig,"
    "quotes,relation,relatives,timezone,tv,universities,is_verified,"
    "can_access_closed,country,deactivated"
)

# def resolve_user(vk_client, raw_input: str) -> dict:
#     """VK kullanıcı profilini çözümler; açık/kapalı profil meta verilerini ve ek verileri döner."""
#     ref = parse_user_ref(raw_input)
#     user_id = ref["id"]
#     if user_id is None:
#         resolved = vk_client._call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
#         if not isinstance(resolved, dict) or not resolved.get("object_id"):
#             raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
#         if resolved.get("type") != "user":
#             raise ValueError("Girilen adres bir kişi değil, topluluk.")
#         user_id = int(resolved["object_id"])

#     users = vk_client._call("users.get", {"user_ids": user_id, "fields": USER_FIELDS})
#     if not isinstance(users, list) or not users:
#         raise VkNotFoundError(f"Kullanıcı bulunamadı: {user_id}")

#     u = users[0]
#     uid = int(u["id"])
#     screen_name = u.get("screen_name") or u.get("domain")
#     full_name = " ".join(p for p in (u.get("first_name"), u.get("last_name")) if p) or f"id{uid}"
#     last_seen = u.get("last_seen") if isinstance(u.get("last_seen"), dict) else {}
#     last_seen_iso = (
#         datetime.fromtimestamp(int(last_seen["time"]), tz=timezone.utc).isoformat()
#         if last_seen.get("time")
#         else None
#     )
#     sex_map = {1: "Kadın", 2: "Erkek"}
#     universities = [
#         " · ".join(
#             str(x)
#             for x in (uni.get("name"), uni.get("faculty_name"), uni.get("graduation"))
#             if x
#         )
#         for uni in (u.get("universities") or [])
#         if isinstance(uni, dict) and uni.get("name")
#     ]

#     relation_map = {
#         1: "Evli değil",
#         2: "İlişkisi var",
#         3: "Nişanlı",
#         4: "Evli",
#         5: "Her şey karmaşık",
#         6: "Aktif arayışta",
#         7: "Aşık",
#         8: "Medeni birliktelik",
#     }
#     langs = []
#     if isinstance(u.get("personal"), dict):
#         raw_langs = u["personal"].get("langs") or []
#         langs = [str(x) for x in raw_langs if x]

#     enriched_relatives, enriched_career = enrich_user_profile_relations(
#         vk_client,
#         u,
#         site_url=VK_SITE,
#     )
#     extras = fetch_user_extras(vk_client, uid)

#     profile_data = {
#         "first_name": u.get("first_name"),
#         "last_name": u.get("last_name"),
#         "nickname": u.get("nickname") or None,
#         "maiden_name": u.get("maiden_name") or None,
#         "photo": u.get("photo_max") or u.get("photo_200") or u.get("photo_100"),
#         "photo_50": u.get("photo_50"),
#         "photo_100": u.get("photo_100"),
#         "photo_200": u.get("photo_200"),
#         "photo_max": u.get("photo_max"),
#         "photo_base": u.get("photo_base"),
#         "photo_id": u.get("photo_id"),
#         "has_photo": bool(u.get("has_photo")),
#         "sex": sex_map.get(u.get("sex")),
#         "relation": relation_map.get(u.get("relation")),
#         "relation_partner": (u.get("relation_partner") or {}) if isinstance(u.get("relation_partner"), dict) else None,
#         "status": u.get("status") or None,
#         "about": u.get("about") or None,
#         "bdate": u.get("bdate") or None,
#         "city": (u.get("city") or {}).get("title") if isinstance(u.get("city"), dict) else None,
#         "country": (u.get("country") or {}).get("title") if isinstance(u.get("country"), dict) else None,
#         "home_town": u.get("home_town") or None,
#         "timezone": u.get("timezone"),
#         "followers_count": u.get("followers_count"),
#         "site": u.get("site") or None,
#         "occupation": (u.get("occupation") or {}).get("name") if isinstance(u.get("occupation"), dict) else None,
#         "occupation_type": (u.get("occupation") or {}).get("type") if isinstance(u.get("occupation"), dict) else None,
#         "career": enriched_career,
#         "military": u.get("military") if isinstance(u.get("military"), list) and u.get("military") else [],
#         "universities": universities,
#         "schools": u.get("schools") if isinstance(u.get("schools"), list) and u.get("schools") else [],
#         "relatives": enriched_relatives,
#         "languages": langs,
#         "personal": u.get("personal") if isinstance(u.get("personal"), dict) and u.get("personal") else None,
#         "interests": u.get("interests") or None,
#         "books": u.get("books") or None,
#         "tv": u.get("tv") or None,
#         "quotes": u.get("quotes") or None,
#         "games": u.get("games") or None,
#         "movies": u.get("movies") or None,
#         "activities": u.get("activities") or None,
#         "music": u.get("music") or None,
#         "can_post": bool(u.get("can_post")),
#         "can_see_all_posts": bool(u.get("can_see_all_posts")),
#         "can_write_private_message": bool(u.get("can_write_private_message")),
#         "can_send_friend_request": bool(u.get("can_send_friend_request")),
#         "friend_status": u.get("friend_status"),
#         "blacklisted": bool(u.get("blacklisted")),
#         "blacklisted_by_me": bool(u.get("blacklisted_by_me")),
#         "is_hidden_from_feed": bool(u.get("is_hidden_from_feed")),
#         "is_verified": bool(u.get("verified") or u.get("is_verified")),
#         "is_online": bool(u.get("online")),
#         "last_seen": last_seen_iso,
#         "can_access_closed": bool(u.get("can_access_closed")),
#         "accessible_fields": sorted(k for k, v in u.items() if v not in (None, "", [], {})),
#         "can_be_invited_group": u.get("can_be_invited_group"),
#         "can_see_audio": u.get("can_see_audio"),
#         "common_count": u.get("common_count"),
#         "connections": u.get("connections"),
#         "contacts": u.get("contacts"),
#         "crop_photo": u.get("crop_photo"),
#         "deactivated": u.get("deactivated"),
#         "domain": u.get("domain"),
#         "education": u.get("education"),
#         "exports": u.get("exports"),
#         "has_mobile": u.get("has_mobile"),
#         "is_closed": u.get("is_closed"),
#         "is_favorite": u.get("is_favorite"),
#         "is_friend": u.get("is_friend"),
#         "online": u.get("online"),
#         "photo_200_orig": u.get("photo_200_orig"),
#         "photo_400_orig": u.get("photo_400_orig"),
#         "photo_max_orig": u.get("photo_max_orig"),
#         "screen_name": u.get("screen_name"),
#         "verified": u.get("verified"),
#         "extras": extras,
#     }

#     return {
#         "source_type": "user",
#         "vk_owner_id": uid,
#         "screen_name": screen_name,
#         "title": full_name,
#         "url": f"{VK_SITE}/{screen_name}" if screen_name else f"{VK_SITE}/id{uid}",
#         "is_closed": bool(u.get("is_closed")),
#         "profile_data": profile_data,
#     }
# def fetch_user_extras(vk_client, user_id: int) -> dict:

#     """Açık/kapalı profil için takipçi, fotoğraf ve video erişimini test edip özet veriyi çeker."""
#     extras: dict = {}

#     # 1. Takipçiler (sayfalı çekim, varsayılan en fazla 500 kayıt)
#     try:
#         follower_items: list[dict] = []
#         followers_total: int | None = None
#         batch_size = 200
#         max_followers = 500
#         offset = 0

#         while offset < max_followers:
#             take = min(batch_size, max_followers - offset)
#             f_resp = vk_client._call(
#                 "users.getFollowers",
#                 {
#                     "user_id": user_id,
#                     "offset": offset,
#                     "count": take,
#                     "fields": "photo_50,screen_name",
#                 },
#             )
#             if followers_total is None and isinstance(f_resp, dict):
#                 followers_total = f_resp.get("count")

#             batch = (f_resp.get("items") or []) if isinstance(f_resp, dict) else []
#             if not batch:
#                 break

#             for item in batch:
#                 if isinstance(item, dict):
#                     uid = item.get("id")
#                     full_name = f"{item.get('first_name', '')} {item.get('last_name', '')}".strip()
#                     follower_items.append(
#                         {
#                             "id": uid,
#                             "name": full_name or f"id{uid}",
#                             "photo": item.get("photo_50"),
#                             "url": f"{VK_SITE}/{item.get('screen_name') or 'id' + str(uid)}",
#                         }
#                     )
#                 else:
#                     follower_items.append(
#                         {
#                             "id": item,
#                             "name": f"id{item}",
#                             "photo": None,
#                             "url": f"{VK_SITE}/id{item}",
#                         }
#                     )

#             if len(batch) < take:
#                 break
#             offset += len(batch)

#         extras["followers"] = {
#             "accessible": True,
#             "total": followers_total if followers_total is not None else len(follower_items),
#             "fetched": len(follower_items),
#             "items": follower_items,
#             "sample": follower_items[:10],
#         }
#     except VkScraperError as exc:
#         extras["followers"] = {
#             "accessible": False,
#             "total": None,
#             "fetched": 0,
#             "items": [],
#             "sample": [],
#             "error": str(exc),
#         }

#     # 2. Fotoğraflar
#     try:
#         p_resp = vk_client._call(
#             "photos.getAll",
#             {"owner_id": user_id, "offset": 0, "count": 10, "photo_sizes": 1},
#         )
#         photos = []
#         for item in (p_resp.get("items") or []):
#             sizes = item.get("sizes") or []
#             best = max(sizes, key=lambda s: (s.get("width", 0), s.get("height", 0))) if sizes else {}
#             if best.get("url"):
#                 photos.append(
#                     {
#                         "id": item.get("id"),
#                         "url": best["url"],
#                         "link": f"{VK_SITE}/photo{user_id}_{item.get('id')}",
#                     }
#                 )
#         extras["photos"] = {"accessible": True, "total": p_resp.get("count", 0), "sample": photos}
#     except VkScraperError as exc:
#         extras["photos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

#     # 3. Videolar
#     try:
#         v_resp = vk_client._call("video.get", {"owner_id": user_id, "offset": 0, "count": 10})
#         videos = [
#             {
#                 "id": item.get("id"),
#                 "title": item.get("title") or "Video",
#                 "views": item.get("views"),
#                 "link": f"{VK_SITE}/video{item.get('owner_id')}_{item.get('id')}",
#             }
#             for item in (v_resp.get("items") or [])
#         ]
#         extras["videos"] = {"accessible": True, "total": v_resp.get("count", 0), "sample": videos}
#     except VkScraperError as exc:
#         extras["videos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

#     # 4. Abonelikler (Topluluklar)
#     extras["subscriptions"] = fetch_user_subscribed_communities(vk_client, user_id)

#     return extras

def _fetch_user_media_and_subscriptions(vk_client, user_id: int) -> dict:
    """Takipçiler HARİÇ fotoğraf, video ve topluluk aboneliklerini çeker."""
    extras: dict = {}

    try:
        p_resp = vk_client._call(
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
                        "link": f"{VK_SITE}/photo{user_id}_{item.get('id')}",
                    }
                )
        extras["photos"] = {"accessible": True, "total": p_resp.get("count", 0), "sample": photos}
    except VkScraperError as exc:
        extras["photos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

    try:
        v_resp = vk_client._call("video.get", {"owner_id": user_id, "offset": 0, "count": 10})
        videos = [
            {
                "id": item.get("id"),
                "title": item.get("title") or "Video",
                "views": item.get("views"),
                "link": f"{VK_SITE}/video{item.get('owner_id')}_{item.get('id')}",
            }
            for item in (v_resp.get("items") or [])
        ]
        extras["videos"] = {"accessible": True, "total": v_resp.get("count", 0), "sample": videos}
    except VkScraperError as exc:
        extras["videos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

    extras["subscriptions"] = fetch_user_subscribed_communities(vk_client, user_id)
    return extras

def iter_resolve_user(vk_client, raw_input: str):
    """
    Kullanıcı verisini aşamalı yield eder:
    1) 'card'    -> temel kart bilgileri
    2) 'profile' -> zenginleştirilmiş profil alanları
    3) 'extras'  -> takipçiler hariç foto/video/abonelikler
    """
    ref = parse_user_ref(raw_input)
    user_id = ref["id"]
    if user_id is None:
        resolved = vk_client._call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
        if not isinstance(resolved, dict) or not resolved.get("object_id"):
            raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
        if resolved.get("type") != "user":
            raise ValueError("Girilen adres bir kişi değil, topluluk.")
        user_id = int(resolved["object_id"])

    users = vk_client._call("users.get", {"user_ids": user_id, "fields": USER_FIELDS})
    if not isinstance(users, list) or not users:
        raise VkNotFoundError(f"Kullanıcı bulunamadı: {user_id}")

    u = users[0]
    uid = int(u["id"])
    screen_name = u.get("screen_name") or u.get("domain")
    full_name = " ".join(p for p in (u.get("first_name"), u.get("last_name")) if p) or f"id{uid}"
    sex_map = {1: "Kadın", 2: "Erkek"}

    base_card = {
        "source_type": "user",
        "vk_owner_id": uid,
        "screen_name": screen_name,
        "title": full_name,
        "url": f"{VK_SITE}/{screen_name}" if screen_name else f"{VK_SITE}/id{uid}",
        "is_closed": bool(u.get("is_closed")),
        "profile_data": {
            "photo": u.get("photo_max") or u.get("photo_200") or u.get("photo_100"),
            "sex": sex_map.get(u.get("sex")),
            "city": (u.get("city") or {}).get("title") if isinstance(u.get("city"), dict) else None,
            "followers_count": u.get("followers_count"),
            "is_online": bool(u.get("online")),
            "is_verified": bool(u.get("verified") or u.get("is_verified")),
        },
    }
    yield {"stage": "card", "data": base_card}

    last_seen = u.get("last_seen") if isinstance(u.get("last_seen"), dict) else {}
    last_seen_iso = (
        datetime.fromtimestamp(int(last_seen["time"]), tz=timezone.utc).isoformat()
        if last_seen.get("time")
        else None
    )
    universities = [
        " · ".join(
            str(x)
            for x in (uni.get("name"), uni.get("faculty_name"), uni.get("graduation"))
            if x
        )
        for uni in (u.get("universities") or [])
        if isinstance(uni, dict) and uni.get("name")
    ]
    relation_map = {
        1: "Evli değil",
        2: "İlişkisi var",
        3: "Nişanlı",
        4: "Evli",
        5: "Her şey karmaşık",
        6: "Aktif arayışta",
        7: "Aşık",
        8: "Medeni birliktelik",
    }
    langs = []
    if isinstance(u.get("personal"), dict):
        raw_langs = u["personal"].get("langs") or []
        langs = [str(x) for x in raw_langs if x]

    enriched_relatives, enriched_career = enrich_user_profile_relations(
        vk_client,
        u,
        site_url=VK_SITE,
    )

    profile_data = {
        **base_card["profile_data"],
        "first_name": u.get("first_name"),
        "last_name": u.get("last_name"),
        "nickname": u.get("nickname") or None,
        "maiden_name": u.get("maiden_name") or None,
        "photo_50": u.get("photo_50"),
        "photo_100": u.get("photo_100"),
        "photo_200": u.get("photo_200"),
        "photo_max": u.get("photo_max"),
        "photo_base": u.get("photo_base"),
        "photo_id": u.get("photo_id"),
        "has_photo": bool(u.get("has_photo")),
        "relation": relation_map.get(u.get("relation")),
        "relation_partner": (u.get("relation_partner") or {}) if isinstance(u.get("relation_partner"), dict) else None,
        "status": u.get("status") or None,
        "about": u.get("about") or None,
        "bdate": u.get("bdate") or None,
        "country": (u.get("country") or {}).get("title") if isinstance(u.get("country"), dict) else None,
        "home_town": u.get("home_town") or None,
        "timezone": u.get("timezone"),
        "site": u.get("site") or None,
        "occupation": (u.get("occupation") or {}).get("name") if isinstance(u.get("occupation"), dict) else None,
        "occupation_type": (u.get("occupation") or {}).get("type") if isinstance(u.get("occupation"), dict) else None,
        "career": enriched_career,
        "military": u.get("military") if isinstance(u.get("military"), list) and u.get("military") else [],
        "universities": universities,
        "schools": u.get("schools") if isinstance(u.get("schools"), list) and u.get("schools") else [],
        "relatives": enriched_relatives,
        "languages": langs,
        "personal": u.get("personal") if isinstance(u.get("personal"), dict) and u.get("personal") else None,
        "interests": u.get("interests") or None,
        "books": u.get("books") or None,
        "tv": u.get("tv") or None,
        "quotes": u.get("quotes") or None,
        "games": u.get("games") or None,
        "movies": u.get("movies") or None,
        "activities": u.get("activities") or None,
        "music": u.get("music") or None,
        "can_post": bool(u.get("can_post")),
        "can_see_all_posts": bool(u.get("can_see_all_posts")),
        "can_write_private_message": bool(u.get("can_write_private_message")),
        "can_send_friend_request": bool(u.get("can_send_friend_request")),
        "friend_status": u.get("friend_status"),
        "blacklisted": bool(u.get("blacklisted")),
        "blacklisted_by_me": bool(u.get("blacklisted_by_me")),
        "is_hidden_from_feed": bool(u.get("is_hidden_from_feed")),
        "last_seen": last_seen_iso,
        "can_access_closed": bool(u.get("can_access_closed")),
        "accessible_fields": sorted(k for k, v in u.items() if v not in (None, "", [], {})),
        "can_be_invited_group": u.get("can_be_invited_group"),
        "can_see_audio": u.get("can_see_audio"),
        "common_count": u.get("common_count"),
        "connections": u.get("connections"),
        "contacts": u.get("contacts"),
        "crop_photo": u.get("crop_photo"),
        "deactivated": u.get("deactivated"),
        "domain": u.get("domain"),
        "education": u.get("education"),
        "exports": u.get("exports"),
        "has_mobile": u.get("has_mobile"),
        "is_closed": u.get("is_closed"),
        "is_favorite": u.get("is_favorite"),
        "is_friend": u.get("is_friend"),
        "online": u.get("online"),
        "photo_200_orig": u.get("photo_200_orig"),
        "photo_400_orig": u.get("photo_400_orig"),
        "photo_max_orig": u.get("photo_max_orig"),
        "verified": u.get("verified"),
    }
    yield {"stage": "profile", "data": {**base_card, "profile_data": profile_data}}

    extras = _fetch_user_media_and_subscriptions(vk_client, uid)
    yield {
        "stage": "extras",
        "data": {**base_card, "profile_data": {**profile_data, "extras": extras}},
    }

def resolve_user(vk_client, raw_input: str) -> dict:
    """Tüm aşamaları tüketip son profil sözlüğünü döner."""
    latest: dict = {}
    for event in iter_resolve_user(vk_client, raw_input):
        latest = event["data"]
    return latest

def fetch_user_subscribed_communities(
    vk_client, user_id: int, max_items: int = 200, page_size: int = 100
) -> dict:
    """Açık bir kullanıcının üye/abone olduğu toplulukları sayfalı çeker."""
    groups_list: list[dict] = []
    total: int | None = None
    offset = 0

    try:
        while len(groups_list) < max_items:
            take = min(page_size, max_items - len(groups_list))
            resp = vk_client._call(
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
                        "url": f"{VK_SITE}/{screen_name}" if screen_name else f"{VK_SITE}/club{gid}",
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

def fetch_user_followers_pageinated(
    vk_client, user_id: int, offset: int = 0, count: int = 200
) -> tuple[int | None, list[dict]]:
    """users.getFollowers çağrısını verilen offset ve count ile yapar."""
    resp = vk_client._call(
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
                    "profile_url": f"{VK_SITE}/{screen or f'id{uid_int}'}",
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
                    "profile_url": f"{VK_SITE}/id{uid_int}",
                }
            )

    return total, parsed

def enrich_user_profile_relations(
    vk_client,
    u: dict,
    site_url: str = VK_SITE,
    known_users: dict[int, dict] | None = None,
    known_groups: dict[int, dict] | None = None,
    known_cities: dict[int, str] | None = None,
    known_countries: dict[int, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """relatives ve career alanlarındaki ID'leri isim/URL ile zenginleştirir."""
    users_cache: dict[int, dict] = dict(known_users or {})
    groups_cache: dict[int, dict] = dict(known_groups or {})
    cities_cache: dict[int, str] = dict(known_cities or {})
    countries_cache: dict[int, str] = dict(known_countries or {})

    raw_relatives = [r for r in (u.get("relatives") or []) if isinstance(r, dict)]
    raw_career = [c for c in (u.get("career") or []) if isinstance(c, dict)]

    # 1. Eksik yakın kullanıcı ID'lerini topla ve toplu çek
    rel_ids = {
        int(r["id"])
        for r in raw_relatives
        if r.get("id") is not None and int(r["id"]) not in users_cache
    }
    if rel_ids:
        fetched_users = vk_client._call(
            "users.get",
            {
                "user_ids": ",".join(str(i) for i in sorted(rel_ids)),
                "fields": "screen_name,domain",
            },
        )
        if isinstance(fetched_users, list):
            for item in fetched_users:
                if isinstance(item, dict) and item.get("id") is not None:
                    users_cache[int(item["id"])] = item

    # 2. Eksik kariyer group_id, city_id ve country_id değerlerini topla
    group_ids = {
        int(c["group_id"])
        for c in raw_career
        if c.get("group_id") is not None and int(c["group_id"]) not in groups_cache
    }
    city_ids = {
        int(c["city_id"])
        for c in raw_career
        if c.get("city_id") is not None and int(c["city_id"]) not in cities_cache
    }
    country_ids = {
        int(c["country_id"])
        for c in raw_career
        if c.get("country_id") is not None and int(c["country_id"]) not in countries_cache
    }

    if isinstance(u.get("city"), dict) and u["city"].get("id") is not None and u["city"].get("title"):
        cities_cache[int(u["city"]["id"])] = str(u["city"]["title"])
    if isinstance(u.get("country"), dict) and u["country"].get("id") is not None and u["country"].get("title"):
        countries_cache[int(u["country"]["id"])] = str(u["country"]["title"])

    if group_ids:
        fetched_groups = vk_client._call(
            "groups.getById",
            {"group_ids": ",".join(str(i) for i in sorted(group_ids))},
        )
        group_list = (
            fetched_groups.get("groups")
            if isinstance(fetched_groups, dict)
            else fetched_groups
        )
        if isinstance(group_list, list):
            for g in group_list:
                if isinstance(g, dict) and g.get("id") is not None:
                    groups_cache[int(g["id"])] = g

    if city_ids:
        fetched_cities = vk_client._call(
            "database.getCitiesById",
            {"city_ids": ",".join(str(i) for i in sorted(city_ids))},
        )
        if isinstance(fetched_cities, list):
            for item in fetched_cities:
                if isinstance(item, dict) and item.get("id") is not None and item.get("title"):
                    cities_cache[int(item["id"])] = str(item["title"])

    if country_ids:
        fetched_countries = vk_client._call(
            "database.getCountriesById",
            {"country_ids": ",".join(str(i) for i in sorted(country_ids))},
        )
        if isinstance(fetched_countries, list):
            for item in fetched_countries:
                if isinstance(item, dict) and item.get("id") is not None and item.get("title"):
                    countries_cache[int(item["id"])] = str(item["title"])

    # 3. Zenginleştirilmiş dizileri oluştur
    enriched_relatives: list[dict] = []
    for r in raw_relatives:
        item = dict(r)
        uid = int(r["id"]) if r.get("id") is not None else None
        person = users_cache.get(uid, {}) if uid is not None else {}
        slug = person.get("screen_name") or person.get("domain") or (f"id{uid}" if uid else None)
        full_name = (
            " ".join(p for p in (person.get("first_name"), person.get("last_name")) if p).strip()
            or str(r.get("name") or "").strip()
            or None
        )
        item["name"] = full_name
        item["url"] = f"{site_url}/{slug}" if slug else None
        item["display"] = format_relative_label(r, users_cache, site_url)
        enriched_relatives.append(item)

    enriched_career: list[dict] = []
    for c in raw_career:
        item = dict(c)
        gid = int(c["group_id"]) if c.get("group_id") is not None else None
        cid = int(c["city_id"]) if c.get("city_id") is not None else None
        cnt_id = int(c["country_id"]) if c.get("country_id") is not None else None

        grp = groups_cache.get(gid, {}) if gid is not None else {}
        if grp.get("name"):
            item["group_name"] = grp["name"]
            g_slug = grp.get("screen_name") or f"club{gid}"
            item["group_url"] = f"{site_url}/{g_slug}"
        if cid is not None and cid in cities_cache:
            item["city_name"] = cities_cache[cid]
        if cnt_id is not None and cnt_id in countries_cache:
            item["country_name"] = countries_cache[cnt_id]

        parts = [
            p
            for p in (
                item.get("group_name") or item.get("company"),
                item.get("position"),
                item.get("city_name"),
                item.get("country_name"),
            )
            if p
        ]
        years = [str(y) for y in (item.get("from"), item.get("to")) if y]
        if years:
            parts.append("-".join(years))
        if parts:
            item["display"] = " · ".join(parts)

        enriched_career.append(item)

    return enriched_relatives, enriched_career

#