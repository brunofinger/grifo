"""Grifo entry point."""

import argparse

from grifo import __version__


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The parser with the `--version` option.
    """
    parser = argparse.ArgumentParser(
        prog="grifo", description="Quick actions on the selected text."
    )
    parser.add_argument("--version", action="version", version=f"grifo {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point of the `grifo` command.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        The process exit code.
    """
    build_parser().parse_args(argv)
    return 0
