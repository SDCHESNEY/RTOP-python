"""Textual adapter for public terminal events and the application event queue."""

from __future__ import annotations

import queue
from typing import TYPE_CHECKING

from textual.app import App, ComposeResult
from textual.widgets import Static

from rtop.app import Action, AppState, OverlayMode
from rtop.event import (
    EventQueue,
    KeyEvent,
    MouseButton,
    MouseEvent,
    ResizeEvent,
    WorkerSet,
    route_event,
)

if TYPE_CHECKING:
    from textual import events


class RtopApp(App[None]):
    """Minimal Textual shell; state transitions remain in ``AppState``."""

    TITLE = "RTOP"

    def __init__(
        self,
        state: AppState,
        workers: WorkerSet,
    ) -> None:
        super().__init__()
        self.state = state
        self.worker_set = workers
        self._event_queue: EventQueue = self.worker_set.event_queue
        self._filter_buffer: str | None = None
        self._original_filter = ""

    def compose(self) -> ComposeResult:
        """Create a small status view until the full Phase 6 layout is added."""
        yield Static(self._display_text(), id="monitor")

    def on_mount(self) -> None:
        """Drain worker events on Textual's main event loop."""
        self.set_interval(0.05, self._drain_events)
        self._update_display()

    def on_key(self, event: events.Key) -> None:
        """Forward keyboard input through Textual's public event handler."""
        if event.key.casefold() in {"ctrl+c", "ctrl+q"}:
            event.prevent_default()
        self._event_queue.put_nowait(KeyEvent(event.key, event.character))

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """Forward a left click without polling Textual's private input queue."""
        button = MouseButton.LEFT if event.button == 1 else MouseButton.OTHER
        self._event_queue.put_nowait(MouseEvent(event.screen_y, event.screen_x, button))

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        """Forward mouse-wheel navigation from a public Textual handler."""
        self._event_queue.put_nowait(
            MouseEvent(event.screen_y, event.screen_x, MouseButton.SCROLL_UP)
        )

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        """Forward mouse-wheel navigation from a public Textual handler."""
        self._event_queue.put_nowait(
            MouseEvent(event.screen_y, event.screen_x, MouseButton.SCROLL_DOWN)
        )

    def on_resize(self, event: events.Resize) -> None:
        """Forward terminal size changes through the shared event queue."""
        self._event_queue.put_nowait(ResizeEvent(event.size.width, event.size.height))

    def _drain_events(self) -> None:
        updated = False
        while True:
            try:
                event = self._event_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(event, KeyEvent):
                updated = self._handle_key(event) or updated
            else:
                updated = route_event(event, self.state) or updated

            if not self.state.running:
                self.exit()
                return

        if updated and self.state.running:
            self._update_display()
            self.refresh()

    def _handle_key(self, event: KeyEvent) -> bool:
        key = event.key.casefold()
        if key in {"ctrl+c", "ctrl+q"}:
            return route_event(event, self.state)
        if self._filter_buffer is not None:
            if key == "escape":
                self._filter_buffer = None
                self.state.update(Action.SET_FILTER, self._original_filter)
            elif key in ("enter", "return"):
                self._filter_buffer = None
            elif key in ("backspace", "ctrl+h"):
                self._filter_buffer = self._filter_buffer[:-1]
                self.state.update(Action.SET_FILTER, self._filter_buffer)
            elif event.character is not None and event.character.isprintable():
                self._filter_buffer += event.character
                self.state.update(Action.SET_FILTER, self._filter_buffer)
            else:
                return False
            return True

        if key == "/" and self.state.overlay is OverlayMode.NONE:
            self._original_filter = self.state.filter_query
            self._filter_buffer = self.state.filter_query
            return True
        return route_event(event, self.state)

    def _update_display(self) -> None:
        self.query_one("#monitor", Static).update(self._display_text())

    def _display_text(self) -> str:
        snapshot = self.state.snapshot
        lines = [
            "RTOP -- system monitor",
            (
                f"CPU {snapshot.cpu_percent:.1f}%  "
                f"Memory {snapshot.memory.percent:.1f}%  "
                f"Processes {self.state.process_count}"
            ),
            f"Visible {self.state.visible_count}  Sort {self.state.sort_key.value}",
        ]
        if self._filter_buffer is not None:
            lines.append(f"Filter: {self._filter_buffer}_")
        elif self.state.filter_query:
            lines.append(f"Filter: {self.state.filter_query}")
        if self.state.status:
            lines.append(self.state.status)
        lines.append("Arrows navigate | / filter | ? help | q quit")
        return "\n".join(lines)
