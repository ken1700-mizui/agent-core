#!/usr/bin/env bash
# Weekend W6 (provisional): E-6 VM preparation -- NOT EXECUTED, NOT VERIFIED.
#
# Never run outside an approved, isolated E-6 VM. The repository has no
# approval to provision, configure or operate one (OWNER_DECISIONS D65).
# Default: print the plan only (dry run). Applying needs ALL of:
#   - root, on Ubuntu 24.04 (from /etc/os-release),
#   - AGENTCORE_E6_PREPARE_APPROVAL=<the owner's approval reference>,
#   - the configuration file (deploy/e6/environment.example.json filled in,
#     no placeholder left), and the --apply flag.
# Every command below is UNVERIFIED on the real VM.
set -euo pipefail

usage() { echo "usage: $0 CONFIG.json [--apply]" >&2; exit 2; }
[ "$#" -ge 1 ] || usage
CONFIG="$1"
APPLY="${2:-}"

fail() { echo "E6_PREPARE_REFUSED: $*" >&2; exit 1; }

[ -f "$CONFIG" ] || fail "no configuration file"
if grep -q '<' "$CONFIG"; then fail "the configuration still has placeholders"; fi

plan() {
  cat <<'PLAN'
E-6 preparation plan (dry run):
 1. check: systemd is PID 1, cgroup v2 only, cgroup.kill present
 2. check: AppArmor enabled; load the approved profile in enforce mode
 3. create the P1, P2 and DS users (separate, no shell for DS)
 4. delegate the approved cgroup subtree to the DS user (A1)
 5. write the fixed Docker daemon configuration (userns-remap, cgroupfs)
 6. install the deadline supervisor unit (deploy/deadline-supervisor)
 7. apply the CPU, memory, PID, disk and egress bounds
 8. prepare the tracefs instance (record-tgid; cgroup, sched, signal events)
 9. register the external emergency stop (outside the VM) and the VM lifetime
10. create the evidence directory (no key is ever placed in it)
PLAN
}

plan
if [ "$APPLY" != "--apply" ]; then
  echo "dry run only: nothing was changed"
  exit 0
fi

[ "$(id -u)" = "0" ] || fail "not root"
# shellcheck disable=SC1091
. /etc/os-release
[ "${ID:-}" = "ubuntu" ] && [ "${VERSION_ID:-}" = "24.04" ] || fail "not Ubuntu 24.04"
[ -n "${AGENTCORE_E6_PREPARE_APPROVAL:-}" ] || fail "no owner approval reference"
[ "$(cat /proc/1/comm)" = "systemd" ] || fail "systemd is not PID 1"

fail "applying is not implemented: every step needs the approved environment's facts"
