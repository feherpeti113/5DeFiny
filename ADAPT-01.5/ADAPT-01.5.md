# ADAPT-01.5 — Shared section geometry

Implement in the current FiveAxis v2.0.12 evolve-03 working tree. Inspect git status and local instructions first. Preserve uncommitted ADAPT work, local evidence and unrelated changes. Verify CONTOUR_GRAPH_REBUILD_V1 exists before editing. Record actual base and changed files.

## Implementation

- Trace the GUI reference sequence, batch_slice.py, fiveaxis_headless.py, single-plane preview and strand trials down to the actual section consumers. Report inapplicable paths. Keep imports independent of Qt and Matplotlib in the geometry core.
- Extract or reuse one deterministic section service with the existing GUI correction order, eligibility, tolerances (0.001 mm² cumulative and 0.1 mm extent), original input preservation and revalidation. Run each eligible fallback at most once per attempt. Keep both legacy and robust semantics. Never union distinct overlapping solids or invent missing material.
- Pass the prepared mesh, coordinate frame, planned plane, real layer bounds when available, sampling policy, tolerances and effective profile. Keep planned and sampled planes separate. No resampling without valid bounds. Preserve the requested exact plane in single-plane views.
- Return validated contours, nesting, material validity, actual plane and reason codes. Feed the corrected geometry to downstream island, path and strand creation. Unresolved regions must never become verified support or printable paths. Keep pair validation separate. Do not equate references at layer tops with midpoint sections. Compare only identical physical cuts and policies.
- Keep automatic operation, current colours and existing UI. No toggles, extra status colours or new GUI correction controls. Write correction details to internal logs. Version caches by effective geometry inputs, sampling, policy and algorithm. Verify cache-on/off equivalence. Do not repurpose sequence_id as a geometry digest.
- No changes to machine geometry, support rules, kinematics or scheduling. No virtual support, G-code, performance redesign or S3/S5 work. NOT_QUALIFIED.

## Acceptance

Replay the local STL files with robust S2_VARIABLE_TILT, model ramp, 0.20 mm, nominal 0.40 × 0.20 mm. Match exact profile, scale and mesh. Compare GUI baseline against the updated GUI and equivalent headless cuts. These are GUI references from slicer_runtime_0143.log.

| Export | Model | Target / azimuth | OK / unresolved | Valid pairs | Union / graph accepted |
|---|---|---|---|---|---|
| 140443 | definy test snakes | 30° / 85° (18) | 588 / 0 | 587 | 13 / 0 |
| 141237 | EiffelTower_fixed | 0° / 0° (1) | 569 / 35 | 603 | 7 / 5 |
| 144815 | EiffelTower_fixed | 10° / 0° (1) | 538 / 58 | 595 | 10 / 10 |

Additional log-only comparisons for snakes at azimuth 0° are 534 layers with L116 unresolved at target 0°, and 601 with none unresolved at 30°. Keep the Eiffel 10° measured minimum plane distance 0.099988 mm under review. Explain with full precision and existing tolerances. Do not round it into passing or interpret it as deposited thickness.

Run targeted tests for all three corrections, refusal, unchanged clean layers, missing bounds, holes, nested contours, duplicate application, cache invalidation and downstream consumption. Include small deterministic synthetic cases for each branch. Verify matching cuts across entry points using full precision, canonical contours and existing tolerances. Include pre/post times. Register new tests according to repository conventions, leave approvals pending. No full regression, commit or tag.

The supplied Python checker tests serialized GUI exports only. From the unpacked folder run python3 check_adapt015.py followed by the three fresh GUI ZIP paths. It compares exact exported contour order, planes, warnings, layer status and summary counts. A difference requires inspection and may be formatting or ordering. Do not regenerate the baseline or use it as proof of headless parity. Missing local inputs must be reported as unverified.

Write docs/reports/ADAPT-01.5_REPORT.md in Hungarian. Include entry point map, first differing layer and cause, test counts, skipped paths, timings, evidence and git status. Stop before ADAPT-01.6.
