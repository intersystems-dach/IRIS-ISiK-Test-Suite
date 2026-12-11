#!/usr/bin/env bash
# =============================================================================
# 00-preflight.sh - host prerequisite check
# =============================================================================
# Runs before anything is downloaded or started. Its job is to fail early with a
# message that names the exact missing prerequisite and how to satisfy it,
# because the deployment host is remote and a half-started run leaves state to
# clean up.
#
# Checks, in order:
#   1. required commands
#   2. Docker daemon reachable, Compose v2
#   3. .env present and MODE valid
#   4. IRIS licence key present and readable
#   5. registry credential for containers.intersystems.com
#   6. no host port collisions
#   7. no subnet collision with an existing docker network or host route
#   8. writable output directories
#   9. free disk space
#  10. host RAM, and the heap the scenario JVM will get
# =============================================================================

. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

step "Preflight"

# --- 1. Required commands ---------------------------------------------------
need_cmd docker  "install Docker Engine 20.10+ (https://docs.docker.com/engine/install/)"
need_cmd curl    "used to talk to the FHIR endpoints and to Simplifier"
need_cmd tar     "used to unpack FHIR .tgz packages"
need_cmd unzip   "used to unpack refv-plugins/*.zip and the report archives"
need_cmd python3 "used by the seeder, the results analysis and the gap report"
need_cmd awk
need_cmd sed

# python3 must be able to read YAML: the testdata contracts, the refv plugin
# configs and the rendered Tiger configuration are all YAML.
python3 -c 'import yaml' 2>/dev/null \
  || die "python3 cannot import yaml - install PyYAML (pip install pyyaml, or apt install python3-yaml)"
ok "required commands present"

# --- 2. Docker ---------------------------------------------------------------
docker info >/dev/null 2>&1 \
  || die "cannot talk to the Docker daemon - is it running, and is your user in the 'docker' group?"

docker compose version >/dev/null 2>&1 \
  || die "'docker compose' (Compose v2) not available - the legacy 'docker-compose' script is not supported, because this repository uses compose profiles and the long-form depends_on/condition syntax"

COMPOSE_V="$(docker compose version --short 2>/dev/null || echo unknown)"
ok "docker ok, compose ${COMPOSE_V}"

# --- 3. Configuration --------------------------------------------------------
# Raw .env: preflight runs before `resolve`, so .env.resolved does not exist yet.
load_env raw
ok "configuration loaded from ${ENV_LOADED_FROM#$REPO_ROOT/} (MODE=${MODE}, PACKAGE_SOURCE=${PACKAGE_SOURCE:-refv})"

require_var IRIS_IMAGE IRIS_VERSION TESTSUITE_IMAGE TESTSUITE_VERSION \
            IRIS_NS_STUFE3 IRIS_NS_STUFE5 FHIR_BASE_STUFE3 FHIR_BASE_STUFE5 \
            ISIK_SUBNET ISIK_GATEWAY IRIS_IP TESTSUITE_IP

case "${PACKAGE_SOURCE:-refv}" in
  refv|simplifier) ;;
  *) die "PACKAGE_SOURCE must be 'refv' or 'simplifier' (got: '${PACKAGE_SOURCE}')" ;;
esac

# The two FHIR endpoint paths must differ, or the second InstallInstance call
# overwrites the first and the ISiK 3 / ISiK 5 package split silently collapses.
[[ "$FHIR_BASE_STUFE3" != "$FHIR_BASE_STUFE5" ]] \
  || die "FHIR_BASE_STUFE3 and FHIR_BASE_STUFE5 must differ - the two levels pin incompatible de.basisprofil.r4 versions and need separate endpoints"
[[ "$IRIS_NS_STUFE3" != "$IRIS_NS_STUFE5" ]] \
  || die "IRIS_NS_STUFE3 and IRIS_NS_STUFE5 must differ, for the same reason"

# IRIS namespace names: uppercase alphanumeric, must start with a letter.
for ns in "$IRIS_NS_STUFE3" "$IRIS_NS_STUFE5"; do
  [[ "$ns" =~ ^[A-Za-z][A-Za-z0-9-]{0,29}$ ]] \
    || die "invalid IRIS namespace name '${ns}' - must start with a letter and contain only letters, digits and hyphens"
done

for base in "$FHIR_BASE_STUFE3" "$FHIR_BASE_STUFE5"; do
  [[ "$base" == /* ]] || die "FHIR base path '${base}' must start with '/'"
  [[ "$base" != */ ]] || die "FHIR base path '${base}' must not end with '/' - it is used verbatim as the IRIS web application name"
done

# --- 4. Licence key ----------------------------------------------------------
# The operator supplies a production IRIS licence as a file named iris.key in
# secrets/. The name is matched case-insensitively, because the file arrives from
# WRC or a colleague's mail client as often as not, and IRIS.key or Iris.Key is
# the same file. Its resolved path is exported for the compose mount rather than
# hard-coded, so the operator's file is used where it lies, under its own name.
#
# Deliberately NOT validated by content here. A licence key is only meaningfully
# valid if IRIS accepts it, and inspecting the file to guess whether it will is
# how a preflight check ends up rejecting a key that works - a Core Capacity key,
# for instance, carries no user-unit count at all. This step therefore establishes
# only that a non-empty file is present and that IRIS will be able to read it;
# whether the licence itself is usable is decided by IRIS at startup, and the
# bootstrap fails on IRIS's own licence error (see iris/bootstrap/bootstrap.sh).
KEY=""
while IFS= read -r candidate; do
  KEY="$candidate"
  break
done < <(find "$SECRETS_DIR" -maxdepth 1 -type f -iname 'iris.key' 2>/dev/null | sort)

[[ -n "$KEY" ]] \
  || die "IRIS licence key missing - put a production IRIS for Health licence key at secrets/iris.key (the name is matched case-insensitively). See secrets/README.md"
[[ -r "$KEY" ]] \
  || die "${KEY#$REPO_ROOT/} is not readable by the current user"
[[ -s "$KEY" ]] \
  || die "${KEY#$REPO_ROOT/} is empty - it must be the licence key file itself, not a placeholder"

IRIS_KEY_PATH="$KEY"
export IRIS_KEY_PATH
ok "licence key present at ${KEY#$REPO_ROOT/} ($(wc -c <"$KEY" | tr -d ' ') bytes)"

# The key is bind-mounted read-only into the container, and the mount preserves the
# host inode's owner and mode. IRIS runs as uid 51773 (`irisowner` in the official
# image), so a key that is mode 0400 owned by the deploying user - the natural thing
# to do with a licence file - is invisible to it.
#
# IRIS does not fail to start on that. It logs "LMF Error: No valid license key",
# falls back to a zero-capacity diagnostic licence, installs everything below
# perfectly, and then fails every single FHIR request with "ERROR #5915: Unable to
# allocate a license" - visible only in the audit log, and indistinguishable at the
# HTTP layer from an authentication or routing fault. So the permissions are fixed
# here rather than reported: this is a single-round lab environment whose access is
# controlled physically, the key is gitignored either way, and a manual chmod step
# on every fresh deployment host is exactly the kind of thing that gets skipped.
KEY_MODE="$(stat -c '%a' "$KEY" 2>/dev/null || stat -f '%Lp' "$KEY" 2>/dev/null || echo '')"
KEY_OWNER="$(stat -c '%u' "$KEY" 2>/dev/null || stat -f '%u' "$KEY" 2>/dev/null || echo '')"

if [[ -n "$KEY_MODE" && "${KEY_MODE: -1}" == 0 ]]; then
  chmod o+r "$KEY" 2>/dev/null \
    || die "${KEY#$REPO_ROOT/} is mode ${KEY_MODE} and cannot be made readable by uid ${IRIS_CONTAINER_UID} (chmod failed - are you the owner?).
  IRIS would run on a zero-capacity diagnostic licence and every FHIR request would
  fail with 'ERROR #5915: Unable to allocate a license'."
  NEW_MODE="$(stat -c '%a' "$KEY" 2>/dev/null || stat -f '%Lp' "$KEY" 2>/dev/null || echo '')"
  warn "${KEY#$REPO_ROOT/} was mode ${KEY_MODE}, which uid ${IRIS_CONTAINER_UID} inside the container cannot read - set to ${NEW_MODE} so IRIS can load the licence"
  KEY_MODE="$NEW_MODE"
fi

# Ownership only matters when the file is root-owned and group/other-unreadable, or
# when it lives on a mount that maps uids. chown needs privilege we may not have and
# is not required once the file is world-readable, so it is attempted only if the
# mode fix above was somehow not enough.
if [[ ! -r "$KEY" ]]; then
  chown "$(id -u)" "$KEY" 2>/dev/null \
    || die "cannot make ${KEY#$REPO_ROOT/} readable (owner uid ${KEY_OWNER:-unknown}, mode ${KEY_MODE:-unknown}) - copy it to secrets/ as your own user"
fi
ok "licence key readable by uid ${IRIS_CONTAINER_UID} inside the container (mode ${KEY_MODE:-unknown})"

# --- 5. Registry credential --------------------------------------------------
# Only relevant when the IRIS image comes from the licensed registry. A local or
# mirrored image (IRIS_IMAGE pointing elsewhere) needs no login.
IRIS_REGISTRY="${IRIS_IMAGE%%/*}"
if [[ "$IRIS_REGISTRY" == *.* ]]; then
  DOCKER_CFG="${DOCKER_CONFIG:-$HOME/.docker}/config.json"
  if [[ -f "$DOCKER_CFG" ]] && grep -q "$IRIS_REGISTRY" "$DOCKER_CFG"; then
    ok "registry credential for ${IRIS_REGISTRY} found in ${DOCKER_CFG/#$HOME/~}"
  else
    # A credential helper may keep the secret outside config.json, so this is a
    # warning rather than a hard failure - but the image pull will then say so.
    warn "no credential for ${IRIS_REGISTRY} in ${DOCKER_CFG/#$HOME/~}"
    warn "  run: docker login ${IRIS_REGISTRY}   (WRC username + registry token, not your WRC password)"
    warn "  ignore this if you use a credential helper or a pre-pulled image"
  fi
fi

# --- 6. Host port collisions -------------------------------------------------
# Only the ports this rig publishes. Checked with whatever is available: `ss`
# and `netstat` are both absent on some minimal hosts, in which case a bind test
# via python is used.
port_in_use() {
  local port="$1"
  if command -v ss >/dev/null 2>&1; then
    ss -Hltn "sport = :${port}" 2>/dev/null | grep -q . && return 0 || return 1
  elif command -v netstat >/dev/null 2>&1; then
    netstat -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]${port}\$" && return 0 || return 1
  else
    python3 - "$port" <<'PY'
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(("0.0.0.0", int(sys.argv[1])))
except OSError:
    sys.exit(0)   # in use
finally:
    s.close()
sys.exit(1)       # free
PY
  fi
}

PORT_CLASH=0
for p in "${IRIS_PORT_WEB:-52773}" "${IRIS_PORT_SUPER:-51972}" \
         "${TESTSUITE_PORT_WORKFLOW_UI:-9010}" "${TESTSUITE_PORT_PROXY_LOG:-9011}"; do
  if port_in_use "$p"; then
    warn "host port ${p} is already in use"
    PORT_CLASH=1
  fi
done
if (( PORT_CLASH )); then
  # Not fatal: the port may be held by a previous round of this same rig, which
  # `make clean` will release. Naming the remedy is more useful than refusing.
  warn "change the *_PORT_* values in .env, or run 'make clean' if a previous round is still up"
else
  ok "published host ports are free"
fi

# --- 7. Subnet collision -----------------------------------------------------
# A second docker network on the same CIDR would make the static IP assignment
# fail at container start with an opaque error; a host route on the same CIDR
# would break NAT. Both are worth catching here.
EXISTING_NET="$(docker network ls --format '{{.Name}}' | while read -r n; do
  cidr="$(docker network inspect "$n" --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' 2>/dev/null || true)"
  [[ " $cidr " == *" ${ISIK_SUBNET} "* ]] && printf '%s\n' "$n"
done || true)"

if [[ -n "$EXISTING_NET" ]]; then
  if [[ "$EXISTING_NET" == "${COMPOSE_PROJECT_NAME:-isik}-net" ]]; then
    ok "subnet ${ISIK_SUBNET} already held by our own network (${EXISTING_NET}) - will be reused"
  else
    die "subnet ${ISIK_SUBNET} is already used by docker network '${EXISTING_NET}' - pick a different ISIK_SUBNET in .env, or remove that network"
  fi
else
  ok "subnet ${ISIK_SUBNET} is free"
fi

# The declared addresses must actually lie inside the declared subnet; getting
# this wrong yields a container that never starts.
python3 - "$ISIK_SUBNET" "$ISIK_GATEWAY" "$IRIS_IP" "$TESTSUITE_IP" <<'PY' \
  || die "network addresses are inconsistent - see the message above"
import ipaddress, sys
net = ipaddress.ip_network(sys.argv[1], strict=True)
names = ("ISIK_GATEWAY", "IRIS_IP", "TESTSUITE_IP")
addrs = [ipaddress.ip_address(a) for a in sys.argv[2:]]
bad = [f"{n}={a} is not inside {net}" for n, a in zip(names, addrs) if a not in net]
if len(set(addrs)) != len(addrs):
    bad.append("ISIK_GATEWAY / IRIS_IP / TESTSUITE_IP must all differ")
if bad:
    print("\n".join("  " + b for b in bad), file=sys.stderr)
    sys.exit(1)
print(f"  {net}: gateway {addrs[0]}, IRIS {addrs[1]}, test suite {addrs[2]}")
PY
ok "network plan consistent"

# --- 8. Output directories ---------------------------------------------------
for d in "$VENDOR_DIR" "$RUN_DIR" "$REPORTS_DIR" "${RUN_DIR}/iris-state"; do
  mkdir -p "$d" || die "cannot create ${d#$REPO_ROOT/} - check filesystem permissions"
done
ok "output directories writable"

# --- 9. Disk space -----------------------------------------------------------
# Rough floor: the IRIS image is ~5 GB, the test suite image ~2 GB, the unpacked
# FHIR packages ~1.5 GB, plus IRIS databases and the report archives. A Connect
# round adds two measured items - the 718 MB authorization-server image and the
# second invocation's own archive (~60 MB) - so its floor is one GiB higher.
AVAIL_KB="$(df -Pk "$REPO_ROOT" | awk 'NR==2 {print $4}')"
AVAIL_GIB=$(( AVAIL_KB / 1024 / 1024 ))
NEED_GIB=25
NEED_WHY="images ~7 GB, unpacked packages ~1.5 GB, IRIS databases, report archives"
# The Connect floor, held separately from the base floor. The base figure stays a
# recommendation - a short round degrades, and the operator may know something the
# script does not - but the Connect increment is a hard gate in section 11,
# because what it buys is 32 mandatory cases of the level and the failure mode is
# an archive that omits them.
CONNECT_NEED_GIB=26
CONNECT_DISK_SHORT=''
# connect_mode(), deliberately, and not connect_enabled(): this script is the
# stage that DECIDES whether the module can run, so it must measure against what
# the operator asked for and not against what a previous preflight concluded. A
# suppression marker left by an earlier run makes connect_enabled() false, which
# would have this script measure the base floor, find no shortfall, and clear the
# marker on a host that is still too small.
CONNECT_WANTED=''
[[ "$(connect_mode)" == false ]] || CONNECT_WANTED=1
if [[ -n "$CONNECT_WANTED" ]]; then
  NEED_GIB="$CONNECT_NEED_GIB"
  NEED_WHY="${NEED_WHY}, and for the Connect module the authorization-server image (~718 MB) and the connect/ archive"
  if (( AVAIL_KB < CONNECT_NEED_GIB * 1024 * 1024 )); then
    CONNECT_DISK_SHORT="${AVAIL_GIB} GiB free at ${REPO_ROOT}, ${CONNECT_NEED_GIB} GiB needed"
  fi
fi
NEED_KB=$(( NEED_GIB * 1024 * 1024 ))
if (( AVAIL_KB < NEED_KB )); then
  warn "only ${AVAIL_GIB} GiB free at ${REPO_ROOT} - ${NEED_GIB} GiB recommended (${NEED_WHY})"
else
  ok "${AVAIL_GIB} GiB free"
fi

# --- 10. Memory, and the heap the scenarios get -------------------------------
# The RAM reading warns rather than blocks, but a scenario heap below what the
# pinned suite was measured to need stops the round, because that combination is
# not a risk - it is a measurement. A Stufe 5 run that is short of heap does not
# fail: Tiger's RbelLogger retains a parsed tree of every HTTP message of the run,
# and when the heap fills its parser threads die and each subsequent scenario
# blocks for the full 100-second parse timeout. Throughput fell from ~12
# scenarios/minute to ~0.5 on the 31 GiB lab host, which projects to hours past
# TESTSUITE_TIMEOUT - and a timed-out run yields NO archive, because Maven
# assembles it in post-integration-test. So the level is lost, after hours, with
# no error and the container at 0.3% CPU. TESTSUITE_HEAP_MAX in .env.example
# carries the full measurement of both suite generations.
#
# Neither number below is a constant. The heap a level needs scales with the
# traffic its cases send, so it belongs to the suite - suite_min_heap_gib() in
# lib.sh holds the measured value per generation - and the RAM floor is that heap
# plus the rest of the stack. Deriving the floor rather than restating it is what
# keeps the two from contradicting each other when a round pins a different suite:
# at 16g it is the 24 GiB this script has always asked for, at 32g it is 40.
#
# The threshold also follows CONNECT_ENABLE. The overlay's ~1.1 GiB (the
# authorization server's own limit plus the Web Gateway's TLS listener) is memory
# IRIS's default claim of 25 % of the host does not cover, so a host that just
# cleared the floor without the overlay does not clear it with the overlay.
# INSTALL.md section 2 derives both numbers.
MEM_KB="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || echo 0)"

# What the suite needs, and what the operator configured, as GiB. A value this
# script cannot read as GiB is left unparsed rather than guessed at: -Xmx accepts
# k/m/g suffixes and a bare byte count, and treating an unrecognised form as a
# number would compare the wrong magnitude and could clear the check on a value
# that cannot complete the level.
SUITE_HEAP_GIB="$(suite_min_heap_gib)"
HEAP_GIB=''
if [[ "${TESTSUITE_HEAP_MAX:-}" =~ ^([0-9]+)[gG]$ ]]; then
  HEAP_GIB="${BASH_REMATCH[1]}"
fi

# The stack beside the scenario JVM: IRIS (~2.2 GiB resident), the Web Gateway,
# the test suite's own Maven JVM and the host itself, plus the Connect overlay
# where it is deployed. Added to the heap, these reproduce the 24 and 26 GiB this
# script asked for when 16g was the only measured value.
MEM_BESIDE_HEAP_GIB=8
MEM_CONNECT_EXTRA_GIB=2
MEM_NEED_GIB=$(( SUITE_HEAP_GIB + MEM_BESIDE_HEAP_GIB ))
MEM_OVERLAY_NOTE=''
MEM_CONNECT_NEED_GIB=$(( MEM_NEED_GIB + MEM_CONNECT_EXTRA_GIB ))
CONNECT_MEM_SHORT=''
if [[ -n "$CONNECT_WANTED" ]]; then
  MEM_NEED_GIB="$MEM_CONNECT_NEED_GIB"
  MEM_OVERLAY_NOTE=" for a Connect round: the overlay adds ~1.1 GiB on top of what IRIS already claims, for the authorization server and the TLS listener"
fi

# Stops the round. The operator asked for a suite whose Stufe 5 has been measured
# to die of OutOfMemoryError at this heap, and the cost of finding that out the
# other way is the level: 42 minutes of healthy-looking progress on suite 3.0.9 at
# 16g, then no archive. Cheap to clear, and both ways out are named.
if [[ -n "$HEAP_GIB" ]] && (( HEAP_GIB < SUITE_HEAP_GIB )); then
  die "TESTSUITE_HEAP_MAX=${TESTSUITE_HEAP_MAX}, but test suite ${TESTSUITE_VERSION} needs ${SUITE_HEAP_GIB}g of scenario heap.

  Nothing was started. Stufe 5 of this suite generation was measured to exhaust
  the scenario JVM below ${SUITE_HEAP_GIB}g: Tiger's Rbel parser threads die of
  OutOfMemoryError, every later scenario burns a 100-second parse timeout, and
  the run hits TESTSUITE_TIMEOUT - which produces no archive at all, so the level
  is lost rather than scored low. TESTSUITE_HEAP_MAX in .env.example records both
  measurements; suite_min_heap_gib() in scripts/lib.sh holds the numbers.

  Two ways on:

    1. set TESTSUITE_HEAP_MAX=${SUITE_HEAP_GIB}g in .env, and give the host
       ${MEM_NEED_GIB} GiB of RAM or more.
    2. pass it for this invocation only:
         TESTSUITE_HEAP_MAX=${SUITE_HEAP_GIB}g make all
       The override is logged and recorded in each level's run.json."
fi

if (( MEM_KB > 0 )); then
  MEM_GIB=$(( MEM_KB / 1024 / 1024 ))
  if [[ -n "$CONNECT_WANTED" ]] && (( MEM_GIB < MEM_CONNECT_NEED_GIB )); then
    CONNECT_MEM_SHORT="${MEM_GIB} GiB RAM, ${MEM_CONNECT_NEED_GIB} GiB needed"
  fi
  if [[ -z "${TESTSUITE_HEAP_MAX:-}" ]]; then
    # Unset means the JVM decides, and it takes 1/4 of RAM - which is exactly the
    # value that was not enough on a 31 GiB host.
    warn "TESTSUITE_HEAP_MAX is unset, so the scenario JVM gets the JVM default of about $(( MEM_GIB / 4 )) GiB (1/4 of ${MEM_GIB} GiB). That default was NOT enough for Stufe 5 on a 31 GiB host: the run stalled at ~600 of 895 cases and would have produced no archive. Set TESTSUITE_HEAP_MAX=${SUITE_HEAP_GIB}g in .env, which is what suite ${TESTSUITE_VERSION} was measured to need"
  elif [[ -z "$HEAP_GIB" ]]; then
    # Accepted - -Xmx takes forms this script does not parse - but not asserted
    # against the measurement, and a reader of the log must not have to infer that.
    warn "TESTSUITE_HEAP_MAX=${TESTSUITE_HEAP_MAX} is not a plain GiB value, so it was not checked against the ${SUITE_HEAP_GIB}g that suite ${TESTSUITE_VERSION} was measured to need. It is passed to the scenario JVM as -Xmx unchanged"
  elif (( MEM_GIB < MEM_NEED_GIB )); then
    # One warning, assembled, rather than two that say almost the same thing: a
    # duplicated sentence this long is a sentence that gets corrected in one copy.
    warn "${MEM_GIB} GiB RAM. Stufe 5 of suite ${TESTSUITE_VERSION} needs ${SUITE_HEAP_GIB} GiB of heap for the scenario JVM (TESTSUITE_HEAP_MAX=${TESTSUITE_HEAP_MAX}) plus room for IRIS (~2.2 GiB) and the Web Gateway; ${MEM_NEED_GIB} GiB or more is recommended${MEM_OVERLAY_NOTE}. Below that, expect the Rbel out-of-memory stall described in .env.example"
  else
    ok "${MEM_GIB} GiB RAM, scenario heap ${TESTSUITE_HEAP_MAX}"
  fi
else
  warn "cannot read /proc/meminfo - RAM not verified. Stufe 5 of suite ${TESTSUITE_VERSION} needs ${SUITE_HEAP_GIB} GiB of scenario heap and the host ${MEM_NEED_GIB} GiB; see TESTSUITE_HEAP_MAX in .env.example"
fi

# --- 11. The Connect module against this host and this suite ------------------
# The one hardware check in this script that stops a round rather than advising
# on it, and the reason is what is at stake on each side.
#
# The 32 `Connect` cases are mandatory cases of ISiK Stufe 5: `@Connect` carries
# no `@Optional`, so the official certification scope selects them. A round that
# cannot deploy the module therefore cannot produce a complete measurement of the
# level - and the way that failure presents is the problem. Without this check it
# appears as an authorization server that did not start, or as 32 scenarios
# answered 401, both of which read as findings against the system under test.
#
# So the decision is forced here, before anything is pulled or started, and WHOSE
# decision it is decides the outcome:
#
#   CONNECT_ENABLE=true   the operator requires the module. Stop. Handing them a
#                         round that drops it would be answering a different
#                         question than the one they asked.
#   CONNECT_ENABLE=auto   the rig chose the module. Drop it, loudly, and record
#                         why in run/connect-unsupported.json so every later
#                         stage and every report states the reason instead of
#                         leaving a mandatory module unaccounted for. The other
#                         nine modules are unaffected and proceed.
#
# `make test-connect` ignores the suppression and stops on its own (section 2 of
# 60-run-tests.sh): naming that invocation is an explicit request, whatever
# CONNECT_ENABLE says.
#
# Hardware is not the only way the module can be out of reach, and since the
# default became `auto` it is no longer the likeliest one. The module exists in
# suite generation 3.x only, so a round against a pinned 2.x suite has nothing to
# run and no Tiger configuration to run it with. Left unhandled, that surfaces as
# 30-render-config.sh dying on a missing template - a stop in the middle of `make
# up`, on a default the operator never set, for a reason that has nothing to do
# with the stage that reports it. It is decided here instead, by the same rule:
# `true` stops, `auto` drops the module and records why.
CONNECT_SUITE_WHY=''
if [[ -n "$CONNECT_WANTED" ]]; then
  if [[ ! -f "$(suite_tiger_dir)/tiger-isik-stufe5-connect.yaml.tmpl" ]]; then
    CONNECT_SUITE_WHY="the pinned test suite ${TESTSUITE_VERSION} does not carry the Connect module - it exists in suite generation 3.x only, and this rig holds no Tiger configuration for it under $(suite_tiger_dir | sed "s#^${REPO_ROOT}/##")/"
  else
    case " $(suite_levels_lc) " in
      *" stufe5 "*) ;;
      *) CONNECT_SUITE_WHY="the pinned test suite ${TESTSUITE_VERSION} carries no ISiK Stufe 5 ($(suite_levels)), and the Connect module is part of that level" ;;
    esac
  fi
fi

CONNECT_SHORT_BY=''
for shortfall in "$CONNECT_DISK_SHORT" "$CONNECT_MEM_SHORT"; do
  [[ -n "$shortfall" ]] || continue
  CONNECT_SHORT_BY="${CONNECT_SHORT_BY}${CONNECT_SHORT_BY:+; }${shortfall}"
done

if [[ -n "$CONNECT_SUITE_WHY" ]]; then
  if connect_required; then
    die "CONNECT_ENABLE=true, but ${CONNECT_SUITE_WHY}.

  Nothing was started. Two ways on:

    1. pin a 3.x suite in .env (TESTSUITE_VERSION), which is the only generation
       that carries the module. Changing the suite version re-opens the test-data
       verification: see 'make check' section 5 and docs/en/05-testdata.md.
    2. set CONNECT_ENABLE=auto or false. The round then measures the levels this
       suite does carry, and records that the module was not part of it.

  Neither produces a Connect measurement against this suite version, because
  this suite version has no Connect module to measure."
  fi
  mkdir -p "$RUN_DIR"
  CONNECT_SUITE_WHY="$CONNECT_SUITE_WHY" TESTSUITE_VERSION="$TESTSUITE_VERSION" \
  python3 - "$CONNECT_SUPPRESSED_FILE" <<'PY'
import json, os, sys, time
env = os.environ
json.dump({
    "suppressedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "reason": env["CONNECT_SUITE_WHY"],
    # Why the module is absent, as one word, so a reader does not have to parse
    # the sentence above to find out whether more hardware would have helped. It
    # would not: this suppression is a property of the pinned suite.
    "cause": "suite",
    "suiteVersion": env["TESTSUITE_VERSION"],
    "shortfall": None, "disk": None, "memory": None, "floor": None,
    "connectEnable": "auto",
    "effect": ("the authorization server and the TLS listener are not deployed, "
               "and this suite version carries no @Connect cases to measure "
               "with them"),
    "clearedBy": ("pinning a 3.x suite version and re-running `make preflight`, "
                  "which deletes this file as soon as the module is in reach"),
}, open(sys.argv[1], "w", encoding="utf-8"), indent=1, ensure_ascii=False)
PY
  log "the Connect module is not part of this round: ${CONNECT_SUITE_WHY}.
  CONNECT_ENABLE=$(connect_mode), so the round continues with the levels this suite
  does carry, and run.json will carry the reason from ${CONNECT_SUPPRESSED_FILE#$REPO_ROOT/}."
elif [[ -n "$CONNECT_SHORT_BY" ]]; then
  CONNECT_SHORT_WHY="this host is below the hardware floor of the ISiK Stufe 5 Connect module (${CONNECT_SHORT_BY}). The module adds an authorization server and a TLS listener, about 1.1 GiB of memory and 718 MB of image, on top of what the other nine modules need; INSTALL.md section 2 derives the figures"
  if connect_required; then
    die "CONNECT_ENABLE=true, but ${CONNECT_SHORT_WHY}.

  Nothing was started. Three ways on, in falling order of what the round is worth:

    1. give the host the hardware. 16 vCPU / 64 GiB / 256 GB is the validated
       configuration; ${MEM_CONNECT_NEED_GIB} GiB of RAM and ${CONNECT_NEED_GIB} GiB of free disk is the floor
       with this module.
    2. set CONNECT_ENABLE=auto in .env. The nine other Stufe 5 modules then run
       on this host and the round records, in run.json and in every report, that
       the Connect module was dropped for insufficient hardware. That archive is
       NOT the level's official scope.
    3. set CONNECT_ENABLE=false, which is the same outcome as 2 recorded as an
       operator decision rather than a hardware limit.

  Option 1 is the only one that produces a submittable Stufe 5 archive."
  fi
  mkdir -p "$RUN_DIR"
  CONNECT_SHORT_WHY="$CONNECT_SHORT_WHY" \
  CONNECT_SHORT_BY="$CONNECT_SHORT_BY" \
  CONNECT_DISK_SHORT="$CONNECT_DISK_SHORT" CONNECT_MEM_SHORT="$CONNECT_MEM_SHORT" \
  CONNECT_NEED_GIB="$CONNECT_NEED_GIB" MEM_CONNECT_NEED_GIB="$MEM_CONNECT_NEED_GIB" \
  python3 - "$CONNECT_SUPPRESSED_FILE" <<'PY'
import json, os, sys, time
env = os.environ
json.dump({
    "suppressedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "reason": env["CONNECT_SHORT_WHY"],
    # The counterpart of the `suite` cause above: more hardware would have put
    # the module in reach here, and nothing about the pinned suite is at fault.
    "cause": "hardware",
    "shortfall": env["CONNECT_SHORT_BY"],
    "disk": env["CONNECT_DISK_SHORT"] or None,
    "memory": env["CONNECT_MEM_SHORT"] or None,
    "floor": {
        "freeDiskGiB": int(env["CONNECT_NEED_GIB"]),
        "memoryGiB": int(env["MEM_CONNECT_NEED_GIB"]),
    },
    # The mode that allowed the suppression. `true` never reaches here - it dies
    # above - so this is always "auto", and is recorded so a future reader does
    # not have to take that on trust.
    "connectEnable": "auto",
    "effect": ("the authorization server and the TLS listener are not deployed; "
               "the 32 @Connect cases of Stufe 5 are reported as excluded for a "
               "missing environment prerequisite, and the Stufe 5 archive is "
               "therefore not the level's official certification scope"),
    "clearedBy": ("adding the hardware and re-running `make preflight`, which "
                  "deletes this file as soon as the host clears the floor"),
}, open(sys.argv[1], "w", encoding="utf-8"), indent=1, ensure_ascii=False)
PY
  warn "the Connect module is DROPPED from this round: ${CONNECT_SHORT_WHY}.
  CONNECT_ENABLE=auto, so the round continues with the other nine Stufe 5
  modules. The 32 @Connect cases will be reported as excluded, this archive will
  NOT be the official certification scope of Stufe 5, and run.json will carry the
  reason from ${CONNECT_SUPPRESSED_FILE#$REPO_ROOT/}.
  Set CONNECT_ENABLE=true to make this a hard stop instead, or give the host
  ${MEM_CONNECT_NEED_GIB} GiB of RAM and ${CONNECT_NEED_GIB} GiB of free disk."
elif [[ "$(connect_mode)" == false ]]; then
  log "the Connect module is not part of this round (CONNECT_ENABLE=false): 32
  mandatory @Connect cases of Stufe 5 will be reported as excluded, so the Stufe 5
  archive will not be the level's official certification scope"
else
  if [[ -f "$CONNECT_SUPPRESSED_FILE" ]]; then
    # The host used to be short and is not any more. Removed rather than left to
    # rot: while it exists connect_enabled() is false, so a stale marker would
    # silently drop the module from a round on a host that can carry it - the
    # same defect this section exists to prevent, with the sign reversed.
    rm -f "$CONNECT_SUPPRESSED_FILE"
    ok "the Connect module is supported by this host - an earlier suppression was cleared"
  elif (( MEM_KB == 0 )); then
    # Unverifiable is not the same as unsupported, so this does not stop a round
    # even with CONNECT_ENABLE=true. It is said out loud because the floor the
    # section above enforces was not actually checked against anything.
    warn "the Connect module is part of this round (CONNECT_ENABLE=$(connect_mode)), but
  /proc/meminfo could not be read, so its ${MEM_CONNECT_NEED_GIB} GiB memory floor was not verified.
  ${AVAIL_GIB} GiB of free disk clears the ${CONNECT_NEED_GIB} GiB disk floor."
  else
    ok "the Connect module is supported by this host (CONNECT_ENABLE=$(connect_mode))"
  fi
fi

step "Preflight passed"
