from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import Mock

from rtop.cli import resolve_settings
from rtop.config import Config
from rtop.logging import init_logging, log_directory, shutdown_logging

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_log_directory_uses_platform_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("rtop.logging.user_log_path", lambda name: tmp_path / "logs")
    monkeypatch.setattr("rtop.logging.user_state_path", lambda name: tmp_path / "state")

    assert log_directory("darwin") == tmp_path / "logs"
    assert log_directory("linux") == tmp_path / "state"


def test_logging_records_json_and_exception(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("rtop.logging.log_directory", lambda: tmp_path)
    logger = init_logging()
    try:
        try:
            raise RuntimeError("failure details")
        except RuntimeError:
            logger.exception("Unhandled failure")
    finally:
        shutdown_logging()

    records = [
        json.loads(line)
        for line in (tmp_path / "rtop.log").read_text(encoding="utf-8").splitlines()
    ]
    assert records[0]["event"] == "Unhandled failure"
    assert "failure details" in records[0]["exception"]


def test_logging_rotates_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("rtop.logging.log_directory", lambda: tmp_path)
    monkeypatch.setattr("rtop.logging.MAX_LOG_BYTES", 100)
    monkeypatch.setattr("rtop.logging.BACKUP_COUNT", 1)
    logger = init_logging()
    try:
        logger.info("rotation test", detail="x" * 150)
        logger.info("rotation test", detail="y" * 150)
    finally:
        shutdown_logging()

    assert (tmp_path / "rtop.log").is_file()
    assert (tmp_path / "rtop.log.1").is_file()


def test_main_logs_config_warning_and_application_lifecycle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rtop import __main__

    settings = resolve_settings(
        config=Config(), config_diagnostic="Invalid configuration"
    )
    command = Mock()
    command.main.return_value = settings
    monkeypatch.setattr(__main__, "get_command", lambda app: command)
    monkeypatch.setattr(__main__, "run", Mock())
    monkeypatch.setattr("rtop.logging.log_directory", lambda: tmp_path)

    __main__.main()

    records = [
        json.loads(line)
        for line in (tmp_path / "rtop.log").read_text(encoding="utf-8").splitlines()
    ]
    events = [record["event"] for record in records]
    assert "Configuration warning" in events
    assert "Starting RTOP" in events
    assert "Shutting down RTOP" in events
    warning = next(
        record for record in records if record["event"] == "Configuration warning"
    )
    assert warning["diagnostic"] == "Invalid configuration"
