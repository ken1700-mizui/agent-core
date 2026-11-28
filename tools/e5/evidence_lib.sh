# shellcheck shell=bash
# E-5 (D26): evidence items, collected one by one with their outcome.
#
# Sourced by tools/e5/collect_evidence.sh (and by its tests with harmless
# commands). An item is "collected" only when its command exits 0 AND its
# file is not empty; otherwise "failed" with a fixed reason code (exit-<n>,
# empty, absent). A command's error output never goes into the item's file
# (it goes to collect-errors.log, which is scanned like every other file
# before anything is published). The format and content of the required
# items are validated afterwards by tools/e5/stage_artifacts.py.

ev_init() {
  EV="$1"
  mkdir -p "$EV"
  EV_STATUS="$EV/collection-status.tsv"
  EV_ERRORS="$EV/collect-errors.log"
  : > "$EV_STATUS"
  : > "$EV_ERRORS"
}

ev_note() {  # name state reason
  printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$EV_STATUS"
}

ev_judge() {  # name exit-code
  if (( $2 != 0 )); then
    ev_note "$1" failed "exit-$2"
  elif [[ ! -s "$EV/$1" ]]; then
    ev_note "$1" failed empty
  else
    ev_note "$1" collected -
  fi
}

ev_collect() {  # name command [args...]
  local name="$1" rc=0
  shift
  "$@" > "$EV/$name" 2>> "$EV_ERRORS" || rc=$?
  ev_judge "$name" "$rc"
}

ev_copy() {  # name source-file
  local name="$1" src="$2" rc=0
  if [[ ! -f "$src" || -L "$src" ]]; then
    : > "$EV/$name"
    ev_note "$name" failed absent
    return 0
  fi
  cp -- "$src" "$EV/$name" 2>> "$EV_ERRORS" || rc=$?
  ev_judge "$name" "$rc"
}

ev_summary() {  # counts only (safe to print)
  awk -F'\t' '{n[$2]++} END {printf "collected=%d failed=%d\n", n["collected"]+0, n["failed"]+0}' \
    "$EV_STATUS"
}
