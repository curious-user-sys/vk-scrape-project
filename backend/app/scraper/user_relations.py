# app/scraper/user_relations.py
from app.core.config import settings
from app.scraper.parsers import format_relative_label


def _fetch_users_into_cache(client, user_ids: set[int], users_cache: dict[int, dict]) -> None:
    """Eksik akraba kullanıcı ID'lerini VK'dan çekip önbelleğe ekler."""
    if not user_ids:
        return
    fetched_users = client.call(
        "users.get",
        {
            "user_ids": ",".join(str(i) for i in sorted(user_ids)),
            "fields": "screen_name,domain",
        },
    )
    if isinstance(fetched_users, list):
        for item in fetched_users:
            if isinstance(item, dict) and item.get("id") is not None:
                users_cache[int(item["id"])] = item


def _fetch_groups_into_cache(client, group_ids: set[int], groups_cache: dict[int, dict]) -> None:
    """Eksik kariyer topluluk ID'lerini VK'dan çekip önbelleğe ekler."""
    if not group_ids:
        return
    fetched_groups = client.call(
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


def _fetch_titles_into_cache(
    client, method: str, param_name: str, ids: set[int], cache: dict[int, str]
) -> None:
    """Şehir veya ülke ID'lerinin başlıklarını VK database metodundan çekip önbelleğe yazar."""
    if not ids:
        return
    fetched = client.call(
        method,
        {param_name: ",".join(str(i) for i in sorted(ids))},
    )
    if isinstance(fetched, list):
        for item in fetched:
            if isinstance(item, dict) and item.get("id") is not None and item.get("title"):
                cache[int(item["id"])] = str(item["title"])


def _build_enriched_relatives(
    raw_relatives: list[dict], users_cache: dict[int, dict], site: str
) -> list[dict]:
    """Akraba kayıtlarını kullanıcı önbelleğiyle isim ve URL ekleyerek zenginleştirir."""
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
        item["url"] = f"{site}/{slug}" if slug else None
        item["display"] = format_relative_label(r, users_cache, site)
        enriched_relatives.append(item)
    return enriched_relatives


def _build_enriched_career(
    raw_career: list[dict],
    groups_cache: dict[int, dict],
    cities_cache: dict[int, str],
    countries_cache: dict[int, str],
    site: str,
) -> list[dict]:
    """Kariyer kayıtlarını grup, şehir ve ülke önbellekleriyle zenginleştirir."""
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
            item["group_url"] = f"{site}/{g_slug}"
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
    return enriched_career


def enrich_user_relations(
    client,
    u: dict,
    site_url: str | None = None,
    known_users: dict[int, dict] | None = None,
    known_groups: dict[int, dict] | None = None,
    known_cities: dict[int, str] | None = None,
    known_countries: dict[int, str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """relatives ve career alanlarındaki ID'leri isim/URL ile zenginleştirir."""
    site = site_url or settings.vk_api_origin
    users_cache: dict[int, dict] = dict(known_users or {})
    groups_cache: dict[int, dict] = dict(known_groups or {})
    cities_cache: dict[int, str] = dict(known_cities or {})
    countries_cache: dict[int, str] = dict(known_countries or {})

    raw_relatives = [r for r in (u.get("relatives") or []) if isinstance(r, dict)]
    raw_career = [c for c in (u.get("career") or []) if isinstance(c, dict)]

    rel_ids = {
        int(r["id"])
        for r in raw_relatives
        if r.get("id") is not None and int(r["id"]) not in users_cache
    }
    _fetch_users_into_cache(client, rel_ids, users_cache)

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

    _fetch_groups_into_cache(client, group_ids, groups_cache)
    _fetch_titles_into_cache(client, "database.getCitiesById", "city_ids", city_ids, cities_cache)
    _fetch_titles_into_cache(client, "database.getCountriesById", "country_ids", country_ids, countries_cache)

    enriched_relatives = _build_enriched_relatives(raw_relatives, users_cache, site)
    enriched_career = _build_enriched_career(
        raw_career, groups_cache, cities_cache, countries_cache, site
    )

    return enriched_relatives, enriched_career
