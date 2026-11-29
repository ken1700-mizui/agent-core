#!/usr/bin/env bash
# E-5 (E5-R06, D24; D25; D26): collect the evidence of an E-5 run into the RAW
# results directory (OUT/evidence; never uploaded as such).
#
# Runs only inside the sandbox-e5 job (refuses elsewhere), as root, after the
# tests, also when they failed. Collects an allow-list only: no key, no
# credential, no secret, no host name or address. The supervisor's record is
# copied as its events only (the per-line MAC fields are dropped).
#
# D26: each item's command is judged by its exit code and output
# (tools/e5/evidence_lib.sh: "collected" or "failed" with a fixed reason) and
# recorded in evidence/collection-status.tsv; error output goes to
# evidence/collect-errors.log, never into an item. Nothing collected is
# printed: the public log gets the counts only. tools/e5/stage_artifacts.py
# then scans everything, validates the required items' format and content, and
# publishes only checked files.
set -uo pipefail

fail() { printf '[collect_evidence] REFUSED: %s\n' "$1" >&2; exit 1; }
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || fail "not inside GitHub Actions"
[[ "${RUNNER_ENVIRONMENT:-}" == "github-hosted" ]] || fail "not a GitHub-hosted runner"
[[ "$(id -u)" == "0" ]] || fail "must run as root inside the runner"
OUT="${1:?the results directory}"
UNIT=agentcore-deadline-supervisor.service
OPT=/opt/agent-core
# shellcheck source=tools/e5/evidence_lib.sh
source "$(dirname "$0")/evidence_lib.sh"
ev_init "$OUT/evidence"
exec 3>&1 1>>"$EV_ERRORS" 2>&1  # nothing below reaches the public log but fd 3

runner_facts() {
  echo "kernel: $(uname -srm)"
  echo "cgroup fs: $(stat -fc %T /sys/fs/cgroup)"
  echo "pid 1: $(cat /proc/1/comm)"
  echo "apparmor enabled: $(cat /sys/module/apparmor/parameters/enabled 2>/dev/null || echo absent)"
  echo "selinux enforce: $(cat /sys/fs/selinux/enforce 2>/dev/null || echo absent)"
  echo "systemd: $(systemctl --version | head -1)"
  docker info --format 'docker: {{.ServerVersion}} cgroup v{{.CgroupVersion}} driver {{.CgroupDriver}} {{json .SecurityOptions}}'
  echo "runner image: ${ImageOS:-unknown} ${ImageVersion:-unknown}"
}
unit_show() {
  systemctl show "$UNIT" -p MainPID -p User -p Group -p NRestarts -p ExecMainCode \
    -p ExecMainStatus -p Result -p ControlGroup -p Delegate -p KillMode \
    -p NoNewPrivileges -p CapabilityBoundingSet -p AmbientCapabilities \
    -p KillSignal -p TimeoutStopUSec -p SendSIGKILL \
    -p FinalKillSignal -p RestartUSec -p WatchdogUSec
}
main_pid() {
  local pid
  pid="$(systemctl show "$UNIT" -p MainPID --value)" || return 1
  [[ "$pid" =~ ^[0-9]+$ && "$pid" -gt 0 ]] || return 3
  echo "$pid"
}
process_status() {
  local pid
  pid="$(main_pid)" || return 3
  grep -E '^(Name|Uid|Gid|Groups|CapInh|CapPrm|CapEff|CapBnd|CapAmb|NoNewPrivs|Seccomp):' \
    "/proc/$pid/status"
}
process_cgroup() {
  local pid
  pid="$(main_pid)" || return 3
  cat "/proc/$pid/cgroup"
}
journal() { journalctl -u "$UNIT" --no-hostname -o short-monotonic -n 400; }
unit_cgroup_dir() {
  local cg
  cg="$(systemctl show "$UNIT" -p ControlGroup --value)" || return 1
  [[ -n "$cg" && -d "/sys/fs/cgroup$cg" ]] || return 3
  echo "/sys/fs/cgroup$cg"
}
cgroup_tree() {
  local cg
  cg="$(unit_cgroup_dir)" || return 3
  find "$cg" -maxdepth 3 -type d -printf '%P\t%U:%G\t%m\n'
}
cgroup_controllers() {
  local cg d
  cg="$(unit_cgroup_dir)" || return 3
  for d in "$cg" "$cg/sandboxes"; do
    [[ -d "$d" ]] || return 3
    printf '%s\tsubtree_control=%s\tcontrollers=%s\n' "${d#"$cg"}" \
      "$(cat "$d/cgroup.subtree_control")" "$(cat "$d/cgroup.controllers")"
  done
}
record_events() {
  "$OPT/.venv/bin/python" -I -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if line:
        doc = json.loads(line)
        print(json.dumps({"seq": doc["seq"], "event": doc["event"]}, sort_keys=True))
' /var/lib/agentcore-ds/deadline-supervisor.log
}
containers_left() {
  printf 'id\tstatus\tlabels\n'
  docker ps -a --filter label=agent_core.managed=true --format '{{.ID}}\t{{.Status}}\t{{.Labels}}'
}

ev_collect runner.txt runner_facts
ev_collect supervisor-unit.txt unit_show
ev_collect supervisor-process.txt process_status
ev_collect supervisor-cgroup.txt process_cgroup
ev_collect supervisor-journal.txt journal
ev_collect supervisor-cgroup-tree.tsv cgroup_tree
ev_collect supervisor-cgroup-controllers.txt cgroup_controllers
ev_collect supervisor-record-events.jsonl record_events
ev_copy a1-ready.json /var/lib/agentcore-e5/a1/ready.json
ev_copy a1-result.json /var/lib/agentcore-e5/a1/result.json
for name in placement independent_stop natural_exit in_container_timeout p2_stop supervisor_crash \
  ds_restart supervisor_crash_main supervisor_crash_unit; do
  ev_copy "$name.json" "/var/lib/agentcore-e5/evidence/$name.json"
done
ev_collect containers-left.tsv containers_left

chown -R "${SUDO_UID:-0}:${SUDO_GID:-0}" "$OUT" || true
printf '[collect_evidence] %s\n' "$(ev_summary)" >&3
