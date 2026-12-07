#!/usr/bin/env bash
# Weekend W6 (provisional): E-6 VM preparation -- NOT EXECUTED, NOT VERIFIED.
#
# Never run outside an approved, isolated E-6 VM. The repository has no
# approval to provision, configure or operate one (OWNER_DECISIONS D65).
# Default: print the plan only (dry run). Even a dry run first needs
# (tools/e6/prepare_check.py config; D117, C02 T18-F6):
#   - the configuration file (deploy/e6/environment.example.json filled in)
#     accepted by e6_environment.require_real (no placeholder, no zero bound),
#   - the operator's host record for its environment_id, written OUTSIDE the
#     VM at build time (W50 BC-1): the SHA-256 of the VM's /etc/machine-id
#     and /sys/class/dmi/id/product_uuid.
# Applying needs ALL of that and, the host check first after root
# (prepare_check.py host; W51 3.2 item 1):
#   - this host's machine-id and product_uuid hash to the recorded values,
#   - systemd-detect-virt --vm names a virtual machine (not "none"; a
#     container is never one: D119, P117 F3),
#   - AGENTCORE_E6_PREPARE_APPROVAL equals the configuration's
#     evidence.approval_ref,
#   - root, Ubuntu 24.04 (from /etc/os-release), systemd as PID 1, --apply.
# Every command below is UNVERIFIED on the real VM.
set -euo pipefail

usage() { echo "usage: $0 CONFIG.json HOST_RECORD.json [--apply]" >&2; exit 2; }
[ "$#" -ge 2 ] && [ "$#" -le 3 ] || usage
CONFIG="$1"
HOST_RECORD="$2"
APPLY="${3:-}"
CHECK="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-python3}"

fail() { echo "E6_PREPARE_REFUSED: $*" >&2; exit 1; }

[ -f "$CONFIG" ] || fail "no configuration file"
[ -f "$HOST_RECORD" ] || fail "no host record"
# require_real and the host record bound to environment_id (refuses itself)
"$PYTHON" -I "$CHECK/prepare_check.py" config "$CONFIG" "$HOST_RECORD"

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
# the host is the recorded VM, virtualized, under the configuration's approval
VIRT="$(systemd-detect-virt --vm 2>/dev/null || true)"
"$PYTHON" -I "$CHECK/prepare_check.py" host "$CONFIG" "$HOST_RECORD" "$VIRT"
# shellcheck disable=SC1091
. /etc/os-release
[ "${ID:-}" = "ubuntu" ] && [ "${VERSION_ID:-}" = "24.04" ] || fail "not Ubuntu 24.04"
[ -n "${AGENTCORE_E6_PREPARE_APPROVAL:-}" ] || fail "no owner approval reference"  # checked above too
[ "$(cat /proc/1/comm)" = "systemd" ] || fail "systemd is not PID 1"

fail "applying is not implemented: every step needs the approved environment's facts"
