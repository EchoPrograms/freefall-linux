@echo off
if /I "%~1"=="stop" (
  wsl.exe --exec systemctl --user stop freefall-guide.service freefall-phone.service
  exit /b
)
if /I "%~1"=="toggle" (
  wsl.exe --exec systemctl --user kill --kill-whom=main --signal=USR1 freefall-guide.service
  exit /b
)
wsl.exe --exec bash -lc "exec ~/.local/bin/freefall-windows"
if errorlevel 1 pause
