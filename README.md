<p align="center">
  <img src="screenshots/header.jpg" alt="Q-HEN Win Wizard: Android 15 on your PlayStation Portal" width="100%">
</p>

# Q-HEN Win Wizard

A free Windows app that guides you through installing **Android 15** on your **PlayStation Portal**, one step at a time — no technical setup needed.

It handles the complicated parts for you and **pauses to confirm with you before every important step**, so nothing happens by surprise.

📺 **Watch the full walkthrough video:** https://youtu.be/fI4yCMkxLgA

---

## Screenshots

| | |
| :---: | :---: |
| ![Welcome screen](screenshots/01-welcome.png) | ![Connecting the Portal](screenshots/02-connect.png) |
| *Simple start screen* | *Clear instructions for every step* |
| ![Install in progress](screenshots/03-progress.png) | ![Finished screen](screenshots/04-finished.png) |
| *Live progress* | *All done* |

## ⚠️ Please read first

- This **replaces the software** on your Portal and **erases everything** on it.
- Once the process begins, it **cannot be undone** — the device will no longer run its original software.
- Follow every on-screen message carefully.
- **Use at your own risk. I'm not responsible for any issues with your device.**

## What you need

- An **original** PlayStation Portal (`CFI-Y1000`, `CFI-Y1001`, or `CFI-Y1016`) — not the newer models.
- Portal software version **7.3.0 or earlier**.
- A **Windows 10 or 11** PC.
- Your PC and Portal on the **same Wi-Fi**.
- A **USB cable** for the final step.

## How to use it

1. [Download the latest release](https://github.com/TheCDJohnson/qhen-win-wizard/releases/latest/download/qhen-win-wizard.zip) and unzip the whole folder.
2. Double-click **`Install-QHEN.cmd`**.
3. Follow the on-screen steps — the app tells you exactly what to do and when.
4. At the end, run **`Sideload-GSI.cmd`** to finish the install over USB.

That's it. The whole thing takes about **15 minutes**.

## Having trouble?

If setup stops early, a full log is saved to your **Downloads** folder as `qhen-provision.log` — the details are at the bottom of that file. Leave a comment on the [video](https://youtu.be/fI4yCMkxLgA) with it and I'll help.

## FAQ

### Windows Defender / antivirus flags the download
Earlier versions bundled Google's `adb.exe`, which some antivirus engines flag as a **false positive** (it scans clean on VirusTotal). As of **v1.0.5** no such binary is included — the tool uses the adb inside WSL, and the USB sideload step downloads Google's official platform-tools on demand. If an older copy was flagged, delete it and grab the latest release.

### Setup fails right away with "enable virtual machine platform by running wsl.exe --install --no-distribution"
Windows' **Virtual Machine Platform** feature (which WSL2 needs) isn't turned on yet.

1. Open **PowerShell as Administrator** (right-click Start → **Terminal (Admin)**).
2. Run:
   ```
   wsl --install --no-distribution
   ```
3. **Restart your PC.** This doesn't take effect until you reboot.
4. Run `Install-QHEN.cmd` again. The first run installs Ubuntu and can take a while — be patient.

If it *still* fails, you likely need to **enable virtualization in your PC's BIOS/UEFI** (look for Intel VT-x, AMD-V, or "SVM Mode"). Reboot into BIOS, turn it on, save, and try again.

### It said it installed WSL but nothing happens / it asks me to reboot
A fresh WSL install needs a **reboot** before Ubuntu can run. Restart Windows, then double-click `Install-QHEN.cmd` again. If needed, open PowerShell as Administrator and run `wsl --update` and `wsl --shutdown` first, then re-run the installer.

### Stage 0 (Preflight): "Missing tools — qhen_serve / qhen_ota_build"
Fixed in **v1.0.2+**. Download the [latest release](https://github.com/TheCDJohnson/qhen-win-wizard/releases/latest), unzip it, and run `Install-QHEN.cmd` again — it resumes where it left off.

### Stage 5 (Decrypt): "adb connect … Connection refused" / "no devices/emulators found"
The Portal wasn't reachable over the network at that moment.

- On the Portal, check **Settings → Device Information → IP Address** and make sure it matches what the wizard is using (your router can hand out a new one).
- Keep the Portal **awake, on the same Wi-Fi, and on the proxy** — don't let it sleep or reboot between steps.
- Use **Advanced → resume at a step → Root (Stage 4)**, re-confirm `SHELL_OK`, and enter that exact IP. Continue once the device shows as connected.

### Stage 7 (Build GSI): "Failed opening ZIP archive … Could not find EOCD"
The downloaded GSI base image is incomplete or corrupt.

1. Clear the cached downloads — open PowerShell and run:
   ```
   wsl -d Ubuntu -u root -- rm -rf /root/.cache/qhen
   ```
2. In the wizard, use **Advanced → resume at a step → Build Android 15 GSI (Stage 7)**.
3. Let it re-download without interruption, and make sure you have a few GB of free disk space.

### Where's the log when something fails?
`qhen-provision.log` in your **Downloads** folder (for setup/build failures). The actual error is near the bottom.

## Credits

Built on the great work of the [Q-HEN](https://github.com/TheOfficialFloW/Q-HEN) project — this is just a friendly Windows helper for it. Not affiliated with Sony.

---

☕ Found this useful? **[Buy me a coffee](https://buymeacoffee.com/cdsretro)**

<p align="center">
  <a href="https://github.com/TheCDJohnson/qhen-win-wizard/releases/latest/download/qhen-win-wizard.zip"><img src="screenshots/download-button.png" alt="Download for Windows" width="260"></a>
  <br><br>
  <a href="https://github.com/TheCDJohnson/qhen-win-wizard/releases"><img src="https://img.shields.io/github/downloads/TheCDJohnson/qhen-win-wizard/total?style=for-the-badge&label=downloads&color=6a4fd0&labelColor=2a1b52" alt="Total downloads"></a>
  <br>
  <sub><a href="https://github.com/TheCDJohnson/qhen-win-wizard/releases/latest">Release notes</a></sub>
</p>
