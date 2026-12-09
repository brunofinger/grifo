# Roda no Windows os testes que dependem da API Win32 (DPAPI, teclado, registro).
# Uso (PowerShell, na pasta do repositório):  .\scripts\test-windows.ps1
$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "$PSScriptRoot\..\src"
uv run --no-project --python 3.12 --with pytest python -m pytest -o addopts="" -p no:cacheprovider "$PSScriptRoot\..\tests\adapters\windows" @args
