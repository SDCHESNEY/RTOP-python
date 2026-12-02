from __future__ import annotations

import errno
import subprocess
import sys
import time

import psutil
import pytest

from rtop.process.signal import (
    KillError,
    LaunchdProtected,
    NoSuchProcess,
    OsError,
    PermissionDenied,
    PidReused,
    SelfProtected,
    Signal,
    UnixProcessController,
    from_os_error,
    status_message,
)


def test_protected_pids_are_rejected_before_process_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_lookup(_pid: int) -> psutil.Process:
        raise AssertionError("protected PIDs must not be looked up")

    monkeypatch.setattr(psutil, "Process", unexpected_lookup)
    controller = UnixProcessController(monitor_pid=50)

    with pytest.raises(LaunchdProtected):
        controller.send(1, Signal.SIGTERM, 1.0)
    with pytest.raises(SelfProtected):
        controller.send(50, Signal.SIGTERM, 1.0)


def test_pid_reuse_is_rejected_before_os_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    class Process:
        def create_time(self) -> float:
            return 2.0

    def unexpected_kill(_pid: int, _sig: int) -> None:
        raise AssertionError("reused PID must not be signalled")

    monkeypatch.setattr(psutil, "Process", lambda _pid: Process())
    monkeypatch.setattr("rtop.process.signal.os.kill", unexpected_kill)

    with pytest.raises(PidReused):
        UnixProcessController(monitor_pid=50).send(60, Signal.SIGTERM, 1.0)


def test_controller_converts_os_kill_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Process:
        def create_time(self) -> float:
            return 1.0

    def denied(_pid: int, _sig: int) -> None:
        raise OSError(errno.EPERM, "denied")

    monkeypatch.setattr(psutil, "Process", lambda _pid: Process())
    monkeypatch.setattr("rtop.process.signal.os.kill", denied)

    with pytest.raises(PermissionDenied) as raised:
        UnixProcessController(monitor_pid=50).send(60, Signal.SIGTERM, 1.0)

    assert raised.value.errno == errno.EPERM
    assert raised.value.os_error is not None
    assert raised.value.__cause__ is raised.value.os_error


@pytest.mark.parametrize(
    ("code", "error_type", "message"),
    [
        (errno.ESRCH, NoSuchProcess, "No such process."),
        (
            errno.EPERM,
            PermissionDenied,
            "Permission denied; try running with elevated privileges.",
        ),
        (errno.EINVAL, OsError, f"OS error {errno.EINVAL} while signalling process."),
    ],
)
def test_os_errors_keep_errno_and_have_clear_status(
    code: int, error_type: type[KillError], message: str
) -> None:
    original = OSError(code, "failure")

    error = from_os_error(original)

    assert isinstance(error, error_type)
    assert error.errno == code
    assert status_message(error) == message
    if isinstance(error, OsError):
        assert error.code == code
    else:
        assert error.os_error is original


def test_controller_delivers_signal_to_a_real_child_process() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        deadline = time.monotonic() + 2.0
        while child.poll() is None and time.monotonic() < deadline:
            try:
                created = psutil.Process(child.pid).create_time()
                break
            except psutil.NoSuchProcess:
                time.sleep(0.01)
        else:
            pytest.fail("child process did not become available")

        UnixProcessController().send(child.pid, Signal.SIGTERM, created)

        assert child.wait(timeout=5) == -int(Signal.SIGTERM)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
