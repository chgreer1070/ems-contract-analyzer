"""Emit replayable SMT-LIB inputs, preserving SAT/UNSAT/unknown separately."""

import os
from pathlib import Path


def solve(solver, name):
    out = os.getenv("CT_QUERY_DIR")
    if out:
        path = Path(out) / (name + ".smt2")
        path.write_text(solver.to_smt2(), encoding="utf-8")
    answer = solver.check()
    if out:
        path.with_suffix(".answer").write_text(str(answer) + "\n", encoding="utf-8")
    return answer


def row(id, kind, expected, actual, detail):
    return {
        "id": id,
        "kind": kind,
        "status": "PASS" if actual == expected else "FAIL",
        "expected": expected,
        "actual": actual,
        "detail": detail,
    }
