"""Direct integration cases for prospective amendment windows (synthetic only)."""
from contracttwin.pipeline import AnalysisRequest, analyze
from proof_log import row

BASE = '''This Agreement is entered into as of January 15, 2024 (the "Effective Date").
The initial term continues until January 15, 2027.

1. Pricing

1.1 Manufacturer shall give written notice ten (10) days before each anniversary of the Effective Date.
1.2 Customer shall give written notice five (5) days after each anniversary of the Effective Date. See Section 2.1.

2. Definitions

2.1 "Business Day" means any day except Saturday and Sunday.

3. Notices

3.1 Customer shall give E&O notice two (2) business days before the end of the calendar quarter.
3.2 Manufacturer shall give E&O notice two (2) business days after the end of the calendar quarter.
3.3 Buyer shall give E&O notice two (2) business days before the calendar quarter ending June 30, 2026.
3.4 Supplier shall give notice two (2) business days after shipment.
'''
def amendment(when, replacement, old="before", section="1.1"):
    return (f'This Amendment is entered into as of {when} (the "Amendment Effective Date").\n\n'
            f'Section {section} is amended by substituting "{replacement}" for "{old}".')

def prices(result, section="1.1"):
    facts = {f.id: f for f in result.facts}
    return [e for e in result.calendar if e.description.startswith("Price-adjustment notice")
            and any(facts[i].section == section and any(k in facts[i].attributes for k in ("notice_days_before_anniversary", "notice_days_after_anniversary"))
                    for i in e.depends_on if i in facts)]

def run():
    cases = []
    def check(name, expected, observed):
        cases.append(row("AM-" + name, "live", expected, observed, "Synthetic prospective version windows"))
    def read(base, changes):
        return analyze(AnalysisRequest("Base", base, changes, typed_quarter_end="2026-03-31"))
    change = amendment("March 1, 2025", "after")
    out = read(BASE, [("Change", change, "2024-01-01")])
    entries = prices(out)
    check("direction-history", [["2025-01-05", False], ["2026-01-25", True], ["2027-01-25", True]],
          [[e.date, e.operative] for e in entries])
    facts = {f.id: f for f in out.facts}
    docs = {"Base": BASE, "Change": change}
    check("provenance", True, bool(entries) and all(
        all(c.quote in docs[c.document_name] for c in e.citations)
        and all(i in facts for i in e.depends_on)
        and any(f.attributes.get("date_role") == "price_notice" and f.attributes.get("date") == e.date
                and f.operative == e.operative and f.citations == e.citations for f in out.facts)
        for e in entries) and entries[0].citations[0].document_name == "Base"
        and entries[1].citations[0].document_name == "Change")
    check("typed-and-contract", [["3.1","assumption","2026-03-27"],["3.2","assumption","2026-04-02"],
                                 ["3.3","inference","2026-06-26"]],
          [[e.citations[0].section,e.kind,e.date] for e in out.calendar if e.date and e.citations[0].section.startswith("3.")])
    check("typed-not-fact", True, all("2026-03-31" not in f.statement for f in out.facts))
    check("other-party", ["2025-01-20","2026-01-20","2027-01-20"], [e.date for e in prices(out,"1.2")])
    for name, base, change in (
        ("two",BASE,amendment("January 15, 2025","after")),
        ("zero",BASE.replace("ten (10) days before","ten (10) days after"),amendment("January 15, 2025","before","after")),
    ):
        result = read(base,[("Change",change,None)])
        check(name+"-hold", True, any(e.date is None and "2025-01-15" in e.description
                                     and "cannot be determined" in e.description for e in result.calendar)
              and any("2025-01-15" in w and "cannot be determined" in w for w in result.warnings)
              and all(e.date not in ("2025-01-05","2025-01-25") for e in prices(result)))
    exact = read(BASE,[("Change",amendment("January 5, 2025","after"),None)])
    check("inclusive-boundary", "2025-01-25", prices(exact)[0].date if prices(exact) else None)
    # With a missing/uncertain rule, never use the old direction as the new one.
    unknown = read(BASE,[("Change",amendment("March 1, 2025","around"),None)])
    check("unresolved-direction", ["2025-01-05"], [e.date for e in prices(unknown)])
    check("unresolved-visible", True, any(e.date is None and "cannot be determined" in e.description
                                        and any(c.document_name == "Change" for c in e.citations) for e in unknown.calendar))
    check("calendar-ids", True, len({e.id for e in out.calendar}) == len(out.calendar))
    concurrent = read(BASE.replace("1.2 Customer", "Manufacturer"), [])
    check("concurrent-directions", ["2025-01-05","2026-01-05","2027-01-05","2025-01-20","2026-01-20","2027-01-20"],
          [e.date for e in prices(concurrent)])
    check("post-term-disclosure", True, any("after the stated term end" in e.basis for e in entries)
          and any("survival or renewal requires review" in w for w in out.warnings))
    return cases
