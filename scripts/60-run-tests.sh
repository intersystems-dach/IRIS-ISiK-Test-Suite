#!/usr/bin/env bash
# =============================================================================
# 60-run-tests.sh <stufe3|stufe5|connect> - run one invocation, archive its report
# =============================================================================
# `make test-stufe3` / `make test-stufe5` / `make test-connect`. One invocation
# runs exactly one ISiK specification level, because the upstream image does: its
# entrypoint is
#
#     rm -rf $REPORT_DIR/* ; mvn clean verify -ntp -P${MAVEN_PROFILE} \
#         -DTESTS_TO_RUN="${TESTS_TO_RUN}" || true ; \
#         mv -v $APP_HOME/target/*report.zip $REPORT_DIR/
#
# Three consequences of that one line shape everything below.
#
#   1. `|| true`. Maven's exit status is discarded, and pom.xml sets
#      testFailureIgnore=false per profile. The container therefore exits 0
#      whether all scenarios passed, all of them failed, or Maven never reached a
#      single scenario, so the container's exit code says nothing about the result
#      and is recorded but never acted on.
#
#      The presence of the archives is not a sufficient success signal either, and
#      that cost a round here: `mv` runs unconditionally too, so a run that died
#      in Tiger's startup still ships a well-formed, checksummed, `unzip -t`-clean
#      test-report.zip - containing nothing but pom.xml. Section 4b therefore
#      reads what is INSIDE the archive. See its comment for why the check counts
#      Serenity outcomes rather than looking at Maven's build status: with
#      testFailureIgnore=false, `BUILD FAILURE` is the *expected* outcome of a
#      failing conformance run and cannot distinguish the two cases.
#
#   2. `rm -rf $REPORT_DIR/*` at the START of every run. The report volume holds
#      exactly one level's output at a time, so each run's archives are lifted out
#      before the next level starts. That is why `make test` serialises the two
#      levels and why this script archives before it returns.
#
#   3. The reports are assembled by Maven's post-integration-test phase. A run
#      that is killed part-way produces no archive at all - not a partial one - so
#      the timeout path stops the container gracefully and reports honestly that
#      there is nothing to archive.
#
# THE THIRD VARIANT. `connect` is not a third specification level - ISiK Stufe 5
# has ten modules and `Connect` is one of them - but it is a second invocation of
# Stufe 5, restricted to that one module, because the module needs a Tiger
# configuration the other nine must not have and the suite image reads one
# configuration file per start.
#
#   MEASURED, 2026-11-13: a Tiger route carrying an `authentication:` block
#   REPLACES the Authorization header the feature file set. Run through the
#   ordinary Stufe 5 configuration, the recorded traffic contained no bearer
#   token at all and the SUT answered 200 to every Connect request - including
#   the one the feature file requires to be refused. See the header of
#   tiger/v3/tiger-isik-stufe5-connect.yaml.tmpl.
#
# IT DOES NOT NARROW THE STUFE 5 RUN. `make test-stufe5` keeps running the
# complete official scope `@Stufe5 and (not @Optional)`, which selects the 32
# @Connect cases as it always has, for two reasons:
#
#   - that archive is the one the certification process asks for. Upstream's
#     README: "The artifact `target/test-report.zip` is required to apply for the
#     ISiK conformance certificate", in the singular, uploaded into one
#     submission form on the TITUS platform.
#   - it keeps this round comparable, case for case, with every round taken
#     before this capability existed.
#
# The `connect` invocation runs the same 32 cases a SECOND time, with real bearer
# tokens against the TLS endpoint, and its archive is what a statement about the
# Connect module rests on. The overlap is deliberate and is recorded:
# run.json.scopePartition is "complete" for the Stufe 5 archive and
# "connect-only" for this one, and the analysis supersedes the Connect cases of
# the former with the latter rather than adding the two up. Selecting the module
# with `@Connect` is upstream's own documented mechanism (README, "Test
# Selection"), and supplying the tokens is upstream's own documented
# precondition: "the tests make the assumption that the System-Under-Test is up
# and running and that an Authorization Server is available. The tests do not
# evaluate the SMART-on-FHIR Authorization Flow, instead they require the Bearer
# Token used for sending authenticated requests to the System-Under-Test".
#
# A FAILING CONFORMANCE RUN IS THE EXPECTED OUTCOME of this project: IRIS for
# Health is known not to be fully ISiK compliant. This script therefore exits 0
# for a run in which every scenario failed, and non-zero only for a harness error
# - a missing report archive, or one that carries no test outcomes, either of
# which means there is no evidence to analyse. `make test` must not stop before
# `make report`.
#
# Outputs, under reports/<run-id>/<variant>/:
#   official/*.zip      the report archives, byte-for-byte as the suite wrote them
#   official/SHA256SUMS the checksums an inspector re-computes
#   run.log             the container's complete stdout/stderr, verbatim except
#                       for the bearer tokens of a Connect round, which are
#                       replaced by their test-data key and SHA-256 once the run
#                       is over (scripts/lib/redact_credentials.py says why)
#   run.json            what was run: images + digests, tag expression, timings,
#                       the seed record's summary, and whether the tag expression
#                       was the official certification scope
#
# 70-collect-report.sh extracts and cross-references these; nothing here
# interprets a result.
# =============================================================================

. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

# Three variants, two levels. VARIANT is what the caller asked for and names the
# compose profile, the service, the container and the archive directory; STUFE is
# the ISiK specification level and therefore the upstream Maven profile, the
# namespace, the endpoint and the tag that must appear in the tag expression.
# They differ only for `connect`, which is a second invocation of Stufe 5.
VARIANT="${1:-}"
shift || true
case "$VARIANT" in
  stufe3)  STUFE=stufe3; LEVEL=Stufe3 ;;
  stufe5)  STUFE=stufe5; LEVEL=Stufe5 ;;
  connect) STUFE=stufe5; LEVEL=Stufe5 ;;
  *) die "usage: 60-run-tests.sh <stufe3|stufe5|connect> [--roles=<names>]" ;;
esac

# --roles overrides ISIK_ROLES for this one invocation and nothing else. It does
# not change which scenarios execute - see the Akteur/Rolle section of
# .env.example for why one complete run is executed and attributed afterwards -
# only which Akteur(e) the results are read against, which decides which findings
# are blocking and how the gap analysis is partitioned.
#
# Held in a variable distinct from ISIK_ROLES so that the run record can state
# that the value came from the command line rather than the file: a report whose
# role assumption cannot be traced to whoever made it is not evidence of
# anything. load_env() is called below and would overwrite an exported ISIK_ROLES
# with the file's value, which is the same defect the CONFIG_OVERRIDABLE comment
# in lib.sh describes.
ROLES_CLI=''
ROLES_FROM_CLI=false
while (( $# )); do
  case "$1" in
    --roles=*) ROLES_CLI="${1#--roles=}"; ROLES_FROM_CLI=true ;;
    --roles)
      # Checked before shifting, not after. `shift` on the last argument
      # succeeds and leaves $1 unset, so a trailing bare `--roles` would be read
      # as an empty selection - which is a valid value meaning "every Akteur" -
      # and the round would silently measure something other than what was
      # asked for.
      (( $# >= 2 )) || die "--roles needs a value, for example
      --roles=BasisServerAkteur     one Akteur
      --roles=all                   every Akteur, stated explicitly
  'make roles' lists every name. To mean the default, leave --roles off."
      ROLES_CLI="$2"; ROLES_FROM_CLI=true; shift ;;
    *) die "60-run-tests.sh: unknown argument '$1'
  usage: 60-run-tests.sh <stufe3|stufe5|connect> [--roles=<names>]" ;;
  esac
  shift
done

if [[ "$VARIANT" == connect ]]; then
  step "Running the ISiK ${LEVEL#Stufe} 'Connect' module"
else
  step "Running the ISiK ${LEVEL#Stufe} conformance suite"
fi

load_env
require_var TESTSUITE_IMAGE TESTSUITE_VERSION TESTSUITE_IP IRIS_IP \
            SUT_USER SUT_PASSWORD IRIS_MGMT_USER IRIS_MGMT_PASSWORD

# A level the pinned suite does not carry is refused rather than run. Release 3.0.0
# removed ISiK Level 3, and the suite answers a tag expression that selects no
# scenario with a successful build and an empty report - indistinguishable, in the
# archive, from a level that ran and found nothing. That is the one outcome this
# project must never produce silently, so the refusal is here and not only in the
# Makefile's `test` target, which is one of several ways to reach this script.
case " $(suite_levels_lc) " in
  *" ${STUFE} "*) ;;
  *) die "test suite ${TESTSUITE_VERSION} does not carry ${LEVEL} - it carries $(suite_levels).
  Running it would start a container whose tag expression selects no scenario and
  write an empty report, which cannot be told apart from a level that found nothing." ;;
esac

# The Connect module presupposes an authorization server, a TLS listener and six
# live access tokens, none of which exist in a round that did not ask for them.
# Refused here with the one thing the operator has to change, rather than failing
# forty minutes later on a missing bind-mount source.
#
# Two reasons it can be absent, and they get different messages because they call
# for different actions. A suppression is not something the operator can answer by
# editing CONNECT_ENABLE - the host is too small, or the pinned suite has no such
# module - and saying "set it to true" would send them round a loop that ends back
# here. So the recorded reason and the recorded way out are quoted rather than
# restated: preflight knows which of the two it was, and this stage does not.
if [[ "$VARIANT" == connect ]] && ! connect_enabled; then
  if [[ -f "$CONNECT_SUPPRESSED_FILE" ]]; then
    die "the Connect module was dropped from this round: $(connect_absent_reason).

  'make preflight' recorded that in ${CONNECT_SUPPRESSED_FILE#$REPO_ROOT/}, and asking for this
  invocation explicitly does not change what it measured. It is cleared by
  $(connect_absent_cleared_by), after which 'make up' and 'make tokens' precede this
  invocation.
  The other nine Stufe 5 modules are unaffected and run with 'make test-stufe5'."
  fi
  die "the Connect module cannot run with CONNECT_ENABLE=false.
  It is the only ISiK module that authenticates with a bearer token, so it needs
  the authorization server and the TLS listener that compose/authserver.yml adds.
  Set CONNECT_ENABLE=auto (the default) or true in .env - see its section 7 - and
  run 'make up' again.
  The other nine Stufe 5 modules are unaffected and run with 'make test-stufe5'."
fi

need_cmd docker
need_cmd python3
# For the archive checks in section 4 (`unzip -t`, CRC integrity) and 4b
# (`unzip -Z1`, the outcome-record count). Both are verdict inputs, so a missing
# unzip must stop the round here rather than three hours later.
need_cmd unzip

PROJECT="${COMPOSE_PROJECT_NAME:-isik}"
SERVICE="testsuite-${VARIANT}"
CONTAINER="${PROJECT}-testsuite-${VARIANT}"
VOLUME="${PROJECT}-tiger-report"

# Keyed by variant, not by level: the two Stufe 5 invocations each produce a full
# set of archives, and one must not overwrite the other.
ARCHIVE_DIR="$(run_report_dir)/${VARIANT}"
OFFICIAL_DIR="${ARCHIVE_DIR}/official"
RUN_LOG="${ARCHIVE_DIR}/run.log"
RUN_META="${ARCHIVE_DIR}/run.json"

# Wall-clock ceiling for one level. Generous: Stufe 5 is the larger of the two and
# a cold Maven cache adds several minutes before the first scenario runs.
RUN_TIMEOUT="${TESTSUITE_TIMEOUT:-10800}"

# -----------------------------------------------------------------------------
# 1. Preconditions
# -----------------------------------------------------------------------------
# All checked before the container starts. A run that begins against an
# unseeded endpoint wastes an hour and then reports our own missing test data as
# a wall of IRIS conformance gaps - the one misattribution this project exists to
# avoid.

# One Tiger configuration per level the pinned suite carries. Listing both levels
# literally would fail a 3.x round, which has no Stufe 3 and therefore no
# tiger-isik-stufe3.yaml - see the same guard in 40-up.sh.
tiger_expected=()
for s in $(suite_levels_lc); do
  tiger_expected+=("${RUN_DIR}/tiger/tiger-isik-${s}.yaml")
done
(( ${#tiger_expected[@]} )) || die "suite_levels() named no level for TESTSUITE_VERSION=${TESTSUITE_VERSION:-?}"
# The Connect module's own configuration, which exists only for a round with
# CONNECT_ENABLE=true. Mounted over /app/tiger-isik-stufe5.yaml in the container,
# so the file name differs only here on the host.
if connect_enabled; then
  tiger_expected+=("${RUN_DIR}/tiger/tiger-isik-stufe5-connect.yaml")
fi
for f in "${tiger_expected[@]}" "${RUN_DIR}/testdata"; do
  [[ -e "$f" ]] || die "${f#$REPO_ROOT/} is missing - run 'make up' (scripts/30-render-config.sh renders it)"
done

# The one this invocation uses, named for the diagnostics in section 6: a Tiger
# startup failure is reported against a file, and the file differs per variant.
if [[ "$VARIANT" == connect ]]; then
  TIGER_CONFIG="run/tiger/tiger-isik-stufe5-connect.yaml"
else
  TIGER_CONFIG="run/tiger/tiger-isik-${STUFE}.yaml"
fi

if ! docker inspect "${PROJECT}-iris" --format '{{.State.Status}}' 2>/dev/null | grep -q running; then
  die "the unit under test (${PROJECT}-iris) is not running - run 'make up' first"
fi

SEED_RECORD="${RUN_DIR}/seed/${LEVEL}.json"
[[ -f "$SEED_RECORD" ]] \
  || die "run/seed/${LEVEL}.json is missing - run 'make seed' first.
  The suite seeds nothing: every scenario reads resources that must already exist
  at the IDs its testdata contract names."

# The seed record is the evidence that the corpus is complete and conformant. It
# is inspected rather than trusted, and its verdict is carried into run.json so
# the report says which corpus the run started from.
seed_summary="$(python3 - "$SEED_RECORD" <<'PY' || true
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    rec = json.load(fh)
c = rec["counts"]
bad = c["writeFailed"] + c["readFailed"]
print(json.dumps({
    "resources": len(rec["resources"]),
    "written": c["written"], "readBack": c["readBack"],
    "validated": c["validated"], "validationErrors": c["validationErrors"],
    "validationSkipped": c["validationSkipped"],
    "incomplete": bad,
    "endpoint": rec["baseUrl"],
    "server": rec.get("capability", {}).get("software"),
}))
PY
)"
[[ -n "$seed_summary" ]] || die "run/seed/${LEVEL}.json is not readable as a seed record - re-run 'make seed'"

seed_incomplete="$(printf '%s' "$seed_summary" | python3 -c 'import json,sys; print(json.load(sys.stdin)["incomplete"])')"
seed_invalid="$(printf '%s' "$seed_summary" | python3 -c 'import json,sys; print(json.load(sys.stdin)["validationErrors"])')"

(( seed_incomplete == 0 )) \
  || die "the ${LEVEL} corpus is incomplete: ${seed_incomplete} resource(s) were not written or not readable.
  See run/seed/SEED.txt. Running now would report our missing test data as IRIS gaps."

if (( seed_invalid > 0 )); then
  # Reachable only with SEED_VALIDATE_STRICT=0, which is an explicit operator
  # decision. Not blocked here - blocking would override that decision - but said
  # out loud, and recorded in run.json so the results documentation can qualify
  # the affected scenarios rather than counting them as IRIS gaps.
  warn "${seed_invalid} seeded resource(s) failed \$validate (SEED_VALIDATE_STRICT=0 was set).
  These are TEST DATA defects. Scenarios that read them may fail for reasons that
  are ours, not IRIS's; run.json records this so the analysis can say so."
fi

# --- the Akteur(e) this round's results are read against ---------------------
# Resolved here, before anything long-running starts, for two reasons.
#
# A typo must be cheap. `--roles=BasisServer` - the Akteur is BasisServerAkteur -
# is refused in about a second with the full catalogue, instead of after a
# three-hour run whose reports would then be scoped to nothing.
#
# And the SUT's own CapabilityStatement is captured here, BEFORE the suite runs,
# so the document the declaration test judges is the one the scenarios were
# executed against. /metadata was already being requested at this point in a
# Connect round; only the status code was kept and the body thrown away. The body
# is the evidence: every ISiK Akteur definition requires an implementing system to
# publish `kind = instance`, its software name and version, and the canonical of
# each Rolle it implements in `instantiates`. The official suite never asks
# whether the server says it has the capabilities it was told to have, so without
# this nothing in the round would test it.
#
# Nothing here selects scenarios. The attribution is applied to the results
# afterwards; see the Akteur/Rolle section of .env.example.
step "Resolving the Akteur(e) this round is measured against"

mkdir -p "$ARCHIVE_DIR"
SUT_CAPABILITY_FILE="${ARCHIVE_DIR}/sut-capabilitystatement.json"
SUT_METADATA_URL="$(sut_base_url_host "$STUFE")/metadata"

# Written only if it parses as a JSON object. An HTML error page or an empty body
# stored under this name would be a citation to a document that does not say what
# the report claims it says; the resolver is then told nothing was read, and the
# reports state that the declaration could not be tested.
rm -f "$SUT_CAPABILITY_FILE"
if fhir_response_body "$SUT_METADATA_URL" > "${SUT_CAPABILITY_FILE}.tmp" 2>/dev/null \
   && python3 -c 'import json,sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
if not isinstance(d, dict) or d.get("resourceType") != "CapabilityStatement":
    raise SystemExit(1)' "${SUT_CAPABILITY_FILE}.tmp" 2>/dev/null; then
  mv "${SUT_CAPABILITY_FILE}.tmp" "$SUT_CAPABILITY_FILE"
  log "SUT CapabilityStatement captured from ${SUT_METADATA_URL}"
else
  rm -f "${SUT_CAPABILITY_FILE}.tmp"
  warn "${SUT_METADATA_URL} did not answer with a CapabilityStatement, so this
  round cannot test whether the system under test declares the Rollen it is being
  measured against. The scenario results are unaffected."
fi

# The command line wins over the file for this one invocation, and which of the
# two it was is recorded.
if [[ "$ROLES_FROM_CLI" == true ]]; then
  ROLES_SPEC="$ROLES_CLI"
  ROLES_SOURCE="command line (--roles)"
  log "override: ISIK_ROLES=${ROLES_SPEC:-(empty)} (${ENV_LOADED_FROM#$REPO_ROOT/} says ${ISIK_ROLES:-unset})"
else
  ROLES_SPEC="${ISIK_ROLES:-}"
  if [[ -n "$ROLES_SPEC" ]]; then
    ROLES_SOURCE="ISIK_ROLES in ${ENV_LOADED_FROM#$REPO_ROOT/}"
  else
    ROLES_SOURCE="unset - every Akteur the loaded ISiK packages define"
  fi
fi

ROLE_SELECTION_FILE="${ARCHIVE_DIR}/role-selection.json"
role_args=(--roles "$ROLES_SPEC" --suite-version "${TESTSUITE_VERSION}" --json)
if [[ -f "$SUT_CAPABILITY_FILE" ]]; then
  role_args+=(--declared-from "$SUT_CAPABILITY_FILE")
fi
python3 "${SCRIPTS_DIR}/lib/role_selection.py" "${role_args[@]}" > "$ROLE_SELECTION_FILE" \
  || die "the role selection could not be resolved - see above.
  Nothing was started. 'make roles' lists every Akteur and Rolle that can be
  named; ISIK_ROLES in .env holds the durable choice and --roles overrides it for
  one run."
log "roles       from ${ROLES_SOURCE}"

# --- preconditions specific to the Connect module ----------------------------
# Three things the other nine modules do not need, each of which fails in a way
# that looks like a conformance finding against the system under test if it is
# not checked here: the authorization server IRIS introspects against, the TLS
# listener a bearer token is only accepted on, and six unexpired tokens in the
# staged test data.
if [[ "$VARIANT" == connect ]]; then
  need_cmd curl
  require_var SUT_TLS_HOST SUT_AUDIENCE

  if ! docker inspect "${PROJECT}-authserver" --format '{{.State.Status}}' 2>/dev/null | grep -q running; then
    die "the authorization server (${PROJECT}-authserver) is not running - run 'make up' first.
  IRIS introspects every presented token against it at request time, so without it
  the whole module would be reported as refused by the system under test."
  fi

  # The TLS listener, as the suite will address it. Checked from the host through
  # the published port, with the name resolved to it rather than put in the URL,
  # so that the certificate is verified against the subjectAltName it was issued
  # for instead of the verification being switched off.
  #
  # HS.FHIRServer.RestHandler.PrelimTokenCheck refuses a bearer token on a
  # connection it does not consider secure, so a round whose :443 virtual host
  # did not come up answers every Connect scenario with a 401 - which reads as
  # "IRIS rejects valid tokens" and is instead a missing listener.
  tls_probe="$(curl --silent --show-error --max-time 20 \
                 --cacert "${RUN_DIR}/tls/ca.crt" \
                 --resolve "${SUT_TLS_HOST}:${SUT_PORT_HTTPS:-52443}:127.0.0.1" \
                 -o /dev/null -w '%{http_code}' \
                 "https://${SUT_TLS_HOST}:${SUT_PORT_HTTPS:-52443}${FHIR_BASE_STUFE5}/metadata" \
                 2>/tmp/.isik-tls-probe.$$ || true)"
  tls_error="$(tr -d '\n' </tmp/.isik-tls-probe.$$ 2>/dev/null || true)"
  rm -f /tmp/.isik-tls-probe.$$
  if [[ -z "$tls_probe" || "$tls_probe" == "000" ]]; then
    die "the TLS endpoint https://${SUT_TLS_HOST}:${SUT_PORT_HTTPS:-52443}${FHIR_BASE_STUFE5} did not answer: ${tls_error:-no response}.
  The FHIR server accepts a bearer token only over a connection it considers
  secure, so every scenario of this module would fail on authorization. Check the
  webgateway container's :443 listener and run/webgateway/isik-vhost-tls.conf."
  fi
  log "TLS endpoint answers HTTP ${tls_probe} (certificate trusted by this round's CA)"

  # The tokens. This also re-reads the authorization server's discovery document
  # and compares its issuer with the one IRIS discovered, so a realm that was
  # re-imported with a different hostname is caught here too.
  #
  # Checked immediately before the run and not at mint time only, because
  # 'make up' re-renders and thereby re-stages run/testdata/ from the official
  # contract (scripts/30-render-config.sh, which that target runs), which
  # restores the placeholder values - a round that rendered after minting would
  # otherwise send the literal string SET-YOUR-TOKEN-HERE as a bearer token.
  step "Checking the staged Connect access tokens"
  "${SCRIPTS_DIR}/55-mint-tokens.sh" --verify \
    || die "the staged Connect access tokens are not usable - see above.
  Re-mint them with 'make tokens' and start this run straight after; a token
  lives ${AS_TOKEN_LIFESPAN:-3600}s. Always render first, then mint."
fi

# --- tag expression ----------------------------------------------------------
# The tag expression decides the scope, and the scope decides whether the run is a
# conformance run at all. Both facts are established here, before anything starts.
#
# The official certification scope of a level is `@<level> and (not @Optional)`,
# as it appears in the upstream pom.xml profile defaults, and it includes the
# Connect module: `@Connect` carries no `@Optional`, so the 32 Connect cases are
# selected by it and were part of every round taken so far. CONNECT_ENABLE does
# not change that expression - see the header for why the Stufe 5 archive stays
# the complete one - so the defaults below are the same in both configurations.
#
# `@Stufe5 and @Connect and (not @Optional)` for the connect variant is a subset
# of the level's official scope, not a different scope: it selects the module
# with upstream's own documented tag and keeps upstream's `(not @Optional)`, so
# no case runs that a complete run would not also have run.
case "$VARIANT" in
  stufe3)
    DEFAULT_TAGS="@Stufe3 and (not @Optional)"
    TESTS_TO_RUN="${TESTS_TO_RUN_STUFE3:-$DEFAULT_TAGS}" ;;
  stufe5)
    DEFAULT_TAGS="@Stufe5 and (not @Optional)"
    TESTS_TO_RUN="${TESTS_TO_RUN_STUFE5:-$DEFAULT_TAGS}" ;;
  connect)
    DEFAULT_TAGS="@Stufe5 and @Connect and (not @Optional)"
    TESTS_TO_RUN="${TESTS_TO_RUN_CONNECT:-$DEFAULT_TAGS}" ;;
esac

# A tag expression that does not name this level selects nothing, and the symptom
# is a report full of zeroes with no error anywhere - so it is a hard stop rather
# than a warning.
WANT_TAG="@${LEVEL}"
[[ "$TESTS_TO_RUN" == *"$WANT_TAG"* ]] \
  || die "TESTS_TO_RUN_${VARIANT^^} is '${TESTS_TO_RUN}' but does not mention ${WANT_TAG}.
  Maven would run the ${STUFE} profile while the tag filter selected nothing, and
  the report would be empty with no error reported anywhere."

# The official certification scope of the level, and the two restrictions of it
# this rig has a name for. Only the official scope itself yields the archive the
# Bestaetigungsverfahren asks for; the other two are deliberate restrictions, and
# anything else is a debugging run.
OFFICIAL_SCOPE="${WANT_TAG} and (not @Optional)"
SCOPE_WITHOUT_CONNECT="${WANT_TAG} and (not @Optional) and (not @Connect)"
SCOPE_CONNECT_ONLY="${WANT_TAG} and @Connect and (not @Optional)"

case "$TESTS_TO_RUN" in
  "$OFFICIAL_SCOPE")        SCOPE_PARTITION=complete ;;
  "$SCOPE_WITHOUT_CONNECT") SCOPE_PARTITION=without-connect ;;
  "$SCOPE_CONNECT_ONLY")    SCOPE_PARTITION=connect-only ;;
  *)                        SCOPE_PARTITION=narrowed ;;
esac

# conformanceScope says one thing only: whether THIS archive is the level's
# official certification scope. A restricted run is not, however deliberate - the
# submission form takes one test-report.zip per level - and scopePartition is
# what tells a deliberate restriction apart from a debugging run.
if [[ "$SCOPE_PARTITION" == complete ]]; then
  CONFORMANCE_SCOPE=true
else
  CONFORMANCE_SCOPE=false
fi

# One line for the summary block below, so the operator reads what this archive
# will and will not cover next to the rest of the round's identity.
case "$SCOPE_PARTITION" in
  complete)
    SCOPE_NOTE="the official certification scope of ${LEVEL}" ;;
  without-connect)
    SCOPE_NOTE="the official ${LEVEL} scope minus the Connect module"
    warn "TESTS_TO_RUN excludes @Connect, so 32 mandatory cases of ${LEVEL} do not
  run in this invocation. The archive is therefore not the level's official scope
  and run.json records conformanceScope: false, scopePartition: without-connect.
  'make test-stufe5' runs the complete scope; the restriction is only useful for
  re-running the other nine modules while working on something else." ;;
  connect-only)
    SCOPE_NOTE="the Connect module of ${LEVEL} only, with this round's bearer tokens"
    log "this is the Connect module's own invocation: a subset of the official
  ${LEVEL} scope selected with upstream's @Connect tag, run with real access
  tokens against the TLS endpoint. It is additional evidence and not the
  submission artefact - that is the complete-scope archive of 'make test-stufe5',
  whose Connect cases this one supersedes. run.json records scopePartition:
  connect-only and conformanceScope: false accordingly." ;;
  narrowed)
    SCOPE_NOTE="NOT a conformance scope - a debugging run"
    warn "TESTS_TO_RUN is '${TESTS_TO_RUN}', which is neither the official scope
  '${OFFICIAL_SCOPE}' nor one of the two restrictions this rig knows by name.
  This run is a DEBUGGING run: its report is not a conformance result and must not
  be submitted for the Bestaetigungsverfahren. run.json records conformanceScope:
  false and the generated documentation states it." ;;
esac

# --- the endpoint this invocation addresses ----------------------------------
# The Connect module addresses the TLS listener; the other nine keep addressing
# :80 exactly as they always have. Both URLs therefore appear in a Connect
# round's evidence, and each archive states which one its scenarios used.
#
# The from-the-host form of the TLS URL is assembled here rather than in lib.sh
# because it is only ever read by a human: SUT_TLS_HOST is the name the
# certificate was issued for and is not in DNS, so a request from the host has to
# resolve it to 127.0.0.1 itself (curl --resolve, or /etc/hosts).
if [[ "$VARIANT" == connect ]]; then
  SUT_URL="$(sut_base_url_tls "$STUFE")"
  SUT_URL_HOST="https://${SUT_TLS_HOST}:${SUT_PORT_HTTPS:-52443}${FHIR_BASE_STUFE5}"
else
  SUT_URL="$(sut_base_url "$STUFE")"
  SUT_URL_HOST="$(sut_base_url_host "$STUFE")"
fi

mkdir -p "$OFFICIAL_DIR"

log "run id      $(run_id)"
log "level       ISiK ${LEVEL#Stufe} (Maven profile ${STUFE})"
log "tags        ${TESTS_TO_RUN}"
log "scope       ${SCOPE_NOTE}"
log "roles       $(python3 -c '
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
ak = ", ".join(a["id"] for a in d["akteure"]) or "none"
if len(d["akteure"]) > 3:
    ak = str(len(d["akteure"])) + " Akteure (all of them)"
ro = ", ".join(r["id"] for r in d["rollenNamedDirectly"])
print(ak + (" + " + ro if ro else "")
      + "  [" + d["provenance"] + "]")' "$ROLE_SELECTION_FILE")"
log "SUT         ${SUT_URL}"
log "suite       ${TESTSUITE_IMAGE}:${TESTSUITE_VERSION}"
log "corpus      $(printf '%s' "$seed_summary" | python3 -c '
import json, sys
# Values into locals first: a backslash inside an f-string expression is a syntax
# error before Python 3.12, and the deployment host may be older than that.
d = json.load(sys.stdin)
print(str(d["resources"]) + " resources seeded, " + str(d["validated"]) + " validated")')"
log "archive     ${ARCHIVE_DIR#$REPO_ROOT/}"

# -----------------------------------------------------------------------------
# 2. Clear the way
# -----------------------------------------------------------------------------
# An exited container still holds its network endpoint until it is removed, and
# all four test suite services share one static address, so a container left
# behind by an earlier invocation or an interrupted round makes `compose up` fail
# with "Address already in use". Removing them here is safe because each
# invocation's archives are lifted out before this script returns.
for stale in "${PROJECT}-testsuite-stufe3" "${PROJECT}-testsuite-stufe5" \
             "${PROJECT}-testsuite-connect" "${PROJECT}-testsuite-manual"; do
  if docker inspect "$stale" >/dev/null 2>&1; then
    log "removing the previous test suite container ${stale}"
    docker rm -f "$stale" >/dev/null 2>&1 || true
  fi
done

# The report volume is emptied here, as root, instead of relying on the image
# entrypoint's `rm -rf $REPORT_DIR/*`.
#
# That rm runs as the image's own user, and the two suite versions this project
# runs do not share one: the 2.7.0 image runs as root, the 3.0.9 image as an
# unprivileged user. A volume last written under 2.7.0 therefore holds
# root-owned files in a directory an unprivileged 3.0.9 run can neither unlink
# nor write, so BOTH halves of the entrypoint fail - the clear at the start and
# the `mv` of the new archives at the end - and each failure prints one line
# into a log tens of thousands of lines long. The run then completes normally
# and leaves the PREVIOUS run's archives in place, which section 4 copies out
# and section 4b certifies as intact, because a stale report is a valid report.
# That happened on 2026-11-11 to run-20261111T105824Z, whose archive carried the
# Stufe 5 report of the 2.7.0 round that preceded it.
#
# Clearing as root makes the volume's prior ownership irrelevant, and the
# directory is left group- and world-writable so the next run's user can write
# its archives into it whichever image that run uses. The freshness assertion in
# section 4a is the check that this worked; this is only the remedy.
step "Emptying the report volume"
if docker run --rm --user 0:0 -v "${VOLUME}:/report" \
     --entrypoint sh "${TESTSUITE_IMAGE}:${TESTSUITE_VERSION}" \
     -c 'rm -rf /report/* /report/.[!.]* /report/..?* 2>/dev/null; chmod 0777 /report; ls -A /report' \
     >/tmp/.isik-report-volume.$$ 2>&1; then
  if [[ -s /tmp/.isik-report-volume.$$ ]]; then
    warn "the report volume ${VOLUME} is not empty after clearing it:
  $(tr '\n' ' ' </tmp/.isik-report-volume.$$)
  The run continues, and the freshness check after it will fail if these files
  are what ends up being archived."
  else
    log "report volume ${VOLUME} is empty"
  fi
else
  warn "could not empty the report volume ${VOLUME}:
  $(tr '\n' ' ' </tmp/.isik-report-volume.$$)
  The run continues; the freshness check after it is what decides whether the
  archive belongs to this run."
fi
rm -f /tmp/.isik-report-volume.$$

# -----------------------------------------------------------------------------
# 3. Run
# -----------------------------------------------------------------------------
# TESTS_TO_RUN is exported so compose resolves it into the service environment.
# Passing it explicitly rather than relying on the compose default keeps one
# source of truth for the value that is also written into run.json.
case "$VARIANT" in
  stufe3)  export TESTS_TO_RUN_STUFE3="$TESTS_TO_RUN" ;;
  stufe5)  export TESTS_TO_RUN_STUFE5="$TESTS_TO_RUN" ;;
  connect) export TESTS_TO_RUN_CONNECT="$TESTS_TO_RUN" ;;
esac

STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
started_epoch="$(date +%s)"

step "Starting ${CONTAINER}"
compose --profile "$VARIANT" up -d "$SERVICE" \
  || die "could not start ${CONTAINER} - see the output above.
  If compose reports the address is in use, remove leftover containers with
  'docker rm -f ${PROJECT}-testsuite-stufe3 ${PROJECT}-testsuite-stufe5 ${PROJECT}-testsuite-connect'."

# The container's output is the primary human-readable record of the run and the
# only place a Tiger startup failure is explained, so it is captured in full from
# the start. Streamed to a file rather than to the terminal: this runs for up to
# three hours, usually detached, and the file is what gets archived.
docker logs -f "$CONTAINER" >"$RUN_LOG" 2>&1 &
LOG_PID=$!
# shellcheck disable=SC2064  # LOG_PID must be expanded now, not at trap time
trap "kill ${LOG_PID} 2>/dev/null || true" EXIT

log "streaming the container log to ${RUN_LOG#$REPO_ROOT/}"
log "follow it with: tail -F ${RUN_LOG#$REPO_ROOT/}"
log "Tiger WorkflowUI: http://localhost:${TESTSUITE_PORT_WORKFLOW_UI:-9010}"

step "Waiting for the run to finish (expect tens of minutes)"

TIMED_OUT=false
EXIT_CODE=''
last_report=0
POLL_INTERVAL=15
# Set once if the scenario JVM runs out of heap. Reported, not acted on - see the
# progress block below for why this warns instead of aborting.
OOM_SEEN=false
# How often to print a progress line. The wait is long and silent; without this a
# healthy run is indistinguishable from a hung one on a remote host.
REPORT_INTERVAL=120

while :; do
  now="$(date +%s)"
  elapsed=$(( now - started_epoch ))

  state="$(docker inspect "$CONTAINER" --format '{{.State.Status}}' 2>/dev/null || echo gone)"
  case "$state" in
    exited|dead)
      EXIT_CODE="$(docker inspect "$CONTAINER" --format '{{.State.ExitCode}}' 2>/dev/null || echo '?')"
      ok "the suite finished after $(( elapsed / 60 ))m $(( elapsed % 60 ))s (container exit ${EXIT_CODE})"
      break ;;
    gone)
      # Removed from underneath us. The report volume survives - it is named - so
      # the archive step can still succeed, and that is worth attempting rather
      # than failing outright.
      warn "container ${CONTAINER} disappeared; attempting to archive from the report volume anyway"
      EXIT_CODE='gone'
      break ;;
  esac

  if (( elapsed > RUN_TIMEOUT )); then
    TIMED_OUT=true
    warn "exceeded TESTSUITE_TIMEOUT=${RUN_TIMEOUT}s after $(( elapsed / 60 )) minutes"
    # `docker stop` sends SIGTERM and waits out stop_grace_period (120s in
    # compose/testsuite.yml). Maven may still write the archives if it happens to
    # be in post-integration-test; if it is not, there will be no archive at all,
    # because the zips are assembled at the end rather than incrementally.
    warn "stopping the container gracefully - the report is assembled at the END of a run, so a killed run usually yields no archive"
    docker stop -t 150 "$CONTAINER" >/dev/null 2>&1 || true
    EXIT_CODE="$(docker inspect "$CONTAINER" --format '{{.State.ExitCode}}' 2>/dev/null || echo '?')"
    break
  fi

  if (( elapsed - last_report >= REPORT_INTERVAL )); then
    last_report=$elapsed
    # The last non-empty log line: version-independent, and enough to tell a run
    # that is progressing from one that has stopped saying anything. Truncated so
    # a Maven stack trace does not swamp the progress log.
    tail_line="$(grep -v '^[[:space:]]*$' "$RUN_LOG" 2>/dev/null | tail -n1 | cut -c1-140 || true)"
    log "[$(printf '%3d' $(( elapsed / 60 )))m] $(wc -l <"$RUN_LOG" | tr -d ' ') log lines | ${tail_line}"

    # Heap exhaustion in the scenario JVM, said out loud the first time it appears.
    #
    # This is the one failure mode the progress line above cannot convey. When the
    # heap fills, Tiger's Rbel parser threads die and every subsequent scenario
    # blocks for the full 100-second parse timeout in
    # RbelMessageHistory.waitForGivenMessagesToBeParsed. The log keeps growing and
    # the tail line keeps changing, so the run looks healthy - it is simply ~25x
    # too slow to finish, and it will hit TESTSUITE_TIMEOUT, which yields no
    # archive at all. Measured on the lab host at ~600 of Stufe 5's 895 cases.
    #
    # Warn rather than abort: the operator may still prefer a partial run, and
    # aborting a conformance run on a log pattern is a decision this script should
    # not take on its own. What it must not do is stay silent for the hours it
    # takes the timeout to arrive.
    if [[ "$OOM_SEEN" == false ]] && grep -q 'OutOfMemoryError' "$RUN_LOG" 2>/dev/null; then
      OOM_SEEN=true
      warn "OutOfMemoryError in the scenario JVM. This run will not finish in time: Tiger's Rbel parser threads are dead, so every remaining scenario will burn a 100-second parse timeout and the run will hit TESTSUITE_TIMEOUT, which produces NO archive."
      warn "remedy: stop this run, raise TESTSUITE_HEAP_MAX (currently '${TESTSUITE_HEAP_MAX:-unset, i.e. the JVM default of 1/4 of host RAM}') in .env, and run this level again. See .env.example for the measurement."
    fi
  fi

  sleep "$POLL_INTERVAL"
done

kill "$LOG_PID" 2>/dev/null || true
trap - EXIT
# A short settle: `docker logs -f` exits on its own when the container stops, but
# the last few lines can still be in flight, and those lines are the ones that say
# where Maven moved the archives.
sleep 2

FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
DURATION=$(( $(date +%s) - started_epoch ))

# -----------------------------------------------------------------------------
# 3c. The bearer tokens out of the container log
# -----------------------------------------------------------------------------
# A Connect run presents a token on every request, and Serenity logs each
# request as a reproducible `cURL:` line - 18 of them in the first measured
# round, each carrying a live token. Done here, as soon as the container has
# exited and before the log is read by anything else: the run is over, so no
# step after this one needs the value, and every later copy of the file is
# therefore already redacted.
#
# The log stays the container's output otherwise. What replaces a token is the
# test-data key it was staged for plus its SHA-256, which tells the reader of a
# failing exchange which scope was presented - the question the exchange raises.
if [[ "$VARIANT" == connect ]] && [[ -f "$RUN_LOG" ]]; then
  step "Redacting the access tokens from the container log"
  python3 "${SCRIPTS_DIR}/lib/redact_credentials.py" rewrite "$RUN_LOG" \
    --connect-yaml "${RUN_DIR}/testdata/Stufe5/connect.yaml" \
    || die "could not redact ${RUN_LOG#$REPO_ROOT/}, which holds this round's
  access tokens verbatim. The run itself completed and its archives are in
  ${OFFICIAL_DIR#$REPO_ROOT/}; the log must not be published as it stands."
fi

# -----------------------------------------------------------------------------
# 4. Archive the report, verbatim
# -----------------------------------------------------------------------------
# Immediately, and before anything else runs: the next container start wipes
# $REPORT_DIR. The bytes are copied unmodified - the archives are the artefact the
# Bestaetigungsverfahren is based on, and nothing here may touch them.
step "Archiving the official report"

# Primary route: docker cp resolves the container's mount points, so it reaches
# into the named volume even though the container has exited.
if docker cp "${CONTAINER}:/app/report/." "${OFFICIAL_DIR}/" 2>/dev/null; then
  log "copied /app/report from ${CONTAINER}"
else
  # Fallback for a container that no longer exists, or a docker version that
  # declines to cp from a stopped container's volume. A throwaway container is
  # created (never started) with the report volume attached, purely as a handle
  # for docker cp. The test suite image is used because it is certainly present
  # locally - pulling anything else here could fail on an air-gapped host.
  warn "docker cp from ${CONTAINER} failed; reading the report volume directly"
  helper="$(docker create -v "${VOLUME}:/report" \
      --entrypoint /bin/true "${TESTSUITE_IMAGE}:${TESTSUITE_VERSION}" 2>/dev/null || true)"
  if [[ -n "$helper" ]]; then
    docker cp "${helper}:/report/." "${OFFICIAL_DIR}/" 2>/dev/null \
      || warn "could not read the report volume ${VOLUME} either"
    docker rm -f "$helper" >/dev/null 2>&1 || true
  else
    warn "could not create a helper container to read ${VOLUME}"
  fi
fi

# -----------------------------------------------------------------------------
# 4a. Does the archive belong to THIS run?
# -----------------------------------------------------------------------------
# An archive copied out of the report volume is only evidence of this run if this
# run wrote it. The entrypoint's `mv` into $REPORT_DIR can fail - see section 2
# for the ownership reason - and when it does, the volume still holds the
# previous run's archives: same names, same shape, intact, and a full level older.
# Everything downstream then reads a report of a different round against this
# round's seeded corpus, which is worse than having no report at all, because the
# mismatch surfaces as conformance findings against the system under test.
#
# The test is the archive's modification time against the moment this run
# started. Maven writes the archives in its post-integration-test phase, at the
# very end of the run, so a genuine archive is always newer than the start; a
# carried-over one is always older, by at least the duration of a level.
#
# Where the entrypoint's `mv` failed, the archives Maven wrote are still in
# /app/target inside the exited container ($APP_HOME in the image), so the stale copy is replaced
# from there rather than throwing a completed 40-minute run away.
stale_zips=()
shopt -s nullglob
for z in "${OFFICIAL_DIR}"/*.zip; do
  if [[ "$(stat -c %Y "$z")" -lt "$started_epoch" ]]; then
    stale_zips+=("$(basename "$z")")
  fi
done
shopt -u nullglob

if (( ${#stale_zips[@]} > 0 )); then
  warn "the report volume held an archive older than this run: ${stale_zips[*]}
  The suite's entrypoint could not move this run's archives into ${VOLUME}.
  Recovering them from ${CONTAINER}:/app/target instead."
  if docker cp "${CONTAINER}:/app/target" - 2>/dev/null \
       | tar -x -C "$OFFICIAL_DIR" --strip-components=1 --wildcards \
             'target/*report*.zip' 2>/dev/null; then
    log "recovered the archives Maven wrote from ${CONTAINER}"
  else
    warn "could not read /app/target from ${CONTAINER}"
  fi
  # Re-check. A recovery that did not replace every stale archive leaves a
  # mixture of two rounds in one directory, which must stop the round.
  still=()
  shopt -s nullglob
  for z in "${OFFICIAL_DIR}"/*.zip; do
    if [[ "$(stat -c %Y "$z")" -lt "$started_epoch" ]]; then
      still+=("$(basename "$z")")
    fi
  done
  shopt -u nullglob
  if (( ${#still[@]} > 0 )); then
    die "the archive in ${ARCHIVE_DIR#$REPO_ROOT/}/official does not belong to this run: ${still[*]}
  These files predate ${STARTED_AT}, so they are a previous round's report, and
  recovery from the container did not replace them. Nothing has been deleted;
  the scenarios ran and the container log in run.log is this run's. To salvage
  the run, copy \$APP_HOME/target/*report.zip out of ${CONTAINER} by hand, then
  re-run 'make report RUN_ID=$(run_id)'. Do not report on what is there now."
  fi
  ok "every archive is newer than this run's start (recovered)"
else
  ok "every archive is newer than this run's start"
fi

# Classify what arrived. The archive names come from the upstream Maven assembly
# descriptors and carry the project version, so they are matched by substring
# rather than by an exact name that a suite release could change.
shopt -s nullglob
zips=("${OFFICIAL_DIR}"/*.zip)
shopt -u nullglob

test_zip=''
debug_zip=''
for z in "${zips[@]}"; do
  case "$(basename "$z")" in
    *test-report*.zip)  test_zip="$z" ;;
    *debug-report*.zip) debug_zip="$z" ;;
  esac
done

for z in "${zips[@]}"; do
  size="$(du -h "$z" | cut -f1)"
  # An archive Maven was still writing when the container stopped is worse than a
  # missing one: it looks like evidence and is not. unzip -t reads the central
  # directory and every entry's CRC, which is exactly the check for that.
  if unzip -t -q "$z" >/dev/null 2>&1; then
    ok "$(basename "$z")  ${size}  (archive intact)"
  else
    warn "$(basename "$z")  ${size}  ** CORRUPT - the run was probably interrupted **"
  fi
done

# Checksums over the archives as received, so the results documentation can cite
# them and an inspector can re-compute them without trusting this script.
if (( ${#zips[@]} > 0 )); then
  ( cd "$OFFICIAL_DIR" && for z in *.zip; do
      printf '%s  %s\n' "$(sha256_of "$z")" "$z"
    done ) >"${OFFICIAL_DIR}/SHA256SUMS"
fi

# -----------------------------------------------------------------------------
# 4b. Did the suite actually run anything?
# -----------------------------------------------------------------------------
# A well-formed archive is not a result. `make test-stufe3` once returned in 21
# seconds with "OK test-report.zip 4.0K (archive intact)" over an archive holding
# nothing but pom.xml: the rendered tiger-isik-stufe3.yaml was mode 0600 and the
# suite container runs as uid 100, so Tiger died reading its own configuration
# before a single scenario started. The entrypoint's `mv` is not conditional on
# Maven having succeeded, so the empty archive was produced, moved, hashed and
# accepted. THAT round is the reason this section exists.
#
# Why the check counts Serenity outcomes rather than reading Maven's verdict:
#
#   - `BUILD FAILURE` cannot be the trigger. The upstream profiles set
#     testFailureIgnore=false, so failsafe's `verify` goal fails the build as soon
#     as one scenario fails - which is the EXPECTED outcome of this project. A run
#     with 400 genuine conformance failures and a run that never started both say
#     BUILD FAILURE.
#
#   - `Tests run: 0` is a real signal but a fragile one: it is one line of one
#     plugin's console output, in a wording that belongs to failsafe rather than to
#     the certification artefact, and a `-ntp` log is not the evidence base.
#
# The archive's own contents are neither. zip-test-report.xml (upstream
# src/test/assembly/) collects exactly three things: unresolvedReports/*.json,
# serenity-summary.html and pom.xml. The first are Serenity's TestOutcome records,
# and the same files results_report.py counts every verdict from. Zero of them
# means the report documents nothing, whatever Maven printed. So the question asked
# here is the same question the analysis will ask, asked early enough to be
# actionable, and answered from the artefact rather than from a log line.
#
# A record is NOT a test case, and the difference is large enough to alarm someone
# who expects otherwise. Serenity writes one record per scenario OR per scenario
# OUTLINE, with an outline's example rows carried inside that record's dataTable and
# each row holding its own verdict. Measured on the first real Stufe 3 round:
#
#     365 plain scenarios + 27 outlines            = 392 records
#     365 plain scenarios + 141 outline example rows = 506 test cases
#
# 506 being exactly the level's expected scope. So this check deliberately tests
# only for ZERO, which is unambiguous, and does not compare the count against an
# expected case count - that comparison belongs to results_report.py, which knows
# how to descend into dataTable. Reading 392 here as "114 cases missing" would be
# wrong.
step "Verifying the archive documents a run"

outcome_count=''
if [[ -n "$test_zip" ]]; then
  # `unzip -Z1` lists the archive without extracting. Counted with grep -c over the
  # listing rather than `unzip -l | tail`, so a filename containing a space or a
  # localised summary line cannot shift the number. || true: grep -c exits 1 on
  # zero matches, which is a legitimate answer here and not an error.
  outcome_count="$(unzip -Z1 "$test_zip" 2>/dev/null \
                     | grep -c -E '(^|/)unresolvedReports/.+\.json$' || true)"
  outcome_count="${outcome_count:-0}"
  log "test-report.zip carries ${outcome_count} Serenity outcome record(s)"

  if (( outcome_count == 0 )); then
    # The two facts that name the cause, quoted from the log rather than guessed.
    # Both were plainly present in the run that motivated this check and unread.
    warn "the archive contains no test outcomes; the log lines that name the cause:"
    grep -n -E 'Tests run:|BUILD FAILURE|\[ERROR\]' "$RUN_LOG" 2>/dev/null \
      | head -n 12 | sed 's/^/    /' >&2 || true
    warn "container log tail:"
    tail -n 20 "$RUN_LOG" 2>/dev/null | sed 's/^/    /' >&2 || true
  fi
fi

# -----------------------------------------------------------------------------
# 5. Record what happened
# -----------------------------------------------------------------------------
# The provenance record for this level. Written whether or not the run produced
# an archive, because a run that produced nothing is itself a fact the round has
# to account for.
step "Recording the run"

# Every value is passed through the environment, not interpolated into the Python
# source. A tag expression contains parentheses and quotes, and a Tiger error
# message can contain anything at all; substituting those into source would be one
# stray quote away from a syntax error in the step that writes the evidence.
M_RUN_ID="$(run_id)" \
M_LEVEL="$LEVEL" M_STUFE="$STUFE" M_VARIANT="$VARIANT" \
M_STARTED="$STARTED_AT" M_FINISHED="$FINISHED_AT" M_DURATION="$DURATION" \
M_TIMED_OUT="$TIMED_OUT" M_EXIT="$EXIT_CODE" \
M_TAGS="$TESTS_TO_RUN" M_OFFICIAL_SCOPE="$OFFICIAL_SCOPE" \
M_CONFORMANCE="$CONFORMANCE_SCOPE" M_PARTITION="$SCOPE_PARTITION" \
M_CONNECT="$(connect_enabled && printf 'true' || printf 'false')" \
M_CONNECT_MODE="$(connect_mode)" \
M_CONNECT_ABSENT_WHY="$(connect_absent_reason)" \
M_ROLE_SELECTION="$ROLE_SELECTION_FILE" \
M_ROLE_SOURCE="$ROLES_SOURCE" \
M_SUT_CAPABILITY="$([[ -f "$SUT_CAPABILITY_FILE" ]] && basename "$SUT_CAPABILITY_FILE" || true)" \
M_SUT_METADATA_URL="$SUT_METADATA_URL" \
M_AS_IMAGE="$([[ -n "${AS_IMAGE:-}" ]] && printf '%s:%s' "$AS_IMAGE" "${AS_VERSION:-}" || true)" \
M_AS_DIGEST="${AS_IMAGE_DIGEST:-}" \
M_AS_ISSUER="$([[ -n "${AS_HOSTNAME:-}" ]] && printf 'https://%s:%s/realms/%s' "$AS_HOSTNAME" "${AS_PORT_HTTPS_INTERNAL:-8443}" "${AS_REALM:-}" || true)" \
M_AS_AUDIENCE="${SUT_AUDIENCE:-}" \
M_SUT_URL="$SUT_URL" M_SUT_URL_HOST="$SUT_URL_HOST" \
M_IRIS_IMAGE="${IRIS_IMAGE}:${IRIS_VERSION}" \
M_IRIS_DIGEST="${IRIS_IMAGE_DIGEST:-}" M_IRIS_BUILD="${IRIS_BUILD_VERSION:-}" \
M_IRIS_VERSION_SOURCE="${IRIS_VERSION_SOURCE:-}" \
M_NAMESPACE="$([[ "$STUFE" == stufe3 ]] && printf '%s' "${IRIS_NS_STUFE3:-}" || printf '%s' "${IRIS_NS_STUFE5:-}")" \
M_SUITE_IMAGE="${TESTSUITE_IMAGE}:${TESTSUITE_VERSION}" \
M_SUITE_DIGEST="${TESTSUITE_IMAGE_DIGEST:-}" M_SUITE_IP="$TESTSUITE_IP" \
M_SUITE_VERSION_SOURCE="${TESTSUITE_VERSION_SOURCE:-}" \
M_SUITE_LATEST="${TESTSUITE_LATEST_AVAILABLE:-}" \
M_SUITE_HEAP="${TESTSUITE_HEAP_MAX:-}" \
M_PACKAGE_SOURCE="${PACKAGE_SOURCE:-refv}" M_MODE="$MODE" \
M_OVERRIDES="${ENV_OVERRIDES:-}" \
M_SUT_USER="$SUT_USER" M_SUT_PASSWORD="$SUT_PASSWORD" \
M_MGMT_USER="$IRIS_MGMT_USER" M_MGMT_PASSWORD="$IRIS_MGMT_PASSWORD" \
M_SEED="$seed_summary" \
M_OFFICIAL_DIR="$OFFICIAL_DIR" \
M_TEST_ZIP="$(basename "${test_zip:-}" 2>/dev/null || true)" \
M_DEBUG_ZIP="$(basename "${debug_zip:-}" 2>/dev/null || true)" \
M_OUTCOMES="${outcome_count:-}" \
python3 - "$RUN_META" <<'PY'
import json
import os
import pathlib
import sys

env = os.environ
official = pathlib.Path(env["M_OFFICIAL_DIR"])

rec = {
    "runId": env["M_RUN_ID"],
    "level": env["M_LEVEL"],
    # Which of the round's invocations this archive is: "stufe3", "stufe5" or
    # "connect". Two of them carry level Stufe5, which is why the archive
    # directory is named after this and not after the level.
    "variant": env["M_VARIANT"],
    "mavenProfile": env["M_STUFE"],
    "startedAt": env["M_STARTED"],
    "finishedAt": env["M_FINISHED"],
    "durationSeconds": int(env["M_DURATION"]),
    "timedOut": env["M_TIMED_OUT"] == "true",
    # Recorded, never acted on: the upstream entrypoint ends in `|| true`, so this
    # is 0 for a run in which every scenario failed.
    "containerExitCode": env["M_EXIT"],
    "testsToRun": env["M_TAGS"],
    "officialScope": env["M_OFFICIAL_SCOPE"],
    # false marks a narrowed, debugging run whose report is not a conformance
    # result. The generated documentation states this explicitly.
    "conformanceScope": env["M_CONFORMANCE"] == "true",
    # How this archive's scope relates to the official scope of the level:
    #
    #   complete         the official scope. The submission artefact.
    #   connect-only     the @Connect module alone, selected with upstream's own
    #                    tag and run with real bearer tokens against the TLS
    #                    endpoint. A subset of the official scope, run a second
    #                    time: additional evidence that SUPERSEDES the Connect
    #                    cases of the round's complete archive, and is not added
    #                    to them.
    #   without-connect  the official scope minus the @Connect module. A
    #                    deliberate restriction, not a submission artefact.
    #   narrowed         none of these - a debugging run.
    #
    # scripts/lib/results_report.py reads this rather than inferring it from the
    # tag expression, so that a restricted archive is never presented as a
    # statement about the whole level.
    "scopePartition": env["M_PARTITION"],
    # The Akteur(e) and Rolle(n) this archive's results are to be read against,
    # and on whose authority. Every report generated from this round states it,
    # because the same scenario failure is blocking for one Akteur and
    # irrelevant to another: an Akteur that imports a Rolle with `MAY` is not
    # required to serve it. `provenance` is the accountability record - whether
    # the scope was selected by the operator, taken from the SUT's own
    # CapabilityStatement, or defaulted to every Akteur - and
    # `declaration.findings` is a conformance result in its own right, against
    # the requirement that an implementing system publish what it implements.
    #
    # The whole resolver output is embedded rather than referenced, so that this
    # file stays the self-contained provenance record it is elsewhere.
    "roleSelection": {
        **json.loads(pathlib.Path(env["M_ROLE_SELECTION"]).read_text(
            encoding="utf-8")),
        # Where the selection came from, in words, since `requested` alone
        # cannot distinguish an empty command-line override from an unset file.
        "source": env["M_ROLE_SOURCE"],
        # The SUT's own CapabilityStatement as fetched BEFORE the scenarios ran,
        # so the document the declaration test judges is the one the round was
        # executed against. null means /metadata did not answer with one, which
        # is itself recorded rather than passed over.
        "declarationSource": env["M_SUT_CAPABILITY"] or None,
        "declarationSourceUrl": env["M_SUT_METADATA_URL"],
    },
    "sut": {
        "baseUrl": env["M_SUT_URL"],
        "baseUrlFromHost": env["M_SUT_URL_HOST"],
        "image": env["M_IRIS_IMAGE"],
        "imageDigest": env["M_IRIS_DIGEST"] or None,
        "irisBuild": env["M_IRIS_BUILD"] or None,
        "namespace": env["M_NAMESPACE"] or None,
        # "pinned" = the version came verbatim from .env, so this round can be
        # re-created from that file. "resolved-latest" = it was the newest tag on
        # the track at resolve time, so the tag has probably moved since and the
        # digest above is the only exact reference to what was tested.
        "versionSource": env["M_IRIS_VERSION_SOURCE"] or None,
    },
    "testTool": {
        "image": env["M_SUITE_IMAGE"],
        "imageDigest": env["M_SUITE_DIGEST"] or None,
        "ip": env["M_SUITE_IP"],
        # -Xmx for the JVM that ran the scenarios, or null for "the JVM decided",
        # which means a quarter of the host's RAM. Recorded because it changes
        # whether a Stufe 5 run can finish at all: too little heap kills Tiger's
        # Rbel parser threads and every later scenario then burns a 100-second
        # parse timeout. A round that ended in a timeout with this null is
        # explained by it. See TESTSUITE_HEAP_MAX in .env.example.
        "scenarioHeapMax": env["M_SUITE_HEAP"] or None,
        # As sut.versionSource, but the expected value here is "pinned": the test
        # definition is not floated by default, because this repository's authored
        # test data is coupled to one release's feature files.
        "versionSource": env["M_SUITE_VERSION_SOURCE"] or None,
        # The newest published release at resolve time. Equal to the tested version
        # on a current round; higher means the pin was behind, which is a fact about
        # the round worth stating rather than a defect. null/"unknown" means GitHub
        # was unreachable, which nothing here depends on.
        "latestAvailable": env["M_SUITE_LATEST"] or None,
    },
    # The authorization server, for a round that ran one. Null otherwise, which
    # is what every round before this capability existed records.
    #
    # It is NOT part of the system under test: ISiK requires the FHIR server to
    # consume tokens issued elsewhere, so this records the issuer whose tokens
    # the SUT was asked to accept - the counterpart of the statement the round
    # makes about that consumption.
    #
    # NO CREDENTIAL APPEARS HERE, deliberately, and unlike the lab credentials
    # below: a bearer token carries the full authority of its scope until it
    # expires, and the client secret mints more of them. What identifies the
    # tokens of this run is the SHA-256 of each one, in the token record named
    # below, together with the issuer, audience and grant recorded here.
    "authorizationServer": {
        "image": env["M_AS_IMAGE"] or None,
        "imageDigest": env["M_AS_DIGEST"] or None,
        "issuer": env["M_AS_ISSUER"] or None,
        "audience": env["M_AS_AUDIENCE"] or None,
        "grant": "client_credentials",
        # Cited at its place in the evidence bundle, not at the place it was
        # written: run/ is deleted by `make clean`, so a record that pointed
        # only there would decay into a dangling citation. 70-collect-report.sh
        # copies the file to this path, and the hashes in it are what the
        # redaction markers in run.log name.
        "tokenRecord": "provenance/tiger-TOKENS.txt",
        "tokenRecordWrittenTo": "run/tiger/TOKENS.txt",
    } if env["M_CONNECT"] == "true" else None,
    # Why the Connect module is or is not part of this round. The 32 @Connect
    # cases are mandatory cases of Stufe 5, so their absence can never be left
    # unexplained: `mode` is what CONNECT_ENABLE asked for (auto, true or false)
    # and `absentReason` is null when the module is present and a sentence when
    # it is not - an operator decision, or a host below the module's hardware
    # floor, which `make preflight` refuses to let pass silently.
    "connect": {
        "mode": env["M_CONNECT_MODE"],
        "deployed": env["M_CONNECT"] == "true",
        "absentReason": env["M_CONNECT_ABSENT_WHY"] or None,
    },
    "packageSource": env["M_PACKAGE_SOURCE"],
    "mode": env["M_MODE"],
    # Run-behaviour settings given on the command line rather than read from the
    # configuration file, as "NAME=value" pairs, or null when there were none.
    # Recorded because otherwise this record and the file would disagree with no
    # way to tell which one the container actually got: re-running one level of a
    # finished round with more heap (TESTSUITE_HEAP_MAX=32g make test-stufe5
    # RUN_ID=<round>) is the documented response to the out-of-memory stall, and
    # the resulting archive has to say that is what happened. Only knobs that
    # describe how a level is run can appear here - never a version or an
    # endpoint, which would let a round test one thing and record another.
    "overrides": env["M_OVERRIDES"] or None,
    # Top level rather than inside "sut", so nothing that already reads "sut"
    # changes shape. Recorded in full on purpose: this is a single-round lab
    # instance, and a verdict in the results analysis has to be reproducible by
    # hand against a rebuilt one. scripts/lib/results_report.py renders this into
    # the "Access credentials" table in section 1.
    "credentials": {
        "_comment": (
            "Recorded on purpose. Single-round lab environment, destroyed after the "
            "results are verified; access is controlled physically and at the network "
            "perimeter, not by these passwords. Each deployment generates its own."
        ),
        "api": {
            "user": env["M_SUT_USER"],
            "password": env["M_SUT_PASSWORD"],
            "scheme": "HTTP Basic",
        },
        "management": {
            "user": env["M_MGMT_USER"],
            "password": env["M_MGMT_PASSWORD"],
            "purpose": "IRIS Management Portal, for the human tester",
        },
    },
    "seed": json.loads(env["M_SEED"]),
    "artefacts": {
        "reportArchives": sorted(p.name for p in official.glob("*.zip")),
        "testReport": env["M_TEST_ZIP"] or None,
        "debugReport": env["M_DEBUG_ZIP"] or None,
        "containerLog": "run.log",
        # How many Serenity TestOutcome records the certification archive carries,
        # counted from its zip listing without extracting (section 4b). Recorded
        # because it is the one number that separates "the SUT failed scenarios"
        # from "the suite never ran a scenario" - Maven's build status cannot,
        # since testFailureIgnore=false makes BUILD FAILURE the expected result of
        # a failing conformance run. null when there is no archive to count.
        "testOutcomeRecords": int(env["M_OUTCOMES"]) if env["M_OUTCOMES"] else None,
        # sha256 over the archives as received. Repeated here so run.json is a
        # self-contained provenance record: SHA256SUMS sits next to the files it
        # describes, which is convenient but not independent of them.
        "sha256": {p.name: None for p in sorted(official.glob("*.zip"))},
    },
}

# Hashed in Python rather than shelling out, so the digests in run.json and in
# SHA256SUMS are computed over the same bytes by the same read.
import hashlib
for name in rec["artefacts"]["sha256"]:
    h = hashlib.sha256()
    with (official / name).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    rec["artefacts"]["sha256"][name] = h.hexdigest()

pathlib.Path(sys.argv[1]).write_text(
    json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

log "wrote ${RUN_META#$REPO_ROOT/}"

# -----------------------------------------------------------------------------
# 6. Verdict
# -----------------------------------------------------------------------------
# A harness error is the absence of evidence, in either of its two forms: no
# certification artefact, or an artefact that documents no run. Scenario failures
# are the expected result and are not this script's business - so nothing here
# looks at whether a scenario passed, only at whether the round produced something
# to analyse. run.json is written before this point either way, because a run that
# produced nothing is itself a fact the round has to account for.
if [[ -z "$test_zip" ]]; then
  warn "container log tail:"
  tail -n 30 "$RUN_LOG" 2>/dev/null | sed 's/^/    /' >&2 || true
  if [[ "$TIMED_OUT" == true ]]; then
    die "no test-report archive was produced: the run was stopped at TESTSUITE_TIMEOUT=${RUN_TIMEOUT}s.
  The archives are assembled by Maven at the END of a run, so an interrupted run
  yields nothing. Raise TESTSUITE_TIMEOUT in .env and run again.
  The container log is kept at ${RUN_LOG#$REPO_ROOT/}."
  fi
  die "no test-report archive was produced by ${CONTAINER}.
  This is a harness error, not a conformance result: even a run in which every
  scenario fails produces test-report.zip. Read ${RUN_LOG#$REPO_ROOT/} - a Tiger
  startup failure (unreachable SUT, unparseable ${TIGER_CONFIG},
  missing testdata file) is the usual cause and is reported there."
fi

# An archive with no outcome records in it. Fatal for the same reason a missing one
# is: there is nothing for `make report` to read, and letting it through would put
# a run that never happened into the evidence bundle as a round with zero findings.
if (( ${outcome_count:-0} == 0 )); then
  die "$(basename "$test_zip") contains no Serenity outcome records - the suite
  produced an archive but never executed a scenario. A harness error, not a
  conformance result.

  The container exits 0 regardless (its entrypoint ends in '|| true') and moves the
  archive regardless, so neither the exit code nor the archive's presence catches
  this; the WARN block above quotes the log lines that name the cause. Note that
  'BUILD FAILURE' alone is NOT the cause - the upstream profiles set
  testFailureIgnore=false, so a run with genuine conformance failures reports it
  too.

  Known causes, in the order worth checking:
    - Tiger could not read ${TIGER_CONFIG}. It is bind-mounted
      into a container running as uid 100, so the file must be world-readable;
      scripts/30-render-config.sh writes 0644 for exactly this reason. The log says
      'AccessDeniedException'. Re-run 'make up' to re-render it.
    - the tag expression selected nothing. TESTS_TO_RUN was '${TESTS_TO_RUN}'.
    - the SUT was unreachable from inside the subnet at ${SUT_URL}.
    - a testdata file the contract names is missing from run/testdata.

  The full log is at ${RUN_LOG#$REPO_ROOT/}; run.json records
  artefacts.testOutcomeRecords: 0."
fi

if [[ -z "$debug_zip" ]]; then
  # Not fatal: the certification artefact is present. But the debug archive is
  # where the request/response bodies and validator messages live, so without it
  # the gap analysis can name the failing scenarios and not much else.
  warn "no debug-report archive was produced. The gap analysis needs it for the
  actual HTTP exchanges and validator output; without it, entries will state the
  expected result and the scenario, but not the response IRIS gave."
fi

# Named by what ran, so that a round's two Stufe 5 invocations are told apart in
# the terminal as well as in the archive.
if [[ "$VARIANT" == connect ]]; then
  WHAT="ISiK ${LEVEL#Stufe} 'Connect' module"
else
  WHAT="ISiK ${LEVEL#Stufe}"
fi

ok "${WHAT} run archived in ${ARCHIVE_DIR#$REPO_ROOT/} (${outcome_count} test outcome records)"
log "the official report is authoritative; 'make report' extracts and cross-references it"
if [[ "$VARIANT" == stufe5 ]] && connect_enabled; then
  log "the Connect module also ran here on the harness's own credential; 'make tokens && make test-connect' runs it with real access tokens"
fi
step "${WHAT} run complete"
