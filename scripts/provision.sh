#!/usr/bin/env bash
# provision.sh - runs INSIDE WSL (Ubuntu). Installs every Q-HEN prerequisite
# exactly as the upstream README documents, clones the sources, and builds the
# host + device artifacts. Idempotent: re-running skips what is already done.
#
# Mirrors: https://github.com/TheOfficialFloW/Q-HEN  (Prerequisites + Build)
set -euo pipefail

QHEN_SRC="${QHEN_SRC:-$HOME/q-hen-src}"
EXPLOIT_SRC="${EXPLOIT_SRC:-$HOME/psportal-6.0.0-root}"
STATE_DIR="$HOME/.qhen-wizard"
mkdir -p "$STATE_DIR"

# Capture the whole run to a log so a failure can be diagnosed without relying
# on terminal scrollback (users often lose it). Set QHEN_NO_TEE=1 to disable.
LOG="$STATE_DIR/provision.log"
if [ -z "${QHEN_NO_TEE:-}" ]; then
    : > "$LOG"
    exec > >(tee -a "$LOG") 2>&1
fi
# On any non-zero exit (set -e, a failed make, or die()), point at the log.
trap 'rc=$?; if [ "$rc" -ne 0 ]; then printf "\033[31m[x] Provisioning failed (exit %s). Full log saved to: %s\033[0m\n" "$rc" "$LOG" >&2; fi' EXIT

say()  { printf '\033[36m[*] %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m[+] %s\033[0m\n' "$*"; }
warn() { printf '\033[33m[!] %s\033[0m\n' "$*"; }
die()  { printf '\033[31m[x] %s\033[0m\n' "$*" >&2; exit 1; }
done_marker() { touch "$STATE_DIR/$1.done"; }
is_done()     { [ -f "$STATE_DIR/$1.done" ]; }

[ "$(uname -s)" = "Linux" ] || die "provision.sh must run inside WSL/Linux."

# The bootstrap runs us as root (to avoid WSL's fragile first-run user setup),
# so sudo is unnecessary then; fall back to sudo when run as a normal user.
if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

# --- 1. System packages (README: Debian/Ubuntu list) -------------------------
if ! is_done apt; then
    say "Installing system packages${SUDO:+ (may prompt for your WSL sudo password)}..."
    $SUDO apt update
    $SUDO apt install -y \
        build-essential git curl unzip xz-utils python3 \
        clang llvm lld make e2fsprogs util-linux default-jdk adb \
        network-manager dnsmasq-base iptables iw
    done_marker apt
    ok "System packages installed."
else
    ok "System packages already installed."
fi

# --- 2. mitmproxy 12.3+ (patched build supporting --emudhra, per README) -----
# NOTE: the upstream README pins a specific tarball that accepts qhen_serve's
# --emudhra flag. If that URL changes, update it here.
if ! command -v mitmdump >/dev/null 2>&1; then
    say "Installing mitmproxy 12.3.1..."
    curl -fsSL https://downloads.mitmproxy.org/12.3.1/mitmproxy-12.3.1-linux-x86_64.tar.gz \
        | $SUDO tar -xz -C /usr/bin
    ok "mitmproxy installed."
else
    ok "mitmproxy already present ($(mitmdump --version 2>/dev/null | head -1))."
fi

# --- 3. Rust toolchain -------------------------------------------------------
if ! command -v rustup >/dev/null 2>&1 && [ ! -x "$HOME/.cargo/bin/rustup" ]; then
    say "Installing Rust (rustup)..."
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
    # shellcheck disable=SC1091
    . "$HOME/.cargo/env"
fi
# shellcheck disable=SC1091
[ -f "$HOME/.cargo/env" ] && . "$HOME/.cargo/env"
rustup default stable
rustup target add aarch64-linux-android aarch64-unknown-linux-musl
ok "Rust ready ($(rustc --version 2>/dev/null))."

# --- 4. Android SDK + NDK (README pins build-tools 34, android-34, ndk r26d) --
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
sdk_ready() {
    [ -x "$ANDROID_HOME/build-tools/34.0.0/aapt2" ] &&
    [ -f "$ANDROID_HOME/platforms/android-34/android.jar" ] &&
    [ -x "$ANDROID_HOME/ndk/26.3.11579264/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android33-clang" ]
}
if ! sdk_ready; then
    say "Installing the Android SDK/NDK (required, about 800 MB to download)..."
    say "Google's terms apply: https://developer.android.com/studio/terms"
    curl -fsSL https://dl.google.com/android/cli/latest/linux_x86_64/install.sh | bash
    "$HOME/.local/bin/android" --sdk="$ANDROID_HOME" sdk install \
        "build-tools;34.0.0" "platforms;android-34" "ndk;26.3.11579264"
    sdk_ready || die "The Android SDK/NDK did not install completely. Check your internet connection and free disk space, then run Install-QHEN.cmd again."
    ok "Android SDK/NDK installed."
else
    ok "Android SDK/NDK already installed."
fi
grep -q 'ANDROID_HOME' "$HOME/.bashrc" 2>/dev/null || \
    echo "export ANDROID_HOME=\"$ANDROID_HOME\"" >> "$HOME/.bashrc"

# --- 5. Clone / update Q-HEN sources -----------------------------------------
# Pin to a tested upstream commit so every install builds the same known-good
# version. CI (see .github/workflows/qhen-upstream-watch.yml) verifies newer
# upstream commits build, then opens a PR to bump this value. Advanced users
# can override it:  QHEN_REF=main  tracks the latest upstream (untested),
# QHEN_REF=<commit> builds a specific one.
QHEN_REF_DEFAULT="db839667799056e4eff60c9bb96c64b1d9153929"
QHEN_REF="${QHEN_REF:-$QHEN_REF_DEFAULT}"

if [ ! -d "$QHEN_SRC/.git" ]; then
    say "Cloning Q-HEN sources..."
    git clone https://github.com/TheOfficialFloW/Q-HEN "$QHEN_SRC"
else
    ok "Q-HEN sources present at $QHEN_SRC."
fi

say "Selecting Q-HEN $QHEN_REF ..."
before="$(git -C "$QHEN_SRC" rev-parse HEAD 2>/dev/null || echo none)"
git -C "$QHEN_SRC" fetch --quiet origin || warn "Could not reach GitHub; using the Q-HEN already here."
if git -C "$QHEN_SRC" checkout --quiet "$QHEN_REF" 2>/dev/null; then
    # A branch (e.g. QHEN_REF=main) needs a fast-forward to its latest commit;
    # a pinned commit is detached and this is a harmless no-op.
    git -C "$QHEN_SRC" merge --ff-only --quiet "origin/$QHEN_REF" 2>/dev/null || true
elif git -C "$QHEN_SRC" checkout --quiet -B _qhen_pin "origin/$QHEN_REF" 2>/dev/null; then
    :
else
    die "Cannot select Q-HEN ref '$QHEN_REF'. Check the value or your internet connection."
fi
after="$(git -C "$QHEN_SRC" rev-parse HEAD 2>/dev/null || echo none)"
if [ "$before" != "$after" ]; then
    QHEN_CHANGED=1
    ok "Q-HEN is at $after"
else
    QHEN_CHANGED=0
    ok "Q-HEN already at $after"
fi

# --- 6. Build host + device artifacts ---------------------------------------
# Newer Q-HEN stages binaries under build/host; older trees left them beside
# the source. Accept either so a Q-HEN update does not break the check.
tools_built() {
    { [ -x "$QHEN_SRC/build/host/qhen_serve" ] ||
      [ -x "$QHEN_SRC/host/qhen_serve/qhen_serve" ]; } &&
    { [ -x "$QHEN_SRC/build/host/qhen_ota_build" ] ||
      [ -x "$QHEN_SRC/host/qhen_ota_build/qhen_ota_build" ]; }
}
if [ "$QHEN_CHANGED" = 1 ] || ! tools_built; then
    say "Building Q-HEN (this takes a while)..."
    ( cd "$QHEN_SRC" && cargo fetch --locked && ANDROID_HOME="$ANDROID_HOME" make -j"$(nproc)" )
    tools_built || die "The build ended without producing the Q-HEN tools."
    ok "Build complete."
else
    ok "Q-HEN already built."
fi

# Record where things are, for the wizard.
cat > "$STATE_DIR/paths.env" <<EOF
QHEN_SRC=$QHEN_SRC
EXPLOIT_SRC=$EXPLOIT_SRC
ANDROID_HOME=$ANDROID_HOME
EOF

ok "Provisioning finished."
