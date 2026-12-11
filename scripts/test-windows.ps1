# Runs on Windows the tests that depend on the Win32 API (DPAPI, keyboard, registry, OCR,
# UI Automation).
# Usage (PowerShell, in the repository folder):  .\scripts\test-windows.ps1
$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "$PSScriptRoot\..\src"
$winrt = "runtime", "Windows.Foundation", "Windows.Foundation.Collections", "Windows.Globalization",
    "Windows.Graphics.Imaging", "Windows.Media.Ocr", "Windows.Storage.Streams" |
    ForEach-Object { "--with"; "winrt-$_" }
uv run --no-project --python 3.12 --with pytest --with comtypes @winrt python -m pytest -o addopts="" -p no:cacheprovider "$PSScriptRoot\..\tests\adapters\windows" @args
