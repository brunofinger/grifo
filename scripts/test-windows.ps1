# Runs on Windows the tests that depend on the Win32 API (DPAPI, keyboard, registry).
# Usage (PowerShell, in the repository folder):  .\scripts\test-windows.ps1
$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "$PSScriptRoot\..\src"
uv run --no-project --python 3.12 --with pytest python -m pytest -o addopts="" -p no:cacheprovider "$PSScriptRoot\..\tests\adapters\windows" @args
