# FUNCTIONAL-DEMO-01 – a meglévő v2.0.12 képességek bemutató futtatása

**Állapot:** a bemutató lefutott (2026-12-03, 20:40–21:03 UTC). Minden futás izolált környezetben ment, a repóban nincs változás. Nem módosult forrás, teszt, konfiguráció vagy regiszter; nem készült commit, G-code és gépmozgás. A SUPPORTFREE-t nem érintette.
**Minősítés:** minden eredmény modellszintű. Fizikai minősítés: `NOT_QUALIFIED`; vezérlő-végrehajtás: `NOT_ESTABLISHED`; gyártásra: `NOT_READY`.

Futáskönyvtár: `headless_results/functional_demo_01/run_20261203T2039Z/` (a továbbiakban `RUN/`).
Gépi összesítő: `RUN/summary.json`, `RUN/models.csv`, `RUN/runs.csv`, `RUN/math_vs_source_validation.json`.

## 0. Röviden

| Képesség | Kocka | Gömb | Tórusz |
|---|---|---|---|
| 2000 póz (VALID / COLLISION / OUT_OF_LIMITS / STL_TIP) | 1246 / 27 / 727 / 0 | 1233 / 27 / 727 / 13 | 1244 / 27 / 727 / 2 |
| VIS-03 S0 / S1 / S2 réteg (mind GEOMETRY_OK) | 2 / 5 / 2 | 49 / 49 / 49 | 11 / 25 / 18 |
| Síkszeletelő, alap: filament / térfogat | 255,70 mm / 615,04 mm³ | 46 053,96 mm / 110 772,75 mm³ | 11 111,61 mm / 26 726,56 mm³ |
| Lerakási lánc, 0. réteg (PATH-BRIDGE → POST-IR) | MODEL_EVALUATED_COMPLETE, 6,72 mm³ | MODEL_EVALUATED_COMPLETE, 1,07 mm³ | MODEL_EVALUATED_COMPLETE, 42,16 mm³ |
| M17 útvonal (alapút → eredmény) | NO_DOF (0 → 0 mm) | NO_DOF (0 → 0 mm) | IMPROVED (4,290 → 4,061 mm) |
| M18 → M19 → M20 nemplanáris lánc | 28 réteg; M19 UNRESOLVED (0 elfogadott); M20 BLOCKED | 252 réteg; M19 PARTIAL (32); M20 PARTIAL (32 span, 1,753 mm³) | 89 réteg; M19 PARTIAL (12); M20 PARTIAL (12 span, 4,882 mm³) |

Az M17 `real` és az M18/M19/M20 `evidence` belépési pontok exit 0-val futottak. Időzítési mezőkön kívül bitre egyeznek a SOURCE-VALIDATION futásaival.

## 1. Kiindulás és forrásazonosság

| Ellenőrzés | Eredmény |
|---|---|
| HEAD / ág | `46831e6668cb568798e38d005a6243d7fe2b2bf0` / `evolve-03` |
| `math-01-20` tag | tag-objektum `06afc3ab…` → `4d0f1f4c…`, változatlan |
| Index / követett munkafa | üres / tiszta |
| CODE_MANIFEST_V2 | `969e7093…` (259 fájl); a térkép egyezik a CHECKPOINT-04 step2 végső térképével |
| Identitás-szonda (`regression_04/probes/identity.py`) | bájtra egyezik a `regression_04/identity_post.json`-nal; `core` = `versions/v2.0.12/source/core/__init__.py`; engine `b1d8b390…` |
| Alapprofil (környezeti változó nincs beállítva) | `config-v1.2`, konfig sha256 `2247aacd…` |
| Python | `.venv-dev`, 3.9.6, `-I -B` (`__pycache__` a v2.0.12 alatt a futás után: 0) |
| Tanuló adatbázis (`learning_db/*.sqlite*` stat) | egyezik a CHECKPOINT-04 1. lépésével, és a futás előtt és után is azonos |

**Eltérések:** a forrásban nincs. A CHECKPOINT-04 70 kizárásán felül 11 új, nem követett fájl van; egyiket sem írta ez a futás:

- `FUNCTIONAL-DEMO-01.md` – a feladatleírás;
- `headless_results/functional_demo_01/sphere/` (2 fájl) – a felhasználó 21:34-es (helyi idő) headless gömbfuttatása. A demó gömb-CSV-je bájtra azonos vele, tehát reprodukálható;
- `headless_results/task_02_07_06b_vis_03/gui_exports/20261203-213326/` (8 fájl) – a felhasználó VIS-03 GUI-exportja (`definy test snakes.stl`).

Mindhárom fájlcsoport hash-e a futás előtt és után azonos (`RUN/preflight/state_pre.json`, `state_post.json`).

Két különböző motor-hash szerepel, ez nem eltérés. Az identitás-szonda `engine_sha256` értéke `b1d8…`, a `Motion5DEngine.engine_sha256` értéke `36a6…`; ezt a REGRESSION-04 már rögzítette.

## 2. Izoláció

- **Módszer:** a SOURCE-VALIDATION kimenetizolációs módszere. Az eredeti driverek másolatai a `RUN/probes/` alatt vannak; az eredetiek érintetlenek.
  - `run_cmd.py` – a `source_validation/probes/run_cmd.py` másolata. Eltérés csak a gyökér és az evidence-könyvtár útvonala, plusz egy szigorítás: alfolyamatként csak olvasó `git` parancs indulhat, `GIT_OPTIONAL_LOCKS=0` mellett.
  - `run_script.py` – ugyanez a védelem, `python -E -B <script>` futtatására.
  - `run.sh` – minden futás friss, üres ideiglenes munkakönyvtárban indul, `FIVEAXIS_MACHINE_PROFILE` és `PYTHONPATH` nélkül, `MPLBACKEND=Agg` mellett.
- **Mit véd:** az audit-hook minden Python-szintű írást letilt a futás saját kimeneti könyvtárán és a rendszer ideiglenes könyvtárán kívül. Az `sqlite3.connect` hívást ugyanígy útvonal szerint ellenőrzi.
- **Mit nem lát:** a C-szintű írásokat (pl. Qt). Ezért a teljes állapotot a futás előtt és után is rögzítettük. A refek, az index, a követett munkafa, a kódmanifest, az identitás, a tanuló adatbázis stat-ja és minden futáson kívüli, nem követett fájl hash-e változatlan.
- **Egy letiltás történt:** a `sections_gui` futásban a matplotlib `fc-list --help` betűkészlet-lekérdezése. A szkript exit 0-val lefutott, a PNG-k elkészültek a beépített betűkészlettel. A driver kilépési kódja ezért 4, ez szándékos.
- **Nem futott, mert az izoláció nem biztosítható:** a PATH-POST-01 `cmd_gate0`. A CHECK-CORE alfolyamatban tesztfutást indítana, ami nem izolálható és regressziónak számítana.

## 3. Modellek és beállítások

| Modell | Útvonal | sha256 | Háromszög | Méret [mm] | Térfogat [mm³] |
|---|---|---|---|---|---|
| Kocka | `tests/fixtures/proba_20x20x5.stl` | `010c725c…` | 12 | 20 × 20 × 5 | 2000,0 |
| Gömb | `modellsphere.stl` | `55f5407f…` | 960 | 100 × 100 × 100 | 515 242,3 |
| Tórusz | `headless_results/task_02_07_06b_vis_01/models/demo_torus.stl` | `de01ad2f…` | 2048 | 104 × 104 × 24 | 112 244,2 |

Mindhárom háló zárt. Gépprofil mindenhol: `config-v1.2`, legnagyobb asztaldőlés 30°, Z-határok [7, 300] mm.

## 4. Póz-mintavétel (`fiveaxis_headless.py --generate 2000`)

**Beállítás:** a felhasználó gömbfuttatásáé – `--generate 2000 --collision pose`, STL-eltolás 0, ráhagyás 0, determinisztikus Halton-mintavétel az (x, y, átlagos Z, dőlés, azimut) térben.

| | Kocka | Gömb | Tórusz |
|---|---|---|---|
| VALID | 1246 | 1233 | 1244 |
| COLLISION (gépgeometria) | 27 | 27 | 27 |
| OUT_OF_LIMITS (Z-aktuátor) | 727 | 727 | 727 |
| STL_TIP_INTERFERENCE_APPROX | 0 | 13 | 2 |
| Kinematikailag rendben | 1273 | 1273 | 1273 |
| Számítási idő [s] (pont/s) | 16,17 (123,7) | 15,08 (132,6) | 11,09 (180,3) |

- **Mindhárom modellre ugyanaz a mintasorozat fut,** ezért a gépi rész is azonos.
- **OUT_OF_LIMITS:** 613 pózban egy, 114 pózban két Z-aktuátor van a [7, 300] mm határon kívül.
- **Ütközéstípusok:** `component_intersection` 17, `nozzle_build_plate` 16, `head_cover_build_plate` 14, `component_clearance` 9. Egy pózhoz több típus is tartozhat.
- **A modell csak a fúvókacsúcs-ellenőrzésen keresztül számít.** Ez függőleges sugaras közelítés, nem teljes test- vagy söprési ellenőrzés.
- **Határeset:** egy VALID póz (#1006) minimális távolsága 0,0 mm, tehát érintkezés, 0 ráhagyással. A „VALID” modellszintű geometriai megfelelést jelent, nem fizikai biztonsági tartalékot.
- **A mintavétel ritka, nem kimerítő.**

## 5. VIS-03 referenciametszetek (S0 / S1 / S2)

**Beállítás:** a `task_02_07_06b_vis_03_layers.py` értékei – lépésköz 2,0 mm (vizualizációs metszetköz, nem rétegvastagság); S1: 1. irány, 20°; S2: `ramp`, 1. irány, céldőlés 20°.

| Modell | Mód | Réteg | Kontúr | Párok V/I/U | Állapot | Számítás [s] |
|---|---|---|---|---|---|---|
| Kocka | S0 / S1 / S2 | 2 / 5 / 2 | 2 / 5 / 2 | 1/0/0 · 4/0/0 · 1/0/0 | GEOMETRY_OK | 0,002 / 0,009 / 0,005 |
| Gömb | S0 / S1 / S2 | 49 / 49 / 49 | 49 / 49 / 49 | 48/0/0 mindháromban | GEOMETRY_OK | 0,127 / 0,125 / 0,127 |
| Tórusz | S0 / S1 / S2 | 11 / 25 / 18 | 22 / 27 / 27 | 10/0/0 · 24/0/0 · 17/0/0 | GEOMETRY_OK | 0,046 / 0,092 / 0,064 |

- A tórusz S1-ben 1 kontúrszétválás és 1 összeolvadás látszik. Nem szomszédos rétegpár-sértés sehol nincs.
- **Gyárthatóság:** a modul szerződése szerint mindig `NOT_EVALUATED`.
- **Vizualizáció:** a meglévő, változatlan `ReferencePlanePreview` widget offscreen exportjával készült (3D, UV és XY PNG, rögzített kamera) a `RUN/sections_gui/png/` alá. Mind a 9 GUI-sorozat `sequence_id`-ja egyezik a headless sorozatéval. A PNG csak megjelenítés; a mérőszámok a headless futásból valók.

## 6. Síkbeli perem, kitöltés és extrudálás

**A) `core.slicer.generate_planar_segments`.** Beállítás: a MATH-06 demóé – kitöltés 20 %, vonalszélesség 0,4 mm, filament 1,75 mm, `include_travel=True`; rétegvastagság: kocka 0,25, gömb 1,0, tórusz 0,5 mm.

| Modell | Változat | Réteg | Perem / kitöltés / mozgás [mm] | Út E>0 / E=0 [mm] | Filament [mm] | Térfogat [mm³] | Idő [s] |
|---|---|---|---|---|---|---|---|
| Kocka | alap (RECTANGULAR_V1, BOUNDARY_V0) | 20 | 1600,0 / 4550,4 / 4821,2 | 6150,4 / 4821,2 | 255,70 | 615,04 | 1,20 |
| Kocka | M10 HALF_WIDTH_INSET_V1 | 20 | 1568,0 / 4436,8 / 4708,8 | 6004,8 / 4708,8 | 249,65 | 600,48 | 1,37 |
| Kocka | M06 ROUNDED_RECTANGULAR_V1 | 20 | ugyanaz, mint az alap | ugyanaz | 221,41 | 532,55 | 1,18 |
| Gömb | alap | 100 | 24 478,1 / 252 453,8 / 260 071,6 | 276 931,9 / 260 071,6 | 46 053,96 | 110 772,75 | 57,81 |
| Gömb | M10 inset | 100 | 24 352,0 / 250 048,9 / 257 635,8 | 274 400,9 / 257 635,8 | 45 633,05 | 109 760,36 | 68,47 |
| Gömb | M06 rounded | – | **REFUSED:** `ROUNDED_HEIGHT_EXCEEDS_WIDTH` (h = 1,0 > w = 0,4) | – | – | – | 0,02 |
| Tórusz | alap | 48 | 24 088,7 / 109 544,1 / 277 630,5 | 133 632,8 / 277 630,5 | 11 111,61 | 26 726,56 | 62,37 |
| Tórusz | M10 inset | 48 | 24 088,7 / 106 952,9 / 277 021,1 | 131 041,6 / 277 021,1 | 10 896,16 | 26 208,32 | 122,51 |
| Tórusz | M06 rounded | – | **REFUSED:** `ROUNDED_HEIGHT_EXCEEDS_WIDTH` (h = 0,5 > w = 0,4) | – | – | – | 0,11 |

Az idő a generálást és a demó saját anyagösszesítését együtt tartalmazza. A térfogat a filamenthossz és a filament-keresztmetszet szorzata.

**B) A kernelek külön, a középmagassági S0 VIS-01 metszeten:**

- **Kocka:**
  - `offset_rings(d = 0,2 mm)`: 1 gyűrű, 78,4 mm;
  - `infill_lines(2,0 mm sortáv, 0,4 mm perem-ráhagyás)`: 10 darab, 192,0 mm;
  - `bead_area_mm2`: RECTANGULAR 0,1 mm², ROUNDED 0,0866 mm²; ez 0,0416, illetve 0,0360 mm filament egy mm útra.
- **Gömb, tórusz:** a perem- és kitöltéskernel elutasította a bemenetet: `ContourTopologyError · ZERO_LENGTH_EDGE`.
  - A VIS-01 metszetkontúr nem a síkszeletelő tisztított kontúrja. A termékben a kernelek a szeletelő saját (privát) kontúrlépésének kimenetét kapják, és ez az A) ágon mindhárom modellre működött.
  - Új összekötő kódot nem írtunk.
- **Extrudálási kernel:** a gömbre és a tóruszra a RECTANGULAR modell 0,4, illetve 0,2 mm²; a ROUNDED modell ugyanazzal az okkal utasít el, mint az A) ágon.

## 7. Síkbeli lerakás, optimalizálás és IR-lánc

**Lerakás és POST-IR.** Belépési pont: `scripts/path_post_01.run_job({'kind': 'probe'})`. Ez a PATH-BRIDGE-01C közvetlen építése: S0, 0,2 mm, a 0. réteg a modellezett asztallapon, optimalizáló nélkül. A lánc: lerakási rekord → POST-IR (gz) → visszaolvasás → veszteségmentes egyszerűsítés.

| | Kocka | Gömb | Tórusz |
|---|---|---|---|
| Műveletek | START 1, EXTRUDE 8, STOP 1 | START 1, EXTRUDE 32, STOP 1 | START 1, EXTRUDE 128, TRAVEL 1, STOP 1 |
| Művelet E>0 / E=0 | 8 / 2 | 32 / 2 | 128 / 3 |
| Extrudált ív / mozgás [mm] | 80,0 / 0,0 | 12,738 / 0,0 | 501,848 / 4,290 |
| Térfogat [mm³] / filament [mm] | 6,720 / 2,7939 | 1,0700 / 0,4449 | 42,155 / 17,526 |
| Összesítés / ütközés a munkadarabbal | MODEL_EVALUATED_COMPLETE / MODEL_CLEAR_FOR_COMMITTED_OPERATIONS (mindhárom) | | |
| Minimális tanúsított tartalék [mm] | 2,85 | 5,20 | 4,35 |
| POST-IR | CONSISTENT, visszaolvasva azonos | CONSISTENT, azonos | CONSISTENT, azonos |
| Egyszerűsítés | **REJECTED:** `certified_slack_not_lower` (2,85 → 2,75) | NO_EXACT_COLLINEAR_EDGES | NO_EXACT_COLLINEAR_EDGES |
| Idő [s] | 2,14 | 5,07 | 9,72 |

- **Független megerősítés:** az EVOLVE-03 GATE-0 saját valós STL-szondája ugyanezeket a műveletszámokat, térfogatokat és filamenthosszakat adja.
- **Leállási ok:** a DEPOSITION `stop_reason` mindhárom modellnél `None`, a terv teljes.

**Útvonal-optimalizálás (M17 API: `SeamProblem` + `RouteProblem.optimize`, a `task_math_17.PROCESS` beállításokkal):**

| Modell | Eredmény | Indoklás / validálás | Idő [s] |
|---|---|---|---|
| Kocka | NO_OPTIMIZABLE_DEGREES_OF_FREEDOM, 0 → 0 mm | 1 sziget, 1 varrat-n-es; FEASIBLE, 6,72 mm³ | 2,70 |
| Gömb | NO_OPTIMIZABLE_DEGREES_OF_FREEDOM, 0 → 0 mm | ugyanígy; FEASIBLE, 1,07 mm³ | 8,78 |
| Tórusz | IMPROVED, 4,290 → 4,061 mm | EXACT_ENUMERATION, OPTIMAL_IN_ADMISSIBLE_SPACE; mindkét út FEASIBLE, a térfogat változatlan (42,155 mm³) | 34,17 |

**Az M17 `real` saját esetei:**

| Eset | Út előtte → utána | Csak varrat (EVOLVE-03 DP) |
|---|---|---|
| Két torony | 60,0 → 40,0 mm | 40,0 mm |
| Tórusz | 4,290 → 4,061 mm | 4,061 mm |
| Négy torony | 178,64 → 120,0 mm | 153,14 mm |

Minden validált út FEASIBLE, a térfogat és a filament változatlan.

**EVOLVE-02A, P1_hidden_interior** (szintetikus 5D mozgási feladat, keret 20, 1 folyamat). **Figyelem: a betöltött forrás a történeti `versions/v2.0.11`** (34 `core`-modul). Ez a szkript kötése; az eredmény nem a v2.0.12 képessége.

- **Eredmény:** IMPROVED, leállási ok `CANDIDATE_BUDGET`.
- **Célfüggvény:** F 1,5616 → 1,4534.
- **Résztényezők:**
  - útvonalhossz 388,32 → 374,05 mm (−3,7 %);
  - fordulás 183,3 → 94,0° (−48,7 %);
  - útpontok 2 → 1;
  - tartalék 0,386 → 0,233 mm (rosszabb, −39,6 %).
- **Számlálók:** 20 jelölt, 3 befogadott, 2 + 4 (gyorsítótárból) `CLEARANCE_VIOLATION`, 11 dominált.
- **Ellenőrzés:** friss újraellenőrzés: `passed`. Állapot `FEASIBLE_MODEL`, `physical_motion_permit: false`.

**Kapuk (nem kerültük meg őket; az állapotot újra rögzítettük):**

- **PATH-BRIDGE-01B GATE-0:** `BLOCKED`. Okok: `head_is_tag`, `engine_sha256_equals_6b_record`, `evolve_02b_and_6b_modules_identical_in_v2_0_12`.
- **EVOLVE-03 GATE-0:** `BLOCKED_DEPENDENCY_PATH_BRIDGE_01B`. Okok: `instructions_complete`, `head_is_path_bridge_01b_tag`, `path_bridge_sources_unchanged`, `reused_algorithms_unchanged`, `reference_results_unchanged`. Ezért az EVOLVE-03 varratevolúciója (GATE-I–III) nem futott.
- **EVOLVE-02A preflight:** OK (v2.0.11 forrással).
- **PATH-POST-01 GATE-0:** nem futott (lásd 2. szakasz).
- **EVOLVE-02B:** nem futott, mert a szkript a `versions/v2.0.11` forrást tölti be.

## 8. Nemplanáris lerakás és BridgePlan (M18 → M19 → M20)

**Belépési pontok:** az M18/M19/M20 `evidence` exit 0-val futott, és az időzítési kulcsokon kívül egyezik a SOURCE-VALIDATION-nel.

**Beállítás a három STL-hez:** a meglévő API-k ugyanazzal a hívássorrenddel és paraméterekkel, mint az M19 valós STL-esete és az M20 tóruszvisszajátszása:

- kupola-mező `ProfileField((1,0), (−40,−4,4,40), (−10,8,0,0,−10,8))`, rétegköz 0,4 mm;
- ablak: 0–3. réteg, M10 inset-pályák;
- alap: sík a modell `z_min` magasságán;
- M19: `tip_clearance` 0,05;
- M20: `tip_clearance` 0,05 (a `task_math_20` `params()` alapértéke).

| | Kocka | Gömb | Tórusz |
|---|---|---|---|
| M18 rétegek (VALID) | 28 | 252 | 89 |
| Inset-pályák (0–3. réteg) | 4 | 4 | 8 |
| M19 terv | UNRESOLVED | PARTIAL | PARTIAL |
| M19 ACCEPTED / REJECTED / UNRESOLVED | 0 / 28 / 0 | 32 / 150 / 0 | 12 / 194 / 12 |
| M19 elfogadott térfogat / ΔE | 0 / 0 | 1,753 mm³ / 0,729 mm | 4,882 mm³ / 2,030 mm |
| Elutasítási okok | `BASE_PENETRATION` 19, `NO_PRIOR_MATERIAL_BELOW` 9 | `NO_PRIOR_MATERIAL_BELOW` (a 0. réteg után), ebből 48 `KNOT_CROSSING_UNRESOLVED` is; 12 csomóátmenet blokkolva | `BASE_PENETRATION`, `NO_PRIOR_MATERIAL_BELOW`, `KNOT_CROSSING_UNRESOLVED`; 32 csomóátmenet blokkolva |
| M20 terv | BLOCKED | PARTIAL | PARTIAL |
| M20 elfogadott span / lekötött térfogat | 0 / 0 | 32 / 1,753 mm³ | 12 / 4,882 mm³ |
| Számítás összesen [s] | 1,0 | 8,6 | 5,8 |

- **Reprodukció:** a tórusz M19 `content_sha256` értéke (`bb625188…`) és az M20 összesítője bájtra egyezik a történeti M19/M20 evidence-ével.
- **Ami tovább nyitott:** a képességmátrix szerint `SIMULTANEOUS_DEPOSITION` UNRESOLVED/PLANNED, `TIME_LAW_UNRESOLVED`. A teljes többrétegű terv csak a vízszintes, kétrétegű próbatestre MODEL_AND_MACHINE_ACCEPTED; a lejtős folt állapota CONDITIONAL_ON_DECLARED_PRIOR.

## 9. Számítási idő és nyomtatási idő

- **A fenti idők mind számítási idők** (falióra, egyszeri futás, ezen a gépen).
- **Nyomtatási időt egyik meglévő képesség sem számol:**
  - az M20 `TIME_LAW_UNRESOLVED`;
  - a síkszeletelő szegmensei előtolást hordoznak, de nincs gyorsulási, vezérlő- vagy extrudermodell.
- Ezért nyomtatási idő: **NEM ELÉRHETŐ**. Hossz/előtolás becslést szándékosan nem adunk meg.

## 10. Geometriai érvényesség és fizikai minősítés

- A `VALID`, `GEOMETRY_OK`, `FEASIBLE`, `MODEL_EVALUATED_COMPLETE`, `ACCEPTED` és `PARTIAL` állapotok **modellbeli** megfelelést jelentenek: a profil szerinti gépgeometriát, kinematikát és modellezett anyagot.
- A lerakási rekordokban az EXTRUSION és a DEPOSITION állapota `ESTIMATED`, a PHYSICAL állapota `NOT_QUALIFIED`, a `controller_execution` értéke `NOT_ESTABLISHED`.
- A VIS-03 gyárthatósága `NOT_EVALUATED`.
- Valós gépen semmi nem volt ellenőrizve.

## 11. Ami ma közvetlenül futtatható

| Képesség | Közvetlen használat | Megjegyzés |
|---|---|---|
| Póz-mintavétel STL-lel | `python -E -B fiveaxis_headless.py --generate N --stl <stl> --out <dir>` | v2.0.12; a kimeneti mappát meg kell adni |
| VIS-03 metszetek | GUI (rétegmód) vagy `core.slicing.reference_layer_sequence.generate_sequence` | v2.0.12 |
| Síkszeletelő perem/kitöltés/E | `core.slicer.generate_planar_segments` | az M06 rounded csak h ≤ w esetén |
| Síkbeli 0. rétegű lerakás + POST-IR | `path_post_01.run_job(probe)`, illetve a `deposition_path` API | csak egy rétegablak |
| Globális útvonal (M17) | `task_math_17.real` vagy a `SeamProblem`/`RouteProblem` API | csak opt-in |
| M18–M20 nemplanáris lánc | `task_math_18/19/20.evidence` vagy az opt-in API | rögzített kimeneti útvonal → csak izoláló driverrel |
| EVOLVE-02A | `evolve_02a.py run --problem P1_hidden_interior …` | v2.0.11 forrás |
| Nem futtatható | EVOLVE-03 / PATH-POST-01 / PATH-BRIDGE-01B kampányok | kapuk BLOCKED (7. szakasz) |
| Nem futtatható | EVOLVE-02B | v2.0.11-kötés |

## 12. Nem elérhető vagy nem futtatott eredmények

- **Nyomtatási idő:** NEM ELÉRHETŐ.
- **ROUNDED keresztmetszet a gömbön és a tóruszon:** REFUSED (h > w).
- **Perem- és kitöltéskernel külön a gömb és a tórusz VIS-01 metszetén:** REFUSED (`ZERO_LENGTH_EDGE`).
- **M17 a kockán és a gömbön:** nincs optimalizálható szabadságfok.
- **Nemplanáris:** a kockán M19 UNRESOLVED, M20 BLOCKED. Szimultán lerakás és időtörvény: UNRESOLVED.
- **Nem futtatott:**
  - EVOLVE-03 GATE-I–III és PATH-POST-01 kampány: a kapu BLOCKED;
  - PATH-POST-01 GATE-0: alfolyamatban CHECK-CORE tesztfutás indulna, az izoláció nem biztosítható;
  - EVOLVE-02B: v2.0.11;
  - teljes regresszió: tiltott;
  - a GUI főablaka: csak a VIS-03 widget offscreen exportja futott.
- **Történeti állapotok, változatlanul:** engine_sha256-kötés FAIL; M18–M20 BOUND_EVIDENCE elavult; EVOLVE- és PATH-kapuk BLOCKED.

## 13. Javítások a futás közben (csak a demó saját kódjában)

- **`chains/planar_route` (v1):** a ragasztókód NO_DOF esetben `result` kulcsot várt (KeyError a kockán és a gömbön). A javított futás a `chains/planar_route_v2`; a tórusz eredménye a két futásban azonos.
- **`chains/nonplanar` (v1, v2):** az M20 lépés `tip_clearance` 0,0-val futott a `task_math_20` 0,05-ös alapértéke helyett; így a gömb 32 és a tórusz 12 spanja UNRESOLVED lett (`clearance,workpiece`). A javított futás a `chains/nonplanar_v3`; a tórusz ezzel egyezik a történeti M20-szal.
- A felülírt futások és a hozzájuk tartozó szkriptváltozatok (`probes/*_v1.py`, `*_v2.py`) megmaradtak, és a `runs.csv` `superseded_by` oszlopa megjelöli őket.

## 14. Futások, kilépési kódok és betöltött forrás

| Futás (`RUN/…`) | Belépési pont | Kilépés | Izolált | `core` eredete | Idő [s] |
|---|---|---|---|---|---|
| `poses/{cube,sphere,torus}` | `fiveaxis_headless.py` | 0 / 0 / 0 | igen | v2.0.12 | 17,9 / 17,0 / 12,5 |
| `sections` | `probes/sections.py` | 0 | igen | v2.0.12 | 1,9 |
| `sections_gui` | `probes/sections_gui.py` | 0 (driver: 4) | `fc-list` letiltva | v2.0.12 | 20,6 |
| `math/m17_real` | `task_math_17.py:real` | RETURNED | igen | v2.0.12 | 73,0 |
| `math/m18_evidence` | `task_math_18.py:evidence` | RETURNED | igen | v2.0.12 | 10,8 |
| `math/m19_evidence` | `task_math_19.py:evidence` | RETURNED | igen | v2.0.12 | 6,5 |
| `math/m20_evidence` | `task_math_20.py:evidence` | RETURNED | igen | v2.0.12 | 16,4 |
| `planar` | `probes/planar.py` | 0 | igen | v2.0.12 | 316,8 |
| `chains/planar_post` | `probes/chain_planar.py post` | 0 | igen | v2.0.12 | 19,9 |
| `chains/planar_route_v2` | `probes/chain_planar.py route` | 0 | igen | v2.0.12 | 47,8 |
| `chains/nonplanar_v3` | `probes/chain_nonplanar.py` | 0 | igen | v2.0.12 | 18,0 |
| `chains/ev02a_P1_b20` | `evolve_02a.py run` | 0 | igen | **v2.0.11** (34 modul) | 15,3 |
| `gates/pb01b_gate0` | `path_bridge_01b.py:cmd_gate0` | RETURNED 2 (BLOCKED) | igen, csak olvasó git | v2.0.12 | 5,0 |
| `gates/ev03_gate0` | `evolve_03.py:cmd_gate0` | RETURNED 2 (BLOCKED) | igen, csak olvasó git | v2.0.12 | 47,6 |
| `gates/ev02a_preflight` | `evolve_02a.py:cmd_preflight` | RETURNED 0 | igen | **v2.0.11** | 6,0 |

Ugyanezt teljes részletességgel a `RUN/runs.csv` tartalmazza (20 rekord, a felülírtakkal együtt). Futásonként a `_origin_record.json` és a `_driver_record.json` sorolja fel a betöltött modulokat, az írásokat és az alfolyamatokat.

## 15. Pontos parancsok (a repó gyökeréből)

```sh
RUN=headless_results/functional_demo_01/run_20261203T2039Z   # ismétléshez: új run_* mappa, ugyanezzel a probes/ tartalommal
P=$PWD
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B $RUN/probes/state.py pre $RUN/preflight/state_pre.json
for m in cube:tests/fixtures/proba_20x20x5.stl sphere:modellsphere.stl \
         torus:headless_results/task_02_07_06b_vis_01/models/demo_torus.stl; do
  $RUN/probes/run.sh script poses/${m%%:*} fiveaxis_headless.py --generate 2000 \
    --stl $P/${m#*:} --collision pose --out $P/$RUN/poses/${m%%:*}/out --progress 0
done
$RUN/probes/run.sh script sections $RUN/probes/sections.py $P/$RUN/sections
$RUN/probes/run.sh script sections_gui $RUN/probes/sections_gui.py $P/$RUN/sections_gui \
  $P/$RUN/sections/sections_summary.json
$RUN/probes/run.sh cmd math/m17_real scripts/task_math_17.py real
$RUN/probes/run.sh cmd math/m18_evidence scripts/task_math_18.py evidence
$RUN/probes/run.sh cmd math/m19_evidence scripts/task_math_19.py evidence
$RUN/probes/run.sh cmd math/m20_evidence scripts/task_math_20.py evidence
$RUN/probes/run.sh script planar $RUN/probes/planar.py $P/$RUN/planar
$RUN/probes/run.sh script chains/planar_post $RUN/probes/chain_planar.py $P/$RUN/chains/planar_post post
$RUN/probes/run.sh script chains/planar_route_v2 $RUN/probes/chain_planar.py $P/$RUN/chains/planar_route_v2 route
$RUN/probes/run.sh script chains/nonplanar_v3 $RUN/probes/chain_nonplanar.py $P/$RUN/chains/nonplanar_v3
EVOLVE_02A_OUT_BASE=$P/$RUN/chains/ev02a_P1_b20/out $RUN/probes/run.sh script chains/ev02a_P1_b20 \
  scripts/evolve_02a.py run --problem P1_hidden_interior --budget 20 --processes 1 --quiet
$RUN/probes/run.sh cmd gates/pb01b_gate0 scripts/path_bridge_01b.py cmd_gate0 None
$RUN/probes/run.sh cmd gates/ev03_gate0 scripts/evolve_03.py cmd_gate0 None
SV_OUT_ATTR=OUT_BASE $RUN/probes/run.sh cmd gates/ev02a_preflight scripts/evolve_02a.py cmd_preflight None
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B $RUN/probes/state.py post $RUN/preflight/state_post.json
.venv-dev/bin/python -I -B $RUN/probes/collect.py
```

A `run.sh` nem írja felül a már létező kimenetet. A driverek a gyökér- és evidence-útvonalat a saját helyükből számolják, ezért ismétléshez a `probes/` mappát új `run_*` könyvtárba kell másolni.

## 16. Kimenetek

| Tartalom | Útvonal |
|---|---|
| Állapot előtte és utána | `RUN/preflight/state_{pre,post}.json` |
| Pózok (CSV + összesítő) | `RUN/poses/<modell>/out/fiveaxis_mesh_generated{.csv,_summary.json}` |
| VIS-03 mérőszámok | `RUN/sections/sections_summary.json`, `LAYER_METRICS_<modell>.csv` |
| VIS-03 képek | `RUN/sections_gui/png/*.png` (27 PNG + 9 metszet-JSON) |
| M17–M20 belépési pontok | `RUN/math/<név>/{real,evidence}.json`; összevetés: `RUN/math_vs_source_validation.json` |
| Síkszeletelő és kernelek | `RUN/planar/planar_summary.json` |
| Lerakás + POST-IR | `RUN/chains/planar_post/chain_planar_post.json`, `post/<modell>/*.postir.gz`, `*.proof.json` |
| Útvonal (M17 API) | `RUN/chains/planar_route_v2/chain_planar_route.json` |
| Nemplanáris lánc | `RUN/chains/nonplanar_v3/chain_nonplanar.json` |
| EVOLVE-02A | `RUN/chains/ev02a_P1_b20/out/ev2a-67d6c27aa8d2e9578661/` |
| Kapuállapotok | `RUN/gates/*/GATES.json`, `PREFLIGHT.json` |
| Összesítés | `RUN/summary.json`, `RUN/models.csv` (193 sor), `RUN/runs.csv` |
| Ellenőrzőösszegek | `RUN/checksums.sha256` |
