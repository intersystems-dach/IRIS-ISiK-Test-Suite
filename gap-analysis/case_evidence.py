#!/usr/bin/env python3
"""Generate the per-case evidence annex of the developer gap analysis.

Audience: an InterSystems IRIS for Health product developer, the same reader
`GAP-ANALYSIS.md` is written for. That document is a work list: one entry per
distinct defect, with the affected scenarios listed but not shown. This document
is its evidence annex and answers, for every failing test case separately, the
four questions a developer asks when they sit down to fix one:

  1. **What input data was used** - the Scenario Outline row, the fixture the step
     read, the request as it reached the SUT, and the request body verbatim.
  2. **What output was expected** - the assertion that failed, word for word, and
     the expectation in FHIR terms as `GAP-ANALYSIS.md` states it.
  3. **What output was received** - the SUT's own response: status line, headers,
     body, plus the FHIRPath evaluation and the assertion error the suite
     recorded.
  4. **How to reproduce it** - the request replayed against the round's own
     endpoint, and the exact commands that recover the full exchange from the
     archived bundle.

Where the material comes from
-----------------------------
Nothing here is authored and nothing is inferred. Every entry is a join over
three files of the round's own bundle:

  * `analysis/results.json`   - which cases failed, and where each one's outcome
                                record lies inside the official archive;
  * `gap-analysis.json`       - what each failure was attributed to, so an entry
                                carries the same gap id, category and expectation
                                as `GAP-ANALYSIS.md` rather than a second opinion;
  * `<variant>/official/test-report.zip` and `<variant>/official/debug-report.zip` -
                                the suite's own record of the exchange.

The archives are read directly, not through an extraction, so this document can be
generated on a machine that has never run the suite. Where an
`official/extracted/` tree is present it is used in preference, because it is the
tree the citations in `analysis/results.md` name.

Both archives are needed. The exchange exists only in `debug-report.zip`; a bundle
carrying `test-report.zip` alone - which is what this project's slim archives
carry - yields a document that states each case's input, expectation and recorded
error but quotes no request and no response, and says so in section 1 rather than
leaving the omission to be inferred.

Which exchange belongs to a case
--------------------------------
A Scenario Outline writes one outcome record for all its examples, so the record
is first narrowed to the example's own step subtree by the label the suite gave it
(`1: <scenario> ({...})`). Inside that subtree the suite attaches an RBelLog - its
traffic dump - to the step that was executing when the log was written. The log is
scoped to the example, and the exchange the assertion was made about is therefore
the last response in it, together with the request that preceded it. A case whose
own log records no message asserts over a response obtained in an *earlier
scenario* of the same feature - Tiger's *current response* is feature-scoped state
- and has no exchange of its own; such cases are reported in section 5 rather than
silently dropped, separately from the cases whose log is merely not in the bundle.

Response bodies are decoded, not re-encoded
-------------------------------------------
The suite renders a message as hex when it did not parse it, which is what happens
to every gzip-encoded response. Such a block is unhexed, split at the header
boundary and the body inflated, so what the entry shows is what the SUT sent. The
headers are left exactly as they arrived, including their original casing.

What is withheld
----------------
Two `Authorization` values, and nothing else.

The `Authorization: Basic ...` header. This laboratory's credentials are generated
per deployment and are documented on purpose in `provenance/CREDENTIALS.md` and in
section 1 of `analysis/results.md`, so withholding them protects nothing - but this
document is the one that gets forwarded to a product organisation, and a document
that travels should not carry a credential in a copy-pasteable form. The
reproduction commands name the two environment variables instead.

A `Connect` round's bearer token, wherever it occurs - including in a step
description, which the test suite logs with the test-data value substituted, so
even a passing step carries one. A token lives one hour; the round records each by
SHA-256 in `provenance/tiger-TOKENS.txt`, which is what the marker points at.

Nothing else is filtered: the request line, every other header and both bodies are
verbatim.

Diffing two rounds
------------------
Entries are keyed and ordered by level, module, feature file, feature line and
example index - never by a sequence number - so an entry that is unchanged between
two rounds is byte-identical between the two documents apart from the per-run
values a response carries anyway (`Date`, `Content-Length`, generated resource
ids). A `diff` of two rounds' `CASE-EVIDENCE.md` therefore shows the cases that
changed and nothing else, which is what makes it usable as a record of what a
release did and did not move.
"""

from __future__ import annotations

import argparse
import binascii
import gzip
import hashlib
import html
import json
import re
import sys
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "gap-analysis"))

# Imported rather than restated. The category titles and the list of categories
# that are not the product's are properties of the gap analysis, and a second copy
# of either is how two documents of one round come to disagree - which has happened
# in this project once already (see NOT_SUT_CATEGORIES in gap_report.py).
from generator_common import (die, load_json, load_json_if_readable,      # noqa: E402
                    md_escape)
from gap_report import (CAT_TITLE, NOT_SUT_CATEGORIES,          # noqa: E402
                        UNRESOLVED_TOKEN, cs_id)

# The role wording, from the module that performs the resolution. This annex
# quotes the assumption rather than deriving one: it documents the cases of a
# round that was measured under one assumption, and a second rendering of it is
# how two documents of one round come to describe different scopes.
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import role_selection as rs  # noqa: E402

# Characters of a body quoted in full. Above this the quote is cut, the number of
# omitted characters and the sha256 of the complete body are stated, and the entry
# names the command that recovers it. Response bodies in this corpus run from a few
# hundred bytes to 1.6 MB (a CapabilityStatement), so an uncapped document would be
# some 20 MB of which 95 % is one resource repeated.
MAX_BODY = 20000

GENERATOR = "gap-analysis/case_evidence.py"

# What the entries say instead of the credential. Not a placeholder the reader has
# to decode: the two names are the variables the reproduction commands use.
REDACTED = "<redacted: see provenance/CREDENTIALS.md>"

# A `Connect` round's bearer token is withheld differently, because it is a
# different kind of credential and because CREDENTIALS.md does not contain it:
# the tokens live for an hour and the round records them by SHA-256 only. The
# reader who needs to know which token an exchange carried gets the hash from
# the record this marker names.
REDACTED_TOKEN = ("<redacted: a Connect access token - "
                  "provenance/tiger-TOKENS.txt identifies it by SHA-256>")

# The three reasons an entry can carry no exchange. They are constants rather than
# literals at the point of use because section 5 counts them: two of the three are
# properties of the test suite and say something about the case, while the third is
# a property of the bundle this document was generated from and says nothing about
# the case at all. Conflating them would let an incomplete bundle read as a run in
# which forty-one cases made no request.
NOTE_LOG_EMPTY = ("the traffic log is present and records no HTTP message: "
                  "this case made no request of its own")
NOTE_LOG_ABSENT = "the traffic log this case names is not in the bundle"
NOTE_NO_LOG = "the official report attaches no traffic log to this case"


# =============================================================================
# Reading a bundle, extracted or archived
# =============================================================================

class Bundle:
    """The round's official archives, addressed by the paths results.json cites.

    results.json cites a case as
    `<variant>/official/extracted/test-report/unresolvedReports/<sha>.json`, which
    exists only where `make report` extracted the archive. The zips are therefore
    served from the same citation, so an entry reads identically whether the
    extraction is present or not and the citation printed in the document stays
    the one the other documents of the round use.

    Which archives a bundle carries is a separate question from whether they are
    extracted, and it decides what this document can say. The exchange is in
    `debug-report.zip` only. A bundle without it - the slim archives in this
    project's `archives/`, which carry `test-report.zip` alone - yields entries
    that state the input, the expectation and the recorded error but quote no
    request and no response. The document says so rather than reading as though
    the cases had made no request: section 1 carries the warning and section 5
    separates those cases from the ones whose own log is genuinely empty.
    """

    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        self._zips: dict[tuple[str, str], zipfile.ZipFile] = {}

    def _zip(self, level_dir: str, which: str) -> zipfile.ZipFile | None:
        """One named archive of one level, opened once and then kept open."""
        key = (level_dir, which)
        if key not in self._zips:
            path = self.run_dir / level_dir / "official" / f"{which}.zip"
            try:
                self._zips[key] = zipfile.ZipFile(path)
            except (FileNotFoundError, zipfile.BadZipFile):
                return None
        return self._zips[key]

    def outcome(self, cited: str) -> dict | None:
        """The Serenity outcome record of one case, by the path results.json cites."""
        if not cited:
            return None
        direct = self.run_dir / cited
        if direct.is_file():
            return load_json_if_readable(direct, "outcome record")
        level_dir = cited.split("/", 1)[0]
        z = self._zip(level_dir, "test-report")
        if z is None:
            return None
        member = "unresolvedReports/" + cited.rsplit("/", 1)[-1]
        try:
            return json.loads(z.read(member))
        except (KeyError, json.JSONDecodeError):
            return None

    def traffic(self, level_dir: str, rel: str) -> tuple[str, str] | None:
        """One RBelLog, as (html, the path to cite for it).

        `rel` is what the outcome record records: a path relative to the Serenity
        directory, e.g. `downloadable/downloadable-....html`.
        """
        cited = (f"{level_dir}/official/extracted/debug-report/serenity/{rel}")
        direct = self.run_dir / cited
        if direct.is_file():
            return direct.read_text(encoding="utf-8", errors="replace"), cited
        z = self._zip(level_dir, "debug-report")
        if z is None:
            return None
        try:
            raw = z.read("serenity/" + rel)
        except KeyError:
            return None
        return raw.decode("utf-8", "replace"), cited


# =============================================================================
# The traffic dump
# =============================================================================

_CARD = re.compile(r'<header class="card-header test-card-header">(.*?)</header>',
                   re.S)
_SEQ = re.compile(r'msg-sequence[^>]*>(\d+)<')
_KIND = re.compile(r'title="(Request|Response)"')
_TITLE = re.compile(r'<span class="font-monospace title[^"]*"\s*>(.*?)</span>', re.S)
_PRE = re.compile(r'<pre id="text-dialog[^"]*"[^>]*>(.*?)</pre>', re.S)
_HEX = re.compile(r'[0-9a-fA-F\s]+\Z')


def _raw_bytes(text: str) -> tuple[bytes, bool]:
    """The message as bytes, unhexing the form the suite uses for binary content.

    Tiger renders a message's raw content as hex whenever its parsers did not
    claim it, which in practice means every gzip-encoded response. The test is
    deliberately narrow - an even number of hex digits and nothing else - because
    a short all-hex *text* body would otherwise be mangled; 32 digits is above
    anything an HTTP message can be.
    """
    compact = re.sub(r"\s+", "", text)
    if len(compact) >= 32 and len(compact) % 2 == 0 and _HEX.fullmatch(text):
        try:
            return binascii.unhexlify(compact), True
        except binascii.Error:
            pass
    return text.encode("utf-8", "replace"), False


def _split(buf: bytes) -> tuple[str, bytes]:
    """(headers, body) of one raw message, split at the first blank line."""
    for sep in (b"\r\n\r\n", b"\n\n"):
        i = buf.find(sep)
        if i >= 0:
            head = buf[:i].decode("utf-8", "replace").replace("\r\n", "\n")
            return head, buf[i + len(sep):]
    return buf.decode("utf-8", "replace").replace("\r\n", "\n"), b""


def _inflate(head: str, body: bytes) -> tuple[str, str]:
    """The body as text, and the transfer encoding it arrived under."""
    enc = ""
    for line in head.split("\n")[1:]:
        if line.lower().startswith("content-encoding:"):
            enc = line.split(":", 1)[1].strip().lower()
    if "gzip" in enc:
        for attempt in (lambda b: gzip.decompress(b),
                        lambda b: zlib.decompress(b, 16 + zlib.MAX_WBITS)):
            try:
                return attempt(body).decode("utf-8", "replace").replace("\r\n", "\n"), "gzip"
            except Exception:                                   # noqa: BLE001
                continue
        return "", "gzip, not decodable"
    if "deflate" in enc:
        try:
            return zlib.decompress(body).decode("utf-8", "replace"), "deflate"
        except Exception:                                       # noqa: BLE001
            return "", "deflate, not decodable"
    return body.decode("utf-8", "replace").replace("\r\n", "\n"), ""


def messages(doc: str) -> list[dict]:
    """Every HTTP message in one RBelLog, in the order the suite recorded them."""
    out: list[dict] = []
    for card in _CARD.finditer(doc):
        head_html = card.group(1)
        kind = _KIND.search(head_html)
        pre = _PRE.search(head_html)
        if not kind or not pre:
            continue
        seq = _SEQ.search(head_html)
        title = _TITLE.search(head_html)
        buf, was_hex = _raw_bytes(html.unescape(pre.group(1)))
        head, body = _split(buf)
        text, enc = _inflate(head, body)
        out.append({
            "seq": int(seq.group(1)) if seq else None,
            "kind": kind.group(1).lower(),
            "title": html.unescape(title.group(1)).strip() if title else "",
            "head": head.strip("\n"),
            "body": text.strip("\n"),
            "bodyBytes": len(body),
            "transferEncoding": enc,
            "renderedAsHex": was_hex,
        })
    return out


def last_exchange(msgs: list[dict]) -> tuple[dict | None, dict | None]:
    """The exchange the failing assertion was made about.

    The last response in the log, with the nearest request before it. Taking the
    first pair instead would quote a request that passed; the log is written at the
    point of the step it is attached to, so its last response is the one the step's
    *current response* refers to.
    """
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i]["kind"] == "response":
            req = next((msgs[j] for j in range(i - 1, -1, -1)
                        if msgs[j]["kind"] == "request"), None)
            return req, msgs[i]
    reqs = [m for m in msgs if m["kind"] == "request"]
    return (reqs[-1] if reqs else None), None


# =============================================================================
# Reading one case out of its outcome record
# =============================================================================

def example_subtree(doc: dict, example: dict | None) -> list[dict]:
    """The steps of this case, and of no other example of the same outline.

    Serenity writes one record per scenario, with one top-level step per example,
    whose description is the label results.json also records. Matched on that
    label, and on the example index only as a fallback, so a label the suite
    renders differently in a later release degrades to a positional match rather
    than to the whole outline.
    """
    steps = doc.get("testSteps") or []
    if not example:
        return steps
    label = (example.get("label") or "").strip()
    if label:
        for st in steps:
            if isinstance(st, dict) and (st.get("description") or "").strip() == label:
                return [st]
    idx = example.get("index")
    if isinstance(idx, int) and 1 <= idx <= len(steps):
        return [steps[idx - 1]]
    return steps


# The test suite writes its resolved step descriptions with one level of
# backslash escaping above the JSON encoding, so a step that reads
# `matches "40\d"` in the feature file arrives here as `matches \"40\\d\"`. That
# level is removed, so a step quoted in this document reads as it does in the
# feature file and as `GAP-ANALYSIS.md` prints it. Only `\\` and `\"` are
# unescaped, plus the `\n` the suite writes between the rows of a step's data
# table; a lone backslash before anything else is left alone, so a regular
# expression that was not escaped in the first place cannot be corrupted by this.
_ESCAPED = re.compile(r'\\([\\"nt])')
_ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "t": "\t"}


def _unescape(text: str) -> str:
    """The entities the suite writes into a step description, decoded."""
    return _ESCAPED.sub(lambda m: _ESCAPES[m.group(1)], text)


def _report_data(step: dict, prefix: str) -> list[dict]:
    """The step's own `reportData` rows whose title starts with `prefix`."""
    return [rd for rd in (step.get("reportData") or [])
            if isinstance(rd, dict) and str(rd.get("title") or "").startswith(prefix)]


def read_steps(subtree: list[dict]) -> dict:
    """Everything the outcome record holds about this case's execution.

    One walk, in Serenity's own order, collecting:

      * `executed`  - every leaf step with its verdict, as the resolved Gherkin
                      text the suite logged rather than the template text, so the
                      list reads as what actually ran;
      * `request`   - the resolved description and the cURL of the last request
                      step before the failure;
      * `evaluations` - the FHIRPath expressions the failing step evaluated and
                      the values it got, as the suite recorded them;
      * `rbel`      - the traffic dump attached last in the subtree.
    """
    executed: list[dict] = []
    request = {"resolved": "", "curl": ""}
    evaluations: list[dict] = []
    rbel: str | None = None
    failing: dict | None = None

    # Every step text this document carries passes through resolved(), so the
    # withholding happens here rather than at each of the places that render one.
    # It matters for a `Connect` round: the step that sets the Authorization
    # header is logged with the test-data value SUBSTITUTED, so the resolved
    # description of a passing step carries a live bearer token - which would
    # otherwise reach both the Markdown and the JSON form, the latter not
    # covered by the redaction at the render sites. Masking at the source also
    # keeps the two forms identical, which is what makes a diff of two rounds
    # meaningful.
    def resolved(step: dict) -> str:
        """The step as the suite resolved it, with the credential withheld."""
        rows = _report_data(step, "Tiger Resolved Step Description")
        if rows and rows[0].get("contents"):
            return redact(_unescape(str(rows[0]["contents"])))
        return redact(str(step.get("description") or ""))

    def walk(steps) -> None:
        """Record the request step, the traffic log and the failing step."""
        nonlocal request, rbel, failing
        for st in steps or []:
            if not isinstance(st, dict):
                continue
            children = st.get("children") or []
            curls = [redact(str(rd.get("contents") or ""))
                     for rd in _report_data(st, "cURL")]
            if curls:
                # A request step, not an assertion step: only those carry a cURL.
                request = {"resolved": resolved(st), "curl": curls[-1]}
            for rd in _report_data(st, "RBellog"):
                if rd.get("path"):
                    rbel = str(rd["path"])
            if st.get("result") in ("FAILURE", "ERROR"):
                for rd in _report_data(st, "ERROR"):
                    evaluations.append({
                        "title": str(rd.get("title") or ""),
                        # Masked for the same reason: a failing assertion over a
                        # request header reports the value it saw.
                        "values": redact(str(rd.get("contents") or "")),
                    })
                if not children and failing is None:
                    failing = {"resolved": resolved(st),
                               "description": str(st.get("description") or ""),
                               "exception": st.get("exception")}
            if not children:
                executed.append({"step": resolved(st),
                                 "result": str(st.get("result") or "")})
            walk(children)

    walk(subtree)
    return {"executed": executed, "request": request, "evaluations": evaluations,
            "rbel": rbel, "failing": failing}


# =============================================================================
# Deriving the four fields of an entry
# =============================================================================

_FIXTURE = re.compile(r"!\{file\('([^']+)'\)\}")
_MATCHES = re.compile(r'matches\s+"(.*?)"\s*$')
_ELEMENT = re.compile(r"Element value:\s*\n(.*?)\n\s*Expected:\s*\n(.*)", re.S)
_STATUS = re.compile(r"^HTTP/\d\.\d (\d{3})")
_REQLINE = re.compile(r"^([A-Z]+) (\S+) HTTP/\d\.\d")


def fixture_of(resolved_request: str) -> str:
    """The fixture file a resolved request step read, or "" for none."""
    m = _FIXTURE.search(resolved_request or "")
    return m.group(1) if m else ""


# =============================================================================
# Assembling
# =============================================================================

def gap_lookup(gap_doc: dict | None) -> dict:
    """Case key -> the gap entry that case was attributed to, with its id.

    The id is the one gap-analysis.json assigns, which is the one
    `GAP-ANALYSIS.md` prints, so an entry here and an entry there can be read side
    by side. It is read, not recomputed: the ids are assigned per run and shift
    with the requirement index, so a second numbering would silently disagree.
    """
    out: dict[tuple, dict] = {}
    for n, gap in enumerate((gap_doc or {}).get("gaps") or [], start=1):
        for occ in gap.get("occurrences") or []:
            key = (occ.get("level"), occ.get("feature"), occ.get("featureLine"),
                   occ.get("scenario"), (occ.get("example") or "").strip() or None)
            out[key] = {
                "id": gap.get("id") or f"GAP-{n:03d}",
                "category": gap.get("category"),
                "expected": gap.get("expected"),
                "fhirFeature": gap.get("fhirFeature"),
                "mechanism": gap.get("mechanism"),
                "irisLocus": gap.get("irisLocus"),
                "reason": gap.get("reason"),
                "requestContext": gap.get("requestContext"),
                "requirements": gap.get("requirements") or [],
                # Which Rollen the case was measured against and which Akteure
                # it blocks. Read from the gap analysis, never recomputed: the
                # attribution is a property of the round's role selection, and
                # this document has no selection of its own.
                "roles": gap.get("roles") or {},
            }
    return out


def case_key(case: dict) -> tuple:
    """What identifies one case across the documents of a round."""
    ex = case.get("example") or {}
    return (case.get("level"), case.get("feature"), case.get("featureLine"),
            case.get("scenario"), (ex.get("label") or "").strip() or None)


def sort_key(case: dict) -> tuple:
    """Document order: module, feature, feature line, example, scenario."""
    ex = case.get("example") or {}
    return (case.get("module") or "", case.get("feature") or "",
            case.get("featureLine") or 0, ex.get("index") or 0,
            case.get("scenario") or "")


@dataclass(frozen=True)
class Round:
    """The round this annex documents, and everything read beside it.

    The four inputs are fixed for the whole document - the results analysis that
    says which cases failed, the gap analysis that says what each failure was
    attributed to, the archives the exchange is read out of, and the case-key
    lookup derived from the gap analysis - and no clause below is about anything
    else.

    `body_limit` travels with them rather than being passed to each renderer
    because the Markdown document and the JSON beside it must cut a quoted body
    at the same character count: one record of the round carries the one limit
    both of them read, so the two cannot disagree about what was omitted.
    """
    results: dict
    gap_doc: dict | None
    bundle: Bundle
    gaps: dict
    generated_at: str
    body_limit: int

    def capped(self, entry: dict) -> dict:
        """The same body quoting limit, applied to the machine-readable form.

        Without this the JSON carries one 900 KB CapabilityStatement per case
        that asserted over it - some six megabytes of the same resource in a
        round. The cap costs nothing a diff needs: `bodySha256` is of the
        complete body, so two rounds whose bodies differ still differ in the
        JSON, and the complete message is recoverable from the archive by the
        path in `citations.trafficLog`.
        """
        limit = self.body_limit
        out = json.loads(json.dumps(entry))             # never mutate the source
        for msg in (out["input"].get("request"),
                    out["received"].get("response")):
            if not isinstance(msg, dict):
                continue
            body = msg.get("body") or ""
            msg["bodySha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
            msg["bodyCharacters"] = len(body)
            msg["bodyTruncated"] = len(body) > limit
            if msg["bodyTruncated"]:
                msg["body"] = body[:limit]
        return out


@dataclass(frozen=True)
class MeasuredLevel:
    """One ISiK level of the round, and the archives its verdicts came from.

    A level is not always measured by one invocation of the test suite: a module
    variant (Connect) is a second invocation with its own archive, and its cases
    supersede the complete run's. `runs` therefore holds the run record of every
    archive that measured this level, keyed by that archive's directory, so each
    case can be described by the invocation that actually produced it - its
    endpoint, and whether it ran with bearer tokens - and not by the level's.
    """
    round: Round
    name: str
    directory: str
    run: dict
    runs: dict

    @staticmethod
    def of(round_: Round, name: str) -> "MeasuredLevel":
        """One level of a round, as the results analysis records it."""
        L = (round_.results.get("levels") or {}).get(name) or {}
        return MeasuredLevel(
            round=round_, name=name,
            directory=L.get("directory") or name.lower(),
            run=L.get("run") or {},
            runs={m.get("directory"): (m.get("run") or {})
                  for m in (L.get("measurements") or []) if m.get("directory")})

    def failing_cases(self) -> list["DocumentedCase"]:
        """Every case of this level the run did not record as passing, in order."""
        L = (self.round.results.get("levels") or {}).get(self.name) or {}
        failing = [c for c in (L.get("cases") or [])
                   if c.get("result") not in ("SUCCESS", None)]
        return [DocumentedCase(self, case)
                for case in sorted(failing, key=sort_key)]


class DocumentedCase:
    """One failing case, read out of the archive its own verdict was measured in.

    That archive is not always the level's own: a case a module variant
    superseded carries `measuredIn` naming the variant's archive, and reading it
    from the level's directory finds the complete run's traffic log, or -
    because the two invocations number their logs independently - none at all.
    """

    def __init__(self, level: MeasuredLevel, case: dict):
        self.level = level
        self.case = case
        self.archive_dir = case.get("measuredIn") or level.directory
        self.run = level.runs.get(self.archive_dir) or level.run

    def outcome_statement(self, failing: dict | None,
                          response: dict | None) -> dict:
        """The one-line statement of what was expected against what came back.

        Read from the suite's own assertion error where it states both - Tiger's
        `Element value: <actual> Expected: <expected>` form, which every status-code
        assertion produces - and otherwise from the assertion text and the response
        status line separately. Nothing is computed: where the record does not state an
        expectation in comparable terms, the field says so.
        """
        failure = self.case.get("failure") or {}
        msg = failure.get("message") or ""
        m = _ELEMENT.search(msg)
        if m:
            actual = m.group(1).strip()
            expected = m.group(2).strip().split("\n")[0].strip()
            return {"expected": expected, "received": actual,
                    "comparable": True,
                    "line": f"expected `{expected}`, received `{actual}`"}

        step = (failing or {}).get("resolved") or failure.get("step") or ""
        want = _MATCHES.search(step.strip())
        status = ""
        if response:
            sm = _STATUS.match(response.get("head") or "")
            status = sm.group(1) if sm else (response.get("title") or "")
        if want and status:
            return {"expected": want.group(1), "received": status, "comparable": True,
                    "line": f"expected `{want.group(1)}`, received HTTP `{status}`"}
        if status:
            return {"expected": "", "received": status, "comparable": False,
                    "line": f"the assertion is not about the status code; the SUT "
                            f"answered HTTP `{status}`"}
        return {"expected": "", "received": "", "comparable": False,
                "line": "the official report records no response for this case"}

    def replay_commands(self, request: dict | None) -> list[str]:
        """The request replayed against the round's own endpoint, as shell.

        Built from the raw request the SUT received rather than from the suite's own
        cURL, because the suite's cURL names its proxy alias (`http://fhirserver/`) and
        not a reachable URL. Four headers are dropped: the two the proxy added
        (`Proxy-Connection`, `Host`), the one curl must compute itself
        (`Content-Length`), and the credential. `Accept-Encoding` is dropped as well,
        so the reply comes back readable.

        The credential is dropped but not replaced by a fixed one: a request the
        suite presented with a SMART-on-FHIR access token is not the same request
        when replayed with the harness's own user, and a scope verdict replayed that
        way would be a measurement of something else. Which form was on the wire is
        read off the header that was dropped.
        """
        if not request:
            return []
        head = (request.get("head") or "").split("\n")
        if not head:
            return []
        m = _REQLINE.match(head[0])
        if not m:
            return []
        method, path = m.group(1), m.group(2)
        base = (self.run.get("sut") or {}).get("baseUrlFromHost") or ""
        prefix = ""
        if base:
            # The path on the wire carries the endpoint's own prefix; the base URL
            # recorded for the host carries it too. Join them without doubling it.
            tail = "/" + base.split("://", 1)[-1].split("/", 1)[-1] if "/" in \
                base.split("://", 1)[-1] else ""
            if tail and tail != "/" and path.startswith(tail):
                prefix, path = tail, path[len(tail):] or "/"
        drop = ("proxy-connection:", "host:", "content-length:", "authorization:",
                "accept-encoding:", "user-agent:")
        headers = [h for h in head[1:]
                   if h.strip() and not h.lower().startswith(drop)]
        # The scheme, read off the header that is dropped below. By the time this runs
        # the credential itself is withheld and the scheme is not - see _withhold().
        bearer = any(h.lower().startswith("authorization: bearer") for h in head[1:])
        body = request.get("body") or ""

        cite = f"   # {self.archive_dir}/run.json, sut.baseUrlFromHost"
        lines = [f'BASE={base}' + (cite if base else "")]
        if bearer:
            # No token is quoted here, nor is one recoverable from the archive: the
            # record keeps the SHA-256 of the ones this round used and the parameters
            # they were minted with. A replay therefore needs a token of its own, of
            # the same scope, and needs it fresh - they live one hour. The record is
            # cited as it names itself, not under the archive directory: it is one
            # file of the round's provenance, which is shared by the archives.
            record = (self.run.get("authorizationServer") or {}).get("tokenRecord")
            lines.append('TOKEN=   # a token of this scenario\'s scope, minted as '
                         + (f"{record} records" if record
                            else "this round's token record records")
                         + " ('make tokens')")
            cmd = ['curl -i -H "Authorization: Bearer $TOKEN"']
        else:
            cmd = ['curl -i -u "$SUT_USER:$SUT_PASSWORD"']
        # The TLS listener is addressed by the name its certificate was issued for,
        # which is not in DNS and whose issuer is this round's own authority: both
        # are supplied here rather than left for the reader to discover from a
        # handshake failure. run/tls/ca.crt is re-created by `make all`, together
        # with the certificate it signs.
        if base.startswith("https://"):
            authority = base.split("://", 1)[1].split("/", 1)[0]
            host, _, port = authority.partition(":")
            cmd.append(f"     --resolve {host}:{port or '443'}:127.0.0.1")
            cmd.append("     --cacert run/tls/ca.crt")
        for h in headers:
            k, _, v = h.partition(":")
            cmd.append(f"     -H '{k.strip()}: {v.strip()}'")
        if method != "GET":
            cmd.append(f"     -X {method}")
        if body:
            cmd.append("     --data-binary @request-body.json")
        cmd.append(f'     "$BASE{path}"')
        lines.append(" \\\n".join(cmd))
        return lines

    def entry(self) -> dict:
        """This case, as one entry of the annex and of the JSON beside it."""
        case, bundle = self.case, self.level.round.bundle
        level, archive_dir, run = self.level.name, self.archive_dir, self.run
        gaps = self.level.round.gaps
        report = case.get("report") or {}
        doc = bundle.outcome(report.get("outcomeJson") or "")
        steps = read_steps(example_subtree(doc, case.get("example"))) if doc else \
            {"executed": [], "request": {"resolved": "", "curl": ""},
             "evaluations": [], "rbel": None, "failing": None}

        request = response = None
        traffic_path = ""
        traffic_note = ""
        if steps["rbel"]:
            got = bundle.traffic(archive_dir, steps["rbel"])
            if got:
                msgs = messages(got[0])
                traffic_path = got[1]
                request, response = last_exchange(msgs)
                request, response = mask_message(request), mask_message(response)
                if not msgs:
                    traffic_note = NOTE_LOG_EMPTY
            else:
                traffic_note = NOTE_LOG_ABSENT
        else:
            traffic_note = NOTE_NO_LOG

        failure = case.get("failure") or {}
        ex = case.get("example") or {}
        gap = gaps.get(case_key(case)) or {}
        verdict = self.outcome_statement(steps["failing"], response)

        return {
            "level": level,
            # The archive this case was read from, which for a case a module variant
            # superseded is the variant's and not the level's.
            "archiveDir": archive_dir,
            "baseUrl": (run.get("sut") or {}).get("baseUrlFromHost") or "",
            "module": case.get("module"),
            "feature": case.get("feature"),
            "featureLine": case.get("featureLine"),
            "scenario": case.get("scenario"),
            "example": {"index": ex.get("index"), "line": ex.get("line"),
                        "data": ex.get("data"),
                        "label": ex.get("label")} if ex else None,
            "result": case.get("result"),
            "gap": gap,
            "attributedTo": ("not the system under test"
                             if gap.get("category") in NOT_SUT_CATEGORIES
                             else "the system under test") if gap else "not attributed",
            "citations": {
                "outcomeJson": report.get("outcomeJson"),
                "outcomeHtml": report.get("outcomeHtml"),
                "trafficLog": traffic_path,
            },
            "input": {
                "exampleData": ex.get("data"),
                "fixture": fixture_of(steps["request"].get("resolved", "")),
                "requestStep": steps["request"].get("resolved", ""),
                "suiteCurl": steps["request"].get("curl", ""),
                "stepsExecuted": steps["executed"],
                "request": request,
            },
            "expected": {
                "assertion": (steps["failing"] or {}).get("resolved")
                             or failure.get("step") or "",
                "inFhirTerms": gap.get("expected") or "",
                "statement": verdict["expected"],
            },
            "received": {
                "response": response,
                "statement": verdict["received"],
                "errorType": failure.get("errorType"),
                "message": failure.get("message"),
                "evaluations": steps["evaluations"],
                "note": traffic_note,
            },
            "outcomeLine": verdict["line"],
            "reproduce": self.replay_commands(request),
        }


def build(round_: Round) -> dict:
    """Every failing case of the round, documented, in document order."""
    return {"entries": [case.entry()
                        for level in (round_.results.get("levels") or {})
                        for case in MeasuredLevel.of(round_, level)
                                                 .failing_cases()]}


# =============================================================================
# Rendering
# =============================================================================

ISIK_EXPLAINER = (
    "**ISiK** (*Informationstechnische Systeme im Krankenhaus*) is Gematik's "
    "mandatory FHIR interoperability specification for German hospital information "
    "systems. It is a set of FHIR R4 implementation guides plus a conformance test "
    "suite; *Stufe 3* and *Stufe 5* are two successive stages of it, each with its "
    "own package set, tested independently. Conformance is certified through "
    "Gematik's *Bestätigungsverfahren*, for which the authoritative artefact is the "
    "test suite's own `test-report.zip` — not this document."
)


def fence(text: str, lang: str = "") -> list[str]:
    """A fenced block whose fence is longer than any run of backticks inside it."""
    longest = max((len(m) for m in re.findall(r"`+", text or "")), default=0)
    bar = "`" * max(3, longest + 1)
    return [f"{bar}{lang}", text or "", bar, ""]


def companions(gap_doc: dict | None) -> str:
    """The other documents of this round, named from the gap analysis itself.

    The per-Akteur reports are named only when the gap analysis says it wrote
    them: a round read against one Akteur writes none, and a front matter that
    advertised them would send a reader after files that do not exist.
    """
    out = ("`GAP-ANALYSIS.md` (one entry per distinct defect), "
           "`analysis/results.md` (the cited results)")
    scoped = sorted((((gap_doc or {}).get("roleAttribution") or {})
                     .get("scopeDocuments") or {}).values())
    if scoped:
        out += (f", and {len(scoped)} per-Akteur gap analysis report(s): "
                + ", ".join(f"`{name}`" for name in scoped))
    return out


def bears_on(gap: dict) -> str:
    """The Rollen one case was measured against, for its identification table.

    One cell, because this annex is read case by case and the reader of a case
    has to be able to see whether it is required of the system at all without
    leaving it. The Akteure are counted rather than listed - a round read
    against every Akteur would put ten canonicals in a two-column table -
    and `GAP-ANALYSIS.md` names them under the same gap id.
    """
    if not gap:
        return "not attributed, so no Rolle is named for this case"
    roles = gap.get("roles") or {}
    rollen = roles.get("rollen") or []
    tagged = roles.get("akteureTagged") or []
    if not rollen and not tagged:
        return ("no Rolle - the feature file carries no role tag, so this case "
                "bears on no Akteur (see §1.1)")
    named = ", ".join(f"`{cs_id(u)}`" for u in rollen + tagged)
    blocks = roles.get("blocks") or []
    optional = roles.get("optionalFor") or []
    parts = [named]
    if blocks:
        parts.append(f"blocking for {len(blocks)} Akteur(e)")
    if optional:
        parts.append(f"optional (`MAY`) for {len(optional)}")
    if not blocks and not optional:
        parts.append("no Akteur of the loaded packages imports it")
    return "; ".join(parts)


def role_statement(round_: Round) -> list[str]:
    """§1.1 - the role assumption this round's cases were measured under.

    Quoted from `gap-analysis.json`, which quoted it from the archives' own
    `run.json`. A round whose gap analysis predates role selection carries none,
    and this says so rather than assuming one.
    """
    gap_doc = round_.gap_doc or {}
    assumption = gap_doc.get("roleAssumption") or {}
    sel = assumption.get("selection")
    attribution = gap_doc.get("roleAttribution") or {}
    w = ["### 1.1 The role this round was measured under", ""]
    if not sel:
        w += ["This round's gap analysis records no role assumption, so no case "
              "below is weighted by Akteur: each is reported as measured. The "
              "exchange, the input data and the verdict of every case are "
              "unaffected - they are read from the official archives, which do "
              "not depend on the assumption.", ""]
        return w
    for line in rs.assumption_prose(sel, "en"):
        w += [line, ""]
    w += ["| | |", "|---|---|"]
    w += [f"| {k} | {v} |" for k, v in rs.assumption_rows(sel, "en")]
    w.append("")
    w += ["Each case below states in its own table which Rollen it was measured "
          "against and whether it blocks an Akteur. The counts per Akteur, and "
          "the gaps that bear on none, are in `GAP-ANALYSIS.md` §1.1.", ""]
    if attribution.get("entriesWithoutRole"):
        w += [f"> {attribution['entriesWithoutRole']} of this round's distinct "
              f"defects, over {attribution.get('casesWithoutRole', 0)} of the "
              "cases below, were measured in feature files that carry no role "
              "tag and therefore bear on no Akteur. They are documented here in "
              "full like any other case.", ""]
    return w


def front_matter(round_: Round) -> list[str]:
    """The identification table: the run, its two systems and this document."""
    results, gap_doc = round_.results, round_.gap_doc
    generated = round_.generated_at
    rows = [("Run", f"`{results.get('runId')}`"),
            ("Generated", generated),
            ("Generated by", f"`{GENERATOR}`"),
            ("Companion documents", companions(gap_doc))]
    for level, L in (results.get("levels") or {}).items():
        run = L.get("run") or {}
        sut = run.get("sut") or {}
        tool = run.get("testTool") or {}
        rows.append((f"{level} SUT",
                     f"`{sut.get('image')}` ({sut.get('irisBuild')}), namespace "
                     f"`{sut.get('namespace')}`, endpoint `{sut.get('baseUrl')}`"))
        rows.append((f"{level} SUT image digest", f"`{sut.get('imageDigest')}`"))
        rows.append((f"{level} test suite",
                     f"`{tool.get('image')}` (`{tool.get('imageDigest')}`)"))
    src = ((gap_doc or {}).get("index") or {}).get("source") or {}
    if src.get("suite"):
        rows.append(("Test suite feature corpus", src["suite"]))
    if (gap_doc or {}).get("index", {}).get("generatedAt"):
        rows.append(("Attribution index",
                     f"`gap-analysis/index.json`, built "
                     f"{gap_doc['index']['generatedAt']}"))
    out = ["| | |", "|---|---|"]
    out += [f"| {k} | {md_escape(v)} |" for k, v in rows]
    out.append("")
    return out


def render_markdown(round_: Round, analysis: dict) -> str:
    """The Markdown annex, from the round it documents and the cases it found."""
    results, gap_doc = round_.results, round_.gap_doc
    entries = analysis["entries"]
    w: list[str] = []

    w.append(f"# ISiK conformance case evidence — {results.get('runId')}")
    w.append("")
    w.append("Audience: InterSystems IRIS for Health developers. This is a work "
             "list, not a conformance statement.")
    w.append("")
    w.append(ISIK_EXPLAINER)
    w.append("")
    w += front_matter(round_)
    w.append("Every claim below is a join over three files and nothing else: this "
             "run's `analysis/results.json` (which cases failed), this run's "
             "`gap-analysis.json` (what each failure was attributed to) and the "
             "official archives `<variant>/official/test-report.zip` and "
             "`<variant>/official/debug-report.zip` (what went over the wire). "
             "Re-running `make case-evidence` on a bundle that carries both "
             "archives reproduces this document exactly.")
    w.append("")

    # ---- 1 Summary ----------------------------------------------------------
    with_exchange = [e for e in entries if e["received"]["response"]]
    with_body = [e for e in entries if (e["input"]["request"] or {}).get("body")]
    sut = [e for e in entries if e["attributedTo"] == "the system under test"]
    w.append("## 1 Summary")
    w.append("")
    w.append(f"**{len(entries)} failing test case(s), each with the exact input "
             f"data used, the exact output expected and received, and the steps to "
             f"reproduce it.**")
    if len(sut) == len(entries):
        w.append(f"`gap-analysis.json` attributes all {len(entries)} of them to "
                 f"the system under test.")
    else:
        w.append(f"`gap-analysis.json` attributes {len(sut)} of them to the system "
                 f"under test and the remaining {len(entries) - len(sut)} "
                 f"elsewhere; each of those entries says so and names the category "
                 f"`GAP-ANALYSIS.md` puts it in.")
    w.append("")
    w.append("| Level | Failing cases | HTTP exchange recorded | Request body "
             "recorded | No exchange recorded |")
    w.append("|---|---:|---:|---:|---:|")
    for level in (results.get("levels") or {}):
        lv = [e for e in entries if e["level"] == level]
        ex = [e for e in lv if e["received"]["response"]]
        bd = [e for e in lv if (e["input"]["request"] or {}).get("body")]
        w.append(f"| {level} | {len(lv)} | {len(ex)} | {len(bd)} | "
                 f"{len(lv) - len(ex)} |")
    w.append(f"| **Total** | **{len(entries)}** | **{len(with_exchange)}** | "
             f"**{len(with_body)}** | **{len(entries) - len(with_exchange)}** |")
    w.append("")

    # The one circumstance under which this document is incomplete through no
    # property of the run: the bundle it was generated from does not carry the
    # archive the exchange lives in. Stated here, before anything is read, because
    # a reader who takes the absence for a property of the cases would conclude
    # that the suite made no request - and the entries themselves cannot say it,
    # since each one can only speak for its own case.
    missing_debug = [e for e in entries
                     if e["received"]["note"] == NOTE_LOG_ABSENT]
    if missing_debug:
        w.append(f"> **This bundle does not carry the exchange for "
                 f"{len(missing_debug)} of these cases.** The traffic logs the "
                 f"official report names are not in it, because "
                 f"`<variant>/official/debug-report.zip` is absent from the run "
                 f"directory this document was generated from — which is what a "
                 f"slim archive carries. Those cases are in section 5 and state "
                 f"their input data, their expectation and the error the test "
                 f"suite recorded, but no request and no response as they went "
                 f"over the wire, and no replay command. **This is a property of "
                 f"the bundle, not of the run:** the cases did make requests. "
                 f"Regenerate from a bundle that carries both archives to obtain "
                 f"them.")
        w.append("")
    w += role_statement(round_)

    # ---- 2 Coverage ---------------------------------------------------------
    w.append("## 2 Coverage of this run")
    w.append("")
    w.append("A case list is only as complete as the run behind it. This table "
             "states what was actually executed, so an incomplete run cannot be "
             "mistaken for a clean one.")
    w.append("")
    w.append("| Level | Cases executed | Expected in scope | Passed | Failed | "
             "Features not executed |")
    w.append("|---|---:|---:|---:|---:|---:|")
    for level, L in (results.get("levels") or {}).items():
        t = L.get("totals") or {}
        e = L.get("expected") or {}
        w.append(f"| {level} | {t.get('cases', 0)} | "
                 f"{e.get('casesExecuted', t.get('cases', 0))} | "
                 f"{t.get('passed', 0)} | {t.get('failed', 0)} | "
                 f"{len(L.get('notExecuted') or [])} |")
    w.append("")

    # ---- 3 Derivation -------------------------------------------------------
    w += derivation_clause()

    # ---- 4 Cases ------------------------------------------------------------
    w.append("## 4 Cases")
    w.append("")
    w.append(f"{len(with_exchange)} case(s), one subclause each, ordered by level, "
             "module, feature file and feature line. A case for which no exchange "
             "could be read is in section 5 instead, which states why.")
    w.append("")
    for e in entries:
        if e["received"]["response"]:
            w += EntryClause(round_, e).lines()

    # ---- 5 Cases without an exchange ---------------------------------------
    rest = [e for e in entries if not e["received"]["response"]]
    w.append("## 5 Cases without a quoted exchange")
    w.append("")
    if not rest:
        w.append("None. Every failing case of this run carries a recorded request "
                 "and response.")
        w.append("")
    else:
        w.append(f"{len(rest)} case(s). The input, the expectation and the "
                 "recorded error are stated as for every other case. Three "
                 "different circumstances put a case here, and they are not "
                 "equivalent:")
        w.append("")
        classes = [
            (NOTE_LOG_EMPTY,
             "the case's own traffic log is present and records no HTTP message. "
             "Its assertion is made about a response obtained in an earlier "
             "scenario of the same feature — Tiger's *current response* is "
             "feature-scoped state, so a scenario can assert over a response it "
             "did not itself request. The exchange has to be read in the scenario "
             "that made it. This is a property of the test suite"),
            (NOTE_LOG_ABSENT,
             "the traffic log the official report names is not in this bundle, "
             "because `<variant>/official/debug-report.zip` is absent from it. "
             "**This says nothing about the case:** the request was made and was "
             "logged, and regenerating from a bundle that carries both archives "
             "recovers it. See the warning in section 1"),
            (NOTE_NO_LOG,
             "the official report attaches no traffic log to the case at all, so "
             "there is no path to read. This is a property of the record the test "
             "suite wrote"),
        ]
        for note, prose in classes:
            n = len([e for e in rest if e["received"]["note"] == note])
            if n:
                w.append(f"* **{n} case(s)** — {prose}.")
        w.append("")
        for e in rest:
            w += EntryClause(round_, e).lines()

    # ---- 6 Reconciliation ---------------------------------------------------
    w += reconciliation_clause(round_, entries)
    return "\n".join(w).rstrip() + "\n"


def derivation_clause() -> list[str]:
    """Clause 3 - the one source each field of an entry is read from."""
    w: list[str] = []
    w.append("## 3 How each entry was derived")
    w.append("")
    w.append("Each of the four fields of an entry has one source, and no field is "
             "authored:")
    w.append("")
    w.append("| Field | Read from |")
    w.append("|---|---|")
    w.append("| Input data used | the Scenario Outline row as `analysis/results.json` "
             "records it; the fixture path out of the resolved Gherkin step; the "
             "request as the system under test received it, out of the traffic log "
             "in `debug-report.zip` |")
    w.append("| Output expected | the assertion that failed, as the test suite "
             "resolved it; and the same expectation in FHIR terms as "
             "`GAP-ANALYSIS.md` states it for the gap this case was attributed to |")
    w.append("| Output received | the response out of the same traffic log, with "
             "the suite's own FHIRPath evaluation and assertion error beside it |")
    w.append("| How to reproduce | the request, rewritten onto the endpoint "
             "`<variant>/run.json` records for host access |")
    w.append("")
    w.append("**Which exchange belongs to a case.** A Scenario Outline writes one "
             "outcome record for all of its examples, so the record is first "
             "narrowed to the example's own steps by the label the suite gave it. "
             "Inside those steps the suite attaches its traffic log to the step "
             "that was executing when the log was written; the log is scoped to "
             "the example, and the exchange the assertion was made about is "
             "therefore its last response together with the request before it. "
             "Where that rule finds nothing, the case is in section 5 and says so.")
    w.append("")
    w.append("**Bodies are decoded, not re-encoded.** The suite renders a message "
             "as hex whenever its own parsers did not claim it, which is what "
             "happens to every gzip-encoded response. Such a message is unhexed "
             "and inflated here, so what an entry shows is what the system under "
             "test sent. Headers are reproduced as they arrived, including their "
             "original casing, and a body is quoted in full with its sha256 unless "
             "it exceeds the quoting limit, in which case the entry states how "
             "much was cut and names the command that reads the rest out of the "
             "archive.")
    w.append("")
    w.append("**Two things are withheld, both of them `Authorization` "
             "credentials.** The credential of an `Authorization: Basic …` "
             f"header is replaced by `{REDACTED}`, the scheme kept — which "
             "scheme a request carried is not a secret and is what tells the "
             "reader, and the replay command, whether an access token was "
             "presented at all. "
             "This laboratory's credentials are generated per deployment and are "
             "recorded on purpose in `provenance/CREDENTIALS.md` and in section 1 "
             "of `analysis/results.md`, so withholding them protects nothing — but "
             "a document that is forwarded outside the laboratory should not carry "
             "a credential in a form that can be pasted into a shell.")
    w.append("")
    w.append("A bearer token of the `Connect` module is replaced by "
             f"`{REDACTED_TOKEN}`, in both forms of this annex and wherever it "
             "occurs: in a request header, in a "
             "step description the test suite logged with the test-data value "
             "substituted, and in an assertion that reported the value it saw. "
             "Such a token is valid for one hour and is therefore of no use to a "
             "reader of this document; which token an exchange carried is "
             "established from the hash instead. Nothing else is filtered.")
    w.append("")
    w.append(f"One `Authorization` value is **not** withheld: the literal "
             f"`{UNRESOLVED_TOKEN}`, which is the test suite's own placeholder "
             "for a Bearer token it was never given. That the suite ran the "
             "SMART-on-FHIR scenarios with its placeholder unresolved is the "
             "evidence those scenarios rest on, and is what `GAP-ANALYSIS.md` "
             "cites to place them outside the product, so withholding it would "
             "remove a finding rather than a secret. Where such a step appears "
             "below, the entry also states which `Authorization` scheme the "
             "request the system under test received actually carried, because "
             "the two are not the same.")
    w.append("")
    w.append("**The requirement is not restated per case.** Which ISiK "
             "CapabilityStatement or StructureDefinition requires the behaviour, "
             "which FHIR package supplies it, and which IRIS subsystem to open are "
             "properties of the defect, not of the case, and are stated once per "
             "defect in `GAP-ANALYSIS.md`. Every entry below names its gap id so "
             "the two documents can be read side by side.")
    w.append("")
    w.append("### 3.1 Reproducing a case")
    w.append("")
    w.append("The per-case commands assume the round's own deployment, and the two "
             "variables this laboratory keeps its endpoint credentials in:")
    w.append("")
    w += fence("# in the repository root, with the round's .env in place\n"
               "make clean && make all            # the SUT, cold: see the warning below\n"
               "export SUT_USER=\"$(grep -E '^SUT_USER=' .env.resolved | cut -d= -f2-)\"\n"
               "export SUT_PASSWORD=\"$(grep -E '^SUT_PASSWORD=' .env.resolved | cut -d= -f2-)\"",
               "sh")
    w.append("Take the deployment cold. A `docker compose` recreate leaves the "
             "endpoints uninstalled while the bootstrap marker still claims they "
             "are there, and a case replayed against such a deployment fails for "
             "that reason rather than for the one documented here. Read back "
             "`provenance/iris-provenance.json` before trusting a reproduction.")
    w.append("")
    w.append("A reproduction needs the round's staged corpus, not only the "
             "request: every read, search and update case names a resource this "
             "laboratory seeded before the run. `provenance/corpus/` holds the "
             "instances as they were staged and `provenance/seed/<Level>.json` the "
             "per-resource write and read-back records, so a case that depends on "
             "one can be checked against the instance the run actually had.")
    w.append("")
    w.append("A case whose request was presented with a SMART-on-FHIR access "
             "token is replayed with one, not with the two variables above: its "
             "command carries `TOKEN=` and the `Authorization: Bearer` header "
             "instead of `-u`, and the endpoint it names is the TLS one its own "
             "archive's `run.json` records, because that is the listener the "
             "token was presented to. No token is recoverable from the bundle — "
             "it keeps the SHA-256 of the ones the round used and the parameters "
             "they were minted with — so the replay needs a freshly minted token "
             "of the same scope (`make tokens`); they are valid for one hour. "
             "Such a command also carries `--resolve` and `--cacert`: the name "
             "the certificate was issued for is not in DNS, and the issuer is "
             "this round's own authority, re-created by `make all` together with "
             "the certificate it signs.")
    w.append("")
    w.append("Where an entry's request carries a body, the reproduction reads it "
             "from `request-body.json`: save the quoted request body to that name, "
             "unchanged, in the directory the command runs in.")
    w.append("")
    w.append("### 3.2 Reading the exchange in the suite's own report")
    w.append("")
    w.append("Every entry cites three paths into the round's bundle: the Serenity "
             "outcome record inside the submitted archive, the browsable page for "
             "that case, and the traffic log the exchange was read from. All three "
             "are addressable inside the two archives themselves, with or without "
             "the extraction `make report` leaves behind:")
    w.append("")
    w += fence("unzip -p <variant>/official/test-report.zip "
               "'unresolvedReports/<sha>.json' | python3 -m json.tool\n"
               "unzip -p <variant>/official/debug-report.zip "
               "'serenity/downloadable/<file>' > /tmp/exchange.html", "sh")
    w.append("`<variant>` is the archive directory the entry's own citations name "
             "— the level's own archive, or `connect/` for a case the `Connect` "
             "module's separate measurement superseded. The two archives number "
             "their traffic logs independently, so a log named by a `connect/` "
             "citation is not the same file as the identically named one under "
             "the level's archive.")
    w.append("The second of those two archives is the one that carries the "
             "exchange. A bundle without it — a slim archive, which carries "
             "`test-report.zip` alone — supports every other field of an entry "
             "and no request and no response; where that is the case, section 1 "
             "says so and section 5 lists the cases it affects.")
    w.append("")
    w.append("### 3.3 Diffing two rounds")
    w.append("")
    w.append("Entries are keyed and ordered by level, module, feature file, "
             "feature line and example index, never by a sequence number, so an "
             "entry does not move when a different entry is added or removed. A "
             "`diff` of two rounds' `CASE-EVIDENCE.md` therefore shows the cases "
             "that changed. It is the intended way to read what a release did and "
             "did not move, and it is what makes this document comparable with "
             "the same document of the 2026-08-07 reference round.")
    w.append("")
    w.append("Four classes of line differ between two rounds without anything "
             "having changed in the system under test, and a diff has to be read "
             "past them:")
    w.append("")
    w.append("a) the `Date` response header, and `Server` where the base image "
             "moved;")
    w.append("")
    w.append("b) the `User-Agent` request header, which carries the test suite "
             "container's own JRE version, and the `Host` header, which carries "
             "the address the container network assigned;")
    w.append("")
    w.append("c) resource ids, `Bundle.id`, `meta.versionId`, `meta.lastUpdated` "
             "and search `self` links in a response body, all of which the "
             "endpoint generates per run;")
    w.append("")
    w.append("d) every `sha256` and character count that follows from a) to c).")
    w.append("")
    w.append("A request body is not in that list: it comes from a fixture inside "
             "the pinned test suite image, so two rounds under the same suite "
             "version send the same bytes, and a difference in a request body "
             "means the suite version differs. Two rounds under different suite "
             "versions are not case-comparable at all; `DELIVERABLES.md` states "
             "which rounds may be compared with which.")
    w.append("")
    return w


def reconciliation_clause(round_: Round, entries: list[dict]) -> list[str]:
    """Clause 6 - this annex's case count against the official report's."""
    results, gap_doc = round_.results, round_.gap_doc
    w: list[str] = []
    w.append("## 6 Reconciliation")
    w.append("")
    official = sum((L.get("totals") or {}).get("failed", 0)
                   for L in (results.get("levels") or {}).values())
    attributed = len([e for e in entries if e["gap"]])
    w.append("| | |")
    w.append("|---|---:|")
    w.append(f"| Failing cases in the official report | {official} |")
    w.append(f"| Cases documented in this annex | {len(entries)} |")
    w.append(f"| Of those, joined to an entry of `GAP-ANALYSIS.md` | {attributed} |")
    w.append(f"| With a recorded request and response | "
             f"{len([e for e in entries if e['received']['response']])} |")
    w.append("")
    if len(entries) != official:
        w.append("**The two counts differ.** This annex documents the cases "
                 "`analysis/results.json` records as failing; a difference against "
                 "the official report's own count means the bundle is incomplete. "
                 "Treat this document as incomplete and re-generate it from the "
                 "official archives before quoting it.")
        w.append("")
    if attributed != len(entries):
        w.append(f"**{len(entries) - attributed} case(s) carry no gap id.** Their "
                 "entry states the input, the expectation and the received "
                 "response as for every other case, but `gap-analysis.json` does "
                 "not attribute them, so nothing here says what subsystem they "
                 "belong to. Re-generate the gap analysis for this round before "
                 "reading an absent attribution as an absent defect.")
        w.append("")
    recon = ((gap_doc or {}).get("reconciliation") or {})
    if recon:
        line = (f"`GAP-ANALYSIS.md` collapses these cases to "
                f"{recon.get('entries', '?')} entries, of which "
                f"{recon.get('irisGapEntries', '?')} are the product's and account "
                f"for {recon.get('irisGapCases', '?')} of the failing cases.")
        if recon.get("entries") != recon.get("irisGapEntries"):
            line += (" The remainder are the categories that document states are "
                     "not the product's.")
        line += (" Neither count is recomputed here: this annex shows cases, that "
                 "document counts defects.")
        w.append(line)
        w.append("")
    return w


def heading_of(e: dict) -> str:
    """The heading one entry carries: feature, line, scenario, example."""
    h = f"{e['feature']}:{e['featureLine']} · {e['scenario']}"
    if e.get("example") and e["example"].get("index"):
        h += f" · example {e['example']['index']}"
    return h


_SCHEME = re.compile(r'(?im)^\s*authorization\s*:\s*(\S+)')


def token_note(e: dict, req: dict | None) -> list[str]:
    """What a replay of a scope scenario can and cannot establish.

    The SMART-on-FHIR scenarios name a Bearer token the test suite was never given
    and sends as its own placeholder. Two facts are stated, both read rather than
    inferred: what the step named, and what scheme the request the system under
    test received actually carried. Where the two differ, a replay measures the
    endpoint's behaviour for an authenticated caller without an access token - the
    same thing the run measured - and not the scope enforcement the scenario is
    about, so the entry says so rather than letting the command look complete.
    """
    named = any(UNRESOLVED_TOKEN in (st.get("step") or "")
                for st in e["input"]["stepsExecuted"])
    if not named:
        return []
    m = _SCHEME.search((req or {}).get("head") or "")
    scheme = m.group(1) if m else ""
    w = [f"The step named `Bearer {UNRESOLVED_TOKEN}`: the test suite's own "
         "placeholder for a token, which this round was not configured to issue "
         "- it ran without an authorisation server."]
    if scheme and scheme.lower() != "bearer":
        w[0] += (f" The request the system under test received carries "
                 f"`Authorization: {scheme} …` instead — this laboratory's own "
                 f"endpoint credential — so no access token and no scope reached "
                 f"the endpoint in this run.")
    w[0] += (" A replay therefore establishes what the run established: how the "
             "endpoint answers a caller who presents no scope. It does not "
             "establish whether the endpoint enforces the scope the scenario "
             "names; that requires a token issued for it.")
    return w + [""]


@dataclass(frozen=True)
class QuotedBody:
    """One HTTP message body of one case, with the caption the quote carries.

    `what` names which half of the exchange this is, and `nbytes` the length the
    message had on the wire, which differs from the length of the text where the
    body arrived compressed or chunked.
    """
    what: str
    text: str
    nbytes: int


class EntryClause:
    """One documented case, as a subclause of section 4 or of section 5.

    The round is held because the body quoting limit is the document's and not
    the case's: every clause cuts at the same character count, and the JSON
    beside the document cuts at that same one.
    """

    def __init__(self, round_: Round, entry: dict):
        self.round = round_
        self.entry = entry

    def lines(self) -> list[str]:
        """The subclause: the case, its input, its expectation and what it got."""
        e = self.entry
        w: list[str] = []
        w.append(f"### {heading_of(e)}")
        w.append("")

        gap = e["gap"]
        gap_cell = (f"{gap['id']} · "
                    f"{CAT_TITLE.get(gap.get('category'), gap.get('category'))}"
                    if gap else "not attributed by `gap-analysis.json`")
        rows = [("Level, module", f"{e['level']} / {e['module']}"),
                ("Gap", gap_cell),
                ("Attributed to", e["attributedTo"]),
                ("Bears on", bears_on(gap)),
                ("Verdict", f"`{e['result']}`"),
                ("Outcome", e["outcomeLine"]),
                ("Official report", f"`{e['citations']['outcomeJson']}`")]
        if e["citations"].get("outcomeHtml"):
            rows.append(("Browsable", f"`{e['citations']['outcomeHtml']}`"))
        if e["citations"].get("trafficLog"):
            rows.append(("Traffic log", f"`{e['citations']['trafficLog']}`"))
        w.append("| | |")
        w.append("|---|---|")
        w += [f"| {k} | {md_escape(v)} |" for k, v in rows]
        w.append("")

        # ---- input --------------------------------------------------------------
        w.append("**Input data used**")
        w.append("")
        data = (e["example"] or {}).get("data") if e["example"] else None
        if data:
            w.append("Scenario Outline row: " + ", ".join(
                f"`{k}` = `{v}`" for k, v in data.items()) + ".")
            w.append("")
        if e["input"]["fixture"]:
            w.append(f"Fixture the step read, from inside the test suite image: "
                     f"`{e['input']['fixture']}`.")
            w.append("")
        if e["input"]["stepsExecuted"]:
            w.append("Steps executed, as the test suite resolved them:")
            w.append("")
            for n, st in enumerate(e["input"]["stepsExecuted"], start=1):
                step = (st["step"] or "").strip().replace("\n", "\n   ")
                w.append(f"{n}. `{st['result']}` — {step}")
            w.append("")
        req = e["input"]["request"]
        if req:
            w.append("Request as the system under test received it:")
            w.append("")
            w += fence(redact(req["head"]), "http")
            if req.get("body"):
                w += self.body_block(QuotedBody(
                    "Request body", req["body"], req.get("bodyBytes") or 0))
        elif e["input"]["suiteCurl"]:
            w.append("The traffic log records no request for this case. The request "
                     "step the suite logged was:")
            w.append("")
            w += fence(redact(e["input"]["suiteCurl"]), "sh")
        else:
            w.append("No request of this case's own: see the note under *Output "
                     "received*.")
            w.append("")

        # ---- expected -----------------------------------------------------------
        w.append("**Output expected**")
        w.append("")
        if e["expected"]["assertion"]:
            w.append("The assertion that was made:")
            w.append("")
            w += fence(e["expected"]["assertion"].strip(), "gherkin")
        # `GAP-ANALYSIS.md` records "see the quoted step" where the assertion is already
        # its own statement of the expectation. Repeating that here would add a line
        # that tells the reader nothing.
        if e["expected"]["inFhirTerms"] and \
                e["expected"]["inFhirTerms"].strip() != "see the quoted step":
            w.append(f"In FHIR terms: {e['expected']['inFhirTerms']}")
            w.append("")
        if gap.get("reason"):
            w.append(f"Attributed to {gap['id']} because {gap['reason']}.")
            w.append("")

        # ---- received -----------------------------------------------------------
        w.append("**Output received**")
        w.append("")
        rsp = e["received"]["response"]
        if rsp:
            w.append("Response as the system under test sent it"
                     + (f", body {rsp['transferEncoding']}-encoded on the wire and "
                        f"decoded here" if rsp.get("transferEncoding") else "") + ":")
            w.append("")
            w += fence(redact(rsp["head"]), "http")
            if rsp.get("body"):
                w += self.body_block(QuotedBody(
                    "Response body", rsp["body"], rsp.get("bodyBytes") or 0))
        elif e["received"]["note"]:
            note = e["received"]["note"]
            w.append(note[:1].upper() + note[1:] + ".")
            w.append("")
        for ev in e["received"]["evaluations"]:
            w.append("FHIRPath evaluation the test suite recorded:")
            w.append("")
            w += fence(f"{ev['title'].strip()}\n-> {ev['values'].strip()}")
        if e["received"]["errorType"]:
            w.append(f"The error the test suite raised, "
                     f"`{e['received']['errorType']}`:")
            w.append("")
            w += fence((e["received"]["message"] or "").strip())

        # ---- reproduce ----------------------------------------------------------
        w.append("**How to reproduce**")
        w.append("")
        if e["reproduce"]:
            # Which credential the command needs is a property of the request that was
            # replayed, so the sentence that introduces it has to follow the command
            # rather than name the endpoint's user in every case.
            if any(line.startswith("TOKEN=") for line in e["reproduce"]):
                w.append("From the repository root, with the round's deployment up "
                         "and a freshly minted token of this scenario's scope (clause "
                         "3.1):")
            else:
                w.append("With the round's deployment up and the two variables of "
                         "clause 3.1 exported:")
            w.append("")
            w += fence("\n".join(e["reproduce"]), "sh")
            if (req or {}).get("body"):
                w.append("`request-body.json` is the request body quoted above, saved "
                         "unchanged.")
                w.append("")
            w += token_note(e, req)
            if e["outcomeLine"]:
                w.append(f"In this round: {e['outcomeLine']}.")
                w.append("")
        elif gap.get("requestContext") == "capability" and \
                e["received"]["evaluations"]:
            # The assertion is over the CapabilityStatement, and the suite recorded
            # both the FHIRPath it evaluated and the value it got. Fetching the
            # statement and evaluating that same expression reproduces the finding
            # exactly, without running the feature, which is what a developer wants.
            base = e.get("baseUrl") or ""
            w.append("This case asserts over the CapabilityStatement and makes no "
                     "request of its own. Fetch the statement and evaluate the "
                     "expression the test suite evaluated:")
            w.append("")
            paths = "\n".join(f"#   {ev['title'].split(' for: ', 1)[-1].strip()}"
                              for ev in e["received"]["evaluations"])
            w += fence(f'BASE={base}\n'
                       f'curl -s -u "$SUT_USER:$SUT_PASSWORD" \\\n'
                       f'     -H \'Accept: application/fhir+json\' \\\n'
                       f'     "$BASE/metadata" > /tmp/capabilitystatement.json\n'
                       f'# the expression(s) the suite evaluated, and what it got,\n'
                       f'# are quoted under *Output received* above:\n'
                       f'{paths}', "sh")
            w.append("The full scenario, if the step sequence itself is in question:")
            w.append("")
            w += fence(f"make test-{e['level'].lower()}   "
                       f"# the whole level; the case is {e['feature']}:"
                       f"{e['featureLine']}", "sh")
        else:
            w.append("This case makes no request of its own, so there is nothing to "
                     "replay in isolation. Reproduce it by running the feature it "
                     "belongs to:")
            w.append("")
            w += fence(f"make test-{e['level'].lower()}   "
                       f"# the whole level; the case is {e['feature']}:"
                       f"{e['featureLine']}", "sh")
        return w

    def body_block(self, quote: QuotedBody) -> list[str]:
        """One body, quoted in full or cut with a statement of what was cut.

        A cut quote names the sha256 of the complete body and the command that
        reads it back out of the archive, so the entry stays verifiable without
        carrying a megabyte of one resource. The fence is always JSON: both
        halves of a FHIR exchange carry a JSON body or no body at all.
        """
        body, nbytes, what = quote.text, quote.nbytes, quote.what
        limit = self.round.body_limit
        archive_dir = self.entry["archiveDir"]
        traffic = self.entry["citations"].get("trafficLog") or ""
        out: list[str] = []
        digest = hashlib.sha256((body or "").encode("utf-8")).hexdigest()
        if len(body or "") <= limit:
            out.append(f"{what} ({len(body or '')} characters, "
                       f"{nbytes} bytes on the wire, sha256 `{digest}`):")
            out.append("")
            out += fence(body, "json")
            return out
        omitted = len(body) - limit
        out.append(f"{what} ({len(body)} characters, {nbytes} bytes on the wire, "
                   f"sha256 `{digest}`) — the first {limit} characters:")
        out.append("")
        out += fence(body[:limit], "json")
        out.append(f"The remaining {omitted} character(s) are not quoted. The "
                   f"complete message is in this round's own archive, in the test "
                   f"suite's traffic view for this case — the sha256 above is of the "
                   f"whole message, so a recovered copy can be checked against it:")
        out.append("")
        rel = traffic.split("official/extracted/debug-report/")[-1] if traffic else ""
        out += fence(f"unzip -p {archive_dir}/official/debug-report.zip \\\n"
                     f"  '{rel}' > /tmp/exchange.html", "sh")
        return out


_AUTH = re.compile(r'(?im)^(\s*authorization\s*:\s*)(.*)$')
_AUTH_INLINE = re.compile(r'(?i)(-H\s+["\']?Authorization:\s*)([^"\'\n]*)')
_BASIC = re.compile(r'(?i)\b(Basic|Bearer)\s+[A-Za-z0-9+/=._\-]{8,}')


def _hide(value: str) -> bool:
    """Whether this header value is a credential at all.

    The test suite sends its own unresolved placeholder as a Bearer token in the
    SMART-on-FHIR scenarios, and that it did so is the evidence those cases rest
    on - it is what `GAP-ANALYSIS.md` cites to place them outside the product.
    Replacing it would remove the finding rather than a secret, so a value that is
    the placeholder is kept.

    A value that has already been withheld is kept as well, so that this pass is
    idempotent: the entries are masked where they are built, and masking a marker
    a second time would read its text as a Basic credential and replace the
    token's note - which names the hash record - with the wrong one.
    """
    value = value or ""
    if UNRESOLVED_TOKEN in value:
        return False
    return REDACTED not in value and REDACTED_TOKEN not in value


def _marker(value: str) -> str:
    """Which withholding note belongs to this value.

    The two credentials are not interchangeable and the reader is told where to
    look for each: the endpoint's Basic credential is published in the bundle,
    an access token is published only as a hash.
    """
    return REDACTED_TOKEN if (value or "").lstrip().lower().startswith("bearer") \
        else REDACTED


def _withhold(value: str) -> str:
    """One `Authorization` value with its credential out and its scheme kept.

    The scheme is not a credential and it is load-bearing: clause 3 distinguishes
    a request that carried an access token from one that carried this
    laboratory's endpoint credential, and a case's replay command picks which of
    the two it needs by reading it back off this header.
    """
    scheme, sep, _rest = (value or "").strip().partition(" ")
    if sep and scheme.lower() in ("basic", "bearer", "digest"):
        return f"{scheme} {_marker(value)}"
    return _marker(value)


def redact(text: str) -> str:
    """The credential out, and nothing else - see clause 3 of the document."""
    out = _AUTH.sub(lambda m: m.group(1) + (_withhold(m.group(2)) if _hide(m.group(2))
                                            else m.group(2)), text or "")
    out = _AUTH_INLINE.sub(lambda m: m.group(1) + (_withhold(m.group(2)) if _hide(m.group(2))
                                                   else m.group(2)), out)
    return _BASIC.sub(lambda m: m.group(0) if not _hide(m.group(0))
                      else f"{m.group(1)} {_marker(m.group(0))}", out)


def mask_message(msg: dict | None) -> dict | None:
    """One recorded HTTP message with its credential withheld.

    Applied where the entry is built rather than only where it is rendered,
    because both forms of this annex are published and the machine-readable one
    carries the raw message: a `Connect` round presents a real access token, so an
    unmasked `case-evidence.json` would publish a live credential. The round's
    publish-time scan (scripts/lib/redact_credentials.py) is what proved this
    necessary - it caught two tokens here - and it remains the backstop.
    """
    if not isinstance(msg, dict):
        return msg
    out = dict(msg)
    for key in ("head", "body"):
        if out.get(key):
            out[key] = redact(out[key])
    return out


# =============================================================================
# Entry point
# =============================================================================

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-dir", type=Path, required=True,
                    help="the round's report bundle")
    ap.add_argument("--out-md", type=Path,
                    help="default: <run-dir>/CASE-EVIDENCE.md")
    ap.add_argument("--out-json", type=Path,
                    help="default: <run-dir>/case-evidence.json")
    ap.add_argument("--generated-at",
                    help="override the timestamp, so two rounds diff cleanly")
    ap.add_argument("--max-body", type=int, default=MAX_BODY,
                    help=f"characters of a body quoted in full (default {MAX_BODY})")
    ap.add_argument("--strict", action="store_true",
                    help="exit non-zero when a failing case could not be documented")
    args = ap.parse_args()

    run_dir = args.run_dir.resolve()
    if not run_dir.is_dir():
        die(f"no run directory at {run_dir}")

    results = load_json(run_dir / "analysis" / "results.json",
                        "analysis/results.json")
    gap_doc = load_json_if_readable(run_dir / "gap-analysis.json",
                                    "gap-analysis.json")
    if gap_doc is None:
        print("case_evidence.py: gap-analysis.json is absent; entries will carry "
              "no gap id and no expectation in FHIR terms. Run "
              "'make gap-report' for this round first.", file=sys.stderr)

    generated = args.generated_at or datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    round_ = Round(results=results, gap_doc=gap_doc, bundle=Bundle(run_dir),
                   gaps=gap_lookup(gap_doc), generated_at=generated,
                   body_limit=args.max_body)
    analysis = build(round_)

    out_md = args.out_md or (run_dir / "CASE-EVIDENCE.md")
    out_json = args.out_json or (run_dir / "case-evidence.json")
    out_md.write_text(render_markdown(round_, analysis), encoding="utf-8")
    out_json.write_text(json.dumps(
        {"runId": results.get("runId"), "generatedAt": generated,
         "generator": GENERATOR, "audience": "InterSystems IRIS for Health developers",
         "authoritativeSource": "<variant>/official/test-report.zip",
         # Quoted from gap-analysis.json, not resolved again: every case below
         # carries the Rollen that assumption attributed it to, and a consumer
         # that read the cases without it would weigh them against nothing.
         "roleAssumption": (gap_doc or {}).get("roleAssumption") or {},
         "roleAttribution": (gap_doc or {}).get("roleAttribution") or {},
         "maxBodyCharacters": args.max_body,
         "entries": [round_.capped(e) for e in analysis["entries"]]},
        indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    entries = analysis["entries"]
    missing = [e for e in entries if not e["received"]["response"]]
    print(f"  {len(entries)} failing case(s) documented, "
          f"{len(entries) - len(missing)} with a recorded exchange", file=sys.stderr)
    for e in missing:
        print(f"  no exchange: {heading_of(e)} — {e['received']['note']}",
              file=sys.stderr)
    if args.strict and missing:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
