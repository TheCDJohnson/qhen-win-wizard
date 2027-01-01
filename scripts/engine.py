#!/usr/bin/env python3
"""
Q-HEN wizard ENGINE (shared by the GUI and the CLI).

All step logic lives here exactly once. A front-end supplies a WizardIO
implementation (GuiIO for the XMB web UI, CliIO for the terminal); the engine
never calls print()/input() directly, so the two front-ends stay in lock-step.

Commands mirror https://github.com/TheOfficialFloW/Q-HEN verbatim.
The engine still STOPS at every brick-risk checkpoint (preflight, firmware,
unlock) and asks the front-end to confirm before continuing.
"""

import atexit
import re
import shlex
import subprocess
import time
from pathlib import Path

# --- Resolved paths (written by provision.sh into ~/.qhen-wizard/paths.env) ---
STATE = Path.home() / ".qhen-wizard"
PATHS = {}
if (STATE / "paths.env").exists():
    for _line in (STATE / "paths.env").read_text().splitlines():
        if "=" in _line:
            _k, _v = _line.split("=", 1)
            PATHS[_k] = _v

QHEN_SRC = Path(PATHS.get("QHEN_SRC", str(Path.home() / "q-hen-src")))
EXPLOIT_SRC = Path(PATHS.get("EXPLOIT_SRC", str(Path.home() / "psportal-6.0.0-root")))


def qhen_bin(*rel):
    """Resolve a Q-HEN binary across build-output layouts.

    Newer Q-HEN stages everything under build/ (build/host/<name>,
    build/android/<name>); older trees left binaries beside their source
    (host/<name>/<name>, android/<name>/<name>). Return the first that
    exists, else the first candidate so messages show a sensible path."""
    cands = [QHEN_SRC / r for r in rel]
    for c in cands:
        if c.exists():
            return c
    return cands[0]


SERVE = qhen_bin("build/host/qhen_serve", "host/qhen_serve/qhen_serve")
OTA = qhen_bin("build/host/qhen_ota_build", "host/qhen_ota_build/qhen_ota_build")
WWW = EXPLOIT_SRC / "build/www_fw73"
SERVE_LOG = STATE / "serve.log"
HOST_ENV = STATE / "host.env"

_PROXY_PROC = None


# ---------------------------------------------------------------------------
# I/O abstraction. Front-ends subclass this.
# ---------------------------------------------------------------------------
class WizardIO:
    # ---- output (front-end must implement log) ----
    def log(self, text, level="c"):
        raise NotImplementedError

    def status(self, text):
        self.log(text, "c")

    def stage_begin(self, index, name):
        self.log(f"== Stage {index}: {name} ==", "b")

    def manual(self, title, lines):
        self.log(title, "b")
        for ln in lines:
            self.log("   " + ln, "c")

    def danger(self, lines):
        for ln in lines:
            self.log(ln, "r")

    def show_proxy(self, ip, port):
        self.log(f"Portal proxy address: {ip}:{port}", "b")

    # ---- input (front-end must implement these) ----
    def ask_bool(self, question):
        raise NotImplementedError

    def ask_text(self, prompt, default=""):
        raise NotImplementedError

    def confirm_signal(self, signal):
        """Explicit brick-risk gate: user actively confirms they saw `signal`."""
        raise NotImplementedError

    def wait_continue(self, msg="Continue when ready"):
        raise NotImplementedError

    def should_cancel_wait(self):
        """True if the user asked to stop waiting on a log signal."""
        return False

    def begin_wait(self, what):
        """Front-end hook: a log-signal wait is starting (show a Skip button)."""
        pass

    def end_wait(self):
        pass

    # ---- shared concrete helper: run a command, stream its output ----
    def run(self, cmd, cwd=None):
        self.log("$ " + " ".join(shlex.quote(c) for c in cmd), "g")
        try:
            proc = subprocess.Popen(
                cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, bufsize=1,
            )
        except FileNotFoundError:
            self.log(f"Command not found: {cmd[0]}", "r")
            return False
        # Throttle high-frequency progress lines (e.g. "[*] 17.1 KB", "[ 45%]")
        # so they can't flood the UI, but never hide normal output and always
        # show the final progress value.
        prog = re.compile(r"(\b\d+(?:\.\d+)?\s*[KMGT]i?B\b)|(\b\d{1,3}\s*%)")
        last_emit = 0.0
        pending = None
        for line in proc.stdout:
            s = line.rstrip("\n")
            if prog.search(s):
                now = time.time()
                if now - last_emit < 0.2:
                    pending = s
                    continue
                last_emit = now
                pending = None
                self.log(s)
            else:
                if pending is not None:
                    self.log(pending)
                    pending = None
                self.log(s)
        if pending is not None:
            self.log(pending)
        proc.wait()
        if proc.returncode != 0:
            self.log(f"Command failed (exit {proc.returncode}).", "r")
            return False
        return True


# ---------------------------------------------------------------------------
# Proxy management (shared)
# ---------------------------------------------------------------------------
def read_win_lan_ip():
    if HOST_ENV.exists():
        for line in HOST_ENV.read_text().splitlines():
            if line.startswith("WIN_LAN_IP="):
                return line.split("=", 1)[1].strip() or None
    return None


def _host_env(key):
    if HOST_ENV.exists():
        for line in HOST_ENV.read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip() or None
    return None


def _adb_state(ip):
    """adb's state for ip:5555 ('device'/'offline'/'unauthorized') or None.

    `adb connect` prints 'connected' or 'Connection refused' but often still
    exits 0, so its return code can't be trusted. `adb devices` is the source
    of truth for whether a device is really usable."""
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


def adb_wait_ready(io, ip, attempts=6, delay=3):
    """Connect to the Portal over TCP and confirm a device is actually present.

    Returns True only once `adb devices` reports ip:5555 as 'device'. This is
    what keeps a 'Connection refused' (Portal asleep/rebooted/wrong IP) from
    being mistaken for success and failing confusingly at a later stage."""
    for i in range(attempts):
        io.run(["adb", "connect", f"{ip}:5555"])
        st = _adb_state(ip)
        if st == "device":
            io.run(["adb", "devices"])
            return True
        if st in ("offline", "unauthorized"):
            io.log(f"Portal shows as '{st}'; reconnecting "
                   f"(attempt {i + 1}/{attempts})...", "y")
            io.run(["adb", "disconnect", f"{ip}:5555"])
        else:
            io.log(f"No response from the Portal at {ip}:5555 yet "
                   f"(attempt {i + 1}/{attempts})...", "y")
        time.sleep(delay)
    return False


def read_portal_ip():
    """The proxy logs '[+] Portal connected: <ip>' the first time the Portal
    talks to it. Return the most recent one so Stage 4 can pre-fill the IP."""
    if not SERVE_LOG.exists():
        return None
    ips = re.findall(r"Portal connected:\s*([0-9.]+)", SERVE_LOG.read_text())
    return ips[-1] if ips else None


def _same_subnet(a, b):
    """True if two IPv4 addresses share the first three octets (/24)."""
    try:
        return a.split(".")[:3] == b.split(".")[:3]
    except Exception:
        return False


def _save_paths():
    """Persist PATHS (incl. a captured PORTAL_IP) so later stages/sessions see it."""
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "paths.env").write_text(
        "\n".join(f"{k}={v}" for k, v in PATHS.items()) + "\n")


def _clear_stale_proxy(io):
    """Kill any leftover proxy from a previous run so port 8080 is free.
    Avoids '[Errno 98] address already in use' on a second attempt."""
    killed = False
    for pat in ("mitmdump", "qhen_serve"):
        try:
            r = subprocess.run(["pkill", "-f", pat],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                killed = True
        except Exception:
            pass
    if killed:
        io.log("Cleared a leftover proxy that was still holding port 8080.", "c")
        time.sleep(1.5)  # give the OS a moment to release the socket


def start_proxy(io):
    global _PROXY_PROC
    if _PROXY_PROC and _PROXY_PROC.poll() is None:
        return True
    STATE.mkdir(parents=True, exist_ok=True)
    _clear_stale_proxy(io)
    logf = open(SERVE_LOG, "w")
    io.log("Starting the proxy (qhen_serve) in the background...", "c")
    try:
        _PROXY_PROC = subprocess.Popen(
            [str(SERVE), "--proxy", "--web-dir", str(WWW)],
            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        io.log(f"Could not find {SERVE}. Re-run provision.sh.", "r")
        return False
    time.sleep(2)
    if _PROXY_PROC.poll() is not None:
        log_text = SERVE_LOG.read_text()
        io.log("The proxy exited immediately. Log:", "r")
        io.log(log_text, "r")
        if "address already in use" in log_text or "[Errno 98]" in log_text:
            io.log("Port 8080 is still held by another process. Close it with:", "y")
            io.log("    pkill -f mitmdump ; pkill -f qhen_serve", "y")
            io.log("then resume at this step (Advanced -> resume at a step).", "y")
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


def _classify(line):
    """Pick a colour for a streamed proxy line so danger stands out."""
    low = line.lower()
    if "[!]" in line or "blocked" in low or "error" in low or "reject" in low:
        return "r"
    if ("[+]" in line or "shell_ok" in low or "allowing" in low
            or "connected" in low):
        return "g"
    return "c"


def wait_for_log(io, patterns, timeout, what, stream=True):
    """Stream NEW proxy-log lines to the UI (so the user sees the proxy's own
    decisions with their own eyes) and return the first line that matches any
    of `patterns`, or None on timeout/cancel."""
    if isinstance(patterns, str):
        patterns = [patterns]
    rxs = [re.compile(re.escape(p)) for p in patterns]
    io.log(f"Watching the proxy log (live) for: {', '.join(patterns)}", "c")
    io.log(f"(This happens when you {what}.)", "c")
    io.begin_wait(what)
    try:
        deadline = time.time() + timeout
        pos = 0
        while time.time() < deadline:
            if SERVE_LOG.exists():
                data = SERVE_LOG.read_text()[pos:]
                pos += len(data)
                for line in data.splitlines():
                    s = line.strip()
                    if not s:
                        continue
                    if stream:
                        io.log("proxy: " + s, _classify(s))
                    for rx in rxs:
                        if rx.search(line):
                            return s
            if io.should_cancel_wait():
                io.log("Stopped waiting (you can confirm manually instead).", "y")
                return None
            time.sleep(1.0)
        io.log(f"Timed out after {timeout}s without seeing the signal.", "y")
        return None
    finally:
        io.end_wait()


# ---------------------------------------------------------------------------
# Stages. Each takes an io and returns True on success.
# ---------------------------------------------------------------------------
def preflight(io):
    io.log("This installs Android 15 on an ORIGINAL PlayStation Portal "
           "(CFI-Y1000 / Y1001 / Y1016) and WIPES it.", "c")
    io.danger([
        "NOT supported: 128 GB models CFI-Y2100 / Y2105 / CFIJ-18100.",
        "Requires firmware 7.3.0 (Oct 8 2026) or EARLIER.",
        "NEVER connect the Portal to unproxied Wi-Fi during this process.",
    ])
    if not io.ask_bool("Is your Portal an original model on firmware <= 7.3.0, "
                       "and are you OK wiping it?"):
        io.log("Stopping — this wizard cannot help newer models/firmware.", "r")
        return False

    missing = []
    if not SERVE.exists():
        missing.append(f"qhen_serve ({SERVE})")
    if not OTA.exists():
        missing.append(f"qhen_ota_build ({OTA})")
    if subprocess.run(["bash", "-lc", "command -v adb"],
                      capture_output=True).returncode != 0:
        missing.append("adb")
    if missing:
        io.log("Setup did not finish, so these tools are missing:", "r")
        for m in missing:
            io.log("  - " + m, "r")
        io.log("Close this window and double-click Install-QHEN.cmd again. "
               "It picks up where setup left off.", "y")
        return False
    io.log("Preflight OK.", "g")
    return True


def stage_prepare_exploit(io):
    if not EXPLOIT_SRC.exists():
        if not io.run(["git", "clone",
                       "https://github.com/milh0usec/psportal-6.0.0-root",
                       str(EXPLOIT_SRC)]):
            return False
    else:
        io.log("Exploit repo already cloned.", "g")

    io.log("Staging build/www_fw73 and injecting your adbkey.pub...", "c")
    adbkey = Path.home() / ".android/adbkey.pub"
    if not adbkey.exists():
        io.log("Generating an adb key (can take up to a minute; not frozen)...", "y")
        io.run(["adb", "start-server"])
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
    return io.run(["python3", "-c", stage_py])


def stage_serve_and_connect(io):
    if not start_proxy(io):
        return False
    io.log("Proxy is running.", "g")
    ip = read_win_lan_ip()
    if not ip and SERVE_LOG.exists():
        m = re.search(r"Configure HTTP proxy on Portal:\s*([0-9.]+):",
                      SERVE_LOG.read_text())
        if m:
            ip = m.group(1)
    io.show_proxy(ip or "<your PC's LAN IP>", 8080)
    io.manual("On the PlayStation Portal, do ONLY this:", [
        "Settings -> Network -> Set Up Internet Connection",
        "-> pick your Wi-Fi -> Set Up Manually:",
        "    IP Address Settings : Automatic",
        "    DNS Settings        : Automatic",
        "    Proxy Server        : Use",
        f"    Address             : {ip or '<your PC LAN IP: run ipconfig>'}",
        "    Port                : 8080",
        "Save and connect.",
    ])
    io.wait_continue("Press Continue once the Portal says it's connected")

    # Capture the Portal's own IP NOW, while this screen is reachable. After the
    # jailbreak it's hard to get back to Device Information without a reboot
    # (which would undo the exploit), so we note it here and reuse it in Stage 4.
    subnet = (ip.rsplit(".", 1)[0] + ".x") if ip and ip[0].isdigit() else "192.168.x.x"
    io.manual("IMPORTANT - write down the Portal's IP NOW:", [
        "On the Portal: Settings -> Device Information.",
        f"Find the 'IP Address' value (it looks like {subnet}).",
        "Write it down - you'll need it for the Root step, and it's hard to",
        "reach this screen again later without rebooting the Portal.",
    ])
    portal_ip = (io.ask_text(
        "Enter the Portal's IP address (from Settings -> Device Information)",
        "") or "").strip()
    win_ip = read_win_lan_ip()
    if portal_ip and win_ip and not _same_subnet(portal_ip, win_ip):
        io.log(f"Note: {portal_ip} isn't on your PC's network "
               f"({win_ip.rsplit('.',1)[0]}.x). Double-check it on the Portal.", "y")
    if portal_ip:
        PATHS["PORTAL_IP"] = portal_ip
        _save_paths()
        io.log(f"Saved the Portal's IP ({portal_ip}) for the Root step.", "g")
    else:
        io.log("No IP noted - you'll be asked again at the Root step.", "y")
    return True


def stage_update_600(io):
    io.log("SKIP this if your Portal is already on 6.0.0 through 7.3.0.", "y")
    if not io.ask_bool("Is your Portal on an OLDER firmware (e.g. factory 5.1.0 / 1.0.0)?"):
        io.log("Skipping update stage.", "g")
        return True
    # Safety: the proxy itself refuses to serve any firmware newer than 6.0.0,
    # so the ONLY safe path is to let it intercept the update check. We watch its
    # live log for the interception signal and show its own allow/block decisions.
    if _PROXY_PROC is None or _PROXY_PROC.poll() is not None:
        io.log("The proxy is not running. Go back to Stage 2 first.", "r")
        return False
    io.manual("On the Portal, start System Software Update (or proceed setup).", [
        "Watch the live proxy log below.",
        "SAFE: you see 'Fetching info.json' and then",
        "      '[+] Allowing PUP targeting firmware 6.0.0'.",
        "If you instead see '[!] Blocked PUP' the proxy stopped a TOO-NEW update:",
        "      press Cancel on the Portal. That is the proxy protecting you.",
        "NEVER click Download unless the proxy showed the interception first.",
    ])
    hit = wait_for_log(io, "Fetching info.json", 600,
                       "start the System Software Update on the Portal")
    if not hit:
        io.danger([
            "The wizard did NOT see the proxy intercept the update check.",
            "Do NOT continue unless you can see 'Fetching info.json' in the log",
            "above with your own eyes. If you don't, press Cancel on the Portal.",
        ])
        if not io.confirm_signal("[*] Fetching info.json: https://dwc.dl.playstation.net/..."):
            return False
    else:
        io.log("Interception confirmed. As it downloads you should see "
               "'[+] Allowing PUP targeting firmware 6.0.0' in the log.", "g")
    io.log("Let the 6.0.0 update install and reboot, staying on the proxy.", "g")
    io.wait_continue("Press Continue once it is on 6.0.0 and back on the proxy")
    return True


def stage_root(io):
    io.manual("Open the Portal's embedded browser:", [
        "Initial setup: System Software Update -> View Details.",
        "Already set up: Settings -> Legal Notices -> Other Documents -> any link.",
        "Tap JAILBREAK. If it fails, reboot the Portal and try again.",
    ])
    if not wait_for_log(io, "SHELL_OK", 300, "tap Jailbreak in the Portal's browser"):
        io.danger(["Only continue if you saw '[REPORT] raw.verdict: SHELL_OK' "
                   "in the log above. Otherwise reboot the Portal and retry."])
        if not io.confirm_signal("[REPORT] raw.verdict: SHELL_OK"):
            return False
    # Prefer the IP the user wrote down in Stage 2 (easy to read then, hard now).
    # In --proxy mode the proxy's own "Portal connected" line is the WSL/NAT
    # gateway, not the Portal, so only trust it if it's on the PC's /24.
    win_ip = read_win_lan_ip()
    stored = PATHS.get("PORTAL_IP")
    detected = read_portal_ip()
    default_ip = ""
    if stored and (not win_ip or _same_subnet(stored, win_ip)):
        io.log(f"Using the Portal IP you noted in Stage 2: {stored}", "g")
        default_ip = stored
    elif detected and win_ip and _same_subnet(detected, win_ip):
        io.log(f"Detected the Portal's IP from the proxy: {detected}", "g")
        default_ip = detected
    else:
        if detected:
            io.log(f"(Proxy reported {detected}, but that's the WSL/NAT gateway, "
                   f"not the Portal - ignoring it.)", "y")
        subnet = (win_ip.rsplit(".", 1)[0] + ".x") if win_ip else "192.168.x.x"
        io.manual("Find the Portal's OWN IP address:", [
            "On the Portal: Settings -> Device Information.",
            f"Read the 'IP Address' value there (it looks like {subnet}).",
            "Enter that below - NOT the proxy/PC address.",
        ])
    ip = io.ask_text("Portal IP address (from Settings -> Device Information)",
                     default_ip)
    ip = (ip or "").strip()
    if not ip:
        io.log("No IP entered.", "r")
        return False
    # adb root restarts adbd; connect, elevate, then VERIFY a live device.
    io.run(["adb", "connect", f"{ip}:5555"])
    io.run(["adb", "root"])
    time.sleep(3)
    if not adb_wait_ready(io, ip):
        io.danger([
            f"Could not reach the Portal at {ip}:5555 over the network.",
            "The Portal must be awake, on the same Wi-Fi, still on the proxy,",
            "and you must have seen '[REPORT] raw.verdict: SHELL_OK'.",
            "Check its current IP under Settings -> Device Information, then",
            "resume this step: Advanced -> resume at a step -> Root.",
        ])
        return False
    PATHS["PORTAL_IP"] = ip
    _save_paths()
    return True


def stage_decrypt_fw(io):
    dec = qhen_bin("build/android/qhen_pup_decrypt",
                   "android/qhen_pup_decrypt/qhen_pup_decrypt")
    if not dec.exists():
        io.log(f"Missing device binary: {dec} (re-run provision.sh build).", "r")
        return False
    # Make sure the Portal is still reachable before pushing anything.
    ip = PATHS.get("PORTAL_IP")
    if ip and not adb_wait_ready(io, ip, attempts=4):
        io.danger([
            f"Lost the connection to the Portal at {ip}:5555.",
            "Wake the Portal, keep it on the same Wi-Fi and on the proxy, then",
            "resume from Root: Advanced -> resume at a step -> Root.",
        ])
        return False
    url = ("http://dwc.dl.playstation.net/dwc/prod/M1zrjgm2VFNiAdesQ9RJWXY5ILZkhE0o/"
           "package/2026_1116/"
           "3443b923502bd29b5ab564c8e9b5e6772120933fd413b3c9bf1e599e8fce03bd/"
           "PS_Portal_remote_player_8.0.0.pup")
    steps = [
        ["adb", "push", str(dec), "/data/local/tmp/"],
        ["adb", "shell", "chmod", "755", "/data/local/tmp/qhen_pup_decrypt"],
        ["adb", "shell", "mkdir", "-p", "/data/ota_package"],
        ["adb", "shell",
         f"/data/local/tmp/qhen_pup_decrypt -i {url} "
         f"-o /data/ota_package/PS_Portal_remote_player_8.0.0.zip"],
        ["adb", "pull", "/data/ota_package/PS_Portal_remote_player_8.0.0.zip", "."],
        ["adb", "shell", "rm", "-f", "/data/ota_package/PS_Portal_remote_player_8.0.0.zip"],
    ]
    for s in steps:
        if not io.run(s, cwd=str(Path.home())):
            return False
    # Verify we actually pulled a real firmware zip before anything irreversible.
    out = Path.home() / "PS_Portal_remote_player_8.0.0.zip"
    if not out.exists() or out.stat().st_size < 50 * 1024 * 1024:
        size = out.stat().st_size if out.exists() else 0
        io.log(f"The decrypted firmware zip looks wrong (size {size} bytes).", "r")
        io.log("Do NOT continue to unlock. Re-run this step; the 8.0.0 firmware "
               "must download and pull back fully first.", "r")
        return False
    io.log(f"Firmware zip verified ({out.stat().st_size // (1024*1024)} MB).", "g")
    return True


def stage_unlock(io):
    unlock = qhen_bin("build/android/qhen_unlock",
                      "android/qhen_unlock/qhen_unlock")
    if not unlock.exists():
        io.log(f"Missing device binary: {unlock} (re-run provision.sh build).", "r")
        return False
    # Don't let anyone unlock before the firmware to rebuild the OS is in hand.
    fw = Path.home() / "PS_Portal_remote_player_8.0.0.zip"
    if not fw.exists() or fw.stat().st_size < 50 * 1024 * 1024:
        io.log("The decrypted 8.0.0 firmware zip is missing or too small.", "r")
        io.log("Run Stage 5 (Decrypt firmware) successfully BEFORE unlocking — "
               "you need it to build the GSI afterwards.", "r")
        return False
    io.danger([
        "This WIPES all data. The device reboots THREE times automatically.",
        "DO NOT power off the Portal until it is fully back up.",
        "Afterwards it always shows 'loaded a different operating system'. Normal.",
        "This is IRREVERSIBLE and there is no EDL/fastboot recovery on this device.",
    ])
    if not io.ask_bool("Proceed with the IRREVERSIBLE bootloader unlock?"):
        return False
    typed = io.ask_text("Type UNLOCK (in capitals) to confirm", "")
    if (typed or "").strip() != "UNLOCK":
        io.log("Not confirmed (you did not type UNLOCK). Stopping safely.", "y")
        return False
    steps = [
        ["adb", "push", str(unlock), "/data/local/tmp/"],
        ["adb", "shell", "chmod", "755", "/data/local/tmp/qhen_unlock"],
        ["adb", "shell", "/data/local/tmp/qhen_unlock", "--install"],
    ]
    for s in steps:
        if not io.run(s):
            return False
    io.wait_continue("Wait for all 3 reboots to finish, then Continue")
    return True


def stage_build_gsi(io):
    inzip = Path.home() / "PS_Portal_remote_player_8.0.0.zip"
    outzip = Path.home() / "PS_Portal_remote_player_8.0.0_gsi.zip"
    if not inzip.exists():
        io.log(f"Missing {inzip} — did Stage 5 pull it?", "r")
        return False
    cmd = [str(OTA), "--gsi", "-i", str(inzip), "-o", str(outzip)]
    if io.ask_bool("Keep existing user data (updating an existing Q-HEN install)? "
                   "No = fresh install."):
        cmd.append("--no-wipe")
    if not io.run(cmd, cwd=str(Path.home())):
        return False
    io.log(f"Built: {outzip}", "g")
    return True


def stage_sideload(io):
    outzip = Path.home() / "PS_Portal_remote_player_8.0.0_gsi.zip"
    if not outzip.exists() or outzip.stat().st_size < 50 * 1024 * 1024:
        io.log("The GSI zip is missing or too small. Run Stage 7 (Build GSI) "
               "successfully first.", "r")
        return False

    # WSL2 can't see USB, but recovery's "Apply update from ADB" is USB-only.
    # So copy the GSI to Windows and let the bundled Windows adb do the sideload.
    win_dl = _host_env("WIN_DOWNLOADS_WSL")   # e.g. /mnt/c/Users/<you>/Downloads
    copied_to = None
    if win_dl:
        try:
            dest = Path(win_dl)
            dest.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copy2(outzip, dest / outzip.name)
            copied_to = dest / outzip.name
            io.log(f"Copied the GSI to your Windows Downloads folder.", "g")
        except Exception as e:
            io.log(f"Could not copy to Windows automatically: {e}", "y")

    io.manual("Enter recovery, then sideload from Windows:", [
        "1. UNPLUG USB. Reboot the Portal holding VOLUME UP -> Android recovery.",
        "2. Plug the Portal into the PC over USB.",
        "3. On the Portal: Vol Up/Down to 'Apply update from ADB', Power to select.",
        "4. On WINDOWS, double-click 'Sideload-GSI.cmd' in the installer folder.",
        "   (It uses a bundled adb and the copied GSI zip - USB works on Windows.)",
    ])
    if copied_to:
        io.log(f"GSI is ready at (Windows) Downloads\\{outzip.name}", "c")
    else:
        io.log(f"GSI zip (in WSL): {outzip}", "c")
        io.log("Copy it to Windows yourself, then use Sideload-GSI.cmd.", "y")

    # Advanced fallback: if the user set up usbipd, WSL adb can do it directly.
    if io.ask_bool("Advanced: is the Portal's USB already attached to WSL "
                   "(usbipd)? Sideload from here now?"):
        io.run(["adb", "sideload", str(outzip)], cwd=str(Path.home()))
    else:
        io.log("Use Sideload-GSI.cmd on Windows when you're in recovery.", "g")
    io.log("When it finishes, reboot. Enjoy Android on your Portal!", "g")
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


def run_all(io, start_index=0):
    """Drive preflight + stages start_index..end. Returns True if all passed."""
    io.stage_begin(0, "Preflight & safety")
    if not preflight(io):
        return False
    for i, (name, fn) in enumerate(STAGES):
        if i < start_index:
            continue
        io.stage_begin(i + 1, name)
        if not fn(io):
            io.log(f"Stopped at stage {i + 1}: {name}.", "r")
            return False
    io.log("All stages complete.", "g")
    return True
