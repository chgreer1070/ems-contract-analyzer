# ContractTwin acceptance checks

The Commercial Legal Cockpit workflow runs **ContractTwin formal verification** for pull requests to main. The existing **CI gate** requires success from this job in the same workflow and checks the latest matching event on the PR head. A failed, missing, cancelled or skipped result cannot satisfy it. Branch protection and release authorization are separate repository settings.

## Run locally

Use Python 3.12 and Node 22 in a clean checkout. From the repository root in a virtual environment, choose a new output directory on each run.

```sh
python -m pip install -r verification/requirements.txt
npm ci --prefix commercial-legal-cockpit --ignore-scripts --no-audit --no-fund
python verification/verify.py --out verification-results
python verification/replay.py verification-results/queries
npm run test:economics --prefix commercial-legal-cockpit
python .github/scripts/ci_gate.py --self-test
```

CI retains the synthetic JSON results and SMT-LIB inputs and answers for 14 days. The SHA identifies the checkout, which on pull_request can be the test merge. No customer records, model calls or deployed services are needed. The Python package tests run separately in the reading service job.

## Assurance boundary

- **Proofs** ask Z3 for a violating input. UNSAT discharges the stated obligation under its assumptions. SAT on an intentional mutation shows the check distinguishes the broken rule. Missing suites, timeouts, unknown answers and unsupported source shapes fail the job. The CLI replay uses the same solver, not an independent proof checker.
- **Deadlines** use induction over forward and backward weekday loops tied to the Python syntax. Assume a positive count, exclude the trigger, omit holidays and stay within the date range. Parser tests independently exercise direction, weekend inclusion, separate obligations, citations, undated holds, leap-day assumptions and transfer into the cockpit. Other wording or legal conventions require review.
- **Prices** use a reference policy for whole-unit thresholds, effective day, prior receipt and approval. The reader cannot decide actual order eligibility. For recognized qualifications it keeps the clause, warns and withholds the scalar price. Tests cover both extraction paths and replacement clauses. This does not resolve external schedules or authorize billing.
- **Inventory** translates selected arithmetic expressions to exact reals and checks a reference policy for individual slices. The arithmetic assumes nonnegative inputs, fractions between zero and one and a dispute within the uncovered balance. The execution checks use the actual JavaScript, including 186 disjoint examples, 672 dispute decisions checked against Python rational arithmetic, overlap, precision and invalid saved data. The HTTP handler tests mock access and persistence. The proofs do not establish that a human assigned the right identifiers or that floating-point operations are exact.

## Economics request change

For nonzero inventory or NCNR, POST /api/economics now requires an inventoryLedger string for previews and saves. Enter a stable slice ID, source, positive USD amount (up to two decimal places) and recovery status per line. No header or thousands separators. Each source must sum to its gross input. Use anonymized IDs, at most 80 ASCII letters, digits or characters from ._:- with case ignored.

```text
A,stock,40000,open
B,stock,60000,open
A,ncnr,40000,open
```

Here stock is USD 100,000 and NCNR is USD 40,000. A occurs once in each with consistent value and status, leaving USD 100,000 net. Use recovered instead of open for a previously recovered slice in every source. Split partial overlap and partial recoveries into distinct IDs. A duplicate in the same source or inconsistent cross-source values block calculation. The ledger limit is one million characters and combined balances must stay below 2^45 USD to retain cent precision.

The stored inputs contain reconciled values for the existing formula plus inventoryReconciliation with the gross figures, source ledger, adjustments and reconciliation version. With complete inputs, the validator uses integer cents and the decimal percentages represented in JSON to find the largest whole-cent dispute within the uncovered balance. For example, USD 10,000 with a 100% cut and 99.9% coverage permits USD 10.00. Increasing coverage to 99.900001% leaves USD 9.9999 and permits only USD 9.99. The underlying modeled amounts still use JavaScript numbers.

Existing runs are not rewritten. The waterfall checks available inputs against stored totals and coverage, even without a ledger. Contradictions suppress the amounts. Unreconciled positive totals carry an unverified warning. Where only a legacy residual is available, the dispute comparison allows for floating-point noise capped at USD 0.0001. Reconcile recovery history across runs against the source records before approval.

When changing formulas or loop shapes, review the model and its connection to the code in the same PR. Do not remove a failing obligation to make the check pass.

### Annual amendment checks

The formal job also runs synthetic reader and projection checks. The 390 single-edit and 156 two-edit examples test both directions, effective-day boundaries and undated holds with both sources. They are finite tests. The SMT proofs cover the separate modeled obligations described above.
