# app/scraper/parsers.py
from datetime import datetime, timezone
import html as html_lib
import re
from urllib.parse import urlparse

from app.core.config import settings
from pathlib import Path
import json

_VK_HOSTS = ("vk.com", "vk.ru", "vkontakte.ru")
_SCREEN_NAME_RE = re.compile(r"^[A-Za-z0-9_.]{2,32}$")
_NUMERIC_ALIAS_RE = re.compile(r"^(club|public|event)(\d{1,12})$", re.I)
_USER_ALIAS_RE = re.compile(r"^id(\d{1,12})$", re.I)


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


def parse_post(raw: dict, owner_id: int) -> dict:
    site = settings.vk_api_origin
    post_id = int(raw["id"])

    copy_history = raw.get("copy_history") or []
    repost = (
        copy_history[0]
        if isinstance(copy_history, list) and copy_history and isinstance(copy_history[0], dict)
        else None
    )

    own_text = raw.get("text")
    repost_text = repost.get("text") if repost else None
    chosen_text = own_text if isinstance(own_text, str) and own_text.strip() else repost_text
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
            try:
                import json
                import traceback
                from pathlib import Path

                # desktop = Path.home() / "Desktop"
                # target_dir = desktop if desktop.exists() else Path("/tmp")
                # debug_path = target_dir / "raw data.txt"

                debug_entry = {
                    "post_id": post_id,
                    "owner_id": owner_id,
                    "photo_body": body,
                    "raw_photo_att": att,
                }
                # with debug_path.open("a", encoding="utf-8") as f:
                #     f.write(f"=== POST {owner_id}_{post_id} ===\n")
                #     f.write(json.dumps(debug_entry, ensure_ascii=False, indent=2, default=str))
                #     f.write("\n\n")
            except Exception:
                print("Debug txt yazma hatası:\n", traceback.format_exc())

            sizes = body.get("sizes") or []
            orig = body.get("orig_photo") or {}

            valid_sizes = [
                s for s in sizes
                if isinstance(s, dict) and s.get("url")
            ]

            # Öncelik sırası: yüksek çözünürlüklü standart tipler
            preferred_order = ["w", "z", "y", "x", "r", "q", "p", "o", "m", "s"]
            order_map = {t: idx for idx, t in enumerate(preferred_order)}

            def size_score(s: dict) -> tuple:
                url = s.get("url", "")
                is_not_blurred = 1 if "blur=" not in url else 0
                s_type = s.get("type", "")
                # Bilinen net tiplerde sıraya göre yüksek puan, bilinmeyenlerde 0
                type_rank = (len(preferred_order) - order_map[s_type]) if s_type in order_map else 0
                area = (s.get("width") or 0) * (s.get("height") or 0)
                return (is_not_blurred, type_rank, area)

            best_size = max(valid_sizes, key=size_score, default=None)
            photo_url = best_size.get("url") if best_size else None

            # Hiç uygun size bulunamazsa orig_photo'ya düş (blur içermiyorsa veya mecbur kalınırsa)
            if not photo_url and isinstance(orig, dict) and orig.get("url"):
                photo_url = orig.get("url")

            if photo_url:
                item["url"] = photo_url


            # photo_url = orig.get("url") if isinstance(orig, dict) else None
            # if not photo_url and sizes:
            #     base_item = next(
            #         (s for s in sizes if isinstance(s, dict) and s.get("type") == "base" and s.get("url")),
            #         None,
            #     )
            #     if base_item:
            #         photo_url = base_item.get("url")
            #     else:
            #         best = max(
            #             (s for s in sizes if isinstance(s, dict) and s.get("url")),
            #             key=lambda s: (s.get("width", 0) or 0) * (s.get("height", 0) or 0),
            #             default={},
            #         )
            #         photo_url = best.get("url")

            # if photo_url:
            #     item["url"] = photo_url
        elif att_type == "link":
            item["url"] = body.get("url")
            item["title"] = body.get("title")
        elif att_type == "video":
            item["title"] = body.get("title")
            item["url"] = f"{site}/video{body.get('owner_id')}_{body.get('id')}"
        elif att_type == "doc":
            item["title"] = body.get("title")
            item["url"] = body.get("url")

        attachments.append(item)

    return {
        "vk_post_id": post_id,
        "url": f"{site}/wall{owner_id}_{post_id}",
        "text": clean_text or None,
        "published_at": published_at,
        "likes_count": int((raw.get("likes") or {}).get("count", 0)),
        "comments_count": int((raw.get("comments") or {}).get("count", 0)),
        "reposts_count": int((raw.get("reposts") or {}).get("count", 0)),
        "views_count": (raw.get("views") or {}).get("count"),
        "attachments": attachments,
    }


def parse_comment(
    raw: dict,
    profiles_map: dict[int, str] | None = None,
    groups_map: dict[int, str] | None = None,
    parent_vk_comment_id: int | None = None,
    thread_count: int = 0,
) -> dict:
    site = settings.vk_api_origin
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
    reply_to_vk_comment_id = int(raw_reply_comment) if raw_reply_comment is not None else None

    raw_reply_user = raw.get("reply_to_user")
    reply_to_vk_user_id = int(raw_reply_user) if raw_reply_user is not None else None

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
                best = max(sizes, key=lambda s: (s.get("width", 0), s.get("height", 0)))
                item["url"] = best.get("url")
        elif att_type == "link":
            item["url"] = body.get("url")
            item["title"] = body.get("title")
        elif att_type == "video":
            item["title"] = body.get("title")
            item["url"] = f"{site}/video{body.get('owner_id')}_{body.get('id')}"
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