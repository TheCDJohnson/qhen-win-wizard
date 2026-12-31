@echo off
rem ============================================================================
rem  Q-HEN for Windows - one double-click entry point
rem ----------------------------------------------------------------------------
rem  This is NOT a native Windows port of Q-HEN. Q-HEN's networking and image
rem  tools are Linux-only, so this launcher sets up WSL2 (the built-in Windows
rem  Linux layer) under the hood and runs a guided, safety-gated wizard inside
rem  it. To you it feels like a Windows app; the Linux tools still run correctly.
rem
rem  It relaunches itself as Administrator (needed only to enable WSL2 the first
rem  time) and then hands off to scripts\bootstrap.ps1.
rem ============================================================================
setlocal

rem --- Re-launch elevated if we are not already Administrator ------------------
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [*] Requesting Administrator rights ^(needed once to enable WSL2^)...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "HERE=%~dp0"
echo [*] Launching Q-HEN Windows bootstrap...
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%scripts\bootstrap.ps1"
set "RC=%errorlevel%"

echo.
if "%RC%"=="0" (
    echo [+] Done. You can close this window.
) else (
    echo [!] The bootstrap exited with code %RC%. Scroll up for the reason.
)
echo.
pause
endlocal
