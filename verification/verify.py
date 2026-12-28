"""Run the pull-request checks against this checkout. No network or customer data."""

import argparse
import json
import os
import platform
import subprocess
import sys
from collections import Counter
from pathlib import Path

import z3

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True, help="New evidence directory")
    args = parser.parse_args()
    path = args.out.resolve()
    path.mkdir(parents=True, exist_ok=False)
    queries = path / "queries"
    queries.mkdir()
    os.environ["CT_ROOT"] = str(ROOT)
    os.environ["CT_QUERY_DIR"] = str(queries)
    os.environ.pop("CONTRACTTWIN_LLM_API_KEY", None)
    sys.path.insert(0, str(ROOT / "contracttwin/src"))

    import amendment_checks
    import deadline_checks
    import eo_checks
    import pricing_checks
    import projection_checks
    import window_checks

    import contracttwin

    if not Path(contracttwin.__file__).resolve().is_relative_to(ROOT / "contracttwin/src"):
        raise RuntimeError("Wrong ContractTwin import")
    results = []
    for module, minimum in (
        (eo_checks, (3, 1, 13)),
        (pricing_checks, (5, 1, 19)),
        (deadline_checks, (4, 2, 19)),
        (projection_checks, (0, 0, 7)),
        (window_checks, (0, 0, 14)),
        (amendment_checks, (0, 0, 13)),
    ):
        cases = module.run()
        counts = Counter(case["kind"] for case in cases)
        for kind, count in zip(("proof", "control", "live"), minimum, strict=True):
            if counts[kind] < count:
                raise RuntimeError(f"Missing {kind} checks in {module.__name__}")
        for case in cases:
            print(case["status"], case["id"])
            if case["status"] != "PASS":
                print(json.dumps(case, ensure_ascii=False))
        results.extend(cases)
    if len({r["id"] for r in results}) != len(results):
        raise RuntimeError("Duplicate verification IDs")
    failures = [r["id"] for r in results if r["status"] != "PASS"]
    report = {
        "sha": os.getenv("GITHUB_SHA")
        or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "python": platform.python_version(),
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
        "z3": z3.get_version_string(),
        "counts": dict(Counter(r["kind"] for r in results)),
        "failures": failures,
        "results": results,
    }
    (path / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(report["counts"], "failures", failures)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
