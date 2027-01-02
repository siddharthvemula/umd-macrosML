#!/usr/bin/env bash
# Runs laptop jobs against the hosted database (Neon), for when UMD's site can't be reached
# from Vercel. The database address holds a password, so it's typed in once, hidden, and kept
# in a private file outside the repo. It's never printed.
# Usage:
#   scripts/hosted.sh setup                     save the database address (asks for it, hidden)
#   scripts/hosted.sh move OLDCODE NEWCODE [DB] copy the laptop's meals, menus and nutrition over
#   scripts/hosted.sh scrape                    get today's and tomorrow's menus now
#   scripts/hosted.sh schedule                  do that every day at 7 AM (Mac only)
#   scripts/hosted.sh unschedule                stop doing that

set -euo pipefail

# Run from the repo root so .venv and docker-data/ resolve, wherever it's called from.
cd "$(dirname "$0")/.."

ADDRESS_FILE="$HOME/.config/umd-macros/database_url"
JOB=com.umd-macros.scrape
PLIST="$HOME/Library/LaunchAgents/$JOB.plist"
LOG="$HOME/Library/Logs/umd-macros-scrape.log"
PYTHON=.venv/bin/python

fail() {
  echo "hosted.sh: $1" >&2
  exit 1
}

# Make the saved address available to the Python scripts, but only inside this run.
load_address() {
  [ -s "$ADDRESS_FILE" ] || fail "no database address saved yet. Run: scripts/hosted.sh setup"
  DATABASE_URL=$(cat "$ADDRESS_FILE")
  export DATABASE_URL
}

setup() {
  printf "Paste the database address and press Enter (nothing will show): "
  read -rs address
  echo
  case "$address" in
    postgres://* | postgresql://*) ;;
    *) fail "that doesn't start with postgres:// or postgresql://, so nothing was saved." ;;
  esac
  # umask first, so the file is never readable by other accounts, not even for a moment.
  umask 077
  mkdir -p "$(dirname "$ADDRESS_FILE")"
  printf "%s\n" "$address" > "$ADDRESS_FILE"
  echo "Saved. Only your account on this computer can read it."
}

move() {
  [ $# -ge 2 ] || fail "give both device codes: scripts/hosted.sh move OLDCODE NEWCODE"
  local file=${3:-docker-data/macros.db}
  load_address
  "$PYTHON" -m db.move_to_hosted --from-db "$file" --old-device "$1" --new-device "$2"
}

scrape() {
  load_address
  # Tomorrow too, so breakfast is there even if the Mac is still asleep in the morning.
  local status=0 tomorrow
  tomorrow=$("$PYTHON" -c "from datetime import date, timedelta; print(date.today() + timedelta(days=1))")
  date
  "$PYTHON" -m scraper.daily_scrape || status=1
  "$PYTHON" -m scraper.daily_scrape --date "$tomorrow" || status=1
  return $status
}

schedule() {
  [ "$(uname)" = Darwin ] || fail "scheduling only works on a Mac."
  [ -s "$ADDRESS_FILE" ] || fail "no database address saved yet. Run: scripts/hosted.sh setup"
  case "$PWD" in
    "$HOME/Desktop"/* | "$HOME/Documents"/* | "$HOME/Downloads"/*)
      fail "macOS doesn't let scheduled jobs read Desktop, Documents or Downloads, and the repo is in $PWD. Move it to a folder like ~/code, or run 'scripts/hosted.sh scrape' yourself." ;;
  esac
  mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG")"
  # launchd runs a job it missed while the Mac was asleep as soon as the Mac wakes up.
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$JOB</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$PWD/scripts/hosted.sh</string><string>scrape</string></array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
  launchctl bootout "gui/$(id -u)/$JOB" 2>/dev/null || true  # replace an older version, if any
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  echo "Scheduled for 7 AM every day. Results go to $LOG"
}

unschedule() {
  launchctl bootout "gui/$(id -u)/$JOB" 2>/dev/null || true
  rm -f "$PLIST"
  echo "The daily scrape on this Mac is off."
}

case "${1:-}" in
  setup | move | scrape | schedule | unschedule) "$@" ;;
  *) fail "use one of: setup, move, scrape, schedule, unschedule" ;;
esac
