#!/bin/sh
# Interactive modes are for a dedicated graphical test account only.
set -eu
umask 077
apps=${1:?built capture bundle directory}
logs=${2:?private evidence directory}
route=${3:?host or helper}
mode=${4:?auth, preflight, request, fixtures, fixture-check, select, cancel, reject, hold, lifecycle, or crash}
case "$route" in host|helper) ;; *) exit 2;; esac
mkdir -p "$logs"
host="$apps/AetheriaPickerHost.app"
label="$route-$mode-$(date -u +%Y%m%dT%H%M%SZ)-$$"
run_host() {
  rc=0
  open -W -n -a "$host" --stdout "$logs/$label.jsonl" --stderr "$logs/$label.stderr" --args "$@" || rc=$?
  printf '%s\n' "$rc" > "$logs/$label.open-exit"
  cat "$logs/$label.jsonl"
  exit "$rc"
}
verify_fixtures() {
  team=$(codesign -dv "$host" 2>&1 | sed -n 's/^TeamIdentifier=//p')
  case "$team" in ""|*[!A-Z0-9]*) exit 4;; esac
  blue_id=org.uaetheria.spike.picker-blue-green
  red_id=org.uaetheria.spike.picker-red
  anchor_requirement="anchor apple generic and certificate leaf[subject.OU] = \"$team\""
  codesign --verify --strict -R "=identifier \"$blue_id\" and $anchor_requirement" "$apps/AetheriaBlueGreen.app"
  codesign --verify --strict -R "=identifier \"$red_id\" and $anchor_requirement" "$apps/AetheriaRed.app"
}
case "$mode" in
  auth) run_host auth ;;
  fixtures)
    verify_fixtures
    for app in BlueGreen Red; do
      # Launch each fixture once and retain its current PID and window ID for this session.
      : > "$logs/$app.jsonl"
      open -n -a "$apps/Aetheria$app.app" --stdout "$logs/$app.jsonl" --stderr "$logs/$app.stderr"
      attempts=0
      until [ -s "$logs/$app.jsonl" ]; do
        attempts=$((attempts + 1))
        [ "$attempts" -lt 10 ] || exit 3
        sleep 1
      done
      cat "$logs/$app.jsonl"
    done
    ;;
  preflight|request) run_host "$route" "$mode" "$(id -u)" ;;
  fixture-check|select|cancel|reject|hold|lifecycle|crash)
    verify_fixtures
    fixture="$logs/BlueGreen.jsonl"
    pid=$(/usr/bin/plutil -extract pid raw -o - "$fixture")
    window=$(/usr/bin/plutil -extract window_id raw -o - "$fixture")
    run_host "$route" "$mode" "$(id -u)" "$pid" "$window"
    ;;
  *) exit 2;;
esac
