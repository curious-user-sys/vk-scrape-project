# app/services/translator.py
from sqlalchemy.orm import Session
from app.models.vk import Post
import httpx
import html as html_lib
import re
import json
from pathlib import Path
from urllib.parse import quote

_CACHE_FILE = Path(__file__).resolve().parent.parent.parent / "translation_cache.json"
_TRANSLATION_CACHE: dict[str, str] = {}
if _CACHE_FILE.exists():
    try:
        _TRANSLATION_CACHE = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        _TRANSLATION_CACHE = {}

_MOBILE_RESULT_RE = re.compile(r'<div class="result-container">(.*?)</div>', re.S)
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_TR_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
}

def _save_cache() -> None:
    try:
        _CACHE_FILE.write_text(
            json.dumps(_TRANSLATION_CACHE, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass


def _translate_piece(client: httpx.Client, text: str, target: str) -> str:
    # 1. Google clients5
    try:
        resp = client.get(
            "https://clients5.google.com/translate_a/t",
            params={"client": "dict-chrome-ex", "sl": "auto", "tl": target, "q": text},
            headers=_TR_HEADERS,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, list) and first:
                    return str(first[0])
                if isinstance(first, str):
                    return first
    except Exception:
        pass

    # 2. Google Mobil HTML
    try:
        resp = client.get(
            "https://translate.google.com/m",
            params={"sl": "auto", "tl": target, "q": text},
            headers=_TR_HEADERS,
        )
        if resp.status_code == 200:
            match = _MOBILE_RESULT_RE.search(resp.text)
            if match:
                return html_lib.unescape(match.group(1)).strip()
    except Exception:
        pass

    # 3. Lingva (Google proxy, ayrı IP)
    for host in ("https://lingva.thedaviddiem.com", "https://lingva.ml"):
        try:
            resp = client.get(
                f"{host}/api/v1/auto/{target}/{quote(text, safe='')}",
                headers=_TR_HEADERS,
            )
            if resp.status_code == 200:
                tr = resp.json().get("translation")
                if tr:
                    return tr
        except Exception:
            continue

    # 4. MyMemory (Kiril varsa ru, yoksa en olarak otomatik seçer)
    src_lang = "ru" if _CYRILLIC_RE.search(text) else "en"
    parts: list[str] = []
    for i in range(0, len(text), 450):
        piece = text[i : i + 450]
        resp = client.get(
            "https://api.mymemory.translated.net/get",
            params={"q": piece, "langpair": f"{src_lang}|{target}"},
            headers=_TR_HEADERS,
        )
        resp.raise_for_status()
        tr = (resp.json().get("responseData") or {}).get("translatedText")
        if tr:
            parts.append(html_lib.unescape(tr))
    if parts:
        return "".join(parts)

    raise RuntimeError("Tüm çeviri servisleri yanıt vermedi.")


def translate_post(db: Session, post_id: int, target: str = "tr") -> str:
    cache_key = f"{post_id}:{target}"
    if cache_key in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[cache_key]

    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise LookupError("Gönderi bulunamadı.")
    if not post.text or not post.text.strip():
        return ""

    chunks = [post.text[i : i + 1800] for i in range(0, len(post.text), 1800)]
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        translated = "".join(_translate_piece(client, c, target) for c in chunks)

    _TRANSLATION_CACHE[cache_key] = translated
    _save_cache()
    return translated

