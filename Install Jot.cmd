@echo off
rem Double-click to install Jot for this Windows user.
cd /d "%~dp0"
if not exist jot.pyw (
  echo Please unzip the download first: right-click it and choose Extract All.
  goto end
)
where py >nul 2>nul
if errorlevel 1 (
  echo Jot needs Python. Get it from https://www.python.org/downloads/ and run this again.
  goto end
)
py jot.pyw --install
if errorlevel 1 (
  echo Jot could not be installed.
) else (
  echo Done. Jot is on your desktop and in the Start menu.
)
:end
if not defined JOT_NO_PAUSE pause
