# app/scraper/wall.py
from app.core.config import settings
from app.scraper.parsers import parse_comment, parse_post
from typing import Callable, Iterator
from datetime import datetime

from datetime import datetime
from typing import Callable, Iterator

from app.core.config import settings
from app.scraper.parsers import parse_comment, parse_post
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

def fetch_post_batches(
    client,
    vk_owner_id: int,
    limit: int | None = 100,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Iterator[list[dict]]:
    """
    Sayfalı olarak gönderileri batch bazında üretir.
    - limit verilmişse en fazla `limit` gönderi çeker.
    - date_from / date_to verilmişse yalnızca o tarih aralığındaki gönderileri üretir
      ve date_from'dan eski (sabitlenmemiş) ilk gönderide taramayı durdurur.
    """
    fetched_count = 0
    seen_ids: set[int] = set()
    offset = 0
    # Tarih modunda sonsuz taramayı önlemek için güvenli üst tavan (taranan sayfa limiti)
    max_scan_items = 5000

    while True:
        if should_stop is not None and should_stop():
            break
        if limit is not None and fetched_count >= limit:
            break
        if offset >= max_scan_items:
            break

        if limit is not None:
            count = min(settings.vk_post_per_page, limit - fetched_count)
        else:
            count = settings.vk_post_per_page

        resp = client.call(
            "wall.get",
            {"owner_id": vk_owner_id, "offset": offset, "count": count},
        )
        items = resp.get("items") or []
        if not items:
            break

        batch: list[dict] = []
        reached_older_than_start = False

        for raw in items:
            is_pinned = bool(raw.get("is_pinned"))
            parsed = parse_post(raw, vk_owner_id)
            pid = parsed["vk_post_id"]
            if pid in seen_ids:
                continue
            seen_ids.add(pid)

            pub_at = parsed["published_at"]  # UTC datetime

            # Bitiş tarihinden yeniyse henüz aralığa girmedik, atla
            if date_to is not None and pub_at > date_to:
                continue

            # Başlangıç tarihinden eskiyse:
            # Sabitlenmiş gönderiyse sadece atla; normal gönderiyse taramayı bitir
            if date_from is not None and pub_at < date_from:
                if is_pinned:
                    continue
                reached_older_than_start = True
                break

            batch.append(parsed)
            fetched_count += 1
            if limit is not None and fetched_count >= limit:
                break

        if batch:
            yield batch

        if reached_older_than_start:
            break
        if should_stop is not None and should_stop():
            break

        offset += len(items)
        total = resp.get("count")
        if len(items) < count or (total is not None and offset >= int(total)):
            break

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
    client,
    *,
    owner_id: int,
    post_id: int,
    top_comment_id: int,
    initial_items: list[dict],
    reported_thread_count: int,
    profiles_map: dict[int, str],
    groups_map: dict[int, str],
    max_thread_workers: int = 6,
) -> list[dict]:
    """Satır içi gelen alt yorumlardan fazlasını paralel worker'larla sayfalı çeker."""
    thread_items = list(initial_items)
    if reported_thread_count <= len(thread_items):
        return thread_items

    start_offset = len(thread_items)
    offsets = list(range(start_offset, reported_thread_count, 100))
    if not offsets:
        return thread_items

    merge_lock = threading.Lock()
    fetched_pages: dict[int, list[dict]] = {}

    def _pull_offset(off: int) -> tuple[int, dict | None]:
        thread_resp = client.call(
            "wall.getComments",
            {
                "owner_id": owner_id,
                "post_id": post_id,
                "comment_id": top_comment_id,
                "offset": off,
                "count": 100,
                "extended": 1,
            },
        )
        return off, thread_resp if isinstance(thread_resp, dict) else None

    workers = max(1, min(max_thread_workers, len(offsets)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_pull_offset, off) for off in offsets]
        for fut in as_completed(futures):
            off, thread_resp = fut.result()
            if not thread_resp:
                continue
            with merge_lock:
                _merge_comment_entities(thread_resp, profiles_map, groups_map)
                fetched_pages[off] = list(thread_resp.get("items") or [])

    seen_ids = {
        int(item["id"])
        for item in thread_items
        if isinstance(item, dict) and item.get("id") is not None
    }
    for off in sorted(fetched_pages.keys()):
        for item in fetched_pages[off]:
            iid = item.get("id") if isinstance(item, dict) else None
            if iid is not None and int(iid) not in seen_ids:
                seen_ids.add(int(iid))
                thread_items.append(item)

    return thread_items

def fetch_comments(
    client,
    *,
    owner_id: int,
    post_id: int,
    offset: int = 0,
    count: int = 10,
    thread_items_count: int = 10,
) -> dict:
    """Gönderi yorumlarını sayfalı çeker; varsa alt yorumları (thread) da dahil eder."""
    resp = client.call(
        "wall.getComments",
        {
            "owner_id": owner_id,
            "post_id": post_id,
            "offset": offset,
            "count": count,
            "thread_items_count": thread_items_count,
            "extended": 1,
            "need_likes": 1,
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
    _merge_comment_entities(resp, profiles_map, groups_map)

    raw_items = resp.get("items") or []
    comments_tree: list[dict] = []
    flat_comments: list[dict] = []

    for raw_top in raw_items:
        top_id = int(raw_top["id"])
        thread_obj = raw_top.get("thread") if isinstance(raw_top.get("thread"), dict) else {}
        reported_thread_count = int(thread_obj.get("count", 0))

        raw_thread_items = _fetch_remaining_thread_items(
            client,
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

def fetch_all_comments(
    client,
    *,
    owner_id: int,
    post_id: int,
    page_size: int = 100,
    thread_items_count: int = 10,
    max_page_workers: int = 4,
) -> dict:
    """Bir gönderinin tüm yorum sayfalarını ve alt yanıtlarını (thread) eksiksiz çeker."""
    first = fetch_comments(
        client,
        owner_id=owner_id,
        post_id=post_id,
        offset=0,
        count=page_size,
        thread_items_count=thread_items_count,
    )
    total_count = first["total_count"]
    current_level_count = first["current_level_count"]
    all_comments = list(first["comments"])
    all_flat = list(first["flat_comments"])

    if current_level_count <= len(all_comments) or len(all_comments) == 0:
        return {
            "total_count": total_count,
            "current_level_count": current_level_count,
            "comments": all_comments,
            "flat_comments": all_flat,
        }

    offsets = list(range(len(all_comments), current_level_count, page_size))
    page_results: dict[int, dict] = {}

    def _pull_comment_page(off: int) -> tuple[int, dict]:
        res = fetch_comments(
            client,
            owner_id=owner_id,
            post_id=post_id,
            offset=off,
            count=page_size,
            thread_items_count=thread_items_count,
        )
        return off, res

    workers = max(1, min(max_page_workers, len(offsets)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_pull_comment_page, off) for off in offsets]
        for fut in as_completed(futures):
            off, res = fut.result()
            page_results[off] = res

    seen_flat_ids = {c["vk_comment_id"] for c in all_flat}
    for off in sorted(page_results.keys()):
        res = page_results[off]
        all_comments.extend(res["comments"])
        for fc in res["flat_comments"]:
            if fc["vk_comment_id"] not in seen_flat_ids:
                seen_flat_ids.add(fc["vk_comment_id"])
                all_flat.append(fc)

    return {
        "total_count": total_count,
        "current_level_count": current_level_count,
        "comments": all_comments,
        "flat_comments": all_flat,
    }