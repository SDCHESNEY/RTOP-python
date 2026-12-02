# RTOP

A macOS-first terminal system monitor written in Python, with a portable
Linux fallback.

## Status

RTOP is under development. The project foundation, configuration, CLI options,
portable/native collection, process control, application state, and Phase 5
worker/event composition are implemented. The full Textual interface remains
planned.

The `rtop` console entry point composes the selected collector, state, workers,
and a minimal Textual shell. The responsive monitor interface is planned for
Phase 6.

## Requirements

- Python 3.12 or newer.
- [UV](https://docs.astral.sh/uv/) for dependency management, environments,
  testing, and builds.
- macOS is the primary target; Linux portability is planned. Windows is not
  supported.

## Development setup

From the project root:

```sh
uv python install 3.12
uv sync --all-extras --python 3.12
```

Verify the shared model is importable:

```sh
uv run --python 3.12 python -c "from rtop.collector import Snapshot; print(Snapshot.empty())"
```

## Quality checks

```sh
uv run --python 3.12 pytest
uv run --python 3.12 ruff format --check .
uv run --python 3.12 ruff check .
uv run --python 3.12 mypy --strict src/
uv lock --check
```

Format code with `uv run --python 3.12 ruff format .`. After changing
dependencies, regenerate `uv.lock` with `uv lock`.

## Continuous integration

GitHub Actions runs the quality checks and live collector tests on Ubuntu
24.04, macOS 26 Apple silicon, and macOS 26 Intel. The macOS jobs use the
closest GitHub-hosted version available to the development laptop's macOS
27.0.1; they do not verify macOS 27 itself. The macOS tests compare native
process metrics with `psutil` and physical memory with `sysctl`. The Linux test
exercises explicit native selection against a live portable snapshot.

## Packaging

```sh
uv build
uv run --python 3.12 twine check dist/*
```

Builds produce a wheel and source distribution under `dist/`. Standalone
macOS binaries and release automation are planned for a later phase.

## Project structure

```text
Documents/             Technical specification and phased implementation plan
src/rtop/              Python package and console entry point
src/rtop/collector/    Shared models, psutil collection, and Darwin enrichment
tests/                 Package smoke tests and collector contract tests
.github/agents/        Python developer Copilot agent definition
pyproject.toml         Package metadata, dependencies, and tool configuration
uv.lock                Resolved dependency versions
```

## Design and roadmap

See the [technical specification](Documents/technicalspecification.md) for the
target design and the [implementation plan](Documents/implementation.md) for
phase details, recorded outcomes, and acceptance criteria.

The planned architecture separates immutable collection snapshots, application
state, input translation, rendering, and process control. Native macOS data
will augment a portable `psutil` collector. Process signalling must require
confirmation, protect PID 1 and the monitor itself, and check process creation
time before delivery.

## Contributing

Read the implementation plan and existing code before making changes. Keep
contributions focused on the requested phase, add tests for changed behavior,
and run the relevant quality checks. Platform-specific behavior needs explicit
platform-aware tests; mocked checks alone do not verify Darwin FFI or real
terminal restoration.

## License

RTOP is licensed under the [MIT License](LICENSE).
