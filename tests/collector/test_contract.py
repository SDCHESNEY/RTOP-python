from __future__ import annotations

import inspect
from dataclasses import FrozenInstanceError

import pytest

from rtop.collector import Snapshot, SystemCollector


class IncompleteCollector(SystemCollector):
    pass


class StubCollector(SystemCollector):
    def __init__(self, snapshot: Snapshot) -> None:
        self.snapshot = snapshot
        self.refresh_count = 0

    def refresh(self) -> Snapshot:
        self.refresh_count += 1
        return self.snapshot


def test_snapshot_empty_has_safe_defaults() -> None:
    snapshot = Snapshot.empty()

    assert snapshot.cpu_percent == 0.0
    assert snapshot.per_core == []
    assert snapshot.memory.total == 0
    assert snapshot.load == (0.0, 0.0, 0.0)
    assert snapshot.processes == []
    assert snapshot.disks == []
    assert snapshot.collected_at.tzinfo is not None


def test_snapshot_fields_are_frozen() -> None:
    snapshot = Snapshot.empty()
    field_name = "cpu_percent"

    with pytest.raises(FrozenInstanceError):
        setattr(snapshot, field_name, 50.0)


def test_system_collector_requires_refresh_implementation() -> None:
    assert inspect.isabstract(IncompleteCollector)


def test_system_collector_refresh_returns_snapshot() -> None:
    snapshot = Snapshot.empty()
    collector = StubCollector(snapshot)

    assert collector.refresh() is snapshot
    assert collector.refresh_count == 1
