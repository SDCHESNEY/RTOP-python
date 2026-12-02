from __future__ import annotations

import math
import queue
import re
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from rich.text import Text
from textual.containers import Grid
from textual.widgets import DataTable, Static

from rtop.app import AppState, OverlayMode
from rtop.collector import (
    CoreKind,
    CoreUsage,
    DiskInfo,
    MemoryPressure,
    MemoryStats,
    ProcessInfo,
    Snapshot,
)
from rtop.config import Theme
from rtop.event import WorkerSet
from rtop.process.signal import Signal
from rtop.process.sort import SortKey
from rtop.ui import (
    ColorMode,
    RtopApp,
    format_bytes,
    format_pressure,
    format_uptime,
    select_palette,
    sparkline,
    truncate_text,
    usage_glyph,
)

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


def _process(pid: int, name: str, cpu: float, command: list[str]) -> ProcessInfo:
    return ProcessInfo(
        pid=pid,
        ppid=1,
        name=name,
        cmd=command,
        exe=f"/usr/bin/{name}",
        username="test-user",
        uid=1000,
        cpu_percent=cpu,
        rss=12 * 1024 * 1024,
        vms=24 * 1024 * 1024,
        status="running",
        create_time=float(pid),
        num_threads=4,
        is_system=False,
    )


def _snapshot() -> Snapshot:
    return replace(
        Snapshot.empty(),
        cpu_percent=42.5,
        per_core=[
            CoreUsage(index=0, kind=CoreKind.PERFORMANCE, usage=80.0),
            CoreUsage(index=1, kind=CoreKind.EFFICIENCY, usage=25.0),
        ],
        memory=MemoryStats(
            total=8 * 1024**3,
            used=4 * 1024**3,
            available=4 * 1024**3,
            percent=50.0,
            swap_total=2 * 1024**3,
            swap_used=512 * 1024**2,
            wired=1024**3,
            compressed=256 * 1024**2,
            pressure=MemoryPressure.WARNING,
        ),
        load=(1.0, 0.75, 0.5),
        uptime=90061.0,
        thread_count=32,
        processes=[
            _process(101, "worker-one", 12.5, ["python", "-m", "worker.one"]),
            _process(
                202,
                "worker-two",
                55.0,
                ["python", "-m", "worker.two", "--long-option", "value"],
            ),
        ],
        disks=[DiskInfo("/dev/disk1", "/", 20 * 1024**3, 100 * 1024**3)],
    )


def _app(state: AppState | None = None) -> RtopApp:
    return RtopApp(
        AppState(snapshot=_snapshot()) if state is None else state,
        WorkerSet((), queue.Queue()),
    )


def test_formatting_helpers_handle_bounds_and_missing_values() -> None:
    assert usage_glyph(0, 4) == "····"
    assert usage_glyph(50, 4) == "██··"
    assert usage_glyph(150, 4) == "████"
    assert usage_glyph(None, 3) == "---"
    assert usage_glyph(math.nan, 2) == "--"
    assert usage_glyph(50, 0) == ""

    assert format_pressure(MemoryPressure.CRITICAL) == "Critical"
    assert format_pressure(None) == "Unknown"
    assert format_bytes(0) == "0 B"
    assert format_bytes(1024) == "1.0 KiB"
    assert format_bytes(1024**2) == "1.0 MiB"
    assert format_bytes(None) == "N/A"
    assert format_bytes(-1) == "N/A"
    assert format_uptime(90061) == "1d 1h"
    assert format_uptime(3660) == "1h 1m"
    assert format_uptime(-5) == "0m"
    assert format_uptime(math.inf) == "N/A"

    assert truncate_text("abcdef", 4) == "abc…"
    assert truncate_text("abcdef", 1) == "…"
    assert truncate_text("abcdef", 0) == ""
    assert Text(truncate_text("界界a", 3)).cell_len <= 3
    assert sparkline((), 5) == "—"
    assert sparkline((0, 50, 100), 2) == "▄█"
    assert sparkline((math.nan,), 2) == "·"


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({"NO_COLOR": "", "TERM": "xterm-256color"}, ColorMode.NO_COLOR),
        ({"TERM": "dumb"}, ColorMode.NO_COLOR),
        ({"COLORTERM": "truecolor", "TERM": "xterm-256color"}, ColorMode.TRUECOLOR),
        ({"TERM": "xterm-256color"}, ColorMode.ANSI_256),
        ({"TERM": "xterm"}, ColorMode.ANSI),
    ],
)
def test_palette_selection_respects_terminal_and_light_theme(
    environment: dict[str, str], expected: ColorMode
) -> None:
    dark_palette = select_palette(Theme.DARK, environment)
    light_palette = select_palette(Theme.LIGHT, environment)

    assert dark_palette.color_mode is expected
    assert dark_palette.theme.dark
    assert not light_palette.theme.dark
    assert light_palette.theme.name.startswith("rtop-light-")


async def test_ui_routes_overlays_and_keeps_empty_state_independent() -> None:
    snapshot = _snapshot()
    original_processes = list(snapshot.processes)
    state = AppState(snapshot=snapshot)
    app = _app(state)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.1)
        table = pilot.app.query_one("#process-table", DataTable)
        assert table.row_count == 2
        assert state.snapshot is snapshot
        assert state.snapshot.processes == original_processes
        assert "Memory" in pilot.app.query_one("#memory", Static).render().plain
        assert "CPU" in pilot.app.query_one("#history", Static).render().plain

        await pilot.press("enter")
        await pilot.pause(0.1)
        assert state.overlay is OverlayMode.DETAIL
        assert pilot.app.query_one("#overlay", Static).display
        assert (
            "Process details" in pilot.app.query_one("#overlay", Static).render().plain
        )

        await pilot.press("escape")
        await pilot.press("?")
        await pilot.pause(0.1)
        assert state.overlay is OverlayMode.HELP
        assert "Keyboard help" in pilot.app.query_one("#overlay", Static).render().plain

        await pilot.press("escape")
        await pilot.press("k")
        await pilot.pause(0.1)
        assert state.overlay is OverlayMode.KILL_CONFIRM
        await pilot.press("v")
        await pilot.pause(0.1)
        assert state.overlay is OverlayMode.SIGNAL_PICKER
        await pilot.press("down", "enter")
        await pilot.pause(0.1)
        assert state.overlay is OverlayMode.KILL_CONFIRM
        assert state.pending_signal is Signal.SIGINT
        await pilot.press("escape")

        await pilot.press("/")
        await pilot.press("n", "o", "m", "a", "t", "c", "h")
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert state.visible_count == 0
        assert pilot.app.query_one("#empty-state", Static).display
        await pilot.press("?")
        await pilot.pause(0.1)
        assert state.overlay is OverlayMode.HELP
        assert pilot.app.query_one("#empty-state", Static).display


async def test_process_rows_reflect_tree_depth_without_mutating_snapshot() -> None:
    snapshot = _snapshot()
    child = replace(snapshot.processes[1], ppid=snapshot.processes[0].pid)
    snapshot = replace(snapshot, processes=[child, snapshot.processes[0]])
    state = AppState(
        snapshot=snapshot,
        sort_key=SortKey.PID,
        sort_ascending=True,
        tree_mode=True,
    )
    original_processes = list(snapshot.processes)
    app = _app(state)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.1)
        table = pilot.app.query_one("#process-table", DataTable)
        command_cell = table.get_row_at(1)[len(table.columns) - 1]

        assert isinstance(command_cell, Text)
        assert command_cell.plain.startswith("  ↳ ")
        assert state.tree_depths == [0, 1]
        assert state.snapshot.processes == original_processes


async def test_table_navigation_and_header_sort_update_application_state() -> None:
    state = AppState(snapshot=_snapshot())
    app = _app(state)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.1)
        await pilot.press("down")
        await pilot.pause(0.1)
        assert state.selected_pid == 101

        table = pilot.app.query_one("#process-table", DataTable)
        pid_key = next(key for key in table.columns if key.value == "pid")
        pid_column = table.columns[pid_key]
        table.post_message(
            DataTable.HeaderSelected(table, pid_key, 0, pid_column.label)
        )
        await pilot.pause(0.1)

        assert state.sort_key is SortKey.PID
        assert state.selected_pid == 101


@pytest.mark.parametrize(
    ("width", "environment"),
    [
        (80, {"COLORTERM": "truecolor"}),
        (120, {"COLORTERM": "truecolor"}),
        (80, {"TERM": "xterm-256color"}),
        (120, {"TERM": "xterm-256color"}),
    ],
)
async def test_responsive_layout_snapshots(
    snapshot: SnapshotAssertion,
    width: int,
    environment: dict[str, str],
) -> None:
    app = _app()
    app = RtopApp(app.state, app.worker_set, environment=environment)
    async with app.run_test(size=(width, 28)) as pilot:
        await pilot.pause(0.1)
        screenshot = re.sub(
            r"terminal-\d+-matrix", "terminal-matrix", pilot.app.export_screenshot()
        )
        color_mode = app.palette.color_mode.value
        assert screenshot == snapshot(name=f"{color_mode}-{width}")


async def test_tiny_terminal_and_no_match_render_without_table_index_errors() -> None:
    state = AppState(snapshot=_snapshot())
    app = _app(state)

    async with app.run_test(size=(20, 8)) as pilot:
        await pilot.pause(0.1)
        assert "compact" in pilot.app.screen.classes
        assert "tiny" in pilot.app.screen.classes
        assert not pilot.app.query_one("#metrics", Grid).display
        await pilot.press("/")
        await pilot.press("x", "x", "x")
        await pilot.pause(0.1)
        assert state.visible_count == 0
        assert pilot.app.query_one("#empty-state", Static).display
