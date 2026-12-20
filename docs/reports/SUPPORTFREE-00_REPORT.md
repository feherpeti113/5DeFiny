# SUPPORTFREE-00 – Architektúra- és függőségi audit

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `a964bdf53374491d0c3baadadefc3285d404700e` (tag `math-01-16`) + nem véglegesített munkafa · 2026-12-02
**Mód:** `READ_ONLY`. Forrás-, teszt- és konfigurációmódosítás nem történt, nem volt commit, tag vagy stage. Gépmozgás és G-code nem készült.
**Feladat:** [SUPPORTFREE-00.md](../../SUPPORTFREE-00.md)
**Bizonyítékok:** [`headless_results/supportfree_00/`](../../headless_results/supportfree_00/)
**Mátrix:** [SUPPORTFREE-00_MATRIX.csv](SUPPORTFREE-00_MATRIX.csv) (42 sor, soronként forrás-, hívó- és tesztreferenciával)

## Eredmény

Két külön értékelés, egymásból nem következnek:

| Értékelés | Állapot | Indok |
|---|---|---|
| **Audit teljessége** | **PARTIAL** | A kanonikus P01–P36 folyamatdefiníciók nem találhatók (2. fejezet). A megfeleltetés ezért ideiglenes: saját `SF-01…SF-42` azonosítók, `canonical_id = UNRESOLVED`. A hatókör többi eleme elkészült: aktív bázis, tényleges futási utak, bizonyítékmátrix, függőségi gráf, hiányzó láncszemek, ellentmondások, kockázatok és a következő feladat. |
| **SUPPORTFREE gyártási készenlét** | **BLOCKED** | Gépi kód exportja nincs (SF-40). Időtörvény nincs, mert a profilban nincsenek sebesség-, gyorsulás- és jerk-adatok (SF-35). Túlnyúlási vagy áthidalási elfogadási kritérium nincs, és ehhez felhasználói döntés kell (SF-23). Fizikai minősítés `NOT_QUALIFIED` (SF-42). |

**Fő megállapítások (tények):**

1. **A termékből nem érhető el STL → lerakás → export lánc.** A GUI az STL-t betölti, referenciasíkos metszeteket mutat és a kalibrációs kockára pályát generál. A headless belépési pont pózszimulátor. A friss futás módja `generate_5d_machine_states` volt, az STL csak a fúvókacsúcs magasságellenőrzéséhez kellett. Lerakási modellt egyik sem hív, exportot egyik sem ad.
2. **Két különálló, szkriptből hajtott lánc van, és egyik sem ér el exportig.**
   - **A-lánc (planáris):** PATH-BRIDGE → EVOLVE-03 / M17 → PATH-POST IR.
   - **B-lánc (nem síkbeli):** M18 → M19 → M20. Ennek a kimenete nem kerül IR-be.
   - Mindkét lánc moduljai saját szerződésük szerint opt-in könyvtárak, élő hívó nélkül (`ISOLATED`).
3. **A korábban lerakott anyagon való megtámasztást csak a B-lánc vizsgálja.** Ez az M19 `FULL_BOTTOM_FACE_COVER_V1` szabálya, és csak azonos foltban és azonos rétegszinten, pontos fedéssel működik. Az A-lánc csak az asztalt fogadja el támasznak, a 2. rétegtől `SUPPORT_SURFACE_REQUIRED` az eredmény. A friss teszt ezt igazolta.
4. **A generációs optimalizálás megvalósítható lerakást értékel, de csak egyrétegű tervet.** Az EVOLVE-03 minden jelöltnél újraépíti és időrendben újraértékeli az E>0 programot, a lerakás tehát kemény feltétel. Csak az első, asztalon fekvő réteget kezeli (`layer_indices=(0,)`), és csak a varratok változhatnak (az M17-ben a sorrend is). Támasz-, orientáció- vagy térfogatcél nincs.
5. **Nincs** támaszigény-elemzés (SF-05), adaptív orientációjelölt-képzés (SF-06/SF-08 csak kézi preset vagy explicit mező), visszafelé ható támaszfüggőség (SF-25), térfogati teljesség (SF-27), szimultán E>0 ötengelyes lerakás (SF-31) és időtörvény (SF-35).
6. **A növekvő munkadarabbal való ütközés csak álló vagy eltolódó asztalra bizonyított.** Forgó asztal és lerakott anyag együtt `UNRESOLVED`. Az anyag és a váz, kocsik, teleszkópok közti viszonyt egyik lánc sem értékeli.
7. **A mátrix összesítése:**
   - megvalósítás: 21 `IMPLEMENTED`, 11 `PARTIAL`, 10 `MISSING`;
   - bekötés: 12 `INTEGRATED`, 20 `ISOLATED`, 10 nem értelmezhető (hiányzó funkció);
   - ellenőrzés: 27 `VERIFIED` (friss célzott futás), 15 `NOT_VERIFIED` (ebből 10 hiányzó funkció, 5 létező, de ebben az auditban nem tesztelt: SF-14, SF-18, SF-32, SF-34, SF-37);
   - `BLOCKED`: 5 sor.

## 1. Aktív bázis

| Tétel | Érték | Forrás |
|---|---|---|
| Aktív verzió | `2.0.12` (a `VERSION` fájlból); az önálló forrás a [`versions/v2.0.12/source`](../../versions/v2.0.12/source) | [README](../../README.md#L1) |
| Git | HEAD `a964bdf…` = tag `math-01-16`, ág `evolve-03`, az index üres. `git status --short` könyvtár-összevonással: 48 `M`, 7 `D`, 65 `??`. | [snapshot_pre.json](../../headless_results/supportfree_00/snapshot_pre.json) |
| Változás az utolsó feladat óta | A `versions/v2.0.12/source`, `scripts/`, `tests/` és `fiveaxis_headless.py` alatt egyetlen fájl sem újabb a TEST-MIGRATE-01-FIX-01 riportnál (egy `.DS_Store` kivételével). | `find -newer` (2. szakasz) |
| Forrásmanifest | 259 fájl (v2.0.12, scripts, tests, gyökér `core/`, belépési pontok), `manifest_sha256 = 8c08a700…`. A záró ellenőrzés a 11. fejezetben van. | [snapshot_pre.json](../../headless_results/supportfree_00/snapshot_pre.json) |
| Belépési pontok | `main.py` → `MainWindow` (GUI); `fiveaxis_headless.py` (pózszimuláció); `sphere_fast_calibration.py`; `export_source.py` (forráscsomagolás, nem gépi export) | [main.py](../../main.py), [headless](../../fiveaxis_headless.py#L889) |
| Kanonikus gépprofil | `config-v1.2`: `DEFAULT_PROFILE` és a feloldás (explicit → környezeti változó → alapérték). A friss próba környezeti változó nélkül `("config-v1.2", "default")`-ot adott. Gépujjlenyomat `c69fab729cff2435e904`, `engine_sha256 = b1d8b390…` | [machine_profiles.py:48](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L48), [baseline_probe.json](../../headless_results/supportfree_00/baseline_probe.json) |
| Interpreter | `.venv-dev`, CPython 3.9.6 | – |

**A munkafa tartalma.** A B-lánc moduljai (`nonplanar_layers.py`, `nonplanar_deposition.py`, `nonplanar_motion.py`, `global_route.py`) és a hozzájuk tartozó tesztek nem követett (`??`) fájlok. Az M16B, az EXFIX-01 és a SOURCE-FIX-01 forrásváltozásai sincsenek véglegesítve. A CHECKPOINT-04 nincs lezárva. Minden állítás erre a munkafára vonatkozik, nem a `math-01-16` tagre.

## 2. A kanonikus P01–P36 definíciók keresése

| Hely | Módszer | Eredmény |
|---|---|---|
| Munkafa (szöveges fájlok) | `grep -E '\bP(0[1-9]\|[12][0-9]\|3[0-6])\b'` (a `headless_results`, `learning_db`, `logs` nélkül) | Csak a [SUPPORTFREE-00.md](../../SUPPORTFREE-00.md) és egy nem kapcsolódó baseline-szkript találat |
| `headless_results`, `learning_db`, `logs` | ugyanaz a minta | Csak a TASK-02.7.6B.0 nyitott hibalistája (nem folyamatdefiníció) |
| Git-előzmény, minden ref | `git log --all -S P36`, majd `git grep` a találati commitokban | Csak bináris találat (`*.sqlite`, `*.fxcb`) |
| Második munkafa (`agents/szeletelo-app-fejlesztes`, `fa517ef`) | `git grep` | Ugyanazok a nem kapcsolódó fájlok |
| A felhasználó Google Drive-ja | teljes szöveges keresés (`SUPPORTFREE`, illetve `P01` és `P36`) | Nincs találat |

**Következmény.** A beillesztett terv szerint a P01–P36 felosztás egy másik beszélgetésben készült, és ott a v2.0.12 forrás nem volt elérhető. Ebben a repóban nincs meg. A mátrix ezért **ideiglenes**: a sorok `SF-xx` azonosítót kaptak, a `canonical_id` mindenhol `UNRESOLVED`, és egyetlen `SF` sem állítja magáról, hogy egy P-azonosítónak felel meg. Ha a definíciók megérkeznek, az `SF → P` újrafeleltetés táblaművelet. A forrás-, hívó- és tesztreferenciák ettől nem változnak.

**Névütközés.** A [check.md](logics/check.md) `P`, `P1` (PATH-BRIDGE-01C), `P2` (PATH-POST-01) és `PR` azonosítói kapuk, nem a P01–P36 folyamatok. Ezeket nem szabad összekeverni.

## 3. Tényleges futási utak

### 3.1 Termék (élő)

| Út | Mit csinál az STL-lel | Kimenet | Bizonyíték |
|---|---|---|---|
| GUI (`main.py` → `MainWindow`) | `ModelJob` → `load_stl` → `ReferencePlanePreview`: S0/S1/S2 referenciametszetek, „csak vizuális validáció” | Metszeti nézetek, PNG/JSON export a nézetből, a GUI-kocka mintapályája (`generate_mesh_raster_segments`: perem + kígyóvonalas infill) | [model_jobs.py:29](../../versions/v2.0.12/source/core/ui/model_jobs.py#L29), [reference_layer_sequence.py:1](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py#L1), [calibration.py:216](../../versions/v2.0.12/source/core/machine/calibration.py#L216) |
| Headless (`fiveaxis_headless.py`) | Csak `STLHeightIndex`: a fúvókacsúcs és az STL magasságvetületének összevetése | Póz-CSV és összesítő JSON. Nincs pálya, nincs E. | [headless_smoke.log](../../headless_results/supportfree_00/headless_smoke.log): 20 póz, 14 kinematikailag OK, 0 ütközés, `profil=config-v1.2` |

A GUI és a headless nem hív lerakási modellt (`deposition_*`, `nonplanar_*`), optimalizálót vagy PATH-POST-ot. Az ARCHITECTURE.md is rögzíti: „Közvetlen G-code- vagy Klipper-export nincs az aktív felületben” ([ARCHITECTURE.md:57](../ARCHITECTURE.md#L57)).

### 3.2 A-lánc – planáris lerakás (szkriptből hajtott, `ISOLATED`)

`STL → prepare_mesh → VIS-03 S0 sorozat → build_deposition_path → evaluate_deposition_path → EVOLVE-03 (varrat) / M17 (sorrend + varrat) → PATH-POST IR`

Szkriptek: [path_bridge_01b.py](../../scripts/path_bridge_01b.py), [path_bridge_01c.py](../../scripts/path_bridge_01c.py), [evolve_03.py](../../scripts/evolve_03.py), [task_math_17.py](../../scripts/task_math_17.py), [path_post_01.py](../../scripts/path_post_01.py).

- **Tartalom.** Nyers metszeti kontúrok; a szál középvonala az anyaghatáron fut. Inset és infill nincs.
- **Támasz.** Csak a modellezett asztallap ([`build_plate_support`](../../versions/v2.0.12/source/core/slicing/deposition_path.py#L518)), és csak pontosan `(0,0,1)` normálisú rétegre. Döntött rétegre `DIRECTIONAL_SUPPORT_UNPROVEN` az eredmény ([deposition_process.py:191](../../versions/v2.0.12/source/core/slicing/deposition_process.py#L191)), a 2. rétegtől `SUPPORT_SURFACE_REQUIRED`.
- **Kimenet.** `PATH_POST_01_IR_V1` (`not_gcode: true`). Ez az út vége.

### 3.3 B-lánc – nem síkbeli lerakás (szkriptből hajtott, `ISOLATED`)

`STL → M18 ProfileField (explicit) → build_sequence → M19 section_inset_paths + evaluate_plan → M20 bridge_plan`

Szkriptek: [task_math_18.py](../../scripts/task_math_18.py), [task_math_19.py](../../scripts/task_math_19.py), [task_math_20.py](../../scripts/task_math_20.py).

- **Tartalom.** Metszetenként egy M10-inset gyűrű, infill nincs.
- **Támasz.** Az M19 pontos alsólap-fedése elkötelezett korábbi szálakkal vagy deklarált asztallal, azonos foltban és szinten.
- **Mozgás.** Rögzített pózú szakaszok és tanúsított E=0 utazás.
- **Kimenet.** `BridgePlan` (`gcode: NOT_PRODUCED`). A PATH-POST nem fogadja (`SOURCE_PATHIR_VERSIONS = ('PATH_BRIDGE_01B_V1',)`, [path_post.py:57](../../versions/v2.0.12/source/core/slicing/path_post.py#L57)).

### 3.4 Archív és tervezett

- **Archív.** Az EVOLVE-02A/02B kampányfuttatók `versions/v2.0.11`-ről töltenek. A PATH-BRIDGE-01B archív kapuja a régi futtatót külön folyamatban hívja.
- **Tervezett (a [check.md](logics/check.md) szerint):**
  - `EXTRUSION-SYNC-01`, `PATH-REVALIDATE-01`: `PLANNED`;
  - F (teljes pályavalidálás), G (posztprocesszor és G-code), I: `WAITING`;
  - H (valós gépi validáció): `BLOCKED`.

### 3.5 Függetlenség

A SUPPORTFREE-láncok moduljai nem importálnak GUI-t (`ui`, PySide6, pyqtgraph, OpenGL). Az aktív forrásban és a szkriptekben nincs terhelési CSV-re, SolidWorks Simulationre vagy STRENGTH-re utaló hivatkozás (`grep`, 0 találat).

## 4. Bizonyítékmátrix (ideiglenes SF-01…SF-42)

**Jelmagyarázat:**

- **Megvalósítás:** `IMPLEMENTED` / `PARTIAL` / `MISSING`.
- **Bekötés:**
  - `INTEGRATED`: termékbelépési pontról (GUI vagy headless) elérhető, és ott fel is használják;
  - `ISOLATED`: csak feladatszkriptből vagy tesztből érhető el (a modulok saját szerződése: „opt-in, no live caller”);
  - `NOT_APPLICABLE`: a funkció hiányzik.
- **Elérés (CSV `reach`):** `PRODUCT_GUI`, `PRODUCT_HEADLESS`, `SCRIPT_CHAIN` (a 3.2/3.3 lánc része), `NONE`.
- **Ellenőrzés:**
  - `VERIFIED` csak akkor, ha a sorhoz rendelt összes tesztfájl ebben az auditban, a változatlan forráson frissen lefutott és sikeres volt;
  - régi PASS-riport egyedül nem elég;
  - a `VERIFIED` a teszt saját hatókörére szól, nem fizikai alkalmasságra.

| ID | Folyamat | Megv. | Bekötés | Ellenőrzés | Blokkoló |
|---|---|---|---|---|---|
| SF-01 | STL import and mesh preparation | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-02 | Model identity / fingerprint binding (MATH-03) | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-03 | Machine profile resolution and engine identity | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-04 | Model placement on the build plate | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-05 | Support-need / overhang analysis of the model (per layer or region) | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | – |
| SF-06 | Build-orientation / layer-orientation candidates (planar tilted layers) | `PARTIAL` | `INTEGRATED` | `VERIFIED` | – |
| SF-07 | Machine-reachable orientation feasibility map | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-08 | Nonplanar layer-surface field selection | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-09 | Region decomposition / partial layers with different orientations | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | – |
| SF-10 | Planar layer schedule (MATH-01) | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-11 | Reference-plane slicing and layer-sequence geometry validation (VIS-01/03) | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-12 | Nonplanar layer surfaces and exact sections (MATH-18) | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-13 | Contour topology: islands, holes, nesting (MATH-02) | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-14 | Slice cache and triangle Z-interval index (MATH-04, MATH-08) | `IMPLEMENTED` | `INTEGRATED` | `NOT_VERIFIED` | – |
| SF-15 | Perimeter inset (MATH-10) | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-16 | Infill generation (MATH-05) | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-17 | Seam selection (MATH-07 kernel; EVOLVE-03 seam DOF) | `IMPLEMENTED` | `INTEGRATED` | `VERIFIED` | – |
| SF-18 | Certified path subdivision and adaptive integration (MATH-13, MATH-12) | `IMPLEMENTED` | `ISOLATED` | `NOT_VERIFIED` | – |
| SF-19 | Layer-to-layer support proxy and geometry-preserving alignment (MATH-11/11B) | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-20 | Bead cross-section, volume and E (MATH-06 / RECTANGULAR_BEAD_V1) | `PARTIAL` | `INTEGRATED` | `VERIFIED` | – |
| SF-21 | Build-plate support declaration (layer on plate) | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-22 | Support by previously deposited material (bead on bead) | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-23 | Overhang tolerance / self-supporting and bridging acceptance | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | user decision: no measured/approved overhang or bridging threshold exists in the repository |
| SF-24 | Chronological material history / growing workpiece | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-25 | Backward support dependencies / support-derived ordering constraints | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | – |
| SF-26 | Deposition ordering within layers (MATH-17 route) | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-27 | Volume completeness (deposited material vs STL volume) | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | – |
| SF-28 | Contour -> 5D joint mapping (IK with FK round trip) | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-29 | Fixed-orientation deposition spans with certified follow bound | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-30 | Continuous machine-body certificate for travel and spans (02.7.6B) | `IMPLEMENTED` | `ISOLATED` | `VERIFIED` | – |
| SF-31 | Simultaneous five-axis deposition (E>0 with varying orientation) | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | SF-35 time law; SF-33 rotating-plate workpiece bound; M19 KNOT_TRANSITION law |
| SF-32 | Orientation interpolation and kinematic Jacobian (MATH-15, MATH-14) | `IMPLEMENTED` | `ISOLATED` | `NOT_VERIFIED` | – |
| SF-33 | Collision with the growing part during motion | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-34 | Pose-level machine collision and point evaluation (product) | `IMPLEMENTED` | `INTEGRATED` | `NOT_VERIFIED` | – |
| SF-35 | Time law: feed, velocity / acceleration / jerk, extrusion rate | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | machine profile has no velocity/acceleration/jerk/feed limits; needs measured or approved values |
| SF-36 | Generation optimisation evaluated on feasible deposition | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-37 | Learning persistence and generation continuation | `PARTIAL` | `ISOLATED` | `NOT_VERIFIED` | – |
| SF-38 | Whole-program validation record | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-39 | Lossless post-processing IR (PATH-POST-01) | `PARTIAL` | `ISOLATED` | `VERIFIED` | – |
| SF-40 | Machine-code export (G-code / Klipper) preserving validated motion and E | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | SF-35 time law; gate F full validation; controller semantics for Z1/Z2/Z3 + E not established |
| SF-41 | End-to-end orchestrator STL -> SUPPORTFREE -> export | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | – |
| SF-42 | Controller execution and physical qualification | `MISSING` | `NOT_APPLICABLE` | `NOT_VERIFIED` | physical measurements (check.md gate H BLOCKED by A6); out of software scope |

A forrásfájlok, szimbólumok és sorszámok, a hívók, a bemenetek és kimenetek, a tesztek és a hiányosságok soronként a [CSV](SUPPORTFREE-00_MATRIX.csv)-ben vannak.

## 5. A feladat kérdéseire adott válaszok

| Kérdés | Válasz | Bizonyíték |
|---|---|---|
| Figyelembe veszi-e a támaszvizsgálat a **korábban lerakott anyagot**? | **A-lánc: nem.** A 2. rétegtől `SUPPORT_SURFACE_REQUIRED`. **B-lánc: igen, korlátozottan.** Csak elkötelezett szál alsólap-fedése számít, azonos foltban és szinten, résztolerancia nélkül. | `test_second_layer_stops_honestly_without_a_bead_support_model` ([test_deposition_path.py:146](../../versions/v2.0.12/source/core/slicing/test_deposition_path.py#L146)); `test_supported_stack_without_reset_across_layers`, `test_overhang_and_gap_are_unsupported` ([test_nonplanar_deposition.py:238](../../tests/test_nonplanar_deposition.py#L238)); [nonplanar_deposition.py:629](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L629) |
| **Adaptív orientációjelöltek**? | **Nincsenek.** Az S0/S1/S2 felhasználói preset; az S2 determinisztikus ütemezés, „never claimed optimal”. Az M18 mezője explicit bemenet. A gépi orientációs térkép (SF-07) nincs a szeleteléshez kötve. | [reference_layer_sequence.py:159](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py#L159), [nonplanar_layers.py:212](../../versions/v2.0.12/source/core/slicing/nonplanar_layers.py#L212) |
| **Részleges rétegek**? | **A-lánc: nem.** Egybefüggő, egész rétegekből álló ablakkal dolgozik, és az első feloldatlan műveletnél megáll. **B-lánc:** szálanként fogad el, a terv állapota `PARTIAL` lehet. Részréteg-ütemezés (más orientációjú részterület) **nincs**. | [deposition_path.py:264](../../versions/v2.0.12/source/core/slicing/deposition_path.py#L264), [nonplanar_deposition.py:986](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L986) |
| **Visszafelé ható támaszfüggőség**? | **Nincs.** Csak előre halad: „current and future beads never support”. | `test_wrong_order_and_no_future_support` ([test_nonplanar_deposition.py:262](../../tests/test_nonplanar_deposition.py#L262)) |
| **Lerakási sorrend**? | **Részleges.** Az M17 a rétegen belüli kontúrsorrendet és a varratot optimalizálja; a precedencia a szigetek tartalmazásán alapul, nem a támaszon. A rétegsorrend rögzített. Az EVOLVE-03 csak varratot változtat. | [global_route.py:302](../../versions/v2.0.12/source/core/learning/global_route.py#L302) |
| **Térfogati teljesség**? | **Nincs.** Az M19 csak azt vizsgálja, hogy a prizma a metszet × szelet tartományon belül van. A `MODEL_EVALUATED_COMPLETE` időrendi teljességet jelent, nem térfogatot. A lerakási láncokban nincs infill. | [nonplanar_deposition.py:1060](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L1060), [deposition_path.py:612](../../versions/v2.0.12/source/core/slicing/deposition_path.py#L612) |
| **Folytonos gépmozgás**? | **Részleges.** Az E=0 utazás `JOINT_LINEAR_5D`, folytonos 02.7.6B tanúsítvánnyal. A lerakás csak rögzített pózú. A szimultán E>0 `UNRESOLVED (PLANNED)`, időtörvény nincs. | [motion_5d.py:790](../../versions/v2.0.12/source/core/machine/motion_5d.py#L790), [nonplanar_motion.py:628](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L628) |
| **Ütközés a növekvő munkadarabbal**? | **Részleges.** Álló vagy eltolódó asztalra kétféle elégséges bizonyítás van: sweep-AABB és `TIP_PLANE_SEPARATION_V1`. Forgó asztal és anyag együtt `UNRESOLVED`. Az anyag és a váz, kocsik, teleszkópok, asztal viszonya `NOT_EVALUATED`. | [nonplanar_motion.py:38](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L38) |
| A generációs optimalizálás **megvalósítható lerakást** értékel, nem csak E=0 utazást? | **Igen, de egyetlen rétegre.** Az EVOLVE-03 jelöltenként építi és értékeli az E>0 programot, a lerakás kemény feltétel. A tényleges futás csak a `layer_indices=(0,)` réteget és az asztaltámaszt használja ([evolve_03.py:170](../../scripts/evolve_03.py#L170)). Az EVOLVE-02A/B csak E=0 utazás. | [evolve_deposition.py:1](../../versions/v2.0.12/source/core/learning/evolve_deposition.py#L1), EVOLVE-03 riport, 148. sor |
| Az export **megőrzi** a validált mozgás- és extrúziós szemantikát? | **Gépi export nincs.** A PATH-POST IR a PATH-BRIDGE rekordot veszteségmentesen kódolja (friss teszt), az M20 tervet nem fogadja. | [path_post.py:57](../../versions/v2.0.12/source/core/slicing/path_post.py#L57) |

## 6. Függőségi gráf

Színek: zöld = megvalósítva és bekötve, kék = megvalósítva és izolált, sárga = részleges, piros = hiányzik, szürke szegély = `BLOCKED`.

```mermaid
flowchart LR
  subgraph IN[A · Bemenet]
    SF01[SF-01 STL import]:::ok --> SF02[SF-02 modellazonosság]:::ok
    SF03[SF-03 profil config-v1.2]:::ok
    SF04[SF-04 elhelyezés – csak eltolás]:::part
  end
  subgraph SFA[B · SUPPORTFREE elemzés]
    SF05[SF-05 támaszigény-térkép]:::miss
    SF06[SF-06 orientációjelöltek S0/S1/S2]:::part
    SF07[SF-07 gépi orientációs térkép]:::iso
    SF08[SF-08 nem síkbeli mező – explicit]:::part
    SF09[SF-09 régióbontás]:::miss
  end
  subgraph LY[C · Rétegek]
    SF11[SF-11 referenciasíkos sorozat]:::ok
    SF12[SF-12 M18 nem síkbeli rétegek]:::iso
  end
  subgraph DP[D/E · Pálya és lerakás]
    SF15[SF-15 inset M10]:::iso
    SF16[SF-16 infill M05]:::ok
    SF21[SF-21 asztaltámasz]:::iso
    SF22[SF-22 szál-a-szálon támasz]:::part
    SF23[SF-23 túlnyúlási kritérium]:::blk
    SF24[SF-24 anyagtörténet]:::iso
    SF25[SF-25 támaszfüggőségi gráf]:::miss
    SF26[SF-26 sorrend M17]:::part
    SF27[SF-27 térfogati teljesség]:::miss
  end
  subgraph MO[F · Gép és mozgás]
    SF28[SF-28 kontúr → 5D]:::iso
    SF29[SF-29 rögzített pózú szakasz]:::iso
    SF30[SF-30 folytonos géptanúsítvány]:::iso
    SF31[SF-31 szimultán E>0]:::blk
    SF33[SF-33 munkadarab-ütközés]:::part
    SF35[SF-35 időtörvény]:::blk
  end
  subgraph OPT[G · Optimalizálás]
    SF36[SF-36 EVOLVE-03 / M17]:::part
  end
  subgraph OUT[H · Validálás és export]
    SF38[SF-38 validációs rekord]:::part
    SF39[SF-39 PATH-POST IR]:::part
    SF40[SF-40 G-code / Klipper export]:::blk
    SF41[SF-41 STL→export orchestrátor]:::miss
  end
  SF02 --> SF11 & SF12
  SF01 --> SF05
  SF11 --> SF05
  SF12 --> SF05
  SF06 --> SF05
  SF08 --> SF12
  SF05 --> SF09 & SF23 & SF25
  SF07 -.nincs kötve.-> SF06
  SF11 --> SF21 --> SF24
  SF12 --> SF15 --> SF22
  SF24 --> SF22
  SF22 --> SF23
  SF22 --> SF25 --> SF26
  SF16 -.nincs kötve.-> SF27
  SF22 --> SF27
  SF03 --> SF28
  SF04 --> SF28 --> SF29 --> SF30
  SF24 --> SF33
  SF30 --> SF33
  SF29 --> SF36
  SF21 --> SF36
  SF26 --> SF36
  SF30 --> SF38
  SF33 --> SF38
  SF36 --> SF38 --> SF39 --> SF40
  SF35 --> SF31
  SF35 --> SF40
  SF40 --> SF41
  classDef ok fill:#d5efdf,stroke:#299764,color:#14532d
  classDef iso fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
  classDef part fill:#fdf0be,stroke:#d6a11e,color:#795400
  classDef miss fill:#fde2e2,stroke:#dc2626,color:#7f1d1d
  classDef blk fill:#fde2e2,stroke:#4b5563,stroke-width:3px,color:#7f1d1d
```

## 7. Hiányzó láncszemek, a cél-lánc sorrendjében

A cél-lánc: STL → SUPPORTFREE → generációs optimalizálás → ötengelyes extrúzió → validáció → export → fizikai nyomtatás.

| # | Hiányzó láncszem | Sor | Mi blokkolja vagy mitől függ |
|---|---|---|---|
| 1 | Régiószintű támaszigény-elemzés rétegsorozatra és orientációjelöltre | SF-05 | Nincs blokkoló. Újrahasznosítható: SF-11, SF-12, SF-13, SF-15, M19 támaszszemantika. |
| 2 | Támaszvezérelt orientációjelölt-képzés és -választás, géppel elérhetőséggel | SF-06, SF-07, SF-08, SF-04 | SF-05; SF-28 elérhetőség (a döntött pózok csak magasan érhetők el, MATH-20) |
| 3 | Túlnyúlási / áthidalási elfogadási kritérium | SF-23 | **BLOCKED**: felhasználói döntés kell (nincs mért vagy jóváhagyott érték) |
| 4 | Szál-a-szálon támasz a planáris A-láncban, vagy a planáris eset átvezetése a B-láncra (lapos mező) | SF-22 | SF-23 döntés (tolerancia); a két anyagtörténet egyesítése (SF-24) |
| 5 | Támaszfüggőségi gráf, támaszfüggő sorrend | SF-25, SF-26 | SF-05, SF-22 |
| 6 | Térfogati teljesség és infill a lerakási láncban | SF-27, SF-16 | SF-22, EXTRUSION-SYNC-01 (SF-20) |
| 7 | Többrétegű, támaszcélos generációs optimalizálás | SF-36 | 1–6 |
| 8 | Szimultán E>0 ötengelyes lerakás és forgó asztalos munkadarab-bizonyítás | SF-31, SF-33 | **BLOCKED** SF-35-ön; csomópont-átmenet törvénye |
| 9 | Időtörvény | SF-35 | **BLOCKED**: nincsenek dinamikai profiladatok |
| 10 | Egységes validációs rekord és IR a B-láncra; bizonyíték-újragenerálás | SF-38, SF-39 | PATH-REVALIDATE-01, `engine_sha256` újraalapozás |
| 11 | Gépi kód export | SF-40 | **BLOCKED** SF-35-ön és az F kapun |
| 12 | Egyetlen headless orchestrátor | SF-41 | 1–11 |
| 13 | Vezérlő és fizikai minősítés | SF-42 | **BLOCKED**: mérések (H kapu) |

## 8. Ellentmondások

1. **Profil-alapérték: az EXMATH-00 elavult.** Az EXMATH-00 szerint ([C01](EXMATH-00_CONFLICTS.csv)) a GUI és a CLI alapértéke `legacy`. Az EXFIX-01 óta az alapérték `config-v1.2`, ezt a friss próba is igazolta. A C01 sor elavult, de a riportot ez a feladat nem módosítja.
2. **Törölt hivatkozott fájl.** Az `ARCHITECTURAL_INVARIANTS.md` és további hat utasításfájl a munkafából törölve van (`git status`: `D`). A [check.md](logics/check.md) továbbra is erre a fájlra hivatkozik az AI-01…AI-05 elveknél. A tartalom a HEAD-ből visszaállítható; utoljára a `be68b55` commit módosította.
3. **Azonosító-névtér.** A check.md `P1`/`P2` kapui és a P01–P36 folyamatok két külön névteret alkotnak (2. fejezet).
4. **A „COMPLETE” jelentése.** A PATH-BRIDGE `MODEL_EVALUATED_COMPLETE` és a PATH-POST `complete` jelzője időrendi és rekordteljességet jelent, nem a modell térfogatának lefedését.
5. **30%-os túlnyúlás.** A GUI kijelzi a 30%-os túlnyúlási értéket (`nominal_overhang_mm`), de egyik lerakási modell sem alkalmazza („NOT applied”). Az M19 bármely, a margónál szélesebb fedetlen darabot elutasít.
6. **Párhuzamos szerződések:**
   - három varratforrás (M07, PATH-BRIDGE argmin, EVOLVE-03; AI-04);
   - két extrúziós szerződés (M06 és `RECTANGULAR_BEAD_V1`, EXTRUSION-SYNC-01);
   - két anyagtörténet (`WorkpieceModel` és M19 `_History`);
   - két rekordformátum (`PATH_BRIDGE_01B_V1` és `BridgePlan`).
7. **Bizonyíték-identitás.** Az `engine_sha256` most `b1d8b390…`. A tárolt EVOLVE-03, PATH-POST és M20 bizonyítékot a betöltők helyesen elutasítják, ezért nem folytatható. A MATH-03 előtti PATH-BRIDGE/POST bizonyíték `LEGACY_UNVERIFIABLE`.
8. **Elérhetőségi térkép elavulása.** Az ARCH-CLEAN-01 `module_reachability.csv` a 130 v2.0.12 fájlból 4-nél tér el a mostani hash-től: `global_route.py`, `reference_layer_sequence.py`, `reference_plane_preview.py` és egy GUI-teszt, a 22:44-es változtatások miatt. Az osztályait ezért csak hivatkozásként használtam, a hívókat újra ellenőriztem.
9. **Terv és kód eltérése.** A beillesztett terv egyetlen folytonos láncot ír le. A kódban két, egymástól független részlánc van, és egyik sem éri el az exportot.

## 9. Kockázatok

| Kockázat | Hatás | Kezelés (javaslat) |
|---|---|---|
| Az M19 pontos fedési szabálya és a csak körvonalas lerakás együtt azt adja, hogy a 0. réteg felett szinte minden nem függőleges fal `PARTIAL_SUPPORT` (MATH-19 riport) | Egy SUPPORTFREE célfüggvény tolerancia nélkül alig talál elfogadható megoldást | Az SF-23 kritériumot döntésre kell vinni. A régiószintű elemzés (SF-05) a toleranciát explicit, alapból 0 paraméterként kezelje. |
| A döntött pózok csak a lemez felett magasan érhetők el. Az S1 10°-os első rétege `ACTUATOR_LIMIT`. | Az ötengelyes támaszmentesítés a lemez közelében kinematikailag lehetetlen lehet | Az orientációválasztásba (SF-06) korán be kell vonni az elérhetőséget (SF-07, SF-28) |
| Nincs időtörvény | Biztonságos export nem készülhet | Dinamikai adatgyűjtés vagy jóváhagyott értékek, különálló feladatként (BLOCKED) |
| A munkafa nincs véglegesítve. Az M18–M20 és az M17 nem követett fájlok. | Egy erre épülő új feladat nem rögzített alapra kerül | A CHECKPOINT-04 lezárása, vagy kifejezett jóváhagyás az alapra (10. fejezet) |
| Párhuzamos szerződések (8/6. pont) | Eltérő igazságok ugyanarra a szálra | Egyesítés az integrációs mérföldkövön (EXTRUSION-SYNC-01, közös anyagtörténet) |
| Bizonyíték-identitás változik (8/7. pont) | Régi elitek és IR-ek nem tölthetők vissza | PATH-REVALIDATE-01 az export előtt |

## 10. Prioritizált feladatok és elfogadási kapuk (javaslat)

| Sorrend | Feladat | Előfeltétel | Elfogadási kapu (röviden) |
|---|---|---|---|
| **1 (ajánlott következő)** | **SUPPORTFREE-01 – régiószintű támaszigény-térkép** | lásd lent | lásd lent |
| 2 | SUPPORTFREE-02 – túlnyúlási / áthidalási kritérium paraméterezése | **BLOCKED**: felhasználói döntés a megengedett értékről | Explicit, identitásba kötött paraméter; 0-nál bitre azonos az M19 viselkedésével; nincs fizikai állítás |
| 3 | SUPPORTFREE-03 – többrétegű planáris lerakás szál-a-szálon támasszal | 1; döntés az A-lánc bővítéséről vagy a lapos mezős B-lánc használatáról | 2 rétegű toronyminta `MODEL_EVALUATED_COMPLETE`; a második réteg támasza elkötelezett szálakból bizonyított; a lapos M18 mezővel az A- és B-lánc azonos verdiktet ad |
| 4 | SUPPORTFREE-04 – támasz- és elérhetőségvezérelt orientációjelöltek | 1, 3 | Determinisztikus jelöltlista; jelöltenként SF-05 terület és SF-28 elérhetőség; nincs optimalitási állítás |
| 5 | SUPPORTFREE-05 – támaszfüggőségi gráf és sorrend | 1, 3 | DAG; minden elfogadott szál támaszforrása korábbi; az M17 precedencia kiegészítése; ellenőrző a meglévő M19 időrendre |
| 6 | SUPPORTFREE-06 – térfogati teljesség és infill a lerakási láncban | 3; EXTRUSION-SYNC-01 | Lefedettség, rés és többlet mérőszám független orákulummal |
| 7 | EVOLVE-04 – többrétegű, támaszcélos generáció | 3–6 | A célfüggvény a támasz- és térfogatmérő; a megvalósítható lerakás kemény feltétel marad |
| 8 | EXTRUSION-SYNC-01, PATH-REVALIDATE-01, közös IR a B-láncra | 3 | A meglévő `PLANNED` csomópontok kapui |
| 9 | Időtörvény, G-code export, fizikai minősítés | adatok és mérések | **BLOCKED** (SF-35, SF-40, SF-42) |

### A következő feladat: SUPPORTFREE-01 – régiószintű támaszigény-térkép (javaslat, nem kezdtem el)

**Miért ez (tények):**

- Az SF-05 `MISSING`, és minden további SUPPORTFREE-döntés erre épül: SF-06 orientációválasztás, SF-23 kritérium, SF-25 függőség, SF-36 célfüggvény.
- Nem blokkolja fizikai adat vagy időtörvény.
- Csak meglévő, frissen igazolt kernelekre épül (SF-11, SF-12, SF-13, SF-15, SF-22).

**Tartalom (javaslat):**

- **Bemenet.** Egy rétegsorozat:
  - VIS-03 S0/S1 (párhuzamos síkok), vagy M18 sorozat a foltonkénti XY paramétertérben;
  - modellazonosság;
  - explicit oldalirányú tolerancia, alapértéke 0 (így az M19 `FULL_BOTTOM_FACE_COVER_V1` régiószintű megfelelője, új fizikai küszöb nélkül).
- **Kimenet rétegenként:**
  - a nem alátámasztott tartomány: `R_k ∖ R_(k−1)` a k-adik réteg normálisa mentén vetítve;
  - a terület és szigetenkénti bontása;
  - ellenőrzött tanúpontok;
  - állapot: `SUPPORTED` / `UNSUPPORTED` / `UNRESOLVED`.
- **Speciális esetek.** S2 (nem párhuzamos síkok) és döntött első réteg: `UNRESOLVED`, illetve `NONPLANAR_FIRST_LAYER`, az M19 szerint.
- **Hatókör.** Opt-in, csak modellszintű. Nincs gépmozgás, nincs G-code, nincs alapértelmezés-változás.

**Előfeltételek:**
1. A CHECKPOINT-04 lezárása, vagy kifejezett felhasználói jóváhagyás, hogy a feladat a nem követett M18/M19 modulokra épülhet.
2. Döntés arról, hogy új függőség (például `shapely`) nem kerül be. Az aktív forrásban nincs általános, nem konvex poligon-különbség, csak az M19 konvex `_subtract`-ja ([nonplanar_deposition.py:367](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L367)). A javaslat: saját, pontos sweep/trapéz-felbontás, M05 `ScanRegion` páros-páratlan predikátummal.
3. Opcionális: a kanonikus P01–P36 definíciók, az újrafeleltetéshez.

**Érintett fájlok (javaslat):**

- Új: `versions/v2.0.12/source/core/slicing/support_need.py`, `tests/test_support_need.py` (child-protocol wrapper), `scripts/supportfree_01.py`, `docs/reports/SUPPORTFREE-01_REPORT.md`.
- Regiszterbejegyzés: `scripts/test_id_registry.json` (`changes`, `reviewed`).
- Csak olvasva vagy újrahasználva: `reference_layer_sequence.py`, `reference_plane_slicing.py`, `planar_contours.py`, `planar_infill.py`, `perimeter_offset.py`, `nonplanar_layers.py`, `nonplanar_deposition.py`, `mesh_identity.py`. Meglévő modul nem módosul.

**Célzott tesztek (a szűkített tesztelési szabály szerint):**

- az új `tests/test_support_need.py`;
- a közvetlenül újrahasznált kernelek wrapperei: `test_nonplanar_deposition`, `test_nonplanar_layers`, `test_reference_layer_sequence_active`, `test_planar_contour_topology`, `test_planar_infill`, `test_perimeter_offset`.
- A teljes regresszió nem kell, mert meglévő modul nem változik. Elhalasztva, és nem minősül PASS-nak.

**Elfogadási kapuk:**

- **G0 – bázis.** A forrásmanifest egyezik a lezárt CHECKPOINT-04-gyel vagy ezzel a snapshot-tal; az index üres.
- **G1 – szerződés.** Rögzítve:
  - a keretek (S0/S1: sík; M18: XY paramétertér);
  - a tartományszemantika (zárt, páros-páratlan, lyukak);
  - a tolerancia (alapérték 0);
  - az állapotok;
  - az identitás (mesh SHA, sequence ID, tolerancia, verzió).
- **G2 – pontosság.**
  - Analitikus fixture-ök: függőleges hasáb → 0; lépcsős perem → pontos terület; S0-ban fordított gúla → ismert gyűrűterület; ugyanez S1-ben → az analitikus érték.
  - Független orákulum (sűrű pontmintavétel páros-páratlan szabállyal, kis fixture-ön `Fraction`), relatív eltérés legfeljebb 1e-9.
  - Invariancia a kontúrsorrendre, a körüljárási irányra és a kezdőcsúcsra.
  - Minden tanúpont `R_k`-n belül és `R_(k−1)`-en kívül van.
- **G3 – M19 konzisztencia (egyirányú hangosság).**
  - Lapos mezős M18 sorozaton minden olyan M19 szál, amelynek alsó lapja a margónál szélesebben metszi a jelentett nem alátámasztott tartományt, nem kap `ACCEPTED` támaszt. Ilyen eltérés nem lehet.
  - Diagnosztika, nem hiba: azon szálak száma, amelyeket az M19 alátámasztott régióban utasít el (csak körvonalas lerakás).
- **G4 – megőrzés.**
  - Minden meglévő modul bájtra azonos.
  - A célzott tesztek és a negatív kontrollok sikeresek, 0 kihagyással.
  - A regiszter friss bejegyzést kap.
  - Nincs gépmozgás, G-code vagy fizikai állítás.
- **Megállás** a riport után.

## 11. Ellenőrzés: parancsok és eredmények

Interpreter: `.venv-dev/bin/python` (CPython 3.9.6). A `FIVEAXIS_MACHINE_PROFILE` változó minden futásnál eltávolítva, így az alapprofil érvényes.

### 11.1 Parancsok

| # | Parancs (a repó gyökeréből, ha nincs más jelölve) | Eredmény |
|---|---|---|
| 1 | Forrás-snapshot (inline `python3 -I`, SHA-256 a v2.0.12, `scripts`, `tests`, gyökér `core` és a belépési pontok fájljaira) | exit 0 → [snapshot_pre.json](../../headless_results/supportfree_00/snapshot_pre.json) |
| 2 | `cd versions/v2.0.12/source && env -u FIVEAXIS_MACHINE_PROFILE ../../../.venv-dev/bin/python -E -B -c '…'` (profilfeloldás, `engine_sha256`, gépidentitás, IR-verziók) | exit 0 → [baseline_probe.json](../../headless_results/supportfree_00/baseline_probe.json) |
| 3a | `env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B fiveaxis_headless.py --generate 20 --stl test.stl --summary-only --out …` | exit 1: `--summary-only` csak naplóvisszajátszásnál használható. Kezelői hiba, nem termékhiba; javítva megismételve. |
| 3b | ugyanez `--summary-only` nélkül, `--out headless_results/supportfree_00/headless_smoke` | exit 0: 20 póz, 14 kinematikailag OK, 0 ütközés, `profil=config-v1.2`, mód `generate_5d_machine_states` → [headless_smoke.log](../../headless_results/supportfree_00/headless_smoke.log) |
| 4 | `.venv-dev/bin/python -B scripts/run_tests.py --out headless_results/supportfree_00/targeted_run --suite-timeout 2400 --select …` (26 fájl, lásd 11.2) | exit 0, `SUBSET_COMPLETED` mindhárom érintett suite-ra, 2026-12-02 11:38:54–11:46:18 UTC → [run_manifest.json](../../headless_results/supportfree_00/targeted_run/run_manifest.json) |
| 5 | `python3 -I headless_results/supportfree_00/build_matrix.py '<friss sikeres fájlok>'` | A [mátrix CSV](SUPPORTFREE-00_MATRIX.csv)-t generálja; a `VERIFIED` állapot a 4. futás sikeres fájllistájából számolódik ([fresh_passed_files.json](../../headless_results/supportfree_00/fresh_passed_files.json)) |

### 11.2 Célzott futás (4. parancs)

| Suite | Kiválasztott fájlok | Tesztek | Kihagyás | Idő |
|---|---|---|---|---|
| pipeline | 20 | 22 felső szintű: 19 protokoll-wrapper és a PATH-BRIDGE 3 modulfuttatója. 278 protokoll-gyerekteszt, 281 egyedi. | 0 | 122 s |
| machine | `test_kinematics`, `test_meshpoint_limits`, `test_motion_5d` | 86 | 0 | 277 s |
| learning | `test_evolve_deposition`, `test_evolve_layer_travel`, `test_path_post` | 39 | 0 | 38 s |
| **Összesen** | 26 | **406 egyedi, 0 hiba** | 0 | ~7,4 perc |

**A pipeline-ban kiválasztott fájlok:**

- lerakás és mozgás: `test_path_bridge_01b`, `test_nonplanar_layers`, `test_nonplanar_deposition`, `test_nonplanar_motion`, `test_nonplanar_profile_context`, `test_global_route`;
- bemenet és profil: `test_stl_import_regression`, `test_model_identity`, `test_profile_consistency`;
- kernelek: `test_extrusion_math`, `test_planar_infill`, `test_perimeter_offset`, `test_seam_selection`, `test_planar_contour_topology`, `test_planar_layer_height`, `test_material_candidate_index`, `test_geometry_preserving_alignment`, `test_orientation_interpolation`;
- referenciasíkos sorozat: `test_reference_layer_sequence_active`, `test_reference_plane_slicing_active`.

A fájlok és az `SF` sorok megfeleltetése a CSV `fresh_tests` oszlopában van.

**Megjegyzések a bizonyíték erejéhez:**

- **PATH-BRIDGE wrapper.** A `test_path_bridge_01b` saját gyerekfuttatót használ, nem a child-protocolt. Ezért a 42 gyerektesztje (`test_deposition_geometry` 11, `test_deposition_path` 21, `test_deposition_process` 10) **nincs benne** a 406-ban, és a regiszter sem ellenőrzi az azonosítóikat (ismert futtatóhiány, [TEST-MIGRATE-01](TEST-MIGRATE-01_REPORT.md)). A naplót kézzel ellenőriztem: mindhárom gyerek a `v2.0.12, child interpreter` forráson futott, `OK`, nincs `skipped`/`FAIL`/`ERROR` sor. Benne van a `test_second_layer_stops_honestly_without_a_bead_support_model` is. [execution.log](../../headless_results/supportfree_00/targeted_run/suites/pipeline/execution.log)
- **Suite-címke.** A pipeline suite `MIXED_ACTIVE_AND_HISTORICAL` címkéje a teljes suite regiszterbeli jellemzése. A kiválasztott fájlok szülőfolyamata csak `tests/` modulokat töltött. A gyerekek forrásútvonalát a child-protocol ellenőrzi. A machine és learning suite első féltől származó gyökerei: a gyökér `core/__init__.py` (átirányító shim) és a `versions/v2.0.12/source`. Más `versions/` gyökér nem töltődött.
- **Állapot.** A `SUBSET_COMPLETED` nem suite-eredmény.

### 11.3 Nem futott

| Mi | Miért |
|---|---|
| Teljes regresszió (pipeline / machine / learning / harness) | A feladat kizárja. **Elhalasztva, nem PASS.** |
| GUI és render suite | A feladat kizárja (`NOT_RUN`) |
| `test_slice_cache_identity`, `test_triangle_index` (SF-14); `test_path_subdivision`, `test_adaptive_integration` (SF-18); `test_kinematic_jacobian` (SF-32); a machine suite ütközési és pontkiértékelő tesztjei (SF-34); a learning DB tesztjei (SF-37) | Nem kritikusak a SUPPORTFREE-állításokhoz, ezért ezek a sorok `NOT_VERIFIED` állapotúak (korábbi bizonyíték a CSV `other_evidence` oszlopában) |
| Történeti (v2.0.11-es) tesztek, archív EVOLVE-02A/B kampányok | Nem az aktív forrás |
| Gépmozgás, G-code, éles generációs kampány | A feladat tiltja |

### 11.4 Záró ellenőrzés

[snapshot_post.json](../../headless_results/supportfree_00/snapshot_post.json):

- A forrásmanifest változatlan: 259/259 fájl, `manifest_sha256` előtte és utána is `8c08a700…`.
- A hash-elt fák (`versions/v2.0.12`, `scripts`, `tests`, gyökér `core`) alatt nincs új fájl és nincs `__pycache__`.
- A HEAD változatlan, az index üres. A követett fájlok diffje az audit előttivel azonos (55 fájl: 48 `M` + 7 `D`).
- A porcelain-sorok száma 1312 → 1391. A +79 sor kizárólag az audit saját kimenete: a két `docs/reports/SUPPORTFREE-00_*` fájl és a `headless_results/supportfree_00/` tartalma. Megmagyarázatlan eltérés: 0.
- A snapshot óta módosult fájl az audit kimenetein kívül csak a két riportfájl.

## 12. Tények és javaslatok elkülönítése

- **Tény:** az 1–9. és a 11. fejezet. Forrásra, hívóra és friss futásra hivatkozik; régi riportra csak ott, ahol a mátrix `other_evidence` oszlopa ezt kifejezetten jelöli.
- **Javaslat:**
  - az `SF-xx` felosztás, az elnevezések és a szakaszok (az ideiglenes leképezés);
  - a 10. fejezet feladatai, sorrendje és kapui;
  - a 9. fejezet kezelési oszlopa.
- **Nem tettem:**
  - forrás-, teszt- vagy konfigurációmódosítás;
  - commit, stage vagy tag;
  - teljes regresszió, GUI- vagy render-suite;
  - gépmozgás és G-code.
