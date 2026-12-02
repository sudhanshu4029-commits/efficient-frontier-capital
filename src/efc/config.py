"""Settings: config/settings.yaml, overridden by EFC_* environment variables."""

from datetime import datetime
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
ENV_FILE = ROOT / ".env"


class Limits(BaseModel):
    max_stock: float = 0.10
    max_sector: float = 0.25
    beta_min: float = 0.85
    beta_max: float = 1.15
    max_te: float = 0.06
    max_turnover: float = 0.30
    max_adv_frac: float = 0.05
    min_names: int = 20
    max_names: int = 30
    min_weight: float = 0.02


class CostRates(BaseModel):
    verified_on: str = "unverified"
    brokerage_pct: float = 0.0
    stt_pct: float = 0.001
    stamp_buy_pct: float = 0.00015
    exchange_pct: float = 0.0000307
    sebi_pct: float = 0.000001
    gst_pct: float = 0.18
    dp_sell_inr: float = 15.34
    slippage_bps: float = 5


class Schedule(BaseModel):
    timezone: str = "Asia/Kolkata"
    refresh_time: str = "18:30"
    rebalance_day: str = "mon"
    rebalance_time: str = "09:00"


class _YamlSource(PydanticBaseSettingsSource):
    def get_field_value(self, field, field_name):  # pragma: no cover - unused
        return None, field_name, False

    def __call__(self) -> dict:
        path = CONFIG_DIR / "settings.yaml"
        return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EFC_", env_nested_delimiter="__", extra="ignore",
                                      env_file_encoding="utf-8")

    db_path: Path = Path("data/efc.duckdb")
    raw_dir: Path = Path("data/raw")
    live_dir: Path = Path("live")
    reports_dir: Path = Path("reports")
    ollama_url: str = "http://localhost:11434"
    llm_provider: str | None = None   # EFC_LLM_PROVIDER forces every tier
    nav_inr: float = 10_000_000
    tau: float = 0.05
    window_months: int = 60
    min_obs_months: int = 36
    risk_aversion_clients: list[float] = [2, 4, 8]
    limits: Limits = Limits()
    schedule: Schedule = Schedule()
    costs: CostRates = CostRates()
    cash_buffer: float = 0.005
    live_start: datetime = datetime(2026, 12, 31, 15, 30)  # IST

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings,
                                   dotenv_settings, file_secret_settings):
        return (init_settings, env_settings, dotenv_settings, _YamlSource(settings_cls))

    def path(self, p: Path) -> Path:
        """Resolve a configured path against the project root."""
        return p if p.is_absolute() else ROOT / p


def get_settings() -> Settings:
    return Settings(_env_file=ENV_FILE if ENV_FILE.exists() else None)


@cache
def settings() -> Settings:
    """Cached settings for runtime code (tests call get_settings())."""
    return Settings()
