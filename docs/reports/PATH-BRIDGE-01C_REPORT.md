# PATH-BRIDGE-01C – Valódi STL-ek numerikus rétegmagasság-egyezőségének javítása

Futás `pb01c-1fb7b3d37964bdd6` · gép `c69fab729cff2435e904` (`config-v1.2`, explicit) · ág `evolve-03` · HEAD `fa517ef662` · 20261126T130831Z

**Eredmény: PASS**

Minősítés változatlan: fizikai **NOT_QUALIFIED / NOT_VALIDATED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, FA-08 és a hiányzó gépalkatrészek nyitva. Nincs `SAFE`, `PRINTABLE`, `GCODE_READY` jelzés, G-code, gépmozgás, Git-commit; az EVOLVE-03 és a PATH-POST-01 nem indult.

## 1. Összefoglaló

- **Hibahely:** `versions/v2.0.12/source/core/slicing/deposition_path.py`, `evaluate_deposition_path`, 629. sor (javítás előtt): `if estimate.planned_height_mm[0] != estimate.planned_height_mm[1]:` → `VARIABLE_HEIGHT_BEAD_UNRESOLVED`.
- **Kiváltó ok CONFIRMED:** a 9 STL-ből 8 első elakadása ez a sor volt, mindegyiknél a folyamatmodell az adott szálat már elfogadta (ESTIMATED), és a végmagasság-eltérés ≤ 1e-9 mm.
- **Új szabály `HEIGHT_NUMERIC_EQ_V1`:** `same_nominal_bead_height(h0_mm, h1_mm, NominalLevelContext) -> HeightComparison`; abszolút küszöb 1e-09 mm (rtol = 0, a határ inkluzív).
- **Csak numerikus elutasítás:** 8 → 0 (9 STL). Teljesen modellellenőrzött (MODEL_CHECKED): 1 → 9.
- **Következő valódi blokkolók:** nincs.
- Teljes regresszió: gui 82 OK, learning 109 OK, machine 325 OK, pipeline 157 OK, render 6 OK; VERIFY PASS.

## 2. Hibareprodukció (javítás előtt, változatlan 01B forrással)

| STL | Réteg | Szál (csúcs → csúcs, művelet #) | h0 (mm) | h1 (mm) | Eltérés (mm) | Kód |
|---|---|---|---|---|---|---|
| `modellsphere.stl` | S0_PLANAR_XY #0 | 0 → 31 (#1) | `0.19999999999999996` | `0.2` | 5.55e-17 | `VARIABLE_HEIGHT_BEAD_UNRESOLVED` |
| `automatic_follow_cube.stl` | S0_PLANAR_XY #0 | 6 → 5 (#3) | `0.19999999999999996` | `0.2` | 5.55e-17 | `VARIABLE_HEIGHT_BEAD_UNRESOLVED` |

Az összes numerikus elutasítás a javítás előtt:

- `definy test snakes.stl`: 0.1999999999999993 / 0.2 → 7.22e-16 mm (folyamatbecslés: ESTIMATED)
- `definy test.stl`: 0.2 / 0.20000000000000284 → 2.83e-15 mm (folyamatbecslés: ESTIMATED)
- `demo_two_towers.stl`: 0.2 / 0.20000000000000284 → 2.83e-15 mm (folyamatbecslés: ESTIMATED)
- `modell.stl`: 0.1999999999999993 / 0.2 → 7.22e-16 mm (folyamatbecslés: ESTIMATED)
- `modellsphere.stl`: 0.19999999999999996 / 0.2 → 5.55e-17 mm (folyamatbecslés: ESTIMATED)
- `test.stl`: 0.1999999999999993 / 0.2 → 7.22e-16 mm (folyamatbecslés: ESTIMATED)
- `automatic_follow_cube.stl`: 0.19999999999999996 / 0.2 → 5.55e-17 mm (folyamatbecslés: ESTIMATED)
- `proba_20x20x5.stl`: 0.2 / 0.20000000000000018 → 1.67e-16 mm (folyamatbecslés: ESTIMATED)

## 3. Az új szabály és indoklása

- Kontextus (`NominalLevelContext`) külön igazolja az azonos névleges szintet: ugyanaz a réteg mindkét végen; sík, vízszintes réteg (n = (0, 0, 1) pontosan); elfogadott (ESTIMATED) folyamatbecslés ugyanarra a szálra; azonos folyamatmodell-verzió. A numerikus közelség önmagában semmit nem bizonyít (`NOMINAL_LEVEL_UNPROVEN`).
- Sorrend: véges, pozitív bemenet (különben `HEIGHT_INPUT_INVALID`) → kontextus → |h1 − h0| = 0: `EQUAL_EXACT`; ≤ küszöb: `EQUAL_WITHIN_NUMERIC_TOLERANCE`; nagyobb: `HEIGHT_DIFFERENT` (nincs clamp, nincs interpoláció; az elutasítási kód marad `VARIABLE_HEIGHT_BEAD_UNRESOLVED`).
- Miért 1e-9 mm: a deposition_process.NUMERIC_MARGIN_MM konstans; ugyanaz a folyamatmodell ezzel utasítja el a |(b−a)·n| síkon kívüli komponenst. Sík (n=(0,0,1)) rétegnél ez pontosan a két végmagasság különbsége, tehát minden ESTIMATED szál végmagasság-eltérése már eddig is ≤ 1e-9 mm volt.
- Három külön fogalom: **geometric_margins**: deposition_process NUMERIC_MARGIN_MM síkpróba (1e-9 mm) és deposition_geometry _MARGIN_MM (1e-7 mm) – változatlan; **numeric_comparison_threshold**: 1e-09 mm abszolút (rtol = 0) – csak ezt vezeti be a javítás; **technological_tolerance**: ProcessParams.layer_height_tolerance_mm (0,01 mm) folyamatablak – változatlan.
- Geometria és E(s): a kontúrpontok, az 5D szegmensek, a tervezett magasságok és a térfogat (w · átlagmagasság · L) változatlan; a szál modellezett prizmája a két végmagasság maximumával készül (lefedi mindkét véget). Ahol a szabály nem pontos egyezéssel döntött, a művelet `height_comparison` bizonyítékot kap.
- Verzió: a terv azonosítójában `height_equality_rule` (verzió, küszöb, rtol, határ, kanonikus magasság); más szabállyal készült terv kiértékelését a motor visszautasítja, a 01B rekordok azonosítója eltér, így azokat nem fogadja el.

## 4. Új tesztek

`core/slicing/test_deposition_path.py` → `HeightNumericEqualityTests` (kilépési kód 0):

- test_exact_equality_keeps_previous_behaviour: ok
- test_float32_stl_roundtrip_of_the_box_passes: ok
- test_invalid_inputs_and_contexts_are_never_equal: ok
- test_large_height_scale_and_non_flat_layers: ok
- test_plan_under_another_height_rule_is_refused: ok
- test_real_deviation_and_different_layers_stay_rejected: ok
- test_roundoff_differences_pass_the_full_path: ok
- test_tolerance_boundary_is_inclusive_and_symmetric: ok

Predikátum-esettábla (`NEGATIVE_TESTS.json`), 22/22 egyezik a várt állapottal:

| Eset | h0 | h1 | Várt | Tényleges | Kód |
|---|---|---|---|---|---|
| equal | `0.2` | `0.2` | EQUAL_EXACT | EQUAL_EXACT | – |
| one_ulp_2.8e-17 | `0.2` | `0.20000000000000004` | EQUAL_WITHIN_NUMERIC_TOLERANCE | EQUAL_WITHIN_NUMERIC_TOLERANCE | – |
| 3e-15 | `0.2` | `0.200000000000003` | EQUAL_WITHIN_NUMERIC_TOLERANCE | EQUAL_WITHIN_NUMERIC_TOLERANCE | – |
| 1e-12 | `0.2` | `0.20000000000100002` | EQUAL_WITHIN_NUMERIC_TOLERANCE | EQUAL_WITHIN_NUMERIC_TOLERANCE | – |
| boundary_below_plus | `0.2` | `0.200000001` | EQUAL_WITHIN_NUMERIC_TOLERANCE | EQUAL_WITHIN_NUMERIC_TOLERANCE | – |
| boundary_below_minus | `0.200000001` | `0.2` | EQUAL_WITHIN_NUMERIC_TOLERANCE | EQUAL_WITHIN_NUMERIC_TOLERANCE | – |
| boundary_above_plus | `0.2` | `0.20000000100000004` | HEIGHT_DIFFERENT | HEIGHT_DIFFERENT | ABOVE_NUMERIC_TOLERANCE |
| boundary_above_minus | `0.20000000100000004` | `0.2` | HEIGHT_DIFFERENT | HEIGHT_DIFFERENT | ABOVE_NUMERIC_TOLERANCE |
| 2e-9 | `0.2` | `0.200000002` | HEIGHT_DIFFERENT | HEIGHT_DIFFERENT | ABOVE_NUMERIC_TOLERANCE |
| real_0.01 | `0.2` | `0.21000000000000002` | HEIGHT_DIFFERENT | HEIGHT_DIFFERENT | ABOVE_NUMERIC_TOLERANCE |
| ramp_0.15_0.20 | `0.15` | `0.2` | HEIGHT_DIFFERENT | HEIGHT_DIFFERENT | ABOVE_NUMERIC_TOLERANCE |
| nan | `nan` | `0.2` | HEIGHT_INPUT_INVALID | HEIGHT_INPUT_INVALID | NON_FINITE_HEIGHT |
| +inf | `0.2` | `inf` | HEIGHT_INPUT_INVALID | HEIGHT_INPUT_INVALID | NON_FINITE_HEIGHT |
| -inf | `-inf` | `0.2` | HEIGHT_INPUT_INVALID | HEIGHT_INPUT_INVALID | NON_FINITE_HEIGHT |
| negative | `-0.2` | `-0.2` | HEIGHT_INPUT_INVALID | HEIGHT_INPUT_INVALID | NON_POSITIVE_HEIGHT |
| zero | `0.0` | `0.0` | HEIGHT_INPUT_INVALID | HEIGHT_INPUT_INVALID | NON_POSITIVE_HEIGHT |
| none | `None` | `0.2` | HEIGHT_INPUT_INVALID | HEIGHT_INPUT_INVALID | NON_FINITE_HEIGHT |
| different_layers | `0.2` | `0.2` | NOMINAL_LEVEL_UNPROVEN | NOMINAL_LEVEL_UNPROVEN | NOT_ONE_LAYER |
| tilted_layer_S1_S2 | `0.2` | `0.2` | NOMINAL_LEVEL_UNPROVEN | NOMINAL_LEVEL_UNPROVEN | NOT_A_FLAT_LAYER |
| process_not_estimated | `0.2` | `0.2` | NOMINAL_LEVEL_UNPROVEN | NOMINAL_LEVEL_UNPROVEN | NO_ACCEPTED_PROCESS_ESTIMATE |
| process_version_mismatch | `0.2` | `0.2` | NOMINAL_LEVEL_UNPROVEN | NOMINAL_LEVEL_UNPROVEN | PROCESS_VERSION_MISMATCH |
| no_context | `0.2` | `0.2` | NOMINAL_LEVEL_UNPROVEN | NOMINAL_LEVEL_UNPROVEN | MISSING_CONTEXT |

Megjegyzés: 4e-17 mm 0,2 mm-es magasságon nem ábrázolható double-ben (ulp = 2,8e-17), ezért a legkisebb eset egy ulp; nagy (250 mm) támaszmagasságon az ulp 2,8e-14 mm – ezt a skálatesz fedi.

## 5. Kilenc valódi STL – előtte / utána

Módszer: S0_PLANAR_XY, step 0.2 mm, 0. réteg a modellezett asztallapon, PATH-BRIDGE tesztparaméterek, explicit config-v1.2 (azonos az EVOLVE-03 GATE-0 próbával).

| STL | SHA-256 | Előtte | Utána | Utána: hiba / ok | Műveletek (utána) | V (mm³) | Max. elfogadott eltérés (mm) |
|---|---|---|---|---|---|---|---|
| `definy test snakes.stl` | `a0262842bfe8` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 120, START 1, STOP 1 | 9.1800 | 7.216449660063518e-16 |
| `definy test.stl` | `076727f79056` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 35, START 1, STOP 1 | 18.5848 | 3.552713678800501e-15 |
| `demo_torus.stl` | `de01ad2f426b` | MODEL_CHECKED | **MODEL_CHECKED** | – | EXTRUDE 128, START 1, STOP 1, TRAVEL 1 | 42.1552 | 0.0 |
| `demo_two_towers.stl` | `cae4058a63fd` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 16, START 1, STOP 1, TRAVEL 1 | 13.4400 | 2.831068712794149e-15 |
| `modell.stl` | `d2dedfa3ee06` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 20, START 1, STOP 1 | 4.9653 | 7.216449660063518e-16 |
| `modellsphere.stl` | `55f5407fe5db` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 32, START 1, STOP 1 | 1.0700 | 5.551115123125783e-17 |
| `test.stl` | `d2dedfa3ee06` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 20, START 1, STOP 1 | 4.9653 | 7.216449660063518e-16 |
| `automatic_follow_cube.stl` | `a8b07274a4cf` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 8, START 1, STOP 1 | 3.3600 | 5.551115123125783e-17 |
| `proba_20x20x5.stl` | `010c725cf996` | NUMERIC_HEIGHT_REJECTED | **MODEL_CHECKED** | – | EXTRUDE 8, START 1, STOP 1 | 6.7200 | 1.6653345369377348e-16 |

Minden sor: `LOADED` és `MAPPED` igaz, `DEPOSITION_ATTEMPTED` igaz; fizikai minősítés NOT_QUALIFIED, végrehajtás NOT_ESTABLISHED; az SHA-256 azonos az EVOLVE-03 GATE-0 bizonyítékával: True.

## 6. E(s), geometriai és ütközési következmények

- A 01B szintetikus dobozreferenciák az új kóddal újraépítve (azonosító-függő mezők nélkül) tartalmilag azonosak:
  - `DEPOSITION_PATH_IR.json`: azonos = True, `height_comparison` mező: 0, eltérő azonosítómezők: deposition_algorithm_sha256, height_equality_rule; V 3.3599999999999994 → 3.3599999999999994 mm³.
  - `DEPOSITION_PATH_IR_two_layers.json`: azonos = True, `height_comparison` mező: 0, eltérő azonosítómezők: deposition_algorithm_sha256, height_equality_rule; V 3.3599999999999994 → 3.3599999999999994 mm³.
  - two_islands (WORKPIECE_COLLISION.json): teljes = True, térindex azonos = True, műveletsor (E, munkadarab-állapot) azonos = True, műveletek {'EXTRUDE': 16, 'START': 1, 'STOP': 1, 'TRAVEL': 1}, E=0 utazás munkadarab-állapota ['STATIONARY_PLATE_SWEEP_DISJOINT'].
- A tartalomhash (`content_sha256`) az azonosító miatt szükségszerűen új: benne van a módosított `deposition_path.py` hash-e és az új `height_equality_rule`. A 01B történeti futás változatlan.
- A kinematikai tanúsítványok, a munkadarab-ütközés és az E(s) minden STL-nél friss motorral újraértékelődött; a numerikus szabály egyiket sem kerüli meg.

## 7. Regresszió

- Lerakási tesztek: Ran 42 tests in 7.411s, OK (kilépés 0).
- VIS-03: 20 sorozat, eltérés 0; 02.7.6B: {'JOINT actuator (all cases)': 0, 'JOINT clearance (sliver)': 10, 'POSE actuator (pockets)': 13, 'POSE clearance (sliver)': 13, 'requalified_331 NDV': 331, 'ties CLEARANCE (both rules)': 146} = rekord: True.
- EVOLVE-02B E=0 próba: bájtra azonos = {'best_plan.json': True, 'elite_index.json': True}.
- Teljes FiveAxis v2.0.12 regresszió: gui: Ran 82 tests in 77.463s – OK; learning: Ran 109 tests in 47.727s – OK; machine: Ran 325 tests in 550.796s – OK; pipeline: Ran 157 tests in 91.670s – OK; render: Ran 6 tests in 0.106s – OK (run_tests kilépés 0).

## 8. Változásvédelem és SHA-k

- OK – branch_unchanged
- OK – evolve_03_results_untouched
- OK – guarded_tracked_dirs_clean
- OK – head_unchanged
- OK – klipper_files
- OK – no_gcode_written
- OK – only_intended_tracked_changes
- OK – profile_json
- OK – protected_files_unchanged
- OK – reference_results_sha256
- OK – reused_algorithms
- `deposition_path.py`: `8ec5ac68a402e968…` → `c8706bcd1936e514…`.
- Profil `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668`, motor `36a68016ac2c15dcaa1702ce0e1a0db37fa73a675d1cf870d38098a7a5cc263f`, gépazonosító `c69fab729cff2435e904`.
- v2.0.11 nyers fa-hash: nyers fa-hash (Finder .DS_Store is benne); a követett tartalmat a guarded_tracked_dirs_clean ellenőrzi.

## 9. Módosított és új fájlok

- `scripts/path_bridge_01c.py` (`db68ca418a494da4`)
- `versions/v2.0.12/source/core/slicing/deposition_path.py` (`c8706bcd1936e514`)
- `versions/v2.0.12/source/core/slicing/test_deposition_path.py` (`f742b8dbf54328c3`)

Dokumentációs megjegyzés: az utasítás megadott helye `docs/instructions/PATH-BRIDGE-01C_NUMERIKUS_MAGASSAG_Codex.md`, a fájl a projekt gyökerében van. A PATH-BRIDGE-01B jelentés három ismert dokumentációs eltérése (EVOLVE-03 jelentés 6.) külön tétel, ide nem tartozik.

## 10. Megállási állapot

**PASS.** A numerikus elutasítások megszűntek az igazoltan azonos névleges szinteknél, a valódi eltérések nem csúsznak át, a PATH-BRIDGE és a teljes regresszió átment, a gépprofil változatlan. Következő külön feladat: az EVOLVE-03 GATE-0 újrafuttatása.
