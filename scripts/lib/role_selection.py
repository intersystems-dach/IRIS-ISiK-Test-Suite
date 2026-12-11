#!/usr/bin/env python3
# =============================================================================
# role_selection.py - resolve an ISiK Akteur/Rolle selection, and say where it
#                     came from
# =============================================================================
# ISiK states its requirements at two levels, and the difference decides what a
# gap means:
#
#   Rolle   a CapabilityStatement that carries actual capabilities - the
#           interactions, search parameters and operations a system must serve.
#   Akteur  a CapabilityStatement that carries none of its own, only an
#           `imports` list of the Rollen it is composed of. This is the
#           deployable system type, and it is the level the
#           Bestaetigungsverfahren binds its tables to: "Ein Akteur ist zu
#           verstehen als ein System, das in einer bestimmten Rolle fungiert"
#           (gematik, "Bestaetigungsrelevante Systeme", Stufe 5). Each module's
#           Bestaetigungsrelevanz table names an Akteur as the concrete
#           requirement for each bestaetigungsrelevantes System.
#
# So "which role was assumed" is not presentation. A finding against
# ISiKCapabilityStatementMetadatenErzeugenRolle blocks nothing at all for a
# Dokumenten-Server, because that Akteur imports it with `MAY`; the same finding
# against ISiKCapabilityStatementStammdatenRolle blocks nine of the ten Akteure.
# A report that does not state the assumed role cannot be read either way.
#
# WHAT THIS MODULE DOES NOT DO. It does not choose the tests to execute. A
# complete run is executed once and partitioned afterwards, because the official
# feature files already carry their Rolle as a tag and the ten Akteure overlap
# heavily: selecting per Akteur would mean 546 feature executions against the 188
# distinct features that exist. See scripts/60-run-tests.sh and
# gap-analysis/build_index.py's resolve_feature_roles.
#
# PROVENANCE IS PART OF THE ANSWER. Every report has to say not just which role
# was assumed but on whose authority, so a reader can tell a measurement against
# a declared role from one against a guess. The four states are below in
# PROVENANCE, and `selected-and-contradicted` is a finding in its own right
# rather than an error to resolve silently: if the operator asked for one set and
# the SUT's own CapabilityStatement claims another, both facts belong in the
# report.
# =============================================================================
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent

SELECT_ALL = "all"

PROVENANCE = {
    "default-all": "no role was selected, so every Akteur the loaded ISiK "
                   "packages define was assumed",
    "selected": "the operator selected the role for this round",
    "declared": "no role was selected; the role was taken from the SUT's own "
                "CapabilityStatement.instantiates",
    "selected-and-contradicted": "the operator selected the role, and the SUT's "
                                 "own CapabilityStatement.instantiates claims a "
                                 "different set",
}

# The prefix every ISiK CapabilityStatement id carries. Stripped when matching a
# name the operator typed, so `--roles=BasisServerAkteur` works as well as the
# full `ISiKCapabilityStatementBasisServerAkteur` and as well as the canonical
# URL. Upstream is itself inconsistent about it: the Rolle tags in the feature
# files carry the prefix and the two Akteur tags do not.
ID_PREFIX = "ISiKCapabilityStatement"


class RoleSelectionError(ValueError):
    """An operator-supplied selection that cannot be resolved.

    Carries the message the caller should print verbatim: it lists every valid
    name, which is the only useful response to a typo.
    """


def _segment(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def _norm(text: str) -> str:
    """A name reduced to what a comparison should ignore.

    Case, the `ISiKCapabilityStatement` prefix, and every character that is not
    a letter or a digit. The last of those is not cosmetic: 5.1.3 ships a
    CapabilityStatement whose `name` is
    `ISiKCapabilityStatementVitalSignStandardSource Rolle`, with a space in the
    middle, and another with a stray hyphen. Matching is done against the
    canonical's last segment, which has neither defect, but an operator reading
    the names out of the published guide will type what the guide shows.
    """
    t = re.sub(r"[^A-Za-z0-9]+", "", text or "").lower()
    p = ID_PREFIX.lower()
    while t.startswith(p):
        t = t[len(p):]
    return t


def locate_index(explicit: Path | None = None,
                 suite_version: str | None = None) -> Path:
    """The attribution index to resolve names against, and it is a citation.

    Three candidates, in falling order of authority:

      1. what the caller named, which is never second-guessed;
      2. gap-analysis/index.json, built by `make packages` from the FHIR
         packages THIS round resolved. Preferred because a round's role
         catalogue must come from the packages the round validated against;
      3. generated/testsuite-<version>/gap-analysis-index.json, the index
         published with the pinned suite release.

    (3) exists so that `--roles` can be refused for a typo before `make
    packages` has run - the operator gets the catalogue at the first command
    instead of after the package fetch. The round still records which file
    answered, because (2) and (3) can disagree: (3) was built against the
    packages of its release, and a round may have resolved newer ones.
    """
    if explicit:
        return Path(explicit)
    built = REPO / "gap-analysis" / "index.json"
    if built.is_file():
        return built
    if suite_version:
        shipped = (REPO / "generated" / f"testsuite-{suite_version}"
                   / "gap-analysis-index.json")
        if shipped.is_file():
            return shipped
    shipped = sorted((REPO / "generated").glob(
        "testsuite-*/gap-analysis-index.json"))
    if shipped:
        return shipped[-1]
    raise RoleSelectionError(
        "no attribution index was found, so no Akteur or Rolle can be named.\n"
        f"  Expected {built.relative_to(REPO)} or a published index under "
        "generated/.\n"
        "  Run: make packages")


def declared_rollen(metadata: dict) -> list[str]:
    """The Rolle canonicals a SUT's own CapabilityStatement claims.

    `instantiates` is where the ISiK Akteur definitions require it: each
    Akteur's `description` states that an implementing system SHALL declare
    `kind = instance`, its software name and version, and the canonicals of the
    Rollen it implements. A system that declares none is not an error here - it
    is a finding, and the caller reports it as one.
    """
    return sorted({u for u in (metadata.get("instantiates") or []) if u})


def _read_index(index_path: Path) -> dict:
    """The attribution index, or a RoleSelectionError naming how to build one."""
    try:
        return json.loads(Path(index_path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RoleSelectionError(
            f"the attribution index {index_path} cannot be read ({exc}).\n"
            "  It is written by gap-analysis/build_index.py, which "
            "`make packages` runs.\n"
            "  Run: make packages") from exc
    except ValueError as exc:
        raise RoleSelectionError(
            f"the attribution index {index_path} is not valid JSON ({exc})") from exc


def load_feature_reach(index_path: Path) -> dict:
    """Which indexed features each Rolle reaches, and how many reach none.

    The scope a selection resolves to is a statement about the SPECIFICATION;
    what a round measures is a statement about the pinned SUITE, and the two are
    not the same set. Suite 2.7.0 carries a feature tag for 6 of the 30 Rollen
    the ISiK packages define, over 30 of its 220 features - so a selection of,
    say, `ISiKCapabilityStatementVitalSignStandardSourceAkteur` is a valid scope
    that nothing in that round measures, and a report scoped to it would state
    no gaps. "No gaps found" and "nothing was measured" must never render
    identically, which is why the reach travels with the selection into every
    document rather than being left to the reader to infer.

    Feature paths rather than counts, because a feature may carry several Rollen
    (one carries five) and the number a selection reaches is therefore the size
    of a union, not a sum.
    """
    doc = _read_index(index_path)
    features = doc.get("features") or {}
    by_rolle: dict[str, list[str]] = {}
    without = 0
    for rel, rec in features.items():
        rollen = rec.get("rollen") or []
        if not rollen and not (rec.get("akteure") or []):
            without += 1
        for url in rollen:
            by_rolle.setdefault(url, []).append(rel)
    return {"byRolle": by_rolle, "indexedFeatures": len(features),
            "withoutRole": without}


def load_role_graph(index_path: Path) -> tuple[dict, dict]:
    """(roleGraph, capabilityStatements) out of a built attribution index."""
    doc = _read_index(index_path)

    conf = doc.get("conformance") or {}
    graph = conf.get("roleGraph")
    statements = conf.get("capabilityStatements") or {}
    if not graph:
        raise RoleSelectionError(
            f"{index_path} carries no conformance.roleGraph, so it was built "
            "before this rig understood Akteure and Rollen.\n"
            "  Rebuild it: make packages")
    return graph, statements


def catalogue(graph: dict, statements: dict,
              reach: dict | None = None) -> list[dict]:
    """Every selectable name, Akteure first, for an error message or `--list`.

    `features` is how many of the pinned suite's feature files the entry
    reaches - a union over an Akteur's Rollen, since one feature may carry
    several - and None when the caller did not supply a reach. It is `0` for an
    entry the suite tags nowhere, which is a selectable scope that this round
    would measure nothing against.
    """
    by_rolle = (reach or {}).get("byRolle") or {}

    def _reached(urls) -> int | None:
        if reach is None:
            return None
        hit: set[str] = set()
        for u in urls:
            hit.update(by_rolle.get(u) or [])
        return len(hit)

    rows = []
    for url, rec in sorted(graph.get("akteure", {}).items()):
        edges = rec.get("rollen") or []
        rows.append({"canonical": url, "id": _segment(url), "class": "akteur",
                     "title": (statements.get(url) or {}).get("name"),
                     "rollen": len(edges),
                     "features": _reached(e["canonical"] for e in edges)})
    for url, rec in sorted(graph.get("rollen", {}).items()):
        # `importedBy` is carried because a statement no Akteur imports is a
        # selectable scope but not a Rolle, and the catalogue is the one place an
        # operator chooses from. Under suite 2.7.0 seven of the thirty entries
        # here are the ISiK Stufe 3 module statements, which nothing imports.
        rows.append({"canonical": url, "id": _segment(url), "class": "rolle",
                     "title": (statements.get(url) or {}).get("name"),
                     "importedBy": len(rec.get("importedBy") or []),
                     "rollen": 0, "features": _reached([url])})
    return rows


def _catalogue_text(graph: dict, statements: dict,
                    reach: dict | None = None) -> str:
    lines = []
    rows = catalogue(graph, statements, reach)
    ak = [r for r in rows if r["class"] == "akteur"]
    ro = [r for r in rows if r["class"] == "rolle"]

    def _suffix(r) -> str:
        n = r.get("features")
        if n is None:
            return ""
        return (f"  - {n} feature(s)" if n else
                "  - NO feature of the pinned suite carries it")

    lines.append(f"  Akteure ({len(ak)}) - a bestaetigungsrelevantes System is "
                 "confirmed against one or more of these:")
    for r in ak:
        lines.append(f"    {r['id']}  ({r['rollen']} Rollen){_suffix(r)}")
    # Imported and unreferenced are counted apart, because "Rolle" means a
    # statement an Akteur imports everywhere else in this rig - in the
    # catalogue row of every report, in the index's `rollenUnreferenced` and in
    # `make check`'s census. A heading here that counted all of them would make
    # one document state two different numbers for the same word.
    unref = [r for r in ro if not r.get("importedBy")]
    imported = [r for r in ro if r.get("importedBy")]
    lines.append(f"  Rollen ({len(imported)}) - selectable directly, for a "
                 "partial measurement:")
    for r in imported:
        lines.append(f"    {r['id']}{_suffix(r)}")
    if unref:
        lines.append(f"  CapabilityStatements no Akteur imports ({len(unref)}) "
                     "- selectable, but no Akteur requires them, so a scope of "
                     "one blocks no confirmation:")
        for r in unref:
            lines.append(f"    {r['id']}{_suffix(r)}")
    lines.append(f"  {SELECT_ALL!r} selects every Akteur, which is also what an "
                 "unset selection means.")
    if reach is not None:
        n_un = sum(1 for r in rows if not r.get("features"))
        if n_un:
            # Stated once, at the foot, as a property of the SUITE and not of
            # the specification: the Rollen are defined, the suite simply does
            # not exercise them, and an operator choosing a scope has to know
            # which of the two they are looking at.
            lines.append(
                f"  {n_un} of the {len(rows)} entries above are carried by no "
                f"feature of the pinned suite; its {reach.get('withoutRole')} "
                f"of {reach.get('indexedFeatures')} feature files that carry no "
                "Rolle at all are reported role-independently.")
    return "\n".join(lines)


def parse_spec(spec: str | None) -> list[str]:
    """The operator's selection string, split. Commas, spaces or both."""
    return [t for t in re.split(r"[,\s]+", (spec or "").strip()) if t]


def resolve(graph: dict, statements: dict, spec: str | None,
            declared: list[str] | None = None,
            reach: dict | None = None) -> dict:
    """Resolve a selection into the Akteure and Rollen a report is scoped to.

    `spec` is what the operator asked for: a list of Akteur or Rolle names,
    `all`, or nothing. `declared` is what the SUT's own
    CapabilityStatement.instantiates claims, when it has been read.

    An explicit selection wins over the declaration, and a disagreement is
    recorded rather than reconciled. Letting the SUT's declaration narrow the
    scope would be circular - the declaration is itself under test, so a system
    that omits a Rolle from `instantiates` would thereby excuse itself from the
    tests that would have found it missing.

    `reach` is load_feature_reach()'s result, when the caller has it. It does
    not change the scope - it records how much of the scope the pinned suite can
    actually measure, which is what keeps "no gaps for this Akteur" from reading
    the same as "no feature of this suite bears on this Akteur".
    """
    names = parse_spec(spec)
    akteure_all = graph.get("akteure") or {}
    rollen_all = graph.get("rollen") or {}

    wants_all = not names or [n.lower() for n in names] == [SELECT_ALL]
    warnings: list[str] = []

    if wants_all:
        chosen_akteure = sorted(akteure_all)
        chosen_rollen_direct: list[str] = []
        provenance = "default-all"
        if names:
            # `all` typed out is a decision, not an absence of one. The
            # distinction matters in a report: "every role was assumed because
            # none was named" and "every role was asked for" are different
            # claims about who is accountable for the scope.
            provenance = "selected"
    else:
        by_norm: dict[str, list[str]] = {}
        for url in list(akteure_all) + list(rollen_all):
            by_norm.setdefault(_norm(_segment(url)), []).append(url)
        # Then the statements' own `name`s, for the one shape `_norm` cannot
        # reduce to the canonical segment: 5.1.3 names the Terminologie Rolle
        # `ISiKCapabilityISiKCapabilityStatementTerminologieRolle`, with the
        # prefix doubled and interleaved, so no amount of prefix-stripping gets
        # from it to `TerminologieRolle`. The catalogue this rig prints shows
        # that name as the Rolle's title, and refusing the string it displays
        # would be a defect of this tool rather than of upstream.
        #
        # Names are added only where they do not collide with a segment key,
        # and only after the segment pass: a name is free text, and letting one
        # join an existing key would turn another statement's unambiguous
        # canonical into an "ambiguous, give the URL" error. Two names reducing
        # to the same new key do land in one list, which raises that error - the
        # right answer, since neither name identifies one statement.
        aliases: dict[str, list[str]] = {}
        for url in list(akteure_all) + list(rollen_all):
            key = _norm((statements.get(url) or {}).get("name") or "")
            if key and key not in by_norm:
                aliases.setdefault(key, []).append(url)
        by_norm.update(aliases)
        chosen_akteure, chosen_rollen_direct = [], []
        for name in names:
            if name.lower() == SELECT_ALL:
                raise RoleSelectionError(
                    f"{SELECT_ALL!r} cannot be combined with a named role; it "
                    "already means every Akteur.\n"
                    f"{_catalogue_text(graph, statements)}")
            hits = by_norm.get(_norm(name)) or (
                [name] if name in akteure_all or name in rollen_all else [])
            if not hits:
                raise RoleSelectionError(
                    f"{name!r} is not an Akteur or a Rolle of the loaded ISiK "
                    "packages.\n"
                    f"{_catalogue_text(graph, statements)}")
            if len(hits) > 1:
                raise RoleSelectionError(
                    f"{name!r} matches {len(hits)} CapabilityStatements "
                    f"({', '.join(sorted(hits))}); give the canonical URL.")
            url = hits[0]
            bucket = chosen_akteure if url in akteure_all else chosen_rollen_direct
            if url not in bucket:
                bucket.append(url)
        provenance = "selected"

    # The Rollen the selection covers, and with what force. An Akteur's own
    # expectation governs: the same Rolle is SHALL under one Akteur and MAY under
    # another, and `SHALL` from any selected Akteur wins over `MAY` from another,
    # because the measurement has to hold the system to the strictest role it was
    # asked to present.
    rollen: dict[str, dict] = {}

    def _note(url: str, expectation: str | None, via: str | None) -> None:
        row = rollen.setdefault(url, {"expectation": None, "viaAkteure": [],
                                      "namedDirectly": False})
        if via:
            row["viaAkteure"].append({"akteur": via, "expectation": expectation})
        else:
            row["namedDirectly"] = True
        if expectation == "SHALL" or row["expectation"] is None:
            row["expectation"] = expectation

    for a in chosen_akteure:
        for edge in akteure_all[a].get("rollen") or []:
            exp = edge.get("expectation")
            if exp is None:
                # Unstated upstream. Treated as mandatory and said so, because
                # the alternative - treating it as optional - would quietly
                # shrink what the round is held to.
                exp = "SHALL"
                warnings.append(
                    f"{_segment(a)} imports {_segment(edge['canonical'])} with "
                    "no imports-expectation extension; treated as SHALL")
            _note(edge["canonical"], exp, a)
    for r in chosen_rollen_direct:
        # A Rolle named on its own is held to SHALL: the operator asked for it,
        # so there is no Akteur whose MAY could excuse it.
        _note(r, "SHALL", None)

    out = {
        "requested": spec if spec is not None else "",
        "provenance": provenance,
        "provenanceMeaning": PROVENANCE[provenance],
        "akteure": [{"canonical": a, "id": _segment(a),
                     "name": (statements.get(a) or {}).get("name"),
                     "rollen": akteure_all[a].get("rollen") or []}
                    for a in chosen_akteure],
        "rollenNamedDirectly": [{"canonical": r, "id": _segment(r),
                                 "name": (statements.get(r) or {}).get("name")}
                                for r in chosen_rollen_direct],
        "rollen": {u: {**v, "id": _segment(u),
                       "name": (statements.get(u) or {}).get("name")}
                   for u, v in sorted(rollen.items())},
        "warnings": warnings,
    }
    out["shallRollen"] = sorted(u for u, v in rollen.items()
                                if v["expectation"] == "SHALL")
    out["mayRollen"] = sorted(u for u, v in rollen.items()
                              if v["expectation"] == "MAY")

    if reach is not None:
        by_rolle = reach.get("byRolle") or {}
        measured: set[str] = set()
        unmeasured: list[str] = []
        for url in rollen:
            hits = by_rolle.get(url) or []
            rollen[url]["features"] = len(hits)
            measured.update(hits)
            if not hits:
                unmeasured.append(url)
        out["reach"] = {
            "indexedFeatures": reach.get("indexedFeatures"),
            "withoutRole": reach.get("withoutRole"),
            "featuresInScope": len(measured),
            "rollenMeasured": len(rollen) - len(unmeasured),
            "rollenUnmeasured": sorted(unmeasured),
        }
        # One warning, not one per Rolle. Under a suite that tags few of its
        # features, most of the scope is unmeasured and a warning per Rolle
        # would be two dozen lines that an operator learns to scroll past -
        # which is how the one case that matters gets missed.
        if unmeasured:
            shown = ", ".join(_segment(u) for u in sorted(unmeasured)[:4])
            more = len(unmeasured) - 4
            warnings.append(
                f"{len(unmeasured)} of the {len(rollen)} Rollen in scope are "
                "carried by no feature of the pinned test suite, so this round "
                f"measures nothing against them: {shown}"
                + (f", and {more} more" if more > 0 else "")
                + ". A report scoped to one of them states no gaps because "
                  "nothing bore on it, which is not a conformance statement.")
        if not measured:
            warnings.append(
                "NO feature of the pinned test suite carries any Rolle in this "
                "scope. The round still executes and still produces results, "
                "but no result can be attributed to the selected scope.")

    if declared is not None:
        out["declared"] = sorted(declared)
        missing = sorted(set(out["shallRollen"]) - set(declared))
        extra = sorted(set(declared) - set(rollen))
        out["declaredMissing"] = missing
        out["declaredBeyondSelection"] = extra
        if not names and declared:
            out["provenance"] = "declared"
            out["provenanceMeaning"] = PROVENANCE["declared"]
        elif names and (missing or extra):
            out["provenance"] = "selected-and-contradicted"
            out["provenanceMeaning"] = PROVENANCE["selected-and-contradicted"]
    return out


def check_declaration(metadata: dict | None, selection: dict) -> dict:
    """Whether the SUT declares the roles it is being measured against.

    This is a conformance test, not bookkeeping. Every ISiK Akteur definition
    carries the same requirement in its `description`: an implementing system's
    own CapabilityStatement SHALL be a `kind = instance` statement, SHALL name
    its software and version, and SHALL list in `instantiates` the canonical of
    every Rolle it implements. The official test suite checks none of this - it
    asks the server for capabilities it was told to have, never whether the
    server says it has them - so without this check a system could pass every
    scenario of an Akteur while publishing a CapabilityStatement that claims no
    Akteur at all, which is exactly what a client performing capability
    discovery would act on.

    Findings are returned, never raised. A declaration defect is a result of the
    round and belongs in the report next to the scenario results; it must not
    stop the round that would produce the rest of the evidence.

    `missingRollen` is scoped to the SHALL Rollen of the selection: a Rolle
    imported with `MAY` is not required, so its absence from `instantiates` is
    not a finding. `undeclaredBeyondSelection` is the mirror image and is
    reported without a verdict - a system may legitimately implement more than
    the round measured, and the only honest statement is that those claims were
    not tested here.
    """
    findings: list[dict] = []
    out = {
        "checked": metadata is not None,
        "kind": None, "software": None, "softwareVersion": None,
        "instantiates": [], "findings": findings,
    }
    if metadata is None:
        out["note"] = ("the SUT's CapabilityStatement was not read, so its role "
                       "declaration was not tested")
        return out

    out["kind"] = metadata.get("kind")
    software = metadata.get("software") or {}
    out["software"] = software.get("name")
    out["softwareVersion"] = software.get("version")
    out["instantiates"] = declared_rollen(metadata)

    def _finding(code: str, text: str, got=None) -> None:
        findings.append({"code": code, "requirement": text, "observed": got})

    if out["kind"] != "instance":
        _finding(
            "kind-not-instance",
            "the CapabilityStatement of an implementing system SHALL have "
            "kind = instance; a requirements statement describes what a system "
            "must do, not what this one does",
            out["kind"])
    if not out["software"]:
        _finding("software-name-missing",
                 "the CapabilityStatement SHALL name the software it describes "
                 "(software.name)", out["software"])
    if not out["softwareVersion"]:
        _finding("software-version-missing",
                 "the CapabilityStatement SHALL state the version of that "
                 "software (software.version)", out["softwareVersion"])

    declared = set(out["instantiates"])
    missing = [u for u in selection.get("shallRollen", []) if u not in declared]
    out["missingRollen"] = missing
    out["undeclaredBeyondSelection"] = sorted(
        declared - set(selection.get("rollen") or {}))
    if missing:
        _finding(
            "instantiates-incomplete",
            "the CapabilityStatement SHALL list in `instantiates` the canonical "
            "of every Rolle the system implements; "
            f"{len(missing)} Rolle(s) this round measured as mandatory are "
            "absent",
            [_segment(u) for u in missing])
    return out


def features_for(selection: dict, features: dict) -> dict:
    """Partition the suite's features by whether the selection covers them.

    Three buckets, and the third is the one that must never be dropped
    silently: 15 of suite 3.0.9's 203 features carry no role tag at all (the
    seven Connect and eight Labor features), so no Akteur reaches them. They
    belong in the consolidated report, named, rather than vanishing from a
    per-role one.
    """
    covered, outside, unroled = [], [], []
    scope = set(selection["rollen"]) | {
        a["canonical"] for a in selection["akteure"]}
    for rel, feat in sorted(features.items()):
        tags = set(feat.get("rollen") or []) | set(feat.get("akteure") or [])
        if not tags:
            unroled.append(rel)
        elif tags & scope:
            covered.append(rel)
        else:
            outside.append(rel)
    return {"covered": covered, "outsideSelection": outside,
            "withoutRole": unroled}


# -----------------------------------------------------------------------------
# Reporting
# -----------------------------------------------------------------------------
# Every document this rig generates has to state which Akteur its results were
# read against and on whose authority, and the statement has to be the same
# statement in each of them. The wording therefore lives here, next to the
# resolution it describes, rather than being written out three times in three
# generators - a sentence duplicated across documents is a sentence that gets
# corrected in one copy.
#
# Both languages, because the board and product documents are published in both
# and a translation that drifts from its original is worse than none.
PROVENANCE_DE = {
    "default-all": "keine Rolle ausgewählt - es wurden alle Akteure der geladenen "
                   "ISiK-Pakete angenommen",
    "selected": "die Rolle wurde für diese Messung ausgewählt",
    "declared": "keine Rolle ausgewählt - die Rolle wurde dem "
                "CapabilityStatement.instantiates des Prüflings entnommen",
    "selected-and-contradicted": "die Rolle wurde ausgewählt, und das "
                                 "CapabilityStatement.instantiates des Prüflings "
                                 "nennt eine andere Menge",
}

# What a reader has to be told before any count in the document can be read.
# Keyed by language; the value of each entry is the heading and the lead
# paragraph, so a generator inserts a section rather than composing one.
ASSUMPTION_HEADING = {
    "en": "Assumed role (Akteur / Rolle)",
    "de": "Angenommene Rolle (Akteur / Rolle)",
}

# Where the selection came from, as 60-run-tests.sh records it into run.json.
# Translated by pattern rather than by lookup because one of the three carries
# the path the configuration was loaded from, which is not a fixed string. An
# unrecognised value is reproduced verbatim: a wrong translation of a provenance
# statement is worse than an untranslated one.
_SOURCE_DE = (
    (r"^command line \(--roles\)$", "Kommandozeile (`--roles`)"),
    (r"^ISIK_ROLES in (?P<rest>.+)$", "`ISIK_ROLES` in `{rest}`"),
    (r"^unset - .*$",
     "nicht gesetzt - alle Akteure der geladenen ISiK-Pakete"),
)


_SOURCE_EN = (
    (r"^command line \(--roles\)$", "the command line (`--roles`)"),
    (r"^ISIK_ROLES in (?P<rest>.+)$", "`ISIK_ROLES` in `{rest}`"),
    (r"^unset - .*$", "unset - every Akteur the loaded ISiK packages define"),
)


def _source_text(source: str, lang: str) -> str:
    """The provenance source, as Markdown, in one language.

    Translated by shape rather than reworded freely, and returned verbatim when
    no shape matches: a wrong rendering of a provenance statement is worse than
    an unrendered one. The English table exists for the same reason the German
    one does - the raw strings are written for a run.json, and `--roles` set as
    prose reads as a dash followed by a word.
    """
    if not source:
        return source
    for pattern, template in (_SOURCE_DE if lang == "de" else _SOURCE_EN):
        hit = re.match(pattern, source)
        if hit:
            return template.format(**hit.groupdict())
    return source


def reconcile_run_records(records: dict[str, dict]) -> dict:
    """One round's role assumption, from each archive's own run.json.

    `records` maps an archive label - "stufe5", "connect" - to that archive's
    `roleSelection` object. A round normally resolves the same selection for
    every archive, because they are invocations of one command; but
    `make test-stufe5 ROLES=X` followed by `make test-connect` is two commands,
    and nothing stops them disagreeing.

    A disagreement is reported, not reconciled. The archives were measured
    against different assumptions and no single sentence about the round is true
    of both; the generated documents say so and name each archive's own
    assumption, which is the only defensible statement available.
    """
    present = {k: v for k, v in records.items() if v}
    out = {"perArchive": present, "agreed": True, "selection": None,
           "disagreement": None}
    if not present:
        out["agreed"] = False
        out["disagreement"] = (
            "no archive of this round recorded a role assumption, so these "
            "results cannot be attributed to an Akteur. The round predates this "
            "capability, or its run.json files are unreadable.")
        return out

    def _fingerprint(sel: dict) -> tuple:
        return (tuple(sorted(a["canonical"] for a in sel.get("akteure") or [])),
                tuple(sorted(sel.get("rollen") or {})),
                sel.get("provenance"))

    prints = {k: _fingerprint(v) for k, v in present.items()}
    first = next(iter(prints.values()))
    if all(p == first for p in prints.values()):
        out["selection"] = next(iter(present.values()))
        return out

    out["agreed"] = False
    out["disagreement"] = (
        "the archives of this round were measured against different role "
        "assumptions ("
        + "; ".join(
            f"{k}: " + (", ".join(a["id"] for a in v.get("akteure") or [])
                        or "no Akteur")
            + f" [{v.get('provenance')}]"
            for k, v in sorted(present.items()))
        + "). No single statement about the round is true of all of them, so each "
          "archive's own assumption is stated with its results and no "
          "consolidated attribution is made.")
    # The widest of them, so a consolidated document still has something to scope
    # itself to. Named as the widest rather than as the round's, which it is not.
    out["selection"] = max(present.values(),
                           key=lambda s: len(s.get("rollen") or {}))
    out["widest"] = True
    return out


def assumption_rows(selection: dict, lang: str = "en") -> list[tuple[str, str]]:
    """The assumed role as label/value pairs, for a table in either language.

    Values are Markdown. Every row is a fact from the resolution; nothing here
    is computed afresh, so this table and the gap attribution cannot disagree.
    """
    de = lang == "de"
    sel = selection or {}
    akteure = sel.get("akteure") or []
    named = sel.get("rollenNamedDirectly") or []
    rollen = sel.get("rollen") or {}
    shall = sel.get("shallRollen") or []
    may = sel.get("mayRollen") or []
    prov = sel.get("provenance") or "unknown"
    cat = sel.get("catalogue") or {}
    decl = sel.get("declaration") or {}

    def _ids(items) -> str:
        return ", ".join(f"`{i['id']}`" for i in items) or ("keine" if de else "none")

    rows = [
        ("Akteur(e)" if de else "Akteur(e)", _ids(akteure)),
    ]
    if named:
        rows.append(("Direkt benannte Rolle(n)" if de else "Rolle(n) named directly",
                     _ids(named)))
    rows.append((
        "Rollen im Prüfumfang" if de else "Rollen in scope",
        (f"{len(rollen)} "
         + (f"({len(shall)} SHALL, {len(may)} MAY)" if may
            else "(alle SHALL)" if de else "(all SHALL)"))))
    if may:
        rows.append((
            "Davon optional (MAY)" if de else "Of those optional (MAY)",
            ", ".join(f"`{_segment(u)}`" for u in may)
            + (" - ein Befund hierzu ist für diese(n) Akteur(e) nicht blockierend"
               if de else
               " - a finding against these does not block this/these Akteur(e)")))
    reach = sel.get("reach") or {}
    if reach.get("indexedFeatures"):
        # What the scope IS and what this suite can MEASURE of it are two
        # different numbers, and only the second one bounds what a verdict in
        # this document can mean.
        n_sc = reach.get("featuresInScope") or 0
        n_ix = reach["indexedFeatures"]
        n_un = len(reach.get("rollenUnmeasured") or [])
        value = (f"{n_sc} von {n_ix} Feature-Dateien der gepinnten Testsuite "
                 "tragen eine Rolle dieses Prüfumfangs" if de else
                 f"{n_sc} of the pinned suite's {n_ix} feature files carry a "
                 "Rolle of this scope")
        if n_un:
            value += (f"; {n_un} Rolle(n) des Umfangs werden von keiner "
                      "Feature-Datei getragen und daher in diesem Lauf nicht "
                      "gemessen" if de else
                      f"; {n_un} Rolle(n) of the scope are carried by no "
                      "feature file and are therefore not measured in this "
                      "round")
        if reach.get("withoutRole"):
            value += (f"; {reach['withoutRole']} Feature-Dateien tragen "
                      "überhaupt keine Rolle und werden rollenunabhängig "
                      "berichtet" if de else
                      f"; {reach['withoutRole']} feature files carry no Rolle "
                      "at all and are reported role-independently")
        rows.append(("Davon von dieser Testsuite gemessen" if de else
                     "Of that scope, what this suite measures", value))
    rows.append((
        "Herkunft der Annahme" if de else "Provenance of the assumption",
        (PROVENANCE_DE if de else PROVENANCE)
        .get(prov, prov)))
    rows.append((
        "Auswahl, wie angegeben" if de else "Selection as given",
        f"`{sel.get('requested')}`" if sel.get("requested")
        else ("nicht gesetzt" if de else "unset")))
    if sel.get("source"):
        rows.append(("Quelle der Auswahl" if de else "Source of the selection",
                     _source_text(sel["source"], lang)))
    if cat.get("indexRelative"):
        # The Rollen count is the number of statements at least one Akteur
        # imports, which is what the scope is resolved over - not every
        # non-Akteur CapabilityStatement in the loaded packages. Suite 2.7.0
        # loads the five ISiK Stufe 3 module packages, whose seven statements
        # import nothing and are imported by nothing, because ISiK 3 has no
        # Akteur/Rolle model at all. Counting them here printed "30 Rollen" in
        # the catalogue row of a round whose scope was 23, in the same document,
        # with nothing to reconcile the two.
        unref = cat.get("rollenUnreferenced") or 0
        tail = ""
        if unref:
            tail = (f", und {unref} weitere(s) CapabilityStatement, "
                    "das kein Akteur importiert" if de else
                    f", plus {unref} further CapabilityStatement(s) that no "
                    "Akteur imports")
        rows.append((
            "Katalog der Akteure/Rollen" if de else "Akteur/Rolle catalogue",
            f"`{cat['indexRelative']}` "
            + (f"({cat.get('akteureAvailable')} Akteure, "
               f"{cat.get('rollenAvailable')} importierte Rollen{tail})" if de else
               f"({cat.get('akteureAvailable')} Akteure, "
               f"{cat.get('rollenAvailable')} imported Rollen{tail})")))
    if decl:
        if not decl.get("checked"):
            rows.append((
                "Rollendeklaration des Prüflings" if de else
                "The SUT's own role declaration",
                "nicht geprüft - /metadata lieferte kein CapabilityStatement"
                if de else
                "not tested - /metadata did not answer with a CapabilityStatement"))
        elif decl.get("findings"):
            rows.append((
                "Rollendeklaration des Prüflings" if de else
                "The SUT's own role declaration",
                (f"**{len(decl['findings'])} Befund(e)**" if de else
                 f"**{len(decl['findings'])} finding(s)**")
                + " - " + "; ".join(f["code"] for f in decl["findings"])))
        else:
            rows.append((
                "Rollendeklaration des Prüflings" if de else
                "The SUT's own role declaration",
                "konform - der Prüfling deklariert jede geforderte Rolle"
                if de else
                "conformant - the SUT declares every Rolle required of it"))
    return rows


def assumption_prose(selection: dict, lang: str = "en") -> list[str]:
    """Why the table above decides how the rest of the document reads.

    Returned as lines so a generator can place them without re-wrapping. This is
    the paragraph that makes a count defensible: the same failing scenario is a
    blocking defect for one Akteur and irrelevant to another, and a reader who is
    not told which one was assumed cannot act on any number in the document.
    """
    sel = selection or {}
    n_ak = len(sel.get("akteure") or [])
    prov = sel.get("provenance")
    if lang == "de":
        lines = [
            "ISiK formuliert seine Anforderungen gegenüber einer *Rolle* und "
            "bindet die Bestätigung an einen *Akteur* - ein System, das in einer "
            "bestimmten Rolle fungiert. Ein Akteur führt in `imports` die Rollen "
            "auf, aus denen er besteht, jeweils mit `SHALL` oder `MAY`. Welche "
            "Rolle angenommen wurde, entscheidet daher, was die Befunde dieses "
            "Dokuments bedeuten: ein Befund gegen eine mit `MAY` importierte "
            "Rolle ist für den betreffenden Akteur nicht blockierend.",
        ]
        if prov == "default-all":
            lines.append(
                f"Für diese Messung wurde keine Rolle ausgewählt. Angenommen "
                f"wurden daher alle {n_ak} Akteure der geladenen ISiK-Pakete - "
                "die weiteste und strengste Lesart. Sobald festgelegt ist, als "
                "welcher Akteur das Produkt bestätigt werden soll, ist dieser "
                "über `ISIK_ROLES` zu setzen; die Befunde werden dann nur noch "
                "gegen dessen Anforderungen gewichtet.")
        elif prov == "selected-and-contradicted":
            lines.append(
                "Die ausgewählte Rolle und die Selbstauskunft des Prüflings "
                "stimmen nicht überein. Beide Angaben sind unten aufgeführt. Die "
                "Auswahl bleibt maßgeblich: die Deklaration ist selbst "
                "Prüfgegenstand, und ein System, das eine Rolle in "
                "`instantiates` auslässt, könnte sich sonst genau denjenigen "
                "Prüfungen entziehen, die den Mangel aufgedeckt hätten.")
        elif prov == "declared":
            lines.append(
                "Es wurde keine Rolle ausgewählt; die Annahme folgt der "
                "Selbstauskunft des Prüflings in `CapabilityStatement."
                "instantiates`. Diese Selbstauskunft ist selbst Prüfgegenstand "
                "und nicht unabhängig bestätigt.")
        return lines

    lines = [
        "ISiK states its requirements against a *Rolle* and binds confirmation to "
        "an *Akteur* - a system acting in a particular Rolle. An Akteur lists in "
        "`imports` the Rollen it is composed of, each with `SHALL` or `MAY`. "
        "Which role was assumed therefore decides what the findings in this "
        "document mean: a finding against a Rolle imported with `MAY` does not "
        "block the Akteur that imports it that way.",
    ]
    if prov == "default-all":
        lines.append(
            f"No role was selected for this measurement, so all {n_ak} Akteure "
            "the loaded ISiK packages define were assumed - the widest and "
            "strictest reading. Once it is decided which Akteur the product is to "
            "be confirmed as, set it in `ISIK_ROLES`; the findings are then "
            "weighted only against that Akteur's requirements.")
    elif prov == "selected-and-contradicted":
        lines.append(
            "The selected role and the SUT's own declaration disagree. Both are "
            "stated below. The selection governs: the declaration is itself under "
            "test, and a system that omitted a Rolle from `instantiates` would "
            "otherwise excuse itself from precisely the tests that would have "
            "found it missing.")
    elif prov == "declared":
        lines.append(
            "No role was selected; the assumption follows the SUT's own "
            "declaration in `CapabilityStatement.instantiates`. That declaration "
            "is itself under test and is not independently confirmed.")
    return lines


def declaration_findings_rows(declaration: dict) -> list[tuple[str, str, str]]:
    """The role-declaration findings as (code, requirement, observed) rows."""
    rows = []
    for f in (declaration or {}).get("findings") or []:
        got = f.get("observed")
        if isinstance(got, list):
            got = ", ".join(f"`{g}`" for g in got)
        elif got in (None, ""):
            got = "absent"
        else:
            got = f"`{got}`"
        rows.append((f["code"], f["requirement"], got))
    return rows


# -----------------------------------------------------------------------------
# Command line
# -----------------------------------------------------------------------------
# Called by scripts/60-run-tests.sh, which resolves the selection BEFORE it
# starts a three-hour container: a typo in `--roles` has to cost a second, not an
# afternoon. Two modes:
#
#   --json    the resolution, on stdout, for the shell to put into run.json
#   --list    the catalogue, for a human who wants to know what is selectable
#
# Exit 2 for an unresolvable selection, with the catalogue on stderr. Exit 1 is
# left to Python's own unhandled errors, so a bug here is not mistaken for a bad
# selection.
def _summary_lines(sel: dict, index_path: Path, decl: dict | None) -> list[str]:
    lines = [
        f"roles       {sel['requested'] or '(unset)'} -> "
        f"{len(sel['akteure'])} Akteur(e), {len(sel['rollen'])} Rolle(n)",
        f"provenance  {sel['provenance']}: {sel['provenanceMeaning']}",
    ]
    for a in sel["akteure"]:
        lines.append(f"  Akteur    {a['id']}")
    for r in sel["rollenNamedDirectly"]:
        lines.append(f"  Rolle     {r['id']} (named directly)")
    if sel["mayRollen"]:
        lines.append("  optional  " + ", ".join(
            _segment(u) for u in sel["mayRollen"])
            + "  (imported MAY; measured, not required)")
    lines.append(f"catalogue   {index_path}")
    if decl and decl.get("checked"):
        if decl["findings"]:
            lines.append(f"declaration {len(decl['findings'])} finding(s) against "
                         "the SUT's own CapabilityStatement")
        else:
            lines.append("declaration the SUT declares every Rolle this round "
                         "requires of it")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Resolve an ISiK Akteur/Rolle selection.")
    ap.add_argument("--roles", default=os.environ.get("ISIK_ROLES", ""),
                    help="comma-separated Akteur/Rolle names, or 'all'. "
                         "Defaults to $ISIK_ROLES, and an unset value means "
                         "every Akteur.")
    ap.add_argument("--index", type=Path, default=None,
                    help="attribution index to resolve against "
                         "(default: gap-analysis/index.json, else the "
                         "published index of the pinned suite)")
    ap.add_argument("--suite-version", default=os.environ.get(
        "TESTSUITE_VERSION", ""), help="picks the published index to fall back to")
    ap.add_argument("--declared-from", type=Path, default=None,
                    help="the SUT's own CapabilityStatement, as fetched from "
                         "/metadata, to test its role declaration against the "
                         "selection")
    ap.add_argument("--json", action="store_true",
                    help="write the resolution to stdout as JSON")
    ap.add_argument("--list", action="store_true",
                    help="list every selectable Akteur and Rolle and stop")
    # The German wording is not reachable through any generator: every report
    # this rig writes is English, including the one addressed to a German
    # inspector, because the submitted archive and the citations into it are.
    # It exists for the German regulatory documents in docs/de/, which are
    # authored and not generated - and an authored paragraph that paraphrases a
    # generated one is exactly the divergence this module was written to
    # prevent. This switch is how the authored text is checked against the
    # generated text: it prints the statement a report would carry, in either
    # language, for a selection resolved here and now.
    ap.add_argument("--assumption", choices=("en", "de"), default=None,
                    metavar="LANG",
                    help="print the role-assumption statement a report would "
                         "carry, as Markdown, in this language, and stop")
    args = ap.parse_args(argv)

    try:
        index_path = locate_index(args.index, args.suite_version or None)
        graph, statements = load_role_graph(index_path)
        if args.list:
            print(_catalogue_text(graph, statements,
                                  load_feature_reach(index_path)))
            return 0

        metadata = None
        if args.declared_from:
            try:
                metadata = json.loads(
                    args.declared_from.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                # Not fatal, and not silent either. An unreadable or unparseable
                # /metadata response is itself a statement about the SUT, so the
                # round continues and the report says the declaration could not
                # be tested.
                print(f"WARN the SUT CapabilityStatement at "
                      f"{args.declared_from} could not be read ({exc}); its "
                      "role declaration was not tested", file=sys.stderr)
        declared = declared_rollen(metadata) if metadata is not None else None
        selection = resolve(graph, statements, args.roles, declared,
                            load_feature_reach(index_path))
        declaration = check_declaration(metadata, selection)
    except RoleSelectionError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2

    # A Rolle is a statement an Akteur imports. The graph's `rollen` map also
    # holds every other non-Akteur CapabilityStatement of the loaded packages,
    # which under suite 2.7.0 includes the seven ISiK Stufe 3 module statements
    # - ISiK 3 predates the Akteur/Rolle model and nothing imports them. They
    # are reported as their own figure, never folded into the Rollen count that
    # a scope is resolved over.
    rollen_all = graph.get("rollen") or {}
    imported = [u for u, r in rollen_all.items() if r.get("importedBy")]
    selection["catalogue"] = {
        "index": str(index_path),
        "indexRelative": str(index_path.relative_to(REPO))
        if index_path.is_relative_to(REPO) else str(index_path),
        "akteureAvailable": len(graph.get("akteure") or {}),
        "rollenAvailable": len(imported),
        "rollenUnreferenced": len(rollen_all) - len(imported),
        "capabilityStatementsTotal": len(graph.get("akteure") or {}) + len(rollen_all),
    }
    selection["declaration"] = declaration

    for line in _summary_lines(selection, index_path, declaration):
        print(line, file=sys.stderr)
    for w in selection["warnings"]:
        print(f"WARN {w}", file=sys.stderr)

    if args.assumption:
        lang = args.assumption
        # The same three pieces, in the same order, that results_report.py,
        # gap_report.py and case_evidence.py assemble: heading, prose, table.
        # Assembled here rather than imported from one of them because they
        # place it in sections numbered differently, and the heading level is
        # the placing generator's business.
        print(f"### {ASSUMPTION_HEADING[lang]}\n")
        for line in assumption_prose(selection, lang):
            print(f"{line}\n")
        print("| | |\n|---|---|")
        for label, value in assumption_rows(selection, lang):
            print(f"| {label} | {value} |")
        return 0

    if args.json:
        print(json.dumps(selection, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
