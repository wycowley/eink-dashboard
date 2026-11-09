"""App settings, overridable with EINK_* environment variables (or a .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PANEL_WIDTH = 800
PANEL_HEIGHT = 480


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EINK_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    db_filename: str = "dashboard.db"

    min_refresh_seconds: int = 60

    scheduler_enabled: bool = True
    scheduler_tick_seconds: float = 5.0
    automation_timeout_seconds: float = 60.0

    llm_provider: str = "openai"
    llm_model: str = "gpt-5.6-luna"

    @property
    def db_path(self) -> Path:
        return self.data_dir / self.db_filename


@lru_cache
def get_settings() -> Settings:
    return Settings()
