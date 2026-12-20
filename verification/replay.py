"""Replay emitted SMT-LIB queries with the Z3 command line. No ContractTwin imports."""

import argparse
import subprocess
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory", type=Path)
    args = ap.parse_args()
    files = sorted(args.directory.glob("*.smt2"))
    if not files or len(files) != len(list(args.directory.glob("*.answer"))):
        raise SystemExit("No complete query set.")
    for path in files:
        target = path.with_suffix(".answer").read_text().strip()
        got = subprocess.check_output(["z3", "-smt2", str(path)], timeout=15, text=True).strip()
        if got != target or got not in ("sat", "unsat"):
            raise SystemExit(f"{path.name} expected {target}, received {got}")
        print(path.stem, got)
    print(len(files), "answered as recorded. Same solver, no independent proof certificates.")


if __name__ == "__main__":
    main()
