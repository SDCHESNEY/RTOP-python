from __future__ import annotations

import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

from rtop.terminal import TerminalSession


def _run_in_pty(
    arguments: list[str],
    key: bytes | None,
    home: Path,
    executable: Path | None = None,
) -> tuple[int, bytes, bool, bool]:
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    initial_attributes = termios.tcgetattr(slave)
    environment = os.environ.copy()
    environment.update(
        HOME=str(home),
        XDG_STATE_HOME=str(home),
        RTOP_ENABLE_TEST_HOOKS="1",
    )
    command = (
        [sys.executable, "-c", "from rtop.__main__ import main; main()"]
        if executable is None
        else [str(executable)]
    )
    process = subprocess.Popen(
        [
            *command,
            "--collector",
            "psutil",
            *arguments,
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=environment,
    )
    output = bytearray()
    key_sent = False
    deadline = time.monotonic() + 10
    try:
        while process.poll() is None and time.monotonic() < deadline:
            readable, _, _ = select.select([master], [], [], 0.1)
            if readable:
                try:
                    output.extend(os.read(master, 8192))
                except OSError:
                    break
            if key is not None and not key_sent and b"\x1b[?1049h" in output:
                os.write(master, key)
                key_sent = True
        if process.poll() is None:
            process.terminate()
        return_code = process.wait(timeout=3)
        while select.select([master], [], [], 0.05)[0]:
            try:
                output.extend(os.read(master, 8192))
            except OSError:
                break
        restored = termios.tcgetattr(slave) == initial_attributes
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=3)
        os.close(master)
        os.close(slave)
    return return_code, bytes(output), restored, key_sent


def _assert_terminal_controls_restored(output: bytes) -> None:
    assert b"\x1b[?1049l" in output
    assert b"\x1b[?25h" in output
    assert b"\x1b[?1000l" in output


class FlushCounter:
    def __init__(self) -> None:
        self.flush_count = 0

    def flush(self) -> None:
        self.flush_count += 1


def test_restore_is_idempotent_and_restores_exception_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = FlushCounter()
    previous_hook = Mock()
    monkeypatch.setattr(sys, "stdout", output)
    monkeypatch.setattr(sys, "excepthook", previous_hook)

    with TerminalSession() as session:
        session.restore()
        session.restore()

    assert output.flush_count == 1
    assert sys.excepthook is previous_hook


def test_exception_hook_restores_before_chaining(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = FlushCounter()
    previous_hook = Mock()
    monkeypatch.setattr(sys, "stdout", output)
    monkeypatch.setattr(sys, "excepthook", previous_hook)
    error = RuntimeError("test failure")

    with TerminalSession():
        sys.excepthook(RuntimeError, error, None)

    assert output.flush_count == 1
    previous_hook.assert_called_once_with(RuntimeError, error, None)
    assert sys.excepthook is previous_hook


def test_textual_restores_terminal_on_normal_quit(tmp_path: Path) -> None:
    return_code, output, restored, key_sent = _run_in_pty([], b"q", tmp_path)

    assert return_code == 0
    assert key_sent
    assert restored
    _assert_terminal_controls_restored(output)


def test_textual_restores_terminal_on_ctrl_c(tmp_path: Path) -> None:
    return_code, output, restored, key_sent = _run_in_pty([], b"\x03", tmp_path)

    assert return_code == 0
    assert key_sent
    assert restored
    _assert_terminal_controls_restored(output)


def test_test_panic_logs_exception_and_restores_terminal(tmp_path: Path) -> None:
    return_code, output, restored, _ = _run_in_pty(["--test-panic"], None, tmp_path)

    assert return_code == 1
    assert restored
    _assert_terminal_controls_restored(output)
    log_files = list(tmp_path.rglob("rtop.log"))
    assert len(log_files) == 1
    assert "RTOP test panic" in log_files[0].read_text(encoding="utf-8")


def test_frozen_executable_runs_in_pty(tmp_path: Path) -> None:
    executable = os.environ.get("RTOP_FROZEN_EXECUTABLE")
    if executable is None:
        pytest.skip("RTOP_FROZEN_EXECUTABLE is set by the PyInstaller CI step")

    return_code, output, restored, key_sent = _run_in_pty(
        [], b"q", tmp_path, Path(executable)
    )

    assert return_code == 0
    assert key_sent
    assert restored
    _assert_terminal_controls_restored(output)
