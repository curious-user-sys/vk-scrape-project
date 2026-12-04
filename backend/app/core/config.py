# app/core/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg2://vkuser:vkpass@localhost:5432/vk_scrape"
    default_post_limit: int = 100
    request_delay_seconds: float = 0.5
    max_retries: int = 3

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

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def vk_api_headers(self) -> dict[str, str]:
        return {
            "accept": "application/json, text/plain, */*",
            "origin": self.vk_api_origin,
            "referer": f"{self.vk_api_origin}/",
        }


settings = Settings()