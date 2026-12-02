"""Application state and process interaction state machine."""

from __future__ import annotations

import os
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, TypeVar

from rtop.collector import ProcessInfo, Snapshot
from rtop.config import Theme
from rtop.process.filter import matches
from rtop.process.signal import (
    KillError,
    LaunchdProtected,
    PidReused,
    ProcessController,
    SelfProtected,
    Signal,
    status_message,
)
from rtop.process.sort import SortKey, sorted_indices

if TYPE_CHECKING:
    from collections.abc import Sequence


HISTORY_CAPACITY = 120
_T = TypeVar("_T")


class Action(StrEnum):
    """Actions accepted by :meth:`AppState.update`."""

    SNAPSHOT = "snapshot"
    UP = "up"
    DOWN = "down"
    PAGE_UP = "page-up"
    PAGE_DOWN = "page-down"
    HOME = "home"
    END = "end"
    SORT_NEXT = "sort-next"
    SORT_PREVIOUS = "sort-previous"
    SORT_DIRECTION = "sort-direction"
    SET_SORT = "set-sort"
    SET_FILTER = "set-filter"
    CLEAR_FILTER = "clear-filter"
    TOGGLE_PAUSE = "toggle-pause"
    TOGGLE_TREE = "toggle-tree"
    SELECT_INDEX = "select-index"
    OPEN_DETAIL = "open-detail"
    OPEN_HELP = "open-help"
    REQUEST_KILL = "request-kill"
    CONFIRM = "confirm"
    CANCEL = "cancel"
    CLOSE_OVERLAY = "close-overlay"
    NEXT_SIGNAL = "next-signal"
    PREVIOUS_SIGNAL = "previous-signal"
    SET_SIGNAL = "set-signal"
    INPUT_ERROR = "input-error"
    QUIT = "quit"
    NOOP = "noop"


class OverlayMode(StrEnum):
    """Mutually exclusive modal states."""

    NONE = "none"
    DETAIL = "detail"
    KILL_CONFIRM = "kill-confirm"
    EXTRA_CONFIRM = "extra-confirm"
    SIGNAL_PICKER = "signal-picker"
    HELP = "help"


@dataclass
class AppState:
    """Mutable application state over immutable collector snapshots."""

    snapshot: Snapshot = field(default_factory=Snapshot.empty)
    controller: ProcessController | None = None
    theme: Theme = Theme.DARK
    sort_key: SortKey = SortKey.CPU
    sort_ascending: bool = False
    filter_query: str = ""
    selected_index: int = 0
    visible_indices: list[int] = field(default_factory=list)
    tree_depths: list[int] = field(default_factory=list)
    tree_mode: bool = False
    paused: bool = False
    running: bool = True
    overlay: OverlayMode = OverlayMode.NONE
    pending_signal: Signal = Signal.SIGTERM
    status: str = ""
    cpu_history: deque[float] = field(
        default_factory=lambda: deque(maxlen=HISTORY_CAPACITY)
    )
    memory_history: deque[float] = field(
        default_factory=lambda: deque(maxlen=HISTORY_CAPACITY)
    )
    _pending_pid: int | None = field(default=None, init=False, repr=False)
    _pending_create_time: float | None = field(default=None, init=False, repr=False)
    _signal_return_overlay: OverlayMode = field(
        default=OverlayMode.NONE, init=False, repr=False
    )

    def __post_init__(self) -> None:
        self._rebuild_visible_indices()

    @property
    def process_count(self) -> int:
        """Number of processes in the current snapshot."""
        return len(self.snapshot.processes)

    @property
    def visible_count(self) -> int:
        """Number of processes visible after filtering and tree projection."""
        return len(self.visible_indices)

    @property
    def selected_process(self) -> ProcessInfo | None:
        """Selected process, if the visible list is non-empty."""
        if not self.visible_indices:
            return None
        return self.snapshot.processes[self.visible_indices[self.selected_index]]

    @property
    def selected_pid(self) -> int | None:
        """PID of the currently selected process."""
        process = self.selected_process
        return None if process is None else process.pid

    def update(
        self,
        action: Action,
        payload: Snapshot | str | int | SortKey | Signal | None = None,
    ) -> None:
        """Apply one action and rebuild derived process visibility as needed."""
        if action is Action.SNAPSHOT:
            snapshot = self._expect(payload, Snapshot, action)
            if self.paused:
                return
            previous_pid = self.selected_pid
            old_index = self.selected_index
            self.snapshot = snapshot
            self._push_history(snapshot.cpu_percent, snapshot.memory.percent)
            self._rebuild_visible_indices(previous_pid, old_index)
        elif action in (Action.UP, Action.DOWN, Action.PAGE_UP, Action.PAGE_DOWN):
            delta = {
                Action.UP: -1,
                Action.DOWN: 1,
                Action.PAGE_UP: -10,
                Action.PAGE_DOWN: 10,
            }[action]
            self._move_selection(delta)
        elif action is Action.HOME:
            self.selected_index = 0
        elif action is Action.END:
            self.selected_index = max(0, self.visible_count - 1)
        elif action in (Action.SORT_NEXT, Action.SORT_PREVIOUS):
            previous_pid = self.selected_pid
            old_index = self.selected_index
            offset = 1 if action is Action.SORT_NEXT else -1
            index = SortKey.ALL.index(self.sort_key)
            self.sort_key = SortKey.ALL[(index + offset) % len(SortKey.ALL)]
            self.sort_ascending = self.sort_key not in SortKey.default_descending
            self._rebuild_visible_indices(previous_pid, old_index)
        elif action is Action.SORT_DIRECTION:
            previous_pid = self.selected_pid
            old_index = self.selected_index
            self.sort_ascending = not self.sort_ascending
            self._rebuild_visible_indices(previous_pid, old_index)
        elif action is Action.SET_SORT:
            self.sort_key = self._expect(payload, SortKey, action)
            self.sort_ascending = self.sort_key not in SortKey.default_descending
            self._rebuild_preserving_selection()
        elif action is Action.SET_FILTER:
            self.filter_query = self._expect(payload, str, action)
            self._rebuild_preserving_selection()
        elif action is Action.CLEAR_FILTER:
            self.filter_query = ""
            self._rebuild_preserving_selection()
        elif action is Action.TOGGLE_PAUSE:
            self.paused = not self.paused
        elif action is Action.TOGGLE_TREE:
            self.tree_mode = not self.tree_mode
            self._rebuild_preserving_selection()
        elif action is Action.SELECT_INDEX:
            self.selected_index = self._clamp_index(self._expect(payload, int, action))
        elif action is Action.OPEN_DETAIL:
            self._open_overlay(OverlayMode.DETAIL)
        elif action is Action.OPEN_HELP:
            self._open_overlay(OverlayMode.HELP)
        elif action is Action.REQUEST_KILL:
            self._request_kill()
        elif action is Action.CONFIRM:
            self._confirm()
        elif action in (Action.CANCEL, Action.CLOSE_OVERLAY):
            self._dismiss_overlay()
        elif action in (Action.NEXT_SIGNAL, Action.PREVIOUS_SIGNAL):
            self._cycle_signal(1 if action is Action.NEXT_SIGNAL else -1)
        elif action is Action.SET_SIGNAL:
            self.pending_signal = self._expect(payload, Signal, action)
        elif action is Action.INPUT_ERROR:
            self.status = self._expect(payload, str, action)
        elif action is Action.QUIT:
            self.running = False

    def confirm_kill(self, controller: ProcessController | None = None) -> None:
        """Complete an active confirmation using the injected controller."""
        if controller is not None:
            self.controller = controller
        self.update(Action.CONFIRM)

    def _request_kill(self) -> None:
        process = self.selected_process
        if process is None:
            self.status = "No process selected."
            return
        if process.pid == 1:
            self.status = status_message(LaunchdProtected())
            return
        if process.pid == os.getpid():
            self.status = status_message(SelfProtected())
            return
        self._pending_pid = process.pid
        self._pending_create_time = process.create_time
        self.pending_signal = Signal.SIGTERM
        self.overlay = OverlayMode.KILL_CONFIRM

    def _confirm(self) -> None:
        if self.overlay is OverlayMode.KILL_CONFIRM:
            process = self._pending_process()
            if process is None:
                self.status = "Selected process is no longer available."
                self._close_overlay()
            elif process.is_system or process.uid == 0:
                self.overlay = OverlayMode.EXTRA_CONFIRM
            else:
                self._send_pending()
        elif self.overlay is OverlayMode.EXTRA_CONFIRM:
            self._send_pending()
        elif self.overlay is OverlayMode.SIGNAL_PICKER:
            self._return_from_signal_picker()
        else:
            self._close_overlay()

    def _send_pending(self) -> None:
        pid = self._pending_pid
        create_time = self._pending_create_time
        if pid is None or create_time is None:
            self.status = "No process is awaiting confirmation."
            self._close_overlay()
            return
        if self._pending_process() is None:
            self.status = status_message(PidReused())
            self._close_overlay()
            return
        if pid == 1:
            error: KillError = LaunchdProtected()
            self.status = status_message(error)
        elif pid == os.getpid():
            error = SelfProtected()
            self.status = status_message(error)
        elif self.controller is None:
            self.status = "Process control is unavailable."
        else:
            try:
                self.controller.send(pid, self.pending_signal, create_time)
            except KillError as error:
                self.status = status_message(error)
            else:
                self.status = f"Sent {self.pending_signal.name} to PID {pid}."
        self._close_overlay()

    def _pending_process(self) -> ProcessInfo | None:
        if self._pending_pid is None:
            return None
        return next(
            (
                process
                for process in self.snapshot.processes
                if process.pid == self._pending_pid
                and process.create_time == self._pending_create_time
            ),
            None,
        )

    def _open_overlay(self, mode: OverlayMode) -> None:
        self.overlay = mode

    def _close_overlay(self) -> None:
        self.overlay = OverlayMode.NONE
        self._pending_pid = None
        self._pending_create_time = None
        self._signal_return_overlay = OverlayMode.NONE

    def _dismiss_overlay(self) -> None:
        if self.overlay is OverlayMode.SIGNAL_PICKER:
            self._return_from_signal_picker()
        else:
            self._close_overlay()

    def _return_from_signal_picker(self) -> None:
        self.overlay = self._signal_return_overlay
        self._signal_return_overlay = OverlayMode.NONE

    def _cycle_signal(self, offset: int) -> None:
        signals = tuple(Signal)
        index = signals.index(self.pending_signal)
        self.pending_signal = signals[(index + offset) % len(signals)]
        if self.overlay is not OverlayMode.SIGNAL_PICKER:
            self._signal_return_overlay = self.overlay
        self.overlay = OverlayMode.SIGNAL_PICKER

    def _move_selection(self, delta: int) -> None:
        self.selected_index = self._clamp_index(self.selected_index + delta)

    def _clamp_index(self, index: int) -> int:
        return min(max(0, index), max(0, self.visible_count - 1))

    def _rebuild_preserving_selection(self) -> None:
        self._rebuild_visible_indices(self.selected_pid, self.selected_index)

    def _rebuild_visible_indices(
        self, previous_pid: int | None = None, old_index: int | None = None
    ) -> None:
        if old_index is None:
            old_index = self.selected_index
        processes = self.snapshot.processes
        ordered = sorted_indices(processes, self.sort_key, self.sort_ascending)
        filtered = [
            index for index in ordered if matches(processes[index], self.filter_query)
        ]
        if self.tree_mode:
            self.visible_indices, self.tree_depths = self._build_tree_indices(filtered)
        else:
            self.visible_indices = filtered
            self.tree_depths = [0] * len(filtered)

        if previous_pid is not None:
            self.selected_index = next(
                (
                    index
                    for index, process_index in enumerate(self.visible_indices)
                    if processes[process_index].pid == previous_pid
                ),
                self._clamp_index(old_index),
            )
        else:
            self.selected_index = self._clamp_index(old_index)

    def _build_tree_indices(
        self, filtered: Sequence[int]
    ) -> tuple[list[int], list[int]]:
        """Flatten PID 1 and roots before orphans, using sorted depth-first order."""
        processes = self.snapshot.processes
        by_pid = {processes[index].pid: index for index in filtered}
        children: dict[int | None, list[int]] = defaultdict(list)
        sort_rank = {
            process_index: rank
            for rank, process_index in enumerate(
                sorted_indices(processes, self.sort_key, self.sort_ascending)
            )
        }
        for index in filtered:
            process = processes[index]
            parent = process.ppid if process.ppid in by_pid else None
            children[parent].append(index)

        for siblings in children.values():
            siblings.sort(key=sort_rank.__getitem__)

        roots = [
            index
            for index in filtered
            if processes[index].ppid is None or processes[index].pid == 1
        ]
        roots.sort(key=sort_rank.__getitem__)
        pid_one = by_pid.get(1)
        if pid_one is not None:
            roots = [pid_one] + [index for index in roots if index != pid_one]
        orphans = [
            index
            for index in filtered
            if processes[index].pid != 1
            and processes[index].ppid is not None
            and processes[index].ppid not in by_pid
        ]
        orphans.sort(key=sort_rank.__getitem__)

        flattened: list[int] = []
        depths: list[int] = []
        visited: set[int] = set()

        def append_subtree(root: int, depth: int) -> None:
            stack = [(root, depth)]
            while stack:
                index, current_depth = stack.pop()
                pid = processes[index].pid
                if pid in visited:
                    continue
                visited.add(pid)
                flattened.append(index)
                depths.append(current_depth)
                descendants = children.get(pid, [])
                for child in reversed(descendants):
                    stack.append((child, current_depth + 1))

        for root in roots:
            append_subtree(root, 0)
        for orphan in orphans:
            append_subtree(orphan, 0)
        for index in sorted(filtered, key=lambda item: processes[item].pid):
            if processes[index].pid not in visited:
                append_subtree(index, 0)
        return flattened, depths

    def _push_history(self, cpu: float, memory: float) -> None:
        self.cpu_history.append(cpu)
        self.memory_history.append(memory)

    @staticmethod
    def _expect(
        payload: object,
        expected_type: type[_T],
        action: Action,
    ) -> _T:
        if not isinstance(payload, expected_type):
            raise TypeError(
                f"{action.value} requires a {expected_type.__name__} payload"
            )
        return payload
