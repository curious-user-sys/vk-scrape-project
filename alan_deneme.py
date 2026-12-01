import csv
import json
from datetime import datetime, timezone
from pathlib import Path
import random
import time
from curl_cffi import requests

TOKEN = (
    "anonym.eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJhbm9ueW1faWQiOjgxODUyNDkwNCwiYXBwX2lkIjo2Mjg3NDg3LCJpYXQiOjE3OTYwNDY5NTYs"
    "ImlzX3ZlcmlmaWVkIjpmYWxzZSwiZXhwIjoxNzk2MTMzMzU2LCJzaWduZWRfdGltZSI6bnVsbCw"
    "iYW5vbnltX2lkX2xvbmciOjkxMDg3ODMxNDIxOTIzODM3NjksInNjb3BlIjo3ODgxMjk5MzQ3ODk4MzY4fQ."
    "eRbARa3PoQTaP2YQjqmSZuyLlFUcZPuZmLSmFqhx42w"
)
BASE = "https://web.api.vk.ru"
API_VERSION = "5.289"
CLIENT_ID = "6287487"

HEADERS = {
    "accept": "application/json, text/plain, */*",
    "origin": "https://vk.ru",
    "referer": "https://vk.ru/",
}

USERS_GET_FIELDS = (
    "about,activities,bdate,blacklisted,blacklisted_by_me,books,"
    "can_be_invited_group,can_post,can_see_all_posts,can_see_audio,"
    "can_send_friend_request,can_write_private_message,career,city,"
    "common_count,connections,contacts,crop_photo,domain,education,"
    "exports,followers_count,friend_status,games,has_mobile,has_photo,"
    "home_town,interests,is_favorite,is_friend,is_hidden_from_feed,"
    "last_seen,maiden_name,military,movies,music,nickname,occupation,"
    "online,personal,photo_100,photo_200,photo_200_orig,photo_400_orig,"
    "photo_50,photo_id,photo_max,photo_max_orig,quotes,relation,"
    "relatives,schools,screen_name,sex,site,status,timezone,tv,"
    "universities,verified,is_verified"
)

FOLLOWERS_FIELDS = "bdate,city,domain,followers_count,occupation,online,screen_name,sex,verified"
SUBSCRIPTIONS_FIELDS = "description,members_count,screen_name,type,verified"
WALL_EXTENDED_FIELDS = "bdate,city,domain,occupation,screen_name,sex,verified"

# Her kombinasyondan toplanacak aktif (deactivated olmayan) kayıt sayısı
TARGET_PER_BUCKET = 10
ID_MIN = 1
ID_MAX = 50_000_000

TRACKED_BUCKETS = [
    "is_closed=True | can_access_closed=False",
    "is_closed=False | can_access_closed=True",
]

SESSION = requests.Session(impersonate="chrome")


def call_vk(method: str, params: dict, delay: float = 0.45) -> dict:
    """VK API metoduna istek atar; flood control (9) gelirse bekleyip tek sefer tekrar dener."""
    url = f"{BASE}/method/{method}?v={API_VERSION}&client_id={CLIENT_ID}"
    for attempt in range(2):
        resp = SESSION.post(
            url,
            data={**params, "access_token": TOKEN},
            headers=HEADERS,
            timeout=30,
        )
        if delay > 0:
            time.sleep(delay)
        data = resp.json()
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict) and err.get("error_code") == 9 and attempt == 0:
            print("  [flood control 9] 5 saniye beklenip tekrar deneniyor...")
            time.sleep(5)
            continue
        return data
    return {}


def is_active_account(user_obj: dict) -> bool:
    """deleted, banned veya başka bir deactivated durumundaki hesapları eler."""
    deactivated = user_obj.get("deactivated")
    return deactivated in (None, "", False)


def classify_access(is_closed: bool | None, can_access_closed: bool | None) -> str:
    if is_closed is False and can_access_closed is False:
        return "is_closed=False | can_access_closed=False"
    if is_closed is True and can_access_closed is False:
        return "is_closed=True | can_access_closed=False"
    if is_closed is False and can_access_closed is True:
        return "is_closed=False | can_access_closed=True"
    return f"other (is_closed={is_closed}, can_access_closed={can_access_closed})"


def extract_filled_keys(obj: dict | None) -> list[str]:
    if not isinstance(obj, dict):
        return []
    return sorted(k for k, v in obj.items() if v not in (None, "", [], {}))


def probe_users_get(uid: int) -> tuple[dict | None, dict]:
    raw = call_vk("users.get", {"user_ids": str(uid), "fields": USERS_GET_FIELDS})
    if "error" in raw:
        err = raw["error"]
        return None, {
            "ok": False,
            "error_code": err.get("error_code"),
            "error_msg": err.get("error_msg"),
            "returned_fields": [],
            "returned_fields_count": 0,
        }

    users = raw.get("response") or []
    if not isinstance(users, list) or not users:
        return None, {
            "ok": False,
            "error_code": None,
            "error_msg": "Empty response / user not found",
            "returned_fields": [],
            "returned_fields_count": 0,
        }

    user_obj = users[0]
    filled = extract_filled_keys(user_obj)
    return user_obj, {
        "ok": True,
        "error_code": None,
        "error_msg": None,
        "returned_fields": filled,
        "returned_fields_count": len(filled),
    }


def probe_followers(uid: int) -> dict:
    raw = call_vk(
        "users.getFollowers",
        {"user_id": uid, "offset": 0, "count": 5, "fields": FOLLOWERS_FIELDS},
    )
    if "error" in raw:
        err = raw["error"]
        return {
            "ok": False,
            "count": None,
            "error_code": err.get("error_code"),
            "error_msg": err.get("error_msg"),
            "item_fields": [],
        }

    resp = raw.get("response") or {}
    items = resp.get("items") if isinstance(resp, dict) else []
    sample_item = items[0] if isinstance(items, list) and items else {}
    item_fields = extract_filled_keys(sample_item) if isinstance(sample_item, dict) else []
    return {
        "ok": True,
        "count": resp.get("count") if isinstance(resp, dict) else None,
        "error_code": None,
        "error_msg": None,
        "item_fields": item_fields,
    }


def probe_subscriptions(uid: int) -> dict:
    raw = call_vk(
        "users.getSubscriptions",
        {
            "user_id": uid,
            "extended": 1,
            "offset": 0,
            "count": 5,
            "fields": SUBSCRIPTIONS_FIELDS,
        },
    )
    if "error" in raw:
        err = raw["error"]
        return {
            "ok": False,
            "count": None,
            "error_code": err.get("error_code"),
            "error_msg": err.get("error_msg"),
            "item_fields": [],
        }

    resp = raw.get("response") or {}
    items = resp.get("items") if isinstance(resp, dict) else []
    sample_item = items[0] if isinstance(items, list) and items else {}
    item_fields = extract_filled_keys(sample_item) if isinstance(sample_item, dict) else []
    return {
        "ok": True,
        "count": resp.get("count") if isinstance(resp, dict) else None,
        "error_code": None,
        "error_msg": None,
        "item_fields": item_fields,
    }


def probe_wall_and_comments(uid: int) -> tuple[dict, dict]:
    raw = call_vk(
        "wall.get",
        {
            "owner_id": uid,
            "offset": 0,
            "count": 5,
            "filter": "all",
            "extended": 1,
            "fields": WALL_EXTENDED_FIELDS,
        },
    )
    if "error" in raw:
        err = raw["error"]
        wall_info = {
            "ok": False,
            "count": None,
            "error_code": err.get("error_code"),
            "error_msg": err.get("error_msg"),
            "post_fields": [],
            "sample_post_id": None,
        }
        comments_info = {
            "ok": False,
            "count": None,
            "error_code": None,
            "error_msg": "Skipped: wall.get failed",
            "comment_fields": [],
        }
        return wall_info, comments_info

    resp = raw.get("response") or {}
    items = resp.get("items") if isinstance(resp, dict) else []
    first_post = items[0] if isinstance(items, list) and items else {}
    post_fields = extract_filled_keys(first_post) if isinstance(first_post, dict) else []
    post_id = first_post.get("id") if isinstance(first_post, dict) else None

    wall_info = {
        "ok": True,
        "count": resp.get("count") if isinstance(resp, dict) else None,
        "error_code": None,
        "error_msg": None,
        "post_fields": post_fields,
        "sample_post_id": post_id,
    }

    if not post_id:
        comments_info = {
            "ok": True,
            "count": 0,
            "error_code": None,
            "error_msg": "No posts on wall to test comments",
            "comment_fields": [],
        }
        return wall_info, comments_info

    c_raw = call_vk(
        "wall.getComments",
        {
            "owner_id": uid,
            "post_id": post_id,
            "need_likes": 1,
            "offset": 0,
            "count": 5,
            "sort": "asc",
            "extended": 1,
            "fields": WALL_EXTENDED_FIELDS,
        },
    )
    if "error" in c_raw:
        c_err = c_raw["error"]
        comments_info = {
            "ok": False,
            "count": None,
            "error_code": c_err.get("error_code"),
            "error_msg": c_err.get("error_msg"),
            "comment_fields": [],
        }
    else:
        c_resp = c_raw.get("response") or {}
        c_items = c_resp.get("items") if isinstance(c_resp, dict) else []
        first_comment = c_items[0] if isinstance(c_items, list) and c_items else {}
        comment_fields = (
            extract_filled_keys(first_comment) if isinstance(first_comment, dict) else []
        )
        comments_info = {
            "ok": True,
            "count": c_resp.get("count") if isinstance(c_resp, dict) else None,
            "error_code": None,
            "error_msg": None,
            "comment_fields": comment_fields,
        }

    return wall_info, comments_info


def probe_simple_count_method(method: str, params: dict) -> dict:
    raw = call_vk(method, params)
    if "error" in raw:
        err = raw["error"]
        return {
            "ok": False,
            "count": None,
            "error_code": err.get("error_code"),
            "error_msg": err.get("error_msg"),
        }
    resp = raw.get("response") or {}
    return {
        "ok": True,
        "count": resp.get("count") if isinstance(resp, dict) else None,
        "error_code": None,
        "error_msg": None,
    }


def probe_full_profile(uid: int, user_obj: dict, u_info: dict, bucket: str) -> dict:
    is_closed = (
        bool(user_obj.get("is_closed"))
        if user_obj.get("is_closed") is not None
        else None
    )
    can_access = (
        bool(user_obj.get("can_access_closed"))
        if user_obj.get("can_access_closed") is not None
        else None
    )
    full_name = " ".join(
        p for p in (user_obj.get("first_name"), user_obj.get("last_name")) if p
    ).strip()

    wall_info, comments_info = probe_wall_and_comments(uid)

    methods = {
        "users.get": u_info,
        "users.getFollowers": probe_followers(uid),
        "users.getSubscriptions": probe_subscriptions(uid),
        "wall.get": wall_info,
        "wall.getComments": comments_info,
        "photos.getAll": probe_simple_count_method(
            "photos.getAll", {"owner_id": uid, "count": 5}
        ),
        "video.get": probe_simple_count_method(
            "video.get", {"owner_id": uid, "count": 5}
        ),
        "groups.get": probe_simple_count_method(
            "groups.get", {"user_id": uid, "count": 5}
        ),
    }

    return {
        "query": str(uid),
        "status": "ok",
        "vk_user_id": uid,
        "full_name": full_name,
        "screen_name": user_obj.get("screen_name"),
        "deactivated": user_obj.get("deactivated"),
        "is_closed": is_closed,
        "can_access_closed": can_access,
        "access_bucket": bucket,
        "raw_user_sample": user_obj,
        "methods": methods,
    }


def save_outputs(
    records: list[dict],
    bucket_counts: dict[str, int],
    skipped_deactivated: int,
    out_dir: Path,
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = out_dir / f"vk_buckets_probe_{ts}.json"
    csv_path = out_dir / f"vk_buckets_probe_{ts}.csv"

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_per_bucket": TARGET_PER_BUCKET,
        "skipped_deactivated_count": skipped_deactivated,
        "bucket_counts": bucket_counts,
        "total_collected": len(records),
        "records": records,
    }
    json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    method_names = [
        "users.get",
        "users.getFollowers",
        "users.getSubscriptions",
        "wall.get",
        "wall.getComments",
        "photos.getAll",
        "video.get",
        "groups.get",
    ]

    csv_rows = []
    for r in records:
        row = {
            "query": r.get("query"),
            "status": r.get("status"),
            "vk_user_id": r.get("vk_user_id", ""),
            "full_name": r.get("full_name", ""),
            "is_closed": r.get("is_closed", ""),
            "can_access_closed": r.get("can_access_closed", ""),
            "access_bucket": r.get("access_bucket", ""),
            "deactivated": r.get("deactivated") or "",
        }
        methods = r.get("methods") or {}
        for m in method_names:
            info = methods.get(m)
            if not info:
                row[m] = "N/A"
            elif info.get("ok"):
                extra = (
                    f"fields={info['returned_fields_count']}"
                    if "returned_fields_count" in info
                    else f"count={info.get('count')}"
                )
                row[m] = f"OK({extra})"
            else:
                row[m] = f"ERR_{info.get('error_code')}:{info.get('error_msg')}"
        csv_rows.append(row)

    fieldnames = [
        "query", "status", "vk_user_id", "full_name",
        "is_closed", "can_access_closed", "access_bucket", "deactivated",
        *method_names,
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(csv_rows)

    return json_path, csv_path


def all_buckets_full(counts: dict[str, int]) -> bool:
    return all(counts.get(b, 0) >= TARGET_PER_BUCKET for b in TRACKED_BUCKETS)


def main() -> None:
    seen_ids: set[int] = set()
    bucket_counts: dict[str, int] = {b: 0 for b in TRACKED_BUCKETS}
    collected_records: list[dict] = []
    skipped_deactivated = 0
    attempts = 0

    # Her kovada TARGET_PER_BUCKET (5) adet aktif kayıt dolana kadar devam eder
    while not all_buckets_full(bucket_counts):
        uid = random.randint(ID_MIN, ID_MAX)
        if uid in seen_ids:
            continue
        seen_ids.add(uid)
        attempts += 1

        user_obj, u_info = probe_users_get(uid)
        if not user_obj:
            continue

        resolved_id = user_obj.get("id")
        if isinstance(resolved_id, int):
            seen_ids.add(resolved_id)

        # deleted / banned gibi hesapları sayma ve atla
        if not is_active_account(user_obj):
            skipped_deactivated += 1
            continue

        is_closed = (
            bool(user_obj.get("is_closed"))
            if user_obj.get("is_closed") is not None
            else None
        )
        can_access = (
            bool(user_obj.get("can_access_closed"))
            if user_obj.get("can_access_closed") is not None
            else None
        )
        bucket = classify_access(is_closed, can_access)

        if bucket not in bucket_counts or bucket_counts[bucket] >= TARGET_PER_BUCKET:
            continue

        print(
            f"[deneme {attempts}] id={resolved_id} -> {bucket} "
            f"({bucket_counts[bucket] + 1}/{TARGET_PER_BUCKET}) | tüm metodlar taranıyor..."
        )
        record = probe_full_profile(resolved_id, user_obj, u_info, bucket)
        collected_records.append(record)
        bucket_counts[bucket] += 1

    print(
        f"\nTamamlandı! Kova sayıları: {bucket_counts} "
        f"(atlanan deaktif hesap: {skipped_deactivated})"
    )
    json_path, csv_path = save_outputs(
        collected_records, bucket_counts, skipped_deactivated, Path("reports")
    )
    print(f"Kaydedildi:\n  JSON: {json_path}\n  CSV : {csv_path}")


if __name__ == "__main__":
    main()