# app/scraper/vk_client.py
from datetime import datetime, timezone
import html as html_lib
import re
import threading
import time
from urllib.parse import urlparse

from curl_cffi import requests as cffi_requests

from app.core.config import settings
import json
from pathlib import Path


VK_API_BASE = "https://web.api.vk.ru"
VK_LOGIN_BASE = "https://login.vk.ru"
VK_SITE = "https://vk.com"
VK_ANONYMOUS_SCOPES = "audio_anonymous,video_anonymous,photos_anonymous,profile_anonymous"
VK_API_VERSION = "5.289"
POSTS_PER_PAGE = 20

_VK_HOSTS = ("vk.com", "vk.ru", "vkontakte.ru")
_SCREEN_NAME_RE = re.compile(r"^[A-Za-z0-9_.]{2,32}$")
_NUMERIC_ALIAS_RE = re.compile(r"^(club|public|event)(\d{1,12})$", re.I)

_API_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "origin": "https://vk.ru",
    "referer": "https://vk.ru/",
}

_ERR_TOKEN = {5}
_ERR_RATE = {6, 9, 29, 14}
_ERR_TRANSIENT = {1, 10}
_ERR_NOT_FOUND = {15, 18, 30, 113, 125, 203, 204, 220}


_USER_ALIAS_RE = re.compile(r"^id(\d{1,12})$", re.I)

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


class VkScraperError(Exception):
    """Temel VK hata sınıfı."""


class VkAuthError(VkScraperError):
    """Yetkilendirme hatası (süresiz tekrar denenmez)."""


class VkNotFoundError(VkScraperError):
    """Kaynak bulunamadı, gizli veya silinmiş (tekrar denenmez)."""


class VkTransientError(VkScraperError):
    """Geçici ağ / rate-limit / sunucu hatası (sınırlı retry yapılır)."""   


RAW_USERS_DIR = Path("/home/emre/Desktop/vk-scrape/outputs")


def save_raw_user_json(user_id: int, raw_user: dict) -> Path:
    RAW_USERS_DIR.mkdir(parents=True, exist_ok=True)

    target = RAW_USERS_DIR / f"{user_id}.json"

    payload = dict(raw_user)

    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                existing.update(payload)
                payload = existing
        except Exception:
            pass

    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Dosya kaydedildi: {target.resolve()}")

    return target

def format_relative_label(rel: dict, users_by_id: dict[int, dict], site_url: str) -> str:
    rel_type = str(rel.get("type") or rel.get("name") or "yakın").strip()
    raw_id = rel.get("id") or rel.get("user_id")

    if raw_id is None:
            return rel_type

    uid = int(raw_id)
    person = users_by_id.get(uid) or {}
    full_name = (
        " ".join(p for p in (person.get("first_name"), person.get("last_name")) if p).strip()
        or str(rel.get("name") or "").strip()
        or f"id{uid}"
    )
    slug = person.get("screen_name") or person.get("domain") or f"id{uid}"
    profile_url = f"{site_url}/{slug}"
    return f"{rel_type} · {profile_url} {full_name}"
    
def parse_community_ref(raw_input: str) -> dict:
    """Kullanıcı girdisini doğrular; rastgele URL'leri (SSRF) engeller."""
    value = (raw_input or "").strip()
    if not value:
        raise ValueError("Kaynak adresi boş olamaz.")

    if value.startswith("//"):
        value = "https:" + value
    elif re.match(r"^(m\.|www\.)?(vk\.com|vk\.ru)/", value, re.I):
        value = "https://" + value

    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if not any(host == h or host.endswith("." + h) for h in _VK_HOSTS):
            raise ValueError("Yalnızca vk.com veya vk.ru adresleri kabul edilir.")
        segment = parsed.path.strip("/").split("/")[0] if parsed.path.strip("/") else ""
    else:
        segment = value.lstrip("@")

    if not segment:
        raise ValueError("Geçerli bir VK topluluk kimliği veya URL'si girin.")

    if re.fullmatch(r"-?\d{1,12}", segment):
        num = abs(int(segment))
        if num == 0:
            raise ValueError("Geçersiz topluluk ID'si.")
        return {"id": num, "screen_name": None}

    alias = _NUMERIC_ALIAS_RE.match(segment)
    if alias:
        return {"id": int(alias.group(2)), "screen_name": None}

    if not _SCREEN_NAME_RE.match(segment):
        raise ValueError("Geçersiz VK topluluk adı veya bağlantısı.")

    return {"id": None, "screen_name": segment}

def parse_user_ref(raw_input: str) -> dict:
    """Kullanıcı URL'si, id<N>, sayısal ID veya screen_name doğrular."""
    value = (raw_input or "").strip()
    if not value:
        raise ValueError("Kişi adresi boş olamaz.")

    if value.startswith("//"):
        value = "https:" + value
    elif re.match(r"^(m\.|www\.)?(vk\.com|vk\.ru)/", value, re.I):
        value = "https://" + value

    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if not any(host == h or host.endswith("." + h) for h in _VK_HOSTS):
            raise ValueError("Yalnızca vk.com veya vk.ru adresleri kabul edilir.")
        segment = parsed.path.strip("/").split("/")[0] if parsed.path.strip("/") else ""
    else:
        segment = value.lstrip("@")

    if not segment:
        raise ValueError("Geçerli bir VK profil kimliği veya URL'si girin.")

    if re.fullmatch(r"\d{1,12}", segment):
        num = int(segment)
        if num == 0:
            raise ValueError("Geçersiz kullanıcı ID'si.")
        return {"id": num, "screen_name": None}

    alias = _USER_ALIAS_RE.match(segment)
    if alias:
        return {"id": int(alias.group(1)), "screen_name": None}

    if _NUMERIC_ALIAS_RE.match(segment):
        raise ValueError("Girilen adres bir topluluk; lütfen Topluluk panelinden ekleyin.")

    if not _SCREEN_NAME_RE.match(segment):
        raise ValueError("Geçersiz VK kullanıcı adı veya bağlantısı.")

    return {"id": None, "screen_name": segment}

class VkClient:
    def __init__(self, request_delay: float | None = None, max_retries: int | None = None):
        self.request_delay = settings.request_delay_seconds if request_delay is None else request_delay
        self.max_retries = settings.max_retries if max_retries is None else max_retries
        self._session = cffi_requests.Session(impersonate="chrome")
        self._token_lock = threading.Lock()
        self._token: str | None = None
        self._token_expires: float = 0.0

    def _mint_token(self) -> tuple[str, float]:
        
        try:
            resp = self._session.post(
                f"{settings.vk_login_base}/?act=get_anonym_token",
                data={
                    "client_id": settings.vk_app_id,
                    "client_secret": settings.vk_app_secret,
                    "scopes": VK_ANONYMOUS_SCOPES,
                    "version": 1,
                    "app_id": settings.vk_app_id,
                },
                headers=_API_HEADERS,
                timeout=30,
            )
        except Exception as exc:
            raise VkTransientError(f"Token isteği başarısız: {exc}") from exc

        if resp.status_code in (401, 403):
            raise VkAuthError(f"Anonim token reddedildi (HTTP {resp.status_code}).")
        if resp.status_code != 200:
            raise VkTransientError(f"Token sunucusu HTTP {resp.status_code} döndü.")

        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        token = (data or {}).get("access_token")
        if payload.get("type") != "okay" or not token:
            raise VkAuthError("Anonim token üretilemedi.")

        expires = float(data.get("expired_at") or (time.time() + 24 * 3600))
        return token, expires

    def _get_token(self, force: bool = False) -> str:
        with self._token_lock:
            if not force and self._token and time.time() < self._token_expires - 1800:
                return self._token
            self._token, self._token_expires = self._mint_token()
            return self._token

    def _call(self, method: str, params: dict) -> dict | list:
        clean_params = {k: v for k, v in params.items() if v is not None}
        token_refreshed = False

        for attempt in range(1, self.max_retries + 1):
            try:
                token = self._get_token()
                url = f"{settings.vk_api_base}/method/{method}?v={settings.vk_api_version}&client_id={settings.vk_app_id}"
                resp = self._session.post(
                    url,
                    data={**clean_params, "access_token": token},
                    headers=_API_HEADERS,
                    timeout=30,
                )

                if resp.status_code in (403, 429) or resp.status_code >= 500:
                    raise VkTransientError(f"HTTP {resp.status_code} ({method})")
                if resp.status_code != 200:
                    raise VkScraperError(f"Beklenmeyen HTTP {resp.status_code} ({method})")

                payload = resp.json()
                if "error" in payload:
                    err = payload["error"]
                    code = err.get("error_code")
                    msg = err.get("error_msg", "Bilinmeyen VK hatası")

                    if code in _ERR_TOKEN:
                        if not token_refreshed:
                            token_refreshed = True
                            self._get_token(force=True)
                            continue
                        raise VkAuthError(f"VK yetkilendirme hatası ({code}): {msg}")
                    if code in _ERR_NOT_FOUND:
                        raise VkNotFoundError(f"Erişilemeyen/bulunamayan kaynak ({code}): {msg}")
                    if code in _ERR_RATE or code in _ERR_TRANSIENT:
                        raise VkTransientError(f"VK geçici hata ({code}): {msg}")
                    raise VkScraperError(f"VK API hatası ({code}): {msg}")

                if self.request_delay > 0:
                    time.sleep(self.request_delay)
                return payload["response"]

            except (VkAuthError, VkNotFoundError):
                raise
            except (VkTransientError, Exception) as exc:
                if attempt == self.max_retries:
                    raise VkTransientError(f"{method} başarısız ({self.max_retries} deneme): {exc}") from exc
                time.sleep(2 * attempt)

        raise VkTransientError(f"{method} için maksimum deneme aşıldı.")

    def resolve_community(self, raw_input: str) -> dict:
        """Topluluk URL/ID'sini doğrular ve VK meta verilerini döner."""
        ref = parse_community_ref(raw_input)
        group_id = ref["id"]
        if group_id is None:
            resolved = self._call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
            if not isinstance(resolved, dict) or not resolved.get("object_id"):
                raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
            if resolved.get("type") == "user":
                raise ValueError("Girilen adres bir topluluk değil, kullanıcı profili.")
            group_id = int(resolved["object_id"])

        data = self._call("groups.getById", {"group_ids": group_id, "fields": "description,members_count,screen_name"})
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

    def resolve_user(self, raw_input: str) -> dict:
        """VK kullanıcı profilini çözümler; açık/kapalı profil meta verilerini döner."""
        ref = parse_user_ref(raw_input)
        user_id = ref["id"]
        if user_id is None:
            resolved = self._call("utils.resolveScreenName", {"screen_name": ref["screen_name"]})
            if not isinstance(resolved, dict) or not resolved.get("object_id"):
                raise VkNotFoundError(f"'{ref['screen_name']}' bulunamadı.")
            if resolved.get("type") != "user":
                raise ValueError("Girilen adres bir kişi değil, topluluk.")
            user_id = int(resolved["object_id"])

        users = self._call("users.get", {"user_ids": user_id, "fields": USER_FIELDS})
        if not isinstance(users, list) or not users:
            raise VkNotFoundError(f"Kullanıcı bulunamadı: {user_id}")

        u = users[0]
        
        uid = int(u["id"])
        save_raw_user_json(uid, u)

        uid = int(u["id"])
        screen_name = u.get("screen_name") or u.get("domain")
        full_name = " ".join(p for p in (u.get("first_name"), u.get("last_name")) if p) or f"id{uid}"
        last_seen = u.get("last_seen") if isinstance(u.get("last_seen"), dict) else {}
        last_seen_iso = (
            datetime.fromtimestamp(int(last_seen["time"]), tz=timezone.utc).isoformat()
            if last_seen.get("time")
            else None
        )
        sex_map = {1: "Kadın", 2: "Erkek"}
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

        enriched_relatives, enriched_career = self.enrich_user_profile_relations(
            self,
            u,
            site_url=VK_SITE,
        )

        

        profile_data = {
            "first_name": u.get("first_name"),
            "last_name": u.get("last_name"),
            "nickname": u.get("nickname") or None,
            "maiden_name": u.get("maiden_name") or None,
            "photo": u.get("photo_max") or u.get("photo_200") or u.get("photo_100"),
            "photo_50": u.get("photo_50"),
            "photo_100": u.get("photo_100"),
            "photo_200": u.get("photo_200"),
            "photo_max": u.get("photo_max"),
            "photo_base": u.get("photo_base"),
            "photo_id": u.get("photo_id"),
            "has_photo": bool(u.get("has_photo")),
            "sex": sex_map.get(u.get("sex")),
            "relation": relation_map.get(u.get("relation")),
            "relation_partner": (u.get("relation_partner") or {}) if isinstance(u.get("relation_partner"), dict) else None,
            "status": u.get("status") or None,
            "about": u.get("about") or None,
            "bdate": u.get("bdate") or None,
            "city": (u.get("city") or {}).get("title") if isinstance(u.get("city"), dict) else None,
            "country": (u.get("country") or {}).get("title") if isinstance(u.get("country"), dict) else None,
            "home_town": u.get("home_town") or None,
            "timezone": u.get("timezone"),
            "followers_count": u.get("followers_count"),
            "site": u.get("site") or None,
            "occupation": (u.get("occupation") or {}).get("name") if isinstance(u.get("occupation"), dict) else None,
            "occupation_type": (u.get("occupation") or {}).get("type") if isinstance(u.get("occupation"), dict) else None,
            #"career": u.get("career") if isinstance(u.get("career"), list) and u.get("career") else [],
            "career": enriched_career,
            "military": u.get("military") if isinstance(u.get("military"), list) and u.get("military") else [],
            "universities": universities,
            "schools": u.get("schools") if isinstance(u.get("schools"), list) and u.get("schools") else [],
            #"relatives": u.get("relatives") if isinstance(u.get("relatives"), list) and u.get("relatives") else [],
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
            "is_verified": bool(u.get("verified") or u.get("is_verified")),
            "is_online": bool(u.get("online")),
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
            "screen_name": u.get("screen_name"),
            "verified": u.get("verified"),
        }

        return {
            "source_type": "user",
            "vk_owner_id": uid,
            "screen_name": screen_name,
            "title": full_name,
            "url": f"{VK_SITE}/{screen_name}" if screen_name else f"{VK_SITE}/id{uid}",
            "is_closed": bool(u.get("is_closed")),
            "profile_data": profile_data,
        }

    def fetch_user_extras(self, user_id: int) -> dict:
        """Açık/kapalı profil için takipçi, fotoğraf ve video erişimini test edip özet veriyi çeker."""
        extras: dict = {}
 
        # 1. Takipçiler (sayfalı çekim, varsayılan en fazla 500 kayıt)
        try:
            follower_items: list[dict] = []
            followers_total: int | None = None
            batch_size = 200
            max_followers = 500
            offset = 0

            while offset < max_followers:
                take = min(batch_size, max_followers - offset)
                f_resp = self._call(
                    "users.getFollowers",
                    {
                        "user_id": user_id,
                        "offset": offset,
                        "count": take,
                        "fields": "photo_50,screen_name",
                    },
                )
                if followers_total is None and isinstance(f_resp, dict):
                    followers_total = f_resp.get("count")

                batch = (f_resp.get("items") or []) if isinstance(f_resp, dict) else []
                if not batch:
                    break

                for item in batch:
                    if isinstance(item, dict):
                        uid = item.get("id")
                        full_name = f"{item.get('first_name', '')} {item.get('last_name', '')}".strip()
                        follower_items.append(
                            {
                                "id": uid,
                                "name": full_name or f"id{uid}",
                                "photo": item.get("photo_50"),
                                "url": f"{VK_SITE}/{item.get('screen_name') or 'id' + str(uid)}",
                            }
                        )
                    else:
                        follower_items.append(
                            {
                                "id": item,
                                "name": f"id{item}",
                                "photo": None,
                                "url": f"{VK_SITE}/id{item}",
                            }
                        )

                if len(batch) < take:
                    break
                offset += len(batch)

            extras["followers"] = {
                "accessible": True,
                "total": followers_total if followers_total is not None else len(follower_items),
                "fetched": len(follower_items),
                "items": follower_items,
                "sample": follower_items[:10],
            }
        except VkScraperError as exc:
            extras["followers"] = {
                "accessible": False,
                "total": None,
                "fetched": 0,
                "items": [],
                "sample": [],
                "error": str(exc),
            }

        # 2. Fotoğraflar
        try:
            p_resp = self._call(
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

        # 3. Videolar
        try:
            v_resp = self._call("video.get", {"owner_id": user_id, "offset": 0, "count": 10})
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
        except VkScraperError as exc :
            extras["videos"] = {"accessible": False, "total": None, "sample": [], "reason": str(exc)}

        # 4. Abonelikler (Topluluklar)
        extras["subscriptions"] = self.fetch_user_subscriptions_groups(user_id)

        return extras

    @staticmethod
    def enrich_user_profile_relations(
        vk_client,
        u: dict,
        site_url: str = "https://vk.ru",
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
   
    def fetch_wall_posts(self, vk_owner_id: int, limit: int = 100) -> list[dict]:
        """Sayfalı olarak en fazla `limit` güncel gönderi çeker."""
        collected: list[dict] = []
        offset = 0

        while len(collected) < limit:
            count = min(POSTS_PER_PAGE, limit - len(collected))
            resp = self._call("wall.get", {"owner_id": vk_owner_id, "offset": offset, "count": count})
            items = resp.get("items") or []
            if not items:
                break

            for raw in items:
                collected.append(self._parse_post(raw, vk_owner_id))

            offset += len(items)
            total = resp.get("count")
            if len(items) < count or (total is not None and offset >= int(total)):
                break

        return collected

    def fetch_user_subscriptions_groups(
        self, user_id: int, max_items: int = 200, page_size: int = 100
    ) -> dict:
        """Açık bir kullanıcının üye/abone olduğu toplulukları sayfalı çeker."""
        groups_list: list[dict] = []
        total: int | None = None
        offset = 0

        try:
            while len(groups_list) < max_items:
                take = min(page_size, max_items - len(groups_list))
                resp = self._call(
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

    @staticmethod
    def _parse_post(raw: dict, owner_id: int) -> dict:
        post_id = int(raw["id"])

        copy_history = raw.get("copy_history") or []
        repost = (
            copy_history[0]
            if isinstance(copy_history, list) and copy_history and isinstance(copy_history[0], dict)
            else None
        )

        own_text = raw.get("text")
        repost_text = repost.get("text") if repost else None
        chosen_text = (
            own_text
            if isinstance(own_text, str) and own_text.strip()
            else repost_text
        )
        clean_text = html_lib.unescape(chosen_text).strip() if isinstance(chosen_text, str) else None

        ts = raw.get("date")
        published_at = (
            datetime.fromtimestamp(int(ts), tz=timezone.utc)
            if ts
            else datetime.now(timezone.utc)
        )

        raw_attachments = raw.get("attachments")
        if not raw_attachments and repost:
            raw_attachments = repost.get("attachments") or []

        attachments = []
        for att in raw_attachments or []:
            att_type = att.get("type") if isinstance(att, dict) else None
            body = att.get(att_type) if isinstance(att, dict) and att_type else None
            if not isinstance(body, dict):
                continue

            item = {"type": att_type}
            if att_type == "photo":
                orig = body.get("orig_photo") or {}
                sizes = body.get("sizes") or []

                photo_url = orig.get("url") if isinstance(orig, dict) else None
                if not photo_url and sizes:
                    base_item = next(
                        (s for s in sizes if isinstance(s, dict) and s.get("type") == "base" and s.get("url")),
                        None,
                    )
                    if base_item:
                        photo_url = base_item.get("url")
                    else:
                        best = max(
                            (s for s in sizes if isinstance(s, dict) and s.get("url")),
                            key=lambda s: (s.get("width", 0) or 0) * (s.get("height", 0) or 0),
                            default={},
                        )
                        photo_url = best.get("url")

                if photo_url:
                    item["url"] = photo_url
            elif att_type == "link":
                item["url"] = body.get("url")
                item["title"] = body.get("title")
            elif att_type == "video":
                item["title"] = body.get("title")
                item["url"] = f"{VK_SITE}/video{body.get('owner_id')}_{body.get('id')}"
            elif att_type == "doc":
                item["title"] = body.get("title")
                item["url"] = body.get("url")

            attachments.append(item)

        return {
            "vk_post_id": post_id,
            "url": f"{VK_SITE}/wall{owner_id}_{post_id}",
            "text": clean_text or None,
            "published_at": published_at,
            "likes_count": int((raw.get("likes") or {}).get("count", 0)),
            "comments_count": int((raw.get("comments") or {}).get("count", 0)),
            "reposts_count": int((raw.get("reposts") or {}).get("count", 0)),
            "views_count": (raw.get("views") or {}).get("count"),
            "attachments": attachments,
        }

    def search_communities(self, query: str, count: int = 8) -> list[dict]:
        """catalog.getSearchGroups ile anonim token üzerinden topluluk arar."""
        resp = self._call(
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

    def fetch_all_followers_page(
        self, user_id: int, offset: int = 0, count: int = 200
    ) -> tuple[int | None, list[dict]]:
        """users.getFollowers çağrısını verilen offset ve count ile yapar."""
        resp = self._call(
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

    @staticmethod
    def _parse_comment(
        raw: dict,
        profiles_map: dict[int, str] | None = None,
        groups_map: dict[int, str] | None = None,
        parent_vk_comment_id: int | None = None,
        thread_count: int = 0,
    ) -> dict:
        
        profiles = profiles_map or {}
        groups = groups_map or {}

        vk_comment_id = int(raw["id"])
        raw_from_id = raw.get("from_id")
        from_id = int(raw_from_id) if raw_from_id is not None else None

        author_name: str | None = None
        if from_id is not None:
            if from_id > 0:
                author_name = profiles.get(from_id) or f"id{from_id}"
            elif from_id < 0:
                gid = abs(from_id)
                author_name = groups.get(gid) or f"club{gid}"

        raw_text = raw.get("text")
        clean_text = html_lib.unescape(raw_text).strip() if isinstance(raw_text, str) else None

        ts = raw.get("date")
        published_at = (
            datetime.fromtimestamp(int(ts), tz=timezone.utc)
            if ts
            else datetime.now(timezone.utc)
        )

        raw_reply_comment = raw.get("reply_to_comment")
        reply_to_vk_comment_id = (
            int(raw_reply_comment) if raw_reply_comment is not None else None
        )

        raw_reply_user = raw.get("reply_to_user")
        reply_to_vk_user_id = (
            int(raw_reply_user) if raw_reply_user is not None else None
        )

        attachments: list[dict] = []
        for att in raw.get("attachments") or []:
            att_type = att.get("type")
            body = att.get(att_type) if isinstance(att, dict) and att_type else None
            if not isinstance(body, dict):
                continue
            item: dict = {"type": att_type}
            if att_type == "photo":
                sizes = body.get("sizes") or []
                if sizes:
                    best = max(
                        sizes, key=lambda s: (s.get("width", 0), s.get("height", 0))
                    )
                    item["url"] = best.get("url")
            elif att_type == "link":
                item["url"] = body.get("url")
                item["title"] = body.get("title")
            elif att_type == "video":
                item["title"] = body.get("title")
                item["url"] = f"{VK_SITE}/video{body.get('owner_id')}_{body.get('id')}"
            elif att_type == "doc":
                item["title"] = body.get("title")
                item["url"] = body.get("url")
            attachments.append(item)

        return {
            "vk_comment_id": vk_comment_id,
            "parent_vk_comment_id": parent_vk_comment_id,
            "reply_to_vk_comment_id": reply_to_vk_comment_id,
            "reply_to_vk_user_id": reply_to_vk_user_id,
            "from_id": from_id,
            "author_name": author_name,
            "text": clean_text or None,
            "published_at": published_at,
            "likes_count": int((raw.get("likes") or {}).get("count", 0)),
            "attachments": attachments,
            "thread_count": int(thread_count),
        }

    def fetch_post_comments(
        self,
        owner_id: int,
        post_id: int,
        offset: int = 0,
        count: int = 10,
        thread_items_count: int = 10,
    ) -> dict:
        """Gönderi yorumlarını sayfalı çeker; varsa alt yorumları (thread) da dahil eder."""
        resp = self._call(
            "wall.getComments",
            {
                "owner_id": owner_id,
                "post_id": post_id,
                "offset": offset,
                "count": count,
                "thread_items_count": thread_items_count,
                "extended": 1,
            },
        )

        if not isinstance(resp, dict):
            return {
                "total_count": 0,
                "current_level_count": 0,
                "comments": [],
                "flat_comments": [],
            }

        profiles_map: dict[int, str] = {}
        for p in resp.get("profiles") or []:
            pid = p.get("id")
            if pid is not None:
                full_name = " ".join(
                    part for part in (p.get("first_name"), p.get("last_name")) if part
                )
                profiles_map[int(pid)] = full_name or f"id{pid}"

        groups_map: dict[int, str] = {}
        for g in resp.get("groups") or []:
            gid = g.get("id")
            if gid is not None:
                groups_map[int(gid)] = g.get("name") or f"club{gid}"

        raw_items = resp.get("items") or []
        comments_tree: list[dict] = []
        flat_comments: list[dict] = []

        for raw_top in raw_items:
            top_id = int(raw_top["id"])
            thread_obj = raw_top.get("thread") if isinstance(raw_top.get("thread"), dict) else {}
            reported_thread_count = int(thread_obj.get("count", 0))
            raw_thread_items = list(thread_obj.get("items") or [])

            # Bir yorumun altında 10'dan fazla alt yorum varsa kalanları comment_id ile çek
            seen_thread_ids = {int(item["id"]) for item in raw_thread_items if item.get("id") is not None}
            if reported_thread_count > len(raw_thread_items):
                extra_offset = len(raw_thread_items)
                while extra_offset < reported_thread_count:
                    thread_resp = self._call(
                        "wall.getComments",
                        {
                            "owner_id": owner_id,
                            "post_id": post_id,
                            "comment_id": top_id,
                            "offset": extra_offset,
                            "count": 100,
                            "extended": 1,
                        },
                    )
                    if not isinstance(thread_resp, dict):
                        break

                    for p in thread_resp.get("profiles") or []:
                        pid = p.get("id")
                        if pid is not None and int(pid) not in profiles_map:
                            full_name = " ".join(
                                part for part in (p.get("first_name"), p.get("last_name")) if part
                            )
                            profiles_map[int(pid)] = full_name or f"id{pid}"

                    for g in thread_resp.get("groups") or []:
                        gid = g.get("id")
                        if gid is not None and int(gid) not in groups_map:
                            groups_map[int(gid)] = g.get("name") or f"club{gid}"

                    extra_batch = thread_resp.get("items") or []
                    if not extra_batch:
                        break

                    for item in extra_batch:
                        iid = item.get("id")
                        if iid is not None and int(iid) not in seen_thread_ids:
                            seen_thread_ids.add(int(iid))
                            raw_thread_items.append(item)

                    if len(extra_batch) < 100:
                        break
                    extra_offset += len(extra_batch)

            parsed_top = self._parse_comment(
                raw_top,
                profiles_map=profiles_map,
                groups_map=groups_map,
                parent_vk_comment_id=None,
                thread_count=reported_thread_count,
            )

            parsed_replies: list[dict] = []
            for raw_reply in raw_thread_items:
                parsed_reply = self._parse_comment(
                    raw_reply,
                    profiles_map=profiles_map,
                    groups_map=groups_map,
                    parent_vk_comment_id=top_id,
                    thread_count=0,
                )
                parsed_replies.append(parsed_reply)
                flat_comments.append(parsed_reply)

            flat_comments.append(parsed_top)
            parsed_top_with_replies = {**parsed_top, "replies": parsed_replies}
            comments_tree.append(parsed_top_with_replies)

        return {
            "total_count": int(resp.get("count", len(raw_items))),
            "current_level_count": int(resp.get("current_level_count", len(raw_items))),
            "comments": comments_tree,
            "flat_comments": flat_comments,
        }