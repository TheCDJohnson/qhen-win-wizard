<#
  bootstrap.ps1 - Windows side of the Q-HEN WSL2 wizard.

  Responsibilities (Windows-native, run elevated):
    1. Verify the Windows build can run WSL2.
    2. Install / enable WSL2 + an Ubuntu distro if missing.
    3. Prefer WSL "mirrored" networking so the Portal on your Wi-Fi can reach
       the proxy that runs inside WSL (NAT mode hides it behind Windows).
    4. Copy this toolkit into the Linux home and run provision.sh, then wizard.py.

  This script is intentionally conservative: anything that could need a reboot
  stops and tells you, rather than forcing one.
#>

$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoDir   = Split-Path -Parent $ScriptDir
$Distro    = 'Ubuntu'

function Say  ($m) { Write-Host "[*] $m" -ForegroundColor Cyan }
function Ok   ($m) { Write-Host "[+] $m" -ForegroundColor Green }
function Warn ($m) { Write-Host "[!] $m" -ForegroundColor Yellow }
function Die  ($m) { Write-Host "[x] $m" -ForegroundColor Red; exit 1 }

# --- 1. Windows version check ------------------------------------------------
$build = [int](Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').CurrentBuildNumber
Say "Windows build $build detected."
if ($build -lt 19041) {
    Die "WSL2 needs Windows 10 build 19041+ or Windows 11. Please update Windows first."
}
$mirroredSupported = ($build -ge 22621)   # mirrored networking: Win 11 22H2+

# --- 2. Is WSL present? ------------------------------------------------------
$wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
if (-not $wsl) {
    Say "Installing WSL2 + $Distro (this may take a while)..."
    wsl.exe --install -d $Distro
    Warn "WSL was just installed. Windows usually needs a REBOOT to finish."
    Warn "Reboot, then double-click Install-QHEN.cmd again to continue."
    exit 0
}

# Update the WSL engine first. Many "Wsl/Service/E_UNEXPECTED / couldn't find
# any users in NSS database" first-run crashes are a stale WSL engine.
Say "Updating the WSL engine (fixes most first-run crashes)..."
try { wsl.exe --update | Out-Host } catch { Warn "wsl --update failed, continuing: $_" }

Say "Ensuring WSL default version is 2..."
wsl.exe --set-default-version 2 | Out-Null

# --- 2b. Undo leftover "mirrored" networking --------------------------------
# Early builds of this tool set networkingMode=mirrored in .wslconfig. Mirrored
# mode breaks the proxy: the Portal cannot reach WSL's port 8080 via the PC's
# LAN IP, and the port-forward can't be used. This wizard needs NAT mode, so
# strip any mirrored setting we (or anyone) left behind and restart WSL.
$wslCfg = Join-Path $env:USERPROFILE '.wslconfig'
if (Test-Path $wslCfg) {
    $cfg = Get-Content $wslCfg -Raw
    if ($cfg -match '(?im)^\s*networkingMode\s*=\s*mirrored\s*$') {
        Say "Found leftover 'mirrored' WSL networking; switching back to NAT..."
        Copy-Item $wslCfg "$wslCfg.qhen-backup" -Force -ErrorAction SilentlyContinue
        $new = ($cfg -split "`r?`n" |
            Where-Object { $_ -notmatch '(?i)^\s*networkingMode\s*=\s*mirrored\s*$' -and
                           $_ -notmatch '(?i)^\s*hostAddressLoopback\s*=' }) -join "`r`n"
        Set-Content $wslCfg -Value $new -Encoding ASCII
        wsl.exe --shutdown | Out-Null
        Start-Sleep -Seconds 3
        Ok "Mirrored networking removed (backup: $wslCfg.qhen-backup). WSL will use NAT."
    }
}

# --- 3. Ensure the Ubuntu distro exists and actually runs --------------------
# --list output is UTF-16 with NULs; strip them before matching.
$installed = ((wsl.exe --list --quiet) -replace "`0","") -join "`n"
$alreadyRegistered = ($installed -match [regex]::Escape($Distro))

if (-not $alreadyRegistered) {
    # --no-launch skips the fragile interactive first-run user setup (the part
    # that was crashing); we provision as root instead, so no UNIX user needed.
    Say "Installing $Distro (no interactive first-run)..."
    wsl.exe --install -d $Distro --no-launch
}

Say "Verifying $Distro starts..."
$probe = (& wsl.exe -d $Distro -u root -- echo READY 2>&1) -join "`n"
if ($probe -notmatch 'READY') {
    Warn "$Distro did not start cleanly. WSL said:"
    Write-Host $probe -ForegroundColor DarkGray
    Warn ""
    Warn "Recovery (run in an elevated PowerShell, in order):"
    Warn "    wsl --update"
    Warn "    wsl --shutdown"
    Warn "    (reboot Windows)"
    if ($alreadyRegistered) {
        Warn "    wsl --unregister $Distro     # clears the broken install"
    }
    Warn "    then double-click Install-QHEN.cmd again."
    Die "Cannot continue until $Distro starts."
}
Ok "$Distro is available and running (as root)."

# --- 4. Networking: auto port-forward Windows:8080 -> WSL:8080 ----------------
# This replaces the fragile "mirrored networking + manual restart" dance. It
# works on every Windows version: the Portal connects to the PC's LAN IP:8080,
# Windows forwards that into the WSL VM where qhen_serve listens. No user steps.
$ProxyPort = 8080

# The PC's LAN IP = the IPv4 of the adapter that has a default gateway
# (works whether that adapter is Ethernet/hardwired or Wi-Fi).
$winLanIp = (Get-NetIPConfiguration |
    Where-Object { $_.IPv4DefaultGateway -and $_.IPv4Address } |
    Select-Object -First 1 -ExpandProperty IPv4Address |
    Select-Object -First 1 -ExpandProperty IPAddress)

# The WSL VM's current IP (stable for this running session).
$wslIp = ((wsl.exe -d $Distro -u root -- hostname -I) -split '\s+')[0]

if ($winLanIp -and $wslIp -and ($winLanIp -eq $wslIp)) {
    # MIRRORED networking: Windows and WSL share the same IP/network namespace.
    # A port-forward is NOT needed (the Portal reaches WSL directly at this IP),
    # and worse, a listenport=8080 portproxy would OCCUPY 8080 in that shared
    # namespace and block the proxy from binding. So remove any stale rule.
    Say "Detected mirrored WSL networking (shared IP ${wslIp}); no port-forward needed."
    netsh interface portproxy delete v4tov4 listenport=$ProxyPort listenaddress=0.0.0.0 2>$null | Out-Null
    if (-not (Get-NetFirewallRule -DisplayName 'Q-HEN proxy 8080' -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName 'Q-HEN proxy 8080' -Direction Inbound `
            -LocalPort $ProxyPort -Protocol TCP -Action Allow | Out-Null
    }
    Ok "Portal proxy address = ${wslIp}:$ProxyPort (direct to WSL)."
} elseif ($winLanIp -and $wslIp) {
    # NAT networking: forward Windows:8080 into the WSL VM.
    Say "Setting up proxy port-forward: ${winLanIp}:$ProxyPort -> WSL ${wslIp}:$ProxyPort"
    # Clear any stale rule, then add a fresh one.
    netsh interface portproxy delete v4tov4 listenport=$ProxyPort listenaddress=0.0.0.0 2>$null | Out-Null
    netsh interface portproxy add v4tov4 listenport=$ProxyPort listenaddress=0.0.0.0 `
        connectport=$ProxyPort connectaddress=$wslIp | Out-Null
    if (-not (Get-NetFirewallRule -DisplayName 'Q-HEN proxy 8080' -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName 'Q-HEN proxy 8080' -Direction Inbound `
            -LocalPort $ProxyPort -Protocol TCP -Action Allow | Out-Null
    }
    Ok "Port-forward + firewall rule in place. Portal proxy address = ${winLanIp}:$ProxyPort"
} else {
    Warn "Could not auto-detect LAN/WSL IPs (win='$winLanIp' wsl='$wslIp')."
    Warn "The wizard will fall back to asking you for the PC's IP (run ipconfig)."
}

# --- 5. Copy toolkit into Linux and hand off ---------------------------------
# Translate this Windows folder to a /mnt/... path WSL can read, then copy it
# into the Linux home so the tools live on the fast Linux filesystem.
$wslRepo = (wsl.exe -d $Distro -u root wslpath -a ("$RepoDir" -replace '\\','/')).Trim()
Say "Toolkit (Windows): $RepoDir"
Say "Toolkit (WSL):     $wslRepo"

Ok "Provisioning $Distro (as root) - first run installs the toolchain + build..."
Write-Host ""

# The Windows Downloads folder as a WSL path, so Stage 8 can copy the finished
# GSI there for the Windows-side USB sideload.
$winDownloads    = Join-Path $env:USERPROFILE 'Downloads'
$winDownloadsWsl = (wsl.exe -d $Distro -u root wslpath -a ($winDownloads -replace '\\','/')).Trim()

# Step A: copy toolkit in, record host info, and run provision.sh (BLOCKING,
# so its progress shows in this window). Runs as root to dodge the first-run
# user setup. provision.sh is idempotent.
wsl.exe -d $Distro -u root -- bash -lic "set -e; \
    mkdir -p ~/qhen-win-wizard ~/.qhen-wizard; \
    printf 'WIN_LAN_IP=%s\n' '$winLanIp' > ~/.qhen-wizard/host.env; \
    printf 'WIN_DOWNLOADS_WSL=%s\n' '$winDownloadsWsl' >> ~/.qhen-wizard/host.env; \
    cp -r '$wslRepo/.' ~/qhen-win-wizard/; \
    chmod +x ~/qhen-win-wizard/scripts/*.sh; \
    bash ~/qhen-win-wizard/scripts/provision.sh"
$provisionRc = $LASTEXITCODE   # saved now: the log copy below resets $LASTEXITCODE
if ($provisionRc -ne 0) {
    # Copy the full build log to Windows Downloads so the user can find/share it
    # without digging through WSL. provision.sh always writes this log.
    $logName = 'qhen-provision.log'
    $winLogPath = Join-Path $winDownloads $logName
    Remove-Item $winLogPath -ErrorAction SilentlyContinue
    wsl.exe -d $Distro -u root -- bash -lic "cp -f ~/.qhen-wizard/provision.log '$winDownloadsWsl/$logName' 2>/dev/null" | Out-Null
    Warn "The real reason is near the END of the build log, not this line."
    if (Test-Path $winLogPath) {
        Warn "Full log copied to your Downloads folder: $winLogPath"
        Warn "Open it, scroll to the bottom, and that's the actual error."
    } else {
        Warn "Full log (in WSL): ~/.qhen-wizard/provision.log"
        Warn "  or from Windows: \\wsl`$\$Distro\root\.qhen-wizard\provision.log"
    }
    Die "Provisioning failed (exit $provisionRc). See the log file named above."
}

# Step B: launch the XMB GUI server in its OWN visible WSL window (so it stays
# alive and you can see its log), then open the browser at it.
$GuiPort = 8099
# Always reach the server at localhost: this works in BOTH WSL networking modes
# (NAT via localhost forwarding, and mirrored where WSL shares the host IP).
$GuiHost = '127.0.0.1'
$GuiUrl  = "http://localhost:$GuiPort"

Say "Starting the Q-HEN installer GUI server in its own window..."
# Clear any stale server, then run python3 DIRECTLY with an absolute path - the
# exact invocation that works by hand. No bash/-lic wrapper (that nesting lost
# the path and opened a bare Python prompt) and no '~' (not expanded as an arg).
$SrvPath = '/root/qhen-win-wizard/scripts/gui_server.py'
wsl.exe -d $Distro -u root -- pkill -f gui_server.py 2>$null | Out-Null
Start-Process wsl.exe -ArgumentList @(
    '-d', $Distro, '-u', 'root', '--',
    'python3', $SrvPath
)

# Bounded readiness check - each attempt times out in 800 ms so it can never hang.
$ready = $false
for ($i = 0; $i -lt 25; $i++) {
    $c = New-Object Net.Sockets.TcpClient
    try {
        $iar = $c.BeginConnect($GuiHost, $GuiPort, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(800)) { $c.EndConnect($iar); $ready = $true }
    } catch {}
    $c.Close()
    if ($ready) { break }
    Start-Sleep -Milliseconds 400
}

if ($ready) { Ok "GUI is up. Opening $GuiUrl" }
else { Warn "GUI not detected yet; opening $GuiUrl anyway (refresh if blank)." }

# Prefer a frameless Edge "app" window; fall back to the default browser.
try { Start-Process 'msedge.exe' "--app=$GuiUrl" -ErrorAction Stop }
catch { Start-Process $GuiUrl }

Write-Host ""
Ok "The installer opened in your browser. A separate 'GUI server' window is now"
Ok "running the engine - keep THAT window open until you finish."
Write-Host ""
Write-Host "If the page is blank, open this URL manually: $GuiUrl"
