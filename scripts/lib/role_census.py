#!/usr/bin/env python3
"""The pinned shape of the Akteur/Rolle graph, asserted against a built index.

Every per-Akteur verdict this rig publishes rests on one graph: which
`CapabilityStatement` is an Akteur, which Rollen it imports, and with what
expectation. That graph is read out of the ISiK FHIR packages, so an upstream
release that renames a Rolle, drops an `_imports` extension or adds an eleventh
Akteur changes the meaning of every scoped gap report without changing a line of
this repository. Nothing else in the rig would notice: a missing `MAY` reads as
"expectation unstated" and a renamed Rolle reads as `dangling`, both of which are
recorded and neither of which fails anything.

This tool is that noticing. It holds the census measured on the package sets and
suite versions this release was verified against - `de.gematik.isik 5.1.3` with
test suite 3.0.9, and `de.gematik.isik 5.1.2` with test suite 2.7.0, named in
docs/en/09-known-limitations.md - and compares a built index against the entry
for the version it was actually built from, number for number. The two are
pinned separately and never against each other: 5.1.2 defines an Akteur that
5.1.3 does not, and suite 2.7.0 role-tags 32 of its 220 features where 3.0.9
tags 188 of 203. A mismatch is not presumed to be a
defect of either side; it is a statement that the attribution was verified
against a different specification than the one now loaded, and that the numbers
in the documentation have to be re-measured before the reports are relied on.

Exit codes are the tool's contract with `scripts/99-check.sh`:

    0   every pinned number of every applicable group matched
    1   a number differs - reported line by line
    2   the index was found but could not be read
    3   nothing to assert: no index exists yet, the index carries no `roleGraph`
        (it predates it, and `make packages` rebuilds it), or neither its ISiK
        package version nor its suite version is one this file pins
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from role_selection import (ID_PREFIX, REPO, RoleSelectionError,  # noqa: E402
                            locate_index)

# -----------------------------------------------------------------------------
# The census
# -----------------------------------------------------------------------------
# Keyed by the ISiK package the statements came from, because that package - not
# the suite - defines the Akteure. Akteur and Rolle are written as the last
# segment of the canonical with the `ISiKCapabilityStatement` prefix dropped, the
# same short form `make roles` prints, because the canonicals are 90 characters
# long and a table of them cannot be read.
#
# `closures` is the per-Akteur import count and sums to `edges` by construction;
# both are stated anyway. The sum alone would not notice two Akteure trading a
# Rolle, which is exactly the kind of upstream edit this file exists to catch.
PINNED_GRAPH = {
    "de.gematik.isik@5.1.3": {
        "statements": 32,
        "akteure": 10,
        # `rollen` counts only the statements an Akteur imports. 10 + 22 = 32
        # here, so this package set has no statement that nothing imports; that
        # is a measured property of 5.1.3 and not an assumption, which is why
        # the figure below is pinned at 0 rather than omitted.
        "rollen": 22,
        "rollenUnreferenced": 0,
        "edges": 50,
        "shall": 48,
        "may": 2,
        "dangling": 0,
        "closures": {
            "AMTSAkteur": 10,
            "BasisServerAkteur": 9,
            "DokumentenServerAkteur": 4,
            "MedikationInformationAkteur": 4,
            "MedikationVerabreichungAkteur": 4,
            "MedikationVerordnungAkteur": 4,
            "TerminRepositoryAkteur": 3,
            "VitalSignICUSourceExtendedAkteur": 5,
            "VitalSignICUSourceMinimalAkteur": 4,
            "VitalSignStandardSourceAkteur": 3,
        },
        # Both of them, in full. These two edges are the only reason the reports
        # carry an `optional` verdict at all: every other edge in the published
        # specification is SHALL, so a graph read as all-SHALL would produce
        # identical output and the distinction would go untested.
        "mayEdges": [
            ("DokumentenServerAkteur", "MetadatenErzeugenRolle"),
            ("DokumentenServerAkteur", "MetadatenUpdateRolle"),
        ],
    },
    # The package set a 2.7.0 round loads. Pinned alongside 5.1.3 rather than
    # instead of it, because the two differ in ways that a single census would
    # have to call drift: 5.1.2 defines an eleventh Akteur
    # (`SubscriptionServerAkteur`, importing one Rolle) and gives the
    # Dokumenten-Server three imports where 5.1.3 gives it four. The edge total
    # is 50 either way, and both MAY edges are the same two - which is the kind
    # of coincidence that makes a sum-only check worthless.
    #
    # The seven statements nothing imports are the ISiK Stufe 3 module
    # CapabilityStatements. ISiK 3 has no Akteur/Rolle model, so they are not
    # Rollen and no scope resolves over them; they are pinned here so that one
    # of them becoming imported upstream is caught rather than quietly joining
    # the Rollen figure.
    "de.gematik.isik@5.1.2": {
        "statements": 41,
        "akteure": 11,
        "rollen": 23,
        "rollenUnreferenced": 7,
        "edges": 50,
        "shall": 48,
        "may": 2,
        "dangling": 0,
        "closures": {
            "AMTSAkteur": 10,
            "BasisServerAkteur": 9,
            "DokumentenServerAkteur": 3,
            "MedikationInformationAkteur": 4,
            "MedikationVerabreichungAkteur": 4,
            "MedikationVerordnungAkteur": 4,
            "SubscriptionServerAkteur": 1,
            "TerminRepositoryAkteur": 3,
            "VitalSignICUSourceExtendedAkteur": 5,
            "VitalSignICUSourceMinimalAkteur": 4,
            "VitalSignStandardSourceAkteur": 3,
        },
        "mayEdges": [
            ("DokumentenServerAkteur", "MetadatenErzeugenRolle"),
            ("DokumentenServerAkteur", "MetadatenUpdateRolle"),
        ],
    },
}

# Keyed by suite version, because the features are the suite's and the role tags
# on them are the suite's too. `untagged` is the number this rig is most exposed
# to: those features' gaps appear in no per-Akteur document, and a release that
# moved the figure without anyone noticing would silently change how much of the
# round the scoped documents cover.
PINNED_FEATURES = {
    # Suite 2.7.0 tags almost nothing: 32 of its 220 feature files carry a
    # Rolle and all 32 are at Stufe 5, because its entire Stufe 3 corpus
    # predates the Akteur/Rolle model. `untaggedByModule` therefore spans six
    # modules and is the figure to read before trusting a scoped 2.7.0 report:
    # 188 of its features are reported role-independently, so a per-Akteur
    # document covers a seventh of the round.
    #
    # Two of the 32 resolve only through the statement's `name`: 2.7.0 tags
    # `Stufe5/Terminplanung/ValueSet-{Read,Search}.feature`
    # `@ISiKCapabilityISiKCapabilityStatementTerminologieRolle`, which is
    # upstream's own doubled-prefix name for the Terminologie Rolle. Before the
    # resolver accepted names they resolved to nothing, and this census would
    # have pinned 30 tagged where the specification means 32.
    "2.7.0": {
        "features": 220,
        "tagged": 32,
        "untagged": 188,
        "untaggedByModule": {"Basis": 70, "Medikation": 58,
                             "Terminplanung": 28, "Vitalparameter": 22,
                             "Dokumentenaustausch": 8, "Shared": 2},
        "multiRolle": 4,
        "selections": 120,
    },
    "3.0.9": {
        "features": 203,
        "tagged": 188,
        "untagged": 15,
        "untaggedByModule": {"Labor": 8, "Connect": 7},
        "multiRolle": 12,
        "selections": 546,
    },
}


def short(canonical: str) -> str:
    """The last segment of a canonical, without the common prefix."""
    seg = (canonical or "").rstrip("/").rsplit("/", 1)[-1]
    return seg[len(ID_PREFIX):] if seg.startswith(ID_PREFIX) else seg


def suite_version_of(index: dict) -> str | None:
    """The suite version the index was built from, out of its own source block.

    Parsed from the image reference rather than taken from the environment: the
    assertion has to be about the index in hand, and an index copied between
    hosts carries its provenance while an environment variable does not.
    """
    hit = re.search(r"isik-testsuite:([0-9][^\s(]*)",
                    ((index.get("source") or {}).get("suite") or ""))
    return hit.group(1) if hit else None


def isik_package_of(index: dict) -> str | None:
    """The ISiK Stufe 5 package label the statements were read from.

    Stufe 5 rather than any ISiK package, because the Akteure are defined there;
    a 2.x round additionally loads the Stufe 3 packages, which define none.
    """
    for pkg in index.get("packages") or []:
        if pkg.get("name") == "de.gematik.isik":
            return pkg.get("package")
    return None


def census_graph(graph: dict) -> dict:
    """The same numbers PINNED_GRAPH holds, counted from a built graph."""
    akteure = graph.get("akteure") or {}
    rollen = graph.get("rollen") or {}
    edges = [(a_url, e.get("canonical"), e.get("expectation"))
             for a_url, a in akteure.items() for e in (a.get("rollen") or [])]
    # A Rolle is a statement an Akteur imports. `rollen` also carries every
    # other non-Akteur CapabilityStatement of the loaded packages, so counting
    # it whole would pin a figure that is not the one a scope resolves over -
    # under suite 2.7.0 those differ by the seven ISiK Stufe 3 module
    # statements, which nothing imports because ISiK 3 has no Akteur/Rolle
    # model. Both are pinned, separately, so a change in either is caught.
    imported = [u for u, r in rollen.items() if r.get("importedBy")]
    return {
        "akteure": len(akteure),
        "rollen": len(imported),
        "rollenUnreferenced": len(rollen) - len(imported),
        "edges": len(edges),
        "shall": sum(1 for e in edges if e[2] == "SHALL"),
        "may": sum(1 for e in edges if e[2] == "MAY"),
        "dangling": sum(1 for r in rollen.values() if r.get("dangling")),
        "closures": {short(u): len(a.get("rollen") or [])
                     for u, a in akteure.items()},
        "mayEdges": sorted((short(e[0]), short(e[1]))
                           for e in edges if e[2] == "MAY"),
    }


def census_features(features: dict) -> dict:
    """The same numbers PINNED_FEATURES holds, counted from a built index.

    Read out of each feature's resolved `rollen`/`akteure` rather than off its
    tags, so that this counts what the attribution actually used - a tag the
    resolver failed to match is a tag the reports did not act on.
    """
    untagged = {rel: f for rel, f in features.items()
                if not f.get("rollen") and not f.get("akteure")}
    by_module: dict[str, int] = {}
    for f in untagged.values():
        by_module[f.get("module") or "?"] = by_module.get(f.get("module")
                                                          or "?", 0) + 1
    return {
        "features": len(features),
        "tagged": len(features) - len(untagged),
        "untagged": len(untagged),
        "untaggedByModule": by_module,
        "multiRolle": sum(1 for f in features.values()
                          if len(f.get("rollen") or []) > 1),
    }


def selections(graph: dict, features: dict) -> int:
    """How many feature selections the per-Akteur documents weigh in total.

    The figure the documentation uses to say that one round suffices: it is the
    work a rig would do if it ran the suite once per Akteur, against the 188
    features it actually runs once.
    """
    total = 0
    for url, akteur in (graph.get("akteure") or {}).items():
        mine = {e.get("canonical") for e in (akteur.get("rollen") or [])}
        total += sum(1 for f in features.values()
                     if (set(f.get("rollen") or []) & mine)
                     or url in (f.get("akteure") or []))
    return total


def compare(label: str, pinned: dict, found: dict) -> list[str]:
    """Every pinned key that the built index does not reproduce.

    A nested mapping is compared entry by entry rather than as a whole, so that
    one Akteur gaining a Rolle reports as that one Akteur. Printing both ten-row
    tables and leaving the reader to spot the difference is how a real change
    gets dismissed as noise.
    """
    out = []
    for key, want in pinned.items():
        got = found.get(key)
        if isinstance(want, dict):
            for sub in sorted(set(want) | set(got or {})):
                w, g = want.get(sub), (got or {}).get(sub)
                if w != g:
                    out.append(f"{label}: {key}[{sub}]: pinned {w!r}, index "
                               f"has {g!r}")
            continue
        if isinstance(want, list):
            want = sorted(tuple(x) for x in want)
            got = sorted(tuple(x) for x in (got or []))
        if got != want:
            out.append(f"{label}: {key}: pinned {want!r}, index has {got!r}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", type=Path,
                    help="the attribution index to assert (default: the one "
                         "scripts/lib/role_selection.py would resolve)")
    ap.add_argument("--suite-version",
                    help="only used to locate a published index when --index "
                         "is not given")
    args = ap.parse_args()

    # An absent index is not a failure here. `make check` runs on a host that
    # has never fetched a package, and the census is a property of a built
    # index - there is nothing to be wrong about until one exists.
    try:
        path = locate_index(args.index, args.suite_version)
    except RoleSelectionError as exc:
        print(f"{exc}".splitlines()[0])
        return 3
    try:
        index = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"{path} could not be read: {exc}", file=sys.stderr)
        return 2

    # Relative where it can be, because this line is quoted by `make check` and
    # a path relative to the repository is the one a reader can act on.
    rel = str(path.relative_to(REPO) if path.is_relative_to(REPO) else path)
    conf = index.get("conformance") or {}
    graph = conf.get("roleGraph")
    if not graph:
        print(f"{rel} carries no conformance.roleGraph - it predates the "
              "Akteur/Rolle attribution. Rebuild it: make packages")
        return 3

    pkg = isik_package_of(index)
    suite = suite_version_of(index)
    pinned_graph = PINNED_GRAPH.get(pkg or "")
    pinned_feat = PINNED_FEATURES.get(suite or "")
    if not pinned_graph and not pinned_feat:
        # The pinned versions are listed from the tables rather than written
        # out, so that adding a census cannot leave this message naming a
        # different set than the one the tool actually checks against.
        print(f"{rel}: neither {pkg or 'the ISiK package'} nor suite "
              f"{suite or '(unknown)'} is pinned in this file - the census is "
              f"recorded for {', '.join(sorted(PINNED_GRAPH))} and for test "
              f"suite {', '.join(sorted(PINNED_FEATURES))}")
        return 3

    problems: list[str] = []
    checked: list[str] = []

    if pinned_graph:
        found = census_graph(graph)
        found["statements"] = len(conf.get("capabilityStatements") or {})
        problems += compare(pkg, pinned_graph, found)
        checked.append(
            f"{pkg}: {found['statements']} statements, {found['akteure']} "
            f"Akteure, {found['rollen']} Rollen, {found['edges']} edges "
            f"({found['shall']} SHALL, {found['may']} MAY)"
            + (f", {found['rollenUnreferenced']} statement(s) imported by no "
               "Akteur" if found["rollenUnreferenced"] else ""))
    else:
        checked.append(f"{pkg or 'ISiK package'}: not pinned - graph not "
                       "asserted")

    features = index.get("features") or {}

    # Internal, and asserted for every version rather than only for a pinned
    # one: the graph's own list of features no Rolle imports and the features'
    # own resolved tags are written by two passes of build_index.py over the
    # same data, and the per-Akteur documents cite the first while the gap
    # attribution uses the second. They have to be the same set.
    listed = set(graph.get("featuresWithoutRole") or [])
    counted = {rel_f for rel_f, f in features.items()
               if not f.get("rollen") and not f.get("akteure")}
    if listed != counted:
        problems.append(
            f"{rel}: conformance.roleGraph.featuresWithoutRole ({len(listed)}) "
            f"and the features carrying no resolved role ({len(counted)}) are "
            "different sets: "
            + ", ".join(sorted(listed ^ counted)[:6]))

    if pinned_feat:
        want = dict(pinned_feat)
        found = census_features(features)
        found["selections"] = selections(graph, features)
        problems += compare(f"suite {suite}", want, found)
        checked.append(
            f"suite {suite}: {found['features']} features, "
            f"{found['untagged']} carrying no Rolle, {found['multiRolle']} "
            f"carrying more than one, {found['selections']} selections over "
            f"{found['tagged']}")
    else:
        checked.append(f"suite {suite or '(unknown)'}: not pinned - the "
                       "feature census not asserted")

    for line in checked:
        print(f"  {line}")
    sys.stdout.flush()           # before stderr, so the two read in order
    if problems:
        print("the built index does not reproduce the pinned census:",
              file=sys.stderr)
        for line in problems:
            print(f"  {line}", file=sys.stderr)
        print("\nOne of three things happened: an upstream package or suite "
              "release changed the\nspecification, the index was built from a "
              "different package set than the one this\nrelease was verified "
              "against, or the graph code has a defect. All three require\nthe "
              "figures in docs/ and in the generators to be re-measured before "
              "any scoped\nreport is relied on - the per-Akteur verdicts are "
              "computed from this graph.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
