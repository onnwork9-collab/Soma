@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist "Native\Soma.exe" goto missing
if not exist "Scenes\Aurora\main.scene" goto missing
set "dest=Renders\Aurora-%RANDOM%-%RANDOM%.png"
if /i "%~1"=="--warp" set "SOMA_DEVICE=warp"
"Native\Soma.exe" "Scenes\Aurora\main.scene" --snapshot 1920 24 24 "%dest%"
if errorlevel 1 goto failed
if not defined SOMA_BATCH start "" "%dest%"
popd
exit /b 0
:missing
echo The renderer or compiled scene is missing. See START.md for the source build.
:failed
echo Check START.md for the hardware and software rendering options.
popd
if not defined SOMA_BATCH pause
exit /b 1
