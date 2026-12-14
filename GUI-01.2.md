# GUI-01.2 — Control Cleanup and Profile Management

## Scope
Work on the active v2.0.12 source. GUI-01.1 is user-approved: verify its evidence and finalize registry entry #41 according to the existing registry rules. Preserve unrelated working-tree changes. Do not commit.

## Implementation
1. Audit every existing GUI action, signal, callback and dependency. Classify as KEEP, MERGE, DEVELOPER, or REMOVE_FROM_GUI. Remove redundant and obsolete controls; move diagnostic/calibration tools to a dedicated developer dialog. Preserve reachable backend functions, CLI operations, four-view workspace, STL import and all existing result/learning data. Report each decision with source evidence. Keep uncertain controls accessible rather than deleting them.
2. Create dedicated `profiles/machines/` and `profiles/slicing/` directories under the canonical writable project data root. Reuse the existing machine_profiles service; do not introduce a parallel resolver. Each profile type has immutable numeric IDs (000 reserved for default), unique display names and revision metadata. Preserve existing machine config IDs, fingerprints and legacy aliases. Do not change machine geometry or numerical defaults.
3. Add profile selection, creation, editing, duplication and explicit save. Display active ID, name and revision. Persist last selected machine and slicing IDs atomically in `profiles/active_profiles.json`. Keep the default profile explicitly selectable and protected from accidental overwrite. Missing or invalid selected profiles must produce a visible error, never a silent fallback. Preserve explicit CLI and environment override precedence; GUI-launched HEADLESS must receive the selected machine explicitly.
4. Import existing FIVEAXIS_GUI_SETTINGS_V1 JSON files without data loss. Treat fiveaxis-01.json and fiveaxis-02.json as separate settings presets referencing the same config-v1.2 machine; preserve all 29 values, including S0/S2, sequence step and geometry_collect. Do not silently change settings semantics. Keep old files readable and untouched. Separate machine references from slicing/UI settings without dropping fields.
5. Ensure MAIN, GUI-launched HEADLESS and generation entrypoints use the same validated selected machine snapshot. Preserve existing result contracts and add profile ID/revision metadata compatibly where needed. Never relabel old results or change fingerprint semantics. Keep standalone CLI headless Qt-free.

## Verification
- Test registry #41 closure, GUI action inventory and retained functionality.
- Test profile ID stability, unique names, revisions, import round trips, restart persistence, missing/corrupt files, atomic writes, default protection, explicit CLI/env precedence and MAIN/HEADLESS fingerprint parity.
- Run affected GUI and machine-profile/headless tests, render smoke tests and targeted generation compatibility tests using the existing harness. Run the full GUI suite; no full project regression unless shared backend changes warrant it. Fix active source before adjusting tests; do not weaken assertions.
- Preserve prior outputs and avoid destructive migrations. No hardware movement or manufacturing-readiness claims.

## Deliverables
Write `docs/reports/GUI-01.2_REPORT.md` with action inventory, before/after screenshots, actual profile paths and migration mapping, changed files, test commands/counts/results, unresolved issues and registry status. Save evidence under `headless_results/gui_01_2/`. Stop after the report. No commit, no next task.
