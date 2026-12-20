# SOURCE-VALIDATION — CHECKPOINT-04

## Objective
Close only source-validation gate S identified by
`docs/reports/CHECKPOINT-04-PREFLIGHT_REPORT.md`, sections 3.3 and 6.
Read the preflight report, manifest and FIX-R2 impact matrix first.
Verification only; do not implement fixes or approve pending decisions.

## G0 — Bind the baseline
- Active v2.0.12, branch `evolve-03`, HEAD `a964bdf53374491d0c3baadadefc3285d404700e`, empty index.
- Reproduce the 259-file source manifest (`8c08a700d311…`) using the preflight method; compare full hashes against its evidence.
- Resolve `config-v1.2` by default with `FIVEAXIS_MACHINE_PROFILE` unset; verify engine SHA against preflight.
- Capture status and hashes before/after, including historical evidence and learning DB; do not mutate them.
- Stop with BLOCKED if baseline drift is unexplained. Use existing `.venv-dev`; no dependency installation.

## G1 — Focused checks
Review the 11 changed Python files and affected callers against the FIX-R2 scope.
Reuse hash-bound PASS evidence from HARDEN-01, TEST-MIGRATE-01-FIX-01 and SUPPORTFREE-00; list evidence and its limits.
Run only uncovered checks using repository-supported runner options:
1. `scripts/run_tests.py --suite gui` with offscreen Qt (7 modules, 86 expected tests; no GUI development).
2. `scripts/run_tests.py --select tests/test_headless_profiles.py --select tests/test_profile_regressions.py` (8 + 20 expected tests).
3. M17 `real`, M18 `evidence`, M19 `evidence`, M20 `audit` and `evidence`.
   Inspect entry points and safely redirect all writes to the new evidence directory, using in-process OUT overrides where supported, without editing scripts. Verify output confinement before running. Never overwrite historical results or run a command with unproven side-effect isolation.
   Check the M18 above-profile-tilt rejection fixture explicitly. Record positive and negative outcomes against existing contracts, including expected UNRESOLVED cases.

Use `headless_results/source_validation/` for new evidence only.
Record interpreter, profile, loaded first-party module origins, exact commands, IDs/counts, exits, logs, artifacts and checksums. Existing child-runner weaknesses are not authorization to edit them: inspect logs and verify origin/skip status independently where possible. If origin, coverage or isolation cannot be established, mark the affected check PARTIAL/BLOCKED, never PASS.

## G2 — Verdict and preservation
- Required tests pass with zero unexpected failures, errors or skips; expected IDs and counts reconcile.
- All required script checks satisfy their declared contracts; no physical qualification claims.
- First-party core imports resolve only to active v2.0.12; allow only documented root shims/entry points and test infrastructure.
- Source, tests, registry, config, historical evidence, HEAD and index are unchanged. Report unexplained deltas.
- Give per-file evidence and a PASS/PARTIAL/FAIL/BLOCKED verdict for gate S.
- Classify failures and missing evidence; propose minimal follow-up, do not fix.

## Deliverables and stop
`docs/reports/SOURCE-VALIDATION_REPORT.md`
`headless_results/source_validation/` (logs, baseline snapshots, evidence matrix, checksum manifest).
Include remaining A1–A3/D1–D6 decisions, unapproved registry changes, and whether REGRESSION-04 can start.
No full regression, render suite, commit, stage, tag, restore, reset, deletion, G-code, machine motion or SUPPORTFREE implementation.
Stop after the report.
