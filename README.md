# Q-HEN for Windows (WSL2 guided wizard)

A Windows-friendly front end for [TheOfficialFloW/Q-HEN](https://github.com/TheOfficialFloW/Q-HEN),
which installs Android 15 on an original PlayStation Portal.

You double-click one file on Windows. Under the hood it sets up **WSL2** (the
built-in Windows Linux layer) and runs a **guided, step-by-step wizard** that
walks you through the whole process and **stops at every step that could brick
your device** until you confirm you've seen the right signal.

> [!WARNING]
> **This is a wrapper, not magic.** The PlayStation Portal has **no EDL firehose
> and no fastboot recovery** — one wrong step can **permanently brick it**. This
> wizard deliberately does *not* auto-run the dangerous steps for you; it pauses
> and makes you confirm. Read every prompt. Use at your own risk.

## Screenshots

| | |
| :---: | :---: |
| ![Welcome](screenshots/01-welcome.png) | ![Connect the Portal](screenshots/02-connect.png) |
| *Guided start with safety warnings* | *Every step shows exactly what to do* |
| ![In progress](screenshots/03-progress.png) | ![Finished](screenshots/04-finished.png) |
| *Live log with the proxy's own signals* | *Done — Android 15 installed* |

## Why WSL2 and not a pure `.exe`?

Q-HEN's core tools are **Linux-only by nature** and cannot be ported to Windows:

| Tool | Why it needs Linux |
| :--- | :--- |
| `qhen_serve` | Drives NetworkManager, `iptables`, `dnsmasq`, `iw` for the Wi-Fi AP, and spawns a **patched `mitmproxy`** (`--emudhra`). |
| `qhen_ota_build` | Shells out to `e2fsprogs` (`mke2fs`, `e2fsck`, `resize2fs`) to build the ext4 system image. |

WSL2 runs the **real Linux versions** of these — so nothing is reimplemented or
faked, which is exactly what keeps it from silently doing the wrong thing.

The device steps (`adb`) are cross-platform, so those work either from WSL or
from Windows directly.

## Requirements

- Windows 10 build 19041+ or Windows 11. The wizard uses WSL's default **NAT**
  networking plus an automatic port-forward; if it finds leftover **mirrored**
  networking in `.wslconfig` it removes it and restarts WSL, because mirrored
  mode makes the proxy port unreachable.
- An **original** PlayStation Portal: `CFI-Y1000` / `CFI-Y1001` / `CFI-Y1016`.
  **Not** `CFI-Y2100` / `CFI-Y2105` / `CFIJ-18100`.
- Portal firmware **7.3.0 (Oct 8 2026) or earlier**.
- Your PC and Portal on the **same Wi-Fi** (WSL can't host an AP, so the wizard
  uses proxy mode).

## Usage

1. Download/extract this folder somewhere on Windows.
2. Double-click **`Install-QHEN.cmd`**. It will:
   - ask for Administrator once (only to enable WSL2 + set the proxy forward),
   - install WSL2 + Ubuntu if missing (a reboot may be required — just re-run
     the file afterwards),
   - provision the Linux tools (`scripts/provision.sh`),
   - open the **XMB-style installer GUI** in its own window.
3. Click **Start** and follow the on-screen steps. The command window that
   launched it stays open in the background — it hosts the engine, so leave it.

### The GUI

The front end is a PlayStation-XMB-styled web UI (purple wave background, a
step ribbon that highlights the active step, a "Step N of 8" progress bar, a
live "Working…" indicator, a finished celebration screen, and the brick-risk
confirmations as dialogs). It supports **keyboard / d-pad navigation**: Left/Right
move between dialog buttons, Enter selects, Esc picks the safe option. It is
served locally from inside WSL and opened as a frameless Edge app window
(falls back to your default browser). Architecture:

| File | Role |
| :--- | :--- |
| `scripts/engine.py` | **Single source of truth** for all 8 steps + the proxy/log logic. |
| `scripts/gui_server.py` | stdlib HTTP server (no pip deps) that drives the engine and streams events to the browser. |
| `scripts/web/` | The XMB UI (`index.html`, `app.css`, `app.js`, `bg.png`). |
| `scripts/wizard.py` | Terminal fallback if you prefer the CLI (`python3 scripts/wizard.py`). |

## The flow (what the wizard walks you through)

0. **Preflight** — model/firmware/wipe confirmation + the "never use unproxied
   Wi-Fi" warning.
1. **Prepare exploit** — clones `psportal-6.0.0-root`, stages `www_fw73`, injects
   your `adbkey.pub`.
2. **Serve & connect** — the wizard starts `qhen_serve --proxy` itself, shows the
   exact proxy address to type on the Portal, and makes you note the Portal's own
   IP (**Settings → Device Information**) while it's easy to reach.
3. **Update to 6.0.0** — only if below 6.0.0; the live proxy log is shown and the
   step is gated on `Fetching info.json` / `Allowing PUP targeting firmware 6.0.0`
   (**never** download if you see `Blocked PUP` or no interception).
4. **Root** — tap Jailbreak, wait for `[REPORT] raw.verdict: SHELL_OK`; the Portal
   IP you noted is reused for `adb connect` / `adb root`.
5. **Decrypt 8.0.0 firmware** — pushes `qhen_pup_decrypt`, pulls the `.zip`, and
   verifies it came back whole before anything irreversible.
6. **Unlock bootloader** — irreversible; requires typing `UNLOCK`; wipes data,
   3 auto-reboots, **do not power off**.
7. **Build GSI** — `qhen_ota_build --gsi`.
8. **Sideload** — recovery via **Volume Up**; the wizard copies the GSI to your
   Windows **Downloads** and you run the bundled **`Sideload-GSI.cmd`** (which
   uses a bundled Windows `adb`, since recovery sideload is USB-only).

## Notes

Confirmed working end-to-end on an original PlayStation Portal (full unlock +
Android 15 GSI install). A few things worth knowing:

- **Networking.** The elevated bootstrap detects your PC's LAN IP and the WSL IP
  and adds a `netsh portproxy` + firewall rule forwarding `PC:8080 -> WSL:8080`.
  To remove the forward later:
  ```powershell
  netsh interface portproxy delete v4tov4 listenport=8080 listenaddress=0.0.0.0
  Remove-NetFirewallRule -DisplayName "Q-HEN proxy 8080"
  ```
- **USB sideload (Step 8).** WSL2 can't see USB, so sideload runs on the Windows
  side via the bundled `winadb\adb.exe` through `Sideload-GSI.cmd`. If the
  transfer drops mid-way, use a known-good cable in a rear USB port (no hub) and
  retry — do **not** reboot the Portal until a sideload completes fully.
- **Patched `mitmproxy`.** The wizard installs the exact mitmproxy build the
  upstream README pins. If that URL/patch changes, update `provision.sh`.
- **Build size.** Building from source pulls the Android SDK/NDK (several GB).

## Troubleshooting

**`Wsl/Service/E_UNEXPECTED` / "Catastrophic failure" / "couldn't find any users
in NSS database" during Ubuntu first run.**
WSL registered Ubuntu but its engine crashed before it could create your user.
Fix it from an **elevated PowerShell**, in order:
```powershell
wsl --update
wsl --shutdown
```
Reboot Windows, then clear the broken install and reinstall:
```powershell
wsl --unregister Ubuntu
wsl --install -d Ubuntu
```
Then re-run `Install-QHEN.cmd`. (The bootstrap now runs `wsl --update` itself and
installs Ubuntu with `--no-launch`, provisioning as **root**, so it no longer
depends on that interactive first-run user setup.)

## Credits

All the actual exploit and porting work is by the Q-HEN authors (Sy1ens,
Redmoneydash) and the `psportal-6.0.0-root` authors. This is only a Windows
convenience wrapper around their tools.

`winadb/` bundles Android Platform-Tools (`adb`) from Google, redistributed
under the Apache License 2.0, for the Windows-side USB sideload step.

> Not affiliated with, or endorsed by, Sony or Google. Use at your own risk.
