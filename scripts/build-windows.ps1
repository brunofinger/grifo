# Builds dist\Grifo\Grifo.exe with PyInstaller (one folder, no console).
# Usage (PowerShell, in the repository folder):  .\scripts\build-windows.ps1
# Needs uv for Windows; the dependencies come from uv.lock, so the build matches the tests.
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").ProviderPath  # plain path, also on a WSL share
$build = Join-Path $env:TEMP "grifo-build"
New-Item -ItemType Directory -Force $build | Out-Null

# Runtime dependencies pinned by uv.lock (without dev tools and without Grifo itself).
$requirements = Join-Path $build "requirements.txt"
uv export --project $root --no-dev --no-hashes --no-emit-project --format requirements-txt -o $requirements | Out-Null
if ($LASTEXITCODE -ne 0) { throw "uv export failed" }

# Build in a local temp folder (fast even when the repo is on a WSL share), then copy back.
uv run --no-project --python 3.12 --with-requirements $requirements --with "pyinstaller>=6.10" `
    pyinstaller "$root\packaging\grifo.spec" --noconfirm --clean `
    --distpath "$build\dist" --workpath "$build\work"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Force $dist | Out-Null
if (Test-Path "$dist\Grifo") { Remove-Item -Recurse -Force "$dist\Grifo" }
Copy-Item -Recurse "$build\dist\Grifo" "$dist\Grifo"
Write-Host "Built $dist\Grifo\Grifo.exe"
