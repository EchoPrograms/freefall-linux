@echo off
if /I "%~1"=="stop" (
  wsl.exe --exec systemctl --user stop freefall-guide.service freefall-phone.service
  exit /b
)
set mode=
if /I "%~1"=="toggle" set mode=toggle
wsl.exe --exec bash -lc "exec ~/.local/bin/freefall-windows %mode%"
if errorlevel 1 pause
