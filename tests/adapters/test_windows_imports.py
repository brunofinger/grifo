import subprocess
import sys


def test_portable_modules_do_not_import_win32():
    code = (
        "import sys; import grifo.adapters.windows.hotkey, grifo.adapters.selection, "
        "grifo.adapters.replace; print('grifo.adapters.windows.win32' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
