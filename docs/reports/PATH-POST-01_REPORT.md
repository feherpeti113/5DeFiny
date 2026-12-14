# PATH-POST-01 – Ellenőrzött öttengelyes pályák utófeldolgozása

Futás `pp01-4349c84cc309b8f2` · gép `c69fab729cff2435e904` (`config-v1.2`, explicit) · ág `evolve-03` · HEAD `fa517ef662` · 20261126T143124Z

**READY_FOR_EVOLVE_04: TRUE**

| Kapu | Eredmény | Bizonyíték |
|---|---|---|
| GATE-0 – bemeneti audit | **PASS** | PREFLIGHT.json, INPUT_AUDIT.json, headless_results/path_post_01/c69fab729cff2435e904/pp01-4349c84cc309b8f2/check_core_gate0/CHECK_CORE_RESULT.json |
| GATE-I – adatszerkezet | **PASS** | GATE1.json |
| GATE-II – valódi STL-ek | **PASS** | SOLUTIONS.json, COMPARISON.json, RESOURCES.json, GATE2.json |
| GATE-III – integráció | **PASS** | DETERMINISM.json, FRESH_VERIFY.json, REGRESSION.json, VERIFY.json, GATE3.json |

| Részfeladat | Állapot | Bizonyíték |
|---|---|---|
| PATH-POST-01.1 – bemeneti pályák auditja | **PASS** | INPUT_AUDIT.json, PREFLIGHT.json |
| PATH-POST-01.2 – egységes köztes reprezentáció (POST-IR) | **PASS** | `core/slicing/path_post.py`, ir/*.postir.gz |
| PATH-POST-01.3 – pályakonzisztencia, veszteségmentes egyszerűsítés | **PASS** | COMPARISON.json, ir/*/*.proof.json, FRESH_VERIFY.json |
| PATH-POST-01.4 – elitmegoldások megőrzése | **PASS** | SOLUTIONS.json |
| PATH-POST-01.5 – erőforrás-optimalizálás | **PASS** | RESOURCES.json, FRESH_VERIFY.json (resume) |

Minősítés: fizikai **NOT_QUALIFIED / NOT_VALIDATED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, technológiai profil **SYNTHETIC_TEST_ONLY** (PATH-BRIDGE tesztértékek). Nincs `SAFE` / `PRINTABLE` / `GCODE_READY` jelzés, G-code, gépmozgás, Git-commit; EVOLVE-04 / EVOLVE-05 nem indult.

## 1. Összefoglaló

- **Új utófeldolgozó réteg** (`core/slicing/path_post.py`): bármely PATH-BRIDGE lerakási rekordot (EVOLVE-03 ma, EVOLVE-04/05 később) egy streamelt, veszteségmentes, verziózott köztes formátumba (`PATH_POST_01_IR_V1`) alakít, konzisztenciát ellenőriz, csak bizonyítottan veszteségmentes egyszerűsítést enged, és friss motorral, folytathatóan újraellenőriz. Új kinematikai, ütközés- vagy anyagmodell nincs; minden tanúsítvány a meglévő TASK-02.7.6B / PATH-BRIDGE hívásokból jön.
- **Veszteségmentesség:** mind a 16 pálya (7 megőrzött EVOLVE-03 megoldás + 9 modell) visszatöltése bájtra azonos rekordot ad (azonos `content_sha256`), és az IR → rekord → IR út bájtra azonos IR-t.
- **Elitmegoldások:** 7 igazolt megoldás megőrizve, a két célfüggvény (utazás, tanúsított hézag) külön tárolva, Pareto-jelöléssel; a réteg nem választ.
- **Egyszerűsítés (EXACT_COLLINEAR_MERGE_V1):** 5 pályán bizonyítottan veszteségmentes; 5 pályán a mozgás azonos lett volna, de az összevont hosszabb szakasz 02.7.6B tanúsított hézag-alsókorlátja lazább – ezért elutasítva, az eredeti pálya marad.
- **Erőforrás:** legnagyobb pálya (torus [0, 63]) 391 KB → POST-IR 142 KB → gzip 20 KB; streamelt ellenőrzés csúcs-memóriája 176 KB (teljes betöltés: 1646 KB).

## 2. GATE-0 – bemeneti audit (01.1)

- OK – archived_best_records_valid
- OK – check_core_01_pass
- OK – elite_objectives_consistent_across_runs
- OK – engine_and_fingerprint
- OK – evolve_03_all_gates_pass
- OK – evolve_03_files_unchanged_since_verify
- OK – evolve_03_report_pass
- OK – evolve_03_verify_pass
- OK – head_unchanged_since_01c
- OK – input_audit_from_real_record
- OK – no_earlier_path_post_instruction
- OK – path_bridge_01c_chain_pass
- OK – profile_sha256
- OK – towers_40mm_0p25mm_present
- OK – towers_60mm_1p5mm_present
- OK – tracked_changes_only_verified_01c

- CHECK-CORE-01 (kötelező): `TARGETED` – PASS; bizonyíték: `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`; futtatva: `test_evolve_deposition.py` (12 teszt, kilépés 0), `test_path_post.py` (12 teszt, kilépés 0).
- EVOLVE-03 futás `headless_results/evolve_03/c69fab729cff2435e904/ev3-81380b430bad92a9`: mind a 4 kapu PASS, VERIFY PASS, az akkor rögzített fájlhash-ek a mostaniakkal azonosak; a 01B → 01C bizonyítéklánc PASS; követett módosítás csak a 01C által igazolt két fájl.
- Nincs korábbi PATH-POST-01 utasításfájl (a korábbi dokumentumok csak azt írják elő, hogy ne induljon automatikusan); a beszélgetésben kapott utasítás az egyetlen forrás.

Meglévő pályaadat-struktúrák (a `towers_b30_p1` legjobb rekordjából kiolvasva, `INPUT_AUDIT.json`):

- **Formátum:** PATH_BRIDGE_01B_V1 – DepositionEvaluation.to_json() (core/slicing/deposition_path.py), content_sha256 over the body
- **Műveletek:** op EXTRUDE (delta_filament_mm > 0) vs TRAVEL (E = 0); START / STOP markers; UNRESOLVED terminates a path
- **E értelmezése:** cumulative e_start_filament_mm / e_end_filament_mm (mm feedstock); incremental delta_filament_mm = e_end − e_start and delta_volume_mm3; record totals deposited_filament_mm / deposited_volume_mm3; per-op process estimate deposition.filament_mm / volume_mm3
- **Rétegek:** layer_id (seq-<id>-L####), contours[].layer_index, identity.sequence
- **Kontúrok:** contour_id (ctr-…), contours[] table: start_vertex (seam), direction, nesting_depth, curve_count, covered_mm, length_mm, points_sha256
- **Sorrend:** operations list order = chronological order; operation_id op-<identity sha16>-<index>; EXTRUDE curve.vertex_from → vertex_to
- **Anyagmennyiség:** deposited_volume_mm3, per-op delta_volume_mm3, workpiece_stats
- **Ütközési hézag:** kinematics.certified_slack_lb_mm (02.7.6B certified lower bound), kinematics.observed_min_slack_mm, critical_pair
- **Bizonyítékok:** kinematics (status + 4 certificates, segment_id, engine_sha256, machine_fingerprint), curve bound (FIXED_BED_POSE_AFFINE_BOUND_V1), deposition estimate, workpiece_collision, height_comparison, status_summary (6 axes)
- **Orientáció:** bed pose = Z1..Z3 of q (fixed along every EXTRUDE contour); layer normal = contours[].normal_plate; curve.orientation_bound_deg; tool axis vertical (frames.kinematics)
- **Koordináták – local_plate:** contour points in the plate frame (+Z up) exist only in the in-memory DepositionPlan (Curve5D.plate_start / plate_end); the serialised record has only their arc length (curve.s0/s1_mm) and material_length_mm
- **Koordináták – machine:** q = [X, Y, Z1, Z2, Z3] mm (operations: START/STOP.q, TRAVEL.q0/q1, EXTRUDE.curve.q0/q1); Z actuators positive downward
- **Koordináták – model:** STL model frame → plate by ModelPlacement (translation only, identity.placement)
- **Koordináták – world:** profile world frame (+Z down) – not serialised; not derived here
- **Nem létező adat (nem pótoltuk):** world-frame tip positions; feedrate, time, acceleration, jerk (no time model); controller program / G-code; physical calibration of E (process NOT_QUALIFIED)
- Műveletenkénti mezők: EXTRUDE: contour_id, curve, delta_filament_mm, delta_volume_mm3, deposition, e_end_filament_mm, e_start_filament_mm, height_comparison, kinematics, layer_id, op, operation_id, workpiece_collision; START: contour_id, delta_filament_mm, delta_volume_mm3, e_end_filament_mm, e_start_filament_mm, layer_id, op, operation_id, q; STOP: delta_filament_mm, delta_volume_mm3, e_end_filament_mm, e_start_filament_mm, op, operation_id, q; TRAVEL: contour_id, delta_filament_mm, delta_volume_mm3, e_end_filament_mm, e_start_filament_mm, kinematics, layer_id, op, operation_id, q0, q1, rule, workpiece_collision

## 3. Pályareprezentáció – POST-IR (01.2)

`PATH_POST_01_IR_V1`, `kind = POST_PATH`: soronként egy kanonikus JSON-objektum (rendezett kulcsok, NaN/Inf tiltva, UTF-8, `\n`), opcionálisan determinisztikus gzip (mtime = 0). Nem G-code (`not_gcode: true`).

| Sor | Tartalom |
|---|---|
| `H` fejléc | verzió, mértékegységek (mm, deg, mm_filament, mm3), koordinátarendszerek (`q` gép X,Y,Z1,Z2,Z3; `p` lemez/munkadarab +Z fel; világ: nem tárolt), identitás-összefoglaló (profil, ujjlenyomat, config-/motor-SHA, STL-/mesh-SHA, szekvencia, folyamatverzió, magasságszabály, algoritmus-hash-ek), producer-semleges proveniencia (producer, verzió, célfüggvények + irányuk, jelölt, futás), forrás-bizonyítékazonosító (`content_sha256`), ellenőrzési státusz, a forrásrekord fejrésze és kontúrtáblája |
| `D` alapérték | egy bizonyítékcsalád (curve, kinematics, deposition, workpiece_collision, height_comparison) első értéke; a későbbi sorok csak az eltérést tárolják (`s` változott, `r` törölt kulcs) |
| `S` szakasz | egy művelet (START / TRAVEL / EXTRUDE / UNRESOLVED / STOP): `q` = a művelet végállapota (k. pont = k. művelet vége, kezdőpont = előző végpont, `d = 1` jelzi), `e` kumulatív E, az inkrementum `e1 − e0`-ból (eltérés esetén tárolva), `dv` térfogat, `c` kontúrindex, `p` a lerakott szakasz lemezkoordinátás végpontjai, `x` minden más mező szó szerint |
| `T` zárósor | a forrásrekord vége (státusz, hiba, összegek, 6 tengelyes összefoglaló), konzisztenciajelentés, metrikák, az összes előző sor SHA-256-ja |

- **Visszakövethetőség:** a műveletazonosítók (`op-<identitás>-<index>`), a kontúr- és rétegazonosítók, a varrat és az eredeti bizonyítékok változatlanul visszaállnak; a dekódolt rekord `content_sha256`-ja egyezik a fejlécben rögzített forrással, különben `RECORD_HASH_MISMATCH`.
- **Elutasítás:** ismeretlen verzió, hiányzó fejléc/zárósor, csonka vagy nem kanonikus sor, ismeretlen sortípus, rossz sorrend, adat a zárósor után, sérült hash, NaN, hibás proveniencia, idegen ellenőrzőpont – mind külön hibakóddal.
- **EVOLVE-04/05:** a bemenet bármely `PATH_BRIDGE_01B_V1` rekord + producer-semleges proveniencia; a célfüggvények nevét és irányát a producer adja, a réteg nem ismeri őket előre.

## 4. GATE-I – adatszerkezet

`core.learning.test_path_post`: Ran 12 tests in 9.811s, kilépés 0:

- test_consistency_fault_injection: ok
- test_consistency_of_real_records: ok
- test_deterministic_bytes: ok
- test_exact_collinearity_is_rational: ok
- test_header_identity_units_and_labels: ok
- test_lossless_reload_plain_and_gzip: ok
- test_pareto_flags_keep_both_trade_offs: ok
- test_point_segment_relation: ok
- test_rejects_bad_source_and_provenance: ok
- test_rejects_corrupt_streams: ok
- test_simplification_is_proven_and_reverified: ok
- test_stream_verification_and_resume: ok

## 5. GATE-II – valódi STL-ek

### 5.1 Megőrzött elitmegoldások (01.4)

| Modell | Varrat | Szerep (EVOLVE-03) | Utazás (mm) | Min. tanúsított hézag (mm) | Pareto-front | Dominálja | Egyszerűsítés |
|---|---|---|---|---|---|---|---|
| sphere | [0] | best_travel, elite, reference | 0.000000 | 5.200241 | igen | – | NO_EXACT_COLLINEAR_EDGES |
| torus | [63, 63] | best_travel, elite | 4.061268 | 4.350049 | igen | – | NO_EXACT_COLLINEAR_EDGES |
| torus | [0, 63] | reference | 4.289876 | 4.350049 | nem | [63, 63] | NO_EXACT_COLLINEAR_EDGES |
| towers | [3, 1] | best_travel, elite | 40.000000 | 0.250000 | igen | – | LOSSLESS_PROVEN |
| towers | [3, 0] | best_travel, elite | 40.000031 | 0.249996 | nem | [3, 1] | LOSSLESS_PROVEN |
| towers | [4, 0] | elite | 44.676728 | 2.457705 | igen | – | LOSSLESS_PROVEN |
| towers | [0, 0] | reference | 60.000000 | 1.500000 | nem | [4, 0] | LOSSLESS_PROVEN |

- A két célfüggvény külön marad; a réteg nem választ (`selection: NONE`). Új fizikai küszöb nincs.
- **Eltérés a feladatleírástól:** a 60 mm / 1,5 mm-es megoldás a referencia (varrat [0, 0]), nem elittag – az EVOLVE-03 elitjéből kiesett, mert a [4, 0] (44,68 mm / 2,46 mm) mindkét célban jobb. Itt referenciaként megőriztük. A 40 mm / 0,25 mm-es [3, 1] elittag. A 10 jelöltes futás elitjéből a [3, 0] (40,00003 mm / 0,249996 mm) is igazolt elittag volt; megőriztük, a [3, 1] dominálja.
- Minden megoldást újraépítettünk; a rekord-hash bájtra egyezik az EVOLVE-03 archívumával, a célértékek pontosan visszajönnek.

### 5.2 Eredeti ↔ utófeldolgozott pálya

| Pálya | EXTRUDE | ΔV (mm³) | ΔE (mm) | Lefedettség | Utazás (mm) | Min. hézag (mm) | Folytonos 5D | Egyszerűsítés |
|---|---|---|---|---|---|---|---|---|
| towers [0, 0] | 16 → 14 | 1.8e-15 | 0.0e+00 | azonos | 60.000 → 60.000 | 1.5000 → 1.5000 | NO_DETECTED_VIOLATION | **LOSSLESS_PROVEN** |
| towers [4, 0] | 16 → 13 | 1.8e-15 | 8.9e-16 | azonos | 44.677 → 44.677 | 2.4577 → 2.4577 | NO_DETECTED_VIOLATION | **LOSSLESS_PROVEN** |
| towers [3, 0] | 16 → 13 | 3.6e-15 | 8.9e-16 | azonos | 40.000 → 40.000 | 0.2500 → 0.2500 | NO_DETECTED_VIOLATION | **LOSSLESS_PROVEN** |
| towers [3, 1] | 16 → 12 | 3.6e-15 | 0.0e+00 | azonos | 40.000 → 40.000 | 0.2500 → 0.2500 | NO_DETECTED_VIOLATION | **LOSSLESS_PROVEN** |
| torus [63, 63] | 128 (változatlan) | 0 | 0 | azonos | 4.061 | 4.3500 | NO_DETECTED_VIOLATION | NO_EXACT_COLLINEAR_EDGES |
| torus [0, 63] | 128 (változatlan) | 0 | 0 | azonos | 4.290 | 4.3500 | NO_DETECTED_VIOLATION | NO_EXACT_COLLINEAR_EDGES |
| sphere [0] | 32 (változatlan) | 0 | 0 | azonos | 0.000 | 5.2002 | NO_DETECTED_VIOLATION | NO_EXACT_COLLINEAR_EDGES |
| modellsphere.stl | 32 (változatlan) | 0 | 0 | azonos | 0.000 | 5.2002 | NO_DETECTED_VIOLATION | NO_EXACT_COLLINEAR_EDGES |
| modell.stl | 20 → 14 | 0.0e+00 | 0.0e+00 | azonos | 0.000 → 0.000 | 4.2439 → 4.0913 | NO_DETECTED_VIOLATION | **REJECTED** (eredeti marad) |
| test.stl | 20 → 14 | 0.0e+00 | 0.0e+00 | azonos | 0.000 → 0.000 | 4.2439 → 4.0913 | NO_DETECTED_VIOLATION | **REJECTED** (eredeti marad) |
| definy test.stl | 35 → 29 | 3.6e-15 | 8.9e-16 | azonos | 0.000 → 0.000 | 1.6853 → 0.9814 | NO_DETECTED_VIOLATION | **REJECTED** (eredeti marad) |
| definy test snakes.stl | 120 (változatlan) | 0 | 0 | azonos | 0.000 | 5.0103 | NO_DETECTED_VIOLATION | NO_EXACT_COLLINEAR_EDGES |
| proba_20x20x5.stl | 8 → 7 | 8.9e-16 | 8.9e-16 | azonos | 0.000 → 0.000 | 2.8500 → 2.7500 | NO_DETECTED_VIOLATION | **REJECTED** (eredeti marad) |
| automatic_follow_cube.stl | 8 → 6 | 8.9e-16 | 0.0e+00 | azonos | 0.000 → 0.000 | 4.1250 → 4.0000 | NO_DETECTED_VIOLATION | **REJECTED** (eredeti marad) |
| demo_two_towers.stl | 16 → 14 | 1.8e-15 | 0.0e+00 | azonos | 60.000 → 60.000 | 1.5000 → 1.5000 | NO_DETECTED_VIOLATION | **LOSSLESS_PROVEN** |
| demo_torus.stl | 128 (változatlan) | 0 | 0 | azonos | 4.290 | 4.3500 | NO_DETECTED_VIOLATION | NO_EXACT_COLLINEAR_EDGES |

- Csak az az egyszerűsítés elfogadható, ahol a futás minden belső csúcsa a gép-állapottérben és a lemezkoordinátákban is **pontosan** (racionális aritmetika a float-értékeken) a szakaszon fekszik, rögzített ágyhelyzetben. Varraton és kontúrhatáron nem vonunk össze.
- Az összevont szakaszt a meglévő motor újratanúsítja, a teljes pályát a PATH-BRIDGE újra időrendben kiértékeli. A bizonyítás szakaszonként és összesen is ellenőrzi:
  - azonos utazószakaszokat;
  - a térfogat és az E egyezését a meglévő összegzési kerekítési korláton belül (1e-9 mm³, illetve 1e-9 / szálkeresztmetszet mm);
  - azonos névleges szálmagasságot a HEIGHT_NUMERIC_EQ_V1 szerint;
  - azonos lefedettséget és varratot;
  - hogy a tanúsított hézag nem lett kisebb.
- Az egyszerűsített rekord identitása `post_transform` mezőt kap, így sosem fogadható el a forrásrekordként.

### 5.3 A PATH-BRIDGE-01C kilencmodelles készlete

| STL | Műveletek | V (mm³) | E (mm) | Egyezik a 01C-vel | Konzisztencia | Egyszerűsítés |
|---|---|---|---|---|---|---|
| modellsphere.stl | {'EXTRUDE': 32, 'START': 1, 'STOP': 1} | 1.0700 | 0.4449 | True | CONSISTENT | NO_EXACT_COLLINEAR_EDGES |
| modell.stl | {'EXTRUDE': 20, 'START': 1, 'STOP': 1} | 4.9653 | 2.0643 | True | CONSISTENT | REJECTED |
| test.stl | {'EXTRUDE': 20, 'START': 1, 'STOP': 1} | 4.9653 | 2.0643 | True | CONSISTENT | REJECTED |
| definy test.stl | {'EXTRUDE': 35, 'START': 1, 'STOP': 1} | 18.5848 | 7.7267 | True | CONSISTENT | REJECTED |
| definy test snakes.stl | {'EXTRUDE': 120, 'START': 1, 'STOP': 1} | 9.1800 | 3.8166 | True | CONSISTENT | NO_EXACT_COLLINEAR_EDGES |
| proba_20x20x5.stl | {'EXTRUDE': 8, 'START': 1, 'STOP': 1} | 6.7200 | 2.7939 | True | CONSISTENT | REJECTED |
| automatic_follow_cube.stl | {'EXTRUDE': 8, 'START': 1, 'STOP': 1} | 3.3600 | 1.3969 | True | CONSISTENT | REJECTED |
| demo_two_towers.stl | {'EXTRUDE': 16, 'START': 1, 'STOP': 1, 'TRAVEL': 1} | 13.4400 | 5.5877 | True | CONSISTENT | LOSSLESS_PROVEN |
| demo_torus.stl | {'EXTRUDE': 128, 'START': 1, 'STOP': 1, 'TRAVEL': 1} | 42.1552 | 17.5261 | True | CONSISTENT | NO_EXACT_COLLINEAR_EDGES |

GATE-II ellenőrzések: at_least_one_proven_simplification OK, consistency_all OK, every_preserved_solution_rebuilt_exactly OK, lossless_reload_all OK, nine_models_match_01c OK, no_unproven_simplification_accepted OK, objectives_reproduced OK, rows_ok OK, towers_both_trade_offs_on_front OK, towers_reference_kept OK.

## 6. Fájlméret, memória, futásidő (01.5)

| Pálya | Eredeti JSON (B) | POST-IR (B) | POST-IR gzip (B) | Eredeti betöltés + ellenőrzés: idő / csúcs | IR stream-ellenőrzés: idő / csúcs | IR kódolás: idő / csúcs | Rekord visszaépítése: idő / csúcs |
|---|---|---|---|---|---|---|---|
| towers [0, 0] | 59916 | 26467 | 6402 | 5.0 ms / 256 KB | 6.7 ms / 174 KB | 18.5 ms / 330 KB | 4.4 ms / 436 KB |
| towers [4, 0] | 59944 | 26414 | 6452 | 5.2 ms / 256 KB | 6.7 ms / 175 KB | 18.6 ms / 330 KB | 4.4 ms / 436 KB |
| towers [3, 0] | 59879 | 26630 | 6483 | 4.5 ms / 256 KB | 6.9 ms / 175 KB | 18.0 ms / 330 KB | 4.6 ms / 436 KB |
| towers [3, 1] | 59846 | 26571 | 6464 | 5.1 ms / 255 KB | 7.0 ms / 174 KB | 18.9 ms / 330 KB | 4.8 ms / 436 KB |
| torus [63, 63] | 400587 | 144485 | 20329 | 26.8 ms / 1646 KB | 95.0 ms / 176 KB | 128.0 ms / 2135 KB | 55.8 ms / 2738 KB |
| torus [0, 63] | 400607 | 145459 | 20410 | 31.2 ms / 1646 KB | 45.2 ms / 176 KB | 219.4 ms / 2135 KB | 60.2 ms / 2740 KB |
| sphere [0] | 106496 | 46715 | 10471 | 7.2 ms / 440 KB | 11.6 ms / 171 KB | 37.2 ms / 575 KB | 8.8 ms / 751 KB |
| modellsphere.stl | 106417 | 46454 | 10337 | 7.7 ms / 440 KB | 13.0 ms / 167 KB | 35.3 ms / 575 KB | 8.2 ms / 750 KB |
| modell.stl | 71808 | 31804 | 7399 | 5.1 ms / 301 KB | 8.3 ms / 167 KB | 23.0 ms / 395 KB | 15.8 ms / 516 KB |
| test.stl | 71808 | 31804 | 7399 | 5.1 ms / 301 KB | 8.3 ms / 167 KB | 23.0 ms / 395 KB | 15.8 ms / 516 KB |
| definy test.stl | 119395 | 51120 | 10972 | 8.0 ms / 493 KB | 13.9 ms / 167 KB | 39.3 ms / 647 KB | 15.1 ms / 842 KB |
| definy test snakes.stl | 395728 | 142730 | 24889 | 31.7 ms / 1620 KB | 40.3 ms / 167 KB | 119.6 ms / 2122 KB | 29.7 ms / 2721 KB |
| proba_20x20x5.stl | 32321 | 17523 | 5322 | 2.4 ms / 143 KB | 3.4 ms / 164 KB | 9.7 ms / 183 KB | 3.6 ms / 246 KB |
| automatic_follow_cube.stl | 32106 | 16422 | 5175 | 1.7 ms / 142 KB | 3.3 ms / 164 KB | 10.1 ms / 182 KB | 2.7 ms / 245 KB |
| demo_two_towers.stl | 59834 | 26199 | 6267 | 3.7 ms / 255 KB | 6.2 ms / 171 KB | 18.2 ms / 330 KB | 4.5 ms / 435 KB |
| demo_torus.stl | 400530 | 145182 | 20260 | 31.8 ms / 1646 KB | 43.4 ms / 173 KB | 116.9 ms / 2135 KB | 31.7 ms / 2739 KB |

- „Eredeti” = az EVOLVE-03 archívum formája (behúzott JSON, egészben betöltve). A csúcs a Python-allokáció (tracemalloc) csúcsa.
- A streamelt ellenőrzés memóriája a pálya méretétől lényegében független (≈ 170 KB). A kódolás és a teljes rekord visszaépítése a forrásrekordot egészben tartja, így arányos vele.
- A stream-ellenőrzés kis pályákon lassabb, mint a teljes `json.loads`; a nyereség a korlátos memória, nem a sebesség.
- A pályák felépítése és kiértékelése (PATH-BRIDGE + 02.7.6B) pályánként 0.5–12.8 s; az egyszerűsítés újratanúsítással és teljes újrakiértékeléssel 0.67 s alatt fut.
- **Folytatható feldolgozás:** a friss motoros újraellenőrzés atomikus ellenőrzőpontot ír, amely az IR tartalomhash-éhez kötött; idegen ellenőrzőpontot elutasít.
- **Tartalomalapú hash:** fájlonként a tartalom SHA-256-ja, a zárósorban stream-hash, a fejlécben a forrásrekord bizonyítékazonosítója.
- **Duplikáció:** pontonként egyetlen állapot, a bizonyítékcsaládok alapérték + eltérés formában; tartósan csak a gzip-es IR, a bizonyítás és az összesítések vannak tárolva (nincs STL-, rekord- vagy 5D-rácsmásolat).

## 7. GATE-III – integráció

- OK – check_core_regression_pass
- OK – determinism_serial_eq_parallel
- OK – fresh_engine_all_verified
- OK – protected_inputs_unchanged
- OK – resume_equal

- **Soros ↔ 3 folyamatos (spawn) párhuzamos:** 16 feladat, rekord-, IR- és egyszerűsítettIR-hash, valamint gzip-fájlbájt azonos: True.
- **Friss motor** (új `Motion5DEngine`, gyorsítótár nélkül, motor-SHA `36a68016ac2c15dc`): 20 IR-fájl (eredeti + egyszerűsített), 798 TRAVEL/EXTRUDE szakasz újratanúsítva. Minden tanúsítvány bájtra egyezik a tárolttal; a zárósor konzisztenciajelentése a streamelt újraszámítással azonos.
- **Folytatás:** `sc-6277f1a19e016397.postir.gz` ellenőrzése 50 szakasz után megszakítva, majd folytatva (következő művelet: 51.). Az eredmény azonos a megszakítás nélkülivel (True), az ellenőrzőpont törölve (True).
- **Védett bemenetek (VERIFY PASS):** head OK, klipper_files OK, no_gcode_written OK, profile_json OK, protected_files OK, reference_results_sha256 OK, reused_algorithms OK, runs OK, tracked_changes OK, v2_0_11_git_clean OK.
- Az ellenőrzés tartalomhash-alapú (fájlonkénti SHA-256 a futáskönyvtárakra), időbélyeget nem használ; az EVOLVE-03-ban egy időbélyeg-határ téves BLOCKED-ot okozott.

## 8. Újrafuttatott és újrahasznosított tesztek (CHECK-CORE-01)

| Ellenőrzés | Mód | Forrás / ok |
|---|---|---|
| teljes regresszió – gui (Ran 82 tests in 77.463s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – learning (Ran 109 tests in 47.727s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – machine (Ran 325 tests in 550.796s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – pipeline (Ran 157 tests in 91.670s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – render (Ran 6 tests in 0.106s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| `versions/v2.0.12/source/core/learning/test_evolve_deposition.py` | RUN | CHANGED_OR_NEW_TEST – kilépés 0, 12 teszt |
| `versions/v2.0.12/source/core/learning/test_path_post.py` | RUN | CHANGED_OR_NEW_TEST – kilépés 0, 12 teszt |
| GATE-II/III pályaépítések, friss motoros újraellenőrzés | RUN | új |

Terv: `TARGETED` (PASS). Új a 01C-bizonyítékhoz képest: `scripts/check_core.py`, `scripts/evolve_03.py`, `scripts/path_post_01.py`, `versions/v2.0.12/source/core/learning/evolve_deposition.py`, `versions/v2.0.12/source/core/learning/test_evolve_deposition.py`, `versions/v2.0.12/source/core/learning/test_path_post.py`, `versions/v2.0.12/source/core/slicing/path_post.py`; változott: –.
- Az EVOLVE-03 fájljai is újnak számítanak: a CHECK-CORE-01 csak teljes PASS regresszióból képez bizonyítékot, és az utolsó ilyen a PATH-BRIDGE-01C. Ezért a `test_evolve_deposition.py` is újra lefutott, nem öröklődött.
- A következő teljes regresszióban a learning csomag 109 + 12 + 12 = 133 tesztet fog futtatni.

## 9. Új és módosított fájlok

- új: `scripts/path_post_01.py` (`c3b7829553fa25be`)
- új: `versions/v2.0.12/source/core/learning/test_path_post.py` (`4360739ee4f9573a`)
- új: `versions/v2.0.12/source/core/slicing/path_post.py` (`7a34372deb4e5517`)
- új: `docs/reports/PATH-POST-01_REPORT.md` (ez a jelentés)
- Módosított követett fájl: nincs. A munkafa korábbi, commitolatlan változásai (PATH-BRIDGE-01C, EVOLVE-03) változatlanok.
- Kimenet: `headless_results/path_post_01/c69fab729cff2435e904/pp01-4349c84cc309b8f2` (INPUT_AUDIT, PREFLIGHT, GATE1–3, SOLUTIONS, COMPARISON, RESOURCES, DETERMINISM, FRESH_VERIFY, REGRESSION, VERIFY, `ir/<modell>/` gzip-es POST-IR-ek + bizonyítások).

## 10. Megjegyzések a futásról

- **GATE-I első futás – BLOCKED.** A szkript hibásan hívta a unittestet (`-v` a `discover` előtt), ezért egyetlen teszt sem indult el. Javítva; a GATE-I újrafutott és PASS.
- **GATE-II első futás – BLOCKED.** Az egyszerűsítésre vonatkozó saját ellenőrzésem rosszul volt megfogalmazva: minden megkísérelt egyszerűsítés elfogadását követelte. A követelmény az, hogy bizonyítás nélküli egyszerűsítés ne kerüljön be. Az új feltétel szigorúbb:
  - elfogadott egyszerűsítés csak LOSSLESS_PROVEN lehet;
  - REJECTED csak akkor magyarázott, ha az egyetlen bukott feltétel a lazább tanúsított hézagkorlát (azonos mozgás);
  - bármely más bukott feltétel (anyag, mozgás, lefedettség) BLOCKED.
  A GATE-II teljesen újrafutott.
- Az első teljes kapusor után kijavítottam egy lezáratlan szöveges fájlburkolót az IR-olvasóban (ResourceWarning; a logikát nem érinti). A GATE-I, GATE-II és GATE-III a végleges kóddal újrafutott; minden itt közölt eredmény ebből a futásból származik.
- A `test_path_post.py` a `core/learning/` alatt van, mert a learning-csomag automatikusan felfedezi. A szeletelő tesztjeit a pipeline-csomag a PATH-BRIDGE-01B rögzített listájából futtatja, ezt nem módosítottam.

## 11. Fennmaradó korlátozások

- Csak az első réteg kap támasztott lerakást; többrétegű pályák (szál-a-szálon modell) még nincsenek, a réteg-összeköttetés ellenőrzése egyrétegű adaton igazolt.
- Nincs idő-/sebességmodell (előtolás, gyorsulás, rántás), ezért gyártási idő nem számítható. Világkoordináta nincs tárolva, és nem is lett kitalálva.
- Az egyetlen egyszerűsítés a pontosan kollineáris élek összevonása. Lebegőpontos zaj esetén (csaknem kollineáris pontok) nem von össze; ez szándékos.
- Az egyszerűsítés a 02.7.6B tanúsított hézagkorlátját lazíthatja (5 modell). Ilyenkor az eredeti pálya marad; hogy a lazább korlát elfogadható-e, felhasználói döntés.
- A kódolás és a teljes visszaépítés memóriája a forrásrekorddal arányos, mert a PATH-BRIDGE a rekordot egészben adja át. Streamelt (korlátos memóriájú) az olvasás, az ellenőrzés és a friss motoros újratanúsítás.
- A munkadarab-ütközés újraellenőrzése a teljes, időrendi PATH-BRIDGE-kiértékeléssel történik (egyszerűsítésnél). A streamelt friss motoros ellenőrzés a gépmodell-tanúsítványokat és a konzisztenciát nézi.
- GUI-STL-01 (macOS fájlválasztó), FA-08 és a hiányzó gépalkatrészek nyitva.

## 12. Megállás

**READY_FOR_EVOLVE_04: TRUE.** A PATH-POST-01 lezárva; megálltam. EVOLVE-04 / EVOLVE-05 nem indult. Nincs commit, G-code vagy gépmozgás.
