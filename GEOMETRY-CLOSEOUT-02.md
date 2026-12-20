# GEOMETRY-CLOSEOUT-02 — Final pre-regression fixes

## Scope
- Fix the reported Qt STL-loading deadlock. Establish correct worker/thread ownership, queued completion, deferred destruction in the owning thread, and bounded cancellation/shutdown. Do not blindly move QObject deletion across threads. Reproduce the reported issue where possible; run repeated load/cancel/close tests with watchdogs.
- Separate expected input/geometry rejection from unexpected programming, I/O and storage errors. Use explicit typed errors or verified diagnostic codes. Never classify an arbitrary ValueError as geometric knowledge. Preserve prior evidence and add regression tests for error classification.
- Remove any remaining mandatory test dependency on the mutable stl/ library (including the sphere GUI test); use the existing hash-pinned fixtures. Do not move user STL files or rewrite historical evidence.
- Review registry entries 16–26 against SHA-256 3a3a06de09def96e9563b9e2f7c3907336ddee0ac6108af52c0290863098dda9 and record approval only if explicitly supplied by the owner. Preserve existing approval history. Report any new registry changes separately.
- Prepare the exact REGRESSION-05 command and expected unique test counts based on the final registry.

## Validation
Run targeted tests for affected workflows, repeated GUI lifecycle tests and registry discovery. Report the actual test outcomes, timeouts, source hashes and remaining blockers. Preserve current geometry and machine policies, existing user UI changes and both knowledge stores. No full regression, stage, commit, tag or G-code in this task. Report in Hungarian and stop.
