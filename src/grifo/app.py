"""Ponto de entrada do Grifo."""

import argparse

from grifo import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grifo", description="Ações rápidas sobre o texto selecionado."
    )
    parser.add_argument("--version", action="version", version=f"grifo {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0
