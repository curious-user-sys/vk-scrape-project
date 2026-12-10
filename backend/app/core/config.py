# app/core/config.py
"""Uygulama ayarları. Değerler .env dosyasından / ortam değişkenlerinden okunur."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Veritabanı ---
    database_url: str = "postgresql+psycopg2://vkuser:vkpass@localhost:5432/vk_scrape"

    # --- Toplama varsayılanları ---
    default_post_limit: int = 20000
    max_scan_items: int = 50000         # tarih modunda taranacak en fazla gönderi
    request_delay_seconds: float = 0.5
    max_retries: int = 3

    # --- Eşzamanlılık (tek yerden yönetilir) ---
    task_workers: int = 24              # arka plan kuyruğunu tüketen işçi sayısı
    collection_workers: int = 16         # bir taramada paralel taranan kaynak sayısı
    comment_post_workers: int = 12       # yorum tamamlamada paralel gönderi sayısı
    comment_page_workers: int = 8       # bir gönderinin yorum sayfaları
    comment_thread_workers: int = 12     # bir yorumun alt yanıt sayfaları
    follower_parallel_pages: int = 20   # takipçi çekiminde paralel sayfa sayısı

    # --- Token havuzu ---
    token_pool_size: int = 40
    token_min_mint_interval: float = 0.3
    token_ttl_seconds: int = 20 * 3600
    token_cooldown_seconds: float = 1.0

    # --- VK ---
    vk_api_origin: str = "https://vk.ru"
    vk_api_base: str = "https://web.api.vk.ru"
    vk_login_base: str = "https://login.vk.ru"
    vk_app_id: int = 6287487
    vk_app_secret: str = "QbYic1K3lEV5kTGiqlq2"          
    vk_api_version: str = "5.289"
    vk_post_per_page: int = 20
    vk_anonymous_scopes: str = (
        "audio_anonymous,video_anonymous,photos_anonymous,profile_anonymous"
    )

    vk_error_token: set[int] = {5}
    vk_error_rate: set[int] = {6, 9, 29, 14}
    vk_error_transient: set[int] = {1, 10}
    vk_error_not_found: set[int] = {15, 18, 30, 113, 125, 203, 204, 220}

    # --- Dışa aktarım ---
    # API'den gelen export_dir yalnızca bu klasörün ALTINDA olabilir (path traversal koruması).
    export_base_dir: Path = Path.home() / "vk_exports"

    @property
    def vk_api_headers(self) -> dict[str, str]:
        return {
            "accept": "application/json, text/plain, */*",
            "origin": self.vk_api_origin,
            "referer": f"{self.vk_api_origin}/",
        }


settings = Settings()
