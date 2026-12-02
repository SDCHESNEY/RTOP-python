"""Console entry point and application composition root."""

import typer
from typer.main import get_command

from rtop.app import AppState
from rtop.cli import CLISettings
from rtop.cli import app as cli_app
from rtop.collector import SystemCollector, create_collector
from rtop.event import WorkerSet
from rtop.logging import get_logger, init_logging, shutdown_logging
from rtop.process.signal import UnixProcessController
from rtop.process.sort import SortKey
from rtop.terminal import TerminalSession
from rtop.ui import RtopApp


def run(settings: CLISettings, collector: SystemCollector | None = None) -> None:
    """Compose the collector, state, workers, and Textual application."""
    selected_collector = (
        create_collector(settings.collector.value) if collector is None else collector
    )
    state = AppState(
        controller=UnixProcessController(),
        theme=settings.theme,
        sort_key=SortKey(settings.config.default_sort),
        status=settings.config_diagnostic or "",
    )
    workers = WorkerSet.start(selected_collector, settings.refresh_ms)
    try:
        with TerminalSession():
            app = RtopApp(
                state,
                workers,
                logger=get_logger(),
                test_panic=settings.test_panic,
            )
            app.run()
        if app.return_code not in (None, 0):
            raise SystemExit(app.return_code)
    finally:
        workers.stop()


def main() -> None:
    """Parse startup options and run the composed monitor."""
    try:
        settings = get_command(cli_app).main(standalone_mode=False)
    except typer.BadParameter as exc:
        exc.show()
        raise SystemExit(exc.exit_code) from None

    if isinstance(settings, CLISettings):
        logger = init_logging()
        try:
            if settings.config_diagnostic is not None:
                logger.warning(
                    "Configuration warning", diagnostic=settings.config_diagnostic
                )
            logger.info(
                "Starting RTOP",
                collector=settings.collector.value,
                refresh_ms=settings.refresh_ms,
            )
            try:
                run(settings)
            except Exception:
                logger.exception("RTOP terminated with an unhandled exception")
                raise
        finally:
            logger.info("Shutting down RTOP")
            shutdown_logging()


if __name__ == "__main__":
    main()
