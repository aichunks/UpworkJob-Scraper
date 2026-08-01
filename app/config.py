from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    upwork_client_id: str = ""
    upwork_client_secret: str = ""
    upwork_redirect_uri: str = ""
    upwork_access_token: str = ""
    upwork_refresh_token: str = ""

    database_url: str = "sqlite:///./upwork_jobs.db"
    host: str = "0.0.0.0"
    port: int = 8000

    upwork_token_url: str = "https://www.upwork.com/api/v3/oauth2/token"
    upwork_auth_url: str = "https://www.upwork.com/ab/account-security/oauth2/authorize"
    upwork_graphql_url: str = "https://api.upwork.com/graphql"

    @property
    def effective_redirect_uri(self) -> str:
        if self.upwork_redirect_uri.strip():
            return self.upwork_redirect_uri.strip()
        return f"http://127.0.0.1:{self.port}/api/auth/callback"

    safe_mode: bool = True
    jobs_per_page: int = 20
    max_pages_per_keyword: int = 2
    request_delay_seconds: float = 3.0
    keyword_delay_seconds: float = 5.0
    min_hours_between_scrapes: float = 6.0
    stop_on_rate_limit: bool = True

    # Hire-status labeling (separate from scrapes; keep API usage tiny)
    hire_check_delay_seconds: float = 3.0
    hire_check_cooldown_hours: float = 48.0
    hire_check_default_limit: int = 40
    hire_check_min_job_age_days: float = 3.0
    hire_not_hired_after_days: float = 21.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
