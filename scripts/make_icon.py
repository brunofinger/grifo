"""Write `packaging/grifo.ico` from the icon drawn in `grifo.ui.icon` (run once, then commit).

Usage: `QT_QPA_PLATFORM=offscreen uv run python scripts/make_icon.py`
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication

from grifo.ui.icon import app_icon

SIZES = (16, 24, 32, 48, 64, 256)


def main() -> int:
    """Write the multi-size `.ico` (Windows reads all sizes from one file).

    Returns:
        The exit code.
    """
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    out = Path(__file__).resolve().parents[1] / "packaging" / "grifo.ico"
    pngs = []
    icon = app_icon()
    for size in SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        icon.pixmap(size, size).toImage().save(buffer, "PNG")
        pngs.append((size, bytes(buffer.data().data())))
    # ICO container with PNG entries (supported since Windows Vista).
    header = (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + len(pngs).to_bytes(2, "little")
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in pngs:
        dim = 0 if size >= 256 else size
        entries += bytes([dim, dim, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
        entries += len(data).to_bytes(4, "little") + offset.to_bytes(4, "little")
        offset += len(data)
        blobs += data
    out.write_bytes(header + entries + blobs)
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
