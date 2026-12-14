# GEOMETRY-REPAIR-03 — Automatic local contour repair

Claude Code, implement, test and document this task in the local 5DeFiny / FiveAxis Slicer repository. Complete sections 03.1–03.6 in order without waiting between them. The owner wants fewer grey layers on EiffelTower_fixed and other models while preserving intentional detail. Deliver working code and a Hungarian report. Keep physical status NOT_QUALIFIED.

## Starting point

- Read local project instructions, VERSION, DEVELOPMENT.md and available ADAPT-01 reports, especially 01.4–01.6. Record git status, branch, HEAD and available tags. Expected v2.0.12, evolve-03, ADAPT-01.6 functionality. Verify the active source. Do not assume adapt-01 was tagged. Preserve existing local edits, deleted files, untracked data and test approvals. No branch switch, stage, commit, tag or push.
- Work under versions/v2.0.12/source/core/slicing/ for the geometry logic. Trace section_service.py (correct_degenerate, correct_rejected, _rebuild, SectionService, section_key), contour_graph.py (oriented_cuts, _attempt, rebuild_section), section_corrections.py, reference_layer_sequence.py and section_worker.py. Confirm actual call sites before editing. Reuse existing robust predicates and validators. Maintain Python 3.9 compatibility.
- Use the existing environment. Save reproducible scripts, per-run inputs, measurements and logs under headless_results/geometry_repair_03/. Keep original meshes, production knowledge database, user profiles and prior evidence untouched.

## 03.1 — Establish the baseline and measure defects

Before changing behavior, capture the current results with identical meshes, transforms, modes and plane definitions for subsequent comparisons. Use the original GUI S2 robust EiffelTower_fixed runs, 0.20 mm step, azimuth 0°, target tilts 0° and 10°. Reuse saved planes where available. Record model hashes and actual plane positions. Do not compare by layer number alone.

Historical checks from slicer_runtime_0143.log, to verify locally:

| Target | Layers | Grey | AMBIGUOUS_MATERIAL | AMBIGUOUS_VERTEX |
|---|---:|---:|---:|---:|
| 0° | 604 | 35 | 35 | 0 |
| 10° | 596 | 58 | 54 | 4 |

85 of the 89 ambiguous material records included negative winding. This does not prove reversed triangles. The maximum logged ambiguous area per layer was about 0.000482 mm². The earlier overlap check reported a positive extent on only 25 of those layers. The largest was about 0.3013 mm. These metrics come from different stages. Do not infer width from area, interpret missing extent as zero, or tune code to these counts.

Recompute from the source mesh and full precision planar arrangement. For each connected disputed region, log layer, plane, local coordinates, contributing faces/components, winding values including negative, area, longest extent, local width estimate with method and uncertainty, proposed repair and decision reason. Use true in-plane distances in mm. Keep unavailable metrics explicit. Measure displacement separately in 03.3. Preserve baseline evidence even when a run differs.

## 03.2 — Resolve locally inconsistent triangle orientation

Build or reuse adjacency lazily per mesh. On two-face manifold edges, verify opposite traversal. Propagate consistent orientation deterministically and check contradictions. A consistent component still has two possible global signs. Require independent evidence for the material side, accounting for nested shells and cavities. Preserve valid inward cavity boundaries. Never flip a component solely because of a negative winding value or stored STL normal.

Use an in-memory orientation map to retry affected unresolved cuts. Revalidate against neighboring faces and original geometry. Skip open, non-manifold, contradictory or otherwise unproven cases. Do not rewrite the STL, globally flip shells or alter already accepted sections.

## 03.3 — Repair microscopic ambiguity

Add one shared, automatic fallback after existing ADAPT-01 corrections fail. Run it at most once per eligible section. Keep successful paths unchanged. Use arrangement cells and verified local material evidence to reconstruct only the disputed boundary. Reuse exact checks. Do not apply a blanket union, global smoothing, arbitrary fill rule, mesh-wide welding or a wider numerical epsilon.

Provisional limits for this new fallback only, both inclusive:

- Maximum local boundary displacement 0.05 mm.
- Cumulative disputed area AND cumulative changed area each at most 0.001 mm² per section. Count the union of affected regions without cancellation. Account for all changed cells, including any external changes. If original material is ambiguous, conservatively bound the change against all supported interpretations or reject.
- Length alone is no veto. Keep the existing ADAPT-01.1 extent guard intact. A 0.30 × 0.001 mm sliver can be considered only when its origin and repair are proven. These limits are unrelated to layer thickness, plane spacing or calibrated machine accuracy.

Compare matching original and repaired boundaries in both directions over full segments, including interiors. Use a defensible upper bound on symmetric Hausdorff distance or an equivalent conservative bound. Restrict matches to corresponding local features. Reject missing correspondence or inconclusive bounds. Do not rely on vertex distances alone. Document how disputed internal edges are distinguished from true boundaries.

## 03.4 — Protect functional geometry before accepting any repair

Use neighboring mesh connectivity, cross-sections on either side when useful, repetition and local continuity as evidence. Preserve ribs, grooves, thin walls, intentional slits, holes, point contacts, separate islands, distinct bodies and known material interfaces. Protect isolated details too. Never infer intent from small size alone. Do not close open gaps or merge overlapping solids. Leave unresolved vertices grey unless uniquely resolved and validated.

Require a unique supported interpretation, unchanged verified material outside the disputed region and preserved protected topology. Check connected components, holes, nesting and connectivity, including narrow passages. Re-run existing contour, arrangement, area and layer-pair validators. Reject on any failed or uncertain check and retain the prior result with a logged reason. Keep planned planes fixed. Preserve geometry that could later use a single extrusion. No toolpath, extrusion, support, kinematics, adaptive layering, multi-material implementation or G-code changes.

## 03.5 — Integrate and summarize

- Cover GUI layer sequences, single-plane worker, batch and strand consumers through their shared geometry path. Preserve legacy/robust distinctions. Version affected cache keys and correction records. Ensure cold, warm and worker results agree. Retain background processing, cancellation and stale-result protection.
- No new toggle, colors, overlay or dialog. Append one brief Hungarian completion summary using actual counts, e.g. “604 réteg · 47 kontúrjavítás · 2 ellenőrizetlen réteg”. The numbers are illustrative. Count distinct accepted local contour repairs across correction stages, deduplicated by plane and region. Separately log unique repaired layers, plane shifts, indirect neighbor recoveries and remaining unresolved layers. Never count retries, cache hits or failed attempts as additional repairs. If a legacy stage only identifies repaired sections, label that count separately. Keep detailed diagnostics out of the GUI.

## 03.6 — Verify and report

1. Add deterministic positive and negative fixtures. Include a reversed patch on a closed mesh, valid cavity, long microscopic artifact, negative and multiple winding, multiple defects over the cumulative budget, both limits just below/at/above, a segment-interior displacement case, an intentional slit of similar size, repeated ribs, single-line wall, thin bridge, point contact, separate overlapping bodies, open and non-manifold meshes, tilted planes and reordered triangles. Check expected geometry independently using known fixture shapes. Include idempotence, unchanged valid sections, cache invalidation, worker and summary counts.
2. Run affected pipeline and GUI tests with the repository runner. Register new tests according to project rules, leaving new approvals PENDING. Do not weaken existing assertions. Run targeted tests only.
3. Replay both Eiffel cases and all available earlier ADAPT-01 comparison models, including snakes, random-part, BE-body, sanding_stick, art_vase_3, albero_natale_1, chainmail, dna-small, guinlet_flat_bottom, Baby_Yoda, KaeporaGaebora and koule1. Compare both geometry modes where available. Verify GUI and headless geometry on identical planes. Compare baseline and new wall time, slowest plane and counts by reason. Check that accepted sections retain their geometry and planned planes. Explain any status changes in neighboring layers.
4. For every newly accepted Eiffel section record evidence and measured bounds. Independently check representative repaired regions against source mesh neighborhoods or analytic references, including the largest corrections. Label sampling limits. If real inputs are missing, search existing local project assets, finish synthetic tests and available runs, and list exact missing inputs. Never invent results or use rounded exports as full precision STL evidence.
5. Write docs/reports/GEOMETRY-REPAIR-03_REPORT.md in Hungarian for the owner and future developers. Include before/after by model and tilt, size distributions, repairs by type, protected features, residual causes, runtime, commands, test counts, changed files, limitations and evidence paths. State whether Eiffel improved and how many cases remain uncertain. Any lost functional detail, new invalid layer or changed accepted geometry is a regression to investigate and fix. If no safe improvement is demonstrated, report that explicitly. Do not relax thresholds to reach zero grey layers.

Finish with a short Hungarian summary and git status. Stop before any follow-up task.

