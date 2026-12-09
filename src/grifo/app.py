"""Ponto de entrada do Grifo."""

import argparse

from grifo import __version__


def build_parser() -> argparse.ArgumentParser:
    """Monta o parser da linha de comando.

    Returns:
        O parser com a opção `--version`.
    """
    parser = argparse.ArgumentParser(
        prog="grifo", description="Ações rápidas sobre o texto selecionado."
    )
    parser.add_argument("--version", action="version", version=f"grifo {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada do comando `grifo`.

    Args:
        argv: Argumentos da linha de comando; padrão `sys.argv[1:]`.

    Returns:
        O código de saída do processo.
    """
    build_parser().parse_args(argv)
    return 0
