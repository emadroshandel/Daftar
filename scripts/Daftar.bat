@echo off
REM Double-click on Windows: starts Daftar inside WSL and opens the recorder in your browser.
REM Edit DISTRO / PROJECT if yours differ.
set DISTRO=Ubuntu
set PROJECT=~/projects/daftar

start "Daftar" wsl -d %DISTRO% -- bash -lc "cd %PROJECT% && bash scripts/run.sh serve --warmup"
timeout /t 20 /nobreak >nul
start "" http://localhost:8765
