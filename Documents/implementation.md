# RTOP Python Implementation Plan

This plan turns the architecture, module contracts, platform requirements, and
acceptance criteria in
[`technicalspecification.md`](./technicalspecification.md) into
an ordered implementation and verification sequence. It assumes Python 3.12+,
UV as the package manager and task runner, a Textual-based terminal UI, and
macOS as the primary platform with Linux portability.

## 1. Delivery goals and scope

Deliver a macOS-first system monitor that:

- Collects system, memory, disk, CPU, and process snapshots through a portable
  `psutil` collector, with macOS Mach/libproc enhancements.
- Keeps collection, event translation, application state, rendering, and
  process control in separate, testable layers.
- Presents a responsive Textual TUI with filtering, sorting, tree navigation,
  details, help, pause, and explicitly confirmed process signalling.
- Restores terminal state on ordinary exit, interruption, and unhandled
  exceptions.
- Builds and tests through UV on macOS ARM, macOS Intel, and Ubuntu.

Windows support, notarization, shell completions, a man page, and a complete
native replacement for `psutil` are out of scope. The native collector remains
a hybrid enhancement to the portable collector.

## 2. Implementation principles

1. Establish shared types and interfaces before implementing their consumers.
2. Keep snapshots immutable; mutate application state only through
   `AppState.update()`.
3. Keep OS-specific FFI isolated in `collector/mach.py`, behind the
   `collector/macos.py` bridge.
4. Treat process signalling as a privileged boundary: require confirmation,
   protect PID 1 and the monitor process, and check process creation time
   immediately before sending.
5. Test portable behavior on every platform and gate Darwin-only integration
   checks by platform and permissions.
6. Use deterministic data, injected dependencies, and focused unit tests for
   failure paths; avoid requiring live system state except in explicitly
   platform-aware integration tests.
7. Preserve meaningful errors and status messages. A missing optional native
   value may fall back to the portable value, but an invalid configuration or
   operational failure must not look like success without an explanation.

## 3. Phase overview and dependencies

| Phase | Outcome | Depends on |
|---|---|---|
| 0. Repository baseline and decisions | Confirm structure, toolchain, and unresolved specification details | — |
| 1. Project foundation and shared domain | Installable UV project and typed snapshot/collector contracts | 0 |
| 2. Configuration and CLI | Validated settings, precedence, and runnable entry-point arguments | 1 |
| 3. Portable and native collection | Reliable snapshots on Linux and macOS | 1 |
| 4. Process operations and application state | Filtering, sorting, state transitions, and guarded signal flow | 1, 2 |
| 5. Workers and event composition | Threaded sampling/input and application orchestration | 2, 3, 4 |
| 6. Textual interface | Functional, responsive rendering and interaction | 4, 5 |
| 7. Terminal lifecycle and operational logging | Safe terminal restoration and diagnosable runtime | 2, 5, 6 |
| 8. CI, packaging, release, and acceptance | Reproducible checks and releasable artifacts | 1–7 |

Phases 3 and 4 can proceed in parallel once Phase 1 establishes the public
contracts. Complete each phase's exit criteria before relying on its output in
downstream integration.

## 4. Phase 0 — Repository baseline and implementation decisions

### Baseline outcome (completed 2026-12-01)

- The workspace contains `Documents/implementation.md` and
  `Documents/technicalspecification.md`; it has no `src/`, `tests/`,
  `pyproject.toml`, `uv.lock`, CI workflow, or build scripts. The technical
  specification is therefore treated as the target design, not as evidence
  that application modules are already implemented.
- The workspace is not a Git repository, so Git status and tracked-change
  checks are unavailable.
- UV 0.13.5 is installed. The system `python3` is 3.9.6; UV-managed Python
  3.15.1 is also installed, but Python 3.12 is not. The project constraint
  `>=3.12` permits 3.15, but Phase 1 and CI must verify the declared Python
  3.12 baseline explicitly.
- No existing source or tests were found to preserve or compare. All
  implementation work in Phases 1–8 remains outstanding.

### Decisions for downstream phases

- **Collector selection:** keep `CollectorKind` as the CLI/config selection
  value and construct the selected implementation through a typed factory
  returning `SystemCollector`. Do not make an enum own live collector
  instances; the interface remains the abstract `refresh() -> Snapshot`
  contract.
- **Textual input:** translate input through Textual's public event handlers
  and route resulting actions through the application event path. Do not poll
  Textual private input queues from a worker thread. The sampler remains a
  worker that publishes snapshots to the shared queue.
- **Test panic gate:** retain the hidden `--test-panic` option only for
  explicitly enabled test runs, requiring `RTOP_ENABLE_TEST_HOOKS=1` before
  terminal setup. Normal invocations must reject or omit the test hook.
- **Logging:** use a queue-based logging handler feeding a rotating file
  handler if writes must be non-blocking, and stop/flush the listener during
  orderly shutdown. Do not describe a synchronous rotating handler as
  non-blocking.
- **Documentation and distribution tools:** because the specified CI builds
  API docs and release acceptance checks distributions, declare `pdoc` and
  `twine` as development/release tooling (not runtime dependencies) if those
  checks are enabled. Keep PyInstaller as a UV-invoked release tool.
- **Darwin FFI verification:** derive structures, constants, and call
  signatures from the macOS SDK headers; test ctypes sizes/offsets and exact
  return lengths, then verify behavior on macOS ARM and Intel. Mock-only
  results do not satisfy the FFI acceptance gate.
- **Host-only acceptance:** keep performance, 30-minute memory, native-value,
  binary-on-both-architectures, and PTY exception-path measurements as
  recorded release checks, separate from automated CI results.

### Work performed

- Inspected the workspace inventory and confirmed that no application source,
  tests, package metadata, lockfile, CI workflow, or build scripts exist.
- Checked the local toolchain and recorded the available UV/Python versions;
  no dependencies were installed and no existing files were overwritten.
- Compared the specification's module graph and acceptance checks with the
  actual workspace. The complete application remains unimplemented; Phase 1
  is the first source-code phase.
- Resolved the downstream interface, input, test-hook, logging, documentation,
  distribution-tool, Darwin FFI, and host-measurement decisions listed above.

### Exit criteria

- Existing work and gaps are understood; no destructive cleanup is needed.
- Public model, collector, event, and state interfaces are agreed before
  consumers are implemented.
- Darwin-only FFI assumptions and test-only panic behavior have a verifiable
  implementation approach.
- Baseline findings and the decisions above are recorded before Phase 1 begins.

## 5. Phase 1 — Project foundation and shared domain model

### Outcome (completed 2026-12-01)

- Added the Hatchling-backed `rtop` package, Python `>=3.12` metadata,
  console-script metadata, dependency/tool configuration, and `uv.lock`.
- Added the `src/rtop` package, the shared collector models, and the abstract
  `SystemCollector` interface. `MemoryStats` carries total/used/available
  memory, percentage, swap totals, and optional macOS wired/compressed/cache/
  pressure values. `MemoryDetails` is deferred until a collector needs that
  mutable intermediate representation.
- Added an importable console-entry-point stub that clearly reports the
  application is not implemented yet; later CLI/composition phases will
  replace it.
- Added focused snapshot, collector-contract, package-import, and entry-point
  tests, plus ignores for generated environments, caches, and distributions.
- Installed and validated with Python 3.12.15. `uv lock --check`, the six
  pytest tests, strict mypy, Ruff format/lint, and wheel/sdist builds passed.
  Workspace Pylance diagnostics returned no issues.

### Work

- Define `pyproject.toml` for the `rtop` package, Python `>=3.12`, the
  `rtop.__main__:main` console script, runtime dependencies, and development
  dependencies from the specification.
- Configure Hatchling, pytest, Ruff, and strict mypy consistently with the
  target Python version and project conventions.
- Include `pdoc` and `twine` in development/release tooling if the documented
  documentation-build and distribution-check steps are part of CI/release.
- Create the `src/rtop` package and the module boundaries described in the
  specification; add the initial UV lockfile.
- Define shared immutable dataclasses and enums in `collector/__init__.py`:
  `Snapshot`, `CoreUsage`, `MemoryStats`, `ProcessInfo`, `DiskInfo`,
  `CoreKind`, and `MemoryPressure`. Add `MemoryDetails` as the mutable
  intermediate type only where collection requires it.
- Define `SystemCollector` as an abstract base class with
  `refresh() -> Snapshot`, and the collector selection boundary without
  allowing UI code to depend on concrete collector internals.
- Add `Snapshot.empty()` with safe, internally consistent defaults.
- Add a minimal package import and console-entry-point smoke test.

### Validation

- `uv lock --check`
- `uv run python -c "from rtop.collector import Snapshot; print(Snapshot.empty())"`
- `uv run mypy src/`
- `uv run pytest`

### Exit criteria

- Project installs and imports through UV on Python 3.12.
- The shared types are immutable where specified and type-check under strict
  mypy.
- The collector abstraction rejects incomplete implementations and has a
  focused contract test.

## 6. Phase 2 — Configuration and CLI

### Outcome (completed 2026-12-01)

- Added the Pydantic configuration model, platformdirs-based config path,
  standard-library TOML loading, failure diagnostics, and 250 ms effective
  refresh minimum.
- Added Typer options for refresh, collector, and theme, with CLI overrides
  applied over configuration and platform defaults. The hidden `--test-panic`
  option requires `RTOP_ENABLE_TEST_HOOKS=1`.
- Connected the console entry point to the CLI parser while retaining an
  explicit startup-not-implemented message until collection and UI phases are
  complete.
- Added focused config and CLI tests. The full 21-test suite, targeted Ruff
  checks, strict mypy, and console help/validation checks pass.

### Work

- Implement `config.py` with the Pydantic `Config` model, defaults for refresh,
  sort, theme, and visible columns, and `Theme` values.
- Resolve the config path through `platformdirs`; load TOML using the standard
  library and serialize only through `tomli_w` where a write path is needed.
- Make missing configuration return defaults without a warning. Make invalid
  TOML, validation failures, and read errors return defaults plus a clear
  diagnostic string for logging/status reporting.
- Implement `effective_refresh()` and enforce the 250 ms minimum in both CLI
  validation and configuration-derived behavior.
- Implement Typer CLI arguments and enums for collector and theme overrides.
  Apply precedence consistently: CLI, then config, then built-in defaults.
- Keep `--test-panic` hidden and inaccessible in production unless its explicit
  test gate is enabled.
- Test config defaults, partial files, invalid input, path resolution,
  precedence, refresh boundaries, and CLI enum parsing with temporary files
  and `typer.testing.CliRunner`.

### Validation

- `uv run pytest tests/test_config.py tests/test_cli.py`
- `uv run ruff check src/rtop/config.py src/rtop/cli.py tests/test_config.py tests/test_cli.py`
- `uv run mypy src/`

### Exit criteria

- Defaults and precedence are deterministic.
- Invalid configuration is surfaced rather than silently treated as valid.
- Refresh values below 250 ms are rejected or clamped at the documented
  boundary, consistently across CLI and config.

## 7. Phase 3 — Portable and native collection

### Outcome (implemented 2026-12-01)

- Added the cached, deterministic `PsutilCollector` with first-sample CPU
  handling, per-core classification, process/user/disk data, and optional
  Darwin memory metrics.
- Added the Darwin-only Mach/libproc bridge and hybrid `NativeCollector`.
  Unavailable native data preserves portable values, and native selection
  falls back to portable behavior on other platforms.
- Added focused collector, FFI-boundary, ABI-layout, and live macOS integration
  tests. Verified `proc_taskinfo` and `vm_statistics64` sizes and offsets
  against the installed macOS SDK on Apple silicon.
- Focused collector tests, Ruff, strict mypy, and live current-process native
  lookups pass on macOS 27 Apple silicon. GitHub Actions is configured to run
  live checks on macOS 26 ARM/Intel and Ubuntu; those hosted runs must pass
  before their platforms can be considered verified. macOS 27 remains a
  local-host check until an appropriate hosted runner is available.

### Phase 3A: Portable `psutil` collector

#### Work

- Implement `PsutilCollector` with a process cache, cached user information,
  disk data, and an explicit first-CPU-sample state.
- Collect per-core CPU, virtual memory, load average where available, uptime,
  process/thread counts, process records, and a bounded disk list.
- Map process attributes to `ProcessInfo`; handle process disappearance,
  permission denial, and zombie processes at the individual-process boundary.
- Sort published processes by PID for deterministic snapshots.
- Resolve usernames from the cached user table and derive system ownership
  using the documented ownership and path rules.
- Use generic memory fields on Linux and optional Darwin-specific memory details
  on macOS. Leave unavailable platform-specific fields as `None`.
- Keep `os.getloadavg()` failures and other documented optional metrics
  optional without masking unrelated collection errors.

#### Validation

- `uv run pytest tests/collector/test_psutil_impl.py`
- Test the initial CPU baseline, subsequent samples, process disappearance,
  access denial, zombie processes, optional load average, and deterministic PID
  ordering with mocks.

### Phase 3B: Darwin bridge and native collector

#### Work

- Implement `collector/macos.py` as the narrow, typed API bridge; do not put
  ctypes declarations in the higher-level collector.
- Isolate all Darwin FFI declarations and structures in `collector/mach.py`.
  Verify calling conventions, argument/return types, structure sizes, field
  offsets, constants, and expected byte counts against macOS SDK declarations.
- Implement typed `sysctl_value()` with a NUL-terminated name, correctly sized
  buffer, and success plus exact-size validation.
- Implement memory statistics and pressure extraction with zero-initialized,
  correctly sized structures; return unavailable values explicitly.
- Implement PID enumeration with byte counts derived from `ctypes.sizeof`,
  buffer growth bounded at 65,536 PIDs, and clear handling of API failure.
- Implement per-process native detail lookups so one inaccessible process does
  not abort a complete snapshot.
- Implement `NativeCollector` as a hybrid: start from a portable snapshot,
  then replace or enrich only fields for which native values are available.
  On non-Darwin systems, use the portable behavior without raising.
- Preserve fallback values whenever native data is unavailable; do not
  fabricate zeroes for failed lookups.

#### Validation

- `uv run pytest tests/collector/test_native.py tests/collector/test_macos.py`
- Mock FFI boundaries for buffer sizing, exact return-size validation,
  inaccessible PIDs, optional values, and fallback preservation.
- On macOS ARM and Intel, run integration checks for the current process where
  permissions allow and compare returned fields with independent system
  observations.
- On Ubuntu, verify explicit native selection follows the specified silent
  fallback behavior.

### Exit criteria

- Portable snapshots work on Linux and macOS.
- Native collection cannot prevent portable collection from producing a
  snapshot when an optional native lookup fails.
- Darwin FFI has live-host verification for critical structures and values
  before release; mocks alone are insufficient evidence of ABI correctness.

## 8. Phase 4 — Process utilities and application state

### Outcome (implemented 2026-12-01)

- Added case-insensitive field filtering, deterministic index-based sorting,
  typed POSIX signal errors, and a process controller that protects PID 1 and
  the monitor and checks process creation time before signalling.
- Added the Textual-independent `AppState` with snapshot/history ingestion,
  selection-preserving filter/sort/tree rebuilds, bounded histories, navigation,
  overlay transitions, and two-step confirmation for system/root-owned targets.
- Added focused process and state tests, including a real child-process
  `SIGTERM` check and a 5,000-process tree case.
- Full suite: 66 passed, 1 platform-gated test skipped. Ruff lint/format and
  strict mypy pass.

### Phase 4A: Filtering and sorting

#### Work

- Implement case-insensitive process matching for name, command, `pid:`,
  `user:`, and `path:` queries. Whitespace-only input matches all processes;
  unknown field prefixes fall back to ordinary text search.
- Implement `SortKey` labels, cycling order, and default directions.
- Return stable indices into the original snapshot rather than rearranging
  process records. Define deterministic PID tie-breaking and consistent
  placement of missing CPU/memory metrics.

#### Validation

- `uv run pytest tests/process/test_filter.py tests/process/test_sort.py`
- Cover both sort directions, tied keys, absent metrics, input-order
  independence, field-specific matching, and false positives.

### Phase 4B: Safe process control

#### Work

- Define the signal enum, typed `KillError` hierarchy, OS-error conversion,
  status-message formatting, and mockable `ProcessController` protocol.
- Implement `UnixProcessController.send()` with pre-signal checks for PID 1 and
  the monitor PID, then compare the current process start time with the
  expected value before calling `os.kill`.
- Translate `ESRCH`, `EPERM`, and other `OSError` values to the documented
  typed errors without losing the original OS error code.
- Keep signalling out of collectors and rendering code. The event/application
  integration must call it only after the explicit confirmation state is
  completed.

#### Validation

- `uv run pytest tests/process/test_signal.py`
- Prove PID 1, self-protection, and PID reuse are rejected before `os.kill`.
- Verify errno-to-message behavior and a real child-process SIGTERM integration
  test on supported POSIX CI hosts.

### Phase 4C: `AppState` state machine

#### Work

- Define `Action`, `OverlayMode`, and `AppState` with a single mutation entry
  point, `update(action)`.
- Implement snapshot ingestion, pause behavior, bounded CPU/memory histories,
  navigation, sorting, filtering, tree mode, overlay transitions, and mouse
  selection.
- Rebuild visible process indices from the current snapshot and restore
  selection by PID after sort/filter/tree changes; fall back only when the PID
  is no longer visible.
- Implement tree flattening in deterministic depth-first order with sorted
  siblings and a documented placement for orphaned or missing-parent
  processes.
- Implement kill confirmation and extra confirmation for system/root-owned
  targets. Enforce PID 1 and self-protection before controller invocation.
  Convert typed outcomes to user-visible status text and close the modal
  consistently.
- Keep derived properties read-only and preserve the original snapshot list.

#### Validation

- `uv run pytest tests/test_app.py`
- Cover selection preservation across every sort key and filter/tree
  transitions, pause, bounded histories, confirmation paths, controller
  failures, tree depth/orphans, and a 5,000-process synthetic snapshot.

### Exit criteria

- Domain behavior is testable without Textual or a live terminal.
- A failed or cancelled confirmation never signals a process.
- PID identity and protection checks happen before the OS call.

## 9. Phase 5 — Workers, event translation, and composition

### Outcome (completed 2026-12-01)

- Added typed key, mouse, resize, tick, snapshot, and worker-error events,
  cooperative sampler/tick workers, and deterministic stop/join behavior.
- Kept a shared unbounded event queue: background producers are limited to
  configured sampling (minimum 250 ms) and one-second ticks, while Textual
  input is produced only by public event handlers. This avoids dropping input
  and error events during brief UI stalls; the Textual loop drains the queue.
- Added overlay-aware keyboard translation, a single help/binding table, and
  isolated fixed-layout mouse row/header translation.
- Composed CLI settings, collector, application state, process controller,
  workers, and a Textual event-loop adapter. A `finally` block stops workers
  even when `App.run()` raises.
- Verified the fake-collector queue path, worker error visibility, cooperative
  shutdown, a controlled Textual smoke run, cleanup when `App.run()` raises,
  Textual key/Ctrl-C routing, and `rtop --help`.

### Work

- Define typed event payloads for key, mouse, resize, tick, snapshot, and input
  errors.
- Implement `Worker` and `WorkerSet` with cooperative stop flags, bounded or
  otherwise justified queue behavior, and deterministic shutdown/join behavior.
- Implement sampling at the configured interval and one-second ticks. Ensure
  exceptions from background workers are reported to the main event loop or
  logger, not silently swallowed.
- Implement the input adapter using Textual's public event handlers. Keep UI
  event handling and collector work off the rendering/state mutation path.
- Translate keyboard, mouse, and resize input from Textual's public event
  handlers; do not poll a private Textual queue from a worker thread.
- Define one `KEY_BINDINGS` source for help content and completeness tests.
- Implement normal and overlay-specific key translation, including global
  Ctrl-C handling and modal restrictions.
- Implement the `__main__` composition root: initialize configuration,
  choose the collector, create state/controller/workers/app, route events to
  `AppState.update()`, and request refreshes only while running.
- Route mouse navigation, selection, and sorting. Keep the fixed row/column
  heuristic isolated and covered by tests; prefer Textual rendered regions if
  layout behavior becomes dynamic.
- Ensure shutdown stops all workers even if app execution raises.

### Validation

- `uv run pytest tests/test_event.py`
- Add focused tests for cooperative shutdown, event payload routing,
  overlay-aware key maps, and worker error visibility.
- Use a fake collector and queue to prove snapshots reach state without
  requiring a terminal.
- `uv run rtop --help` and a short smoke run with a controlled test fixture.

### Exit criteria

- Sampling, input translation, state mutation, and rendering remain distinct.
- Workers terminate predictably on normal quit and error paths.
- `__main__` contains composition and routing, not duplicated domain logic.
- `WorkerSet` owns background sampling and ticks; Textual input remains on
  public UI event handlers rather than a private-queue polling thread.

## 10. Phase 6 — Textual interface

### Implementation outcome (2026-12-02)

- Replaced the placeholder with a state-driven Textual monitor containing
  system summaries, CPU-core and memory/disk metrics, history sparklines,
  responsive process columns, status footer, and independent modal overlays.
- Added terminal-aware dark/light palettes for `NO_COLOR`, true-color, ANSI
  256-color, and ANSI terminals, plus pure formatting helpers for usage,
  pressure, bytes, uptime, sparklines, and display-width truncation.
- Rendered process rows from visible indices and tree depths, preserved the
  selected process across refreshes, routed table sorting and selection through
  Textual events, and covered filtering, details, help, confirmations, and
  signal selection with Pilot tests.
- Added Syrupy layout snapshots at 80 and 120 columns in true-color and
  ANSI 256-color modes, plus compact/tiny-terminal and no-match coverage.

### Work

- Implement `RtopApp` and compose the title, CPU/core, memory/disk, history,
  process table, footer, and overlay widgets from application state.
- Implement palette selection for `NO_COLOR`, true color, ANSI 256-color, and
  light theme, applying it through supported Textual CSS variables.
- Implement formatting helpers (`usage_glyph`, pressure, bytes, uptime,
  truncation) as small pure functions with edge-case coverage.
- Implement responsive table headers and constraints for compact, normal, and
  wide terminals. Handle tiny dimensions and long process names/commands
  without index errors.
- Render process rows from visible indices and tree depth; preserve selection
  and scroll behavior across refreshes.
- Implement CPU/core summaries, memory and disk summary, sparklines, filter and
  status footer, details, help, kill confirmation, extra confirmation, and
  signal picker.
- Keep rendering read-only: widgets must not mutate snapshots or collector
  state.
- Provide a no-match state and ensure modal visibility does not corrupt the
  underlying table.

### Validation

- `uv run pytest tests/test_ui.py`
- Use Textual Pilot tests and Syrupy snapshots for 80- and 120-column layouts
  in true-color and 256-color modes.
- Cover tiny terminals, no matches, long values, theme/no-color selection, and
  overlay-independent rendering.
- Manually inspect the UI on macOS and Ubuntu terminals at narrow and standard
  widths.

### Exit criteria

- UI interactions produce the documented actions and rendering reflects state
  without mutating domain data.
- Snapshot tests are stable and exercise both normal and constrained layouts.

## 11. Phase 7 — Terminal lifecycle and operational logging

### Outcome (completed 2026-12-02)

- Added an idempotent terminal-session wrapper that flushes output and chains
  exception hooks while leaving raw mode, screen, cursor, and mouse restoration
  to Textual's single terminal owner.
- Added platform-specific log paths and queued JSON logging with rotating files.
  Startup, shutdown, configuration warnings, and Textual/unhandled exceptions
  are recorded without process command contents.
- Connected the gated panic test to the mounted Textual app and propagated
  Textual failures as a non-zero exit status.
- Added unit and PTY subprocess coverage for logging, rotation, normal quit,
  Ctrl-C, panic restoration, and exception recording.
- The PTY suite ran on macOS; Linux runtime verification remains outstanding.

### Work

- Implement `TerminalSession` as an idempotent context manager. Restore raw
  mode, alternate screen, mouse reporting, cursor visibility, terminal
  attributes, and flushed output on all exit paths.
- Install an exception hook that attempts restoration before invoking the
  previously installed hook; restore only once even if both the context
  manager and hook run.
- Integrate terminal lifecycle with Textual carefully so the application does
  not have two competing terminal owners. Use the documented Textual terminal
  lifecycle where possible and keep explicit restoration only for state this
  application owns.
- Implement platform-specific log directory selection and structured file
  logging with rotation. If asynchronous/non-blocking logging is required,
  verify the handler actually queues writes rather than describing a standard
  rotating handler as non-blocking.
- Log configuration warnings, startup/shutdown, and unhandled exceptions
  without logging sensitive process command contents unnecessarily.
- Ensure the panic-test flag is available only in the explicitly gated test
  environment.

### Validation

- `uv run pytest tests/test_terminal.py tests/test_logging.py`
- Verify restoration on normal quit and Ctrl-C in automated subprocess tests.
- Run exception and `--test-panic` checks in a subprocess attached to a PTY;
  confirm raw mode is off, the normal screen is restored, the cursor is
  visible, and mouse capture is disabled.
- Verify log directory creation, rotation, and exception recording on macOS
  and Linux.

### Exit criteria

- Terminal restoration is idempotent and demonstrated on normal, interruption,
  and unhandled-exception paths.
- Runtime errors and configuration problems are diagnosable without being
  hidden by success-shaped fallbacks.

## 12. Phase 8 — CI, packaging, release, and acceptance

### Implementation outcome (2026-12-02)

- Expanded the macOS ARM64, macOS Intel, and Ubuntu CI matrix with lockfile,
  formatting, lint, strict type, API documentation, coverage, native
  PyInstaller build/launch, build, and strict distribution checks.
- Added `scripts/build_universal.sh` to combine separately built native
  architecture executables and verify architecture slices and code signing.
  Packaging remains separate; signing does not imply notarization.
- Local macOS ARM64 validation passed for the lock, full test/coverage suite,
  quality checks, API documentation generation, wheel/sdist, Twine, and an
  actual one-file PyInstaller build. The frozen ARM64 executable passed `--help`
  and PTY launch/normal-quit terminal-restoration checks. The universal
  assembler passed with temporary ARM64 and x86_64 Mach-O fixtures; those
  fixtures are not RTOP executables.
- GitHub Actions run [#7](https://github.com/SDCHESNEY/RTOP-python/actions/runs/46902529724)
  completed successfully on macOS 26 Apple silicon, macOS 26 Intel, and Ubuntu
  24.04. Each runner built the native one-file executable, passed its `--help`
  smoke test, and passed the frozen PTY quit/restoration test along with the
  existing CI gates. Performance, memory, and native-metric evidence remain
  outstanding.

### Work

- Configure CI for macOS ARM, macOS Intel, and Ubuntu with UV setup and
  dependency synchronization.
- Run formatting, lint, strict type checking, tests with coverage, lockfile
  consistency, and package builds in CI.
- Ensure every CI command is backed by a declared dependency. Add `pdoc` only
  if API documentation generation remains a required CI step; likewise ensure
  Twine is available for distribution validation.
- Build wheel and source distribution with `uv build`; verify distributions
  with `twine check` where configured.
- Build the one-file PyInstaller executable on each native matrix runner,
  smoke-test `--help`, and run the frozen binary through the PTY quit and
  terminal-restoration test.
- Keep the universal macOS binary script separate from UV-managed packaging
  where required by PyInstaller, `lipo`, and codesigning tools. Verify both
  architectures and clearly distinguish ad-hoc/certificate signing checks
  from notarization.
- Run the complete automated acceptance matrix:
  - `uv lock --check`
  - `uv run ruff format --check .`
  - `uv run ruff check .`
  - `uv run mypy --strict src/`
  - `bash -n scripts/build_universal.sh`
  - `uv run pyinstaller --clean --noconfirm --onefile --name rtop src/rtop/__main__.py`
  - `uv run pdoc rtop --output-dir "$RUNNER_TEMP/rtop-api-docs"`
  - `uv run pytest --cov=rtop --cov-report=term-missing --tb=short`
  - `uv build`
  - `uv run twine check --strict dist/*`
- Record manual release evidence for:
  - macOS 14+ ARM and Intel and Ubuntu 22.04+ interactive operation.
  - End-to-end collect/update/redraw under 100 ms on a standard development
    host at the stated refresh interval.
  - No more than 5 MB process-resident-memory growth during a 30-minute macOS
    run.
  - Darwin native resident/virtual memory and thread values for a permitted
    process.
  - PTY terminal restoration after injected failure.
  - Universal binary architecture information and successful launch on both
    Mac architectures.

### Exit criteria

- CI is green on all available matrix runners, with platform-specific skips
  clearly scoped and documented.
- Wheel, sdist, and (if release distribution requires it) universal binary
  pass their respective checks.
- Host-only acceptance evidence is recorded separately from automated test
  results; no manual measurement is reported as CI-verified.

## 13. Cross-cutting test and quality gates

Apply these gates throughout implementation rather than deferring all feedback
to the final phase:

- Run the focused test module(s) after each coherent change.
- Run `uv run ruff format --check .`, `uv run ruff check .`, and
  `uv run mypy --strict src/` before merging a phase.
- Use mocks for OS calls, time, process metadata, environment variables, and
  filesystem paths when testing deterministic logic.
- Avoid brittle assertions against live process order or machine-specific
  resource totals.
- Use real child processes only for isolated signal delivery tests, and PTY
  subprocesses only for terminal lifecycle verification.
- Do not claim Darwin FFI correctness from Linux CI or mocked calls alone.
- Keep test skips explicit with a reason; ensure portable behavior remains
  covered on Linux.

## 14. Key risks and mitigations

| Risk | Mitigation |
|---|---|
| Incorrect ctypes ABI or structure layout | Verify against Darwin SDK headers and live macOS tests; isolate all FFI and validate sizes/return counts. |
| Process exits or PID is reused between display and confirmation | Compare `create_time` immediately before signalling; handle disappearance and permission errors explicitly. |
| Textual and custom terminal lifecycle conflict | Establish a single terminal owner and test restoration through PTY subprocesses. |
| Worker thread hangs during shutdown | Use cooperative stop events, bounded polling/sleeps, joins, and shutdown tests. |
| Large process lists cause slow redraw or invalid selection indices | Exercise 5,000-process snapshots; render from stable visible indices and measure the end-to-end cycle. |
| macOS-only logic is unverified in Linux CI | Maintain macOS ARM and Intel runners plus recorded live-host checks for FFI and terminal behavior. |
| Specification and dependency list disagree | Resolve `pdoc`, PyInstaller, Twine, and non-blocking logging dependencies before making CI or release commands mandatory. |
| Fixed mouse coordinates break under layout changes | Keep hit testing localized and migrate to Textual `Region` geometry when layout becomes responsive/configurable. |

## 15. Definition of done

The implementation is complete when all phase exit criteria are met, the
automated acceptance checks pass on the supported CI matrix, and the required
manual macOS/platform measurements are recorded. The shipped behavior must
match the documented fallback and safety guarantees, including explicit
confirmation for signals, PID protection, PID-reuse detection, deterministic
selection restoration, and terminal recovery after abnormal exit.
