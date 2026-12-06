# app/scraper/vk_client.py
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

HTTP_TIMEOUT_SECONDS = 30
TOKEN_REFRESH_MARGIN_SECONDS = 1800
DEFAULT_TOKEN_TTL_SECONDS = 24 * 3600


def _raise_for_error_code(code: int | None, msg: str) -> None:
    """VK API hata kodunu uygun özel istisna sınıfına dönüştürür."""
    if code in settings.vk_error_not_found:
        raise VkNotFoundError(
            f"Erişilemeyen/bulunamayan kaynak ({code}): {msg}"
        )
    if code in settings.vk_error_rate or code in settings.vk_error_transient:
        raise VkTransientError(f"VK geçici hata ({code}): {msg}")
    raise VkScraperError(f"VK API hatası ({code}): {msg}")


class VkClient:
    """VK API ile HTTP iletişimini, anonim token yönetimini ve retry akışını yönetir."""

    def __init__(self, request_delay: float | None = None, max_retries: int | None = None):
        self.request_delay = (
            settings.request_delay_seconds if request_delay is None else request_delay
        )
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
                    "scopes": settings.vk_anonymous_scopes,
                    "version": 1,
                    "app_id": settings.vk_app_id,
                },
                headers=settings.vk_api_headers,
                timeout=HTTP_TIMEOUT_SECONDS,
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

        expires = float(data.get("expired_at") or (time.time() + DEFAULT_TOKEN_TTL_SECONDS))
        return token, expires

    def _get_token(self, force: bool = False) -> str:
        with self._token_lock:
            if not force and self._token and time.time() < self._token_expires - TOKEN_REFRESH_MARGIN_SECONDS:
                return self._token
            self._token, self._token_expires = self._mint_token()
            return self._token

    def call(self, method: str, params: dict) -> dict | list:
        """Verilen VK API metodunu çağırır, hata kodlarını sınıflandırır ve geçici hatalarda retry yapar."""
        clean_params = {k: v for k, v in params.items() if v is not None}
        token_refreshed = False

        for attempt in range(1, self.max_retries + 1):
            try:
                token = self._get_token()
                url = (
                    f"{settings.vk_api_base}/method/{method}"
                    f"?v={settings.vk_api_version}&client_id={settings.vk_app_id}"
                )
                resp = self._session.post(
                    url,
                    data={**clean_params, "access_token": token},
                    headers=settings.vk_api_headers,
                    timeout=HTTP_TIMEOUT_SECONDS,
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

                    if code in settings.vk_error_token:
                        if not token_refreshed:
                            token_refreshed = True
                            self._get_token(force=True)
                            continue
                        raise VkAuthError(f"VK yetkilendirme hatası ({code}): {msg}")
                    _raise_for_error_code(code, msg)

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
                time.sleep(2 * attempt)

        raise VkTransientError(f"{method} için maksimum deneme aşıldı.")
