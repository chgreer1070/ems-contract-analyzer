"""Test dates, provenance and assumptions through the Python reader and JS projections."""

import json
import os
import subprocess
from pathlib import Path

from contracttwin.pipeline import AnalysisRequest, analyze
from proof_log import row
from window_checks import SINGLE, DOUBLE, SECOND

LEAP = """This Agreement is entered into as of February 29, 2024 (the "Effective Date").

The initial term begins on the Effective Date and continues until March 1, 2025.

1. Pricing

[footnote 1] Manufacturer shall give written notice at least sixty (60) days before each anniversary of the Effective Date before an annual price adjustment may take effect.
"""
QUARTER = """1. Definitions

1.1 "Business Day" means any day other than a Saturday or Sunday. The parties agree that public holidays are not excluded.

2. Notices

2.1 Report Notice. Customer shall give written notice two (2) business days before the end of the calendar quarter ending March 31, 2026.
"""
AMENDMENT = """AMENDMENT NO. 1

This Amendment No. 1 is entered into as of March 1, 2025 (the "Amendment Effective Date").

A. Section 2.1 of the Agreement is deleted and replaced in its entirety with the following:

2.1 Report Notice. Customer shall give written notice three (3) business days after March 31, 2026.
"""
BRIDGE = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const m = await import(pathToFileURL(process.argv[1]));
const cases = JSON.parse(readFileSync(0, "utf8"));
const docs = ["base", "revised"].map(id => ({ id, serviceName: "source-" + id, filename: id + ".txt" }));
console.log(JSON.stringify(cases.map(x => ({
  facts: m.projectReadingFacts(x, docs),
  deadlines: m.projectReadingDeadlines(x, docs),
  calendar: m.projectReadingCalendar(x, docs),
  warnings: m.projectReadingDeadlineWarnings(x.warnings)
}))));
"""


def run():
    rows = []

    def check(key, expected, actual, detail):
        rows.append(row("projection." + key, "live", expected, actual, detail))

    base = QUARTER.replace("before the end of the calendar quarter ending", "after")
    cases = [
        analyze(AnalysisRequest(base_name="source-base", base_text=text, amendments=changes)).model_dump(
            mode="json"
        )
        for text, changes in [
            (LEAP, []),
            (QUARTER, []),
            (base, [("source-revised", AMENDMENT, "2025-03-01")]),
            (SINGLE, [("source-revised", DOUBLE, None)]),
        ]
    ]
    path = Path(os.environ["CT_ROOT"]) / "commercial-legal-cockpit/lib/matterDocumentReading.mjs"
    result = subprocess.run(
        ["node", "--input-type=module", "-e", BRIDGE, str(path.resolve())],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    leap, before, revised, history = json.loads(result.stdout)
    deadlines = leap["deadlines"]
    assumptions = [d for d in deadlines if d["kind"] == "assumption"]
    notices = [d for d in deadlines if d["date"] == "2024-12-30"]
    linked = (
        len(assumptions) == 1
        and len(notices) == 1
        and assumptions[0]["id"] in notices[0]["depends_on"]
        and "February 28" in assumptions[0]["description"]
        and assumptions[0]["date"] is None
        and deadlines.index(assumptions[0]) < deadlines.index(notices[0])
    )
    check(
        "leap",
        True,
        linked,
        "One explicit February 28 assumption precedes and links to the December 30 price notice.",
    )
    warning = "No operative excess-and-obsolete term was found."
    check(
        "eo_warning",
        [True, True],
        [warning in cases[0]["warnings"], warning in leap["warnings"]],
        "The core warning survives the deadline warning filter in the absence of E&O language.",
    )

    def mapped(rows, sources):
        original = {v["id"]: v for v in sources}
        if not rows or len(rows) != len(original) or {v["id"] for v in rows} != set(original):
            return False
        for item in rows:
            enriched = []
            for c in original[item["id"]]["citations"]:
                sid = c["document_name"].removeprefix("source-")
                enriched.append(dict(c, sourceDocumentId=sid, originalFilename=sid + ".txt"))
            if not enriched or item["citations"] != enriched:
                return False
        return True

    check(
        "citations",
        True,
        all(
            mapped(dst["facts"], src["facts"])
            and mapped(dst["calendar"], src["calendar"])
            and mapped(
                dst["deadlines"],
                [d for d in src["calendar"] if d["operative"]]
                + [f for f in src["facts"] if f["kind"] == "assumption" and f["operative"]],
            )
            for src, dst in zip(cases, (leap, before, revised, history), strict=True)
        )
        and any(
            c["section"] == "Footnote 1" and c["quote"] in LEAP for n in notices for c in n["citations"]
        ),
        "Every projected fact and deadline retains its citation fields and gains the expected document ID and filename.",
    )
    counts = [
        [f["attributes"]["notice_business_days"], f["operative"], f["citations"][0]["sourceDocumentId"]]
        for f in revised["facts"]
        if "notice_business_days" in f["attributes"]
    ]
    check(
        "supersession",
        [[[2, False, "base"], [3, True, "revised"]], ["2026-04-03"]],
        [sorted(counts), [d["date"] for d in revised["deadlines"] if d["kind"] == "inference"]],
        "Amended three-day notice replaces two days. Both versions remain traceable.",
    )
    source_dates = [
        e["date"] for e in cases[1]["calendar"] if e["operative"] and e["kind"] == "inference"
    ]
    projected = [
        [e["date"] for e in before[key] if e["operative"] and e["kind"] == "inference"]
        for key in ("deadlines", "calendar")
    ]
    check(
        "direction_transport",
        [["2026-03-27"]] * 3,
        [source_dates, *projected],
        "Two weekdays before March 31 must be March 27 in the reader and both projections.",
    )
    dated = [e for e in history["calendar"] if e["description"].startswith("Price-adjustment notice")]
    active = [e for e in history["deadlines"] if e["description"].startswith("Price-adjustment notice")]
    check(
        "history",
        [[["2025-01-05", False], ["2026-02-04", True], ["2027-02-04", True]], ["2026-02-04", "2027-02-04"]],
        [[[e["date"], e["operative"]] for e in dated], [e["date"] for e in active]],
        "Superseded deadlines remain only in the historical calendar.",
    )
    fact_ids = {fact["id"] for fact in history["facts"]}
    check(
        "amended_sources",
        True,
        len(dated) == 3 and len(active) == 2
        and all(e["depends_on"] and set(e["depends_on"]) <= fact_ids for e in dated + active)
        and dated[0]["citations"][0]["sourceDocumentId"] == "base"
        and all([c["quote"] for c in e["citations"][:3]]
                == [SECOND, DOUBLE.splitlines()[2], SINGLE.splitlines()[-1]] for e in active)
        and any("survival or renewal requires review" in w for w in history["warnings"]),
        "Both instructions, original source, fact links and post-term warning survive projection.",
    )
    return rows
