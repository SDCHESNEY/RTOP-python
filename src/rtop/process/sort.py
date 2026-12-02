"""Stable process ordering represented as indices into a snapshot."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from rtop.collector import ProcessInfo


class SortKey(StrEnum):
    """Process fields available for sorting."""

    PID = "pid"
    NAME = "name"
    USER = "user"
    CPU = "cpu"
    MEMORY = "memory"
    STATUS = "status"

    ALL: ClassVar[tuple[SortKey, ...]]
    default_descending: ClassVar[frozenset[SortKey]]
    label: ClassVar[dict[SortKey, str]]


SortKey.ALL = (
    SortKey.PID,
    SortKey.NAME,
    SortKey.USER,
    SortKey.CPU,
    SortKey.MEMORY,
    SortKey.STATUS,
)
SortKey.default_descending = frozenset({SortKey.CPU, SortKey.MEMORY})
SortKey.label = {
    SortKey.PID: "PID",
    SortKey.NAME: "Name",
    SortKey.USER: "User",
    SortKey.CPU: "CPU",
    SortKey.MEMORY: "Memory",
    SortKey.STATUS: "Status",
}


def sorted_indices(
    processes: list[ProcessInfo], key: SortKey, ascending: bool
) -> list[int]:
    """Return deterministic sorted indices without mutating process records."""
    pid_order = sorted(range(len(processes)), key=lambda index: processes[index].pid)

    if key is SortKey.CPU:
        present = [
            index for index in pid_order if processes[index].cpu_percent is not None
        ]
        missing = [index for index in pid_order if processes[index].cpu_percent is None]
        present.sort(
            key=lambda index: _cpu_value(processes[index]), reverse=not ascending
        )
        return present + missing
    if key is SortKey.MEMORY:
        present = [index for index in pid_order if processes[index].rss is not None]
        missing = [index for index in pid_order if processes[index].rss is None]
        present.sort(
            key=lambda index: _memory_value(processes[index]), reverse=not ascending
        )
        return present + missing

    if key is SortKey.PID:
        pid_order.sort(key=lambda index: processes[index].pid, reverse=not ascending)
    elif key is SortKey.NAME:
        pid_order.sort(
            key=lambda index: processes[index].name.casefold(),
            reverse=not ascending,
        )
    elif key is SortKey.USER:
        pid_order.sort(
            key=lambda index: (processes[index].username or "").casefold(),
            reverse=not ascending,
        )
    else:
        pid_order.sort(
            key=lambda index: processes[index].status.casefold(),
            reverse=not ascending,
        )
    return pid_order


def _cpu_value(process: ProcessInfo) -> float:
    value = process.cpu_percent
    if value is None:
        raise ValueError("CPU metric is unavailable")
    return value


def _memory_value(process: ProcessInfo) -> int:
    value = process.rss
    if value is None:
        raise ValueError("Memory metric is unavailable")
    return value
