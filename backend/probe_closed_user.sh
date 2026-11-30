#!/usr/bin/env bash
set -u

TARGET="${1:-}"
if [[ -z "$TARGET" ]]; then
  echo "Kullanim: ./probe_closed_user.sh <vk_profil_url_veya_id_veya_screen_name>"
  exit 1
fi

# Varsa mevcut dizin veya ust dizindeki .env dosyasindan degisken yukle
for env_file in ".env" "../.env"; do
  if [[ -f "$env_file" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "$env_file" 2>/dev/null || true
    set +a
  fi
done

API_BASE="${VK_API_BASE:-https://web.api.vk.ru}"
LOGIN_BASE="${VK_LOGIN_BASE:-https://login.vk.ru}"
V="${VK_API_VERSION:-5.289}"
CLIENT_ID="${VK_APP_ID:-6287487}"
CLIENT_SECRET="${VK_APP_SECRET:-}"
SCOPES="audio_anonymous,video_anonymous,photos_anonymous,profile_anonymous"

TOKEN="${VK_ANON_TOKEN:-}"
if [[ -z "$TOKEN" ]]; then
  if [[ -z "$CLIENT_SECRET" ]]; then
    echo "UYARI: VK_ANON_TOKEN veya VK_APP_SECRET bulunamadi; bos secret ile deneniyor."
  fi
  TOKEN_JSON=$(curl -sS -X POST "${LOGIN_BASE}/?act=get_anonym_token" \
    -H "accept: application/json, text/plain, */*" \
    -H "origin: https://vk.ru" \
    -H "referer: https://vk.ru/" \
    -d "client_id=${CLIENT_ID}" \
    -d "client_secret=${CLIENT_SECRET}" \
    -d "scopes=${SCOPES}" \
    -d "version=1" \
    -d "app_id=${CLIENT_ID}")

  TOKEN=$(python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
    print((d.get("data") or {}).get("access_token") or "")
except Exception:
    print("")
' <<< "$TOKEN_JSON")
fi

if [[ -z "$TOKEN" ]]; then
  echo "Token alinamadi. Yanit:"
  echo "$TOKEN_JSON" | python3 -m json.tool 2>/dev/null || echo "$TOKEN_JSON"
  exit 1
fi

CLEAN_SEG=$(python3 -c '
import re, sys
from urllib.parse import urlparse
raw = sys.argv[1].strip()
if raw.startswith("//"):
    raw = "https:" + raw
elif re.match(r"^(m\.|www\.)?(vk\.com|vk\.ru)/", raw, re.I):
    raw = "https://" + raw
if raw.startswith(("http://", "https://")):
    seg = urlparse(raw).path.strip("/").split("/")[0] if urlparse(raw).path.strip("/") else ""
else:
    seg = raw.lstrip("@")
m = re.fullmatch(r"id(\d+)", seg, re.I)
print(m.group(1) if m else seg)
' "$TARGET")

call_vk() {
  local method="$1"
  shift
  curl -sS -X POST "${API_BASE}/method/${method}?v=${V}&client_id=${CLIENT_ID}" \
    -H "accept: application/json, text/plain, */*" \
    -H "origin: https://vk.ru" \
    -H "referer: https://vk.ru/" \
    "$@" \
    --data-urlencode "access_token=${TOKEN}"
}

summarize_resp() {
  local label="$1"
  python3 - "$label" << 'PY'
import sys, json

label = sys.argv[1]
raw = sys.stdin.read()
try:
    data = json.loads(raw)
except Exception as e:
    print(f"[{label}] JSON parse hatasi: {e} | ham: {raw[:200]}")
    sys.exit(0)

if "error" in data:
    err = data["error"]
    code = err.get("error_code")
    msg = err.get("error_msg")
    print(f"[{label}] HATA -> code={code} | msg={msg}")
    sys.exit(0)

resp = data.get("response")
if isinstance(resp, list):
    print(f"[{label}] OK (list) -> adet={len(resp)}")
    if resp:
        first = resp[0]
        if isinstance(first, dict):
            keys = {k: v for k, v in first.items() if k not in ("photo_50", "photo_100", "photo_200", "photo_base")}
            print(f"   ilk kayit ozeti: {json.dumps(keys, ensure_ascii=False)[:350]}")
        else:
            print(f"   ilk kayit: {first}")
elif isinstance(resp, dict):
    cnt = resp.get("count")
    items = resp.get("items")
    item_len = len(items) if isinstance(items, list) else None
    print(f"[{label}] OK (dict) -> count={cnt} | items_len={item_len} | keys={list(resp.keys())}")
    if isinstance(items, list) and items:
        first = items[0]
        if isinstance(first, dict):
            small = {k: v for k, v in first.items() if not str(k).startswith("photo_") and k != "sizes"}
            print(f"   ilk oge: {json.dumps(small, ensure_ascii=False)[:350]}")
else:
    print(f"[{label}] OK -> {str(resp)[:250]}")
PY
}

if [[ "$CLEAN_SEG" =~ ^[0-9]+$ ]]; then
  USER_ID="$CLEAN_SEG"
else
  RES_JSON=$(call_vk "utils.resolveScreenName" --data-urlencode "screen_name=${CLEAN_SEG}")
  USER_ID=$(python3 -c '
import sys, json
d = json.load(sys.stdin)
r = d.get("response") or {}
if isinstance(r, dict) and r.get("object_id"):
    print(r.get("object_id"))
' <<< "$RES_JSON")
  if [[ -z "$USER_ID" ]]; then
    echo "Screen name cozulemedi: $CLEAN_SEG"
    echo "$RES_JSON" | python3 -m json.tool 2>/dev/null || echo "$RES_JSON"
    exit 1
  fi
fi

echo "=========================================="
echo "Hedef: $TARGET -> Sayisal user_id: $USER_ID"
echo "=========================================="

R_USERS=$(call_vk "users.get" \
  --data-urlencode "user_ids=${USER_ID}" \
  --data-urlencode "fields=is_closed,can_access_closed,deactivated,followers_count,status,about,city,country,last_seen,online,verified,screen_name")
summarize_resp "users.get" "$R_USERS"

R_GROUPS=$(call_vk "groups.get" \
  --data-urlencode "user_id=${USER_ID}" \
  --data-urlencode "extended=1" \
  --data-urlencode "fields=members_count,activity,screen_name" \
  --data-urlencode "count=10" \
  --data-urlencode "offset=0")
summarize_resp "groups.get" "$R_GROUPS"

R_FOLLOWERS=$(call_vk "users.getFollowers" \
  --data-urlencode "user_id=${USER_ID}" \
  --data-urlencode "count=10" \
  --data-urlencode "offset=0" \
  --data-urlencode "fields=photo_50,screen_name")
summarize_resp "users.getFollowers" "$R_FOLLOWERS"

R_PHOTOS=$(call_vk "photos.getAll" \
  --data-urlencode "owner_id=${USER_ID}" \
  --data-urlencode "count=10" \
  --data-urlencode "offset=0" \
  --data-urlencode "photo_sizes=1")
summarize_resp "photos.getAll" "$R_PHOTOS"

R_VIDEOS=$(call_vk "video.get" \
  --data-urlencode "owner_id=${USER_ID}" \
  --data-urlencode "count=10" \
  --data-urlencode "offset=0")
summarize_resp "video.get" "$R_VIDEOS"

R_WALL=$(call_vk "wall.get" \
  --data-urlencode "owner_id=${USER_ID}" \
  --data-urlencode "count=5" \
  --data-urlencode "offset=0")
summarize_resp "wall.get" "$R_WALL"
