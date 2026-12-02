"""Terminal cleanup that leaves terminal control to Textual."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from types import TracebackType

ExceptionHook = Callable[
    [type[BaseException], BaseException, TracebackType | None], None
]


class TerminalSession:
    """Flush terminal output and chain exceptions while Textual owns the TTY."""

    def __init__(self) -> None:
        self._restore_lock = threading.Lock()
        self._restored = False
        self._entered = False
        self._previous_hook: ExceptionHook | None = None
        self._exception_hook: ExceptionHook | None = None

    def __enter__(self) -> TerminalSession:
        if self._entered:
            raise RuntimeError("TerminalSession cannot be entered more than once")
        self._entered = True
        self._previous_hook = sys.excepthook
        self._exception_hook = self._handle_exception
        sys.excepthook = self._exception_hook
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        try:
            self.restore()
        finally:
            if (
                self._exception_hook is not None
                and sys.excepthook is self._exception_hook
            ):
                previous_hook = self._previous_hook
                if previous_hook is not None:
                    sys.excepthook = previous_hook

    def restore(self) -> None:
        """Flush pending output once; Textual restores the terminal modes."""
        with self._restore_lock:
            if self._restored:
                return
            sys.stdout.flush()
            self._restored = True

    def _handle_exception(
        self,
        exc_type: type[BaseException],
        exc_value: BaseException,
        traceback: TracebackType | None,
    ) -> None:
        try:
            self.restore()
        finally:
            previous_hook = self._previous_hook
            if (
                self._exception_hook is not None
                and sys.excepthook is self._exception_hook
                and previous_hook is not None
            ):
                sys.excepthook = previous_hook
            if previous_hook is not None:
                previous_hook(exc_type, exc_value, traceback)
