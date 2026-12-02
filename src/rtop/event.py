"""Typed events, cooperative workers, and input-to-action translation."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

from rtop.app import Action, AppState, OverlayMode
from rtop.process.sort import SortKey

if TYPE_CHECKING:
    from collections.abc import Callable

    from rtop.collector import Snapshot, SystemCollector
    from rtop.process.signal import Signal


class Event(StrEnum):
    """Kinds of values carried through the application event queue."""

    KEY = "key"
    MOUSE = "mouse"
    RESIZE = "resize"
    TICK = "tick"
    SNAPSHOT = "snapshot"
    INPUT_ERROR = "input-error"


class MouseButton(StrEnum):
    """Mouse inputs translated by the public Textual event handlers."""

    LEFT = "left"
    SCROLL_UP = "scroll-up"
    SCROLL_DOWN = "scroll-down"
    OTHER = "other"


@dataclass(frozen=True)
class KeyEvent:
    """A Textual key press, retaining its printable character when available."""

    key: str
    character: str | None = None
    kind: ClassVar[Event] = Event.KEY


@dataclass(frozen=True)
class MouseEvent:
    """A mouse action using screen-relative row and column coordinates."""

    row: int
    column: int
    button: MouseButton
    kind: ClassVar[Event] = Event.MOUSE


@dataclass(frozen=True)
class ResizeEvent:
    """Terminal dimensions reported by Textual."""

    width: int
    height: int
    kind: ClassVar[Event] = Event.RESIZE


@dataclass(frozen=True)
class TickEvent:
    """One-second clock tick."""

    monotonic_time: float
    kind: ClassVar[Event] = Event.TICK


@dataclass(frozen=True)
class SnapshotEvent:
    """A collected system snapshot."""

    snapshot: Snapshot
    kind: ClassVar[Event] = Event.SNAPSHOT


@dataclass(frozen=True)
class InputErrorEvent:
    """A worker failure delivered to the main event loop."""

    source: str
    error_type: str
    message: str
    kind: ClassVar[Event] = Event.INPUT_ERROR


type EventPayload = (
    KeyEvent | MouseEvent | ResizeEvent | TickEvent | SnapshotEvent | InputErrorEvent
)
type EventQueue = queue.Queue[EventPayload]
type WorkerTarget = Callable[[EventQueue, threading.Event], None]


@dataclass(frozen=True)
class KeyBinding:
    """Key help metadata and the overlays where a binding is valid."""

    key: str
    description: str
    action: Action
    overlays: frozenset[OverlayMode]


_ALL_OVERLAYS = frozenset(OverlayMode)
_NORMAL = frozenset({OverlayMode.NONE})
_CONFIRM_OVERLAYS = frozenset({OverlayMode.KILL_CONFIRM, OverlayMode.EXTRA_CONFIRM})
_SIGNAL_OVERLAYS = frozenset({OverlayMode.SIGNAL_PICKER})
_CLOSABLE_OVERLAYS = frozenset({OverlayMode.DETAIL, OverlayMode.HELP})

KEY_BINDINGS: list[KeyBinding] = [
    KeyBinding("ctrl+c", "Quit", Action.QUIT, _ALL_OVERLAYS),
    KeyBinding("ctrl+q", "Quit", Action.QUIT, _ALL_OVERLAYS),
    KeyBinding("up", "Move selection up", Action.UP, _NORMAL),
    KeyBinding("down", "Move selection down", Action.DOWN, _NORMAL),
    KeyBinding("pageup", "Move selection up one page", Action.PAGE_UP, _NORMAL),
    KeyBinding("pagedown", "Move selection down one page", Action.PAGE_DOWN, _NORMAL),
    KeyBinding("home", "Select first process", Action.HOME, _NORMAL),
    KeyBinding("end", "Select last process", Action.END, _NORMAL),
    KeyBinding("tab", "Next sort key", Action.SORT_NEXT, _NORMAL),
    KeyBinding("shift+tab", "Previous sort key", Action.SORT_PREVIOUS, _NORMAL),
    KeyBinding("s", "Reverse sort direction", Action.SORT_DIRECTION, _NORMAL),
    KeyBinding("/", "Edit process filter", Action.SET_FILTER, _NORMAL),
    KeyBinding("x", "Clear process filter", Action.CLEAR_FILTER, _NORMAL),
    KeyBinding("p", "Pause or resume sampling", Action.TOGGLE_PAUSE, _NORMAL),
    KeyBinding("t", "Toggle process tree", Action.TOGGLE_TREE, _NORMAL),
    KeyBinding("enter", "Show process details", Action.OPEN_DETAIL, _NORMAL),
    KeyBinding("?", "Show help", Action.OPEN_HELP, _NORMAL),
    KeyBinding("k", "Request process signal", Action.REQUEST_KILL, _NORMAL),
    KeyBinding(
        "v",
        "Choose process signal",
        Action.NEXT_SIGNAL,
        _NORMAL | _CONFIRM_OVERLAYS,
    ),
    KeyBinding("q", "Quit", Action.QUIT, _NORMAL),
    KeyBinding("escape", "Cancel confirmation", Action.CANCEL, _CONFIRM_OVERLAYS),
    KeyBinding("n", "Cancel confirmation", Action.CANCEL, _CONFIRM_OVERLAYS),
    KeyBinding("enter", "Confirm action", Action.CONFIRM, _CONFIRM_OVERLAYS),
    KeyBinding("y", "Confirm action", Action.CONFIRM, _CONFIRM_OVERLAYS),
    KeyBinding("up", "Previous signal", Action.PREVIOUS_SIGNAL, _SIGNAL_OVERLAYS),
    KeyBinding("left", "Previous signal", Action.PREVIOUS_SIGNAL, _SIGNAL_OVERLAYS),
    KeyBinding("down", "Next signal", Action.NEXT_SIGNAL, _SIGNAL_OVERLAYS),
    KeyBinding("right", "Next signal", Action.NEXT_SIGNAL, _SIGNAL_OVERLAYS),
    KeyBinding("enter", "Select signal", Action.CONFIRM, _SIGNAL_OVERLAYS),
    KeyBinding("escape", "Close signal picker", Action.CANCEL, _SIGNAL_OVERLAYS),
    KeyBinding("enter", "Close overlay", Action.CLOSE_OVERLAY, _CLOSABLE_OVERLAYS),
    KeyBinding("escape", "Close overlay", Action.CLOSE_OVERLAY, _CLOSABLE_OVERLAYS),
]


class Worker:
    """Run one cooperative background task and report uncaught failures."""

    def __init__(
        self,
        name: str,
        target: WorkerTarget,
        event_queue: EventQueue,
        *,
        join_timeout: float = 5.0,
    ) -> None:
        self.name = name
        self.stop_event = threading.Event()
        self._target = target
        self._event_queue = event_queue
        self._join_timeout = join_timeout
        self._thread = threading.Thread(
            target=self._run,
            name=f"rtop-{name}",
            daemon=True,
        )
        self._started = False

    @property
    def is_alive(self) -> bool:
        """Whether the worker thread is currently running."""
        return self._thread.is_alive()

    def start(self) -> None:
        """Start the worker exactly once."""
        if self._started:
            raise RuntimeError(f"Worker {self.name!r} has already been started")
        self._thread.start()
        self._started = True

    def stop(self) -> None:
        """Request cooperative shutdown and fail explicitly if it hangs."""
        self.stop_event.set()
        if not self._started:
            return
        self._thread.join(self._join_timeout)
        if self._thread.is_alive():
            raise TimeoutError(f"Worker {self.name!r} did not stop in time")

    def __enter__(self) -> Worker:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    def _run(self) -> None:
        try:
            self._target(self._event_queue, self.stop_event)
        except Exception as exc:
            self._event_queue.put(
                InputErrorEvent(
                    source=self.name,
                    error_type=type(exc).__name__,
                    message=str(exc),
                )
            )


class WorkerSet:
    """Own and shut down the sampler and clock workers."""

    def __init__(self, workers: tuple[Worker, ...], event_queue: EventQueue) -> None:
        self.workers = workers
        self.event_queue = event_queue
        self._stopped = False

    @classmethod
    def start(
        cls,
        collector: SystemCollector,
        refresh_ms: int,
        event_queue: EventQueue | None = None,
    ) -> WorkerSet:
        """Start sampling and tick workers using a shared unbounded queue.

        The background producers are rate-limited to at most four snapshots
        and one tick per second. Input is enqueued by Textual's public handlers
        on the UI thread, not by a polling worker. An unbounded queue prevents
        dropping user input, snapshots, or worker failures during brief UI
        stalls; the application drains it continuously on its event loop.
        """
        if refresh_ms < 250:
            raise ValueError("refresh_ms must be at least 250")
        if event_queue is not None and event_queue.maxsize != 0:
            raise ValueError("event_queue must be unbounded")
        events: EventQueue = queue.Queue() if event_queue is None else event_queue
        workers = (
            Worker(
                "sampler",
                lambda event_queue, stop: _sampling_loop(
                    collector, refresh_ms, event_queue, stop
                ),
                events,
            ),
            Worker("ticker", _periodic_loop, events),
        )
        started: list[Worker] = []
        try:
            for worker in workers:
                worker.start()
                started.append(worker)
        except Exception:
            for worker in reversed(started):
                worker.stop()
            raise
        return cls(workers, events)

    def stop(self) -> None:
        """Stop every worker, then report the first shutdown failure."""
        if self._stopped:
            return
        self._stopped = True
        first_error: Exception | None = None
        for worker in reversed(self.workers):
            try:
                worker.stop()
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

    def __enter__(self) -> WorkerSet:
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()


def _sampling_loop(
    collector: SystemCollector,
    refresh_ms: int,
    event_queue: EventQueue,
    stop_event: threading.Event,
) -> None:
    interval = refresh_ms / 1000
    while not stop_event.is_set():
        event_queue.put(SnapshotEvent(collector.refresh()))
        if stop_event.wait(interval):
            return


def _periodic_loop(event_queue: EventQueue, stop_event: threading.Event) -> None:
    while not stop_event.wait(1.0):
        event_queue.put(TickEvent(time.monotonic()))


def action_for_key(key: str, state: AppState) -> Action:
    """Translate normal keys while keeping explicitly global keys available."""
    normalized_key = key.casefold()
    for binding in KEY_BINDINGS:
        is_global = binding.overlays == _ALL_OVERLAYS
        is_normal = (
            state.overlay is OverlayMode.NONE and OverlayMode.NONE in binding.overlays
        )
        if binding.key == normalized_key and (is_global or is_normal):
            return binding.action
    return Action.NOOP


def action_for_key_with_overlay(key: str, state: AppState) -> Action:
    """Translate a key using only bindings allowed by the active overlay."""
    normalized_key = key.casefold()
    for binding in KEY_BINDINGS:
        if binding.key == normalized_key and state.overlay in binding.overlays:
            return binding.action
    return Action.NOOP


def action_for_mouse(
    event: MouseEvent, state: AppState
) -> tuple[Action, str | int | SortKey | Signal | None]:
    """Translate mouse navigation and header clicks for the fixed Phase 5 layout."""
    if state.overlay is not OverlayMode.NONE:
        return Action.NOOP, None
    if event.button is MouseButton.SCROLL_UP:
        return Action.UP, None
    if event.button is MouseButton.SCROLL_DOWN:
        return Action.DOWN, None
    if event.button is not MouseButton.LEFT:
        return Action.NOOP, None
    if event.row == 8:
        if event.column < 10:
            sort_key = SortKey.PID
        elif event.column < 24:
            sort_key = SortKey.USER
        elif event.column < 36:
            sort_key = SortKey.CPU
        elif event.column < 48:
            sort_key = SortKey.MEMORY
        else:
            sort_key = SortKey.NAME
        return Action.SET_SORT, sort_key
    if event.row >= 9:
        return Action.SELECT_INDEX, event.row - 9
    return Action.NOOP, None


def route_event(event: EventPayload, state: AppState) -> bool:
    """Apply state-changing events on the caller's (Textual) event loop."""
    if isinstance(event, SnapshotEvent):
        state.update(Action.SNAPSHOT, event.snapshot)
        return True
    if isinstance(event, InputErrorEvent):
        state.update(
            Action.INPUT_ERROR,
            f"{event.source} worker failed ({event.error_type}): {event.message}",
        )
        return True
    if isinstance(event, KeyEvent):
        if event.key.casefold() == "/" and state.overlay is OverlayMode.NONE:
            return False
        action = action_for_key_with_overlay(event.key, state)
        if action is Action.NOOP:
            return False
        filter_payload = state.filter_query if action is Action.SET_FILTER else None
        state.update(action, filter_payload)
        return True
    if isinstance(event, MouseEvent):
        action, mouse_payload = action_for_mouse(event, state)
        if action is Action.NOOP:
            return False
        state.update(action, mouse_payload)
        return True
    return isinstance(event, (ResizeEvent, TickEvent))
