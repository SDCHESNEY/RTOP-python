"""Guarded POSIX process signalling."""

from __future__ import annotations

import errno
import os
import signal as os_signal
from enum import IntEnum
from typing import Protocol

import psutil  # type: ignore[import-untyped]


class Signal(IntEnum):
    """Signals offered by the application."""

    SIGTERM = os_signal.SIGTERM
    SIGKILL = os_signal.SIGKILL
    SIGINT = os_signal.SIGINT
    SIGHUP = os_signal.SIGHUP
    SIGSTOP = os_signal.SIGSTOP
    SIGCONT = os_signal.SIGCONT

    @property
    def os_value(self) -> int:
        """Return the integer value expected by ``os.kill``."""
        return int(self.value)


class KillError(Exception):
    """Base error for a rejected or failed signal request."""

    def __init__(
        self, message: str | None = None, *, os_error: OSError | None = None
    ) -> None:
        super().__init__(message or self.__class__.__name__)
        self.os_error = os_error
        self.errno = os_error.errno if os_error is not None else None


class NoSuchProcess(KillError):
    """The target process no longer exists."""


class PermissionDenied(KillError):
    """The current user cannot signal the target process."""


class PidReused(KillError):
    """The PID now identifies a different process."""


class LaunchdProtected(KillError):
    """PID 1 cannot be signalled by the application."""


class SelfProtected(KillError):
    """The monitor process cannot signal itself."""


class OsError(KillError):
    """An operating-system error other than a known process-control error."""

    def __init__(self, code: int, *, os_error: OSError | None = None) -> None:
        super().__init__(f"OS error {code}", os_error=os_error)
        self.code = code


class ProcessController(Protocol):
    """Mockable boundary for sending a signal to an identified process."""

    def send(self, pid: int, sig: Signal, expected_create_time: float) -> None:
        """Send a signal only if the PID still has its expected identity."""


def from_os_error(exc: OSError) -> KillError:
    """Convert common OS errors while retaining the original errno."""
    if exc.errno == errno.ESRCH:
        return NoSuchProcess(os_error=exc)
    if exc.errno == errno.EPERM:
        return PermissionDenied(os_error=exc)
    return OsError(-1 if exc.errno is None else exc.errno, os_error=exc)


def status_message(error: KillError) -> str:
    """Format a concise user-facing process-control error."""
    if isinstance(error, NoSuchProcess):
        return "No such process."
    if isinstance(error, PermissionDenied):
        return "Permission denied; try running with elevated privileges."
    if isinstance(error, PidReused):
        return "Process identity changed; refusing to signal."
    if isinstance(error, LaunchdProtected):
        return "PID 1 is protected."
    if isinstance(error, SelfProtected):
        return "Cannot signal RTOP itself."
    if isinstance(error, OsError):
        return f"OS error {error.code} while signalling process."
    return str(error)


class UnixProcessController:
    """Send POSIX signals after PID protection and identity checks."""

    def __init__(self, monitor_pid: int | None = None) -> None:
        self.monitor_pid = os.getpid() if monitor_pid is None else monitor_pid

    @staticmethod
    def _current_start_time(pid: int) -> float:
        try:
            return float(psutil.Process(pid).create_time())
        except psutil.NoSuchProcess as exc:
            raise NoSuchProcess(os_error=exc) from exc
        except psutil.AccessDenied as exc:
            raise PermissionDenied(os_error=exc) from exc
        except OSError as exc:
            raise from_os_error(exc) from exc

    def send(self, pid: int, sig: Signal, expected_create_time: float) -> None:
        """Signal a process only if its current identity matches the snapshot."""
        if pid == 1:
            raise LaunchdProtected()
        if pid == self.monitor_pid:
            raise SelfProtected()
        if self._current_start_time(pid) != expected_create_time:
            raise PidReused()
        try:
            os.kill(pid, sig.os_value)
        except OSError as exc:
            raise from_os_error(exc) from exc
