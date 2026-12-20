# CHECKPOINT-04-PREFLIGHT — Baseline Qualification

## Objective
Qualify the current active FiveAxis v2.0.12 working tree before SUPPORTFREE-01. Use the SUPPORTFREE-00 audit and existing stabilization evidence. Do not start SUPPORTFREE implementation.

## Scope
- Resolve active source, HEAD, branch, index, config-v1.2 profile, engine identity and complete source manifest. Compare against SUPPORTFREE-00 snapshots; explain all differences.
- Locate existing SOURCE-VALIDATION, REGRESSION-04 and CHECKPOINT-04 reports and their raw evidence. Reuse valid evidence only if it binds to the current source, test manifests, active imports and profile. Do not claim a targeted subset is a full regression.
- Inventory modified, deleted and untracked paths. Explicitly account for MATH-16B–20, EXFIX-01, SOURCE-FIX-01, TEST-MIGRATE-01-FIX-01, test registry changes, and deleted architectural instructions. Identify expected project files versus generated outputs. Never restore, discard or stage files automatically.
- Check outstanding migration findings: the 10 dependent registry entries, 11 source-validation files and 3 child runners from the migration report, if applicable. Confirm their actual identities from the report; do not assume counts are still current. Check PATH-BRIDGE child-test accounting and active-source provenance.
- Verify the original CHECKPOINT-04 acceptance gates against current evidence, including the required integrated non-GUI regression and restore qualification. Identify which gates remain pending. Do not rerun an already valid full regression; do not start a new one in this preflight.
- Propose an explicit checkpoint inclusion/exclusion manifest and the exact next missing gate. Do not change source, tests, configuration or registry. No commit, tag, stage, restore, reset, stash, G-code, machine motion or GUI/render tests.

## Acceptance
- G0: active baseline and provenance identified, all deltas explained or explicitly unresolved.
- G1: each prior validation/regression gate has evidence, source identity and status; missing or stale evidence is not PASS.
- G2: all checkpoint candidates classified; unresolved deletions, untracked source and migration findings listed separately.
- G3: exact next action identified: SOURCE-VALIDATION, REGRESSION-04, checkpoint approval/restore gate, or SUPPORTFREE-01 if CHECKPOINT-04 is already fully qualified.

## Deliverables and stop
Write `docs/reports/CHECKPOINT-04-PREFLIGHT_REPORT.md` and `docs/reports/CHECKPOINT-04-PREFLIGHT_MANIFEST.csv`. Return PASS/PARTIAL/BLOCKED for preflight, checkpoint gate states, evidence references, unresolved decisions and one recommended next action. Stop. Do not create the checkpoint or implement SUPPORTFREE-01 without a subsequent explicit instruction.
