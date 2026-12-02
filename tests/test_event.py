from __future__ import annotations

import queue
import time
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from rtop.__main__ import run
from rtop.app import Action, AppState, OverlayMode
from rtop.cli import resolve_settings
from rtop.collector import ProcessInfo, Snapshot, SystemCollector
from rtop.config import Config
from rtop.event import (
    KEY_BINDINGS,
    EventQueue,
    InputErrorEvent,
    KeyEvent,
    MouseButton,
    MouseEvent,
    ResizeEvent,
    SnapshotEvent,
    TickEvent,
    Worker,
    WorkerSet,
    action_for_key,
    action_for_key_with_overlay,
    action_for_mouse,
    route_event,
)
from rtop.process.sort import SortKey
from rtop.ui import RtopApp

if TYPE_CHECKING:
    import threading


def _process(pid: int) -> ProcessInfo:
    return ProcessInfo(
        pid=pid,
        ppid=1,
        name=f"process-{pid}",
        cmd=[f"process-{pid}"],
        exe=None,
        username="user",
        uid=1000,
        cpu_percent=1.0,
        rss=1024,
        vms=2048,
        status="running",
        create_time=float(pid),
        num_threads=1,
        is_system=False,
    )


def _snapshot(*processes: ProcessInfo) -> Snapshot:
    return replace(Snapshot.empty(), processes=list(processes))


class FakeCollector(SystemCollector):
    def __init__(self) -> None:
        self.snapshot = _snapshot(_process(10), _process(20))

    def refresh(self) -> Snapshot:
        return self.snapshot


def test_workers_publish_snapshots_and_stop_cooperatively() -> None:
    collector = FakeCollector()
    event_queue: EventQueue = queue.Queue()
    workers = WorkerSet.start(collector, 250, event_queue)

    try:
        event = event_queue.get(timeout=1)
        assert isinstance(event, SnapshotEvent)
        assert [process.pid for process in event.snapshot.processes] == [10, 20]
    finally:
        workers.stop()

    assert all(worker.stop_event.is_set() for worker in workers.workers)
    assert all(not worker.is_alive for worker in workers.workers)


def test_worker_set_emits_one_second_ticks() -> None:
    event_queue: EventQueue = queue.Queue()
    started_at = time.monotonic()
    workers = WorkerSet.start(FakeCollector(), 250, event_queue)

    try:
        deadline = started_at + 2.0
        while True:
            event = event_queue.get(timeout=max(0.01, deadline - time.monotonic()))
            if isinstance(event, TickEvent):
                break
            assert time.monotonic() < deadline
    finally:
        workers.stop()

    assert 0.8 <= event.monotonic_time - started_at <= 1.5


def test_worker_failures_are_reported_as_input_events() -> None:
    event_queue: EventQueue = queue.Queue()

    def fail(_events: EventQueue, _stop: threading.Event) -> None:
        raise RuntimeError("collector failed")

    worker = Worker("sampler", fail, event_queue)
    worker.start()
    event = event_queue.get(timeout=1)
    worker.stop()

    assert event == InputErrorEvent("sampler", "RuntimeError", "collector failed")
    state = AppState()
    assert route_event(event, state)
    assert "collector failed" in state.status


def test_event_routing_updates_state_without_a_terminal() -> None:
    state = AppState(snapshot=_snapshot(_process(10), _process(20)))

    assert route_event(SnapshotEvent(_snapshot(_process(30))), state)
    assert state.process_count == 1

    state.update(Action.SNAPSHOT, _snapshot(_process(10), _process(20)))
    assert route_event(KeyEvent("down"), state)
    assert state.selected_pid == 20
    assert route_event(ResizeEvent(width=120, height=40), state)
    assert route_event(TickEvent(time.monotonic()), state)


def test_key_bindings_are_complete_and_overlay_aware() -> None:
    for binding in KEY_BINDINGS:
        overlay = next(iter(binding.overlays))
        state = AppState(overlay=overlay)
        assert action_for_key_with_overlay(binding.key, state) is binding.action, (
            binding
        )

    modal_state = AppState(overlay=OverlayMode.HELP)
    assert action_for_key("down", modal_state) is Action.NOOP
    assert action_for_key("ctrl+c", modal_state) is Action.QUIT
    assert action_for_key_with_overlay("down", modal_state) is Action.NOOP
    assert action_for_key_with_overlay("escape", modal_state) is Action.CLOSE_OVERLAY
    assert action_for_key_with_overlay("ctrl+c", modal_state) is Action.QUIT


def test_mouse_translation_keeps_fixed_layout_heuristic_isolated() -> None:
    state = AppState(snapshot=_snapshot(_process(10), _process(20)))

    assert action_for_mouse(
        MouseEvent(row=8, column=40, button=MouseButton.LEFT), state
    ) == (Action.SET_SORT, SortKey.MEMORY)
    assert route_event(MouseEvent(row=8, column=40, button=MouseButton.LEFT), state)
    assert state.sort_key is SortKey.MEMORY
    assert route_event(MouseEvent(row=10, column=0, button=MouseButton.LEFT), state)
    assert state.selected_pid == 20
    assert action_for_mouse(
        MouseEvent(row=10, column=0, button=MouseButton.SCROLL_UP), state
    ) == (Action.UP, None)

    state.overlay = OverlayMode.DETAIL
    assert action_for_mouse(
        MouseEvent(row=10, column=0, button=MouseButton.LEFT), state
    ) == (Action.NOOP, None)


def test_sampling_interval_below_minimum_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least 250"):
        WorkerSet.start(FakeCollector(), 249)


async def test_textual_public_key_handler_routes_on_the_app_loop() -> None:
    state = AppState(snapshot=_snapshot(_process(10), _process(20)))
    workers = WorkerSet((), queue.Queue())

    async with RtopApp(state, workers).run_test() as pilot:
        await pilot.press("down")
        await pilot.pause(0.1)

    assert state.selected_pid == 20


async def test_ctrl_c_routes_through_state_instead_of_textual_default_quit() -> None:
    state = AppState(snapshot=_snapshot(_process(10)))
    workers = WorkerSet((), queue.Queue())

    async with RtopApp(state, workers).run_test() as pilot:
        await pilot.press("ctrl+c")
        await pilot.pause(0.1)

    assert not state.running


async def test_fake_collector_smoke_run_reaches_state_and_quits() -> None:
    state = AppState()
    workers = WorkerSet.start(FakeCollector(), 250)

    try:
        async with RtopApp(state, workers).run_test() as pilot:
            await pilot.pause(0.1)
            assert state.process_count == 2
            await pilot.press("q")
            await pilot.pause(0.1)
    finally:
        workers.stop()

    assert not state.running
    assert all(not worker.is_alive for worker in workers.workers)


def test_composition_stops_workers_when_app_execution_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[WorkerSet] = []
    start_workers = WorkerSet.start

    def record_workers(
        _cls: type[WorkerSet],
        collector: SystemCollector,
        refresh_ms: int,
        event_queue: EventQueue | None = None,
    ) -> WorkerSet:
        workers = start_workers(collector, refresh_ms, event_queue)
        started.append(workers)
        return workers

    def fail_run(_app: RtopApp) -> None:
        raise RuntimeError("UI failed")

    monkeypatch.setattr(WorkerSet, "start", classmethod(record_workers))
    monkeypatch.setattr(RtopApp, "run", fail_run)
    settings = resolve_settings(config=Config(), platform="linux")

    with pytest.raises(RuntimeError, match="UI failed"):
        run(settings, FakeCollector())

    assert len(started) == 1
    assert all(not worker.is_alive for worker in started[0].workers)
