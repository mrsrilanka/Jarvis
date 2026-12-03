#!/usr/bin/env bash
# Prepare a Linux Mint 22.x laptop to host Jarvis (README Step 1, sections 1.2 to 1.8).
#
#   sudo ./deploy/setup-mint.sh                   # full preparation
#   sudo ./deploy/setup-mint.sh --battery-limit   # also cap charging at 80% (ThinkPads and others)
#   sudo ./deploy/setup-mint.sh --skip-upgrade    # skip "apt full-upgrade"
#   sudo ./deploy/setup-mint.sh --undo            # remove every change this script made
#
# Safe to run more than once. Every setting goes in its own small file named
# "jarvis", so --undo can remove exactly what was added and nothing else.
# Afterwards, continue with README Step 2.
set -euo pipefail

LOGIND_DROPIN=/etc/systemd/logind.conf.d/50-jarvis.conf
BATTERY_UNIT=/etc/systemd/system/jarvis-battery-limit.service
SLEEP_TARGETS="sleep.target suspend.target hibernate.target hybrid-sleep.target"
START_PCT=75
STOP_PCT=80

UPGRADE=1 BATTERY=0 UNDO=0
for arg in "$@"; do
  case "$arg" in
    --skip-upgrade) UPGRADE=0 ;;
    --battery-limit) BATTERY=1 ;;
    --undo) UNDO=1 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 2 ;;
  esac
done

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '    ok: %s\n' "$*"; }
warn() { printf '    \033[33mwarning:\033[0m %s\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo $0 $*"; exit 1; }

# ---------------------------------------------------------------- undo
if [ "$UNDO" -eq 1 ]; then
  say "Removing Jarvis laptop settings"
  rm -f "$LOGIND_DROPIN" && ok "lid and idle settings removed"
  # shellcheck disable=SC2086
  systemctl unmask $SLEEP_TARGETS >/dev/null 2>&1 && ok "sleep and suspend allowed again"
  if [ -f "$BATTERY_UNIT" ]; then
    systemctl disable --now jarvis-battery-limit.service >/dev/null 2>&1 || true
    rm -f "$BATTERY_UNIT"
    for bat in /sys/class/power_supply/BAT*; do
      [ -w "$bat/charge_control_end_threshold" ] && echo 100 > "$bat/charge_control_end_threshold" || true
    done
    ok "battery charge limit removed (charges to 100% again)"
  fi
  systemctl daemon-reload
  echo
  echo "Installed packages (Podman, git, ...) and time sync were left in place."
  echo "Reboot to apply: sudo reboot"
  exit 0
fi

# ---------------------------------------------------------------- 1.1 OS check
say "1.1 Checking the operating system"
# shellcheck disable=SC1091
. /etc/os-release
if [ "${ID:-}" != "linuxmint" ] || [ "${VERSION_ID%%.*}" != "22" ]; then
  echo "This script is for Linux Mint 22.x. Found: ${PRETTY_NAME:-unknown}."
  echo "On Mint 21.3, upgrade first (README Step 1.1). On Ubuntu Server, use setup-minipc.sh."
  exit 1
fi
ok "$PRETTY_NAME"
if ! grep -rqs "packages.linuxmint.com" /etc/apt/sources.list /etc/apt/sources.list.d/; then
  echo "No Linux Mint software sources are enabled. Open Software Sources, choose the"
  echo "default Main and Base mirrors, click 'Update the cache', then run this again."
  exit 1
fi

# ---------------------------------------------------------------- 1.2 updates
if [ "$UPGRADE" -eq 1 ]; then
  say "1.2 Updating the system (this can take a while)"
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get -y full-upgrade
  apt-get -y autoremove
  ok "system up to date"
else
  say "1.2 Skipping system upgrade (--skip-upgrade)"
  apt-get update
fi

# ---------------------------------------------------------------- 1.3 tools
say "1.3 Installing Podman and tools"
DEBIAN_FRONTEND=noninteractive apt-get install -y git podman podman-compose curl alsa-utils
PODMAN_VERSION="$(podman --version | awk '{print $3}')"
if dpkg --compare-versions "$PODMAN_VERSION" ge 4.7; then
  ok "Podman $PODMAN_VERSION"
else
  echo "Podman $PODMAN_VERSION is older than 4.7, which Jarvis needs. Check the Mint version."
  exit 1
fi

# ---------------------------------------------------------------- 1.4 clock and Wi-Fi
say "1.4 Keeping the clock correct"
DEBIAN_FRONTEND=noninteractive apt-get install -y systemd-timesyncd >/dev/null
timedatectl set-ntp true
systemctl enable systemd-time-wait-sync.service >/dev/null 2>&1
ok "internet time sync on"

WIFI="$(nmcli -t -f NAME,TYPE connection show --active 2>/dev/null | awk -F: '$2=="802-11-wireless"{print $1; exit}')"
if [ -n "$WIFI" ]; then
  nmcli connection modify "$WIFI" connection.permissions ""
  ok "Wi-Fi \"$WIFI\" connects before anyone logs in"
else
  warn "no active Wi-Fi found; if you use Wi-Fi, tick 'All users may connect' in Network Connections"
fi

# ---------------------------------------------------------------- 1.5 lid and sleep
say "1.5 Keeping it running with the lid closed"
mkdir -p "$(dirname "$LOGIND_DROPIN")"
cat > "$LOGIND_DROPIN" <<'EOF'
# Added by Jarvis deploy/setup-mint.sh. Remove with: sudo ./deploy/setup-mint.sh --undo
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF
ok "lid close ignored"
# shellcheck disable=SC2086
systemctl mask $SLEEP_TARGETS >/dev/null 2>&1
ok "sleep and suspend disabled"

# ---------------------------------------------------------------- 1.6 BIOS
say "1.6 Power on after an outage"
echo "    Manual step: in the BIOS, turn on 'Power On with AC Attach' (ThinkPads),"
echo "    if your model has it. This script can't change BIOS settings."

# ---------------------------------------------------------------- 1.7 battery
say "1.7 Protecting the battery"
if [ "$BATTERY" -eq 1 ]; then
  BATS=$(ls -d /sys/class/power_supply/BAT*/charge_control_end_threshold 2>/dev/null || true)
  if [ -z "$BATS" ]; then
    warn "this laptop doesn't expose a charge limit; skipped"
  else
    cat > "$BATTERY_UNIT" <<EOF
# Added by Jarvis deploy/setup-mint.sh. Remove with: sudo ./deploy/setup-mint.sh --undo
[Unit]
Description=Jarvis: keep the battery between ${START_PCT}% and ${STOP_PCT}%
After=multi-user.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c 'for b in /sys/class/power_supply/BAT*; do [ -w "\$b/charge_control_start_threshold" ] && echo ${START_PCT} > "\$b/charge_control_start_threshold"; [ -w "\$b/charge_control_end_threshold" ] && echo ${STOP_PCT} > "\$b/charge_control_end_threshold"; done; true'

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable --now jarvis-battery-limit.service >/dev/null
    ok "charging stops at ${STOP_PCT}% and resumes below ${START_PCT}%"
  fi
else
  echo "    Skipped. Add --battery-limit to stop charging at ${STOP_PCT}% (recommended for a"
  echo "    laptop that stays plugged in)."
fi

# ---------------------------------------------------------------- 1.8 sound
say "1.8 Checking the microphone and speaker"
echo "    Recording devices:"
arecord -l 2>/dev/null | grep '^card' | sed 's/^/      /' || echo "      none found"
USB_CARD="$(awk '/USB-Audio/ {gsub(/[\[\]:]/,"",$2); print $2; exit}' /proc/asound/cards 2>/dev/null || true)"
if [ -n "$USB_CARD" ]; then
  ok "USB sound device found: $USB_CARD"
  echo "    Set it for the voice loop in compose.yaml (voice service, environment):"
  echo "      ALSA_CARD: \"$USB_CARD\""
else
  warn "no USB sound device found; plug in the mic/speaker and re-run, or check 'arecord -l'"
fi

# ---------------------------------------------------------------- done
systemctl daemon-reload
say "Done"
echo "    1. Reboot now:  sudo reboot"
echo "    2. Then continue with README Step 2 (get the code) and Step 3 (configure)."
echo "    3. Take a fresh Timeshift snapshot once Jarvis works."
