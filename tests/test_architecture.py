"""Regras de arquitetura e documentação que valem para todo o código em `src/grifo`."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "grifo"
FILES = sorted(SRC.rglob("*.py"))

# camada → pacotes de terceiros e camadas do Grifo que ela NÃO pode importar
FORBIDDEN = {
    "core": {
        "PySide6",
        "httpx",
        "ctypes",
        "winreg",
        "grifo.adapters",
        "grifo.services",
        "grifo.ui",
        "grifo.app",
    },
    "adapters": {"PySide6", "grifo.services", "grifo.ui", "grifo.app"},
    "services": {"grifo.ui", "grifo.app", "ctypes", "winreg"},
    "ui": {"httpx", "ctypes", "winreg", "grifo.adapters", "grifo.app"},
}
WINDOWS_ONLY = {"ctypes", "winreg"}


def layer_of(path: Path) -> str | None:
    parts = path.relative_to(SRC).parts
    return parts[0] if len(parts) > 1 else None


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def matches(name: str, banned: str) -> bool:
    return name == banned or name.startswith(banned + ".")


def rel(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


@pytest.mark.parametrize("path", FILES, ids=rel)
def test_layer_dependencies(path):
    layer = layer_of(path)
    if layer not in FORBIDDEN:
        return
    banned = FORBIDDEN[layer]
    # só os adaptadores do Windows podem usar ctypes/winreg
    if rel(path).startswith("adapters/windows/"):
        banned = banned - WINDOWS_ONLY
    elif layer == "adapters":
        banned = banned | WINDOWS_ONLY
    bad = sorted(n for n in imports_of(path) for b in banned if matches(n, b))
    assert not bad, f"{rel(path)} (camada {layer}) não pode importar: {bad}"


@pytest.mark.parametrize("path", FILES, ids=rel)
def test_every_module_class_and_function_has_a_docstring(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    missing = []
    if not ast.get_docstring(tree):
        missing.append("<módulo>")
    for node in ast.walk(tree):
        is_def = isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        if is_def and not ast.get_docstring(node):
            missing.append(f"{node.name} (linha {node.lineno})")
    assert not missing, f"{rel(path)} sem docstring: {missing}"


def test_layers_exist():
    for layer in ("core", "adapters"):
        assert (SRC / layer / "__init__.py").exists()
