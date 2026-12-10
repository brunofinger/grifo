# Installs Grifo for the current user (no administrator rights needed).
#   - copies dist\Grifo to %LOCALAPPDATA%\Programs\Grifo (replacing an older install)
#   - adds a "Grifo" shortcut to the Start menu
#   - if "Start with Windows" is on, points it at the installed Grifo.exe
#   - starts Grifo (unless -NoStart)
# Usage (PowerShell, in the repository folder):
#   .\scripts\install-windows.ps1            # install the build in dist\Grifo
#   .\scripts\install-windows.ps1 -Build     # build first, then install
# Settings, the sign-in and the log stay in %APPDATA%\Grifo and are kept across installs.
param(
    [switch]$Build,
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").ProviderPath
$source = Join-Path $root "dist\Grifo"
$target = Join-Path $env:LOCALAPPDATA "Programs\Grifo"
$exe = Join-Path $target "Grifo.exe"
$shortcut = Join-Path ([Environment]::GetFolderPath("Programs")) "Grifo.lnk"
$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"

if ($Build) {
    & (Join-Path $PSScriptRoot "build-windows.ps1")
}
if (-not (Test-Path (Join-Path $source "Grifo.exe"))) {
    throw "No build found in $source. Run .\scripts\build-windows.ps1 first (or use -Build)."
}

# A running Grifo locks its files: close it before replacing them.
$running = Get-Process Grifo -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "Closing the running Grifo..."
    $running | Stop-Process -Force
    $running | Wait-Process -Timeout 10 -ErrorAction SilentlyContinue
}

# Copy to a temporary folder first, then swap, so a failed copy never leaves half an install.
$staging = "$target.new"
if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
Copy-Item -Recurse $source $staging
if (Test-Path $target) { Remove-Item -Recurse -Force $target }
Rename-Item $staging (Split-Path $target -Leaf)
Write-Host "Installed to $target"

# Start menu shortcut.
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($shortcut)
$link.TargetPath = $exe
$link.WorkingDirectory = $target
$link.IconLocation = "$exe,0"
$link.Description = "Quick actions on the selected text"
$link.Save()
Write-Host "Start menu shortcut: $shortcut"

# If "Start with Windows" was already on, keep it pointing at this install.
$current = (Get-ItemProperty -Path $runKey -Name Grifo -ErrorAction SilentlyContinue).Grifo
if ($current) {
    Set-ItemProperty -Path $runKey -Name Grifo -Value "`"$exe`""
    Write-Host "Start with Windows now uses $exe"
} else {
    Write-Host "Tip: turn on Settings > Start with Windows to start Grifo at sign-in."
}

if (-not $NoStart) {
    # Start it through Explorer, not as a child of this shell: when this script runs from a
    # packaged (MSIX) app's terminal, e.g. the Claude desktop app, its children inherit the
    # package's file redirection, and Grifo would keep its settings in a private copy of
    # %APPDATA%\Grifo that the Grifo you start from the Start menu never sees.
    Start-Process explorer.exe -ArgumentList "`"$exe`""
    Write-Host "Grifo is running: look for its icon in the tray, then select text and press your shortcut (default Ctrl+Alt+Space)."
}
