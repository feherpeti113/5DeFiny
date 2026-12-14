# EVOLVE-02A – Folyamatos, kis adattárú evolúciós 5D pályaoptimalizáló

- **Fejlesztési funkció: PASS** · I. kapu: **PASS** · II. kapu: **PASS** · III. kapu: **PASS**
- Minőségjavulás (végső futások): IMPROVED: 9 – külön mért eredmény, nem előre feltételezett
- Gép: `config-v1.2`, gépazonosító `c69fab729cff2435e904`, profil SHA-256 `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668`
- Validáló: `MOTION_5D_V1+GEOM_BOUND_5D_V1`, motor SHA-256 `36a68016ac2c15dcaa1702ce0e1a0db37fa73a675d1cf870d38098a7a5cc263f` (= TASK-02.7.6B: True)
- **Fizikai minősítés: NOT_QUALIFIED · vezérlő-végrehajtás: NOT_ESTABLISHED.** A `FEASIBLE_MODEL` csak a modellezett gépre vonatkozik, sosem fizikai mozgási engedély. Nincs G-code, nincs gépmozgás, nincs nyomtatás.
- Csak nem extrudáló, E = 0 `TRAVEL` pályák (`JOINT_LINEAR_5D`). A teljes munkadarab-geometria ütközésellenőrzése nincs tanúsítva.
- Változatlan: v1.2 profil, kinematika, geometria, TASK-02.7.6B validáló (`motion_5d.py`, `motion_5d_bound.py`), Klipper-fájlok, korábbi referenciák. Commit nem készült; EVOLVE-02B / PATH-POST-01 nem indult.

## 0. Összefoglaló

- **Új modulok:** `core/learning/evolve_path.py` (PathCandidate, azonosító, célfüggvény, Pareto-elit, cache-ek, optimalizáló, checkpoint), `core/learning/evolve_operators.py` (mutáció, keresztezés, shortcut, javítás, determinisztikus RNG), `core/learning/test_evolve_path.py` (egységtesztek), `scripts/evolve_02a.py` (headless kampány), `scripts/evolve_02a_report.py`.
- Minden jelölt minden szegmense a változatlan 02.7.6B motorral ellenőrzött (folyamatonként egy újrahasznált motor); elfogadás csak ha **minden** szegmens `NO_DETECTED_VIOLATION` és mind a négy igazolás True.
- Mindhárom szintetikus feladatban a **közvetlen** start→cél mozgás `CLEARANCE_VIOLATION` (belső hézagsértés) – az optimalizáló ezt nem feltételezte megfelelőnek; a felhasználói stílusú „lesüllyesztés–átvitel–visszaemelés” seedek ellenőrzés után indultak.
- Végső futások (≤ 500 jelölt / 30 perc, futásonként): P1_hidden_interior s20261126: F 1.5616 → 1.2104, relatív út 388.3 → 359.1 mm; P1_hidden_interior s271828: F 1.5616 → 1.2195, relatív út 388.3 → 359.1 mm; P1_hidden_interior s314159: F 1.5616 → 1.1997, relatív út 388.3 → 359.1 mm; P2_diagonal_tilt s20261126: F 1.5467 → 1.1879, relatív út 413.2 → 374.6 mm; P2_diagonal_tilt s271828: F 1.5467 → 1.1725, relatív út 413.2 → 374.3 mm; P2_diagonal_tilt s314159: F 1.5467 → 1.1751, relatív út 413.2 → 374.3 mm; P3_cross_tilt s20261126: F 1.5588 → 1.0901, relatív út 234.0 → 194.9 mm; P3_cross_tilt s271828: F 1.5588 → 1.0615, relatív út 234.0 → 194.7 mm; P3_cross_tilt s314159: F 1.5588 → 1.0298, relatív út 234.0 → 194.7 mm

## 1. Read-only előellenőrzés (1. kapu feltétele)

Állapot: **OK**.

| Ellenőrzés | Eredmény |
|---|---|
| api | PASS |
| engine_sha256_equals_6b | PASS |
| geometry_a_baseline | PASS |
| inspected_sources_exist | PASS |
| instructions_complete | PASS |
| klipper_unchanged_since_6b | PASS |
| machine_fingerprint | PASS |
| motion_5d_sources_unchanged_since_6b | PASS |
| profile_sha256 | PASS |
| protected_unchanged_since_6b | PASS |

| Forrás | Útvonal | SHA-256 |
|---|---|---|
| TASK-02.7.6B report | `headless_results/task_02_07_06b/c69fab729cff2435e904/m5d-3f392b44ff9ec0e297c9/TASK-02_07_06B_REPORT.md` | `32b7fb69d1a74f3bf1fec1fc4e8f663bfbe30f07d6619db2f72eb9a1fe4e545e` |
| kinematics.py | `versions/v2.0.11/source/core/machine/kinematics.py` | `f5ff9a20fcb7a8e92ea6d60424a51c45fa487be222145c38b79891e5b39abe65` |
| machine_geometry.py | `versions/v2.0.11/source/core/machine/machine_geometry.py` | `eaa5dbe45696952fd748e540239bbf94c66cd2905f79dd289765395707a12247` |
| motion_5d.py (TASK-02.7.6B) | `versions/v2.0.11/source/core/machine/motion_5d.py` | `ad97992c8f179845f5599864f21a938cfc1c8223a51a13432908a13a309c3718` |
| motion_5d_bound.py (GEOM_BOUND_5D_V1) | `versions/v2.0.11/source/core/machine/motion_5d_bound.py` | `ab096f6688259ad375eeee475e7d8de87264d98f3d969c135bfa1dd462e2b761` |
| motion_bound.py (GEOM_BOUND_V2) | `versions/v2.0.11/source/core/machine/motion_bound.py` | `a786321d551154dd24f707b1d0254265ca858ddb37b937e460b8daff94518d39` |
| motion_transition.py (TASK-02.7.6A) | `versions/v2.0.11/source/core/machine/motion_transition.py` | `d2b8e1512b2d61ca2e45121e9c3c408e19cfc1f9469e069af67e8ccddb8bd45c` |
| v1.2 profile JSON | `versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json` | `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668` |

- Híd: beam_y = head_y + 10 mm; GantryBeam(axis="x", head_offset_mm=-10); beam spans X (420 mm), travels in Y; world +Z down; profilérték `{'axis': 'x', 'center_mm': 210.0, 'head_limits': [0.0, 420.0], 'head_offset_mm': -10.0, 'length_mm': 420.0, 'travel_axis': 'y'}`.
- Hídellenőrzések: beam_spans_x_travels_y_offset_minus10: PASS, registry_beam_follows_head_y_plus_10: PASS, registry_head_parts_translate_with_head_xy: PASS, world_z_down: PASS.
- Aktuátorhatár [7.0, 300.0] mm, dőléshatár 30.0°, munkatér X/Y [[0.0, 420.0], [0.0, 420.0]] mm, fúvókacsúcs világ-Z 0.0 mm.
- Hiányzó geometria (7): frame_posts, telescope_1, telescope_2, telescope_3, z_carriage_1, z_carriage_2, z_carriage_3.
- a Klipper printer.cfg szándékosan egyszerűsített, a virtuális gépet nem módosítja (CONFIG-SYNC-01 rev1).
- Numerikus feltételek: F1 – libm sin/cos/tan ≤ 1e-15 (feltevés); F2 – FK + doboztávolság ≤ EVAL_MARGIN 1e-9 mm (feltevés).
- API: `m5.engine_for().segment(q0, q1, rule, clearance_mm, extrusion_mm=0.0)` + `engine.evaluate(seg)` (= `evaluate_motion_5d(seg, engine=…)`); ellenőrzések: certificates: PASS, engine_for: PASS, evaluate: PASS, evaluation_fields: PASS, labels: PASS, public_evaluate_motion_5d: PASS, rules: PASS, segment_factory: PASS, segment_fields: PASS.

## 2. Pálya-adatmodell

```
PathCandidate(start_q, goal_q, waypoints ≤ 12, context, identity_sha256)
  context = PathContext(kind="TRAVEL", extrusion_mm=0.0, rule="JOINT_LINEAR_5D",
                        clearance_mm=0.0 → a nyilvántartás 5 mm-es hézaga)
  candidate_id = "pc-" + sha256({start, goal, waypoints: float.hex (veszteségmentes),
                                 context, identity_sha256})[:24]
  segments = egymást követő csomópontpárok; mindegyik ugyanazt a 02.7.6B API-t hívja
identity = sha256({evolve-verzió, profil, gépazonosító, profil-SHA, geometria-
  (registry) ujjlenyomat, módszer, motor-SHA, motorbeállítások, aktuátor/munkatér/dőlés-
  határok, numerikus feltételek (tűrés, EVAL_MARGIN, F1/F2), szabály, clearance,
  relatív mérőszám, objective-hash})
```

- Szerkezeti kemény ellenőrzés: végpontok bitre egyeznek (`float.hex`), kontextus/szabály változatlan, E = 0 és TRAVEL, ≤ 12 waypoint, egyező identitás, véges 5D csomópontok, folytonos csomópontlánc (szegmenshatárok bitazonosak).
- `model_coverage` (minden jelölt örökli): 7 hiányzó geometria + kizárt párok + ismert hiányok (hídvégtámasz/sín, valódi fejkocsi, névleges fűtőblokk, fúvóka–munkadarab kontaktus, munkadarab-ütközés nem tanúsított, időzített mozgásprofil, profiladat-határok, F1/F2); `physical_motion_permit = False`.

## 3. Kemény elfogadás és célfüggvény

**FEASIBLE_MODEL** ⇔ szerkezetileg érvényes ∧ minden szegmens `NO_DETECTED_VIOLATION` ∧ `GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED` ∧ a címkék `NOT_QUALIFIED` / `NOT_ESTABLISHED` ∧ a mérőszám kiszámítható. Bármely más státusz (`CLEARANCE_VIOLATION`, `INTERSECTION`, `ACTUATOR_LIMIT`, `AXIS_LIMIT`, `MECHANICAL_LIMIT`, `UNRESOLVED`, `INVALID_SEGMENT`) elutasítás, fitness nélkül.

| Cél | Definíció | Irány | ε |
|---|---|---|---|
| `rel_path_len_mm` | fúvókacsúcs útja az asztal (munkadarab) koordinátarendszerében: p(u) = Rᵀ(u)(tip(u) − t(u)), (R, t) = profil-FK; 64 lépéses poligon szegmensenként (`NOZZLE_TIP_IN_PLATE_FRAME_POLYLINE_64`) | min | 0.05 |
| `axis_travel_norm` | Σ|ΔX|/420 + Σ|ΔY|/420 + Σ|ΔZk|/293 (mm/mm); tengelyenként mm-ben külön riportolva | min | 0.001 |
| `turn_deg` | a relatív pálya irányváltásainak összege a waypointokon (geometriai simasági proxy, nem dinamikai garancia) | min | 0.5 |
| `waypoints` | belső csomópontok száma (bonyolultság) | min | 0.5 |
| `slack_capped_mm` | min. `certified_slack_lb_mm` a szegmenseken, 1 mm-nél levágva (azonos certifikációs beállítás minden jelöltre) | max | 0.001 |
| `act_margin_capped_mm` | min. Z1–Z3 távolság a 7/300 mm-es határtól, 5 mm-nél levágva | max | 0.001 |

```
F = 1.0·L/L0 + 0.5·T/T0 + 0.1·turn/180 + 0.05·n/12 − 0.1·slack/1 − 0.05·act/5
    (L0, T0 = a validált baseline seed értékei; a run_config.json-ban rögzítve)
Elitbe kerülés (Pareto + ε, determinisztikus):
  1. c.id nincs az elitben                              (különben DUPLICATE)
  2. ∄ e ∈ elit: ∀k  e_k ≤ c_k + ε_k  (min.-alak)        (különben DOMINATED –
     semleges vagy romló jelölt is ide esik)
  3. F(c) ≤ F(best) + 0.25                             (különben DEGRADED)
  → c által szigorúan dominált tagok törlése; ha |elit| > 16: a legnagyobb F-ű
    (sosem a best) törlődik, döntetlennél a nagyobb kanonikus ID
best-so-far csak akkor cserélődik, ha F(c) < F(best) − 1e-6  → sosem romlik
```

A célok súlya, az ε-k, a levágások és a normalizáció a futás `run_config.json` fájljában rögzítettek; eltérő objective-hash mellett a folytatás elutasított.

## 4. Keresés, operátorok, determinizmus, tárolás

- Steady-state: generációnként 8 utód az elit generációeleji állapotából; szülő: a best (p = 0,4) vagy egyenletesen az elitből (rendezett lista).
- Operátorok (súly): perturb 3 (Gauss-lépés σ = 15 mm XY / 4 mm Z, skála 1 / 0,3 / 0,1), coord_step 2 (±0,5…10 mm egy tengelyen), z_shift 1,5 (közös Z1–Z3 eltolás = asztalmagasság dőlésváltozás nélkül), insert 1,5, delete 1, merge 0,75, shortcut 1,5, crossover 1,5 (A előtag + B utótag; az új összekötő szegmens mindig újraellenőrzött). Keresési doboz X/Y 0…420, Z 7…150 mm, kerekítés 1e-3 mm. Végpont, szabály, E = 0, profil kötött.
- Javítás: elbukott mozgató/beszúró utód → második hullámban ugyanabból a megfelelő szülőből fél lépéssel; a hibás jelölt sosem szülő.
- RNG: `PCG64(SeedSequence([seed, generáció, utódindex]))` → az állapot (seed, következő generáció); a szegmensek egy generáción belül egyszerre értékelődnek (sorosan vagy folyamatkészletben, `map` sorrendtartó), majd az utódok indexsorrendben dolgozódnak fel.
- Cache: szegmens-LRU ≤ 4096 (kulcs: q0/q1 `float.hex`, irány, szabály, clearance, E, teljes identitás, mérőszám-verzió; csak RAM), elutasítás-cache ≤ 1024 azonosító, 8 generációs lejárattal (csak id + ok + lejárat; identitásváltáskor ürül).
- Tartós: BASELINE, run_config, ≤ 16 elitpálya, best, tömör tanúsítványok, checkpoint (állapot + RNG-leíró + elutasítás-cache), összesített metrikák; JSON, atomikus írás (temp + fsync + rename + könyvtár-fsync + visszaolvasott hash). Az elkészült checkpoint (`complete = true`) a legutolsó írás. SQLite/FXCB nem kellett (a teljes futás néhány 100 KB).

## 5. I. kapu – API / feasibility

**PASS**

| Elem | Eredmény |
|---|---|
| api_pass_through | PASS |
| fixed_ends_e0_duplicates_bounds | PASS |
| hidden_interior_rejected | PASS |
| preflight | PASS |
| targeted_regression | PASS |
| unit_tests | PASS |
| unresolved_missing_identity_rejected | PASS |

- Célzott rögzített fejű regresszió (547 értékelés, 51.6 s): JOINT actuator (all cases) = 0, JOINT clearance (sliver) = 10, POSE actuator (pockets) = 13, POSE clearance (sliver) = 13, requalified_331 NDV = 331, ties CLEARANCE (both rules) = 146; státuszeltérés 0; = 02.7.6B rekord: True; max |Δ min. tartalék| 1.119e-13 mm.
- Átvétel: 31 02.7.6B lépcsőeset (X/Y/Z/szimultán, JOINT + POSE) – státusz, igazolások, flag-bitek, szegmens-ID, igazolt és megfigyelt tartalék bitazonos; `profile_mismatch` kihagyva (az adapter mindig a motor identitását bélyegzi; az idegen identitást a szerkezeti ellenőrzés utasítja el).
- `hidden_interior_clearance`: közvetlen → REJECTED (CLEARANCE_VIOLATION); beágyazva (emelt vég – rejtett szegmens – emelt vég) → REJECTED (['NO_DETECTED_VIOLATION', 'CLEARANCE_VIOLATION', 'NO_DETECTED_VIOLATION']); elitbe: [False, 'NOT_FEASIBLE'].
- UNRESOLVED / hiányzó geometria / identitás: POSE ±180° → UNRESOLVED; szigorú hiányzó-geometria mód → UNRESOLVED (ugyanaz alapból: FEASIBLE_MODEL); hibás identitás → STRUCTURE:IDENTITY_MISMATCH; egyik sem került elitbe.
- Kötött végek / E = 0 / határok / duplikátum: vég 1e-6 mm-rel elmozdítva → STRUCTURE:ENDPOINT_CHANGED; E = 0,1 → STRUCTURE:CONTEXT_CHANGED,NOT_E0_TRAVEL; 13 waypoint → STRUCTURE:TOO_MANY_WAYPOINTS; X = 430 → AXIS_LIMIT; ismételt jelölt → [False, 'DUPLICATE'].
- Egységtesztek (`test_evolve_path.py`): Ran 20 tests in 26.986s, kód 0.

## 6. II. kapu – evolúciós működés (20 és 100 jelölt)

**PASS**

| Feladat | Futás | Eredmény | Megállás | Gen. | Jelölt | Szegmens | Cache-hit | F baseline → best | Elit | Friss ell. |
|---|---|---|---|---|---|---|---|---|---|---|
| P1_hidden_interior | 100_parallel | IMPROVED | CANDIDATE_BUDGET | 13 | 100 | 162 | 41 | 1.5616 → 1.2280 | 3 | PASS |
| P1_hidden_interior | 100_serial | IMPROVED | CANDIDATE_BUDGET | 13 | 100 | 162 | 41 | 1.5616 → 1.2280 | 3 | PASS |
| P1_hidden_interior | 20 | IMPROVED | CANDIDATE_BUDGET | 3 | 20 | 34 | 12 | 1.5616 → 1.4534 | 4 | PASS |
| P2_diagonal_tilt | 100_parallel | IMPROVED | CANDIDATE_BUDGET | 13 | 100 | 157 | 29 | 1.5467 → 1.2954 | 16 | PASS |
| P2_diagonal_tilt | 100_serial | IMPROVED | CANDIDATE_BUDGET | 13 | 100 | 157 | 29 | 1.5467 → 1.2954 | 16 | PASS |
| P2_diagonal_tilt | 20 | IMPROVED | CANDIDATE_BUDGET | 3 | 20 | 35 | 12 | 1.5467 → 1.3531 | 5 | PASS |
| P3_cross_tilt | 100_parallel | IMPROVED | CANDIDATE_BUDGET | 13 | 100 | 155 | 30 | 1.5588 → 1.2165 | 10 | PASS |
| P3_cross_tilt | 100_serial | IMPROVED | CANDIDATE_BUDGET | 13 | 100 | 155 | 30 | 1.5588 → 1.2165 | 10 | PASS |
| P3_cross_tilt | 20 | IMPROVED | CANDIDATE_BUDGET | 3 | 20 | 33 | 13 | 1.5588 → 1.3068 | 4 | PASS |

| Feladat | soros = párhuzamos (3 folyamat) | operátorok |
|---|---|---|
| P1_hidden_interior | True | coord_step, crossover, delete, insert, merge, perturb, repair, shortcut, z_shift |
| P2_diagonal_tilt | True | coord_step, crossover, delete, insert, perturb, shortcut, z_shift |
| P3_cross_tilt | True | coord_step, crossover, delete, insert, perturb, shortcut, z_shift |

Ellenőrzött elemek (27): seed-validálás, best-monotonitás, elit ≤ 16, friss újraellenőrzés, nincs tartósan tárolt elutasított pálya, mutáció + keresztezés + shortcut használat, kötelező fájlok – hibás: nincs.

## 7. III. kapu – megbízhatóság és teljesítmény (≤ 500 jelölt)

**PASS**

| Elem | Eredmény |
|---|---|
| best_monotone | PASS |
| determinism (gate II serial = parallel) | PASS |
| elite_le_16 | PASS |
| final_runs_exit_0 | PASS |
| fresh_verification | PASS |
| full_regression | PASS |
| interrupt_resume_refusal | PASS |
| no_rejected_persisted | PASS |
| unit_tests (atomic save, cache invalidation) | PASS |
| verify | PASS |
| within_limits | PASS |

A felhasználó kérésére („sok generáció”) minden feladat három független RNG-seeddel futott; minden futás külön a 500 jelölt / 30 perc / patience 25 kereten belül, automatikus folytatás nélkül.

| Feladat | Seed | Eredmény | Megállás | Gen. | Jelölt | Szegmens | Fal s | Pálya/s | F baseline → best | Elit | Tárolt bájt | Friss ell. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1_hidden_interior | 20261126 | IMPROVED | CANDIDATE_BUDGET | 59 | 500 | 736 | 177.6 | 2.81 | 1.5616 → 1.2104 | 15 | 209847 | PASS |
| P1_hidden_interior | 271828 | IMPROVED | CANDIDATE_BUDGET | 61 | 500 | 668 | 124.2 | 4.03 | 1.5616 → 1.2195 | 12 | 191412 | PASS |
| P1_hidden_interior | 314159 | IMPROVED | PATIENCE_PLATEAU | 52 | 461 | 608 | 178.3 | 2.59 | 1.5616 → 1.1997 | 8 | 153511 | PASS |
| P2_diagonal_tilt | 20261126 | IMPROVED | CANDIDATE_BUDGET | 59 | 500 | 721 | 193.8 | 2.58 | 1.5467 → 1.1879 | 16 | 216657 | PASS |
| P2_diagonal_tilt | 271828 | IMPROVED | CANDIDATE_BUDGET | 59 | 500 | 682 | 138.5 | 3.61 | 1.5467 → 1.1725 | 16 | 217572 | PASS |
| P2_diagonal_tilt | 314159 | IMPROVED | CANDIDATE_BUDGET | 60 | 500 | 660 | 137.8 | 3.63 | 1.5467 → 1.1751 | 16 | 217294 | PASS |
| P3_cross_tilt | 20261126 | IMPROVED | CANDIDATE_BUDGET | 60 | 500 | 734 | 121.6 | 4.11 | 1.5588 → 1.0901 | 15 | 212197 | PASS |
| P3_cross_tilt | 271828 | IMPROVED | CANDIDATE_BUDGET | 58 | 500 | 676 | 173.7 | 2.88 | 1.5588 → 1.0615 | 9 | 167331 | PASS |
| P3_cross_tilt | 314159 | IMPROVED | CANDIDATE_BUDGET | 58 | 500 | 664 | 152.9 | 3.27 | 1.5588 → 1.0298 | 15 | 209262 | PASS |

**Célonkénti változás (baseline seed → best), végső futások:**

| Feladat | Seed | relatív fúvóka–asztal út (mm) | tengelyút (normált) | irányváltás (°) | waypointok | igazolt hézagtartalék (cap 1 mm) | aktuátormargó (cap 5 mm) |
|---|---|---|---|---|---|---|---|
| P1_hidden_interior | 20261126 | 388.32 → 359.09 (IMPROVED) | 1.25 → 0.97 (IMPROVED) | 183.34 → 2.87 (IMPROVED) | 2 → 1 (IMPROVED) | 0.39 → 1.00 (IMPROVED) | 1.00 → 1.00 (UNCHANGED) |
| P1_hidden_interior | 271828 | 388.32 → 359.07 (IMPROVED) | 1.25 → 0.99 (IMPROVED) | 183.34 → 3.76 (IMPROVED) | 2 → 1 (IMPROVED) | 0.39 → 1.00 (IMPROVED) | 1.00 → 1.00 (UNCHANGED) |
| P1_hidden_interior | 314159 | 388.32 → 359.09 (IMPROVED) | 1.25 → 0.95 (IMPROVED) | 183.34 → 1.80 (IMPROVED) | 2 → 1 (IMPROVED) | 0.39 → 1.00 (IMPROVED) | 1.00 → 1.00 (UNCHANGED) |
| P2_diagonal_tilt | 20261126 | 413.22 → 374.56 (IMPROVED) | 1.76 → 1.39 (IMPROVED) | 183.33 → 12.37 (IMPROVED) | 2 → 1 (IMPROVED) | 0.38 → 1.00 (IMPROVED) | 2.50 → 2.50 (UNCHANGED) |
| P2_diagonal_tilt | 271828 | 413.22 → 374.31 (IMPROVED) | 1.76 → 1.36 (IMPROVED) | 183.33 → 3.29 (IMPROVED) | 2 → 1 (IMPROVED) | 0.38 → 1.00 (IMPROVED) | 2.50 → 2.50 (UNCHANGED) |
| P2_diagonal_tilt | 314159 | 413.22 → 374.32 (IMPROVED) | 1.76 → 1.37 (IMPROVED) | 183.33 → 3.47 (IMPROVED) | 2 → 1 (IMPROVED) | 0.38 → 1.00 (IMPROVED) | 2.50 → 2.50 (UNCHANGED) |
| P3_cross_tilt | 20261126 | 233.99 → 194.85 (IMPROVED) | 1.05 → 0.65 (IMPROVED) | 182.06 → 9.98 (IMPROVED) | 2 → 1 (IMPROVED) | 0.31 → 0.41 (IMPROVED) | 2.00 → 2.00 (UNCHANGED) |
| P3_cross_tilt | 271828 | 233.99 → 194.73 (IMPROVED) | 1.05 → 0.71 (IMPROVED) | 182.06 → 3.57 (IMPROVED) | 2 → 1 (IMPROVED) | 0.31 → 0.96 (IMPROVED) | 2.00 → 2.00 (UNCHANGED) |
| P3_cross_tilt | 314159 | 233.99 → 194.73 (IMPROVED) | 1.05 → 0.65 (IMPROVED) | 182.06 → 3.15 (IMPROVED) | 2 → 1 (IMPROVED) | 0.31 → 0.99 (IMPROVED) | 2.00 → 2.00 (UNCHANGED) |

**Teljesítmény (futásonként, metrics.json):**

| Feladat | Seed | Szegm./s | Cache-hit arány | CPU fő/gyerek s | RSS fő/gyerek MB | Elutasítás státusz szerint |
|---|---|---|---|---|---|---|
| P1_hidden_interior | 20261126 | 4.14 | 0.154 | 15.3 / 0.0 | 50.4 / 0.0 | CLEARANCE_VIOLATION: 60, DUPLICATE_OR_CACHED: 116, FEASIBLE_NOT_ADMITTED: 249, INTERSECTION: 5 |
| P1_hidden_interior | 271828 | 5.38 | 0.163 | 12.7 / 0.0 | 51.4 / 0.0 | CLEARANCE_VIOLATION: 29, DUPLICATE_OR_CACHED: 147, FEASIBLE_NOT_ADMITTED: 250, INTERSECTION: 3 |
| P1_hidden_interior | 314159 | 3.41 | 0.198 | 13.0 / 0.0 | 50.2 / 0.0 | CLEARANCE_VIOLATION: 74, DUPLICATE_OR_CACHED: 128, FEASIBLE_NOT_ADMITTED: 219, INTERSECTION: 6 |
| P2_diagonal_tilt | 20261126 | 3.72 | 0.154 | 23.0 / 0.0 | 51.3 / 0.0 | CLEARANCE_VIOLATION: 66, DUPLICATE_OR_CACHED: 115, FEASIBLE_NOT_ADMITTED: 224, INTERSECTION: 1 |
| P2_diagonal_tilt | 271828 | 4.92 | 0.178 | 15.1 / 0.0 | 50.0 / 0.0 | CLEARANCE_VIOLATION: 64, DUPLICATE_OR_CACHED: 135, FEASIBLE_NOT_ADMITTED: 228, INTERSECTION: 3 |
| P2_diagonal_tilt | 314159 | 4.79 | 0.188 | 16.7 / 0.0 | 49.7 / 0.0 | CLEARANCE_VIOLATION: 50, DUPLICATE_OR_CACHED: 144, FEASIBLE_NOT_ADMITTED: 237, INTERSECTION: 4 |
| P3_cross_tilt | 20261126 | 6.04 | 0.148 | 15.2 / 0.0 | 50.3 / 0.0 | CLEARANCE_VIOLATION: 53, DUPLICATE_OR_CACHED: 109, FEASIBLE_NOT_ADMITTED: 222, INTERSECTION: 4 |
| P3_cross_tilt | 271828 | 3.89 | 0.144 | 14.6 / 0.0 | 51.4 / 0.0 | CLEARANCE_VIOLATION: 63, DUPLICATE_OR_CACHED: 142, FEASIBLE_NOT_ADMITTED: 197, INTERSECTION: 6 |
| P3_cross_tilt | 314159 | 4.34 | 0.182 | 22.0 / 0.0 | 50.9 / 0.0 | CLEARANCE_VIOLATION: 67, DUPLICATE_OR_CACHED: 147, FEASIBLE_NOT_ADMITTED: 219, INTERSECTION: 5 |

**Best-so-far idősor (F, generációnként; minden 5. generáció):**

- P1_hidden_interior s20261126: 0:1.5616 5:1.4534 10:1.3260 15:1.2280 20:1.2175 25:1.2175 30:1.2139 35:1.2139 40:1.2139 45:1.2131 50:1.2128 55:1.2104 59:1.2104
- P1_hidden_interior s271828: 0:1.5616 5:1.3839 10:1.3050 15:1.2806 20:1.2684 25:1.2684 30:1.2640 35:1.2492 40:1.2394 45:1.2246 50:1.2231 55:1.2231 60:1.2195 61:1.2195
- P1_hidden_interior s314159: 0:1.5616 5:1.3279 10:1.2100 15:1.2063 20:1.2010 25:1.2003 30:1.1997 35:1.1997 40:1.1997 45:1.1997 50:1.1997 52:1.1997
- P2_diagonal_tilt s20261126: 0:1.5467 5:1.3531 10:1.2954 15:1.2954 20:1.1979 25:1.1979 30:1.1979 35:1.1979 40:1.1979 45:1.1893 50:1.1879 55:1.1879 59:1.1879
- P2_diagonal_tilt s271828: 0:1.5467 5:1.3447 10:1.1861 15:1.1809 20:1.1802 25:1.1763 30:1.1763 35:1.1734 40:1.1734 45:1.1734 50:1.1734 55:1.1725 59:1.1725
- P2_diagonal_tilt s314159: 0:1.5467 5:1.2931 10:1.1922 15:1.1814 20:1.1765 25:1.1764 30:1.1764 35:1.1751 40:1.1751 45:1.1751 50:1.1751 55:1.1751 60:1.1751
- P3_cross_tilt s20261126: 0:1.5588 5:1.3068 10:1.2521 15:1.2140 20:1.1915 25:1.1488 30:1.1428 35:1.1409 40:1.1264 45:1.0955 50:1.0947 55:1.0901 60:1.0901
- P3_cross_tilt s271828: 0:1.5588 5:1.2132 10:1.1831 15:1.1327 20:1.0896 25:1.0896 30:1.0896 35:1.0896 40:1.0873 45:1.0804 50:1.0695 55:1.0615 58:1.0615
- P3_cross_tilt s314159: 0:1.5588 5:1.1668 10:1.1318 15:1.0366 20:1.0366 25:1.0315 30:1.0315 35:1.0315 40:1.0315 45:1.0315 50:1.0298 55:1.0298 58:1.0298

**Legjobb végleges pályák (feladatonként a legkisebb F):**

- P1_hidden_interior (seed 314159, `pc-30c8bc1075fd41f9ae7e7843`, F 1.1997, futás `headless_results/evolve_02a/c69fab729cff2435e904/ev2a-954e029c9d109b59b48f`):

```
start [30.0, 200.0, 20.0, 8.0, 14.0]
  wp  [216.283, 200.272, 19.7, 19.014, 14.93]
goal  [390.0, 200.0, 8.0, 20.0, 14.0]
```

- P2_diagonal_tilt (seed 271828, `pc-8c51efc17cd33d9ad102010b`, F 1.1725, futás `headless_results/evolve_02a/c69fab729cff2435e904/ev2a-a09ff4bde5bd62c1051f`):

```
start [372.4, 360.8, 9.9, 14.6, 17.2]
  wp  [182.071, 156.626, 27.67, 14.195, 17.769]
goal  [115.8, 87.2, 27.3, 9.5, 12.8]
```

- P3_cross_tilt (seed 314159, `pc-bc2c0dc65d3dfb21c30a90d5`, F 1.0298, futás `headless_results/evolve_02a/c69fab729cff2435e904/ev2a-404ae1c7a7633561e373`):

```
start [275.7, 269.7, 9.0, 27.3, 12.4]
  wp  [199.846, 248.992, 16.52, 24.066, 16.201]
goal  [88.6, 213.7, 21.3, 24.9, 15.2]
```

**Megszakítás / folytatás: PASS** – SIGINT a(z) 3. generációnál → kód 130, checkpoint `INTERRUPTED` (complete = False); idegen gépazonosító → kód 3; módosított cél-súly → 3; POSE szabály → 3 (mindhárom elutasítva, a checkpoint érintetlen: True); folytatás → kód 0; a folytatott futás elitje, legjobbja és F-idősora azonos a megszakítás nélkülivel: True. a szegmens-cache csak RAM-ban él, ezért a folytatás után a cache_hits / segment_evaluations eltérhet; az elit, a legjobb és az F-idősor azonos.

**Teljes projektregresszió** (`scripts/run_tests.py` csomagonként, kilépési kóddal):

| Csomag | Kód | Futás |
|---|---|---|
| gui | 0 | Ran 74 tests in 72.358s |
| learning | 0 | Ran 94 tests in 43.319s |
| machine | 0 | Ran 325 tests in 517.527s |
| pipeline | 0 | Ran 154 tests in 80.686s |
| render | 0 | Ran 6 tests in 0.107s |

Forrásfa a futás alatt változatlan: True; könyvtár `headless_results/evolve_02a/c69fab729cff2435e904/tests_20261125T223848Z`. A `learning` csomag a 20 új EVOLVE-02A teszttel bővült; a többi csomag tesztszáma a 02.7.6B-hez képest változatlan.

**Változatlansági ellenőrzés (VERIFY):** api: PASS, b6_evidence_unchanged: PASS, engine_sha256_equals_6b: PASS, geometry_a_baseline: PASS, inspected_sources_exist: PASS, instructions_complete: PASS, klipper_unchanged_since_6b: PASS, klipper_unchanged_since_preflight: PASS, machine_fingerprint: PASS, motion_5d_sources_unchanged_since_6b: PASS, no_other_source_changed_since_preflight: PASS, profile_sha256: PASS, protected_unchanged_since_6b: PASS. Megváltozott egyéb forrás: nincs.

## 8. Korlátok és nyitott tételek

- A relatív pályahossz poligon-közelítés (64 lépés/szegmens; alsó közelítés), rangsoroláshoz egységes szabállyal; nem tanúsított mennyiség.
- Az irányváltás- és tengelyút-célok geometriai simasági/bonyolultsági proxyk; sebesség, gyorsulás, rántás, lépésvesztés, szinkronizáció nincs igazolva.
- A `slack_capped_mm` a 02.7.6B adaptív alsó korlátja; azonos beállításokkal mért, 1 mm-nél levágott, kis súlyú cél – a numerikus bizonyítási szorosság nem kap korlátlan jutalmat.
- A szegmens-cache RAM-ban él, ezért folytatás után a `cache_hits` / `segment_evaluations` számláló eltérhet; a keresés eredménye nem.
- A falióra-korlát természeténél fogva nem determinisztikus megállási ok; a determinizmus-próbák jelöltkerettel állnak meg.
- Hiányzó gépalkatrészek (vázoszlopok, 3 Z-kocsi, 3 teleszkóp), a valódi fejkocsi, a híd végtámaszai, a munkadarab geometriája: nincs modellezve / nincs tanúsítva.
- `POSE_LINEAR_5D` kampány nem futott (csak az elutasítási teszt); a két szabály eredményei nem hasonlíthatók azonosként.

## 9. Folytatásra kész API

```python
from core.learning import evolve_path as ep
from core.machine import motion_5d as m5
eng = m5.engine_for()                                  # egy motor / folyamat
prob = ep.PathProblem('név', start_q, goal_q, seeds=(wp_lista, ...))   # E = 0 TRAVEL
cfg = ep.default_run_config('név', seed=…, candidate_budget=≤500)
opt = ep.Optimizer(eng, prob, cfg, ep.PoolEvaluator(eng, 3))  # vagy SerialEvaluator
recs, feas = opt.baseline()                            # seedek + közvetlen mozgás ellenőrzése
cfg['objective']['normalisation'] = ep.baseline_normalisation(feas, prob.max_waypoints)[2]
opt.start(feas)                                        # NO_FEASIBLE_SEED, ha üres
while opt.stop_check(wall_s, stop_flag) is None and opt.step(): ...
opt.state() / opt.load_state(st) / opt.compatible(st)  # checkpoint
```

Headless: `python3 scripts/evolve_02a.py run --problem P1_hidden_interior --budget 100 --processes 3 [--resume]`; kapuk: `preflight`, `gate1`, `gate2`, `interrupt`, `final`, `tests`, `gate3`, `report`.

## 10. Fájlok

Új: `versions/v2.0.11/source/core/learning/evolve_path.py`, `versions/v2.0.11/source/core/learning/evolve_operators.py`, `versions/v2.0.11/source/core/learning/test_evolve_path.py`, `scripts/evolve_02a.py`, `scripts/evolve_02a_report.py`. Más forrásfájl nem változott.

Kimenet: `headless_results/evolve_02a/c69fab729cff2435e904/` – `PREFLIGHT.json`, `gates/` (gate1, gate2, interrupt, final_runs, full_regression, VERIFY, gate3), futásonként `<run_id>/` a kötelező fájlokkal (BASELINE, run_config, elite_paths, best_path, progress_summary, metrics, checkpoint, verification, EVOLVE-02A_REPORT.md).

**A munka itt megáll.** EVOLVE-02B és PATH-POST-01 nem indult; Git-commit nem készült.
