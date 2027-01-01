#!/usr/bin/env python3
"""
Q-HEN guided wizard (runs inside WSL).

This does NOT blindly automate the whole jailbreak. The Portal has no EDL
firehose and no fastboot recovery, so a single wrong step is a permanent brick.
The wizard therefore:

  * runs the safe, mechanical commands for you (clone, stage, serve, build), and
  * STOPS at every on-device / brick-risk checkpoint, shows the exact action,
    and makes you confirm the required signal before it will continue.

It encodes the upstream flow from https://github.com/TheOfficialFloW/Q-HEN
verbatim. If upstream changes, update the commands here to match.
"""

import atexit
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

STATE = Path.home() / ".qhen-wizard"
PATHS = {}
if (STATE / "paths.env").exists():
    for line in (STATE / "paths.env").read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            PATHS[k] = v

QHEN_SRC = Path(PATHS.get("QHEN_SRC", str(Path.home() / "q-hen-src")))
EXPLOIT_SRC = Path(PATHS.get("EXPLOIT_SRC", str(Path.home() / "psportal-6.0.0-root")))


def qhen_bin(*rel):
    """First existing candidate across build-output layouts (see engine.py)."""
    cands = [QHEN_SRC / r for r in rel]
    for c in cands:
        if c.exists():
            return c
    return cands[0]


SERVE = qhen_bin("build/host/qhen_serve", "host/qhen_serve/qhen_serve")
OTA = qhen_bin("build/host/qhen_ota_build", "host/qhen_ota_build/qhen_ota_build")
WWW = EXPLOIT_SRC / "build/www_fw73"
SERVE_LOG = STATE / "serve.log"
HOST_ENV = STATE / "host.env"          # written by bootstrap.ps1 (WIN_LAN_IP=...)
_PROXY_PROC = None                      # the running qhen_serve, if we started it

C = {"r": "\033[31m", "g": "\033[32m", "y": "\033[33m", "c": "\033[36m",
     "b": "\033[1m", "x": "\033[0m"}


def p(msg, col="c"):
    print(f"{C[col]}{msg}{C['x']}")


def rule():
    print("\033[90m" + "-" * 72 + "\033[0m")


def pause(msg="Press Enter to continue..."):
    input(f"\n{C['b']}{msg}{C['x']} ")


def confirm(question):
    return input(f"{C['y']}{question} [y/N] {C['x']}").strip().lower().startswith("y")


def require_signal(signal):
    """Make the user type the exact signal string they must have seen first."""
    p(f"\nYou MUST have seen this in the qhen_serve log before continuing:", "y")
    p(f"    {signal}", "b")
    while True:
        got = input(f'{C["y"]}Type the word CONFIRM once you have seen it (or ABORT): {C["x"]}').strip()
        if got == "CONFIRM":
            return True
        if got == "ABORT":
            p("Aborted by user. Nothing was changed on this step.", "r")
            return False


def run(cmd, cwd=None, check=True):
    """Run a command, streaming output. cmd is a list."""
    p(f"\n$ {' '.join(shlex.quote(c) for c in cmd)}", "g")
    try:
        subprocess.run(cmd, cwd=cwd, check=check)
        return True
    except subprocess.CalledProcessError as e:
        p(f"Command failed (exit {e.returncode}).", "r")
        return False
    except FileNotFoundError:
        p(f"Command not found: {cmd[0]}", "r")
        return False


def adb_state(ip):
    """adb state for ip:5555 ('device'/'offline'/'unauthorized') or None.
    `adb connect` can exit 0 even on 'Connection refused', so check devices."""
    try:
        out = subprocess.run(["adb", "devices"], capture_output=True,
                             text=True, timeout=15).stdout
    except Exception:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith(f"{ip}:5555"):
            parts = line.split()
            return parts[1] if len(parts) > 1 else None
    return None


def adb_wait_ready(ip, attempts=6, delay=3):
    """Connect and confirm the Portal is really present before continuing."""
    for i in range(attempts):
        run(["adb", "connect", f"{ip}:5555"], check=False)
        st = adb_state(ip)
        if st == "device":
            run(["adb", "devices"], check=False)
            return True
        if st in ("offline", "unauthorized"):
            p(f"Portal shows as '{st}'; reconnecting ({i + 1}/{attempts})...", "y")
            run(["adb", "disconnect", f"{ip}:5555"], check=False)
        else:
            p(f"No response from the Portal at {ip}:5555 yet "
              f"({i + 1}/{attempts})...", "y")
        time.sleep(delay)
    return False


def show_manual(lines):
    """Print commands/actions the user should run/do themselves in another window."""
    rule()
    p("DO THIS YOURSELF (copy/paste or follow on the Portal):", "b")
    for ln in lines:
        print(f"    {ln}")
    rule()


# ---------------------------------------------------------------------------
# Proxy management: the wizard runs qhen_serve itself so the user never has to
# open a second window or copy commands.
# ---------------------------------------------------------------------------

def read_win_lan_ip():
    """The PC's LAN IP (written by the elevated bootstrap) the Portal points at."""
    if HOST_ENV.exists():
        for line in HOST_ENV.read_text().splitlines():
            if line.startswith("WIN_LAN_IP="):
                return line.split("=", 1)[1].strip()
    return None


def start_proxy():
    """Launch qhen_serve --proxy in the background, logging to SERVE_LOG."""
    global _PROXY_PROC
    if _PROXY_PROC and _PROXY_PROC.poll() is None:
        return True
    STATE.mkdir(parents=True, exist_ok=True)
    logf = open(SERVE_LOG, "w")
    p(f"Starting the proxy (qhen_serve) in the background...", "c")
    p(f"  log: {SERVE_LOG}", "c")
    try:
        _PROXY_PROC = subprocess.Popen(
            [str(SERVE), "--proxy", "--web-dir", str(WWW)],
            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        p(f"Could not find {SERVE}. Re-run provision.sh.", "r")
        return False
    # Give it a moment and make sure it didn't immediately die.
    time.sleep(2)
    if _PROXY_PROC.poll() is not None:
        p("The proxy exited immediately. Log says:", "r")
        print(SERVE_LOG.read_text())
        return False
    return True


def stop_proxy():
    global _PROXY_PROC
    if _PROXY_PROC and _PROXY_PROC.poll() is None:
        try:
            _PROXY_PROC.terminate()
            _PROXY_PROC.wait(timeout=5)
        except Exception:
            try:
                _PROXY_PROC.kill()
            except Exception:
                pass
    _PROXY_PROC = None


atexit.register(stop_proxy)


def wait_for_log(pattern, timeout, what):
    """Watch SERVE_LOG for `pattern`. Returns True if seen within timeout.
    The user can press Enter to stop waiting and fall back to manual confirm."""
    import select
    rx = re.compile(re.escape(pattern))
    p(f"\nWatching the proxy log for: {pattern}", "c")
    p(f"(This happens when you {what}. Press Enter to skip waiting.)", "c")
    deadline = time.time() + timeout
    pos = 0
    while time.time() < deadline:
        if SERVE_LOG.exists():
            data = SERVE_LOG.read_text()[pos:]
            pos += len(data)
            for line in data.splitlines():
                if rx.search(line):
                    p(f"[+] Detected: {line.strip()}", "g")
                    return True
        # non-blocking check for Enter to bail out to manual
        r, _, _ = select.select([sys.stdin], [], [], 1.0)
        if r:
            sys.stdin.readline()
            p("Stopped waiting (you can confirm manually instead).", "y")
            return False
    p(f"Timed out after {timeout}s without seeing the signal.", "y")
    return False


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------

def preflight():
    p("\n== Stage 0: Preflight & safety ==", "b")
    print(
        "This wizard installs Android 15 on an ORIGINAL PlayStation Portal\n"
        "(CFI-Y1000 / Y1001 / Y1016). It will WIPE the device.\n"
    )
    p("NOT supported: 128 GB models CFI-Y2100 / Y2105 / CFIJ-18100.", "y")
    p("Requires firmware 7.3.0 (Oct 8 2026) or EARLIER. 7.3.2+/8.0.0+ are patched.", "y")
    p("NEVER connect the Portal to unproxied Wi-Fi during this process — it may\n"
      "auto-update to an unsupported firmware and you lose the exploit.", "r")

    if not confirm("\nIs your Portal an original model on firmware <= 7.3.0, and are you OK wiping it?"):
        p("Stop here. This wizard cannot help with newer models/firmware.", "r")
        sys.exit(1)

    missing = []
    if not SERVE.exists():
        missing.append(f"qhen_serve  ({SERVE})")
    if not OTA.exists():
        missing.append(f"qhen_ota_build  ({OTA})")
    if subprocess.run(["bash", "-lc", "command -v adb"], capture_output=True).returncode != 0:
        missing.append("adb")
    if missing:
        p("\nThese required tools are missing — re-run provision.sh:", "r")
        for m in missing:
            print(f"    - {m}")
        sys.exit(1)
    p("\nPreflight OK.", "g")


def stage_prepare_exploit():
    p("\n== Stage 1: Prepare the exploit assets ==", "b")
    if not EXPLOIT_SRC.exists():
        if not run(["git", "clone",
                    "https://github.com/milh0usec/psportal-6.0.0-root",
                    str(EXPLOIT_SRC)]):
            return False
    else:
        p("Exploit repo already cloned.", "g")

    p("\nStaging build/www_fw73 and injecting your local adbkey.pub...", "c")
    adbkey = Path.home() / ".android/adbkey.pub"
    if not adbkey.exists():
        p("No ~/.android/adbkey.pub yet — generating an adb key.", "y")
        p("This can take up to a minute the first time. It is NOT frozen — "
          "please wait...", "y")
        run(["adb", "start-server"])
        p("adb key ready.", "g")
    stage_py = f'''
import pathlib, sys
sys.path.insert(0, "{EXPLOIT_SRC}/tools")
import build_and_flash as bf
d = bf.stage_fw73_variant(with_apk=False)
key = (pathlib.Path.home() / ".android/adbkey.pub").read_text().strip()
p = d / "root_adb_payload.js"
p.write_text(p.read_text().replace("__ADB_PUB_KEY__", key, 1))
r = d / "root_adb.js"
cmd = ('F=/dev/__properties__/u:object_r:build_prop:s0; '
       'O=$(grep -abom1 ro.debuggable $F); '
       '[ $O ] && printf 1 | dd of=$F bs=1 seek=$(( ${{O%%:*}} - 92 )) conv=notrunc')
r.write_text(r.read_text().replace('"#!/system/bin/sh",', f'"#!/system/bin/sh", "{{cmd}}",', 1))
print("[+] Staged:", d)
'''
    return run(["python3", "-c", stage_py])


def stage_serve_and_connect():
    p("\n== Stage 2: Start the proxy and connect the Portal ==", "b")
    # The wizard starts the proxy for you — no second window, no commands.
    if not start_proxy():
        return False
    p("Proxy is running.", "g")

    ip = read_win_lan_ip()
    if not ip:
        # Fall back to whatever qhen_serve printed in its log.
        if SERVE_LOG.exists():
            m = re.search(r"Configure HTTP proxy on Portal:\s*([0-9.]+):",
                          SERVE_LOG.read_text())
            if m:
                ip = m.group(1)
    rule()
    p("On the PlayStation Portal, do ONLY this:", "b")
    print("   Settings -> Network -> Set Up Internet Connection")
    print("   -> pick your Wi-Fi -> Set Up Manually:")
    print("       IP Address Settings : Automatic")
    print("       DNS Settings        : Automatic")
    print("       Proxy Server        : Use")
    if ip:
        p(f"       Address             : {ip}", "b")
    else:
        p("       Address             : <your PC's LAN IP>  (see note below)", "y")
    print("       Port                : 8080")
    print("   Save and connect.")
    rule()
    if not ip:
        p("I couldn't auto-detect your PC's LAN IP. On Windows, open a terminal and\n"
          "run `ipconfig`; use the IPv4 Address of your active adapter.", "y")
    p("Your PC being hardwired (Ethernet) into the same router is fine.", "c")
    pause("Press Enter once the Portal says it's connected...")
    return True


def stage_update_600():
    p("\n== Stage 3: Update to 6.0.0 (ONLY if below 6.0.0) ==", "b")
    p("SKIP this stage if your Portal is already on 6.0.0 through 7.3.0.", "y")
    if not confirm("Is your Portal on an OLDER firmware (e.g. factory 5.1.0 / 1.0.0)?"):
        p("Skipping update stage.", "g")
        return True
    show_manual([
        "On the Portal: trigger System Software Update (or proceed through setup).",
        "",
        "If the wizard does NOT confirm 'Fetching info.json' below, press Cancel on",
        "the Portal. NEVER click Download without that confirmation — an unproxied",
        "update can brick/lock the device.",
    ])
    # Auto-watch the proxy log; fall back to manual confirm if not detected.
    seen = wait_for_log("Fetching info.json", 180,
                        "start the System Software Update on the Portal")
    if not seen:
        p("I did not auto-detect the signal. Only continue if you are CERTAIN you", "y")
        p("saw the proxy intercept the update check.", "y")
        if not require_signal("[*] Fetching info.json: https://dwc.dl.playstation.net/dwc/prod/..."):
            return False
    p("Good. Let the 6.0.0 update install and reboot, staying on the proxy.", "g")
    pause("Press Enter once it is on 6.0.0 and back online through the proxy...")
    return True


def stage_root():
    p("\n== Stage 4: Root ==", "b")
    show_manual([
        "Open the Portal's embedded browser:",
        "  Initial setup: System Software Update -> View Details.",
        "  Already set up: Settings -> Legal Notices -> Other Documents -> any link.",
        "",
        "Tap JAILBREAK. If it fails, reboot the Portal and try again.",
    ])
    seen = wait_for_log("SHELL_OK", 180, "tap Jailbreak in the Portal's browser")
    if not seen:
        if not require_signal("[REPORT] raw.verdict: SHELL_OK"):
            return False

    ip = input(f'{C["y"]}Enter the Portal IP (10.42.0.x in AP mode, or its LAN IP): {C["x"]}').strip()
    if not ip:
        p("No IP entered.", "r")
        return False
    run(["adb", "connect", f"{ip}:5555"], check=False)
    run(["adb", "root"], check=False)
    time.sleep(3)
    if not adb_wait_ready(ip):
        p(f"Could not reach the Portal at {ip}:5555 over the network.", "r")
        p("Make sure it is awake, on the same Wi-Fi, still on the proxy, and "
          "that you saw SHELL_OK. Check its IP in Settings -> Device "
          "Information, then run this step again.", "r")
        return False
    PATHS["PORTAL_IP"] = ip
    (STATE / "paths.env").write_text(
        "\n".join(f"{k}={v}" for k, v in PATHS.items()) + "\n")
    return True


def stage_decrypt_fw():
    p("\n== Stage 5: Decrypt 8.0.0 firmware ==", "b")
    dec = qhen_bin("build/android/qhen_pup_decrypt",
                   "android/qhen_pup_decrypt/qhen_pup_decrypt")
    if not dec.exists():
        p(f"Missing device binary: {dec} (re-run provision.sh build).", "r")
        return False
    ip = PATHS.get("PORTAL_IP")
    if ip and not adb_wait_ready(ip, attempts=4):
        p(f"Lost the connection to the Portal at {ip}:5555.", "r")
        p("Wake it, keep it on the same Wi-Fi and on the proxy, then re-run "
          "the Root step.", "r")
        return False
    url = ("http://dwc.dl.playstation.net/dwc/prod/M1zrjgm2VFNiAdesQ9RJWXY5ILZkhE0o/"
           "package/2026_1116/"
           "3443b923502bd29b5ab564c8e9b5e6772120933fd413b3c9bf1e599e8fce03bd/"
           "PS_Portal_remote_player_8.0.0.pup")
    steps = [
        ["adb", "push", str(dec), "/data/local/tmp/"],
        ["adb", "shell", "chmod", "755", "/data/local/tmp/qhen_pup_decrypt"],
        ["adb", "shell",
         f"/data/local/tmp/qhen_pup_decrypt -i {url} "
         f"-o /data/ota_package/PS_Portal_remote_player_8.0.0.zip"],
        ["adb", "pull", "/data/ota_package/PS_Portal_remote_player_8.0.0.zip", "."],
        ["adb", "shell", "rm", "-f", "/data/ota_package/PS_Portal_remote_player_8.0.0.zip"],
    ]
    for s in steps:
        if not run(s, cwd=str(Path.home())):
            return False
    return True


def stage_unlock():
    p("\n== Stage 6: Unlock the bootloader ==", "b")
    unlock = qhen_bin("build/android/qhen_unlock",
                      "android/qhen_unlock/qhen_unlock")
    if not unlock.exists():
        p(f"Missing device binary: {unlock} (re-run provision.sh build).", "r")
        return False
    p("This WIPES all data. The device reboots THREE times automatically.", "r")
    p("DO NOT power off the Portal until it is fully back up.", "r")
    p("After this, the Portal always shows 'loaded a different operating system'\n"
      "at boot. That is expected.", "y")
    if not confirm("Proceed with the irreversible bootloader unlock?"):
        return False
    steps = [
        ["adb", "push", str(unlock), "/data/local/tmp/"],
        ["adb", "shell", "chmod", "755", "/data/local/tmp/qhen_unlock"],
        ["adb", "shell", "/data/local/tmp/qhen_unlock", "--install"],
    ]
    for s in steps:
        if not run(s):
            return False
    pause("Wait for all 3 reboots to finish, then press Enter...")
    return True


def stage_build_gsi():
    p("\n== Stage 7: Build the Q-HEN Android 15 GSI ==", "b")
    inzip = Path.home() / "PS_Portal_remote_player_8.0.0.zip"
    outzip = Path.home() / "PS_Portal_remote_player_8.0.0_gsi.zip"
    if not inzip.exists():
        p(f"Missing {inzip} — did Stage 5 pull it?", "r")
        return False
    cmd = [str(OTA), "--gsi", "-i", str(inzip), "-o", str(outzip)]
    if confirm("Keep existing user data (updating an existing Q-HEN install)? "
               "Answer N for a fresh install."):
        cmd.append("--no-wipe")
    if not run(cmd, cwd=str(Path.home())):
        return False
    p(f"Built: {outzip}", "g")
    return True


def stage_sideload():
    p("\n== Stage 8: Install the GSI (USB sideload in recovery) ==", "b")
    outzip = Path.home() / "PS_Portal_remote_player_8.0.0_gsi.zip"
    show_manual([
        "1. UNPLUG USB. Reboot the Portal holding VOLUME UP -> Android recovery.",
        "2. Connect the Portal to the PC over USB.",
        "3. Use Vol Up / Vol Down to highlight 'Apply update from ADB',",
        "   press Power to select.",
    ])
    p("USB note: WSL2 cannot see USB devices by default. Two options:", "y")
    print("   a) Easiest: run the sideload from a WINDOWS terminal using Windows adb:")
    print(f"        adb sideload \"%USERPROFILE%\\...\\{outzip.name}\"")
    print("      (copy the .zip to Windows first — it is at, in WSL:)")
    print(f"        {outzip}")
    print("   b) Or attach USB into WSL with usbipd-win, then run here:")
    print(f"        adb sideload {outzip}")
    if confirm("\nRun `adb sideload` from here now (option b, USB already attached to WSL)?"):
        run(["adb", "sideload", str(outzip)], cwd=str(Path.home()))
    else:
        p("Fine — run it from Windows (option a) when ready.", "g")
    p("\nWhen it finishes, reboot. Enjoy Android on your Portal!", "g")
    return True


STAGES = [
    ("Prepare exploit assets", stage_prepare_exploit),
    ("Start proxy & connect Portal", stage_serve_and_connect),
    ("Update to 6.0.0", stage_update_600),
    ("Root", stage_root),
    ("Decrypt 8.0.0 firmware", stage_decrypt_fw),
    ("Unlock bootloader", stage_unlock),
    ("Build Android 15 GSI", stage_build_gsi),
    ("Install GSI (sideload)", stage_sideload),
]


def main():
    os.chdir(str(Path.home()))
    p("\n" + "=" * 60, "b")
    p("           Q-HEN for Windows — guided wizard", "b")
    p("=" * 60, "b")
    p("Open a second WSL window now; you'll run the proxy there.\n", "c")
    preflight()

    print("\nStages:")
    for i, (name, _) in enumerate(STAGES, 1):
        print(f"  {i}. {name}")
    start = input(f'\n{C["y"]}Start at stage number [1]: {C["x"]}').strip() or "1"
    try:
        idx = int(start) - 1
    except ValueError:
        idx = 0

    for name, fn in STAGES[idx:]:
        rule()
        if not fn():
            p(f"\nStopped at: {name}. Fix the issue and re-run, choosing this stage.", "r")
            sys.exit(1)
        if fn is not stage_sideload:
            pause(f"Stage '{name}' done. Press Enter for the next stage...")
    p("\nAll stages complete.", "g")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        p("\nInterrupted. Nothing was forced; re-run to resume at a stage.", "r")
