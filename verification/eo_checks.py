"""US dollars, one run and currency. Compare the ideal-real arithmetic of selected
TS expressions with actual JS. Never confuse bucket conservation with lot identity.
"""

import ast
import json
import os
import re
import subprocess
from itertools import product
from pathlib import Path

import z3 as z
from proof_log import row, solve


def expr(src, pattern, vars):
    # Lift only scalar expressions on the populated, finite path. No eval.
    matches = re.findall(pattern, src)
    if len(matches) != 1:
        raise ValueError("Re-review formula: " + pattern)

    def lift(x):
        if isinstance(x, ast.Name):
            return vars[x.id]
        if isinstance(x, ast.Constant) and type(x.value) in (int, float):
            return z.RealVal(str(x.value))
        if isinstance(x, ast.BinOp):
            a, b = lift(x.left), lift(x.right)
            return {ast.Mult: lambda: a * b, ast.Add: lambda: a + b, ast.Sub: lambda: a - b}[
                type(x.op)
            ]()
        if isinstance(x, ast.Call) and ast.unparse(x.func) == "Math.max" and not x.keywords:
            a, b = map(lift, x.args)
            return z.If(a >= b, a, b)
        raise ValueError("Unsupported formula: " + ast.dump(x))

    return lift(ast.parse(matches[0], mode="eval").body)


def symbolic():
    lib = Path(os.environ["CT_ROOT"]) / "commercial-legal-cockpit/lib"
    e = (lib / "economics.ts").read_text()
    w = (lib / "eoWaterfall.ts").read_text()
    i, n, r, k, d, h = z.Reals("stock ncnr reduction coverage dispute overlap")
    t = expr(
        e,
        r"const strandedInventoryExposure = ([^;]+);",
        {"inventory": i, "ncnr": n, "forecastReduction": r},
    )
    u = expr(
        e,
        r"const terminationExposure = ([^;]+);",
        {"strandedInventoryExposure": t, "terminationCoverage": k},
    )
    c = expr(
        w,
        r"if \(total !== null && unrecovered !== null\) customerLiable = ([^;]+);",
        {"total": t, "unrecovered": u},
    )
    f = expr(
        w,
        r"const flexRisk = .*? : disputed === null \? unrecovered : ([^;]+);",
        {"unrecovered": u, "disputed": d},
    )
    valid = z.And(i >= 0, n >= 0, 0 <= r, r <= 1, 0 <= k, k <= 1, d >= 0, h >= 0, h <= i, h <= n)
    rows = []

    def test(name, formula, detail, kind="proof"):
        s = z.SolverFor("QF_NRA")
        s.set(timeout=5000)
        s.add(valid, d <= u)
        premise = str(solve(s, "EO-" + name + "-premise"))
        s.add(formula)
        ans = solve(s, "EO-" + name)
        if ans == z.sat:
            m = s.model()
            detail += " Witness " + str(
                {str(a): str(m.eval(a, model_completion=True)) for a in [i, n, r, k, d, h]}
            )
        rows.append(
            row(
                "EO-" + name,
                kind,
                ["sat", "unsat" if kind == "proof" else "sat"],
                [premise, str(ans)],
                detail,
            )
        )

    test(
        "partition",
        z.And(d <= u, z.Or(t != c + d + f, c < 0, f < 0, u < 0, c > t, d > t, f > t, c != t * k)),
        "For a valid dispute, each bucket is bounded and the three sum to the stated total. Exact reals.",
    )
    test(
        "union",
        t - (i + n - h) * r != h * r,
        "Excess over unique inventory equals overlap times forecast reduction. Overlap zero gives equality.",
    )
    test(
        "mutant",
        z.And(d > 0, d <= u, c + d + u != t),
        "Negative control retains the dispute inside residual risk as well as in its own bucket.",
        "control",
    )
    # Reference rule only. Key = one canonical, equal-value slice of exposure.
    # On-hand supersedes NCNR for that slice. Prior recovery extinguishes it.
    stock, committed, paid, covered, challenged = z.Bools("on_hand committed paid covered disputed")
    unique = z.Or(stock, committed)
    recognized = z.If(stock, 1, 0) + z.If(z.And(committed, z.Not(stock)), 1, 0)
    pending = z.And(recognized == 1, z.Not(paid))
    buckets = [
        z.And(pending, covered),
        z.And(pending, z.Not(covered), challenged),
        z.And(pending, z.Not(covered), z.Not(challenged)),
    ]
    count = z.Sum([z.If(x, 1, 0) for x in buckets])
    check = z.Solver()
    check.set(timeout=5000)
    check.add(z.Or(recognized != z.If(unique, 1, 0), count != z.If(z.And(unique, z.Not(paid)), 1, 0)))
    rows.append(
        row(
            "EO-identity-policy",
            "proof",
            "unsat",
            str(solve(check, "EO-identity-policy")),
            "Reference policy per canonical slice. Every unpaid eligible slice is classified once, even if both input streams contain it. Already recovered slices are excluded. Slice IDs and recovery flags must be supplied correctly.",
        )
    )
    return rows


def run():
    rows = symbolic()
    args = []

    def case(stock=100, ncnr=0, cut=100, cover=60, dispute=0, **kw):
        args.append(dict(stock=stock, ncnr=ncnr, cut=cut, cover=cover, dispute=dispute, **kw))

    grid = []
    for stock, ncnr, cut, cover in product(
        [0, 100, 10000], [0, 2000], [0, 25, 50, 100], [0, 20, 60, 100]
    ):
        total = (stock + ncnr) * cut // 100
        residual = total * (100 - cover) // 100
        for dispute in sorted({0, residual // 2, residual}):
            case(stock, ncnr, cut, cover, dispute)
            grid.append([total, total - residual, dispute, residual - dispute])
    case(100000, 40000, 50, 60, 0, ledger="A,stock,40000,open\nB,stock,60000,open\nA,ncnr,40000,open")
    case(100000, 0, 50, 60, 0)
    case(cover=100, dispute=0.004)
    case(dispute=40.01)
    case(dispute=-1)
    case(dispute=None)
    case(missing=True)
    case(persisted={"strandedInventoryExposure": 100, "terminationExposure": 120})
    proc = subprocess.run(
        ["node", str(Path(__file__).with_name("eo_bridge.mjs"))],
        input=json.dumps(args),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr)
    batch = json.loads(proc.stdout)
    results = batch["rows"]
    if len(results) != len(args):
        raise ValueError("Incomplete results")

    def amounts(x):
        return [x["steps"][k] for k in ("total", "customer-liable", "disputed", "flex-risk")]

    bad = [
        (a, b, x)
        for a, b, x in zip(args[: len(grid)], grid, results[: len(grid)], strict=True)
        if not x["accepted"]
        or any(v is None or abs(v - y) > 1e-8 for v, y in zip(amounts(x), b, strict=True))
    ]
    rows.append(
        row(
            "EO-grid",
            "live",
            0,
            len(bad),
            f"{len(grid)} valid disjoint scenarios with zero, partial or full dispute. Absolute tolerance USD 1e-8. esbuild {batch['esbuild']}, {batch['formula']}. First mismatch {bad[:1]}",
        )
    )
    overlap, net, small, over, neg, absent, missing, corrupt = results[len(grid) :]
    rows.extend(
        [
            row(
                "EO-duplicate-input",
                "live",
                [50000, 30000, 0, 20000],
                amounts(overlap),
                "USD 100k on hand includes all USD 40k NCNR, 50% cut, 60% covered. The same slice A occurs in both input streams. Order: total, customer, disputed, Flex.",
            ),
            row(
                "EO-netted",
                "live",
                [50000, 30000, 0, 20000],
                amounts(net),
                "Same lots after external reconciliation. Only incremental NCNR enters the formula.",
            ),
            row(
                "EO-strict-dispute",
                "live",
                False,
                small["accepted"],
                f"USD 100 with 100% coverage. Strict no-overage policy vs USD 0.004 dispute. Raw output {small}",
            ),
            row("EO-over", "live", False, over["accepted"], "USD 40.01 against USD 40.00 residual."),
            row("EO-negative", "live", False, neg["accepted"], "Negative dispute."),
            row(
                "EO-unknown",
                "live",
                [[100, 60, None, 40], True],
                [amounts(absent), any("disputed" in x for x in absent["warnings"])],
                "Unknown dispute remains null with warning and full residual.",
            ),
            row(
                "EO-missing",
                "live",
                [[None] * 4, True],
                [amounts(missing), bool(missing["warnings"])],
                "Missing run.",
            ),
            row(
                "EO-invalid-record",
                "live",
                True,
                all(v is None for v in amounts(corrupt))
                and any("Inconsistent" in w for w in corrupt["warnings"]),
                f"Defensive test only. Injected inconsistent stored total 100 and residual 120 should block a clean display. Received {corrupt}. Not generated by the normal formula.",
            ),
        ]
    )
    return rows
