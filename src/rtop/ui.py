"""Textual interface for rendering application state and handling user input."""

from __future__ import annotations

import math
import os
import queue
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Grid
from textual.theme import Theme as TextualTheme
from textual.widgets import DataTable, Static

from rtop.app import Action, AppState, OverlayMode
from rtop.config import Theme
from rtop.event import (
    KEY_BINDINGS,
    EventQueue,
    KeyEvent,
    MouseButton,
    MouseEvent,
    ResizeEvent,
    WorkerSet,
    route_event,
)
from rtop.process.signal import Signal
from rtop.process.sort import SortKey

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from structlog.stdlib import BoundLogger
    from textual import events

    from rtop.collector import MemoryPressure, ProcessInfo


class ColorMode(StrEnum):
    """Terminal color capabilities used to select the interface palette."""

    NO_COLOR = "no-color"
    TRUECOLOR = "truecolor"
    ANSI_256 = "ansi-256"
    ANSI = "ansi"


@dataclass(frozen=True)
class Palette:
    """Textual theme and terminal color mode selected for the interface."""

    theme: TextualTheme
    color_mode: ColorMode
    ansi_color: bool


def select_palette(
    theme: Theme, environment: Mapping[str, str] | None = None
) -> Palette:
    """Choose a theme from the configured light/dark mode and terminal support."""
    env = os.environ if environment is None else environment
    term = env.get("TERM", "").casefold()
    color_term = env.get("COLORTERM", "").casefold()
    if "NO_COLOR" in env or term == "dumb":
        color_mode = ColorMode.NO_COLOR
    elif color_term in {"truecolor", "24bit"}:
        color_mode = ColorMode.TRUECOLOR
    elif "256color" in term:
        color_mode = ColorMode.ANSI_256
    else:
        color_mode = ColorMode.ANSI

    light = theme is Theme.LIGHT
    colors = _palette_colors(color_mode, light)
    theme_name = f"rtop-{theme.value}-{color_mode.value}"
    return Palette(
        theme=TextualTheme(
            name=theme_name,
            primary=colors[0],
            secondary=colors[1],
            warning=colors[2],
            error=colors[3],
            success=colors[4],
            accent=colors[5],
            foreground=colors[6],
            background=colors[7],
            surface=colors[8],
            panel=colors[9],
            boost=colors[10],
            dark=not light,
            ansi=False,
        ),
        color_mode=color_mode,
        ansi_color=color_mode in {ColorMode.ANSI, ColorMode.NO_COLOR},
    )


def _palette_colors(color_mode: ColorMode, light: bool) -> tuple[str, ...]:
    if color_mode is ColorMode.NO_COLOR:
        return (
            "#FFFFFF",
            "#D0D0D0",
            "#FFFFFF",
            "#FFFFFF",
            "#FFFFFF",
            "#D0D0D0",
            "#FFFFFF",
            "#000000",
            "#101010",
            "#181818",
            "#282828",
        )
    if light:
        if color_mode is ColorMode.ANSI:
            return (
                "#005F87",
                "#00875F",
                "#875F00",
                "#AF0000",
                "#00875F",
                "#5F5FAF",
                "#202020",
                "#FAFAFA",
                "#F0F0F0",
                "#E8E8E8",
                "#D8D8D8",
            )
        return (
            "#006A9C",
            "#167A55",
            "#8A5A00",
            "#A12622",
            "#167A55",
            "#6349A5",
            "#20252A",
            "#FAFBFC",
            "#F1F4F6",
            "#E5EAEE",
            "#D7E0E6",
        )
    if color_mode is ColorMode.ANSI:
        return (
            "#5F87AF",
            "#5F875F",
            "#AF875F",
            "#AF5F5F",
            "#5F875F",
            "#8787AF",
            "#E0E0E0",
            "#101010",
            "#181818",
            "#202020",
            "#303030",
        )
    if color_mode is ColorMode.ANSI_256:
        return (
            "#5FAFFF",
            "#5FD787",
            "#FFD75F",
            "#FF5F5F",
            "#5FD787",
            "#AF87FF",
            "#D7E0E8",
            "#101820",
            "#18222C",
            "#202C38",
            "#304050",
        )
    return (
        "#4FC3F7",
        "#81C784",
        "#FFCA28",
        "#EF5350",
        "#66BB6A",
        "#AB47BC",
        "#ECEFF1",
        "#101418",
        "#1A2228",
        "#202A31",
        "#2D3941",
    )


def usage_glyph(usage: float | None, width: int = 10) -> str:
    """Render a bounded usage percentage as a compact text bar."""
    if width <= 0:
        return ""
    if usage is None or not math.isfinite(usage):
        return "-" * width
    filled = int(min(100.0, max(0.0, usage)) * width / 100)
    return "█" * filled + "·" * (width - filled)


def format_pressure(pressure: MemoryPressure | None) -> str:
    """Format the operating-system memory pressure value."""
    return "Unknown" if pressure is None else pressure.value.title()


def format_bytes(value: int | None) -> str:
    """Format a byte count using binary units without mutating source values."""
    if value is None or value < 0:
        return "N/A"
    amount = float(value)
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")
    for unit in units[:-1]:
        if amount < 1024:
            return f"{int(amount)} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} {units[-1]}"


def format_uptime(seconds: float) -> str:
    """Format elapsed seconds as a concise days/hours/minutes value."""
    if not math.isfinite(seconds):
        return "N/A"
    minutes = max(0, int(seconds)) // 60
    days, remaining_minutes = divmod(minutes, 24 * 60)
    hours, remaining_minutes = divmod(remaining_minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {remaining_minutes}m"
    return f"{remaining_minutes}m"


def truncate_text(value: str, width: int) -> str:
    """Truncate text to a terminal-cell width, reserving room for an ellipsis."""
    if width <= 0:
        return ""
    text = Text(value)
    if text.cell_len <= width:
        return value
    text.truncate(width, overflow="ellipsis", pad=False)
    return text.plain


def sparkline(values: Sequence[float], width: int = 24) -> str:
    """Render the most recent bounded values as a compact usage history."""
    if width <= 0:
        return ""
    samples = values[-width:]
    if not samples:
        return "—"
    glyphs = "▁▂▃▄▅▆▇█"
    rendered = []
    for value in samples:
        if not math.isfinite(value):
            rendered.append("·")
        else:
            level = int(min(100.0, max(0.0, value)) * (len(glyphs) - 1) / 100)
            rendered.append(glyphs[level])
    return "".join(rendered)


class RtopApp(App[None]):
    """State-driven system monitor with a responsive process table."""

    TITLE = "RTOP"
    CSS = """
    Screen {
        layout: vertical;
        background: $background;
        color: $foreground;
    }
    #title {
        height: 2;
        padding: 0 1;
        background: $panel;
        color: $primary;
        text-style: bold;
        content-align: left middle;
    }
    #overview {
        height: 1;
        padding: 0 1;
        color: $text;
    }
    #metrics {
        height: 9;
        margin: 0 1;
        grid-size: 3 1;
        grid-columns: 1fr 1fr 1fr;
        grid-rows: 1fr;
        grid-gutter: 1;
    }
    .metric {
        height: 1fr;
        padding: 0 1;
        border: round $surface;
        overflow: hidden;
    }
    #process-table {
        height: 1fr;
        min-height: 1;
        margin: 0 1;
    }
    #empty-state {
        display: none;
        height: 1fr;
        margin: 0 1;
        content-align: center middle;
        color: $text-muted;
    }
    #footer {
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text;
    }
    #overlay {
        display: none;
        position: absolute;
        layer: overlay;
        width: 80%;
        height: auto;
        max-height: 80%;
        offset: 10% 10%;
        padding: 1 2;
        border: round $accent;
        background: $surface;
        color: $foreground;
    }
    DataTable {
        height: 1fr;
        min-height: 1;
        background: $background;
    }
    DataTable > .datatable--header {
        background: $panel;
        color: $primary;
        text-style: bold;
    }
    DataTable > .datatable--cursor {
        background: $primary;
        color: $background;
    }
    .compact #metrics {
        height: 9;
        grid-size: 1 3;
        grid-columns: 1fr;
        grid-rows: 3 3 3;
    }
    .tiny #metrics {
        display: none;
    }
    .tiny #title {
        height: 1;
    }
    """

    def __init__(
        self,
        state: AppState,
        workers: WorkerSet,
        *,
        environment: Mapping[str, str] | None = None,
        logger: BoundLogger | None = None,
        test_panic: bool = False,
    ) -> None:
        palette = select_palette(state.theme, environment)
        super().__init__(ansi_color=palette.ansi_color)
        self.state = state
        self.worker_set = workers
        self._rtop_logger = logger
        self.palette = palette
        self.register_theme(palette.theme)
        self.theme = palette.theme.name
        self._event_queue: EventQueue = self.worker_set.event_queue
        self._filter_buffer: str | None = None
        self._original_filter = ""
        self._table_signature: tuple[tuple[str, str, int], ...] = ()
        self._rendering_table = False
        self._test_panic = test_panic

    def _handle_exception(self, error: Exception) -> None:
        if self._rtop_logger is not None:
            self._rtop_logger.exception(
                "Unhandled Textual exception",
                exception_type=type(error).__name__,
            )
        super()._handle_exception(error)

    def compose(self) -> ComposeResult:
        """Compose summary panels, process table, footer, and modal layer."""
        yield Static("RTOP  SYSTEM MONITOR", id="title", markup=False)
        yield Static("", id="overview", markup=False)
        yield Grid(
            Static("", id="cpu", classes="metric", markup=False),
            Static("", id="memory", classes="metric", markup=False),
            Static("", id="history", classes="metric", markup=False),
            id="metrics",
        )
        yield DataTable(
            id="process-table",
            cursor_type="row",
            show_row_labels=False,
            zebra_stripes=True,
        )
        yield Static("", id="empty-state", markup=False)
        yield Static("", id="footer", markup=False)
        yield Static("", id="overlay", markup=False)

    def on_mount(self) -> None:
        """Start event draining and render the initial immutable snapshot."""
        self.set_interval(0.05, self._drain_events)
        self._apply_responsive_layout(self.size.width, self.size.height)
        self._update_display()
        if self._test_panic:
            raise RuntimeError("RTOP test panic")

    def on_key(self, event: events.Key) -> None:
        """Forward key input to the state translator on Textual's event loop."""
        key = event.key.casefold()
        binding_key = event.character if event.character in {"/", "?"} else key
        if (
            self._filter_buffer is not None
            or binding_key in {"ctrl+c", "ctrl+q"}
            or any(binding.key == binding_key for binding in KEY_BINDINGS)
        ):
            event.prevent_default()
        self._event_queue.put_nowait(KeyEvent(event.key, event.character))

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        """Forward wheel navigation through a public Textual event handler."""
        self._event_queue.put_nowait(
            MouseEvent(event.screen_y, event.screen_x, MouseButton.SCROLL_UP)
        )

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        """Forward wheel navigation through a public Textual event handler."""
        self._event_queue.put_nowait(
            MouseEvent(event.screen_y, event.screen_x, MouseButton.SCROLL_DOWN)
        )

    def on_resize(self, event: events.Resize) -> None:
        """Apply responsive breakpoints and queue the resize event."""
        self._apply_responsive_layout(event.size.width, event.size.height)
        self._event_queue.put_nowait(ResizeEvent(event.size.width, event.size.height))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """Keep application selection synchronized with the visible table cursor."""
        if self._rendering_table or event.cursor_row >= self.state.visible_count:
            return
        self.state.update(Action.SELECT_INDEX, event.cursor_row)
        self.query_one("#footer", Static).update(self._footer_text())

    def on_data_table_header_selected(self, event: DataTable.HeaderSelected) -> None:
        """Sort by the clicked table header, toggling direction when repeated."""
        column_key = event.column_key.value
        if column_key is None:
            return
        try:
            sort_key = SortKey(column_key)
        except ValueError:
            return
        if sort_key is self.state.sort_key:
            self.state.update(Action.SORT_DIRECTION)
        else:
            self.state.update(Action.SET_SORT, sort_key)
        self._update_display()
        self.refresh()

    def _apply_responsive_layout(self, width: int, height: int) -> None:
        self.screen.set_class(width < 80, "compact")
        self.screen.set_class(height < 14, "tiny")
        self._table_signature = ()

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
        binding_key = event.character if event.character in {"/", "?"} else key
        if binding_key in {"ctrl+c", "ctrl+q"}:
            return route_event(KeyEvent(binding_key, event.character), self.state)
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

        if binding_key == "/" and self.state.overlay is OverlayMode.NONE:
            self._original_filter = self.state.filter_query
            self._filter_buffer = self.state.filter_query
            return True
        return route_event(KeyEvent(binding_key, event.character), self.state)

    def _update_display(self) -> None:
        snapshot = self.state.snapshot
        self.query_one("#overview", Static).update(
            f"Uptime {format_uptime(snapshot.uptime)}   "
            f"Load {snapshot.load[0]:.2f} {snapshot.load[1]:.2f} "
            f"{snapshot.load[2]:.2f}   Threads {snapshot.thread_count}"
        )
        self.query_one("#cpu", Static).update(self._cpu_text())
        self.query_one("#memory", Static).update(self._memory_text())
        self.query_one("#history", Static).update(self._history_text())
        self._render_process_table()
        self.query_one("#empty-state", Static).update(
            "No processes match the current filter."
            if self.state.filter_query
            else "No processes are available."
        )
        self.query_one("#footer", Static).update(self._footer_text())
        self._render_overlay()

    def _cpu_text(self) -> str:
        snapshot = self.state.snapshot
        lines = [
            f"CPU  {snapshot.cpu_percent:5.1f}%  "
            f"{usage_glyph(snapshot.cpu_percent, 12)}",
        ]
        if snapshot.per_core:
            cores = [
                f"{core.index}:{usage_glyph(core.usage, 4)}"
                for core in snapshot.per_core[:12]
            ]
            lines.append("Cores  " + "  ".join(cores))
            if len(snapshot.per_core) > 12:
                lines.append(f"+ {len(snapshot.per_core) - 12} more cores")
        else:
            lines.append("Per-core data unavailable")
        return "\n".join(lines)

    def _memory_text(self) -> str:
        memory = self.state.snapshot.memory
        lines = [
            f"Memory  {memory.percent:5.1f}%  "
            f"{format_bytes(memory.used)} / {format_bytes(memory.total)}",
            f"Pressure  {format_pressure(memory.pressure)}",
            f"Swap  {format_bytes(memory.swap_used)} / "
            f"{format_bytes(memory.swap_total)}",
        ]
        if memory.wired is not None:
            lines.append(f"Wired  {format_bytes(memory.wired)}")
        if memory.compressed is not None:
            lines.append(f"Compressed  {format_bytes(memory.compressed)}")
        for disk in self.state.snapshot.disks[:2]:
            used = max(0, disk.total - disk.free)
            percent = 0.0 if disk.total <= 0 else used * 100 / disk.total
            mount = truncate_text(disk.mountpoint, 12)
            lines.append(
                f"{mount}  {percent:.0f}%  "
                f"{format_bytes(used)} / {format_bytes(disk.total)}"
            )
        return "\n".join(lines)

    def _history_text(self) -> str:
        state = self.state
        return "\n".join(
            (
                "History",
                f"CPU  {sparkline(tuple(state.cpu_history))}",
                f"MEM  {sparkline(tuple(state.memory_history))}",
            )
        )

    def _table_columns(
        self, width: int
    ) -> tuple[tuple[str, str, SortKey | None, int], ...]:
        if width >= 120:
            fields: tuple[tuple[str, str, SortKey | None, int], ...] = (
                ("PID", "pid", SortKey.PID, 7),
                ("USER", "user", SortKey.USER, 10),
                ("CPU", "cpu", SortKey.CPU, 7),
                ("MEM", "memory", SortKey.MEMORY, 8),
                ("STATUS", "status", SortKey.STATUS, 10),
                ("COMMAND", "command", None, 1),
            )
        elif width >= 80:
            fields = (
                ("PID", "pid", SortKey.PID, 7),
                ("USER", "user", SortKey.USER, 10),
                ("CPU", "cpu", SortKey.CPU, 7),
                ("MEM", "memory", SortKey.MEMORY, 8),
                ("COMMAND", "command", None, 1),
            )
        elif width >= 44:
            fields = (
                ("PID", "pid", SortKey.PID, 7),
                ("CPU", "cpu", SortKey.CPU, 7),
                ("MEM", "memory", SortKey.MEMORY, 8),
                ("COMMAND", "command", None, 1),
            )
        else:
            fields = (
                ("PID", "pid", SortKey.PID, 5),
                ("COMMAND", "command", None, 1),
            )
        command_index = len(fields) - 1
        fixed_width = sum(field[3] for field in fields[:-1])
        command_width = max(1, width - fixed_width - (2 * len(fields)) - 2)
        return tuple(
            (*field[:3], command_width if index == command_index else field[3])
            for index, field in enumerate(fields)
        )

    def _render_process_table(self) -> None:
        table = self.query_one("#process-table", DataTable)
        width = self.size.width
        columns = self._table_columns(width)
        signature = tuple(
            (
                self._column_label(label, sort_key),
                key,
                column_width,
            )
            for label, key, sort_key, column_width in columns
        )
        self._rendering_table = True
        try:
            if signature != self._table_signature:
                table.clear(columns=True)
                for label, key, column_width in signature:
                    table.add_column(label, key=key, width=column_width)
                self._table_signature = signature
            else:
                table.clear()

            for visible_row, index in enumerate(self.state.visible_indices):
                process = self.state.snapshot.processes[index]
                depth = (
                    self.state.tree_depths[visible_row]
                    if visible_row < len(self.state.tree_depths)
                    else 0
                )
                values = self._process_values(process, depth)
                table.add_row(
                    *(
                        Text(truncate_text(values[column[1]], column[3]))
                        for column in columns
                    ),
                    key=str(process.pid),
                )

            visible_count = self.state.visible_count
            table.display = visible_count > 0
            self.query_one("#empty-state", Static).display = visible_count == 0
            if visible_count:
                table.move_cursor(
                    row=min(self.state.selected_index, visible_count - 1),
                    column=0,
                    animate=False,
                    scroll=True,
                )
        finally:
            self._rendering_table = False

    def _process_values(self, process: ProcessInfo, depth: int = 0) -> dict[str, str]:
        command = " ".join(process.cmd) if process.cmd else process.name
        if depth:
            command = f"{'  ' * min(depth, 4)}↳ {command}"
        return {
            "pid": str(process.pid),
            "user": process.username or "N/A",
            "cpu": (
                "N/A" if process.cpu_percent is None else f"{process.cpu_percent:.1f}%"
            ),
            "memory": format_bytes(process.rss),
            "status": process.status,
            "command": command,
        }

    def _column_label(self, label: str, sort_key: SortKey | None) -> str:
        if sort_key is None or sort_key is not self.state.sort_key:
            return label
        indicator = " ↑" if self.state.sort_ascending else " ↓"
        return f"{label}{indicator}"

    def _footer_text(self) -> str:
        selected = self.state.selected_pid
        selection = "No selection" if selected is None else f"PID {selected}"
        mode = "PAUSED" if self.state.paused else "RUNNING"
        detail = self.state.status or "↑/↓ select  Tab sort  / filter  ? help  q quit"
        return truncate_text(
            f"{mode}  {selection}  {detail}",
            max(1, self.size.width - 2),
        )

    def _render_overlay(self) -> None:
        overlay = self.query_one("#overlay", Static)
        mode = self.state.overlay
        if mode is OverlayMode.NONE:
            overlay.display = False
            return
        overlay.update(self._overlay_text(mode))
        overlay.display = True

    def _overlay_text(self, mode: OverlayMode) -> str:
        process = self.state.selected_process
        if mode is OverlayMode.DETAIL:
            if process is None:
                return "No process selected.\n\nEsc to close"
            command = " ".join(process.cmd) if process.cmd else process.name
            return "\n".join(
                (
                    f"Process details — PID {process.pid}",
                    f"Name: {process.name}",
                    f"User: {process.username or 'N/A'} (UID {process.uid})",
                    f"Parent PID: {process.ppid}",
                    f"Status: {process.status}",
                    (
                        f"CPU: {process.cpu_percent:.1f}%"
                        if process.cpu_percent is not None
                        else "CPU: N/A"
                    ),
                    f"RSS: {format_bytes(process.rss)}",
                    f"Virtual: {format_bytes(process.vms)}",
                    f"Threads: {process.num_threads}",
                    f"Executable: {process.exe or 'N/A'}",
                    f"Command: {command}",
                    "",
                    "Enter or Esc to close",
                )
            )
        if mode is OverlayMode.HELP:
            bindings = [
                binding
                for binding in KEY_BINDINGS
                if OverlayMode.NONE in binding.overlays
            ]
            lines = ["Keyboard help"]
            lines.extend(
                f"{binding.key:<12} {binding.description}" for binding in bindings
            )
            lines.append("\nEnter or Esc to close")
            return "\n".join(lines)
        if mode is OverlayMode.KILL_CONFIRM:
            if process is None:
                return "The selected process is unavailable.\n\nEsc to cancel"
            return (
                f"Send {self.state.pending_signal.name} to PID {process.pid} "
                f"({process.name})?\n\n"
                "Enter/Y confirm   V choose signal   Esc/N cancel"
            )
        if mode is OverlayMode.EXTRA_CONFIRM:
            if process is None:
                return "The selected process is unavailable.\n\nEsc to cancel"
            return (
                f"PID {process.pid} is system or root-owned.\n"
                f"Send {self.state.pending_signal.name} to {process.name} anyway?\n\n"
                "Enter/Y confirm   V choose signal   Esc/N cancel"
            )
        if mode is OverlayMode.SIGNAL_PICKER:
            options = tuple(Signal)
            lines = ["Choose a process signal"]
            lines.extend(
                f"{'›' if signal is self.state.pending_signal else ' '} {signal.name}"
                for signal in options
            )
            lines.append("\n↑/↓ choose   Enter select   Esc return")
            return "\n".join(lines)
        return ""
