#!/usr/bin/env bash
# E-5 (E5-R06, D24): collect the evidence of an E-5 run into OUT/evidence.
#
# Runs only inside the sandbox-e5 job (refuses elsewhere), as root, after the
# tests, also when they failed. Collects an allow-list only: no key, no
# credential, no secret, no host name or address. The supervisor's record is
# copied as its events only (the per-line MAC fields are dropped).
set -uo pipefail

fail() { printf '[collect_evidence] REFUSED: %s\n' "$*" >&2; exit 1; }
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || fail "not inside GitHub Actions"
[[ "${RUNNER_ENVIRONMENT:-}" == "github-hosted" ]] || fail "not a GitHub-hosted runner"
[[ "$(id -u)" == "0" ]] || fail "must run as root inside the runner"
OUT="${1:?the results directory}"
EV="$OUT/evidence"
UNIT=agentcore-deadline-supervisor.service
OPT=/opt/agent-core
mkdir -p "$EV"

{
  echo "kernel: $(uname -srm)"
  echo "cgroup fs: $(stat -fc %T /sys/fs/cgroup)"
  echo "pid 1: $(cat /proc/1/comm)"
  echo "apparmor enabled: $(cat /sys/module/apparmor/parameters/enabled 2>/dev/null || echo absent)"
  echo "selinux enforce: $(cat /sys/fs/selinux/enforce 2>/dev/null || echo absent)"
  echo "systemd: $(systemctl --version | head -1)"
  docker info --format 'docker: {{.ServerVersion}} cgroup v{{.CgroupVersion}} driver {{.CgroupDriver}} {{json .SecurityOptions}}'
  echo "runner image: ${ImageOS:-unknown} ${ImageVersion:-unknown}"
} > "$EV/runner.txt" 2>&1

systemctl show "$UNIT" -p MainPID -p User -p Group -p NRestarts -p ExecMainCode \
  -p ExecMainStatus -p Result -p ControlGroup -p Delegate -p KillMode \
  -p NoNewPrivileges -p CapabilityBoundingSet -p AmbientCapabilities \
  > "$EV/supervisor-unit.txt" 2>&1
PID="$(systemctl show "$UNIT" -p MainPID --value 2>/dev/null || echo 0)"
if [[ "$PID" =~ ^[0-9]+$ && "$PID" -gt 0 && -r "/proc/$PID/status" ]]; then
  grep -E '^(Name|Uid|Gid|Groups|CapInh|CapPrm|CapEff|CapBnd|CapAmb|NoNewPrivs|Seccomp):' \
    "/proc/$PID/status" > "$EV/supervisor-process.txt"
  cat "/proc/$PID/cgroup" > "$EV/supervisor-cgroup.txt"
fi
journalctl -u "$UNIT" --no-hostname -o short-monotonic -n 400 > "$EV/supervisor-journal.txt" 2>&1

CG="/sys/fs/cgroup$(systemctl show "$UNIT" -p ControlGroup --value 2>/dev/null)"
if [[ -d "$CG" ]]; then
  find "$CG" -maxdepth 3 -type d -printf '%P\t%U:%G\t%m\n' > "$EV/supervisor-cgroup-tree.tsv" 2>&1
  for d in "$CG" "$CG/sandboxes"; do
    [[ -d "$d" ]] && printf '%s\tsubtree_control=%s\tcontrollers=%s\n' "${d#"$CG"}" \
      "$(cat "$d/cgroup.subtree_control" 2>/dev/null)" "$(cat "$d/cgroup.controllers" 2>/dev/null)"
  done > "$EV/supervisor-cgroup-controllers.txt"
fi

if [[ -r /var/lib/agentcore-ds/deadline-supervisor.log ]]; then
  "$OPT/.venv/bin/python" -I -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if line:
        doc = json.loads(line)
        print(json.dumps({"seq": doc.get("seq"), "event": doc.get("event")}, sort_keys=True))
' /var/lib/agentcore-ds/deadline-supervisor.log > "$EV/supervisor-record-events.jsonl" 2>&1
fi

for f in /var/lib/agentcore-e5/a1/ready.json /var/lib/agentcore-e5/a1/result.json; do
  [[ -f "$f" ]] && cp "$f" "$EV/a1-$(basename "$f")"
done
if [[ -d /var/lib/agentcore-e5/evidence ]]; then
  find /var/lib/agentcore-e5/evidence -maxdepth 1 -type f -name '*.json' -exec cp {} "$EV/" \;
fi
docker ps -a --filter label=agent_core.managed=true \
  --format '{{.ID}}\t{{.Status}}\t{{.Labels}}' > "$EV/containers-left.tsv" 2>&1

# Never: keys or credentials (checked, not trusted to the allow-list alone).
if grep -rlE 'BEGIN [A-Z ]*PRIVATE KEY|ghp_[0-9A-Za-z]{20,}' "$EV" >/dev/null 2>&1; then
  fail "secret-like content in the evidence: not kept"
fi
chown -R "${SUDO_UID:-0}:${SUDO_GID:-0}" "$OUT" 2>/dev/null || true
echo "[collect_evidence] $(find "$EV" -type f | wc -l) files"
