# EVOLVE-03 – Konform, extrudáló 5D pályák evolúciós optimalizálása

Futás `ev3-81380b430bad92a9` · gép `c69fab729cff2435e904` (`config-v1.2`, explicit) · ág `evolve-03` · HEAD `fa517ef662` · 20261126T134844Z

| Kapu | Eredmény | Bizonyíték |
|---|---|---|
| GATE-0 – forrás- és függőségi kapu (újraértékelés) | **PASS** | PREFLIGHT.json |
| GATE-I – adatszerkezet, megfelelőség, öröklés | **PASS** | TASK_IDENTITY.json, VALIDATION_SUMMARY.json |
| GATE-II – fokozatos optimalizálás | **PASS** | GENERATION_METRICS.json, BEST_PATH.json, ELITE_INDEX.json, VALIDATION_SUMMARY.json |
| GATE-III – reprodukálhatóság és zárás | **PASS** | REGRESSION.json, VERIFY.json, VALIDATION_SUMMARY.json, CHECK_CORE_PLAN.json, CHECK_CORE_RESULT.json |

Minősítés: fizikai **NOT_QUALIFIED / NOT_VALIDATED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, technológiai profil **SYNTHETIC_TEST_ONLY** (PATH-BRIDGE tesztértékek). Nincs `SAFE` / `PRINTABLE` / `GCODE_READY` jelzés, G-code, gépmozgás, Git-commit; PATH-POST-01 / EVOLVE-04 nem indult. FA-08 és a hiányzó gépalkatrészek nyitva.

## 1. Összefoglaló

- **GATE-0 újraértékelve:** korábban `BLOCKED_DEPENDENCY_PATH_BRIDGE_01B` (`headless_results/evolve_03/c69fab729cff2435e904/ev3-db7d47a8830ffecf`, megőrizve), most **PASS** – a feltételek változatlanok; a döntő feltétel (a PATH-BRIDGE referencia-STL teljes E>0 pályája) a 01C javítás után teljesül.
- **Szabadságfok:** a változatlan PATH-BRIDGE API-ban csak a zárt kontúrok varrata (ellenőrzött 02B PathIR-en át); sorrend, irány, szál- és folyamatparaméter rögzített.
- **Valódi javulás (demo_two_towers.stl, valódi STL):** E=0 utazás 60.000 mm → 40.000 mm (−33.3 %), ami egyenlő a független egzakt DP-optimummal; anyag, E, lefedettség és minden bizonyíték változatlan/teljes.
- **Ár (Pareto):** a legrövidebb utazás tanúsított minimális hézaga 1.500 → 0.250 mm (továbbra is NO_DETECTED_VIOLATION); az elit mindkét kompromisszumot megőrzi.
- **Torusz:** `IMPROVED`; **modellsphere.stl** (PATH-BRIDGE referencia-STL): `NO_OPTIMIZABLE_DEGREES_OF_FREEDOM` (egy kontúr – a varrat nem változtat célértéket).
- **Regresszió (CHECK-CORE-01):** TARGETED – PASS; újrahasznált teljes futás: `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`.

## 2. GATE-0 újraértékelése

- OK – active_imports_from_v2_0_12
- OK – explicit_profile_config_v1_2
- OK – fa08_still_open
- OK – head_is_path_bridge_01b_tag
- OK – headless_stl_load_all
- OK – instructions_complete
- OK – klipper_files_unchanged
- OK – machine_fingerprint
- OK – path_bridge_01c_chain_pass
- OK – path_bridge_all_gates_pass
- OK – path_bridge_api_present
- OK – path_bridge_reference_stl_e_positive_complete
- OK – path_bridge_regression_157_325_109_6_82
- OK – path_bridge_report_present
- OK – path_bridge_sources_unchanged
- OK – path_bridge_verify_pass
- OK – profile_sha256_unchanged
- OK – reference_results_unchanged
- OK – reused_algorithms_unchanged
- OK – tag_v2_0_12_exists
- OK – tracked_worktree_clean
- OK – v2_0_11_archive_unchanged

- Bizonyítéklánc: 01B `headless_results/path_bridge_01b/c69fab729cff2435e904/pb01b-eff8fd4283f20d34` → 01C `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6` (VERIFY PASS, regresszió True, jelentés PASS True).
- Két ellenőrzés referenciája frissült, a feltétel maga nem: „követett munkafa tiszta” és „PATH-BRIDGE források változatlanok” – követett változás csak akkor elfogadott, ha egy PASS futás pontosan ezt a tartalmat rögzítette (01C VERIFY hash).
- Valódi STL próba: újrahasználva a 01C `stl_9_after.json`-ból (azonos deposition_path- és STL-hash); `definy test snakes.stl` MODEL_EVALUATED_COMPLETE, `definy test.stl` MODEL_EVALUATED_COMPLETE, `demo_torus.stl` MODEL_EVALUATED_COMPLETE, `demo_two_towers.stl` MODEL_EVALUATED_COMPLETE, `modell.stl` MODEL_EVALUATED_COMPLETE, `modellsphere.stl` MODEL_EVALUATED_COMPLETE, `test.stl` MODEL_EVALUATED_COMPLETE, `automatic_follow_cube.stl` MODEL_EVALUATED_COMPLETE, `proba_20x20x5.stl` MODEL_EVALUATED_COMPLETE.

## 3. Újrahasznált és újrafuttatott ellenőrzések

| Ellenőrzés | Mód | Forrás / ok |
|---|---|---|
| 9 STL E>0 próba | REUSED | 01C `stl_9_after.json`, hash-egyezés |
| PATH-BRIDGE-01B/01C kapuk, VERIFY | REUSED | 01B + 01C futás, PASS |
| teljes regresszió – gui (Ran 82 tests in 77.463s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – learning (Ran 109 tests in 47.727s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – machine (Ran 325 tests in 550.796s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – pipeline (Ran 157 tests in 91.670s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| teljes regresszió – render (Ran 6 tests in 0.106s) | REUSED | `headless_results/path_bridge_01c/c69fab729cff2435e904/pb01c-1fb7b3d37964bdd6`, változatlan fájlhash-ek |
| versions/v2.0.12/source/core/learning/test_evolve_deposition.py | RUN | CHANGED_OR_NEW_TEST – kilépés 0, 12 teszt |
| GATE-I referencia-reprodukció (3 STL) | RUN | új integrációs próba |
| GATE-II/III optimalizáló futások | RUN | új |

CHECK-CORE-01 (`docs/CHECK-CORE-01.md`, `scripts/check_core.py`): változatlan, ellenőrzött modulok nem futnak újra; minden új / megváltozott modul tesztje és minden tesztfájl, amely ezeket importálja vagy szövegesen megnevezi, fut; ismeretlen vagy érvénytelen bizonyíték, környezet- vagy infrastruktúra-változás ⇒ teljes regresszió; bármely hiba ⇒ BLOCKED. Új: `scripts/check_core.py`, `scripts/evolve_03.py`, `versions/v2.0.12/source/core/learning/evolve_deposition.py`, `versions/v2.0.12/source/core/learning/test_evolve_deposition.py`; változott: –.

## 4. GATE-I – adatszerkezet, megfelelőség, öröklés

- OK – equal_to_direct_path_bridge
- OK – references_feasible
- OK – start_stop_and_single_supported_layer
- OK – tilted_s1_not_accepted
- OK – topology_outer_ccw_holes_cw
- OK – unit_tests_pass

Egységtesztek (`core.learning.test_evolve_deposition`): Ran 12 tests in 11.800s, OK:

- test_archive_rules: ok
- test_dropped_extrude_is_rejected: ok
- test_foreign_stl_profile_process_hash_is_rejected: ok
- test_invalid_or_missing_references_are_rejected: ok
- test_material_manipulation_is_rejected: ok
- test_operators_are_deterministic: ok
- test_optimum_and_qualification: ok
- test_reference_equals_direct_path_bridge_call: ok
- test_stale_cache_is_never_reused: ok
- test_topology_and_identity_of_the_task: ok
- test_truncated_closed_contour_is_rejected: ok
- test_unresolved_collision_and_kinematic_evidence_are_rejected: ok

| STL | Kontúrok (csúcsok) | Referencia-varrat | Közvetlen PATH-BRIDGE hívással azonos | Topológia (mélység / irány) | V (mm³) | Utazás (mm) |
|---|---|---|---|---|---|---|
| `demo_torus.stl` | 2 (64, 64) | [0, 63] | True | [1, 0] / ['CW', 'CCW'] | 42.1552 | 4.290 |
| `demo_two_towers.stl` | 2 (8, 8) | [0, 0] | True | [0, 0] / ['CCW', 'CCW'] | 13.4400 | 60.000 |
| `modellsphere.stl` | 1 (32) | [0] | True | [0] / ['CCW'] | 1.0700 | 0.000 |

S1 (10°-os billentett első réteg): `{'reason': "LayerTravelError: CONTOUR_UNREACHABLE: ctr-6b9a95433c3458facfd5 {'vertex': 0, 'plate_xyz': [-40.0, -9.949228669405713, 0.20308532237714919], 'status': 'CONTOUR_UNREACHABLE', 'reason': 'ACTUATOR_LIMIT'", 'status': 'REJECTED'}` – nem kerülhet elfogadott modellpályává.

## 5. GATE-II – fokozatos optimalizálás

Mag (seed) 20261126; jelölt = varratvektor; minden jelölt friss PATH-BRIDGE build + időrendi kiértékelés + B-validáció (identitás, E/V, lefedettség, PathEvidence, topológia); elit ≤ 16 (EVOLVE-02A felvételi képlet), best-so-far nem romolhat; operátorok: seam_shift, seam_jump, seam_nearest, crossover. A végső best és minden elittag új motorral, gyorsítótár nélkül újraellenőrizve.

| Futás | Állapot | Leállás | Kiértékelt / tér | Referencia → legjobb utazás (mm) | Egzakt optimum (mm) | Min. hézag (mm) | Elit | Elutasítva | Fal (s) | p95 / jelölt (s) | RSS (MB) | Tárolt bájt |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sphere_b10_p1 | **NO_OPTIMIZABLE_DEGREES_OF_FREEDOM** | BUDGET | 10 / 32 | 0.000 → 0.000 | 0.000 | 5.200 → 5.200 | 1 | 0 | 20.6 | 2.98 | 146 | 117833 |
| torus_b30_p3 | **IMPROVED** | BUDGET | 30 / 4096 | 4.290 → 4.061 | 4.061 | 4.350 → 4.350 | 1 | 0 | 139.8 | 20.91 | 71 | 425428 |
| towers_b100_p3 | **IMPROVED** | NO_NEW_CANDIDATES | 31 / 64 | 60.000 → 40.000 | 40.000 | 1.500 → 0.250 | 2 | 0 | 31.2 | 4.03 | 66 | 73173 |
| towers_b10_p1 | **IMPROVED** | BUDGET | 10 / 64 | 60.000 → 40.000 | 40.000 | 1.500 → 0.250 | 2 | 0 | 16.6 | 2.55 | 58 | 72688 |
| towers_b30_p1 | **IMPROVED** | BUDGET | 30 / 64 | 60.000 → 40.000 | 40.000 | 1.500 → 0.250 | 2 | 0 | 41.0 | 1.47 | 66 | 73174 |

- OK – all_stages_pass
- OK – elite_cap_16
- OK – no_unverified_admission
- OK – positive_case_improved
- OK – positive_case_reaches_exact_optimum
- OK – sphere_no_dof
- OK – torus_honest_status

Pareto-elit (towers, legnagyobb futás): [3, 1] → utazás 40.000 mm, hézag 0.250 mm; [4, 0] → utazás 44.677 mm, hézag 2.458 mm.

Megjegyzések:

- towers_b100_p3: a futás 31 kiértékelés után `NO_NEW_CANDIDATES` okkal állt le (a 64 elemű térből 31 egyedi jelölt): a kételemű elit környezetéből 64·8 próbálkozásra sem jött új jelölt. Az egzakt optimum ekkor már megvolt; a 100-as költségkeret felső korlát, nem cél.
- torus_b30_p3: utazás 4.2899 → 4.0613 mm (−5.3 %), a hézag nem romlott; a talált varrat [63, 63], a DP [9, 9] – azonos utazáshosszú, egyenértékű optimumok.
- Javulásként csak az E=0 utazáshossz BEST_EPSILON (1e-6 mm) feletti csökkenése számít; a hézagváltozást külön, Pareto-célként jelentjük, nem javulásként.

## 6. GATE-III – reprodukálhatóság és zárás

- OK – check_core_regression_pass
- OK – determinism_serial_eq_parallel
- OK – protected_inputs_unchanged
- OK – sigint_not_required

- Soros ↔ 3 folyamatos párhuzamos (towers, 30 jelölt): előzmény True, best True, elit True, kiértékelés True, elutasítás True.
- SIGINT / checkpoint: nincs – leghosszabb futás 140 s ≤ 15 perc; nincs hosszú kampány. A gyorsítótár idegen feladathash-t elutasít (cache_get, teszt).
- Az első GATE-III futás BLOCKED volt egy saját hibás ellenőrzési konstans miatt: az első EVOLVE-03 futás „érintetlenségét” egy 12:36:00 UTC határhoz kötöttem, de annak fájljai 12:36:02–03-kor készültek (tartalom: GATE-0 BLOCKED, változatlan). A határ most a PATH-BRIDGE-01C kezdete, és a BLOCKED státusz tartalmilag is ellenőrzött; a GATE-III újrafutott (determinizmus + CHECK-CORE-01 is).
- A következő teljes regresszióban a learning csomag 109 + 12 = 121 tesztet fog futtatni (az új test_evolve_deposition automatikusan része).
- Védett bemenetek (VERIFY PASS): first_evolve_03_run_untouched OK, head_unchanged OK, klipper_files OK, no_gcode_written OK, path_bridge_01b_run_untouched OK, path_bridge_01c_run_untouched OK, path_bridge_sources_01c OK, profile_json OK, reference_results_sha256 OK, reused_algorithms OK, tracked_changes_only_01c OK.

## 7. Tárolás

- Tartósan: feladatidentitás (hash), futásonként BEST_PATH (a legjobb teljes PATH-BRIDGE rekordja + varrat-PathIR), ELITE_INDEX (≤ 16 kompakt tag), GENERATION_METRICS; a vesztes jelöltek részletei nem, csak az aggregált elutasítási kódok. Nincs STL-másolat, voxel, 5D rács vagy SQLite/FXCB duplikáció.

## 8. Nyitott pontok

- Csak az első réteg kap támasztott lerakást (szál-a-szálon modell hiányzik) – több rétegű varrat- és sorrendoptimalizálás ezért még nem értelmezhető.
- A kontúrsorrend és a bejárási irány a PATH-BRIDGE API-ban rögzített; ezek felszabadítása PATH-BRIDGE bővítést igényel.
- Sebesség-/időmodell nincs → aktív gyártási idő NOT_EVALUATED.
- GUI-STL-01 (macOS fájlválasztó) és FA-08 nyitva.

## 9. Új és módosított fájlok

- `docs/CHECK-CORE-01.md` (`8a6aa4a7e86ac869`)
- `scripts/check_core.py` (`5e54358844b68322`)
- `scripts/evolve_03.py` (`817a7f612672a254`)
- `versions/v2.0.12/source/core/learning/evolve_deposition.py` (`6f64ef3312b6fff8`)
- `versions/v2.0.12/source/core/learning/test_evolve_deposition.py` (`13f31234e6ff3003`)

## 10. Megállás

**Mind a négy kapu PASS.** A jelentés kész; megálltam. Nincs commit, G-code, PATH-POST-01.
