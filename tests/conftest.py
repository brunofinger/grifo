import os

# The interface tests run without a display (WSL/CI).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
