# app/core/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg2://vkuser:vkpass@localhost:5432/vk_scrape"
    default_post_limit: int = 100
    request_delay_seconds: float = 0.5
    max_retries: int = 3

    
    # VK API
    vk_api_base: str = "https://web.api.vk.ru"
    vk_login_base: str = "https://login.vk.ru"
    vk_app_id: int = 6287487
    vk_app_secret: str = ""
    vk_api_version: str = "5.289"
    vk_api_anonymus_scopes: str = (
        "audio_anonymous,video_anonymous,photos_anonymous,profile_anonymous"
    )
    
        # VK HTTP Headers
    vk_api_accept: str = "application/json, text/plain, */*"
    vk_api_origin: str = "https://vk.ru"
    vk_api_referer: str = "https://vk.ru/"

    # VK Token
    vk_token_refresh_buffer: int = 1800
    vk_token_default_lifetime: int = 86400

    # VK Error Codes
    vk_error_token: set[int] = {5}
    vk_error_rate: set[int] = {6, 9, 29, 14}
    vk_error_transient: set[int] = {1, 10}
    vk_error_not_found: set[int] = {15, 18, 30, 113, 125, 203, 204, 220}

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )

    @property
    def vk_api_headers(self) -> dict:
        return {
            "accept": self.vk_api_accept,
            "origin": self.vk_api_origin,
            "referer": self.vk_api_referer,
        }


settings = Settings()