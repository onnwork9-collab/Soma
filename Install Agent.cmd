@echo off
setlocal
pushd "%~dp0" || exit /b 1
where py.exe >nul 2>nul
if errorlevel 1 (
  echo Install the 64-bit Python 3.11 interpreter with the Windows Python launcher first.
  set "result=1"
  goto done
)
py -3.11 -B Setup\bootstrap.py %*
set "result=%errorlevel%"
if "%result%"=="0" if exist "Native\Soma.exe" (
  .venv\Scripts\python.exe -B agent.py doctor
  if errorlevel 1 set "result=1"
)
:done
popd
if not defined SOMA_BATCH pause
exit /b %result%
