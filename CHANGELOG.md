# Changelog

Versions in this file are the **rig's own**. They are independent of the IRIS
build a deployment tests and of the Gematik suite version it pins — both of those
are recorded per round in `reports/<run-id>/provenance/`, not here. The current
rig version is in [VERSION](VERSION). Dates are ISO 8601 (YYYY-MM-DD).

Scope of this file: what the tooling and the documentation do. **Results of test
rounds are deliberately absent** — see
[what this repository does not contain](README.md#what-this-repository-does-not-contain).

## Unreleased

ISiK states its requirements against a **Rolle** and confirms an **Akteur**. Until
now this rig measured a round and counted its gaps without saying which Akteur the
count was about — and the same failing scenario is a blocking defect for one Akteur
and irrelevant to another, because an Akteur that imports a Rolle with `MAY` is not
required to serve it. This release makes the Akteur an explicit, selectable and
recorded property of every round and every document derived from it. One round is
still executed: the selection changes what the results mean, not what is run.

It also makes the `Connect` module part of a round by default. The module is one of
the ten Stufe 5 is confirmed against, so a round without it is not the level's
official scope, and a default that excluded it made the default round
unsubmittable.

### Added

- **The Akteur/Rolle graph in the attribution index**
  ([gap-analysis/build_index.py](gap-analysis/build_index.py)) — every ISiK
  `CapabilityStatement` classified as an Akteur or a Rolle by whether it imports
  anything, each import edge carried with its
  `ExtensionISiKCapabilityStatementImportsExpectation` (`SHALL`/`MAY`), and every
  indexed feature resolved to the Rollen that require it. For `de.gematik.isik
  5.1.3`: 32 statements, 10 Akteure, 22 Rollen, 50 edges, 48 `SHALL` and 2 `MAY`.
  A Rolle canonical imported but not defined by any loaded package is recorded as
  `dangling` and reported as an index note rather than resolved by guesswork.
- **`ISIK_ROLES` and `--roles`** ([.env.example](.env.example) §3,
  [scripts/lib/role_selection.py](scripts/lib/role_selection.py),
  [scripts/60-run-tests.sh](scripts/60-run-tests.sh)) — the durable choice in
  `.env`, the single-run override on the command line (`make … ROLES=…`), and
  every Akteur the loaded packages define when neither is given. Akteur names,
  Rolle names, canonical URLs and `all` are accepted; the
  `ISiKCapabilityStatement` prefix is optional and matching ignores case and
  punctuation. An unknown name **stops the round before any container starts**,
  with the catalogue on stderr, because a typo must not cost a three-hour run.
- **`make roles`** — the catalogue of every Akteur and Rolle a selection can name,
  with each Akteur's import edges and their expectations.
- **What the pinned suite measures of a chosen scope** (`load_feature_reach()` in
  [scripts/lib/role_selection.py](scripts/lib/role_selection.py)) — carried in
  `role-selection.json`, stated as its own row in every report's role-assumption
  table in both languages, marked against each entry of `make roles`, and warned
  about on stderr before a round starts. A scope is a property of the
  *specification*; what a round measures is a property of the *suite*, and the two
  are not the same set. Under suite 2.7.0 they are far apart: 32 of its 220 feature
  files carry a Rolle, all 32 at Stufe 5, and 2 of the 11 Akteure and 16 of the 23
  Rollen `de.gematik.isik 5.1.2` defines are carried by no feature file at all, as
  are all seven of its statements that no Akteur imports.
  Selecting one of those resolved cleanly and would have produced a report stating
  no gaps **because nothing bore on it** — indistinguishable, to a reader, from
  conformance. Counts are unions and not sums, because a feature may carry several
  Rollen. A selection that reaches nothing at all is warned about separately and in
  those words.
- **`role_selection.py --assumption en|de`** — the role-assumption statement a
  report would carry, as Markdown, for a selection resolved on the spot. Every
  report this rig writes is English, including the one addressed to a German
  inspector, because the submitted archive and the citations into it are; the
  German wording exists for the authored documents in `docs/de/`, and this is how
  an authored paragraph is checked against the generated one instead of
  paraphrasing it.
- **A test of the SUT's own role declaration** (`check_declaration()`) — each ISiK
  Akteur definition requires an implementing system to publish `kind = instance`,
  its software name and version, and the canonical of every Rolle it implements in
  `instantiates`. The official suite checks none of this: it asks the server for
  the capabilities it was told the server has, never whether the server says it
  has them. The SUT's `/metadata` is therefore captured **before** the scenarios
  run, archived as `<variant>/sut-capabilitystatement.json`, and its defects are
  published as `DECL-nnn` findings — deliberately outside the gap count and
  outside the reconciliation, because no scenario of the official report asserts
  them.
- **One gap analysis per Akteur** ([gap-analysis/gap_report.py](gap-analysis/gap_report.py))
  — `GAP-ANALYSIS-<Akteur>.md` and `gap-analysis-<Akteur>.json` beside the
  consolidated pair, one per Akteur the round was read against, written only when
  two or more scopes exist. The same entries under the same `GAP-nnn` ids, weighed
  by each Akteur's *own* import edges rather than by the selection's union. Four
  verdicts — `blocking`, `optional`, `unattributed`, `outside` — which are
  asserted to partition the round, so the scoped counts are auditable against the
  round's total. `excludedGaps` names by id what a scoped document leaves out.
- **A `make check` gate on the census the attribution rests on**
  ([scripts/lib/role_census.py](scripts/lib/role_census.py), §5c) — the pinned
  shape of `de.gematik.isik 5.1.3` (32 statements, 10 Akteure, 22 Rollen, 50
  edges, 48 `SHALL`, 2 `MAY`, both named in full, and each Akteur's own import
  count) and of suite 3.0.9 (203 features, 15 carrying no Rolle, 12 carrying more
  than one, 546 selections over the 188 that do), asserted against a built index.
  The graph is upstream's, so a renamed Rolle or a dropped `_imports` expectation
  would otherwise change every scoped verdict silently — a missing expectation
  reads as "unstated" and a renamed Rolle as `dangling`, both recorded, neither
  failing anything. A mismatch is reported as "re-measure before relying on a
  scoped report", not as a defect of either side. An index that predates the
  graph, or a host that has not run `make packages`, skips.
- **`documents` in `gap-analysis.json`** — every file of the set, named by the
  generator before it writes any of them, so
  [scripts/80-gap-report.sh](scripts/80-gap-report.sh) knows exactly what to
  credential-scan and record in `analysis/MANIFEST.txt`. A scoped report left
  behind by an earlier round with a different selection is reported, not silently
  certified as part of this one and not deleted.

### Changed

- **The scenario heap is a property of the pinned suite, and a round configured
  below it is now refused** (`suite_min_heap_gib()` in
  [scripts/lib.sh](scripts/lib.sh), [scripts/00-preflight.sh](scripts/00-preflight.sh)
  §10, [.env.example](.env.example)). Measured, on the same 16 vCPU / 62 GiB host:
  suite **3.0.9**'s Stufe 5 — 1 233 cases against 2.7.0's 895 — exhausts
  `TESTSUITE_HEAP_MAX=16g`, the value 2.7.0 completes inside. Progress fell from
  ~1 600 to ~40 log lines per two-minute interval, the first `OutOfMemoryError`
  appeared **42 minutes** in carrying an Rbel frame
  (`AbstractJacksonConverter.convertArray`), and the level was stopped at 48
  minutes; relaunched at **32g** under the same `RUN_ID` it executed all 1 233
  cases in **2 407 s** with zero `OutOfMemoryError`, the `Connect` variant taking a
  further 108 s. No value between 16g and 32g has been run on either suite, so 16g
  is the largest value *known to fail* on 3.0.9 rather than a near miss. The two
  measured values now live in one function, `make preflight` **stops** a round whose
  heap is below the one that applies — the cost of learning it the other way is the
  level, since a timed-out run produces no archive — and the RAM floor it warns at
  is derived from the same number instead of restated: the heap plus about 8 GiB
  for IRIS, the Web Gateway and the host, plus 2 GiB for a `Connect` round. That
  reproduces the 24 and 26 GiB this script always asked for at 16g, and gives 40
  and 42 at 32g. The shipped default stays `16g`, matching the shipped
  `TESTSUITE_VERSION=2.7.0`; the two settings move together.
- **`CONNECT_ENABLE` is now tri-state and defaults to `auto`**
  ([.env.example](.env.example) §7, [scripts/lib.sh](scripts/lib.sh),
  [scripts/00-preflight.sh](scripts/00-preflight.sh) §11) — `auto` runs the module
  unless the host cannot support it, `true` requires it, `false` excludes it. The
  hardware floor is **the round's own memory floor plus 2 GiB, and 26 GiB of free
  disk** — 42 GiB of RAM with the 3.x suite that is the only generation carrying
  the module — and it is now
  enforced rather than warned about: under `true` the round stops before any
  container starts, naming the shortfall; under `auto` the module is dropped,
  loudly, with the reason recorded in `run/connect-unsupported.json` and carried
  into `run.json` and every report. `make test-connect` is always treated as
  `true`, because naming that invocation is an explicit request.
- **The pinned suite is now part of the same decision**
  ([scripts/00-preflight.sh](scripts/00-preflight.sh) §11) — the `Connect` module
  exists in suite generation **3.x only**, so a round pinning a 2.x
  `TESTSUITE_VERSION` has no `@Connect` case to measure and no Tiger configuration
  here to measure it with. Preflight now applies the hardware rule to that case
  too: `true` stops the round, `auto` drops the module and records why. Without
  this, the new `auto` default on the shipped `.env.example` — which pins 2.7.0 —
  stopped `make up` mid-stage on a missing template, for a decision the operator
  never made. Both suppression records now carry a `cause` field (`hardware`,
  `suite`), and `connect_absent_reason()` / the new `connect_absent_cleared_by()`
  in [scripts/lib.sh](scripts/lib.sh) quote the record instead of asserting a
  cause, so no message claims a memory shortfall for a round that had enough. The
  suite case is logged rather than warned about: a 2.x suite's Stufe 5 scope is
  complete without the module, because that suite carries none of its cases.
- **Every derived document states the role assumption and its provenance** —
  `analysis/results.md` §1 before any count, `GAP-ANALYSIS*.md` §1.1,
  `CASE-EVIDENCE.md` §1.1 and a **Bears on** cell per case. Provenance is one of
  `default-all`, `selected`, `declared`, `selected-and-contradicted`; a
  declaration that contradicts the selection does not override it, because a
  system that omitted a Rolle from `instantiates` would otherwise excuse itself
  from exactly the tests that would have found it missing. All of this wording
  comes from one module in both languages, so the German results presentation and
  the English developer documents cannot drift apart.
- **`run.json` carries `roleSelection`** — the resolver's whole output embedded
  rather than referenced, including the catalogue the names were resolved against,
  so the file stays the self-contained provenance record it is elsewhere.
- Documentation: a new role-selection section in
  [docs/en/06-execution.md](docs/en/06-execution.md), the report set and the
  per-Akteur documents in [docs/en/07-reports.md](docs/en/07-reports.md), the
  `auto` default and the enforced floors in
  [docs/en/08-connect.md](docs/en/08-connect.md),
  [docs/en/02-setup.md](docs/en/02-setup.md), [README.md](README.md) and
  [INSTALL.md](INSTALL.md), and the attribution's own limits — the 15 indexed
  features no Rolle imports, the two `MAY` edges, what an `unattributed` verdict
  does and does not say — in
  [docs/en/09-known-limitations.md](docs/en/09-known-limitations.md).
- German regulatory documentation, written against the generator's own German
  strings rather than translated from the English, so the authored text and the
  generated reports use one wording: the Akteur/Rolle concept, the declaration
  test and the `auto` default in
  [docs/de/01-uebersicht.md](docs/de/01-uebersicht.md), the three pre-start
  substeps and the enforced floor in
  [docs/de/02-bestaetigungsverfahren.md](docs/de/02-bestaetigungsverfahren.md),
  and the role assumption before any count, the documents per Akteur and the
  manifest rule in [docs/de/03-ergebnisse.md](docs/de/03-ergebnisse.md).
- **`remote-lab/` is ignored whole** ([.gitignore](.gitignore)) — the directory an
  operator keeps their own rig's access details in. The private key and the
  licence key dropped beside it were already covered by pattern; the host's
  *address* was not, and it is the part a reader of a tooling repository cannot
  interpret: not a secret, but not reproducible by anyone else either. This is the
  same rule `make check` §8 enforces from the other side when it refuses a tracked
  remote shell invocation.

### Fixed

- **`make check` reported an unrendered Tiger configuration as a broken test-data
  corpus** ([scripts/lib/build_testdata.py](scripts/lib/build_testdata.py),
  [scripts/99-check.sh](scripts/99-check.sh) §5b). The renderer reads this
  project's `zz-upstream-key-defects*.yaml` overlays as the Tiger configuration
  declares them, and only the *rendered* configuration under `run/tiger` was
  accepted — which no tree has before a round is rendered. `make check` renders
  into a temporary tree on purpose, so on a host that had run `make packages` but
  not yet `make up`, every Stufe 3 body carrying `{{data.atc-code-version}}` — a
  key only the Stufe 3 overlay defines, Stufe 5 having its own — rendered as an
  unresolved placeholder. Three checks then failed at once: 49 of 56 resources
  rendered, the Stufe 3 assertion coverage, and four Stufe 3 search criteria
  reported as *matches no seeded resource* because no `Medication` resource
  existed. That is the exact misattribution this rig exists to prevent, in the
  rig's own self-check: an absent prerequisite presented as a defect of the
  corpus. `--suite-config` and `--staged-testdata` now accept either the
  rendered configuration and staged tree of a round, or the `*.yaml.tmpl`
  templates and the authored `testdata/` tree they are produced from; §5b names
  the latter. The two are equivalent by construction, not approximations: an
  overlay's `filename`/`baseKey` pair contains no `@NAME@` placeholder and is
  carried through verbatim, and `30-render-config.sh` stages the file with `cp`.
  The templates are read with `load_basekeys()` from
  [scripts/lib/extract_requirements.py](scripts/lib/extract_requirements.py), the
  same reader the requirement extractor uses, so *loaded under this `baseKey`*
  means one thing across the repository. Verified on the lab against suite 2.7.0:
  Stufe 3 goes from 49 rendered resources and three failures to 56 resources,
  `EXACT 122/122  ELEMENT 194/194  LITERAL 166/166`, and 28/28 reference plus
  33/33 criterion requirements satisfied. A round was never affected —
  `50-seed.sh` runs after `30-render-config.sh` and reads the rendered
  configuration, which is still preferred wherever it exists.
- **A role tag written as the statement's name resolved to nothing, so two
  features were attributed to no Rolle**
  ([gap-analysis/build_index.py](gap-analysis/build_index.py),
  [scripts/lib/role_selection.py](scripts/lib/role_selection.py)). Feature role
  tags were matched against the canonical's last segment and against the same
  without the `ISiKCapabilityStatement` prefix. Suite 2.7.0 tags two features
  `@ISiKCapabilityISiKCapabilityStatementTerminologieRolle`, which is the
  statement's `name` — upstream ships it with the prefix doubled and interleaved,
  so no prefix-stripping reduces it to the canonical's `TerminologieRolle`. Both
  features therefore resolved to nothing: a 2.7.0 round attributed no feature at
  all to the Terminologie Rolle, and every Akteur importing it was reported
  against two fewer features than it requires. The index said so in a note, which
  is why this was found, but a note is not an attribution. A statement's `name`
  is now a third form the resolver accepts, consulted after both canonical forms
  and only where it names exactly one statement; a name that names several
  resolves nothing and the note now distinguishes "matches nothing" from "names
  more than one", which are different problems with different remedies. The same
  name is also accepted from the operator in `ISIK_ROLES` / `--roles`, since the
  catalogue and the published implementation guide both display it, and `make
  roles` now lists the `CapabilityStatement`s no Akteur imports under their own
  heading instead of counting them among the Rollen. Verified against suite
  3.0.9, which tags by canonical throughout: attribution byte-identical, no new
  notes.
- **A round could print two irreconcilable Rollen counts in one document**
  ([gap-analysis/build_index.py](gap-analysis/build_index.py),
  [scripts/lib/role_selection.py](scripts/lib/role_selection.py),
  [scripts/lib/role_census.py](scripts/lib/role_census.py),
  [gap-analysis/gap_report.py](gap-analysis/gap_report.py)). The index's `rollen`
  map holds every non-Akteur `CapabilityStatement` of the loaded packages, which
  is the right structure — a selection has to be able to look one up by
  canonical — but it was also counted as the number of Rollen. Under suite 2.7.0
  the five ISiK Stufe 3 module packages contribute seven statements that import
  nothing and are imported by nothing, because ISiK 3 has no Akteur/Rolle model
  at all. Round 1 therefore published "Akteur/Rolle catalogue (11 Akteure, 30
  Rollen)" and "17 of the 23 Rollen in scope" in the same document, with nothing
  in it to reconcile 30 against 23. A Rolle is now consistently *a statement an
  Akteur imports*: the catalogue row states the imported count and, separately,
  how many further statements no Akteur imports; `build_index.py` lists them
  under `conformance.roleGraph.rollenUnreferenced` with a note naming each;
  `gap-analysis.json` splits the figure into `roleAttribution.rollenInGraph` and
  `rollenUnreferencedInGraph`, so the machine-readable record cannot contradict
  the document generated beside it; and `make check` §5c pins both figures, so a
  statement becoming referenced upstream is caught either way. No verdict changes — the scope was always
  resolved over the imported set, which is where the 23 came from. Verified
  against suite 3.0.9, where 10 + 22 = 32 and nothing is unreferenced: counts
  and `--verify` unchanged.
- **The step-kind census was pinned to one test suite version, so every other
  version reported itself as a broken classification table**
  ([gap-analysis/build_index.py](gap-analysis/build_index.py)). Each entry in
  `STEP_KINDS` carried one `expected` occurrence count, measured on suite 2.7.0.
  A 3.0.9 round therefore drifted on 30 of 30 kinds, and §6.2 of its gap
  analysis printed, above a sound attribution, that "the classification table
  and the feature corpus have diverged, so some categories may be wrong or
  empty". Suite generations are disjoint in scope — 2.x carries ISiK Stufe 3 and
  Stufe 5, 3.x dropped Stufe 3 and added Connect — so no single census can
  describe both. `STEP_KIND_CENSUS` now holds one census per version (2.7.0
  derived from the table, 3.0.9 measured on 203 features / 4583 steps of image
  `sha256:7e15822f06c2`), the round is checked against the census of the version
  it pinned, and a version with no recorded census is **not** compared against
  another's: the index records one note saying so, `stepKindCensus.recorded` is
  `false`, every `expectedOccurrences` is `null` rather than a foreign number,
  and `--verify` fails rather than passing on an assertion it cannot make.
  Verified on the lab: a 3.0.9 round goes from 30 drift notes to none and
  `build_index.py --verify` exits 0.
- **A round that asked for no package parity comparison reported one as missing
  evidence** ([scripts/70-collect-report.sh](scripts/70-collect-report.sh)).
  `vendor/packages/PARITY.txt` and `PARITY-DETAIL.txt` compare the loaded
  package payloads against the ones Simplifier publishes, and
  `20-fetch-packages.sh` writes them on the `PACKAGE_SOURCE=simplifier` route
  only — on any other route there is no second copy of the bytes to compare, and
  it removes a stale pair so none can be read as the round's own. The collector
  copied both unconditionally, so every `refv` round ended with two
  `WARN provenance missing` lines for a comparison it had never asked for. The
  copy is now guarded on the configuration in both directions: on the
  `simplifier` route a missing pair still warns, because there it is this
  round's evidence; on any other route the bundle carries
  `provenance/packages/PARITY-NOT-APPLICABLE.txt`, which states the route, why
  no comparison exists, and that `MANIFEST.txt` records what was loaded by
  sha256 regardless. A guard on the file alone would have silenced the one case
  that matters.
- **The gap analysis explained its unattributed defects with facts of one suite
  version, under every suite version**
  ([gap-analysis/gap_report.py](gap-analysis/gap_report.py)). Both the scoped
  reports (§1.1) and the consolidated one named the Connect and Labor modules as
  the features that carry no role tag. That is true of suite 3.0.9, where 15 of
  203 features are untagged and those two modules account for all of them; it is
  false of suite 2.7.0, where 188 of 220 are untagged, the entire Stufe 3 corpus
  carries no role tag, and no Connect feature exists at all. Both documents now
  read the figure from the round's own role resolution
  (`selection["reach"]`) and keep only the reason, which holds for any pin:
  upstream tags a feature with a Rolle where ISiK states that requirement against
  one, and states the rest in the specification prose or in a support module. The
  counts, the attribution verdicts and the gap list itself were never affected —
  the sentence was prose beside them.

## 1.1.0 — 2026-11-16

The ISiK Stufe 5 module `Connect` is the only one that authenticates for itself,
with an OAuth 2.0 access token read out of the test data, and the only one that
therefore needs an authorization server and a TLS listener. This release makes a
round able to supply both — **off by default**, and without narrowing the official
run.

Everything here is configuration of the system under test of the kind a customer
performs when attaching a FHIR server to an identity provider. No code is written
into the SUT, no extension point is overridden, and token validation, scope
evaluation and compartment filtering remain the product's, on the request path, as
shipped.

### Added

- **`CONNECT_ENABLE`** ([.env.example](.env.example) §7,
  [scripts/lib.sh](scripts/lib.sh)) — one switch deciding which compose files are
  in play, which configuration is rendered, which TLS material is issued and which
  authentication posture the endpoint is left in. Default `false`: a round behaves
  exactly as it did before this feature existed unless asked not to. A value that
  is neither true nor false is rejected rather than guessed.
- **An authorization server as a test instrument**
  ([compose/authserver.yml](compose/authserver.yml),
  [keycloak/realm-isik.json.tmpl](keycloak/realm-isik.json.tmpl)) — Keycloak,
  deliberately not an InterSystems product: a system under test that issues the
  tokens it then validates would make the measurement circular. One client per
  SMART scope, six in all, rendered from the suite's own test-data contract.
- **`make tokens`** ([scripts/55-mint-tokens.sh](scripts/55-mint-tokens.sh),
  [scripts/lib/connect_tokens.py](scripts/lib/connect_tokens.py)) — obtains the six
  access tokens by `client_credentials` and stages each into the test-data key the
  feature files read it from, after proving key-by-key that the staged contract is
  still the release's. `--verify` reports each token's key, scope and remaining
  lifetime. Called immediately before the run, because a token lives an hour and
  seeding takes minutes.
- **`make test-connect`** ([Makefile](Makefile),
  [scripts/60-run-tests.sh](scripts/60-run-tests.sh)) — a second Stufe 5
  invocation, **appended and not substituted**, through its own Tiger
  configuration ([tiger/v3/tiger-isik-stufe5-connect.yaml.tmpl](tiger/v3/tiger-isik-stufe5-connect.yaml.tmpl))
  that carries no `authentication:` block, so the header the feature file sets for
  itself reaches the SUT. Measured on 2026-11-13: run through the ordinary
  configuration the recorded traffic carried no bearer token at all and four of six
  scenarios "passed" on the harness's credential rather than on the token under
  test.
- **A TLS listener** ([scripts/22-make-tls.sh](scripts/22-make-tls.sh),
  [webgateway/isik-vhost-tls.conf.tmpl](webgateway/isik-vhost-tls.conf.tmpl)) —
  the FHIR server evaluates a bearer token only over a connection it considers
  secure, which is correct product behaviour and not switchable. Real TLS from a
  per-round local CA; **no `X-Forwarded-Proto` is set anywhere**. Every certificate's
  subject, issuer, serial, validity, fingerprint and SAN is recorded, private keys
  are not.
- **OAuth 2.0 configuration of the SUT** ([iris/src/ISiK/OAuth.cls](iris/src/ISiK/OAuth.cls),
  [iris/src/ISiK/Setup.cls](iris/src/ISiK/Setup.cls)) — an outbound TLS
  configuration, a server definition obtained by discovery, a resource-server
  client definition, and the expected audience with the endpoint's advertised SMART
  capabilities. `SearchFiltering` is deliberately left at the installer's default,
  so the measurement states what the product does as shipped.
- **Four scope partitions and the supersede rule**
  ([scripts/lib/results_report.py](scripts/lib/results_report.py)) — each `run.json`
  records `scopePartition` (`complete`, `connect-only`, `without-connect`,
  `narrowed`), and for the 32 `Connect` cases the `connect/` verdicts supersede the
  complete run's rather than being summed with them. Totals are recounted from the
  effective set, `measurements[]` stays unmerged, and every case record names the
  archive that measured it in `measuredIn`.
- **Credential withholding**
  ([scripts/lib/redact_credentials.py](scripts/lib/redact_credentials.py)) — the two
  credentials this rig's publish-by-design policy cannot cover: the six access
  tokens, replaced by their test-data key and SHA-256, and the realm's client secret
  and admin password, withheld from the bundle and left only in the live 0600 files.
  Recognised by the shape of the value rather than by a list of what the round
  currently holds, applied before the bundle manifest is computed, and then
  **proved** by a re-scan whose hit is a build failure. `<variant>/official/` is
  exempt: those archives must stay byte-for-byte as the suite wrote them.
- **[docs/en/08-connect.md](docs/en/08-connect.md)** — what the module requires and
  who supplies it, why the authorization server is not part of the system under
  test, why TLS is the product's requirement, the endpoint's two authentication
  postures with the measurement that established which is the installer's own, what
  is configured inside IRIS and what is not, the tokens, why the invocation is
  separate, why the official run is not narrowed, how to run it, and what a result
  does and does not prove.

### Changed

- `provenance/` now also carries `tiger-TLS.txt`, the round's certificate
  inventory. [scripts/22-make-tls.sh](scripts/22-make-tls.sh) stated that a report
  could say which certificates a round used, but the file lived in `run/`, which
  `make clean` deletes — the claim would have decayed with the first teardown.
- `docs/en/08-known-limitations.md` is now
  [docs/en/09-known-limitations.md](docs/en/09-known-limitations.md), with all
  cross-references updated. It gains the deviations a `Connect` round introduces,
  the two kinds of credential a round withholds, and the statement that the
  submitted archive's `Connect` verdicts are not a statement about token handling.
- The documents use `<variant>` where they used `<stufe>`: a bundle directory is
  named after an invocation, not after a level, and a `Connect` round holds two
  Stufe 5 archives.
- [README.md](README.md) and [INSTALL.md](INSTALL.md) state the additional ~1.1 GiB
  a `Connect` round needs, and that **HugePages are not configured by this rig**
  although InterSystems recommends them.
- **The stated minimum host for a round with `CONNECT_ENABLE=true` is 36 GiB of
  RAM**, not 32 GiB. The measured floor for a round without the overlay is 31 GiB,
  so 32 GiB does not clear it once the overlay's ~1.1 GiB is added. The row is
  derived arithmetic and says so: every `Connect` round so far has run on the
  16 vCPU / 64 GiB host. The overlay's other measured costs — 718 MB for the
  authorization-server image, ~60 MB for the second archive, 107 s of wall-clock
  time — are stated with it, in [README.md](README.md#hardware),
  [INSTALL.md](INSTALL.md#2-hardware), [docs/en/08-connect.md](docs/en/08-connect.md#additional-hardware),
  [docs/de/02-bestaetigungsverfahren.md](docs/de/02-bestaetigungsverfahren.md) and
  [.env.example](.env.example).
- [`scripts/00-preflight.sh`](scripts/00-preflight.sh) now follows
  `CONNECT_ENABLE`: it warns below 26 GiB of RAM instead of 24 GiB, and below
  26 GiB of free disk instead of 25 GiB, when the overlay is on. Previously the
  check was overlay-blind, so a host that was sized for the smaller round passed
  silently.
- **The authorization server is now stated, and enforced, as pinned and pulled
  rather than redistributed.** The property always held — `AS_IMAGE` /
  `AS_VERSION` pin `quay.io/keycloak/keycloak:26.4.7`, `make resolve` pulls it
  and records the digest it received, and the only tracked file under
  `keycloak/` is our own `realm-isik.json.tmpl` — but nothing said so in
  [README.md](README.md) and nothing checked it. `make check` now fails if
  `AS_VERSION` is a floating tag rather than a concrete version, or if
  `keycloak/` carries a file that is not a template of ours; the rule is stated
  in README.md's "What this repository does not contain", which gains a fifth
  row, in [docs/en/08-connect.md](docs/en/08-connect.md) and in the German
  deviation table. `AS_IP` joined the addresses that check asserts are private.
- [README.md](README.md) no longer claims a round covers "Stufe 3 and Stufe 5".
  Which levels a round covers follows the pinned suite version — a 2.x suite
  carries both, a 3.x suite carries Stufe 5 only — which is what
  `suite_levels()` has implemented since 3.x support landed. The `Connect`
  paragraph now states the mechanism (a second invocation through a route with no
  `authentication:` block), the supersede rule, and that the switch is read from
  `.env` only.
- The German documents cover the additional procedure step, the fourth container,
  the subset tag expression, the supersede rule and the withheld credentials.

### Not included, by rule

Unchanged from 1.0.0, with one addition: **no access token and no realm secret is
published in a round's evidence bundle.** What is published instead is each token's
SHA-256 together with the scope, issuer, audience and lifetime it was minted with —
enough to prove which credential an exchange presented, and not enough to present
it.

## 1.0.0 — 2026-11-13

First release-style milestone. The rig is intended to be handed to a third party
at this point: everything needed to reproduce a round on a user-supplied IRIS
image is tracked, and everything that is not ours to publish is documented instead
of shipped.

### Added

- **Build from an installation kit.** `make image-from-kit KIT=… SUPERVISOR_REF=…`
  ([scripts/02-build-image-from-kit.sh](scripts/02-build-image-from-kit.sh),
  [kit/Dockerfile.iris](kit/Dockerfile.iris),
  [kit/Dockerfile.webgateway](kit/Dockerfile.webgateway)) builds an IRIS for Health
  image and a matching Web Gateway image from a container installation kit, for the
  case where the build to be tested is published as a kit and not as an image. The
  kit's own metadata is read from the archive rather than supplied by hand, and the
  resulting image carries labels recording the kit file, its sha256 and the fact
  that the image was not published by InterSystems.
- **[kit/README.md](kit/README.md)** — the three supported ways of obtaining the
  unit under test (pull from `containers.intersystems.com`, side-load an image file
  the operator already holds, build from a kit from `downloads.intersystems.com`),
  what a round on each may claim, and the three permitted provenance sources for
  the installer parameters a kit build has to supply.
- **[generated/testsuite-3.0.9/](generated/testsuite-3.0.9/)** — a version-labelled
  snapshot of the rendered Stufe 5 test corpus and the gap-analysis index for suite
  3.0.9, with `SHA256SUMS`, so a reader can inspect and diff the corpus without
  first standing up a deployment. Read by nothing: the live render at `build/` is
  still generated per deployment and still untracked, for the reason given in
  [.gitignore](.gitignore).
- **Release-hygiene checks** in [scripts/99-check.sh](scripts/99-check.sh)
  (section 8, `make check`). Enforced against the git index: no tracked archives,
  licence keys or private keys; no tracked round bundles or generator output; the
  per-deployment paths still ignored; no tracked file above 1 MiB outside
  `generated/`; every `generated/*/SHA256SUMS` verifies; and the example
  configuration pointing only at private-range addresses.
- **Licence-key expectations** in [secrets/README.md](secrets/README.md) — what the
  file is, and the four properties of a key (product, platform family, capacity,
  expiry) that have to match the round. No key is distributed with this repository
  and none is required to read it.

### Changed

- The documentation no longer states conformance figures for any IRIS build.
  Measured counts of the *suite* (executed, asserting and precondition-only cases)
  remain, now labelled with the suite version they were counted on, because they
  are properties of the test suite and are what a denominator has to be chosen
  from. Round citations remain only where they evidence that a defect in this rig
  was real and was fixed.
- `.env.example` and `README.md` no longer name a particular IRIS build or a fixed
  package count as if they were the rig's subject. The rig resolves both from
  whatever the deployment pins.
- [INSTALL.md](INSTALL.md) §5 covers the kit route alongside the registry login and
  side-loading.

### Fixed

- `docs/en/06-execution.md` and `docs/de/01-uebersicht.md` disagreed on the
  direction of the error introduced by computing a success rate over all executed
  cases rather than over the asserting ones, and neither stated a derivation. Both
  now state the provable form: the precondition-only blocks assert nothing and pass
  unconditionally, so a rate over the executed count has an arithmetic floor and is
  therefore too favourable. The asserting count is the only admissible denominator.

### Not included, by rule

IRIS images and kits, the Gematik test suite image, any credential or licence key,
and the working data or reports of test rounds. Each is documented with the
official way to obtain it.

Only the credentials are excluded because they are sensitive. The rest are
excluded because they are **out of scope**: this repository is the instrument, and
a product image is not ours to distribute while a measurement is the operator's to
take. Our own earlier rounds are not confidential, and the commits before this
milestone that carry them are left in place rather than rewritten — they are a
record of one round on one build at one date, not a statement about the build
anybody else is about to test.

## Before 1.0.0

Development history from 2026-08-07, in `git log`. It is not reconstructed here:
those commits predate the scope rule above and several carry round data, so a
changelog entry summarising them would describe a repository this one no longer is.
