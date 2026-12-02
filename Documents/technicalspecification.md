# rtop Technical Specification — Python / UV Edition

## 1. Purpose and scope

`rtop` is a macOS-first terminal system monitor implemented in Python. It
collects system and process data, presents it through a Textual TUI, supports
safe POSIX process signalling, and retains a portable `psutil` implementation
for Linux CI and fallback use.

This document describes the repository as implemented. It covers the entry
point, package boundaries, public types, internal functions, platform behaviour,
data flow, testing, build configuration, and inter-module relationships.

The project is managed with **UV** as the sole package manager and task runner.
All install, run, build, lock, and script operations are issued through `uv`.

---

## 2. System architecture

The application follows an event-driven, unidirectional flow:

```text
Collector workers
  -> Event.Snapshot(Snapshot)
  -> main event loop
  -> AppState.update(Action)
  -> Textual UI.refresh / compose
  -> terminal

Textual keyboard / mouse / resize input
  -> Event.Key / Mouse / Resize
  -> key/mouse event translation
  -> Action
  -> AppState.update
```

The sampler, input loop, and UI remain separate:

- `event.py` owns input polling and collector sampling threads.
- `app.py` owns mutable application state and translates actions into state
  changes.
- `collector/` produces immutable `Snapshot` values.
- `ui.py` is primarily a rendering surface over `AppState`.
- `process/signal.py` performs OS process-control operations.
- `terminal.py` enables and restores terminal state.
- `config.py` resolves persistent configuration.
- `__main__.py` composes configuration, collection, workers, state, and
  rendering.

No collector implementation writes directly to the UI. UI rendering must not
mutate collection state. Process signalling is invoked by the main event loop
only after the state machine enters an explicit confirmation state.

---

## 3. Dependency and module graph

### 3.1 Runtime dependencies (`pyproject.toml`)

| Package | Purpose |
|---|---|
| `textual` | TUI widgets, terminal rendering, keyboard / mouse / resize events |
| `psutil` | Portable baseline process, CPU, memory, disk, and user collection |
| `typer` | CLI argument parsing with type-safe parameter declarations |
| `pydantic` | Configuration model validation and (de)serialisation |
| `platformdirs` | Platform-specific home/config/log directory lookup |
| `structlog` | Structured file logging |
| `rich` | Console formatting used by structlog renderers |
| `result` | Typed `Ok` / `Err` return values replacing `anyhow` / `thiserror` |

Python's standard library covers:
- `tomllib` (3.11+) — TOML loading.
- `tomli_w` — TOML serialisation (write path only).
- `signal` — POSIX signal delivery.
- `os` — PID, process metadata, and UID queries.
- `ctypes` — Darwin Mach / libproc FFI (macOS only).
- `threading`, `queue` — worker threads and inter-thread messaging.
- `enum` — typed enumerations replacing Rust enums.
- `dataclasses` — lightweight immutable value types replacing Rust structs.
- `abc` — `SystemCollector` abstract base class replacing the Rust trait.
- `typing` — `Protocol`, `TypeVar`, `Optional`, and `Final`.

### 3.2 Development / test dependencies

| Package | Purpose |
|---|---|
| `pytest` | Test runner |
| `pytest-asyncio` | Async test support |
| `syrupy` | Snapshot assertion (replaces `insta`) |
| `pytest-cov` | Coverage reporting |
| `ruff` | Linting and formatting (replaces `clippy` + `rustfmt`) |
| `mypy` | Static type checking (replaces the Rust type system) |
| `tomli_w` | TOML serialisation used in test fixtures |

### 3.3 `pyproject.toml` schema

```toml
[project]
name = "rtop"
version = "0.1.0"
description = "macOS-first terminal system monitor"
requires-python = ">=3.12"
license = { text = "MIT" }

dependencies = [
    "textual>=0.80.0",
    "psutil>=6.0.0",
    "typer>=0.12.0",
    "pydantic>=2.7.0",
    "platformdirs>=4.2.0",
    "structlog>=24.0.0",
    "rich>=13.0.0",
    "result>=0.17.0",
    "tomli_w>=1.1.0",
]

[project.scripts]
rtop = "rtop.__main__:main"

[project.optional-dependencies]
dev = [
    "pytest>=8.2.0",
    "pytest-asyncio>=0.23.0",
    "syrupy>=4.6.0",
    "pytest-cov>=5.0.0",
    "ruff>=0.4.0",
    "mypy>=1.10.0",
    "tomli_w>=1.1.0",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.uv]
dev-dependencies = [
    "pytest>=8.2.0",
    "pytest-asyncio>=0.23.0",
    "syrupy>=4.6.0",
    "pytest-cov>=5.0.0",
    "ruff>=0.4.0",
    "mypy>=1.10.0",
    "tomli_w>=1.1.0",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
addopts = "--tb=short"

[tool.ruff]
target-version = "py312"
line-length = 88

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM", "TCH", "ANN"]
ignore = ["ANN101", "ANN102"]

[tool.mypy]
python_version = "3.12"
strict = true
ignore_missing_imports = false
```

### 3.4 Python package graph

```text
rtop/
├── __main__.py          # Entry point; composes config, collector, workers, state, TUI
├── app.py               # AppState, Action, OverlayMode
├── cli.py               # CLI argument parsing (typer)
├── config.py            # Config (pydantic), load(), path(), effective_refresh()
├── collector/
│   ├── __init__.py      # Snapshot, SystemCollector ABC, CoreKind, Collector enum
│   ├── psutil_impl.py   # PsutilCollector (portable baseline, replaces sysinfo_impl)
│   ├── native.py        # NativeCollector (Darwin wrapper)
│   └── macos.py         # Thin bridge into ctypes Mach/libproc calls
│       └── mach.py      # All ctypes unsafe-equivalent FFI; ProcTaskInfo, sysctl helpers
├── event.py             # Event, Worker, WorkerSet, action_for_key, KEY_BINDINGS
├── process/
│   ├── __init__.py      # Re-exports filter, sort, signal sub-modules
│   ├── filter.py        # matches(process, query) predicate
│   ├── sort.py          # SortKey, sorted_indices()
│   └── signal.py        # Signal enum, KillError, ProcessController, UnixProcessController
├── terminal.py          # TerminalSession context manager
└── ui.py                # Textual App subclass; all widget compose/render methods
```

---

## 4. Source file reference

### 4.1 `pyproject.toml`

Defines the `rtop` package, Python 3.12 minimum version, runtime dependencies,
development dependencies, and tool configurations for UV, pytest, ruff, and mypy.

- A `[project.scripts]` entry points `rtop` to `rtop.__main__:main`.
- Strict `ruff` and `mypy` profiles replace Cargo's `-D warnings` and strict
  Clippy enforcement.
- The `uv.lock` file is committed to the repository and kept up to date with
  `uv lock`.

### 4.2 `src/rtop/__main__.py`

Application composition root. Equivalent to `src/main.rs`.

#### Module imports

`__main__.py` imports from: `app`, `cli`, `collector`, `config`, `event`,
`process`, `terminal`, and `ui`.

#### `main()`

Registered as the console-script entry point. Called by `typer`.

- Parses `Args` through Typer.
- Initialises structured file logging before starting the TUI.
- Calls `run()`.
- Logs and re-raises any top-level exception.

#### `run(args: Args) -> None`

- Loads `Config` and captures any invalid/unreadable config warning.
- Applies CLI refresh, theme, and collector options with the precedence
  CLI > config > built-in defaults.
- On macOS, `NativeCollector` is selected by default unless
  `--collector psutil` is explicitly supplied.
- On non-macOS platforms, the native-only branch falls back to
  `PsutilCollector`.
- Creates the Textual `RtopApp` instance, event worker set, application state,
  and `UnixProcessController`.
- Passes `AppState` and `WorkerSet` to the Textual app as constructor
  arguments.
- Calls `RtopApp.run()` (blocking) until `AppState.running` becomes `False`.
- Routes key events through `action_for_key_with_overlay`.
- Distinguishes `ConfirmKill` and invokes `AppState.confirm_kill()` after the
  state action is applied.
- Routes mouse scroll and left-click events to navigation, selection, or
  sorting.
- Routes snapshots into `AppState.update()`.
- Requests a Textual refresh after each handled event while the application
  remains active.

The `mouse.row >= 9` process-row heuristic and `mouse.row == 8` header
heuristic depend on the current fixed layout. Header-column boundaries are
approximate terminal-column thresholds and should be replaced by rendered
`Region` data if layout behaviour becomes more responsive or configurable.

#### `init_logging() -> structlog.BoundLogger`

Creates the platform-specific log directory, initialises a non-blocking
rotating file handler via `structlog` + `logging.handlers.RotatingFileHandler`,
and returns the bound logger so structured logging remains active through the
life of `run()`.

#### `log_directory() -> Path`

Returns `~/Library/Logs/rtop` on macOS and `~/.local/state/rtop` on other
platforms. Uses `platformdirs.user_log_path` where appropriate.

### 4.3 `src/rtop/cli.py`

Defines command-line parsing. Equivalent to `src/cli.rs`.

#### `CollectorKind` (`enum.StrEnum`)

Values: `NATIVE` and `PSUTIL`.

#### `ThemeKind` (`enum.StrEnum`)

Values: `DARK` and `LIGHT`.

#### `Args` (Typer-decorated function parameters)

- `refresh_ms: Optional[int]` — optional refresh interval. Values below 250 ms
  are rejected by a Typer callback validator.
- `collector: Optional[CollectorKind]` — optional collector override.
- `theme: Optional[ThemeKind]` — optional palette override.
- `test_panic: bool` — hidden flag (`hidden=True`) used to trigger an exception
  after terminal setup (guarded by an environment variable check in production
  builds).

Tests verify default argument absence and the 250 ms refresh lower bound via
`typer.testing.CliRunner`.

### 4.4 `src/rtop/config.py`

Provides TOML loading and precedence support. Equivalent to `src/config.rs`.

#### `Config` (`pydantic.BaseModel`)

Validated, (de)serialisable configuration:

- `refresh_ms: int = 1000`
- `default_sort: str = "cpu"`
- `theme: Theme = Theme.DARK`
- `visible_columns: list[str] = [...]`

Pydantic `model_validator` and field defaults allow partial config files. Missing
fields fall back to the declared default without error.

#### `Theme` (`enum.StrEnum`)

Values: `DARK` and `LIGHT`. Default is `DARK`.

#### `effective_refresh(cli_refresh: Optional[int], config: Config) -> int`

Uses the CLI value when present, otherwise the config value, and clamps any
value below 250 ms to the supported minimum.

#### `path() -> Path`

Uses `platformdirs.user_config_path` and returns
`~/.config/rtop/config.toml`.

#### `load() -> tuple[Config, Optional[str]]`

Returns `(Config, Optional[str])`:

- Missing files produce defaults and no warning.
- Valid TOML produces the parsed and validated `Config`.
- Invalid TOML or read failures produce defaults plus a clear status string.
- The status is currently written to the structured log rather than a TUI
  status message because config loading occurs before TUI state exists.

Tests cover complete defaults, partial TOML, CLI precedence, and invalid TOML.

### 4.5 `src/rtop/collector/__init__.py`

Shared domain model and collector contract. Equivalent to
`src/collector/mod.rs`.

#### `Snapshot` (`dataclass(frozen=True)`)

An immutable sample of system state. Fields include: `collected_at: datetime`,
`cpu_percent: float`, `per_core: list[CoreUsage]`, `memory: MemoryStats`,
`load: tuple[float, float, float]`, `uptime: float`, `thread_count: int`,
`processes: list[ProcessInfo]`, `disks: list[DiskInfo]`. A class method
`empty() -> Snapshot` supplies a safe default value.

#### `CoreKind` (`enum.Enum`)

Values: `PERFORMANCE`, `EFFICIENCY`, `UNKNOWN`.

#### `CoreUsage` (`dataclass(frozen=True)`)

Fields: `index: int`, `kind: CoreKind`, `usage: Optional[float]`.

#### `MemoryStats` (`dataclass(frozen=True)`)

Defines aggregate memory values. On macOS, `wired`, `compressed`, `cached`, and
`pressure` may be populated. Linux leaves Apple-specific fields as `None`.

#### `MemoryDetails` (`dataclass`)

A mutable intermediate memory structure used while combining macOS Mach data
with portable `psutil` totals.

#### `MemoryPressure` (`enum.Enum`)

Values: `NORMAL`, `WARNING`, `CRITICAL`.

#### `ProcessInfo` (`dataclass(frozen=True)`)

The central process record used by sorting, filtering, the detail view, tree
view, and signalling. Fields include: `pid: int`, `ppid: Optional[int]`,
`name: str`, `cmd: list[str]`, `exe: Optional[str]`, `username: Optional[str]`,
`uid: Optional[int]`, `cpu_percent: Optional[float]`, `rss: Optional[int]`,
`vms: Optional[int]`, `status: str`, `create_time: float`, `num_threads: int`,
`is_system: bool`.

#### `DiskInfo` (`dataclass(frozen=True)`)

Fields: `device: str`, `mountpoint: str`, `free: int`, `total: int`.

#### `SystemCollector` (`abc.ABC`)

Abstract base class with one abstract method: `refresh(self) -> Snapshot`.
Separates the UI and sampling worker from the platform implementation.

#### `Collector` (`enum.Enum` with callable dispatch)

Runtime enum selecting `NativeCollector` or `PsutilCollector`. Its `refresh()`
method delegates to the selected instance's `SystemCollector.refresh()`.

An embedded mock collector test verifies the abstract-class contract and call
count.

### 4.6 `src/rtop/collector/psutil_impl.py`

Portable baseline implementation. Equivalent to `src/collector/sysinfo_impl.rs`.

#### `PsutilCollector(SystemCollector)`

Stores a `psutil.Process` cache, user map, and a `has_cpu_sample: bool` flag.

`__init__` initialises the system context, user table, and disk list.

#### `_refresh_system(self) -> None`

Calls `psutil.cpu_percent(percpu=True)`, `psutil.virtual_memory()`,
`psutil.disk_partitions()`, and per-process attributes. Process attribute
access catches `psutil.NoSuchProcess`, `psutil.AccessDenied`, and
`psutil.ZombieProcess` gracefully.

#### `refresh(self) -> Snapshot`

- Produces the first aggregate CPU result only after a baseline sample
  (the first call to `psutil.cpu_percent` returns `0.0` by design).
- Maps `psutil.Process` entries into `ProcessInfo`.
- Resolves usernames through the cached user table.
- Derives system ownership from `/System`, `/usr`, `/sbin`, and UID 0.
- Sorts processes by PID before snapshot publication.
- Reads load average via `os.getloadavg()` (POSIX only), treating platform
  errors as optional data.
- Creates per-core usage entries and macOS P/E core classifications (if
  available).
- Uses Darwin memory details on macOS and the generic `used` value elsewhere.
- Collects a bounded list of disk entries.
- Sets `has_cpu_sample = True` after the first successful baseline refresh.

### 4.7 `src/rtop/collector/native.py`

Darwin-oriented collector wrapper. Equivalent to `src/collector/native.rs`.

#### `NativeCollector(SystemCollector)`

Contains a `PsutilCollector` fallback. In the current implementation, native
collection augments rather than fully replaces `psutil` collection.

`__init__` initialises the fallback collector.

#### `refresh(self) -> Snapshot`

- Refreshes the portable snapshot via the fallback.
- On macOS, retrieves a native PID list via `macos.native_process_pids()` and
  filters the psutil process list.
- Calls `macos.native_process_details(pid)` for executable path, resident
  memory, virtual memory, and thread count.
- Replaces available fields without discarding unavailable fallback values.
- Marks system paths as system-owned.
- Replaces total memory with `hw.memsize` when available via
  `macos.physical_memory_size()`.
- Ignores per-process native lookup failures, consistent with the per-process
  permission requirement.

The native implementation is hybrid: CPU and many BSD/user fields still come
from `psutil`, while selected native process and memory fields come from
Mach/libproc via `ctypes`.

### 4.8 `src/rtop/collector/macos.py`

Thin macOS bridge into the Mach module. Equivalent to
`src/collector/macos.rs`.

Exposes:
- `performance_core_count() -> Optional[int]`
- `efficiency_core_count() -> Optional[int]`
- `thread_count(pid: int) -> Optional[int]`
- `memory_details() -> Optional[MemoryDetails]`
- `physical_memory_size() -> Optional[int]`
- `native_process_pids() -> list[int]`
- `native_process_details(pid: int) -> Optional[NativeProcessDetail]`

Contains no direct `ctypes` declarations itself. This boundary keeps macOS API
naming and FFI binding code out of the higher-level collector.

### 4.9 `src/rtop/collector/mach.py`

Darwin `ctypes` bindings and all FFI-equivalent unsafe operations. Equivalent
to `src/collector/macos/mach.rs`.

#### `ProcTaskInfo` (`ctypes.Structure`)

`_fields_` layout used for `PROC_PIDTASKINFO` data. Includes `virtual_size`,
`resident_size`, `threads_pending`, `threads_outstanding`, `threads_total`, and
task accounting counters. The layout must match the Darwin SDK declarations;
the implementation requests the kernel task-info size and transfers fields
exposed by the SDK.

#### ctypes function bindings

```python
_libproc = ctypes.CDLL(None)  # libSystem on Darwin

proc_listpids = _libproc.proc_listpids
proc_listpids.restype = ctypes.c_int
proc_listpids.argtypes = [ctypes.c_uint32, ctypes.c_uint32,
                           ctypes.c_void_p, ctypes.c_int]

proc_pidinfo = _libproc.proc_pidinfo
proc_pidinfo.restype = ctypes.c_int
proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                          ctypes.c_void_p, ctypes.c_int]

proc_pidpath = _libproc.proc_pidpath
proc_pidpath.restype = ctypes.c_int
proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
```

#### `sysctl_value(name: str, ctype: type[T]) -> Optional[T]`

Reads a fixed-size typed sysctl value. The safety contract requires a
NUL-terminated name string, a correctly sized `ctypes` buffer, and a matching
supplied size. The result is accepted only if the kernel returns success and
writes the expected byte count. Implemented via `ctypes.cdll.LoadLibrary(None)`
and the `sysctl` libc call.

#### `memory_details() -> Optional[MemoryDetails]`

Calls `host_statistics64` via `ctypes` into a zero-initialised, correctly
sized `vm_statistics64` structure. Derives wired, compressed, cached, and used
memory and reads the memory-pressure sysctl value.

#### `native_process_pids() -> list[int]`

Enumerates all PIDs with `proc_listpids`, doubling the buffer up to 65 536
PIDs. The byte size passed to Darwin is derived from `ctypes.sizeof(ctypes.c_uint32)`.

#### `native_process_details(pid: int) -> Optional[NativeProcessDetail]`

Calls `proc_pidinfo` for task info and `proc_pidpath` for the executable path.
Returns optional resident, virtual, and thread values without aborting the
collector when one process is inaccessible (`proc_pidinfo` returns ≤ 0).

### 4.10 `src/rtop/process/__init__.py`

Process-domain package root. Re-exports public sub-modules:

- `filter`
- `sort`
- `signal`

### 4.11 `src/rtop/process/filter.py`

Process filtering. Equivalent to `src/process/filter.rs`.

#### `matches(process: ProcessInfo, query: str) -> bool`

- Empty or whitespace-only queries match every process.
- `pid:<value>`, `user:<value>`, and `path:<value>` use typed matching.
- Unknown field prefixes fall back to name and command matching.
- Ordinary queries match name or command.
- String matching is case-insensitive (`str.casefold()`).

Tests cover name, command, PID, user, executable path, and false positives.

### 4.12 `src/rtop/process/sort.py`

Stable process ordering. Equivalent to `src/process/sort.rs`.

#### `SortKey` (`enum.Enum`)

Values: `PID`, `NAME`, `USER`, `CPU`, `MEMORY`, `STATUS`. Class attributes
`ALL` (ordered list for cycling), `default_descending` (set of keys that sort
descending), and `label` (dict of display strings) provide the same interface
as the Rust implementation.

#### `sorted_indices(processes: list[ProcessInfo], key: SortKey, ascending: bool) -> list[int]`

Returns indices into the original process list rather than rearranging the
snapshot. This preserves snapshot ownership and makes selection restoration
safer.

Sorting uses the requested key and resolves ties by ascending PID using
Python's stable `sorted()` with a composite key tuple.

`None` CPU and memory values sort to the end consistently; a secondary PID
key ensures deterministic order for float comparisons.

Tests verify repeatability, input-order independence, tie behaviour, missing
metrics, and both sort directions.

### 4.13 `src/rtop/process/signal.py`

Safe POSIX process signalling. Equivalent to `src/process/signal.rs`.

#### `Signal` (`enum.IntEnum`)

Maps application signal choices to `signal.SIGTERM`, `signal.SIGKILL`,
`signal.SIGINT`, `signal.SIGHUP`, `signal.SIGSTOP`, and `signal.SIGCONT`.
`name` and `os_value` properties provide display and OS representations.

#### `KillError` (typed exception hierarchy)

Custom exception hierarchy with subclasses:

- `NoSuchProcess`
- `PermissionDenied`
- `PidReused`
- `LaunchdProtected` (PID 1)
- `SelfProtected` (monitor PID)
- `OsError(code: int)`

`status_message(error: KillError) -> str` converts errors into footer text.
`from_os_error(exc: OSError) -> KillError` maps `errno.ESRCH` and
`errno.EPERM` while retaining other errno values as `OsError`.

#### `ProcessController` (`typing.Protocol`)

```python
class ProcessController(Protocol):
    def send(self, pid: int, sig: Signal, expected_create_time: float) -> None:
        ...
```

Mockable protocol for sending a signal with a PID and expected start time.

#### `UnixProcessController`

Stores `monitor_pid: int`.

- `__init__` captures `os.getpid()`.
- `_current_start_time(pid: int) -> Optional[float]` refreshes process state
  via `psutil.Process(pid).create_time()`.
- `send(pid, sig, expected_create_time)` raises `LaunchdProtected` for PID 1
  and `SelfProtected` for the monitor PID.
- `send` checks process start time against `expected_create_time` before
  signalling; mismatch raises `PidReused`.
- `os.kill(pid, sig.os_value)` delivers the selected signal.
- `OSError` values are translated into `KillError` subclasses via
  `from_os_error`.

A `_MockController` and `pid_is_reused` helper support unit tests.

Tests cover PID 1, self-protection, errno/status text, PID reuse, signal
names, and real child-process `SIGTERM` delivery.

### 4.14 `src/rtop/app.py`

Central application state machine. Equivalent to `src/app.rs`.

#### `Action` (`enum.Enum`)

The complete UI action interface: navigation, sorting, filtering, pause,
detail/help/kill overlays, signal selection, tree mode, mouse index selection,
quit, no-op, and snapshot ingestion.

#### `OverlayMode` (`enum.Enum`)

Disjoint overlay states: `NONE`, `DETAIL`, `KILL_CONFIRM`, `EXTRA_CONFIRM`,
`SIGNAL_PICKER`, `HELP`.

#### `AppState` (`dataclass`)

Stores snapshot, selection, visible indices, sorting/filtering state,
CPU/memory histories, pause/running flags, overlay mode, pending signal,
status text, tree depths, and theme. Mutated only through `update()`.

#### `update(self, action: Action) -> None`

- Snapshot ingestion updates bounded CPU/memory history deques.
- Navigation clamps indices.
- Sorting rebuilds visible indices and restores selection by PID.
- Filtering rebuilds and restores selection.
- Pause drops incoming snapshots.
- Overlay actions open or close mode-specific UI.
- Tree mode rebuilds hierarchy-aware indices.
- Mouse selection updates the selected PID.

#### Selection helpers

- `process_count`, `visible_count`, and `selected_process` are `@property`
  accessors exposing derived state.
- `_rebuild_visible_indices()` applies sort and filter and optionally tree
  expansion.
- `_restore_selection(previous_pid)` preserves a process by PID where possible
  or falls back to a valid old index.

#### Kill flow

`request_kill()` starts confirmation and chooses extra confirmation for system
or root-owned targets. `_kill_requires_extra_confirmation(process)` checks
`is_system` or UID 0. `confirm_kill(controller)` enforces PID 1/self guards
and calls `controller.send()`. Success and typed failures both update status
text and close the popup.

#### `_build_tree_indices(self) -> tuple[list[int], list[int]]`

Builds a depth-first view:

- Collects filtered PIDs.
- Groups processes by parent using `collections.defaultdict`.
- Sorts sibling groups using the active sort key.
- Starts from launchd/PID 1.
- Attaches orphan or missing-parent processes after the root pass.
- Returns flattened indices and a parallel depth list.

#### `_push_history(self, cpu: float, mem: float) -> None`

Keeps CPU and memory histories bounded to `HISTORY_CAPACITY` using
`collections.deque(maxlen=HISTORY_CAPACITY)`.

Tests include snapshot ingestion, navigation, PID tracking, filtering, pause,
bounded histories, kill state transitions, extra confirmation, tree nesting,
PID 1/system protection, and a 5 000-process synthetic snapshot.

### 4.15 `src/rtop/event.py`

Threading and input/action translation. Equivalent to `src/event.rs`.

#### `Event` (`enum.StrEnum`)

Describes: `KEY`, `MOUSE`, `RESIZE`, `TICK`, `SNAPSHOT`, `INPUT_ERROR`.
Each variant carries a typed payload using `dataclass`-style wrapper classes
(`KeyEvent`, `MouseEvent`, `ResizeEvent`, `TickEvent`, `SnapshotEvent`,
`InputErrorEvent`); each wrapper identifies its event kind.

#### `Worker`

Owns a `threading.Event` stop flag and a `threading.Thread`. `stop()` sets the
flag and joins the thread, raising `TimeoutError` if it remains alive after
the join timeout. Uncaught worker exceptions become `InputErrorEvent` values.
Used as a context manager.

#### `WorkerSet`

`start(collector, refresh_ms, queue) -> WorkerSet` creates the tick and sampler
workers. The event queue must be unbounded; this avoids dropping key/error
events, and its producers are limited to the configured sampler rate, one
tick per second, and foreground Textual input. `stop()` requests cooperative
shutdown and joins both workers.

#### Textual input adapter

The `RtopApp` public `on_key`, `on_mouse_down`, mouse-scroll, and `on_resize`
handlers translate Textual events into typed event payloads and enqueue them
for the main event loop. There is no input polling worker and no access to
Textual's private input queue.

#### `_periodic_loop(queue, stop_event)`

Sends one-second `TICK` events using `threading.Event.wait(1.0)` so shutdown
interrupts the wait immediately.

#### `_sampling_loop(collector, queue, refresh_ms, stop_event)`

Calls `collector.refresh()`, puts `SnapshotEvent` on the queue, and waits
cooperatively for the configured refresh interval before looping.

#### `KeyBinding` (`dataclass(frozen=True)`)

Defines the shared key-table metadata used by help rendering and help tests:
`key: str`, `description: str`, `action: Action`, and
`overlays: frozenset[OverlayMode]`.

#### `KEY_BINDINGS: list[KeyBinding]`

Single key-binding source for navigation, detail, filter, sorting, tree,
process control, pause, help, and quit operations.

#### `action_for_key(key: str, state: AppState) -> Action`

Maps normal key strings to `Action`. Handles filter input separately, Ctrl-C
globally, sort keys, tree mode, detail, kill, signal picker, help, and quit.

#### `action_for_key_with_overlay(key: str, state: AppState) -> Action`

Maps key events according to the active overlay. Only
confirmation/cancellation, signal selection, or close actions are accepted in
modal states.

Tests verify key mapping and that every tested key binding is represented in
`KEY_BINDINGS`. Ctrl-C remains global; other key bindings are restricted to
the active overlay.

### 4.16 `src/rtop/terminal.py`

Terminal lifecycle and panic-equivalent restoration. Equivalent to
`src/terminal.rs`.

#### `TerminalSession`

A context manager (`__enter__` / `__exit__`). `__enter__` enables raw mode via
Textual's terminal APIs, enables mouse capture, enters alternate screen, hides
cursor, and installs a `sys.excepthook` override.

#### `__exit__`

Calls `restore()` once using an `already_restored: threading.Event` guard.

#### `restore() -> None`

Disables raw mode, returns to the normal screen, disables mouse capture, shows
the cursor, resets terminal attributes via `termios` / `tty`, and flushes
`sys.stdout`.

#### `_install_exception_hook() -> None`

Ensures terminal restoration is attempted before the previous `sys.excepthook`
runs (equivalent to the Rust panic hook).

### 4.17 `src/rtop/ui.py`

Textual `App` subclass. Equivalent to `src/ui.rs`.

#### `Palette` (`enum.Enum`)

Variants: `TRUECOLOR`, `ANSI256`, `NO_COLOR`, `LIGHT`. `from_environment(theme)`
honours the `NO_COLOR` environment variable, the `COLORTERM` variable, and
`AppState.theme`.

#### `RtopApp(textual.app.App)`

`compose()` constructs the widget tree: title bar, CPU summary, core usage,
memory/disk summary, history sparklines, process table, footer, and overlay
container.

`on_mount()` starts the refresh timer and applies the palette to the CSS
variables.

#### Rendering helpers (Textual `Widget` subclasses or `compose` helpers)

- `CpuSummaryWidget` — `ProgressBar` plus load, uptime, process/thread count,
  and snapshot age label.
- `CoreUsageWidget` — performance/efficiency/unknown core bars.
- `MemorySummaryWidget` — memory, wired, compressed, cache, swap, pressure, and
  first disk entry.
- `HistoryWidget` — bounded CPU and memory sparklines using Textual `Sparkline`.
- `ProcessTableWidget` — responsive `DataTable` and no-match message label.
- `table_headers(width: int) -> list[str]` — drops or adds columns based on
  terminal width.
- `table_constraints(width: int) -> list[int]` — compact, normal, and wide
  layout column widths.
- `process_row(proc, depth) -> list[str]` — process table cells, including tree
  indentation prefix.
- `FooterWidget` — filter, pause, tree, status, and PID/name hint labels.
- `OverlayWidget` — detail, confirmation, signal picker, and help overlays as
  Textual `ModalScreen` subclasses.
- `usage_glyph`, `format_pressure`, `format_bytes`, `format_uptime`, `truncate`
  — small pure-function formatting helpers.

UI tests use Textual's `Pilot` test driver and `syrupy` snapshots for 80-column
and 120-column layouts in true-colour and 256-colour modes. Additional tests
cover tiny terminals, long text, empty filtering, and overlay-independent
rendering.

### 4.18 `scripts/build_universal.sh`

Shell release script. Equivalent to `scripts/build-universal.sh`.

This script is retained for macOS binary distribution and is not managed by UV.

- Creates `dist/`.
- Runs `uv build --wheel` to produce a source distribution and wheel.
- Calls `pyinstaller` (not a UV dependency; invoked via `uv tool run pyinstaller`)
  to build standalone macOS arm64 and x86_64 binaries with `--onefile`.
- Uses `lipo` to create a universal binary from the two PyInstaller outputs.
- Runs a strict ad-hoc/certificate codesign verification command.

The script depends on macOS SDK/toolchain, Homebrew or system Python tooling,
and Xcode command-line tools. It is not a notarization workflow.

### 4.19 `.github/workflows/ci.yml`

CI matrix for macOS (latest ARM), Intel macOS runner, and Ubuntu. Equivalent
to the existing CI file, with UV-aware steps.

```yaml
steps:
  - uses: actions/checkout@v4
  - uses: astral-sh/setup-uv@v4
    with:
      version: "latest"
  - name: Install dependencies
    run: uv sync --all-extras
  - name: Format check
    run: uv run ruff format --check .
  - name: Lint
    run: uv run ruff check .
  - name: Type check
    run: uv run mypy src/
  - name: Test
    run: uv run pytest --cov=rtop --cov-report=xml
  - name: Build docs
    run: uv run pdoc rtop --output-dir docs/
```

Both macOS native branches and the Linux fallback are exercised by source
builds, subject to runner availability.

---

## 5. Runtime data flow

1. `__main__` loads config and CLI settings.
2. `__main__` selects `NativeCollector` or `PsutilCollector`.
3. `WorkerSet.start()` creates sampler and tick threads (Python `threading`).
4. The sampler calls `collector.refresh()` and puts `SnapshotEvent` on the
   shared `queue.Queue`.
5. Textual's public input handlers forward key, mouse, and resize events.
6. `__main__` translates key and mouse events into `Action` via
   `action_for_key_with_overlay`.
7. `AppState.update(action)` mutates only application state and derived visible
   indices.
8. Textual redraws the complete widget tree from state via `app.refresh()`.
9. Process-control actions enter confirmation overlays before
   `UnixProcessController.send()` is called.
10. Terminal state is restored by `TerminalSession.__exit__` or the exception
    hook.

---

## 6. Process-control security model

The implementation has multiple guard layers identical in intent to the Rust
implementation:

- Explicit confirmation is required for every signal.
- PID 1 is rejected with `LaunchdProtected`.
- The monitor PID is rejected with `SelfProtected`.
- `create_time` comparison reduces PID reuse races.
- Root UID and protected executable paths trigger extra confirmation.
- `errno.ESRCH` becomes "No such process".
- `errno.EPERM` becomes a permission-denied status with elevated-privilege
  guidance.
- Unsupported errno values retain the OS error code as `OsError(code)`.

The OS remains authoritative: a successfully delivered signal is not proof that
a process remains exited, because launchd or an application service manager may
restart the target.

---

## 7. Platform behaviour

### macOS

- `NativeCollector` is the default.
- Native memory pressure and core classification use Mach/sysctl `ctypes`
  bindings.
- `proc_listpids`, `proc_pidinfo`, and `proc_pidpath` augment process details
  via `ctypes`.
- Process ownership, SIP, and terminal privileges can limit command paths or
  signalling operations.
- File and disk values depend on `psutil` and are not fully Darwin-native.

### Linux

- `PsutilCollector` is the portable implementation.
- Apple memory pressure and P/E core fields are unavailable.
- Native collector selection is deliberately mapped to `PsutilCollector`.
- Signals use the same `os.kill` / POSIX controller.

### Windows

Not targeted. The Unix-only assumptions in signalling, paths, and CI are not
designated for Windows support.

---

## 8. Testing strategy

Tests live under a top-level `tests/` directory, mirroring the package
structure:

```text
tests/
├── test_cli.py
├── test_config.py
├── test_app.py
├── test_event.py
├── test_terminal.py
├── test_ui.py
├── collector/
│   ├── test_psutil_impl.py
│   ├── test_native.py
│   └── test_macos.py
└── process/
    ├── test_filter.py
    ├── test_sort.py
    └── test_signal.py
```

Coverage targets and test scope per module:

| Module | Tests |
|---|---|
| `cli.py` | Typer `CliRunner` verifies refresh bounds and enum defaults |
| `config.py` | Defaults, partial TOML, CLI precedence, invalid TOML |
| `collector/__init__` | Mock collector verifies abstract-class contract and call count |
| `collector/psutil_impl` | Portable collection contract behaviour |
| `collector/native` | macOS augmentation (skipped on non-Darwin via `pytest.mark.skipif`) |
| `process/filter` | Name, command, PID, user, path, false positives |
| `process/sort` | Repeatability, input-order independence, ties, missing metrics, both directions |
| `process/signal` | PID 1, self-protection, errno/status text, PID reuse, signal names, real `SIGTERM` delivery |
| `app.py` | Snapshot ingestion, navigation, PID tracking, filtering, pause, bounded histories, kill flow, tree nesting, 5 000-process synthetic snapshot |
| `event.py` | Key mapping and `KEY_BINDINGS` completeness |
| `ui.py` | Textual `Pilot` snapshots at 80/120 columns, tiny terminal, empty filter, overlay isolation |

Integration tests are platform-aware. Linux validates POSIX signal delivery;
macOS tests validate launchd-sensitive behaviour separately.

### Acceptance criteria

The following criteria must be satisfied before a release is tagged. Automated
checks are noted where applicable; the remainder require a recorded host
measurement.

#### Functional correctness

- All `pytest` tests pass on macOS (ARM and Intel) and Ubuntu with no errors or
  failures: `uv run pytest --tb=short`.
- `ruff format --check` and `ruff check` report zero violations.
- `mypy --strict src/` reports zero type errors.
- The process table renders for at least 5 000 synthetic processes without
  truncation or index errors (automated via `test_app.py::test_large_snapshot`).
- Filter, sort, and tree-mode transitions restore selection by PID correctly
  across all sort keys (automated).
- PID 1 and self-kill are rejected before any OS call is made (automated).
- PID reuse is detected via `create_time` comparison before signal delivery
  (automated).

#### Performance

- End-to-end refresh cycle (collect → update → redraw) completes in under 100 ms
  on a standard development host at 1 000 ms configured refresh interval
  (manual benchmark; run `uv run pytest tests/benchmarks/ -v` once benchmarks
  are authored).
- Resident memory of the `rtop` process itself does not grow by more than 5 MB
  over a 30-minute run on macOS (manual measurement: `Activity Monitor` or
  `memory_profiler`).

#### Platform compatibility

- The TUI renders correctly and all key bindings are functional on macOS 14+
  (ARM and Intel) and Ubuntu 22.04+.
- The macOS native collector returns non-None values for at least resident
  memory, virtual memory, and thread count on a standard user process (automated
  for CI runner's own PID where permissions allow).
- On Linux, `NativeCollector` selection silently falls back to `PsutilCollector`
  with no exception or warning emitted (automated).

#### Terminal safety

- The terminal is fully restored (raw mode off, alternate screen exited, cursor
  visible, mouse capture off) after: normal quit, Ctrl-C, and an unhandled
  exception (manual verification for the exception path; automated for
  `TerminalSession.__exit__`).
- A `--test-panic` invocation leaves the terminal in a usable state (automated
  integration test mirroring the Rust `test-panic` feature).

#### Packaging and distribution

- `uv build` produces a valid wheel and sdist: `uv run twine check dist/*`.
- The universal macOS binary produced by `scripts/build_universal.sh` passes
  `lipo -info` verification and runs on both ARM and Intel macs.
- `uv lock --check` exits zero (lock file is in sync with `pyproject.toml`).

---

## 9. Build and release

Normal development commands (all issued through UV):

```sh
# Install all dependencies including dev
uv sync --all-extras

# Run the application
uv run rtop

# Run tests
uv run pytest

# Run tests with coverage
uv run pytest --cov=rtop --cov-report=term-missing

# Format code
uv run ruff format .

# Check formatting only (CI)
uv run ruff format --check .

# Lint
uv run ruff check .

# Type check
uv run mypy src/

# Build wheel and sdist
uv build

# Update the lock file
uv lock

# Verify lock file is up to date (CI)
uv lock --check

# Generate API docs
uv run pdoc rtop --output-dir docs/
```

The universal release script cross-builds Apple Silicon and Intel targets and
combines them with `lipo`. Signing verification is not notarisation. Shell
completions and a formal man page are not currently generated by the repository
implementation.

---

## 10. Known technical constraints

The following constraints carry forward from the Rust implementation or arise
from the Python translation:

- Native collection is hybrid rather than a complete standalone libproc/Mach
  implementation; `psutil` supplies CPU, most BSD process fields, and disk data.
- Native PID lookup and process detail results are used as enhancements over
  `psutil`, not a replacement for every process field.
- Mouse row/column mapping relies on fixed layout assumptions; Textual `Region`
  data should replace the row threshold heuristics when layout becomes more
  dynamic.
- Config `default_sort` and `visible_columns` are documented but are not fully
  applied to every UI state path.
- Disk output shows only the first disk in the memory summary.
- Native process CPU still depends on the fallback `psutil` collector.
- Python `ctypes` FFI is not analysable by Miri or equivalent tools; Mach /
  libproc / sysctl correctness is verified only on a live Darwin host.
- The GIL (CPython) means collector, input, and tick workers run on OS threads
  but share the interpreter lock. I/O-bound collection via `psutil` is
  compatible with this model; CPU-bound analysis should use `multiprocessing`
  if added.
- Benchmark, 30-minute memory, and macOS cross-check acceptance criteria require
  separate recorded host measurements and cannot be established solely by
  automated unit tests.
- Textual's `Pilot` test driver exercises widget composition and reactivity but
  does not exercise the real terminal backend; terminal-restoration tests require
  subprocess spawning on a PTY.
