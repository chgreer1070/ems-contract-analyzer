"""ContractTwin notice calendar. All texts are synthetic.

Model both weekday loops using integer dates, Monday=0 and no holidays.
The trigger is excluded, counts are positive and the answer must fit a
Python date. Prove initialization, preservation, progress and exact exit.
The AST shape guard binds the modeled steps to the loaded helper, subject
to the usual date/timedelta semantics. The parser and calendar builder are
tested separately by execution, not proved. No LLM or live matter is used.
"""

import ast
import inspect
from datetime import date, timedelta

import z3 as z
from contracttwin.calendar_builder import _add_business_days, _subtract_business_days
from contracttwin.pipeline import AnalysisRequest, analyze
from proof_log import row, solve


def _threshold(helper, direction):
    """Only lift this loop shape. Reject new transitions until they are modeled."""
    body = ast.parse(inspect.getsource(helper)).body[0].body
    expected = ast.parse(f"""
current = anchor
remaining = days
while remaining:
    current {"+=" if direction == 1 else "-="} timedelta(days=1)
    if current.weekday() < LIMIT:
        remaining -= 1
return current
""").body
    try:
        bound = body[2].body[1].test.comparators[0].value
    except (AttributeError, IndexError) as err:
        raise ValueError("Unsupported weekday loop. Recheck transition model.") from err
    if type(bound) is not int:
        raise ValueError("Expected an integer weekday bound.")
    expected[2].body[1].test.comparators[0] = ast.Constant(value=bound)
    if list(map(ast.dump, body)) != list(map(ast.dump, expected)):
        raise ValueError("Weekday loop shape changed. Recheck transition model.")
    return bound


def _weekday_proof(helper, direction, prefix):
    # Integer Mondays are multiples of 7. W(x) includes day x. For backward
    # counting the interval is [x, anchor), for forward it is (anchor, x].
    def W(x):
        return 5 * (x / 7) + z.If(x % 7 < 5, x % 7 + 1, 5)

    a, n, c, r = z.Ints("anchor count current remaining")

    def elapsed(x):
        return W(x) - W(a) if direction == 1 else W(a - 1) - W(x - 1)

    def invariant(x, rem):
        exact = z.And(x != a, x % 7 < 5, elapsed(x - direction) == n - 1)
        return z.And(
            (x - a) * direction >= 0,
            rem >= 0,
            rem <= n,
            elapsed(x) + rem == n,
            z.Implies(rem == 0, exact),
        )

    def rank(x, rem):
        # Each remaining weekday costs at most three steps. Account for
        # the two possible weekend steps before the next decrement.
        two, one = (4, 5) if direction == 1 else (0, 6)
        return 3 * rem + z.If(x % 7 == two, 2, z.If(x % 7 == one, 1, 0))

    def step_ok(limit):
        nxt = c + direction
        left = r - z.If(nxt % 7 < limit, 1, 0)
        return z.And(invariant(nxt, left), rank(nxt, left) >= 0, rank(nxt, left) < rank(c, r))

    domain = z.And(a >= 0, n > 0)
    loop = z.And(domain, invariant(c, r), r > 0)
    bound = _threshold(helper, direction)
    for stage, premise, claim in (
        ("base", domain, invariant(a, n)),
        ("step", loop, step_ok(bound)),
    ):
        name = prefix + stage
        s = z.Solver()
        s.set(timeout=10000)
        s.add(premise)
        feasible = str(solve(s, "DL-" + name + "-premise"))
        s.add(z.Not(claim))
        verdict = str(solve(s, "DL-" + name))
        detail = f"{helper.__name__} bound {bound}. Feasible premise, then search for a violation."
        if verdict == "sat":
            detail += " Witness " + str(s.model())
        yield row("DL-" + name, "proof", ["sat", "unsat"], [feasible, verdict], detail)
    s = z.Solver()
    s.set(timeout=10000)
    # Both mutations start immediately before reaching a Saturday.
    s.add(loop, a == (4 if direction == 1 else 6), c == a, n == 2, r == n, z.Not(step_ok(6)))
    name = prefix + "mutant"
    yield row(
        "DL-" + name,
        "control",
        "sat",
        str(solve(s, "DL-" + name)),
        "Counting Saturday must break the weekday invariant.",
    )


def _matrix(helper, direction, prefix):
    # Enumerate an independent calendar then index by the contractual count.
    failures = []
    for w in range(7):
        anchor = date(2024, 1, 1) + timedelta(days=w)
        dates = (anchor + timedelta(days=direction * k) for k in range(1, 526))
        eligible = [d for d in dates if d.isoweekday() <= 5]
        for n in range(1, 367):
            expected = eligible[n - 1]
            actual = helper(anchor, n)
            if expected != actual:
                failures.append([str(anchor), n, str(expected), str(actual)])
    yield row(
        "DL-" + prefix + "weekdays",
        "live",
        0,
        len(failures),
        f"{helper.__name__} across 7 start weekdays × counts 1–366 = 2,562. "
        f"First discrepancies [anchor, count, expected, observed] {failures[:3]}",
    )


def _pipeline():
    definition = '1. Definitions\n\n1.1 "Business Day" means any day except Saturday and Sunday.\n\n'
    notice = (
        "2. Notices\n\n2.1 Notice. Customer shall give written notice no later "
        "than two (2) business days after January 2, 2026."
    )
    eo = notice.replace("2.1 Notice", "2.1 E&O Notice").replace(
        "January 2, 2026", "the end of the calendar quarter ending March 31, 2026"
    )
    second = (
        "\n\n2.2 Notice. Manufacturer shall give written notice no later than "
        "two (2) business days after January 5, 2026."
    )
    effective = 'This Agreement is entered into as of January 15, 2024 (the "Effective Date").\n\n'
    term = "The initial term begins on the Effective Date and continues until December 31, 2026.\n\n"
    pricing = (
        "1. Pricing\n\n1.1 Price Notice. Manufacturer shall give written notice no later "
        "than ten (10) days before each anniversary of the Effective Date."
    )
    base = effective + term + pricing
    leap = base.replace("January 15, 2024", "February 29, 2024").replace(
        "December 31, 2026", "March 1, 2025"
    )
    for name, text, expected, label in (
        ("friday", definition + notice, ["2026-01-06"], "Friday plus two weekdays"),
        (
            "coordinated",
            definition + notice[:-1] + ", and Manufacturer shall give notice three (3) business days after January 5, 2026.",
            ["2026-01-06", "2026-01-08"],
            "Each party has its own count and trigger within the same sentence",
        ),
        (
            "mixed",
            effective + term + definition + notice
            + " Manufacturer shall give written notice of termination thirty (30) days before the end of the initial term.",
            ["2026-01-06", "2026-12-01"],
            "A business-day notice and a calendar-day termination notice share a source line",
        ),
        ("eo-after", definition + eo, ["2026-04-02"], "Two business days after quarter end"),
        (
            "eo-before",
            definition + eo.replace("after", "before"),
            ["2026-03-27"],
            "Two business days before quarter end",
        ),
        (
            "included",
            definition.replace("except", "including") + notice,
            ["2026-01-04"],
            "Saturday and Sunday included by definition",
        ),
        (
            "distinct",
            definition + notice + second,
            ["2026-01-06", "2026-01-07"],
            "Two parties and separate triggers with the same interval",
        ),
        (
            "distinct-counts",
            definition + notice + second.replace("two (2)", "three (3)"),
            ["2026-01-06", "2026-01-08"],
            "Separate notices with different counts and triggers",
        ),
        ("annual-before", base, ["2025-01-05", "2026-01-05"], "Ten days before each anniversary"),
        (
            "annual-after",
            base.replace("before", "after"),
            ["2025-01-25", "2026-01-25"],
            "Ten days after each anniversary",
        ),
        ("leap", leap, ["2025-02-18"], "February 28 fallback with linked assumption"),
        ("missing-term", effective + pricing, [], "term end is missing"),
        ("undefined", notice, [], "business-day meaning is missing"),
        (
            "holidays",
            definition.replace("Saturday and Sunday", "Saturday, Sunday and public holidays") + notice,
            [],
            "excludes holidays",
        ),
        (
            "trigger",
            definition + notice.replace("January 2, 2026", "shipment"),
            [],
            "cannot be determined",
        ),
        ("conflict", definition + notice.replace("two (2)", "two (3)"), [], "does not match"),
    ):
        out = analyze(AnalysisRequest(base_name="Synthetic calendar", base_text=text, amendments=[]))
        due = [
            e
            for e in out.calendar
            if e.domain in ("notice", "excess_and_obsolete", "termination") and e.date is not None and e.operative
        ]
        actual = sorted(e.date for e in due)
        sources = {f.id for f in out.facts if f.operative}
        if expected:
            for e in due:
                if (
                    not e.citations
                    or not all(q.quote and q.quote in text for q in e.citations)
                    or len(set(e.depends_on)) < 2
                    or not set(e.depends_on) <= sources
                ):
                    actual.append("missing evidence or dependency")
            if len({e.id for e in due}) != len(due):
                actual.append("duplicate deadline ID")
            if name in {"eo-before", "annual-after"}:
                wrong = "after" if name == "eo-before" else "before"
                descriptions = [e.description for e in out.calendar if e.operative]
                descriptions.extend(
                    f.statement for f in out.facts if f.operative and f.domain == "notice"
                )
                if any(f"days {wrong}" in desc.lower() for desc in descriptions):
                    actual.append("incorrect direction in displayed notice")
            if name == "leap":
                assumptions = {
                    f.id
                    for f in out.facts
                    if f.kind == "assumption" and "February 28" in f.statement and f.citations
                }
                if not any(assumptions.intersection(e.depends_on) for e in due):
                    actual.append("missing February 28 assumption link")
        else:
            why = (
                out.warnings
                if name == "conflict"
                else [e.description for e in out.calendar if e.date is None and e.citations]
            )
            if not any(label in message for message in why):
                actual.append("missing uncertainty explanation")
        trace = {
            "extracted": [f.statement for f in out.facts if f.domain == "notice" and f.operative],
            "calendar": [e.description for e in out.calendar if e.operative],
            "warnings": out.warnings,
        }
        yield row(
            "DL-" + name,
            "live",
            expected,
            actual,
            label + ". Synthetic text " + text + "\nTrace " + str(trace),
        )


def _typed_quarter():
    text = """1. Definitions

1.1 "Business Day" means any day except Saturday and Sunday.

2. Notices

2.1 Customer shall give E&O notice two (2) business days before the end of the calendar quarter.
2.2 Manufacturer shall give E&O notice two (2) business days after the end of the calendar quarter.
2.3 Supplier shall give notice three (3) business days after shipment.
2.4 Buyer shall give E&O notice two (2) business days before the calendar quarter ending June 30, 2026.
2.5 Customer shall give E&O notice three (3) business days after the end of the calendar quarter or shipment.
"""
    out = analyze(AnalysisRequest("Synthetic", text, [], typed_quarter_end="2026-03-31"))
    expected = [
        ["2.1", "fact", None], ["2.1", "assumption", "2026-03-27"],
        ["2.2", "fact", None], ["2.2", "assumption", "2026-04-02"],
        ["2.3", "fact", None], ["2.4", "inference", "2026-06-26"], ["2.5", "fact", None],
    ]
    actual = [[e.citations[0].section, e.kind, e.date] for e in out.calendar]
    for e in out.calendar:
        if e.kind == "assumption" and (
            "Your date, not from the contract" not in e.description or len(set(e.depends_on)) != 2
            or not all(c.quote and c.quote in text for c in e.citations)
        ):
            actual.append("missing assumption evidence")
    if any("2026-03-31" in f.statement for f in out.facts):
        actual.append("user input promoted to a contract fact")
    return row("DL-typed-quarter", "live", expected, actual, text)


def run():
    rows = []
    for args in ((_add_business_days, 1, ""), (_subtract_business_days, -1, "back-")):
        rows.extend(_weekday_proof(*args))
        rows.extend(_matrix(*args))
    return rows + list(_pipeline()) + [_typed_quarter()]
