"""Architecture and documentation rules that apply to all the code in `src/grifo`."""

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "grifo"
FILES = sorted(SRC.rglob("*.py"))

# layer → third-party packages and Grifo layers it must NOT import
FORBIDDEN = {
    "core": {
        "PySide6",
        "httpx",
        "ctypes",
        "winreg",
        "winrt",
        "grifo.adapters",
        "grifo.services",
        "grifo.ui",
        "grifo.app",
    },
    "adapters": {"PySide6", "grifo.services", "grifo.ui", "grifo.app"},
    "services": {"grifo.ui", "grifo.app", "ctypes", "winreg", "winrt"},
    "ui": {"httpx", "ctypes", "winreg", "winrt", "grifo.adapters", "grifo.app"},
}
WINDOWS_ONLY = {"ctypes", "winreg", "winrt"}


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
    # only the Windows adapters may use ctypes/winreg/winrt
    if rel(path).startswith("adapters/windows/"):
        banned = banned - WINDOWS_ONLY
    elif layer == "adapters":
        banned = banned | WINDOWS_ONLY
    bad = sorted(n for n in imports_of(path) for b in banned if matches(n, b))
    assert not bad, f"{rel(path)} (layer {layer}) must not import: {bad}"


@pytest.mark.parametrize("path", FILES, ids=rel)
def test_every_module_class_and_function_has_a_docstring(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    missing = []
    if not ast.get_docstring(tree):
        missing.append("<module>")
    for node in ast.walk(tree):
        is_def = isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        if is_def and not ast.get_docstring(node):
            missing.append(f"{node.name} (line {node.lineno})")
    assert not missing, f"{rel(path)} missing docstring: {missing}"


def test_layers_exist():
    for layer in ("core", "adapters"):
        assert (SRC / layer / "__init__.py").exists()


TESTS = Path(__file__).resolve().parent
# monkeypatch.setattr(QSomething, ...), (module.QSomething, ...) or ("pkg.QSomething.attr", ...)
_QT_CLASS_PATCH = re.compile(
    r'monkeypatch\.setattr\(\s*(?:"[\w.]*\.Q[A-Z]\w*\.\w+"|(?:[\w.]+\.)?Q[A-Z]\w*\s*,)'
)


def test_bug_tests_never_monkeypatch_qt_classes():
    # Patching (and un-patching) methods of Qt/Shiboken classes corrupted memory now and
    # then ("malloc_consolidate(): unaligned fastbin chunk") and crashed the test run.
    # Swap the module's reference instead, or inject the behavior.
    offenders = [
        f"{path.relative_to(TESTS)}:{n}"
        for path in TESTS.rglob("*.py")
        if path.name != "test_architecture.py"  # this file holds the examples
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if _QT_CLASS_PATCH.search(line)
    ]
    assert not offenders, f"tests patch Qt classes: {offenders}"


@pytest.mark.parametrize(
    ("line", "bad"),
    [
        ('monkeypatch.setattr(QLocalServer, "listen", f)', True),
        ('monkeypatch.setattr(app.QDesktopServices, "openUrl", f)', True),
        ('monkeypatch.setattr("grifo.ui.palette.window.QCursor.pos", f)', True),
        ('monkeypatch.setattr("grifo.ui.palette.window.QCursor", fake)', False),
        ('monkeypatch.setattr(app, "QDesktopServices", fake)', False),
    ],
)
def test_qt_class_patch_pattern(line, bad):
    assert bool(_QT_CLASS_PATCH.search(line)) is bad


def test_bug_root_conftest_imports_only_the_standard_library_and_pytest():
    """`scripts/test-windows.ps1` runs pytest without Grifo's dependencies (no httpx, no Qt),
    so the root conftest must not import them, directly or through `grifo`."""
    import ast
    import sys
    from pathlib import Path

    tree = ast.parse((Path(__file__).parent / "conftest.py").read_text(encoding="utf-8"))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    assert modules <= set(sys.stdlib_module_names) | {"pytest"}, modules
