# app/scraper/vk_client.py
import threading
import time
from curl_cffi import requests as cffi_requests
from app.core.config import settings
from app.scraper.parsers import (   
    parse_comment,
    parse_community_ref,
    parse_post,
)
from app.scraper import user_profile
from app.exceptions.exceptions import VkScraperError, VkAuthError, VkNotFoundError, VkTransientError

VK_API_BASE = "https://web.api.vk.ru"
VK_LOGIN_BASE = "https://login.vk.ru"
VK_SITE = "https://vk.ru"
VK_ANONYMOUS_SCOPES = "audio_anonymous,video_anonymous,photos_anonymous,profile_anonymous"
VK_API_VERSION = "5.289"
POSTS_PER_PAGE = 20

_API_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "origin": "https://vk.ru",
    "referer": "https://vk.ru/",
}

_ERR_TOKEN = {5}
_ERR_RATE = {6, 9, 29, 14}
_ERR_TRANSIENT = {1, 10}
_ERR_NOT_FOUND = {15, 18, 30, 113, 125, 203, 204, 220}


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
        return user_profile.resolve_user(self, raw_input)

    def fetch_user_extras(self, user_id: int) -> dict:
        return user_profile.fetch_user_extras(self, user_id)
   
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
                collected.append(parse_post(raw, vk_owner_id))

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
    def _merge_comment_entities(
        resp: dict,
        profiles_map: dict[int, str],
        groups_map: dict[int, str],
    ) -> None:
        """Yanıttaki profil ve topluluk isimlerini mevcut haritalara işler."""
        for p in resp.get("profiles") or []:
            pid = p.get("id")
            if pid is not None and int(pid) not in profiles_map:
                full_name = " ".join(
                    part for part in (p.get("first_name"), p.get("last_name")) if part
                )
                profiles_map[int(pid)] = full_name or f"id{pid}"

        for g in resp.get("groups") or []:
            gid = g.get("id")
            if gid is not None and int(gid) not in groups_map:
                groups_map[int(gid)] = g.get("name") or f"club{gid}"

    def _fetch_remaining_thread_items(
        self,
        owner_id: int,
        post_id: int,
        top_comment_id: int,
        initial_items: list[dict],
        reported_thread_count: int,
        profiles_map: dict[int, str],
        groups_map: dict[int, str],
    ) -> list[dict]:
        """Bir yorumun satır içi gelen alt yorumlarından fazlasını sayfalı çeker."""
        thread_items = list(initial_items)
        if reported_thread_count <= len(thread_items):
            return thread_items

        seen_ids = {
            int(item["id"])
            for item in thread_items
            if isinstance(item, dict) and item.get("id") is not None
        }
        extra_offset = len(thread_items)

        while extra_offset < reported_thread_count:
            thread_resp = self._call(
                "wall.getComments",
                {
                    "owner_id": owner_id,
                    "post_id": post_id,
                    "comment_id": top_comment_id,
                    "offset": extra_offset,
                    "count": 100,
                    "extended": 1,
                },
            )
            if not isinstance(thread_resp, dict):
                break

            self._merge_comment_entities(thread_resp, profiles_map, groups_map)

            extra_batch = thread_resp.get("items") or []
            if not extra_batch:
                break

            for item in extra_batch:
                iid = item.get("id") if isinstance(item, dict) else None
                if iid is not None and int(iid) not in seen_ids:
                    seen_ids.add(int(iid))
                    thread_items.append(item)

            if len(extra_batch) < 100:
                break
            extra_offset += len(extra_batch)

        return thread_items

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
                "need_likes": 1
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
        groups_map: dict[int, str] = {}
        self._merge_comment_entities(resp, profiles_map, groups_map)

        raw_items = resp.get("items") or []
        comments_tree: list[dict] = []
        flat_comments: list[dict] = []

        for raw_top in raw_items:
            top_id = int(raw_top["id"])
            thread_obj = raw_top.get("thread") if isinstance(raw_top.get("thread"), dict) else {}
            reported_thread_count = int(thread_obj.get("count", 0))

            raw_thread_items = self._fetch_remaining_thread_items(
                owner_id=owner_id,
                post_id=post_id,
                top_comment_id=top_id,
                initial_items=list(thread_obj.get("items") or []),
                reported_thread_count=reported_thread_count,
                profiles_map=profiles_map,
                groups_map=groups_map,
            )

            parsed_top = parse_comment(
                raw_top,
                profiles_map=profiles_map,
                groups_map=groups_map,
                parent_vk_comment_id=None,
                thread_count=reported_thread_count,
            )

            parsed_replies: list[dict] = []
            for raw_reply in raw_thread_items:
                parsed_reply = parse_comment(
                    raw_reply,
                    profiles_map=profiles_map,
                    groups_map=groups_map,
                    parent_vk_comment_id=top_id,
                    thread_count=0,
                )
                parsed_replies.append(parsed_reply)
                flat_comments.append(parsed_reply)

            flat_comments.append(parsed_top)
            comments_tree.append({**parsed_top, "replies": parsed_replies})

        return {
            "total_count": int(resp.get("count", len(raw_items))),
            "current_level_count": int(resp.get("current_level_count", len(raw_items))),
            "comments": comments_tree,
            "flat_comments": flat_comments,
        }
