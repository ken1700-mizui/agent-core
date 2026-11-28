#!/usr/bin/env bash
# E-5 (D22): prepare a DISPOSABLE GitHub Actions runner for the e5 tests.
#
# Runs only inside the sandbox-e5 job of .github/workflows/ci.yml, as root, on
# a GitHub-hosted runner that is thrown away after the job. It refuses to run
# anywhere else (checks below). Never run it in a development environment:
# it creates OS users, rewrites the Docker daemon settings, installs a systemd
# unit and creates cgroups.
#
# What it does (each step is logged; no secret is printed):
#   1. Refuses unless GITHUB_ACTIONS=true, RUNNER_ENVIRONMENT=github-hosted,
#      root, and the checkout is exactly AGENTCORE_E5_SHA.
#   2. Records the host facts (cgroup, PID 1, AppArmor, kernel, Docker).
#   3. Creates the users agentcore-p1, agentcore-p2, agentcore-ds (system
#      users, no login, no home). Only agentcore-p2 joins the docker group;
#      agentcore-p2 joins the agentcore-ds group to reach the supervisor socket;
#      agentcore-p1 and agentcore-p2 (not the supervisor) join agentcore-ipc, and
#      the E-2 layout of the OS-user tests is applied (support.os_layout, E5-R04).
#   4. Copies the checkout (with its locked .venv) to /opt/agent-core, owned by
#      root and read-only for others, and adds a .pth so the supervisor (run with
#      python -I) imports the project from /opt/agent-core/src.
#   5. Writes /etc/docker/daemon.json from deploy/deadline-supervisor (the
#      approved E-1 settings with the cgroupfs driver: A1, D24), restarts Docker,
#      pulls the fixed image by digest and checks its ID.
#   6. Generates the supervisor key in the runner (never printed, never kept),
#      installs the supervisor unit from deploy/deadline-supervisor (A1 in the
#      product: user agentcore-ds, no capabilities, Delegate=yes, its own cgroup,
#      --cgroup-layout a1-parent; RestartSec=3 for E-5's restart checks),
#      initialises its record and starts it.
# It does not use any secret, does not reach any host other than the package
# mirrors and Docker Hub (the image by digest), and does not run untrusted code.
set -euo pipefail

log() { printf '[setup_host] %s\n' "$*"; }
fail() { printf '[setup_host] REFUSED: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- 1. where we are
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || fail "not inside GitHub Actions"
[[ "${RUNNER_ENVIRONMENT:-}" == "github-hosted" ]] || fail "not a GitHub-hosted (disposable) runner"
[[ "$(id -u)" == "0" ]] || fail "must run as root (sudo) inside the runner"
SRC="${AGENTCORE_E5_SRC:?the checkout directory}"
WANT="${AGENTCORE_E5_SHA:?the approved commit SHA}"
OUT="${AGENTCORE_E5_OUT:?the results directory}"
HAVE="$(git -C "$SRC" rev-parse HEAD)"
[[ "$HAVE" == "$WANT" ]] || fail "checkout is $HAVE, approved is $WANT"
[[ -f "$SRC/tools/e5/setup_host.sh" ]] || fail "the approved commit has no setup_host.sh"
mkdir -p "$OUT"

IMAGE_DIGEST="busybox@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
IMAGE_ID="sha256:30ecbe1509090b38ef3260f3609d64d8261230464eaa4d235901db496e9647fb"
OPT=/opt/agent-core
UNIT=agentcore-deadline-supervisor.service

# ---------------------------------------------------------------- 2. host facts
{
  echo "commit: $HAVE"
  echo "kernel: $(uname -srm)"
  echo "cgroup fs: $(stat -fc %T /sys/fs/cgroup)"
  echo "pid 1: $(cat /proc/1/comm)"
  echo "apparmor enabled: $(cat /sys/module/apparmor/parameters/enabled 2>/dev/null || echo absent)"
  echo "selinux enforce: $(cat /sys/fs/selinux/enforce 2>/dev/null || echo absent)"
  echo "systemd: $(systemctl --version | head -1)"
  echo "docker (before): $(docker info --format '{{.ServerVersion}} cgroup v{{.CgroupVersion}} driver {{.CgroupDriver}} {{json .SecurityOptions}}')"
} | tee "$OUT/host-facts-before.txt"

# ---------------------------------------------------------------- 3. users
for user in agentcore-p1 agentcore-p2 agentcore-ds; do
  id "$user" >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin --user-group "$user"
done
getent group agentcore-ipc >/dev/null || groupadd --system agentcore-ipc
usermod -aG docker agentcore-p2
usermod -aG agentcore-ds agentcore-p2
usermod -aG agentcore-ipc agentcore-p1
usermod -aG agentcore-ipc agentcore-p2
id agentcore-p1 agentcore-p2 agentcore-ds | tee "$OUT/users.txt"

# ---------------------------------------------------------------- 4. the code, read-only
rm -rf "$OPT"
cp -a "$SRC" "$OPT"
chown -R root:root "$OPT"
chmod -R u+rwX,go+rX,go-w "$OPT"
SITE="$("$OPT/.venv/bin/python" -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
echo "$OPT/src" > "$SITE/agentcore_e5_src.pth"
"$OPT/.venv/bin/python" -I -c 'import agent_core_supervisor, agent_core_broker' \
  || fail "the copied environment cannot import the project"
install -d -m 0755 /var/lib/agentcore-e5 /var/lib/agentcore-e5/evidence
# E5-R04: the OS-user tests' layout, defined once in tests/support/os_layout.py
(cd "$OPT/tests" && GITHUB_ACTIONS=true "$OPT/.venv/bin/python" -m support.os_layout apply) \
  | tee "$OUT/os-layout.txt"

# ---------------------------------------------------------------- 5. Docker
install -m 0644 "$OPT/deploy/deadline-supervisor/daemon.json.example" /etc/docker/daemon.json
grep -q '"native.cgroupdriver=cgroupfs"' /etc/docker/daemon.json || fail "daemon.json template"
systemctl restart docker
for _ in $(seq 60); do docker info >/dev/null 2>&1 && break; sleep 1; done
docker pull --quiet "$IMAGE_DIGEST"
GOT_ID="$(docker image inspect --format '{{.Id}}' "$IMAGE_DIGEST")"
[[ "$GOT_ID" == "$IMAGE_ID" ]] || fail "image ID $GOT_ID is not $IMAGE_ID"
docker info --format 'docker (after): {{.ServerVersion}} cgroup v{{.CgroupVersion}} driver {{.CgroupDriver}} {{json .SecurityOptions}}' \
  | tee "$OUT/docker-after.txt"

# ---------------------------------------------------------------- 6. the Deadline Supervisor (A1)
install -d -m 0700 -o agentcore-ds -g agentcore-ds /etc/agentcore-ds /var/lib/agentcore-ds
install -d -m 0700 -o agentcore-p2 -g agentcore-p2 /etc/agentcore-p2
umask 077
KEY="$("$OPT/.venv/bin/python" -I -c 'import secrets; print(secrets.token_hex(32))')"
printf '%s\n' "$KEY" > /etc/agentcore-ds/ds.key
printf '%s\n' "$KEY" > /etc/agentcore-p2/ds.key
unset KEY
chown agentcore-ds:agentcore-ds /etc/agentcore-ds/ds.key
chown agentcore-p2:agentcore-p2 /etc/agentcore-p2/ds.key
chmod 0600 /etc/agentcore-ds/ds.key /etc/agentcore-p2/ds.key
umask 022
P2_UID="$(id -u agentcore-p2)"
sed \
  -e "s#/opt/agent-core/.venv/bin/python#$OPT/.venv/bin/python#" \
  -e "s#AGENTCORE_P2_UID#$P2_UID#" \
  -e "s#^RestartSec=1#RestartSec=3#" \
  "$OPT/deploy/deadline-supervisor/agentcore-deadline-supervisor.service" \
  > "/etc/systemd/system/$UNIT"
grep -q -- "--cgroup-layout a1-parent" "/etc/systemd/system/$UNIT" || fail "the unit template did not match"
grep -q -- "--p2-uid $P2_UID" "/etc/systemd/system/$UNIT" || fail "the unit template did not match"
grep -q "^RestartSec=3" "/etc/systemd/system/$UNIT" || fail "the unit template did not match"
cp "/etc/systemd/system/$UNIT" "$OUT/$UNIT"
setpriv --reuid=agentcore-ds --regid=agentcore-ds --init-groups \
  "$OPT/.venv/bin/python" -I -m agent_core_supervisor init \
  --record /var/lib/agentcore-ds/deadline-supervisor.log --key-file /etc/agentcore-ds/ds.key
systemctl daemon-reload
systemctl start "$UNIT"
for _ in $(seq 30); do [[ -S /run/agentcore-ds/ds.sock ]] && break; sleep 1; done
systemctl --no-pager status "$UNIT" | tee "$OUT/supervisor-status.txt" || true
systemctl is-active --quiet "$UNIT" || fail "the supervisor unit is not active"
[[ -S /run/agentcore-ds/ds.sock ]] || fail "the supervisor socket is missing"
log "done: users, OS layout, read-only code, Docker (cgroupfs), supervisor $UNIT (a1-parent)"
