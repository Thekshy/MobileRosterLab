@echo off
setlocal DisableDelayedExpansion
if not exist "%~dp0update.py" goto missing
py -3 -B -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto launcher
python -B -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto python
echo Please install Python 3.10 or newer from python.org, then try again.
set "rc=1"
goto finish

:missing
echo Cannot find update.py. Extract the complete tool folder first.
set "rc=1"
goto finish

:launcher
py -3 -B -X utf8 "%~dp0update.py" %*
set "rc=%errorlevel%"
goto finish

:python
python -B -X utf8 "%~dp0update.py" %*
set "rc=%errorlevel%"

:finish
if "%~2"=="" pause
exit /b %rc%
