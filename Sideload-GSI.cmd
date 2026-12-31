@echo off
setlocal
title Q-HEN - Sideload Android 15 GSI

rem Windows-side USB sideload. WSL cannot see USB, but recovery's
rem "Apply update from ADB" is USB-only, so we do this step on Windows
rem with the bundled adb. The GSI zip was copied to your Downloads folder
rem by the wizard's last step.

set "ADB=%~dp0winadb\adb.exe"
set "ZIP=%USERPROFILE%\Downloads\PS_Portal_remote_player_8.0.0_gsi.zip"

echo(
echo  ================= Q-HEN GSI sideload =================
echo(

if not exist "%ADB%" (
  echo  [x] Bundled adb not found next to this file ^(winadb\adb.exe^).
  echo      Make sure you extracted the whole installer folder.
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
