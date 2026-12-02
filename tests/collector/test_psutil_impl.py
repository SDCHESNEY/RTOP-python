from __future__ import annotations

import contextlib
from types import SimpleNamespace
from typing import TYPE_CHECKING

import psutil

from rtop.collector import CoreKind, macos
from rtop.collector.psutil_impl import PsutilCollector

if TYPE_CHECKING:
    import pytest


def _mock_system_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        psutil,
        "virtual_memory",
        lambda: SimpleNamespace(total=1000, used=400, available=600, percent=40.0),
    )
    monkeypatch.setattr(
        psutil, "swap_memory", lambda: SimpleNamespace(total=100, used=10)
    )


def test_cpu_baseline_is_unavailable_until_second_sample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    samples = iter(([0.0, 0.0], [20.0, 40.0]))

    def cpu_percent(*, percpu: bool) -> list[float]:
        assert percpu
        return next(samples)

    monkeypatch.setattr(psutil, "cpu_percent", cpu_percent)
    monkeypatch.setattr(psutil, "pids", lambda: [])
    monkeypatch.setattr(psutil, "boot_time", lambda: 10.0)
    monkeypatch.setattr("rtop.collector.psutil_impl.time.time", lambda: 20.0)
    monkeypatch.setattr("rtop.collector.psutil_impl.os.getloadavg", lambda: (1, 2, 3))
    monkeypatch.setattr(macos, "performance_core_count", lambda: None)
    monkeypatch.setattr(macos, "efficiency_core_count", lambda: None)
    monkeypatch.setattr(macos, "memory_details", lambda: None)
    _mock_system_metrics(monkeypatch)

    collector = PsutilCollector()
    initial = collector.refresh()
    sampled = collector.refresh()

    assert initial.cpu_percent == 0.0
    assert [core.usage for core in initial.per_core] == [None, None]
    assert sampled.cpu_percent == 30.0
    assert [core.usage for core in sampled.per_core] == [20.0, 40.0]
    assert all(core.kind is CoreKind.UNKNOWN for core in sampled.per_core)
    assert sampled.uptime == 10.0
    assert sampled.load == (1, 2, 3)


def test_process_failures_are_isolated_and_output_is_pid_sorted(
    monkeypatch: object,
) -> None:
    class FakeProcess:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def oneshot(self) -> contextlib.AbstractContextManager[None]:
            return contextlib.nullcontext()

        def is_running(self) -> bool:
            return True

        def ppid(self) -> int:
            return 0

        def name(self) -> str:
            if self.pid == 2:
                raise psutil.AccessDenied(self.pid)
            return f"process-{self.pid}"

        def cmdline(self) -> list[str]:
            return [self.name()]

        def exe(self) -> str:
            return "/usr/bin/example"

        def uids(self) -> SimpleNamespace:
            return SimpleNamespace(real=1000)

        def cpu_percent(self) -> float:
            return 1.0

        def memory_info(self) -> SimpleNamespace:
            return SimpleNamespace(rss=10, vms=20)

        def status(self) -> str:
            if self.pid == 3:
                raise psutil.ZombieProcess(self.pid)
            if self.pid == 6:
                return psutil.STATUS_ZOMBIE
            return "running"

        def create_time(self) -> float:
            return 1.0

        def num_threads(self) -> int:
            return 2

    def make_process(pid: int) -> FakeProcess:
        created.append(pid)
        if pid == 4:
            raise psutil.NoSuchProcess(pid)
        return FakeProcess(pid)

    created: list[int] = []
    _mock_system_metrics(monkeypatch)
    monkeypatch.setattr(psutil, "pids", lambda: [6, 3, 5, 2, 1, 4])
    monkeypatch.setattr(psutil, "Process", make_process)

    collector = PsutilCollector()
    snapshot = collector.refresh()
    collector.refresh()

    assert [process.pid for process in snapshot.processes] == [1, 5]
    assert snapshot.processes[0].is_system
    assert snapshot.thread_count == 4
    assert created.count(1) == 1
    assert created.count(5) == 1


def test_process_memory_permission_denial_keeps_record_without_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeProcess:
        pid = 5

        def oneshot(self) -> contextlib.AbstractContextManager[None]:
            return contextlib.nullcontext()

        def ppid(self) -> int:
            return 1

        def name(self) -> str:
            return "limited"

        def cmdline(self) -> list[str]:
            return ["limited"]

        def exe(self) -> str:
            return ""

        def uids(self) -> SimpleNamespace:
            return SimpleNamespace(real=1000)

        def cpu_percent(self) -> float:
            raise psutil.AccessDenied(self.pid)

        def memory_info(self) -> SimpleNamespace:
            raise psutil.AccessDenied(self.pid)

        def status(self) -> str:
            return "running"

        def create_time(self) -> float:
            return 1.0

        def num_threads(self) -> int:
            return 1

    _mock_system_metrics(monkeypatch)
    monkeypatch.setattr(psutil, "pids", lambda: [5])
    monkeypatch.setattr(psutil, "Process", lambda pid: FakeProcess())

    process = PsutilCollector().refresh().processes[0]

    assert process.cpu_percent is None
    assert process.rss is None
    assert process.vms is None


def test_load_average_failure_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> tuple[float, float, float]:
        raise OSError("not available")

    monkeypatch.setattr("rtop.collector.psutil_impl.os.getloadavg", unavailable)

    assert PsutilCollector._load_average() == (0.0, 0.0, 0.0)


def test_disk_collection_is_bounded_and_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partitions = [
        SimpleNamespace(device=f"/dev/disk{index}", mountpoint=f"/mnt/{index}")
        for index in reversed(range(40))
    ]
    monkeypatch.setattr(
        psutil,
        "disk_partitions",
        lambda all=False: partitions if not all else [],
    )
    monkeypatch.setattr(
        psutil,
        "disk_usage",
        lambda _path: SimpleNamespace(free=10, total=20),
    )

    disks = PsutilCollector()._collect_disks()

    assert len(disks) == 32
    assert [disk.mountpoint for disk in disks] == sorted(
        f"/mnt/{index}" for index in range(40)
    )[:32]


def test_macos_core_classification_uses_logical_cpu_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "rtop.collector.psutil_impl.os.uname",
        lambda: SimpleNamespace(sysname="Darwin"),
    )
    monkeypatch.setattr(macos, "performance_core_count", lambda: 2)
    monkeypatch.setattr(macos, "efficiency_core_count", lambda: 1)

    assert PsutilCollector._core_kinds(4) == [
        CoreKind.PERFORMANCE,
        CoreKind.PERFORMANCE,
        CoreKind.EFFICIENCY,
        CoreKind.UNKNOWN,
    ]


def test_macos_core_types_remain_unknown_when_counts_are_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "rtop.collector.psutil_impl.os.uname",
        lambda: SimpleNamespace(sysname="Darwin"),
    )
    monkeypatch.setattr(macos, "performance_core_count", lambda: 4)
    monkeypatch.setattr(macos, "efficiency_core_count", lambda: None)

    assert PsutilCollector._core_kinds(4) == [CoreKind.UNKNOWN] * 4
