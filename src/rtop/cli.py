"""Command-line options and configuration precedence."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

import typer

from rtop.config import Config, Theme, effective_refresh, load

TEST_HOOKS_ENV = "RTOP_ENABLE_TEST_HOOKS"


class CollectorKind(StrEnum):
    """Collector implementation requested from the command line."""

    NATIVE = "native"
    PSUTIL = "psutil"


class ThemeKind(StrEnum):
    """Theme override requested from the command line."""

    DARK = "dark"
    LIGHT = "light"


@dataclass(frozen=True)
class CLISettings:
    """Resolved CLI and configuration settings for application startup."""

    refresh_ms: int
    collector: CollectorKind
    theme: Theme
    config: Config
    config_diagnostic: str | None
    test_panic: bool


def validate_refresh(
    ctx: typer.Context, param: typer.CallbackParam, value: int | None
) -> int | None:
    """Reject CLI refresh intervals below the supported minimum."""
    if value is not None and value < 250:
        option_name = param.name.replace("_", "-")
        raise typer.BadParameter(
            f"--{option_name} must be at least 250 ms",
            ctx=ctx,
        )
    return value


def resolve_settings(
    *,
    config: Config,
    cli_refresh: int | None = None,
    cli_collector: CollectorKind | None = None,
    cli_theme: ThemeKind | None = None,
    config_diagnostic: str | None = None,
    test_panic: bool = False,
    platform: str | None = None,
) -> CLISettings:
    """Apply CLI overrides, then config values, then platform defaults."""
    current_platform = sys.platform if platform is None else platform
    default_collector = (
        CollectorKind.NATIVE if current_platform == "darwin" else CollectorKind.PSUTIL
    )
    return CLISettings(
        refresh_ms=effective_refresh(cli_refresh, config),
        collector=cli_collector or default_collector,
        theme=config.theme if cli_theme is None else Theme(cli_theme),
        config=config,
        config_diagnostic=config_diagnostic,
        test_panic=test_panic,
    )


app = typer.Typer(add_completion=False)


@app.command()
def cli(
    ctx: typer.Context,
    refresh_ms: Annotated[
        int | None,
        typer.Option("--refresh-ms", callback=validate_refresh),
    ] = None,
    collector: Annotated[
        CollectorKind | None,
        typer.Option("--collector"),
    ] = None,
    theme: Annotated[
        ThemeKind | None,
        typer.Option("--theme"),
    ] = None,
    test_panic: Annotated[
        bool,
        typer.Option("--test-panic", hidden=True),
    ] = False,
) -> CLISettings:
    """Configure RTOP startup options."""
    if test_panic and os.environ.get(TEST_HOOKS_ENV) != "1":
        raise typer.BadParameter(
            f"--test-panic requires {TEST_HOOKS_ENV}=1",
            param_hint="--test-panic",
        )

    config, diagnostic = load()
    settings = resolve_settings(
        config=config,
        cli_refresh=refresh_ms,
        cli_collector=collector,
        cli_theme=theme,
        config_diagnostic=diagnostic,
        test_panic=test_panic,
    )
    ctx.obj = settings
    return settings
