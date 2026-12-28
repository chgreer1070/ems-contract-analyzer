"""End-to-end, synthetic transition oracle. No network or contract uploads."""
from datetime import date, timedelta
from itertools import product
from amendment_checks import BASE, amendment, prices
from contracttwin.pipeline import AnalysisRequest, analyze
from proof_log import row

SINGLE = BASE.split("1.2 Customer")[0].rstrip() + "\n"
FIRST = amendment("March 1, 2025", "after")
SECOND = 'Section 1.1 is amended by substituting "twenty (20)" for "ten (10)".'
DOUBLE = FIRST + "\n\n" + SECOND


def read(text=SINGLE, change=None, **kwargs):
    return analyze(AnalysisRequest("Base", text, [("Change", change, None)] if change else [], **kwargs))


def matrix(split):
    counts = {5: "five (5)", 10: "ten (10)", 15: "fifteen (15)"}
    rules = list(product(counts, ("before", "after")))
    first = date(2025, 1, 15)
    total = 0
    failures = []
    for old, new, day in product(rules, rules, (1, 4, 5, 6, 10, 14, 15, 16, 20, 24, 25, 26, 31)):
        if old == new or (split and (old[0] == new[0] or old[1] == new[1])):
            continue
        boundary = date(2025, 1, day)
        when = f"January {day}, 2025"
        src, dst = [f"{counts[n]} days {direction}" for n, direction in (old, new)]
        base = SINGLE.replace("ten (10) days before", src)
        change = amendment(when, dst, src)
        if split:
            change = amendment(when, new[1], old[1]) + (
                f'\n\nSection 1.1 is amended by substituting "{counts[new[0]]}" for "{counts[old[0]]}".'
            )
        result = read(base, change)
        a, b = [first + timedelta(days=n if direction == "after" else -n) for n, direction in (old, new)]
        valid = [(a.isoformat(), False)] * (a < boundary) + [(b.isoformat(), True)] * (b >= boundary)
        expected = valid if len(valid) == 1 else [(None, True)]
        entries = [e for e in result.calendar if e.domain == "notice" and first.isoformat() in e.description]
        actual = [(e.date, e.operative) for e in entries]
        total += 1
        if actual != expected or result.rejected or (len(valid) != 1 and (
            ("More than one deadline" if valid else "No candidate deadline") not in entries[0].basis
            or result.warnings.count(entries[0].description) != 1
            or "cannot be determined" not in entries[0].description
            or not {base.splitlines()[-1], *change.splitlines()[::2]} <= {c.quote for c in entries[0].citations}
            or any(f.attributes.get("date_role") == "price_notice" and first.isoformat() in f.statement
                   for f in result.facts)
        )):
            failures.append([src, dst, when, expected, actual])
    return row("WIN-matrix-" + ("two-edits" if split else "one-edit"), "live",
               [156 if split else 390, 0], [total, len(failures)], f"First discrepancies {failures[:3]}")


def run():
    cases = [matrix(False), matrix(True)]

    def check(name, expected, actual):
        cases.append(row("WIN-" + name, "live", expected, actual, "Synthetic amendment and evidence checks"))

    changed = read(change=DOUBLE)
    entries = prices(changed)
    check("double", [["2025-01-05", False], ["2026-02-04", True], ["2027-02-04", True]],
          [[e.date, e.operative] for e in entries])
    check("chain", True, len(entries) == 3 and all(
        [c.quote for c in e.citations[:3]] == [SECOND, FIRST.splitlines()[-1], SINGLE.splitlines()[-1]]
        and FIRST.splitlines()[0] in [c.quote for c in e.citations] for e in entries[1:]))
    for name, line in (("effective", 'This Agreement is entered into as of May 15, 2024 (the "Effective Date").'),
                       ("end", "The initial term continues until May 15, 2027.")):
        conflict = read(SINGLE.replace("1. Pricing", line + "\n\n1. Pricing"), base_manifest_effective_date="2024-04-01")
        check("conflict-" + name, True, not prices(conflict)
              and any("conflicting" in w.lower() for w in conflict.warnings)
              and (name != "effective" or not any("written date was used" in w for w in conflict.warnings))
              and any(e.date is None and any(c.quote == line for c in e.citations)
                      and "cannot be determined" in e.description for e in conflict.calendar))
    invoice = read(SINGLE.replace("1.1 Manufacturer", "1.1 Customer shall pay upon receipt of invoice. Manufacturer"))
    check("invoice", True, len(prices(invoice)) == 3 and not any("net_days" in f.attributes for f in invoice.facts))
    trigger = "after each anniversary of the Effective Date"
    new = read(SINGLE.replace("before each anniversary of the Effective Date", "after shipment"),
               amendment("January 20, 2025", trigger, "after shipment"))
    check("new-rule", True, [e.date for e in prices(new)] == ["2026-01-25", "2027-01-25"]
          and any(not e.date and "2025-01-15" in e.description for e in new.calendar))
    after = "Manufacturer shall give written notice five (5) days " + trigger + ".\n"
    for adding in (False, True):
        a, b = ("after notice of breach", trigger) if adding else (trigger, "after notice of breach")
        versions = read(SINGLE + after.replace(trigger, a), amendment("March 1, 2025", b, a))
        expected = ["2025-01-05", "2026-01-05", "2027-01-05"] + (
            ["2026-01-20", "2027-01-20"] if adding else ["2025-01-20"])
        check("add" if adding else "remove", sorted(expected), sorted(e.date for e in prices(versions)))
    check("one-anchor", 3, sum(f.attributes.get("date_role") == "anniversary"
                               for f in read(SINGLE + after).facts))
    switch = read(change=amendment("January 15, 2025", "Customer shall give written notice ten (10) days after",
                                   "Manufacturer shall give written notice ten (10) days before"))
    affected = [e for e in switch.calendar if e.domain == "notice" and "2025-01-15" in e.description]
    check("party-switch", True, len(affected) == 1 and affected[0].date is None
          and {c.document_name for c in affected[0].citations} == {"Change", "Base"})
    for typed in (None, "2026-03-31"):
        result = read(BASE, typed_quarter_end=typed)
        check("quarter-" + ("typed" if typed else "empty"), ["3.1", "3.2"],
              [e.citations[0].section for e in result.calendar if e.typed_quarter_end_eligible])
    return cases
