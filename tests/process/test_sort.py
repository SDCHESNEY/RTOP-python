from __future__ import annotations

from rtop.collector import ProcessInfo
from rtop.process.sort import SortKey, sorted_indices


def _process(
    pid: int,
    *,
    name: str = "worker",
    cpu: float | None = 1.0,
    rss: int | None = 100,
) -> ProcessInfo:
    return ProcessInfo(
        pid=pid,
        ppid=1,
        name=name,
        cmd=[name],
        exe=None,
        username=None,
        uid=None,
        cpu_percent=cpu,
        rss=rss,
        vms=None,
        status="running",
        create_time=float(pid),
        num_threads=1,
        is_system=False,
    )


def test_sorting_is_independent_of_input_order_and_breaks_ties_by_pid() -> None:
    processes = [_process(30, name="same"), _process(10, name="same")]

    assert sorted_indices(processes, SortKey.NAME, ascending=True) == [1, 0]
    assert sorted_indices(processes[::-1], SortKey.NAME, ascending=True) == [0, 1]


def test_both_directions_keep_missing_metrics_at_the_end() -> None:
    processes = [
        _process(3, cpu=None, rss=None),
        _process(2, cpu=20.0, rss=200),
        _process(1, cpu=10.0, rss=100),
    ]

    assert sorted_indices(processes, SortKey.CPU, ascending=True) == [2, 1, 0]
    assert sorted_indices(processes, SortKey.CPU, ascending=False) == [1, 2, 0]
    assert sorted_indices(processes, SortKey.MEMORY, ascending=True) == [2, 1, 0]
    assert sorted_indices(processes, SortKey.MEMORY, ascending=False) == [1, 2, 0]


def test_sort_labels_and_cycle_order_are_complete() -> None:
    assert tuple(SortKey) == SortKey.ALL
    assert set(SortKey.label) == set(SortKey.ALL)
    assert SortKey.default_descending == {SortKey.CPU, SortKey.MEMORY}
