# app/scraper/vk_client.py
import threading
import time
from dataclasses import dataclass

from curl_cffi import requests as cffi_requests

from app.core.config import settings
from app.exceptions.exceptions import (
    VkAuthError,
    VkNotFoundError,
    VkScraperError,
    VkTransientError,
)

TWENTY_HOURS_SECONDS = 20 * 3600


@dataclass
class _TokenEntry:
    token: str
    created_at: float
    expires_at: float
    cooldown_until: float = 0.0
    uses: int = 0


class _SharedAnonTokenPool:
    """20 saat TTL'li, süresi dolan veya bozulan token'ları temizleyen ortak havuz."""

    def __init__(self, pool_size: int = 12, mint_interval: float = 0.6) -> None:
        self.pool_size = max(1, pool_size)
        self.mint_interval = max(0.0, mint_interval)
        self._lock = threading.Lock()
        self._mint_lock = threading.Lock()
        self._entries: list[_TokenEntry] = []
        self._cursor = 0
        self._last_mint_mono = 0.0

    def _prune_locked(self, now_mono: float) -> None:
        self._entries = [e for e in self._entries if e.expires_at > now_mono]

    def _mint_raw_token(self) -> tuple[str, float]:
        session = cffi_requests.Session(impersonate="chrome")
        try:
            resp = session.post(
                f"{settings.vk_login_base}/?act=get_anonym_token",
                data={
                    "client_id": settings.vk_app_id,
                    "client_secret": settings.vk_app_secret,
                    "scopes": settings.vk_anonymous_scopes,
                    "version": 1,
                    "app_id": settings.vk_app_id,
                },
                headers=settings.vk_api_headers,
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

        now_mono = time.monotonic()
        # Token ömrü 20 saat (veya VK daha erken süre verirse onun 10 dk öncesi)
        vk_ttl = None
        if isinstance(data, dict) and data.get("expired_at"):
            vk_ttl = max(60.0, float(data["expired_at"]) - time.time() - 600.0)
        ttl = min(float(TWENTY_HOURS_SECONDS), vk_ttl) if vk_ttl else float(TWENTY_HOURS_SECONDS)
        return str(token), now_mono + ttl

    def _pick_locked(self, now_mono: float) -> _TokenEntry | None:
        self._prune_locked(now_mono)
        if not self._entries:
            return None
        n = len(self._entries)
        for _ in range(n * 2):
            idx = self._cursor % n
            self._cursor += 1
            cand = self._entries[idx]
            if cand.cooldown_until <= now_mono:
                cand.uses += 1
                return cand
        soonest = min(self._entries, key=lambda x: x.cooldown_until)
        soonest.uses += 1
        return soonest

    def acquire(self, force_mint: bool = False) -> str:
        now_mono = time.monotonic()
        with self._lock:
            self._prune_locked(now_mono)
            if not force_mint and len(self._entries) >= self.pool_size:
                picked = self._pick_locked(now_mono)
                if picked:
                    return picked.token
            elif not force_mint and self._entries:
                # Havuzda token var; hedef sayıya ulaşmak için boşta token varsa kullan,
                # yoksa yeni token üretmeye geç
                picked = self._pick_locked(now_mono)
                if picked and picked.cooldown_until <= now_mono and picked.uses < 3:
                    return picked.token

        with self._mint_lock:
            now_mono = time.monotonic()
            with self._lock:
                self._prune_locked(now_mono)
                if not force_mint and len(self._entries) >= self.pool_size:
                    picked = self._pick_locked(now_mono)
                    if picked:
                        return picked.token

            wait_sec = self.mint_interval - (now_mono - self._last_mint_mono)
            if wait_sec > 0:
                time.sleep(wait_sec)

            try:
                tok, exp_mono = self._mint_raw_token()
            except Exception:
                with self._lock:
                    fallback = self._pick_locked(time.monotonic())
                    if fallback:
                        return fallback.token
                raise

            minted_at = time.monotonic()
            self._last_mint_mono = minted_at
            entry = _TokenEntry(token=tok, created_at=minted_at, expires_at=exp_mono)
            with self._lock:
                self._entries.append(entry)
                picked = self._pick_locked(time.monotonic())
                return picked.token if picked else tok

    def invalidate(self, token: str) -> None:
        """Bozulan/geçersiz token'ı havuzdan siler."""
        with self._lock:
            self._entries = [e for e in self._entries if e.token != token]

    def mark_cooldown(self, token: str, delay_sec: float = 1.0) -> None:
        """Rate limit yiyen token'ı geçici soğumaya alır."""
        until = time.monotonic() + max(0.2, delay_sec)
        with self._lock:
            for e in self._entries:
                if e.token == token:
                    e.cooldown_until = max(e.cooldown_until, until)
                    break


_GLOBAL_TOKEN_POOL = _SharedAnonTokenPool(pool_size=12, mint_interval=0.5)


class VkClient:
    """VK API ile HTTP iletişimini, 20 saatlik ortak token havuzunu ve retry akışını yönetir."""

    def __init__(self, request_delay: float | None = None, max_retries: int | None = None):
        self.request_delay = (
            settings.request_delay_seconds if request_delay is None else request_delay
        )
        self.max_retries = settings.max_retries if max_retries is None else max_retries
        self._local = threading.local()

    def _get_session(self) -> cffi_requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = cffi_requests.Session(impersonate="chrome")
            self._local.session = sess
        return sess

    def call(self, method: str, params: dict) -> dict | list:
        """Verilen VK API metodunu çağırır; token'ı 20 saatlik havuzdan alır, bozulursa silip yeniler."""
        clean_params = {k: v for k, v in params.items() if v is not None}
        session = self._get_session()
        force_new_token = False

        for attempt in range(1, self.max_retries + 1):
            token = _GLOBAL_TOKEN_POOL.acquire(force_mint=force_new_token)
            force_new_token = False
            try:
                url = (
                    f"{settings.vk_api_base}/method/{method}"
                    f"?v={settings.vk_api_version}&client_id={settings.vk_app_id}"
                )
                resp = session.post(
                    url,
                    data={**clean_params, "access_token": token},
                    headers=settings.vk_api_headers,
                    timeout=30,
                )

                if resp.status_code in (403, 429) or resp.status_code >= 500:
                    _GLOBAL_TOKEN_POOL.mark_cooldown(token, delay_sec=1.0)
                    raise VkTransientError(f"HTTP {resp.status_code} ({method})")
                if resp.status_code != 200:
                    raise VkScraperError(f"Beklenmeyen HTTP {resp.status_code} ({method})")

                payload = resp.json()
                if "error" in payload:
                    err = payload["error"]
                    code = err.get("error_code")
                    msg = err.get("error_msg", "Bilinmeyen VK hatası")

                    if code in settings.vk_error_token:
                        # Bozuk token'ı havuzdan sil ve yeni token al
                        _GLOBAL_TOKEN_POOL.invalidate(token)
                        force_new_token = True
                        if attempt < self.max_retries:
                            continue
                        raise VkAuthError(f"VK yetkilendirme hatası ({code}): {msg}")
                    if code in settings.vk_error_not_found:
                        raise VkNotFoundError(
                            f"Erişilemeyen/bulunamayan kaynak ({code}): {msg}"
                        )
                    if code in settings.vk_error_rate or code in settings.vk_error_transient:
                        _GLOBAL_TOKEN_POOL.mark_cooldown(token, delay_sec=1.0)
                        raise VkTransientError(f"VK geçici hata ({code}): {msg}")
                    raise VkScraperError(f"VK API hatası ({code}): {msg}")

                if self.request_delay > 0:
                    time.sleep(self.request_delay)
                return payload["response"]

            except (VkAuthError, VkNotFoundError):
                raise
            except (VkTransientError, Exception) as exc:
                if attempt == self.max_retries:
                    raise VkTransientError(
                        f"{method} başarısız ({self.max_retries} deneme): {exc}"
                    ) from exc
                time.sleep(1.5 * attempt)

        raise VkTransientError(f"{method} için maksimum deneme aşıldı.")