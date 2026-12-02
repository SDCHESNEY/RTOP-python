"""Console entry point for RTOP."""

import typer
from typer.main import get_command

from rtop.cli import CLISettings, app


def main() -> None:
    """Parse startup options until the monitor is composed in a later phase."""
    try:
        settings = get_command(app).main(standalone_mode=False)
    except typer.BadParameter as exc:
        exc.show()
        raise SystemExit(exc.exit_code) from None

    if isinstance(settings, CLISettings):
        raise SystemExit("RTOP monitor startup is not implemented yet.")


if __name__ == "__main__":
    main()
