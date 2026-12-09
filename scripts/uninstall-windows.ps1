# Removes Grifo for the current user: the program, the Start menu shortcut and
# "Start with Windows". Settings and the sign-in in %APPDATA%\Grifo are kept unless -RemoveData.
# Usage (PowerShell):  .\scripts\uninstall-windows.ps1 [-RemoveData]
param([switch]$RemoveData)
$ErrorActionPreference = "Stop"
$target = Join-Path $env:LOCALAPPDATA "Programs\Grifo"
$shortcut = Join-Path ([Environment]::GetFolderPath("Programs")) "Grifo.lnk"
$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"

$running = Get-Process Grifo -ErrorAction SilentlyContinue
if ($running) {
    $running | Stop-Process -Force
    $running | Wait-Process -Timeout 10 -ErrorAction SilentlyContinue
}
if (Test-Path $target) { Remove-Item -Recurse -Force $target; Write-Host "Removed $target" }
if (Test-Path $shortcut) { Remove-Item -Force $shortcut; Write-Host "Removed $shortcut" }
Remove-ItemProperty -Path $runKey -Name Grifo -ErrorAction SilentlyContinue
if ($RemoveData) {
    $data = Join-Path $env:APPDATA "Grifo"
    if (Test-Path $data) { Remove-Item -Recurse -Force $data; Write-Host "Removed $data" }
} else {
    Write-Host "Kept your settings and sign-in in $env:APPDATA\Grifo (use -RemoveData to delete them)."
}
Write-Host "Grifo is uninstalled."
