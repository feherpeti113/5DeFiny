# SUPPORTFREE-00 — Architecture and Dependency Audit

## Objective
Audit the current active FiveAxis source and identify the shortest verified path from STL import to a safe SUPPORTFREE five-axis export. Reuse existing implementations before proposing new mathematics.

## Scope
- Resolve the active version, Git HEAD, dirty working tree, entry points and canonical machine profile. Do not assume the archived version is active.
- Inspect MATH-01–20 (including sub-tasks), EXMATH/EXFIX, EVOLVE, stabilization/migration results, kinematics, collision, nonplanar slicing/deposition/motion, learning and export modules.
- Map the canonical P01–P36 process definitions to actual code, call sites, inputs/outputs, dependencies and tests. Locate the original definitions first; if unavailable, explicitly flag the mapping as provisional and preserve that gap in the report. Do not invent canonical IDs.
- Trace the actual headless STL-to-export pipeline. Distinguish reachable code from isolated libraries, archived implementations and planned features.
- Identify whether support evaluation considers previously deposited material, adaptive orientation candidates, partial layers, backward support dependencies, deposition ordering, volume completeness, continuous machine motion and collision with the growing part.
- Check whether generation optimization evaluates feasible deposition, not only E=0 travel, and whether export preserves validated motion and extrusion semantics.
- Keep SUPPORTFREE independent of load CSV, SolidWorks Simulation, STRENGTH and GUI work. SUPPORTFREE means minimizing auxiliary supports, not accepting unsupported or incomplete deposition.

## Evidence and status
For each process record: ID/name, source file and symbol, active caller, prerequisites, outputs, test/evidence, implementation status, integration status, verification status, gaps and blockers.
Use IMPLEMENTED/PARTIAL/MISSING for implementation; INTEGRATED/ISOLATED for integration; VERIFIED or NOT_VERIFIED for evidence. Mark BLOCKED separately with its dependency. Do not infer verification from an old PASS report alone.

## Validation
Read existing reports and run only small, relevant headless smoke tests or focused existing tests needed to substantiate critical claims. Record commands, outcomes, and skipped/not-run tests. Do not run full regression, GUI tests, or issue machine motion. Do not generate production G-code. No source changes, test changes, commits, or tags. Write only audit deliverables.

## Deliverables
- `docs/reports/SUPPORTFREE-00_REPORT.md`: active baseline, actual pipeline, P01–P36 evidence matrix, dependency graph, missing links, contradictions, risks, and prioritized implementation tasks with acceptance gates.
- `docs/reports/SUPPORTFREE-00_MATRIX.csv`: machine-readable evidence matrix (one row per process, with source/test references).
- Identify exactly one recommended next implementation task, its prerequisites, affected files, focused tests and acceptance criteria. Separate facts from proposals. If active source, canonical process definitions, or critical evidence are missing, report PARTIAL/BLOCKED as appropriate rather than asserting readiness.

## Stop condition
Stop after the audit. Report PASS/PARTIAL/BLOCKED for audit completeness separately from SUPPORTFREE production readiness. Return the report paths, concise findings, evidence gaps and next task. Do not implement the next task.
