from __future__ import annotations

from typing import TYPE_CHECKING

from rtop.config import Config, Theme, effective_refresh, load, path

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_config_defaults() -> None:
    config = Config()

    assert config.refresh_ms == 1000
    assert config.default_sort == "cpu"
    assert config.theme is Theme.DARK
    assert config.visible_columns == ["pid", "user", "cpu", "memory", "command"]


def test_partial_configuration_uses_defaults(tmp_path: Path) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text('theme = "light"\n', encoding="utf-8")

    config, diagnostic = load(config_file)

    assert diagnostic is None
    assert config.theme is Theme.LIGHT
    assert config.refresh_ms == 1000
    assert config.default_sort == "cpu"


def test_missing_configuration_returns_defaults_without_diagnostic(
    tmp_path: Path,
) -> None:
    config, diagnostic = load(tmp_path / "missing.toml")

    assert config == Config()
    assert diagnostic is None


def test_invalid_toml_and_validation_return_defaults_with_diagnostic(
    tmp_path: Path,
) -> None:
    invalid_toml = tmp_path / "invalid.toml"
    invalid_toml.write_text("refresh_ms = [", encoding="utf-8")
    config, diagnostic = load(invalid_toml)
    assert config == Config()
    assert diagnostic is not None
    assert "Invalid TOML" in diagnostic

    invalid_value = tmp_path / "invalid-value.toml"
    invalid_value.write_text('theme = "blue"\n', encoding="utf-8")
    config, diagnostic = load(invalid_value)
    assert config == Config()
    assert diagnostic is not None
    assert "Invalid configuration" in diagnostic


def test_read_error_returns_defaults_with_diagnostic(tmp_path: Path) -> None:
    config, diagnostic = load(tmp_path)

    assert config == Config()
    assert diagnostic is not None
    assert "Unable to read configuration" in diagnostic


def test_invalid_encoding_returns_defaults_with_diagnostic(tmp_path: Path) -> None:
    config_file = tmp_path / "invalid-encoding.toml"
    config_file.write_bytes(b"\xff")

    config, diagnostic = load(config_file)

    assert config == Config()
    assert diagnostic is not None
    assert "Unable to read configuration" in diagnostic


def test_path_uses_platformdirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import rtop.config

    monkeypatch.setattr(rtop.config, "user_config_path", lambda name: tmp_path / name)

    assert path() == tmp_path / "rtop" / "config.toml"


def test_effective_refresh_prefers_cli_and_clamps_to_minimum() -> None:
    config = Config(refresh_ms=500)

    assert effective_refresh(None, config) == 500
    assert effective_refresh(1000, config) == 1000
    assert effective_refresh(200, config) == 250
    assert effective_refresh(None, Config(refresh_ms=200)) == 250
