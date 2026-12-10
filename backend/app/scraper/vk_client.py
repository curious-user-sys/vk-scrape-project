# app/scraper/vk_client.py
"""VK API ile HTTP iletişimi: token havuzu, hata sınıflandırma ve retry."""
from __future__ import annotations

import random
import threading
import time

from curl_cffi import requests as cffi_requests

from app.core.config import settings
from app.exceptions.exceptions import (
    VkAuthError,
    VkNotFoundError,
    VkScraperError,
    VkTransientError,
)
from app.scraper.token_pool import AnonTokenPool


def _new_http_session() -> cffi_requests.Session:
    # Chrome TLS parmak izini taklit eder (bot tespitine karşı)
    return cffi_requests.Session(impersonate="chrome")


def mint_anonymous_token() -> tuple[str, float]:
    """login.vk.ru üzerinden anonim token üretir -> (token, ömür_saniye)."""
    if not settings.vk_app_secret:
        raise VkAuthError("VK_APP_SECRET ortam değişkeni tanımlı değil.")
    session = _new_http_session()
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

    ttl = float(settings.token_ttl_seconds)
    if isinstance(data, dict) and data.get("expired_at"):
        # VK daha kısa ömür verdiyse onun 10 dk öncesini kullan
        ttl = min(ttl, max(60.0, float(data["expired_at"]) - time.time() - 600.0))
    return str(token), ttl


# Tüm thread'lerin paylaştığı tek havuz
TOKEN_POOL = AnonTokenPool(
    mint_anonymous_token,
    pool_size=settings.token_pool_size,
    min_mint_interval=settings.token_min_mint_interval,
)


def _raise_for_vk_error(code: int | None, msg: str, method: str) -> None:
    """VK hata kodunu doğru exception sınıfına çevirir."""
    if code in settings.vk_error_token:
        raise VkAuthError(f"VK token hatası ({code}): {msg}")
    if code in settings.vk_error_not_found:
        raise VkNotFoundError(f"Erişilemeyen/bulunamayan kaynak ({code}): {msg}")
    if code in settings.vk_error_rate or code in settings.vk_error_transient:
        raise VkTransientError(f"VK geçici hata ({code}): {msg}")
    raise VkScraperError(f"VK API hatası ({code}) [{method}]: {msg}")


class VkClient:
    """Thread-safe VK istemcisi: her thread kendi HTTP session'ını kullanır."""

    def __init__(
        self,
        request_delay: float | None = None,
        max_retries: int | None = None,
        pool: AnonTokenPool | None = None,
    ):
        self.request_delay = settings.request_delay_seconds if request_delay is None else request_delay
        self.max_retries = max(1, settings.max_retries if max_retries is None else max_retries)
        self.pool = pool or TOKEN_POOL
        self._local = threading.local()

    def _session(self) -> cffi_requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = self._local.session = _new_http_session()
        return sess

    def _send(self, method: str, params: dict, token: str) -> dict | list:
        url = (
            f"{settings.vk_api_base}/method/{method}"
            f"?v={settings.vk_api_version}&client_id={settings.vk_app_id}"
        )
        try:
            resp = self._session().post(
                url,
                data={**params, "access_token": token},
                headers=settings.vk_api_headers,
                timeout=30,
            )
        except Exception as exc:  # ağ hatası
            raise VkTransientError(f"Ağ hatası ({method}): {exc}") from exc

        if resp.status_code in (403, 429) or resp.status_code >= 500:
            raise VkTransientError(f"HTTP {resp.status_code} ({method})")
        if resp.status_code != 200:
            raise VkScraperError(f"Beklenmeyen HTTP {resp.status_code} ({method})")

        payload = resp.json()
        if "error" in payload:
            err = payload["error"]
            _raise_for_vk_error(err.get("error_code"), err.get("error_msg", "Bilinmeyen hata"), method)
        return payload["response"]

    def call(self, method: str, params: dict) -> dict | list:
        clean = {k: v for k, v in params.items() if v is not None}
        last_exc: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            token = self.pool.acquire()
            try:
                result = self._send(method, clean, token)
            except VkNotFoundError:
                raise                                   # tekrar denemenin anlamı yok
            except VkAuthError as exc:
                self.pool.invalidate(token)             # bozuk token'ı at, yenisiyle dene
                last_exc = exc
            except VkTransientError as exc:
                self.pool.cooldown(token, settings.token_cooldown_seconds)
                last_exc = exc
                # üstel bekleme + jitter: 1s, 2s, 4s ... (+0-0.5s rastgele)
                time.sleep(min(10.0, 2 ** (attempt - 1)) + random.uniform(0, 0.5))
            else:
                if self.request_delay > 0:
                    time.sleep(self.request_delay)
                return result
            # VkScraperError (kalıcı hata) yakalanmaz -> doğrudan yukarı çıkar

        if isinstance(last_exc, VkAuthError):
            raise last_exc
        raise VkTransientError(f"{method} {self.max_retries} denemede başarısız: {last_exc}") from last_exc
