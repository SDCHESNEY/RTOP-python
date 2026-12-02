# RTOP

A macOS-first terminal system monitor written in Python, with a portable
Linux fallback.

## Status

RTOP development is complete. Configuration, CLI options, portable/native
collection, process control, application state, workers, the Textual interface,
terminal lifecycle, operational logging, CI, and packaging are implemented.
Native PyInstaller builds and launch checks pass on macOS Apple silicon,
macOS Intel, and Linux. Remaining manual release-acceptance measurements are
tracked in the [implementation plan](Documents/implementation.md).

The `rtop` console entry point composes the selected collector, state, workers,
and a responsive Textual monitor with system metrics, process navigation,
filtering, details, help, and guarded signal dialogs.

## Requirements

- Python 3.12 or newer.
- [UV](https://docs.astral.sh/uv/) for dependency management, environments,
  testing, and builds.
- macOS is the primary target, with a portable Linux fallback. Windows is not
  supported.

## Install and run

Clone the repository, install Python 3.12 with UV, and sync the runtime
dependencies:

```sh
git clone https://github.com/SDCHESNEY/RTOP-python.git
cd RTOP-python
uv python install 3.12
uv sync --python 3.12
uv run --python 3.12 rtop
```

To install the `rtop` command in UV's tool environment instead, run this from
the repository root:

```sh
uv tool install --python 3.12 .
rtop
```

To remove that tool installation later, run `uv tool uninstall rtop`.

## Using RTOP

The monitor refreshes once per second by default. Run `rtop --help` to see all
startup options. For example, choose a 500 ms refresh interval and the light
theme, or explicitly select the portable collector:

```sh
uv run rtop --refresh-ms 500 --theme light
uv run rtop --collector psutil
```

The refresh interval must be at least 250 ms. By default, RTOP uses the native
collector on macOS and the portable `psutil` collector on Linux.

Press `/` to filter process names and commands; use `pid:`, `user:`, or `path:`
to limit a filter to a specific field.

| Key | Action |
| --- | --- |
| Up / Down, Page Up / Page Down | Move through processes |
| Home / End | Select the first or last process |
| Tab / Shift+Tab | Change the sort field |
| `s` | Reverse sort direction |
| `/` | Edit the process filter |
| `x` | Clear the filter |
| `p` | Pause or resume sampling |
| `t` | Toggle process tree view |
| Enter | Show details for the selected process |
| `?` | Open keyboard help |
| `k` | Open the process-signal confirmation |
| `q`, Ctrl+C, or Ctrl+Q | Quit |

When the signal confirmation is open, press Enter or `y` to confirm, `n` or
Esc to cancel, or `v` to choose a different signal. Use the arrow keys to
choose a signal and Enter to select it. Process signals can stop or terminate
programs; check the selected process and signal before confirming.

## Development setup

From the project root, install the development tools as well:

```sh
uv sync --all-extras --python 3.12
```

## Quality checks

```sh
uv run --python 3.12 pytest
uv run --python 3.12 pytest --cov=rtop --cov-report=term-missing
uv run --python 3.12 ruff format --check .
uv run --python 3.12 ruff check .
uv run --python 3.12 mypy --strict src/
uv lock --check
uv build
uv run --python 3.12 twine check --strict dist/*
```

Format code with `uv run --python 3.12 ruff format .`. After changing
dependencies, regenerate `uv.lock` with `uv lock`.

## Continuous integration

GitHub Actions runs lock, formatting, lint, strict type, API documentation,
coverage, native PyInstaller build and launch, and distribution checks on
Ubuntu 24.04, macOS 26 Apple silicon, and macOS 26 Intel. The macOS tests
compare native process metrics with `psutil` and physical memory with `sysctl`.
The Linux test exercises explicit native selection against a live portable
snapshot.

## Packaging

```sh
uv build
uv run --python 3.12 twine check --strict dist/*
```

Builds produce a wheel and source distribution under `dist/`. After
`uv sync --all-extras`, produce standalone macOS architecture builds on native
ARM64 and x86_64 hosts. On ARM64, run:

```sh
uv run pyinstaller --clean --noconfirm --onefile \
  --name rtop --distpath dist/arm64 --workpath build/arm64 \
  --specpath build/arm64 src/rtop/__main__.py
```

Repeat on the Intel host with `x86_64` replacing `arm64` in the output
directories. Place both executables at `dist/arm64/rtop` and
`dist/x86_64/rtop`, then run
`scripts/build_universal.sh` on macOS to combine and verify them with `lipo`.
The script signs ad hoc by default; set `RTOP_CODESIGN_IDENTITY` to use a
certificate. Neither signature check performs notarization.

## Project structure

```text
Documents/             Technical specification and phased implementation plan
src/rtop/              Python package and console entry point
src/rtop/collector/    Shared models, psutil collection, and Darwin enrichment
tests/                 Package smoke tests and collector contract tests
scripts/               macOS universal-binary assembly
.github/agents/        Python developer Copilot agent definition
pyproject.toml         Package metadata, dependencies, and tool configuration
uv.lock                Resolved dependency versions
```

## Design and roadmap

See the [technical specification](Documents/technicalspecification.md) for the
target design and the [implementation plan](Documents/implementation.md) for
phase details, recorded outcomes, and acceptance criteria.

The architecture separates immutable collection snapshots, application state,
input translation, rendering, and process control. Native macOS data augments
a portable `psutil` collector. Process signalling requires confirmation,
protects PID 1 and the monitor itself, and checks process creation time before
delivery.

## Contributing

Read the implementation plan and existing code before making changes. Keep
contributions focused on the requested phase, add tests for changed behavior,
and run the relevant quality checks. Platform-specific behavior needs explicit
platform-aware tests; mocked checks alone do not verify Darwin FFI or real
terminal restoration.

## License

RTOP is licensed under the [MIT License](LICENSE).
