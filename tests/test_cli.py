from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import Mock

from typer.testing import CliRunner

from rtop.cli import CollectorKind, ThemeKind, app, resolve_settings
from rtop.config import Config, Theme

if TYPE_CHECKING:
    import pytest

runner = CliRunner()


def test_resolve_settings_applies_cli_precedence() -> None:
    config = Config(refresh_ms=500, theme=Theme.DARK)

    settings = resolve_settings(
        config=config,
        cli_refresh=750,
        cli_collector=CollectorKind.PSUTIL,
        cli_theme=ThemeKind.LIGHT,
        platform="darwin",
    )

    assert settings.refresh_ms == 750
    assert settings.collector is CollectorKind.PSUTIL
    assert settings.theme is Theme.LIGHT


def test_resolve_settings_uses_config_and_platform_defaults() -> None:
    config = Config(refresh_ms=500, theme=Theme.LIGHT)

    settings = resolve_settings(config=config, platform="darwin")

    assert settings.refresh_ms == 500
    assert settings.collector is CollectorKind.NATIVE
    assert settings.theme is Theme.LIGHT

    linux_settings = resolve_settings(config=config, platform="linux")
    assert linux_settings.collector is CollectorKind.PSUTIL


def test_cli_parses_enum_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    import rtop.cli

    monkeypatch.setattr(rtop.cli, "load", lambda: (Config(), None))
    resolve_settings_spy = Mock(wraps=resolve_settings)
    monkeypatch.setattr(rtop.cli, "resolve_settings", resolve_settings_spy)

    result = runner.invoke(
        app,
        ["--refresh-ms", "250", "--collector", "psutil", "--theme", "light"],
    )

    assert result.exit_code == 0
    resolve_settings_spy.assert_called_once()
    assert resolve_settings_spy.call_args.kwargs["cli_refresh"] == 250
    assert (
        resolve_settings_spy.call_args.kwargs["cli_collector"] is CollectorKind.PSUTIL
    )
    assert resolve_settings_spy.call_args.kwargs["cli_theme"] is ThemeKind.LIGHT


def test_cli_rejects_refresh_below_minimum() -> None:
    result = runner.invoke(app, ["--refresh-ms", "249"])

    assert result.exit_code != 0
    assert "at least 250 ms" in result.output


def test_cli_help_hides_test_panic() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--test-panic" not in result.output


def test_test_panic_requires_explicit_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RTOP_ENABLE_TEST_HOOKS", raising=False)

    result = runner.invoke(app, ["--test-panic"])

    assert result.exit_code != 0
    assert "RTOP_ENABLE_TEST_HOOKS=1" in result.output


def test_test_panic_is_allowed_with_explicit_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import rtop.cli

    monkeypatch.setenv("RTOP_ENABLE_TEST_HOOKS", "1")
    monkeypatch.setattr(rtop.cli, "load", lambda: (Config(), None))
    resolve_settings_spy = Mock(wraps=resolve_settings)
    monkeypatch.setattr(rtop.cli, "resolve_settings", resolve_settings_spy)

    result = runner.invoke(app, ["--test-panic"])

    assert result.exit_code == 0
    resolve_settings_spy.assert_called_once()
    assert resolve_settings_spy.call_args.kwargs["test_panic"] is True
