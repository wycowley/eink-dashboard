"""App settings, overridable with EINK_* environment variables (or a .env file)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

PANEL_WIDTH = 800
PANEL_HEIGHT = 480


class ModelPrice(BaseModel):
    """USD per million tokens. `cached_input` defaults to the `input` price."""

    input: float
    cached_input: float | None = None
    output: float


class OAuthClient(BaseModel):
    """The project's OAuth app with one provider. The secret, where the provider needs
    one, ships with the Pi's deploy config, never the repo."""

    client_id: str
    client_secret: str | None = None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EINK_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    db_filename: str = "dashboard.db"
    # The built web app (`npm run build`), served at `/` if present.
    frontend_dist: Path = Path(__file__).resolve().parents[2] / "frontend/dist/frontend/browser"

    # Gray levels for the /render PNG preview. The panel always shows 2 (partial refreshes are 1-bit).
    panel_gray_levels: Literal[2, 4] = 2
    # auto: the e-ink panel on a Pi with SPI enabled, otherwise no display loop.
    # mock: write each frame to <data_dir>/display.png.
    display_driver: Literal["auto", "epd7in5_v2", "mock", "none"] = "auto"
    # A full refresh clears partial-refresh ghosting on these boundaries (local time, from
    # midnight), only if anything changed since the last one. The panel otherwise refreshes
    # on the scheduler's minute tick, or at once on an explicit user action.
    display_full_refresh_hours: int = 1

    # auto: read the GPIO knob on a Pi.
    knob: Literal["auto", "gpio", "none"] = "auto"
    # How long the knob must be still before the screen changes.
    knob_settle_seconds: float = 0.3

    scheduler_enabled: bool = True
    scheduler_tick_seconds: float = 5.0
    automation_timeout_seconds: float = 60.0
    # How long the run log keeps each automation run.
    run_log_days: int = 7

    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    # By model name. Calls to a model that isn't listed are recorded without a cost.
    # Override with EINK_LLM_PRICES='{"<model>": {"input": 0.1, "cached_input": 0.01, "output": 0.5}}'
    llm_prices: dict[str, ModelPrice] = {
        "gpt-6-luna": ModelPrice(input=0.10, cached_input=0.01, output=0.50)
    }

    # Model calls per agent turn before it must wrap up.
    agent_max_steps: int = 15
    # The OAuth relay page, every provider's redirect_uri. See relay/.
    oauth_relay_url: str = "https://eink-4a12c.web.app/"
    # By provider id (see auth/providers.py), e.g.
    # EINK_OAUTH_CLIENTS='{"google": {"client_id": "...", "client_secret": "..."}}'
    oauth_clients: dict[str, OAuthClient] = {}
    # How long a turn waits for the user to answer a card in the chat.
    user_request_timeout_seconds: float = 900.0
    # Context size at which the web app suggests starting a new thread.
    agent_context_nudge_tokens: int = 100_000

    @property
    def db_path(self) -> Path:
        return self.data_dir / self.db_filename


@lru_cache
def get_settings() -> Settings:
    return Settings()
