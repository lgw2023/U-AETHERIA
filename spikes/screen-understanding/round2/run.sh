#!/bin/sh
# Interactive modes are for a dedicated graphical test account only.
set -eu
umask 077
apps=${1:?built capture bundle directory}
logs=${2:?private evidence directory}
route=${3:?host or helper}
mode=${4:?auth, preflight, request, fixtures, select, cancel, reject, or hold}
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
case "$mode" in
  auth) run_host auth ;;
  fixtures)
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
  select|cancel|reject|hold)
    fixture="$logs/BlueGreen.jsonl"
    pid=$(/usr/bin/plutil -extract pid raw -o - "$fixture")
    window=$(/usr/bin/plutil -extract window_id raw -o - "$fixture")
    run_host "$route" "$mode" "$(id -u)" "$pid" "$window"
    ;;
  *) exit 2;;
esac
