# app/scraper/user.py
from datetime import datetime, timezone

from app.core.config import settings
from app.exceptions.exceptions import VkNotFoundError
from app.scraper.parsers import parse_user_ref
from app.scraper.user_extras import (
    _fetch_user_media_and_subscriptions,
    fetch_user_followers_page,
    fetch_user_subscriptions,
)
from app.scraper.user_relations import enrich_user_relations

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

SEX_LABELS = {1: "Kadın", 2: "Erkek"}
RELATION_LABELS = {
    1: "Evli değil",
    2: "İlişkisi var",
    3: "Nişanlı",
    4: "Evli",
    5: "Her şey karmaşık",
    6: "Aktif arayışta",
    7: "Aşık",
    8: "Medeni birliktelik",
}


def _resolve_user_id(client, ref: dict) -> int:
    """Ayrıştırılmış referanstan sayısal VK kullanıcı ID'sini çözer."""
    user_id = ref["id"]
    if user_id is None:
        resolved = client.call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
        if not isinstance(resolved, dict) or not resolved.get("object_id"):
            raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
        if resolved.get("type") != "user":
            raise ValueError("Girilen adres bir kişi değil, topluluk.")
        user_id = int(resolved["object_id"])
    return user_id


def _fetch_raw_user(client, user_id: int) -> dict:
    """VK users.get ile ham kullanıcı nesnesini çeker."""
    users = client.call("users.get", {"user_ids": user_id, "fields": USER_FIELDS})
    if not isinstance(users, list) or not users:
        raise VkNotFoundError(f"Kullanıcı bulunamadı: {user_id}")
    return users[0]


def _build_base_card(u: dict, site: str) -> dict:
    """Ham VK kullanıcı sözlüğünden temel kart sözlüğünü üretir."""
    uid = int(u["id"])
    screen_name = u.get("screen_name") or u.get("domain")
    full_name = " ".join(p for p in (u.get("first_name"), u.get("last_name")) if p) or f"id{uid}"

    return {
        "source_type": "user",
        "vk_owner_id": uid,
        "screen_name": screen_name,
        "title": full_name,
        "url": f"{site}/{screen_name}" if screen_name else f"{site}/id{uid}",
        "is_closed": bool(u.get("is_closed")),
        "profile_data": {
            "photo": u.get("photo_max") or u.get("photo_200") or u.get("photo_100"),
            "sex": SEX_LABELS.get(u.get("sex")),
            "city": (u.get("city") or {}).get("title") if isinstance(u.get("city"), dict) else None,
            "followers_count": u.get("followers_count"),
            "is_online": bool(u.get("online")),
            "is_verified": bool(u.get("verified") or u.get("is_verified")),
        },
    }


def _build_profile_data(client, u: dict, base_card: dict, site: str) -> dict:
    """Ham kullanıcı verisinden zenginleştirilmiş `profile_data` sözlüğünü üretir."""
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
    langs = []
    if isinstance(u.get("personal"), dict):
        raw_langs = u["personal"].get("langs") or []
        langs = [str(x) for x in raw_langs if x]

    enriched_relatives, enriched_career = enrich_user_relations(client, u, site_url=site)

    return {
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
        "relation": RELATION_LABELS.get(u.get("relation")),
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


def iter_resolve_user(client, raw_input: str):
    """
    Kullanıcı verisini aşamalı yield eder:
    1) 'card'    -> temel kart bilgileri
    2) 'profile' -> zenginleştirilmiş profil alanları
    3) 'extras'  -> takipçiler hariç foto/video/abonelikler
    """
    site = settings.vk_api_origin
    ref = parse_user_ref(raw_input)
    user_id = _resolve_user_id(client, ref)
    u = _fetch_raw_user(client, user_id)
    uid = int(u["id"])

    base_card = _build_base_card(u, site)
    yield {"stage": "card", "data": base_card}

    profile_data = _build_profile_data(client, u, base_card, site)
    yield {"stage": "profile", "data": {**base_card, "profile_data": profile_data}}

    extras = _fetch_user_media_and_subscriptions(client, uid)
    yield {
        "stage": "extras",
        "data": {**base_card, "profile_data": {**profile_data, "extras": extras}},
    }


def resolve_user(client, raw_input: str) -> dict:
    """Tüm aşamaları tüketip son profil sözlüğünü döner."""
    latest: dict = {}
    for event in iter_resolve_user(client, raw_input):
        latest = event["data"]
    return latest
