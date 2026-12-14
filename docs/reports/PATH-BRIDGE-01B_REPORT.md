# PATH-BRIDGE-01B – Folytonos kontúr → 5D géppálya → extrudálás → növekvő munkadarab

Futás `pb01b-eff8fd4283f20d34` · gép `c69fab729cff2435e904` (`config-v1.2`, explicit) · alap: `v2.0.12` git tag (`1ee1451c02`) · 20261126T104407Z

| Kapu | Eredmény | Bizonyíték |
|---|---|---|
| GATE-0 – forrás- és geometriai alapállapot | **PASS** | BASELINE.json |
| GATE-I – teljes kontúrbejárás, kinematikai folytonosság | **PASS** | CONTINUITY.json |
| GATE-II – technológiai paraméterek, E(s) | **PASS** | EXTRUSION.json, DEPOSITION.json, DEPOSITION_PATH_IR.json |
| GATE-III – növekvő munkadarab, időrendi ütközés | **PASS** | WORKPIECE_COLLISION.json |
| GATE-IV – API, regresszió, benchmark, verify | **PASS** | REGRESSION.json, BENCHMARK.json, VERIFY.json |

Minősítés végig: fizikai **NOT_QUALIFIED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, anyaglerakás becslés (**ESTIMATED**, nem kalibrált). Nincs `PRINTABLE` / `SAFE` / `READY_FOR_GCODE` jelzés. G-code nem készült, gép nem mozdult, Git-commit nem készült, EVOLVE-03 nem indult. Az FA-08 és a hiányzó gépalkatrész-geometria nyitott.

## 1. Összefoglaló

- **Anyagmennyiség egysége:** térfogat **mm³**, E = **filamenthossz mm-ben** (dE = dV / (π·(d_f/2)²)). Az anyagpálya hossza a lemez keretében mért szálközépvonal, nem az öt tengely koordinátatávolsága. Tesztkeret (10×10 mm doboz, 1. réteg az asztallapon): kerület 40.000 mm → V = 3.360000 mm³, E = 1.396926 mm (független újraszámolással azonos).
- **Folytonos munkadarab-ellenőrzés bizonyossága:** ütközés bizonyított, ha a fúvókacsúcs pontja egy korábbi szál belsejében van (alakfüggetlen), vagy egy modellezett fejtest belseje metszi (közelítő doboz). Mentesség csak akkor tanúsított a teljes intervallumra, ha az asztal végig csak eltolódik (rögzített vagy közös Z1–Z3 változás) és a söpört befoglaló dobozok diszjunktak – a MODELL testeire. Minden más eset `WORKPIECE_COLLISION_UNRESOLVED`; mintavételből nincs tanúsítás.
- **Kulcslelet:** a profil fúvókateste (régi `CollisionWorld` 2×2×4 mm doboz, APPROXIMATE) a csúcsra középre igazított, 2 mm-rel a csúcs alá nyúlik. Ezzel minden szomszédos szál „ütközés” lett volna. A munkadarab-ellenőrzés a dobozt a csúcs síkjában vágja (`NOZZLE_ABOVE_TIP_CLIP_V1`); a profil, a regiszter és a 02.7.6B változatlan.
- **Ami nyitott:** a második és további rétegek szál-a-szálon támasztása nincs modellezve (→ `DEPOSITION_UNRESOLVED`), S1/S2 irányfüggő támasztás nincs igazolva, billenő asztalmozgás munkadarab-mentessége nem tanúsított, valós fúvókaalak nincs.

## 2. Kiindulás: a félbehagyott Codex-munka felülvizsgálata

A munkafában a VSCode Codex-bővítmény 09:53–10:07 között félbehagyott PATH-BRIDGE-01B kísérlete volt (`headless_results/path_bridge_01b/c69fab729cff2435e904/pb01b-312210b97d967d06`: GATE-0 és GATE-I saját „PASS”). Felhasználói döntés szerint felülvizsgáltam és folytattam; az eredeti fájlok hash-ei a `BASELINE.json` `prior_attempt` mezőjében vannak, a Codex-futáskönyvtár érintetlen és nem bizonyíték.

| Megállapítás | Kezelés |
|---|---|
| A GATE-0 baseline-hoz nem volt script (nem reprodukálható) | új, újrafuttatható `gate0` parancs, új futáskönyvtár |
| A tesztek egyik tesztcsoportban sem futottak; a `test_deposition_path.py` relatív importja a felfedezést eltörte | abszolút import + `tests/test_path_bridge_01b.py` betöltő a pipeline-csoportban |
| A fúvókadoboz a csúcs alá nyúlik → a 2. élnél „bizonyított ütközés”, a kontúr 40 mm-éből csak 1 él kapott E-t | csúcs feletti vágás, alakfüggetlen csúcspont-bizonyíték |
| Pozitív teszteset egy kitalált 10 mm-es „virtuális talapzaton” | a modellezett asztallap mint támasz (`build_plate_support`) |
| Mentesség csak rögzített asztalnál | közös Z-eltolásra (tiszta transzláció) kiterjesztve, bizonyítással |
| A végső terv hat állapottengelye nem volt külön | `status_summary()`: KINEMATICS, CONTOUR_FOLLOW, EXTRUSION, DEPOSITION, WORKPIECE_COLLISION, PHYSICAL |

Változatlanul átvett, jónak talált részek: Curve5D / kontúrbejárás (varrat, irány, degenerált élek), FIXED_BED_POSE_AFFINE hibakorlát, ProcessParams / FlatSupport / téglalap-szálmodell, időrendi kiértékelés, PathIR-azonosság és -hash.

## 3. GATE-0 – forrás- és geometriai alapállapot

- OK – active_imports_from_v2_0_12
- OK – actuator_limits_from_profile
- OK – api_6b
- OK – beam_spans_x_travels_y_offset_minus10
- OK – engine_sha256_equals_6b_record
- OK – evolve_02b_and_6b_modules_identical_in_v2_0_12
- OK – evolve_02b_closed_pass
- OK – evolve_02b_pathir_recheck
- OK – explicit_profile_config_v1_2
- OK – fa08_still_open
- OK – geometry_baseline_6b
- OK – head_is_tag
- OK – instructions_complete
- OK – machine_fingerprint
- OK – profile_sha256
- OK – reference_stl_present
- OK – tag_exists
- OK – tracked_worktree_clean
- OK – world_z_down_explicit_transform

Profil: `config-v1.2` (a csendes alapérték `legacy` lenne – nem fogadva el); aktuátor [7.0, 300.0] mm a profilból; híd X-ben ível át, Y-ban mozog, head_y = beam_y − 10; világ +Z le (explicit `model_to_world`). Az audit-mappa (`audit_path_bridge_01/`) nincs a repóban; kiinduló audit a 02B jelentés. Minden újrahasznált modul bájtra azonos a lezárt v2.0.11 referenciával.

## 4. GATE-I – teljes kontúrbejárás és kinematikai folytonosság

Tesztmodell: 10×10×2 mm doboz, S0, 0,2 mm rétegköz, az asztallapon (GUI-elhelyezés); 9 réteg/kontúr, 72 kontúrszegmens + 8 E=0 utazás, mind 02.7.6B `NO_DETECTED_VIOLATION` + 4 tanúsítvány. Követési hibakorlát (FIXED_BED_POSE_AFFINE_BOUND_V1): pozíció ≤ 3.06e-12 mm, orientáció ≤ 8.14e-13°.

- OK – box_s0_plan_resolved_all_layers
- OK – every_contour_closed_and_fully_covered
- OK – every_emitted_segment_6b_certified
- OK – follow_bound_within_limits
- OK – hidden_interior_clearance_rejected
- OK – holes_traversed_cw
- OK – interior_sanity_within_bound
- OK – multi_contour_e0_travels
- OK – reproducible_twice
- OK – s1_unreachable_stops
- OK – s2_crossing_rejected
- OK – travels_are_e0
- OK – vis03_02b_windows_resolved

Bizonyítás: egy kontúron belül a Z1–Z3 állandó (a rétegsík merőleges a szerszámtengelyre), így a fúvókacsúcs a lemez keretében affin u-ban; a tervezett és a tényleges csúcs különbsége affin, normája az él két végén veszi fel a maximumát (+ kerekítési margó). A mintavételes FK-ellenőrzés csak józansági próba, nem bizonyítás. Mintavételes józansági próba: 360 belső állapot, legrosszabb hiba / korlát = 0.004.

| VIS-03 eset (02B ablak) | Állapot | Szegmens | Max. pozíciókorlát (mm) | Hiba |
|---|---|---|---|---|
| cube_S0 | GEOMETRY_RESOLVED | 32 | 3.27e-12 | – |
| cube_S1_unreachable | UNRESOLVED | 0 | – | CONTOUR_UNREACHABLE |
| hollow_S0 | GEOMETRY_RESOLVED | 64 | 3.27e-12 | – |
| multi_S0 | GEOMETRY_RESOLVED | 58 | 3.42e-12 | – |
| sphere_S0 | GEOMETRY_RESOLVED | 256 | 3.4e-12 | – |
| sphere_S2 | GEOMETRY_RESOLVED | 286 | 3.88e-12 | – |
| sphere_S2_CROSSING | UNRESOLVED | 0 | – | LAYER_REJECTED_GEOMETRY |

## 5. GATE-II – technológiai paraméterek és E(s)

Teszt-technológiai értékek (explicit, nem a nyomtató gyári adatai): fúvóka 0,4 mm (profil), szálszélesség 0,42 mm, rétegmagasság 0,2 mm, filament 1,75 mm, csúcshézag 0,05 mm. A profilban nincs filamentátmérő; hiánya `BLOCKED_PROCESS_PARAMETERS`.

- OK – closing_edge_once_and_e_monotone
- OK – duplicate_vertices_not_doubled
- OK – filament_equals_V_over_area
- OK – full_first_layer_committed
- OK – missing_filament_blocked
- OK – missing_support_unresolved
- OK – no_printable_label
- OK – second_layer_support_unresolved
- OK – tilted_layer_directional_support_unproven
- OK – vis03_2mm_geometry_not_printable
- OK – volume_equals_w_h_L
- OK – wrong_height_rejected
- OK – zero_length_zero_e

A régi VIS-03 2 mm-es gömbsorozat csak geometriai bemenet: sphere_S0: DEPOSITION_UNRESOLVED (HEIGHT_OUTSIDE_PROCESS_WINDOW); sphere_S2: DEPOSITION_UNRESOLVED (DIRECTIONAL_SUPPORT_UNPROVEN).

## 6. GATE-III – növekvő munkadarab, időrendi ellenőrzés

- OK – chronology_prior_only
- OK – controlled_unresolved_cases
- OK – e0_travel_sees_prior_material
- OK – integrated_two_islands_complete
- OK – model_head_collision
- OK – no_false_safety_for_missing_geometry
- OK – proven_collision_shape_independent
- OK – resource_limit_controlled

- Bizonyított ütközés: `NOZZLE_TIP_INSIDE_PRIOR_BEAD` (a csúcs 0,1 mm-rel a korábbi szál teteje alatt halad át; ugyanez a lerakás előtt `NO_PRIOR_MATERIAL`).
- Modellbeli fejütközés: `head_cover` (befoglaló, APPROXIMATE doboz).
- Kontrolláltan nem igazolt: billenő asztal → `CONTINUOUS_SEPARATION_UNPROVEN`; csúcs a szál tetején (érintés) → `WORKPIECE_COLLISION_UNRESOLVED`.
- Tanúsított modellmentesség: 0,05 mm-rel a szál felett → `STATIONARY_PLATE_SWEEP_DISJOINT`; közös Z-eltolás → `TRANSLATING_PLATE_SWEEP_DISJOINT`.
- Integrált két sziget: 16 EXTRUDE, a szigetek közti E=0 utazás a korábbi anyagot látja és ['STATIONARY_PLATE_SWEEP_DISJOINT']; térindex: 16 szál, 48 vödör; kiértékelés csúcs-heap 0.13 MB.

## 7. GATE-IV – API, regresszió, benchmark, verify

```text
build_deposition_path: build_deposition_path(sequence, placement, process_params, engine, *, mesh_data, stl_path=None, layer_indices=None, reference_pathir=None, limits=ContinuityLimits()) -> DepositionPlan
build_plate_support: build_plate_support(engine) -> FlatSupport
evaluate_deposition_path: evaluate_deposition_path(plan, GeometryContext(engine, supports=((layer_id, FlatSupport), ...))) -> DepositionEvaluation
record: DepositionEvaluation.to_json() (PATH_BRIDGE_01B_V1, content_sha256); validate_deposition_record(record, expected_identity)
```

- OK – api_and_record_refusals
- OK – benchmark_recorded
- OK – evolve_02b_e0_unchanged
- OK – full_regression_five_suites
- OK – targeted_02_7_6b_categories
- OK – targeted_vis03
- OK – verify

- VIS-03: 20 sorozat, eltérés 0; TASK-02.7.6B: {'JOINT actuator (all cases)': 0, 'JOINT clearance (sliver)': 10, 'POSE actuator (pockets)': 13, 'POSE clearance (sliver)': 13, 'requalified_331 NDV': 331, 'ties CLEARANCE (both rules)': 146} = rekord (547 kiértékelés).
- EVOLVE-02B E=0 próba (multi_S0|20261126|20): újrafuttatva, best_plan / elite_index bájtra azonos: {'best_plan.json': True, 'elite_index.json': True}.
- Teljes projektregresszió: gui 82 tests in 75.445s; learning 109 tests in 45.794s; machine 325 tests in 560.827s; pipeline 157 tests in 85.351s; render 6 tests in 0.117s – mind COMPLETED: True.

| Kontúr | Ismétlés | p95 (s) | Medián (s) | Csúcs-RSS (MB) | Teljes időrend | Ismétlések bájtra azonosak |
|---|---|---|---|---|---|---|
| 1 | 3/3 | 1.119 | 0.934 | 50.387 | True | True |
| 4 | 3/3 | 2.252 | 1.997 | 48.953 | True | True |
| 100 | 3/3 | 37.544 | 37.248 | 69.141 | True | True |

Soros = párhuzamos (1 és 4 kontúr): [True, True]. Archivált bájt / futás: 1: 24397, 4: 85718, 100: 2048012.

VERIFY: **PASS** – head_still_tag OK, klipper_files OK, no_gcode_written OK, profile_json OK, reference_results_sha256 OK, reused_algorithms OK, tracked_changes OK, v2_0_11_tree_sha256 OK.

## 8. Forrásváltozások

Követett (gitben lévő) fájl nem változott; a profil, a kinematika, a Klipper-fájlok, a v2.0.11 archívum és a lezárt eredmények hash-e azonos (VERIFY). Új fájlok:

- `scripts/path_bridge_01b.py` (`3cba5a88f47c932d`)
- `scripts/path_bridge_01b_benchmark.py` (`02ce5088f722ce0b`)
- `scripts/path_bridge_01b_workpiece_cases.py` (`c153edecb96bcc39`)
- `tests/test_path_bridge_01b.py` (`d4cb5b419ad1431b`)
- `versions/v2.0.12/source/core/slicing/deposition_geometry.py` (`f819272a243bb400`)
- `versions/v2.0.12/source/core/slicing/deposition_path.py` (`8ec5ac68a402e968`)
- `versions/v2.0.12/source/core/slicing/deposition_process.py` (`1b3a16e404143d53`)
- `versions/v2.0.12/source/core/slicing/test_deposition_geometry.py` (`4e746ae5e0b7db54`)
- `versions/v2.0.12/source/core/slicing/test_deposition_path.py` (`eb998760413a4988`)
- `versions/v2.0.12/source/core/slicing/test_deposition_process.py` (`0bb72886515fc50b`)

## 9. Nyitott pontok a következő feladathoz

- szál-a-szálon (2+ réteg) támasztási és átfedési modell → enélkül csak az első réteg kap ESTIMATED lerakást
- S1/S2 irányfüggő támasztás és helyi rétegtávolság-modell
- billenő asztalmozgások folytonos munkadarab-ellenőrzése (jelenleg UNRESOLVED)
- valós fúvóka-, fűtőblokk- és fejgeometria (CAD), mért hézagok
- filamentátmérő és volumetrikus kalibráció a profilba (jelenleg csak tesztparaméter)
- FA-08 fizikai referenciakeret, 7 hiányzó gépalkatrész, vezérlői szinkron
- az EVOLVE-03 erre a verziózott DepositionPathIR-re építhet – nem indult el

