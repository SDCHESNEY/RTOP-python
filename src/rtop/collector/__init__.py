"""Shared collector data models and the collector interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum


class CoreKind(Enum):
    """Classification of a logical CPU core."""

    PERFORMANCE = "performance"
    EFFICIENCY = "efficiency"
    UNKNOWN = "unknown"


class MemoryPressure(Enum):
    """Operating-system memory pressure level."""

    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True)
class CoreUsage:
    """Usage sample for one logical CPU core."""

    index: int
    kind: CoreKind
    usage: float | None


@dataclass(frozen=True)
class MemoryStats:
    """Aggregate memory and swap values with optional macOS details."""

    total: int
    used: int
    available: int
    percent: float
    swap_total: int
    swap_used: int
    wired: int | None = None
    compressed: int | None = None
    cached: int | None = None
    pressure: MemoryPressure | None = None


@dataclass
class MemoryDetails:
    """Mutable macOS memory values used while enriching a portable snapshot."""

    wired: int | None = None
    compressed: int | None = None
    cached: int | None = None
    pressure: MemoryPressure | None = None


@dataclass(frozen=True)
class ProcessInfo:
    """Process record shared by collection, filtering, display, and signalling."""

    pid: int
    ppid: int | None
    name: str
    cmd: list[str]
    exe: str | None
    username: str | None
    uid: int | None
    cpu_percent: float | None
    rss: int | None
    vms: int | None
    status: str
    create_time: float
    num_threads: int
    is_system: bool


@dataclass(frozen=True)
class DiskInfo:
    """Capacity information for one mounted disk."""

    device: str
    mountpoint: str
    free: int
    total: int


@dataclass(frozen=True)
class Snapshot:
    """Immutable sample of the system state collected at one point in time."""

    collected_at: datetime
    cpu_percent: float
    per_core: list[CoreUsage]
    memory: MemoryStats
    load: tuple[float, float, float]
    uptime: float
    thread_count: int
    processes: list[ProcessInfo]
    disks: list[DiskInfo]

    @classmethod
    def empty(cls) -> Snapshot:
        """Create a safe default snapshot before the first collector sample."""
        return cls(
            collected_at=datetime.now(UTC),
            cpu_percent=0.0,
            per_core=[],
            memory=MemoryStats(
                total=0,
                used=0,
                available=0,
                percent=0.0,
                swap_total=0,
                swap_used=0,
            ),
            load=(0.0, 0.0, 0.0),
            uptime=0.0,
            thread_count=0,
            processes=[],
            disks=[],
        )


class SystemCollector(ABC):
    """Platform-independent interface implemented by system collectors."""

    @abstractmethod
    def refresh(self) -> Snapshot:
        """Collect and return one system snapshot."""
        ...


def create_collector(kind: str) -> SystemCollector:
    """Create the requested collector without exposing its implementation."""
    if kind == "native":
        from rtop.collector.native import NativeCollector

        return NativeCollector()
    if kind == "psutil":
        from rtop.collector.psutil_impl import PsutilCollector

        return PsutilCollector()
    raise ValueError(f"Unknown collector kind: {kind}")
