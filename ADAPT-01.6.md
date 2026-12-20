# ADAPT-01.6 — Responsive preview, measured speedups and full strand trials

Work in the local FiveAxis v2.0.12 evolve-03 checkout on macOS. Run A, B and C in order, recording separate results. Read repository instructions and docs/reports/ADAPT-01.5_REPORT.md. Inspect HEAD and dirty files. Preserve the uncommitted ADAPT work, existing evidence and unrelated changes. Use the actual 01.5 working tree as baseline, including SectionService and all three automatic corrections. Never reset to an older tag.

## A — Keep the single-plane GUI responsive

1. Reproduce the slowest unresolved EiffelTower_fixed 0° plane using headless_results/adapt_01_5/ and the actual GUI request path. Capture a clean plane and a cache hit too. The reported worst case was 52.3 s, median 2.5 s across 35 unresolved planes. Record wall time separately from UI responsiveness.
2. Remove expensive cache misses from the GUI thread. Reuse existing Qt worker infrastructure when suitable. Keep all widget, Matplotlib and rendering operations on the GUI thread. Pass immutable request data and a stable mesh snapshot. Avoid copying the full mesh on each drag. If CPU contention still stalls the UI, evaluate a reusable macOS spawn worker and measure transfer cost.
3. Bound queued work. Coalesce successive inputs to the latest pending request. Cancel obsolete work cooperatively where practical. Invalidate stale results and errors immediately, including after a cache hit, model replacement, profile change, mode change or view close. Check both request generation and full geometry key before publishing. Avoid blocking waits on the GUI thread. Preserve the 64-entry cache semantics and keep writes synchronized.
4. Never label or export old geometry as the new plane. While pending, use the existing status area and prevent stale export. Preserve exact-plane semantics and NO_LAYER_BOUNDS. No new toggles, diagnostic colours or changes to the headless synchronous contract.
5. Exercise rapid A-B-A changes, cached hit during a slow request, stale error, worker failure and retry, mesh/profile change, export during pending work and close during calculation. Prove latest-result correctness with deterministic delayed jobs. Check cleanup and absence of post-close UI updates.
6. Measure a 50 ms Qt heartbeat during a real slow cache miss, with repeated selection, zoom and rotation. Report p95 and maximum event gaps, time until latest result, peak memory and worker count. Proposed responsiveness targets are p95 below 150 ms and maximum below 500 ms during computation. Report misses honestly and distinguish rendering from compute. Verify cold and warm geometry against the synchronous service.

## B — Reduce computation without changing geometry

Profile the current slow section path before optimization. Separate intersection, normalization, exact arrangement, correction, cache and drawing costs. Optimize the dominant repeated work first. Reuse equivalent intermediate results with bounded memory. Never cache cancellations or exceptions as geometric refusal. Preserve exact cache identity and avoid using sequence_id alone.

Benchmark clean and unresolved Eiffel cuts plus snakes. Include guinlet_flat_bottom if available. Compare matched cold runs with fresh caches, warm hits separately and at least three repeats of representative individual cuts. Record median, worst, memory and machine load. Retain optimizations only with measured benefit and unchanged geometry. Do not trade precision for speed or skip a potentially valid correction.

## C — Exercise real consumers end to end

Run slice_trial_01_toolpaths.py, slice_trial_02_beads.py and strand_02_trial.py on the actual snakes and random-part STLs where supported. Inspect each CLI and use existing local profiles and fixed seeds. Run the entire supported path through its final artifact. A shared-function call alone does not count. Record commands, input identities, output paths, elapsed time, layer and strand counts, local rejects, blocked descendants, scheduled strands and unresolved sections. Explain any missing artifact. Compare STRAND-02 against the historical 1943/12353 snakes result only when inputs match. Distinguish changed strand populations from newly schedulable strands.

Replay the five robust S2 reference cases at 0.20 mm from 01.5. Use the same profile, model placement and sampling. Counts below are GUI reference planes.

| Model | Target / azimuth | Total | Unresolved |
|---|---|---:|---:|
| snakes | 0° / 0° | 534 | 1 |
| snakes | 30° / 0° | 601 | 0 |
| snakes | 30° / 85° | 588 | 0 |
| EiffelTower_fixed | 0° / 0° | 604 | 35 |
| EiffelTower_fixed | 10° / 0° | 596 | 58 |

Compare all 2923 plane statuses, actual plane geometry, contours, holes, areas and correction decisions with 01.5, excluding timing. Reuse the existing export checker where available. Track the six known cross-path spike differences separately. No new discrepancies. Do not equate 534 GUI planes with 535 bounded strand layers. Check the robust 535/535 section baseline and report legacy 506/535 separately.

## Scope and closeout

Preserve the S2 ramp, 0.0999876828 mm measured normal gap, correction limits of 0.001 mm² and 0.1 mm, topology safeguards, unresolved overlaps, support rules, kinematics and NOT_QUALIFIED. No virtual support, G-code, S3/S5 implementation or new diagnostic view.

Run focused dependency-based tests after each stage. Register new tests according to project practice. Leave owner approvals pending. Preserve baseline evidence and store new evidence under headless_results/adapt_01_6/. Write docs/reports/ADAPT-01.6_REPORT.md in Hungarian with separate A/B/C verdicts, before/after metrics, failures, remaining risks and git status. Report unrun cases as unverified. Stop before ADAPT-01-CLOSE. No commit, tag or push.
