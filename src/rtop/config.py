"""Configuration loading and runtime settings."""

from __future__ import annotations

import tomllib
from enum import StrEnum
from typing import TYPE_CHECKING

from platformdirs import user_config_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

MIN_REFRESH_MS = 250


class Theme(StrEnum):
    """Supported application themes."""

    DARK = "dark"
    LIGHT = "light"


class Config(BaseModel):
    """Validated user configuration."""

    model_config = ConfigDict(extra="forbid")

    refresh_ms: int = 1000
    default_sort: str = "cpu"
    theme: Theme = Theme.DARK
    visible_columns: list[str] = Field(
        default_factory=lambda: ["pid", "user", "cpu", "memory", "command"]
    )


def path() -> Path:
    """Return the platform-specific path to the configuration file."""
    return user_config_path("rtop") / "config.toml"


def load(path_override: Path | None = None) -> tuple[Config, str | None]:
    """Load configuration, returning defaults and a diagnostic on failure."""
    config_path = path() if path_override is None else path_override
    try:
        contents = config_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Config(), None
    except UnicodeError as exc:
        return Config(), f"Unable to read configuration at {config_path}: {exc}"
    except OSError as exc:
        return Config(), f"Unable to read configuration at {config_path}: {exc}"

    try:
        data: dict[str, Any] = tomllib.loads(contents)
    except tomllib.TOMLDecodeError as exc:
        return Config(), f"Invalid TOML in configuration at {config_path}: {exc}"

    try:
        return Config.model_validate(data), None
    except ValidationError as exc:
        return Config(), f"Invalid configuration at {config_path}: {exc}"


def effective_refresh(cli_refresh: int | None, config: Config) -> int:
    """Select the refresh interval and enforce the supported minimum."""
    requested_refresh = config.refresh_ms if cli_refresh is None else cli_refresh
    return max(MIN_REFRESH_MS, requested_refresh)
