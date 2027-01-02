# Run as the desktop user from a local Windows checkout.
param([switch]$Phone, [switch]$WindowsT3)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'Freefall'
$python = Join-Path $root 'runtime\Scripts\python.exe'
function Check-Exit($step) {
    if ($LASTEXITCODE -ne 0) { throw "$step failed ($LASTEXITCODE)" }
}
if (-not [Environment]::Is64BitOperatingSystem) { throw 'Use Windows x64.' }
wsl.exe --exec bash -c 'test -d /mnt/wslg && systemctl --user show-environment >/dev/null && test $(id -u) != 0'
Check-Exit 'WSL 2 with WSLg, systemd and a regular default user'
$t3cli = '-'
if ($WindowsT3) {
    $t3cli = Join-Path $env:USERPROFILE '.t3\bin\t3.exe'
    if (-not (Test-Path -LiteralPath $t3cli -PathType Leaf)) {
        $t3cli = (Get-Command t3.exe -CommandType Application -ErrorAction Stop).Source
    }
}
New-Item -ItemType Directory -Force -Path $root | Out-Null
py -3.12 -c 'import sys; sys.exit(sys.maxsize < 2**32)'
Check-Exit '64-bit Python 3.12'
py -3.12 -m venv (Join-Path $root 'runtime')
Check-Exit 'Python 3.12 environment'
& $python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements.txt')
Check-Exit 'Desktop dependencies'
& $python -I -c 'import win32api, win32gui, win32clipboard, win32process, PIL.ImageGrab, uiautomation, pycaw.pycaw, screen_brightness_control, winrt.windows.media.control'
Check-Exit 'Windows imports'
Copy-Item "$PSScriptRoot\host.py","$PSScriptRoot\Freefall.cmd" -Destination $root -Force
Push-Location $PSScriptRoot
try {
    wsl.exe --exec bash -l ./setup.sh $root ([int]$Phone.IsPresent) $env:USERPROFILE $t3cli
    Check-Exit 'Freefall in WSL'
} finally { Pop-Location }
$entries = @{ 'Freefall' = ''; 'Freefall microphone' = 'toggle'; 'Stop Freefall' = 'stop' }
foreach ($name in $entries.Keys) {
    # An existing shortcut is changed in place, so a key that the user gave it stays.
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) "$name.lnk"))
    $shortcut.TargetPath = Join-Path $root 'Freefall.cmd'
    $shortcut.Arguments = $entries[$name]
    $shortcut.WorkingDirectory = $root
    $shortcut.WindowStyle = 7
    $shortcut.Save()
}
Write-Host 'Sign in to Codex or Claude in WSL, then open Freefall from Start.'
