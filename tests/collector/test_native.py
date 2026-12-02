from __future__ import annotations

import os
import sys
from dataclasses import replace

import pytest

from rtop.collector import (
    MemoryDetails,
    MemoryPressure,
    MemoryStats,
    ProcessInfo,
    Snapshot,
    create_collector,
    macos,
)
from rtop.collector.native import NativeCollector


class StubCollector:
    def __init__(self, snapshot: Snapshot) -> None:
        self.snapshot = snapshot

    def refresh(self) -> Snapshot:
        return self.snapshot


def _snapshot() -> Snapshot:
    return replace(
        Snapshot.empty(),
        memory=MemoryStats(
            total=1000,
            used=400,
            available=600,
            percent=40.0,
            swap_total=100,
            swap_used=10,
        ),
        processes=[
            ProcessInfo(
                pid=42,
                ppid=1,
                name="worker",
                cmd=["worker"],
                exe="/tmp/worker",
                username="user",
                uid=501,
                cpu_percent=1.0,
                rss=100,
                vms=200,
                status="running",
                create_time=1.0,
                num_threads=2,
                is_system=False,
            )
        ],
    )


def test_native_selection_uses_portable_behavior_off_darwin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = _snapshot()
    monkeypatch.setattr(sys, "platform", "linux")

    result = NativeCollector(StubCollector(snapshot)).refresh()

    assert result is snapshot


def test_native_collector_enriches_only_available_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(macos, "native_process_pids", lambda: [42])
    monkeypatch.setattr(
        macos,
        "native_process_details",
        lambda pid: macos.NativeProcessDetail(300, None, 4, "/System/worker"),
    )
    monkeypatch.setattr(
        macos,
        "memory_details",
        lambda: MemoryDetails(
            wired=20,
            compressed=30,
            cached=40,
            pressure=MemoryPressure.WARNING,
        ),
    )
    monkeypatch.setattr(macos, "physical_memory_size", lambda: 2000)

    result = NativeCollector(StubCollector(_snapshot())).refresh()

    process = result.processes[0]
    assert process.exe == "/System/worker"
    assert process.rss == 300
    assert process.vms == 200
    assert process.num_threads == 4
    assert process.is_system
    assert result.memory.total == 2000
    assert result.memory.used == 400
    assert result.memory.available == 600
    assert result.memory.wired == 20
    assert result.memory.compressed == 30
    assert result.memory.cached == 40
    assert result.memory.pressure is MemoryPressure.WARNING


def test_native_lookup_failure_preserves_portable_snapshot_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(macos, "native_process_pids", lambda: [])
    monkeypatch.setattr(macos, "native_process_details", lambda _pid: None)
    monkeypatch.setattr(macos, "memory_details", lambda: None)
    monkeypatch.setattr(macos, "physical_memory_size", lambda: None)
    snapshot = _snapshot()

    result = NativeCollector(StubCollector(snapshot)).refresh()

    assert result.memory == snapshot.memory
    assert result.processes == snapshot.processes


@pytest.mark.skipif(sys.platform != "linux", reason="Linux live integration")
def test_native_selection_collects_live_linux_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def native_lookup() -> list[int]:
        pytest.fail("native Darwin lookup must not run on Linux")

    monkeypatch.setattr(macos, "native_process_pids", native_lookup)
    snapshot = create_collector("native").refresh()

    assert snapshot.memory.total > 0
    assert snapshot.memory.wired is None
    assert snapshot.memory.pressure is None
    assert snapshot.per_core
    assert any(process.pid == os.getpid() for process in snapshot.processes)
    assert [process.pid for process in snapshot.processes] == sorted(
        process.pid for process in snapshot.processes
    )
