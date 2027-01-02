$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    wsl.exe --exec bash ../uninstall.sh --yes
    if ($LASTEXITCODE -ne 0) { throw 'Could not remove Freefall from WSL' }
} finally { Pop-Location }
$root = Join-Path $env:LOCALAPPDATA 'Freefall'
foreach ($name in 'Freefall','Freefall microphone','Stop Freefall') {
    Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('Programs')) "$name.lnk") -ErrorAction SilentlyContinue
}
foreach ($item in 'host.py','Freefall.cmd','runtime') {
    $file = Join-Path $root $item
    if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Recurse -Force }
}
