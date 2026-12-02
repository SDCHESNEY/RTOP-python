from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING

from rtop.app import HISTORY_CAPACITY, Action, AppState, OverlayMode
from rtop.collector import ProcessInfo, Snapshot
from rtop.process.signal import (
    KillError,
    PermissionDenied,
    Signal,
)
from rtop.process.sort import SortKey

if TYPE_CHECKING:
    from collections.abc import Sequence


def _process(
    pid: int,
    *,
    ppid: int | None = 1,
    name: str | None = None,
    cpu: float | None = 1.0,
    uid: int | None = 1000,
    is_system: bool = False,
) -> ProcessInfo:
    process_name = f"process-{pid}" if name is None else name
    return ProcessInfo(
        pid=pid,
        ppid=ppid,
        name=process_name,
        cmd=[process_name],
        exe=f"/opt/{process_name}",
        username=f"user-{uid}" if uid is not None else None,
        uid=uid,
        cpu_percent=cpu,
        rss=pid * 100,
        vms=pid * 200,
        status="running",
        create_time=float(pid),
        num_threads=1,
        is_system=is_system,
    )


def _snapshot(processes: Sequence[ProcessInfo], *, cpu: float = 10.0) -> Snapshot:
    return replace(
        Snapshot.empty(),
        cpu_percent=cpu,
        memory=replace(Snapshot.empty().memory, percent=20.0),
        processes=list(processes),
    )


class Controller:
    def __init__(self, error: KillError | None = None) -> None:
        self.error = error
        self.calls: list[tuple[int, Signal, float]] = []

    def send(self, pid: int, sig: Signal, expected_create_time: float) -> None:
        self.calls.append((pid, sig, expected_create_time))
        if self.error is not None:
            raise self.error


def test_sort_filter_and_tree_rebuild_keep_selection_by_pid() -> None:
    processes = [_process(30, cpu=30), _process(10, cpu=10), _process(20, cpu=20)]
    state = AppState(snapshot=_snapshot(processes))
    state.update(Action.SELECT_INDEX, 1)
    selected_pid = state.selected_pid

    for key in SortKey.ALL:
        state.update(Action.SET_SORT, key)
        assert state.selected_pid == selected_pid

    state.update(Action.SET_FILTER, "process-10")
    assert state.selected_pid == 10
    state.update(Action.CLEAR_FILTER)
    assert state.selected_pid == 10
    state.update(Action.TOGGLE_TREE)
    assert state.selected_pid == 10
    assert state.visible_count == len(processes)
    assert [processes[index].pid for index in state.visible_indices] == [10, 20, 30]


def test_snapshot_pause_and_bounded_histories() -> None:
    state = AppState(snapshot=_snapshot([_process(10)]))
    state.update(Action.TOGGLE_PAUSE)
    state.update(Action.SNAPSHOT, _snapshot([_process(20)], cpu=90.0))
    assert state.snapshot.processes[0].pid == 10
    assert not state.cpu_history

    state.update(Action.TOGGLE_PAUSE)
    for sample in range(HISTORY_CAPACITY + 5):
        state.update(Action.SNAPSHOT, _snapshot([_process(10)], cpu=float(sample)))

    assert len(state.cpu_history) == HISTORY_CAPACITY
    assert len(state.memory_history) == HISTORY_CAPACITY
    assert state.cpu_history[0] == 5.0
    assert state.cpu_history[-1] == float(HISTORY_CAPACITY + 4)


def test_confirmation_cancel_and_extra_confirmation_paths() -> None:
    controller = Controller()
    normal = _process(10)
    state = AppState(snapshot=_snapshot([normal]), controller=controller)
    state.update(Action.REQUEST_KILL)
    assert state.overlay is OverlayMode.KILL_CONFIRM
    state.update(Action.CANCEL)
    state.update(Action.CONFIRM)
    assert not controller.calls

    state.update(Action.REQUEST_KILL)
    state.update(Action.CONFIRM)
    assert controller.calls == [(10, Signal.SIGTERM, 10.0)]
    assert state.overlay is OverlayMode.NONE

    protected = _process(20, uid=0)
    state.update(Action.SNAPSHOT, _snapshot([protected]))
    state.update(Action.REQUEST_KILL)
    state.update(Action.CONFIRM)
    assert state.overlay is OverlayMode.EXTRA_CONFIRM
    assert len(controller.calls) == 1
    state.update(Action.CONFIRM)
    assert controller.calls[-1] == (20, Signal.SIGTERM, 20.0)
    assert state.overlay is OverlayMode.NONE


def test_signal_picker_returns_to_kill_confirmation_and_preserves_choice() -> None:
    controller = Controller()
    state = AppState(snapshot=_snapshot([_process(10)]), controller=controller)
    state.update(Action.REQUEST_KILL)
    state.update(Action.NEXT_SIGNAL)

    assert state.overlay is OverlayMode.SIGNAL_PICKER
    assert state.pending_signal is Signal.SIGKILL

    state.update(Action.CONFIRM)
    assert state.overlay is OverlayMode.KILL_CONFIRM
    state.update(Action.CONFIRM)

    assert controller.calls == [(10, Signal.SIGKILL, 10.0)]


def test_pid_identity_change_during_extra_confirmation_never_calls_controller() -> None:
    controller = Controller()
    state = AppState(snapshot=_snapshot([_process(10, uid=0)]), controller=controller)
    state.update(Action.REQUEST_KILL)
    state.update(Action.CONFIRM)
    assert state.overlay is OverlayMode.EXTRA_CONFIRM

    state.update(
        Action.SNAPSHOT, _snapshot([replace(_process(10, uid=0), create_time=99.0)])
    )
    state.update(Action.CONFIRM)

    assert not controller.calls
    assert "identity changed" in state.status
    assert state.overlay is OverlayMode.NONE


def test_controller_failures_become_status_and_close_overlay() -> None:
    controller = Controller(PermissionDenied())
    state = AppState(snapshot=_snapshot([_process(10)]), controller=controller)

    state.update(Action.REQUEST_KILL)
    state.update(Action.CONFIRM)

    assert state.status.startswith("Permission denied")
    assert state.overlay is OverlayMode.NONE


def test_pid_one_and_self_protection_are_checked_before_confirmation() -> None:
    state = AppState(snapshot=_snapshot([_process(1)]), controller=Controller())
    state.update(Action.REQUEST_KILL)
    assert state.overlay is OverlayMode.NONE
    assert "PID 1" in state.status

    state.update(Action.SNAPSHOT, _snapshot([_process(os.getpid())]))
    state.update(Action.REQUEST_KILL)
    assert state.overlay is OverlayMode.NONE
    assert "Cannot signal RTOP itself" in state.status


def test_tree_depth_first_order_and_orphan_placement_are_deterministic() -> None:
    processes = [
        _process(5, ppid=99),
        _process(3, ppid=2),
        _process(1, ppid=None),
        _process(2, ppid=1),
        _process(4, ppid=2),
        _process(6, ppid=None),
    ]
    state = AppState(snapshot=_snapshot(processes), tree_mode=True)

    ordered = [processes[index].pid for index in state.visible_indices]

    assert ordered == [1, 2, 3, 4, 6, 5]
    assert state.tree_depths == [0, 1, 2, 2, 0, 0]


def test_large_snapshot_keeps_indices_and_selection_valid() -> None:
    processes = [_process(pid, ppid=pid - 1) for pid in range(1, 5001)]
    original_order = [process.pid for process in processes]
    state = AppState(snapshot=_snapshot(processes), tree_mode=True)
    state.update(Action.SELECT_INDEX, 4999)
    selected_pid = state.selected_pid
    state.update(Action.SET_SORT, SortKey.NAME)

    assert state.visible_count == 5000
    assert state.selected_pid == selected_pid
    assert [process.pid for process in state.snapshot.processes] == original_order
