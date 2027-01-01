@echo off
setlocal enabledelayedexpansion
title Q-HEN - Sideload Android 15 GSI

rem Windows-side USB sideload. WSL cannot see USB, but recovery's
rem "Apply update from ADB" is USB-only, so we do this step on Windows.
rem
rem We do NOT bundle adb.exe: some antivirus heuristically flag Google's adb
rem as a false positive (it scans clean on VirusTotal). Instead we use an adb
rem already on your PATH, a copy we downloaded earlier, or we fetch Google's
rem official "platform-tools" on demand.

set "ZIP=%USERPROFILE%\Downloads\PS_Portal_remote_player_8.0.0_gsi.zip"
set "CACHE=%LOCALAPPDATA%\qhen-winadb"
set "PTURL=https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
set "ADB="

echo(
echo  ================= Q-HEN GSI sideload =================
echo(

rem --- Locate adb -------------------------------------------------------------
rem 1) already installed and on PATH?
where adb >nul 2>&1 && set "ADB=adb"

rem 2) a copy we downloaded on a previous run?
if not defined ADB if exist "%CACHE%\platform-tools\adb.exe" set "ADB=%CACHE%\platform-tools\adb.exe"

rem 3) download Google's official platform-tools (one time)
if not defined ADB (
  echo  [*] Getting Google's adb tools ^(one-time download, official Google URL^)...
  if not exist "%CACHE%" mkdir "%CACHE%"
  powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%PTURL%' -OutFile '%CACHE%\pt.zip' -UseBasicParsing; Expand-Archive -Force '%CACHE%\pt.zip' '%CACHE%'; Remove-Item '%CACHE%\pt.zip' -Force } catch { Write-Host $_; exit 1 }"
  if exist "%CACHE%\platform-tools\adb.exe" set "ADB=%CACHE%\platform-tools\adb.exe"
)

if not defined ADB (
  echo  [x] Could not find or download adb.
  echo      Install "Android SDK Platform-Tools" from
  echo        https://developer.android.com/tools/releases/platform-tools
  echo      then run this again.
  goto :end
)

if not exist "%ZIP%" (
  echo  [x] GSI zip not found at:
  echo        %ZIP%
  echo      Finish the wizard's "Build Android 15 GSI" step first ^(it copies
  echo      the zip to your Downloads folder^), then run this again.
  goto :end
)

echo  Before continuing, on the PlayStation Portal:
echo    1. UNPLUG USB, then reboot holding VOLUME UP to enter Android recovery.
echo    2. Plug the Portal into this PC with USB.
echo    3. Use Vol Up/Down to highlight "Apply update from ADB" and press Power.
echo(
echo  Then come back here.
echo(
pause

echo(
echo  [*] Waiting for the Portal in sideload mode...
"%ADB%" kill-server >nul 2>&1
"%ADB%" start-server >nul 2>&1
"%ADB%" wait-for-sideload
if errorlevel 1 (
  echo  [!] Did not detect a device in sideload mode.
  echo      Re-check the USB cable and that the Portal shows "Apply update from ADB".
  goto :end
)

echo  [*] Sideloading the GSI ^(this takes a few minutes; do NOT unplug^)...
"%ADB%" sideload "%ZIP%"
if errorlevel 1 (
  echo(
  echo  [!] Sideload reported an error. Read the lines above.
  echo      A "Total xfer" near 1.00x usually still means success.
) else (
  echo(
  echo  [+] Sideload finished. On the Portal, choose Reboot. Enjoy Android!
)

:end
echo(
pause
endlocal
