# STRAND-00 – Strand-központú architektúra-audit

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `b2f4e15a5cfcc2e25c7ce6c9f4c7f1cb4aac0db3` (tag `bead-scheduling-01`) + nem véglegesített munkafa · 2026-12-10
**Mód:** `READ_ONLY` audit. Forrás, teszt, tesztregiszter és gépprofil nem változott. Nem volt commit, és teljes regresszió sem futott. Egyetlen új fájl készült: ez a riport.
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a hivatkozások ehhez képest relatívak. A `tests/` és a `scripts/` a repó gyökerében van.
**Előzmény:** [SUPPORTFREE-00](SUPPORTFREE-00_REPORT.md) (2026-12-02). Azóta került be a SLICE-TRIAL-01/02 lánc (C-lánc lent); ez a riport arra is kiterjed.

## Eredmény

**A termék ma kizárólag rétegeket kezel.** A GUI és a `fiveaxis_headless.py` csak referenciasík-sorozatig jut (S0/S1/S2 metszetek és azok ellenőrzése). Ezen kívül kalibrációs kockapályát és gépállapot-ellenőrzést végez. Szálat (strandet) generáló, ütemező vagy validáló kód nem fut a termékből. Minden strand-közeli képesség szkriptből hajtott láncban él.

**A strand-központú átállás alapja nagyrészt megvan, csak szétszórva.** Négy meglévő elem viszi a legtöbbet:

| Meglévő elem | Mit ad már most |
|---|---|
| `slicing/bead_scheduling.py` | Függőségi gráf egységekre (SUPPORT/SHADOW/ORDER/LEARNED élek). Előre haladó ütemező korlátos előresietéssel (`ahead`), fejelérési korláttal (`Reach`) és visszalépéssel. |
| `slicing/nonplanar_deposition.py` (M19) | Csak lekötött anyagot tartalmazó, hozzáfűzéses anyagtörténet. A szálankénti támasz-, csúcs- és anyagellenőrzés nem függ a sorrendtől. |
| `slicing/nonplanar_motion.py` (M20) | Szálanként egy rögzített gépi póz, IK-val és a négy külön tanúsítvánnyal. |
| `learning/global_route.py` (M17) | Általános precedencia-DAG-ra épülő, korlátos sorrend- és varratkeresés. |

**Hiányzik:**
- egységes, tartalom alapú strand-azonosító;
- strand-szintű függőségi gráf;
- önálló támaszstrandok;
- E>0 átmenet két strand között (folytonos szál);
- időtörvény és szinkron 5D mozgás;
- export.

**23 olyan feltételezést találtam, amely rétegenkénti lerakást kényszerít ki** (4. fejezet):
- **7 blokkoló** az adatmodellben, a PATH-BRIDGE láncban és a POST-IR-ben;
- **10 szabály jellegű**, ezek függőségi élként kifejezhetők;
- **4 geometriai**, ezek a referenciafelületeket írják le, maradhatnak;
- **2 teljesítmény- vagy megjelenítési** jellegű.

**Javaslat:** egy vékony strand-réteg a meglévő kernelek fölé (5. fejezet). Négy megvalósítási feladat (STRAND-01…04) és egy adathiány miatt halasztott feladat (STRAND-05), mindegyik elfogadási feltételekkel (6. fejezet).

### Összesítő mátrix

| # | Képesség | Állapot | A termékből elérhető? | Fő modulok |
|---|---|---|---|---|
| 1 | S0/S1/S2 rétegek, rétegtulajdonságok | **VERIFIED** (referenciafelületként) | igen (GUI) | `reference_layer_sequence`, `reference_plane_slicing`; gyártási családok: `adaptive_layers`, M18 |
| 2 | Kontúr-, perem-, kitöltés- és támaszstrand-generálás | **PARTIAL** | nem | M02/M05/M07/M10, `slicer`, `layer_toolpath`; támasz: nincs |
| 3 | Önálló strand-reprezentáció és -azonosítás | **PARTIAL** | nem | `path.PathSegment`, `LayerPath`, `Unit`, PATH-BRIDGE műveletek, M19 `PathInput` |
| 4 | Régió- és mintafelismerés, SNAKES | **PARTIAL** | csak kontúresemény-számok | `region_slicing`, `layer_toolpath.Stack.branches`, rls kontúresemények |
| 5 | Rétegeken és régiókon átnyúló strandek | **PARTIAL** | nem | `bead_scheduling` (ADVANCE), `region_slicing.order` |
| 6 | Helyi strand-támasz, lerakási függőségek | **PARTIAL** | nem | M19 `FULL_BOTTOM_FACE_COVER_V1`, `PriorBeadSupport`, `bead_scheduling.dependencies` |
| 7 | Függőségi gráf, alternatív érvényes sorrendek | **PARTIAL** | nem | `bead_scheduling` (DAG, Scheduler), M17 `RouteInstance`/`admissible` |
| 8 | Dinamikus anyagkövetés és ütközés | **IMPLEMENTED** (négy párhuzamos reprezentációval) | nem (headless: statikus STL) | `WorkpieceModel`, M16 `MaterialSpatialIndex`, M19 `_History`, `layer_toolpath.Stack` |
| 9 | Kapcsolódás, folytonosság, átmenetek | **PARTIAL** | nem | M07, `_travel_segments`, `motion_transition`, `way_between`; E>0 átmenet blokkolva |
| 10 | Strandenkénti orientáció, inverz kinematika | **ISOLATED** | IK igen, strandre nem | M20 `bridge_plan`, `ContourMapper`, M14/M15, `kinematics` |
| 11 | Globális útvonal-optimalizálás, generációválasztás | **PARTIAL** | nem | M17, EVOLVE-02A/02B/03, `region_slicing.search` |
| 12 | Szinkron ötengelyes időzítés | **MISSING** | nem | `motion_5d` csak geometria; `TIME_LAW_UNRESOLVED` |
| 13 | Irányhangolás, támaszcsökkentés, szerkezeti mérőszámok | **PARTIAL** | nem | `Scheduler._infill`, `adaptive_layers`, `build_orientation`, `Stack.summary` |
| 14 | Önálló támaszgeometria és -tervezés | **MISSING** | nem | csak becslés: `Stack` támaszoszlop, `build_orientation` |
| 15 | Végső gyártási validálás és export | **PARTIAL** | nem | PATH-BRIDGE kiértékelés, POST-IR; G-code nincs |

## 1. Bázis és módszer

**Forrásállapot.** A `core/slicing`, `core/machine`, `core/learning`, `core/path.py`, `core/slicer.py` és `versions/v2.0.12/config` megegyezik a HEAD `b2f4e15a` állapotával (`git diff --stat` üres ezekre). A munkafa változásai csak a GUI-t (`core/ui`, `main.py`) és a tesztregisztert érintik; ezek a GUI-01.1/01.2 eredményei.

**Bizonyíték.** Ebben az auditban nem futott teszt. A tesztelt státuszok a CHECKPOINT-07 teljes regressziójára épülnek: `b2f4e15a`, 1567 egyedi teszt, 0 kihagyás, 2026-12-09, [riport](CHECKPOINT-07_REPORT.md). A fenti modulok azóta nem változtak, így ez a bizonyíték rájuk érvényes. A futási eredményeket a hivatkozott `headless_results/` könyvtárakból és riportokból vettem.

**Státuszok jelentése.**

| Státusz | Jelentés |
|---|---|
| `VERIFIED` | Megvalósítva, a termék (GUI vagy headless) eléri, regisztrált tesztek fedik, és az utolsó teljes regresszió zöld. |
| `INTEGRATED` | A termék eléri, de a képességet csak részben gyakorolja. Ebben az auditban egy képesség sem ilyen. |
| `IMPLEMENTED` | A képesség a saját hatókörében teljes és tesztelt, más core modul vagy szkriptlánc használja, de a termék nem éri el. |
| `PARTIAL` | A képességnek csak egy része létezik. |
| `ISOLATED` | Megvalósítva és tesztelve, de a saját szkriptjén és tesztjén kívül nincs felhasználója, más lánccal ma nem kapcsolható össze. |
| `MISSING` | Nincs megvalósítás. |

## 2. Tényleges futási utak

- **Termék (élő).**
  - GUI: STL → `geometry_integration` → `reference_layer_sequence` (S0/S1/S2) → `validate_sequence` → megjelenítés és `LAYER_SEQUENCE` export. Mellette kalibrációs kockapálya (`machine/calibration.generate_calibration_path`, kígyózó raszter) és gépállapot-ellenőrzés.
  - Headless: pózszimulátor (`--generate`, `--stl`), naplóvisszajátszás, kalibráció.
  - Strand nem keletkezik.
- **A-lánc (planáris, szkriptből):** `deposition_path` (PATH-BRIDGE) → EVOLVE-03 / M17 → `path_post` (POST-IR). Teljes kontúrokat rak le, rétegenként egy normálissal; támasz csak az asztal.
- **B-lánc (nem síkbeli, szkriptből):** M18 `nonplanar_layers` → M19 `nonplanar_deposition` → M20 `nonplanar_motion`. A kimenete nem kerül IR-be.
- **C-lánc (SLICE-TRIAL, szkriptből, új):** `build_orientation` → `adaptive_layers` → `region_slicing` → `layer_toolpath` → `bead_scheduling`.
  - Futtatók: `scripts/slice_trial_01_toolpaths.py` és `scripts/slice_trial_02_beads.py`.
  - Teljes perem- és kitöltéspályát készít, gépi ellenőrzéssel. A legközelebb ez áll a strand-szemlélethez.
  - Exportja nincs, csak összehasonlító `palya.csv.gz`.

A fordított importgráf szerint a termék a `slicing` csomagból csak a `reference_layer_sequence`, `reference_plane_slicing`, `geometry_integration` és `geometry_knowledge` modult éri el. A `machine` csomagból a `kinematics`, `collision`, `path_point_evaluator`, `calibration`, `calibration_sweep`, `machine_profiles`, `profile_store` és `klipper_config` modult. A `learning` csomagból csak az `adapters` modult.

## 3. Képességek

### 3.1 S0/S1/S2 rétegek és rétegtulajdonságok — `VERIFIED` (referenciafelületként)

- **Forrás:**
  - `slicing/reference_layer_sequence.py`: `SequenceParams` (113), `ModelRamp` (195), `LayerSequenceBuilder` (834), `generate_sequence` (949), `_analyse_pair` (1086), `validate_sequence` (1156);
  - `slicing/reference_plane_slicing.py`: metszet és státusz.
  - Gyártási rétegcsaládok, csak szkriptből:
    - `slicer._planar_layers` (704, M01);
    - `adaptive_layers.Family` / `Planner` / `adaptive_planes` (döntött rétegek);
    - `bead_scheduling.local_layers` (128, régiónkénti helyi vastagság);
    - `nonplanar_layers` (M18).
- **Élő bekötés:** GUI `ui/reference_plane_preview.py`, `ui/layer_jobs.py`, `ui/layer_log.py`.
- **Tesztek, bizonyíték:**
  - `tests/test_reference_layer_sequence_active.py` (19), `ui/test_main_window_layer_sequence.py` (18), `tests/test_nonplanar_layers.py` (17), `slicing/test_layer_regions.py` (41).
  - 2026-12-10 STL-futás: 21 export, egyik rétegpár sem keresztezi egymást (0 `GEOMETRY_INVALID`).
- **Elérhető rétegtulajdonságok:**
  - síkorigó, normális, dőlés és azimut;
  - metszetstátusz és kontúrok;
  - szomszédos rétegek távolságának minimuma és maximuma;
  - nem szomszédos rétegek keresztezése;
  - kontúresemények (szétválás, összeolvadás, megjelenés, eltűnés);
  - a döntött családoknál pontonkénti vastagság; az M18-nál foltnormálisok és normálirányú vastagság.
- **Újrahasznosítható:**
  - A rétegazonosító (`layer_id`) közvetlenül strand-attribútum lehet (`reference_surface_id`): a réteg geometriai tulajdonságot ad, nem sorrendet.
  - A rétegpár-távolságok a strand vastagsági korlátjai.
- **Szükséges változás:** a strand-architektúrához nincs.
- **Ismert korlátok:**
  - A VIS-03 lépésköz definíció szerint „vizualizációs metszetköz, nem gyártási rétegvastagság”.
  - Ha a sík vízszintes CAD-lapra esik, a réteg `DEGENERATE` lesz (STL-EVAL-01). Ez a nem ellenőrizhető exportok felét adja; a rétegközépen szeletelés külön döntés.

### 3.2 Kontúr-, perem-, kitöltés- és támaszstrand-generálás — `PARTIAL`

- **Forrás:**
  - kernelek: `planar_contours.connect_segments` (M02), `perimeter_offset` (M10; egyetlen perem, darabszám és -köz nélkül), `planar_infill.ScanRegion` (M05), `seam_selection` (M07), `extrusion_math` (M06);
  - generátorok: `slicer.generate_planar_segments` (738), `layer_toolpath.layer_geometry` / `layer_path` (102/211), `bead_scheduling.phase_lines` (421; közös rácsra illesztett, fázisolt kitöltés), `nonplanar_deposition.section_inset_paths` (1007).
- **Élő bekötés:** nincs. A GUI-ból csak a kalibrációs kígyózó raszter érhető el.
- **Tesztek:** `test_planar_infill` 23, `test_perimeter_offset` 17, `test_seam_selection` 15, `test_extrusion_math` 15, `test_csv_pipeline` 16, `test_layer_regions` 41, `test_bead_scheduling` 18. Futások: `slice_trial_01/toolpaths_20261208`, `slice_trial_02/beads_20261209_084522`.
- **Újrahasznosítható:** minden kernel változatlanul strandgenerátor lehet.
- **Hiányzik:**
  - támaszstrand (3.14);
  - több perem;
  - BRIDGE és támasz-határfelület strandtípus;
  - nyitott strand irányszabadsága (ma: legközelebbi vég, `layer_toolpath.order_lines`).

### 3.3 Önálló strand-reprezentáció és -azonosítás — `PARTIAL`

Hat, egymással nem átjárható reprezentáció létezik:

| Reprezentáció | Hol | Azonosító | Rétegkötés |
|---|---|---|---|
| `PathPoint` / `PathSegment` | `path.py:39`, `:55` | `segment_id` egy folyamatszintű számlálóból (`path.py:16`, `:71`), a generálási sorrendtől függ | `layer: int` kötelező, `layer_id` az első pontból (`:73`) |
| `LayerPath` | `layer_toolpath.py:183` | strand sorszáma a rétegen belül | egy réteg |
| `Unit` | `bead_scheduling.py:219` | listaindex | egy réteg egy szigete |
| PATH-BRIDGE művelet | `deposition_path.py:672` | identitás-hash + index; rls `contour_id` | réteg (`layer_id`) |
| M19 `PathInput` → `BeadGeometry` | `nonplanar_deposition.py:196`, `:477` | hívó által adott `path_id` + darabindex | `layer_index` (egy szelet) |
| POST-IR `S` sor | `path_post.py:474` | műveleti index | a kontúrtábla rétegenként |

- **Élő bekötés:** nincs.
- **Újrahasznosítható:**
  - az M19 `PathInput` (`path_id`, float-hex szerializáció);
  - hash-segédek: `geometry_knowledge.parameters_sha256`, `evolve_path.sha`, `mesh_identity`;
  - az `ARCHITECTURAL_INVARIANTS` AI-01 elve: egyetlen elsődleges pályareprezentáció (középvonal, orientáció, w, h, művelettípus).
- **Hiányzik:** egy tartalom alapú, sorrendtől és rétegindextől független strand-rekord. A rétegazonosító benne attribútum legyen, ne pozíció. Kellenek adapterek a fenti formákból.

### 3.4 Régió- és mintafelismerés, SNAKES — `PARTIAL`

**Értelmezés.** A „SNAKES” itt a `definy test snakes.stl` modellt jelenti: karcsú, egymásba fonódó, elágazó, túlnyúló tekercsek. A teszt- és futási anyag ezen a néven hivatkozik rá. A másik lehetséges jelentés, a kígyózó (szerpentin) raszter, csak a kalibrációs pályában létezik (`machine/calibration._serpentine_row`).

- **Forrás:**
  - `region_slicing.Volume.components`, `Problem.events` / `split` (szétválás és összeolvadás ott, ahol a sziget kettéválik);
  - `layer_toolpath.islands_of`, `Stack.branches`, `hanging_regions`;
  - rls kontúresemények;
  - `bead_scheduling.graph_summary` (szétválások, összeolvadások, leghosszabb lánc);
  - `build_orientation` (lapos irányok);
  - `geometry_knowledge` és `strategy_knowledge` (megfigyelések tárolása).
- **Élő bekötés:** a GUI a kontúresemények darabszámát mutatja; a többi csak szkriptből érhető el.
- **Bizonyíték (snakes, SLICE-TRIAL-01/02):**

  | Futás | Üresjárat |
  |---|---|
  | vízszintes | 123,8 m |
  | régiók | 51,6 m |
  | strandcsoportok, egyenletes réteg | 33,6 m |
  | strandcsoportok, helyi réteg | 24,6 m |

  Ennek ellenére mind a négy mód elutasítja a modellt:
  - 9 réteg metszete `SELF_INTERSECTION`, ez hálóhiba;
  - 101–107 mm magasan 5–10,6 mm-es alátámasztatlan szakaszok vannak ([CHECKPOINT-07 §8](CHECKPOINT-07_REPORT.md)).
- **Hiányzik:** mintacímkék, például karcsú, elágazó, áthidaló, túlnyúló, torony. Ezek a meglévő jellemzőkből (események, ágak, szakaszhosszak, szigetszélesség) szabályalapon képezhetők, új geometriai kernel nélkül.
- **Nem strand-feladat:** a snakes `SELF_INTERSECTION` rétegei hálójavítási kérdések (robust mód, GEOMETRY-REPAIR-02).

### 3.5 Rétegeken és régiókon átnyúló strandek — `PARTIAL`

- **Megvan (sorrend, egység szinten):**
  - A `bead_scheduling.Scheduler` egy egységet előbbre vehet a legalacsonyabb nyitott egységhez képest, legfeljebb `ahead` mm-rel.
    - Kipróbált értékek: 0 / 2 / 4 / 40 mm.
    - A snakes futásban 510 ADVANCE történt, a legnagyobb előresietés 39,9 mm volt.
    - Ezt a fejelérés (`Reach`, 360) és a fej-anyag ellenőrzés (`BeadStack.check`, 497) korlátozza.
  - A `region_slicing.Problem.order(plan, ahead)` (572) ugyanezt régiók szintjén teszi.
  - Helyi rétegvastagság régiónként: a random-part 191 helyett 128 réteg, 4,92 h helyett 3,24 h.
- **Hiányzik (strand-generálás):**
  - Nincs strand, amely egynél több referenciafelületen fut át.
  - Az M18 felületek folytonosak, de az M19 a strandet a csomóvonalaknál szétvágja, a normálisugrás pedig `TRANSITION_UNVALIDATED`.
  - Strand-szintű előresietés sincs: a legkisebb ütemezhető elem egy réteg egy szigete.

### 3.6 Helyi strand-támasz és lerakási függőségek — `PARTIAL`

- **Pontos szabály:**
  - `deposition_process.PriorBeadSupport` (183) és az M19 `FULL_BOTTOM_FACE_COVER_V1`: a strand alsó lapját a lekötött strandek felső lapjainak uniója fedje.
  - Az M19 `_History.support` (629) a lekötött strandek felső lapjait `(folt, szint)` kulcson keresi (644).
  - A PATH-BRIDGE ezt nem használja: a `GeometryContext` (`deposition_path.py:531–545`) rétegenként egyetlen `FlatSupport`-ot fogad.
- **Raszteres (gyors, közelítő):**
  - `layer_toolpath.Stack._ground`: támaszszög;
  - `bead_scheduling.dependencies` (306): SUPPORT/SHADOW;
  - `bead_scheduling.spans` (455): áthidalás vagy szabad vég; a `max_bridge_mm = 5.0` a kódban maga is „assumed”.
- **Tesztek:** `test_deposition_support` 11, `test_deposition_process` 10, `tests/test_nonplanar_deposition.py` 22, `test_bead_scheduling` 18.
- **Bizonyíték:**
  - FUNCTIONAL-DEMO-03: a lekerekített M06 keresztmetszetű strandeket a teljes alsólap-fedési szabály a 2. rétegen sosem fogadja el (0/760 elfogadott; téglalap-modellel 261 elfogadott, 499 elutasított). Ez nyitott modellezési döntés (áthidalás vagy részleges támasz).
  - Az M19 tóruszon 218-ból 12 elfogadott.
- **Hiányzik:**
  - strand-szintű, egységes támaszosztályozás: pontos fedés plusz raszteres előszűrés;
  - részleges támasz vagy áthidalás elfogadási szabálya (felhasználói döntés);
  - döntött támaszfelület: a döntött eset ma `DEPOSITION_UNRESOLVED`.

### 3.7 Függőségi gráf és alternatív érvényes sorrendek — `PARTIAL`

- **Forrás:**
  - `bead_scheduling`:
    - `dependencies`: DAG egységek közt, élfajták SUPPORT / SHADOW / ORDER / LEARNED;
    - `graph_summary`;
    - `Scheduler` (731): kész egységek halmaza, előresietés, költség, gépi ellenőrzés, legfeljebb 3 visszalépés, tanult élek;
    - `dry_runs` (1006): az `ahead` megválasztása próbafuttatással.
  - `region_slicing.search` (722): korlátos nyalábkeresés, az elutasított terveket is megőrzi az okkal.
  - M17 `global_route`:
    - `RouteInstance` (95): általános precedenciareláció;
    - `admissible` (150), `admissible_orders`, `search_exact` (≤ 5040 sorrend), `search_local` (2000-es keret), `seam_dp`.
    - A rétegsorrendet csak az `island_precedence` (400) rögzíti.
- **Bizonyíték:**
  - SLICE-TRIAL-02 futások;
  - M17: két torony 60 → 40 mm, négy torony 178,64 → 120,0 mm, tórusz 4,290 → 4,061.
  - A valódi futásokban a visszalépés egyszer sem lépett működésbe (0); csak teszt bizonyítja.
- **Hiányzik:** strand-szintű DAG, és az M17 korlátos keresésének összekötése ezzel a DAG-gal. Az érvényes sorrendek halmazát maga a DAG és az `admissible` ellenőrzés kifejezi; felsorolás nem kell.

### 3.8 Dinamikus anyagkövetés és ütközés — `IMPLEMENTED` (négy párhuzamos reprezentációval)

- **Forrás, négy anyagmodell:**

  | Anyagmodell | Hol | Mire jó |
  |---|---|---|
  | Orientált hasábok + AABB | `deposition_geometry.WorkpieceModel` (154) | bizonyítási szintek: fúvókacsúcs a strandben / modell-szilárdtestek metsződnek / söpört doboz diszjunkt / UNRESOLVED |
  | Cellaindex | M16 `collision.MaterialSpatialIndex` (148), `MaterialCandidateIndex` (189); a `CollisionWorld` használja | gyors jelöltszűrés |
  | Hozzáfűzéses SAT-történet | M19 `_History` (579), M20 `tip_plane_certificate` (271), `workpiece_check` | pontos ütközés és csúcssík-bizonyítás |
  | Raszteres magasságtérkép + burkok | `layer_toolpath.Stack` (304), `LayerMachine.head_gap` / `transition`, `bead_scheduling.Reach` / `BeadStack.check` / `way_between` | ütemezői előszűrés |

- **Élő bekötés:** a headless `CollisionWorld` csak statikus STL-t és fúvókacsúcs-teszt vizsgál, növekvő anyagot nem.
- **Korlátok:**
  - Forgó asztal lerakott anyaggal: `UNRESOLVED`.
  - `frame_posts`, Z-kocsik és teleszkópok: nincs modell.
  - TASK-04: a hívásonkénti O(N) újrarétegezés miatt 0,15 s/pont a 0. rétegen, 1,2 s/pont a 24.-en (FUNCTIONAL-DEMO-02).
- **Hiányzik:** egyetlen anyagtörténet, amelyet az ütemező és a kiértékelő közösen használ, LOD-láncként (AI-02 elv):
  1. raszter: előszűrés az ütemezőben;
  2. M16 index: jelöltszűrés;
  3. hasáb/SAT: pontos döntés.

### 3.9 Kapcsolódás, folytonosság, átmenetek — `PARTIAL`

- **Forrás:**
  - varrat és sorrend: `seam_selection.select_layer_seams` (123; az előző varrathoz horgonyozott lánc), `layer_toolpath.order_lines`, `slicer._insert_travel_segments` (677);
  - gépi átmenetek:
    - `deposition_path._travel_segments` (402): tanúsított `JOINT_LINEAR_5D`;
    - `motion_transition` (02.7.6A): asztalmozgás;
    - `LayerMachine.transition`;
    - `bead_scheduling.way_between` (700): PLAIN / HOP / LIFT;
  - pályageometria: M13 `path_subdivision` (húrhiba-korlát), M15 `orientation_interpolation`, PATH-POST `EXACT_COLLINEAR_MERGE_V1`.
- **Hiányzik:**
  - E>0 átmenet két strand között: az M19 csomóátmenete `TRANSITION_UNVALIDATED`, az M20-ban `BLOCKED_TRANSITION`;
  - visszahúzás- és előtöltés-modell;
  - nyitott strandek irányválasztása;
  - egységes emelési szabály: a CHECKPOINT-07 §8.12 szerint az alapvonal és az ütemező eltér.

### 3.10 Strandenkénti orientáció és inverz kinematika — `ISOLATED`

- **Forrás:**
  - `kinematics.MachineSimulator.apply_local_target` / `TriPointBed` (élő, a machine-csomag 325 tesztje);
  - `evolve_layer_travel.ContourMapper`: asztalpóz `R·n = +Z` mellett, FK-visszaút ≤ 1,5e-13 mm;
  - M20 `bridge_plan` (429): strandenként (span) egy rögzített póz, négy tanúsítvánnyal;
  - M14 `kinematic_jacobian`, M15 `orientation_interpolation`, `orientation_range`, `head_position_search`, `LayerMachine.tilt_limit` (359).
- **Élő bekötés:** az IK gépállapotokra él, strandre nem.
- **Tények:**
  - Döntött póz csak magasan az asztal fölött érhető el: 0,2-es meredekséghez z ≥ 40 mm kell, 0,3-hoz kb. 60–80 mm, 0,5-höz kb. 140 mm (M20).
  - Az első rétegnél bármely irányba csak 2,5° dőlés lehetséges, a legjobb irányba 11° (SLICE-TRIAL-01).
  - A PATH-BRIDGE rétegenként egy normálist fogad, az `adaptive_layers.LayerMachine` rétegenként egy motorállapotot.
- **Hiányzik:** strandenkénti orientáció-hozzárendelés. Alapértelmezés a referenciafelület normálisa (ez a mai viselkedés); opcionálisan elérhetőség alapján, a `tilt_limit` és az `orientation_range` határain belül.

### 3.11 Globális útvonal-optimalizálás és generációválasztás — `PARTIAL`

- **Forrás:**
  - M17 `global_route` (opt-in; sorrend és varrat; célfüggvény XY üresjárat);
  - `evolve_path` (02A), `evolve_layer_travel` (02B), `evolve_deposition` (03; csak varrat, csak a 0. réteg);
  - `path_post.pareto_flags` (választás nélkül);
  - `region_slicing.search`: tervválasztás „másodperc” árral, a támaszért és a fordulásért büntetéssel;
  - `bead_scheduling.dry_runs`, `build_orientation.find_orientation`.
- **Élő bekötés:** nincs.
- **Hiányzik:**
  - útvonal a strand-DAG-on, rétegeken át;
  - célfüggvény asztalfordulással és emeléssel: ma csak becslésként, a `Scheduler.cost`-ban;
  - a választás indoklásának rögzítése: a `strategy_knowledge` ezt részben tudja.

### 3.12 Szinkron ötengelyes időzítés — `MISSING`

- A `motion_5d` csak geometriai tanúsítványt ad. A `feed_mm_s` metaadat, nincs kiértékelve (173).
- Az M20-ban `TIME_LAW = 'TIME_LAW_UNRESOLVED'` (87): a profilban nincs sebesség-, gyorsulás- és rántáskorlát.
- Az egyidejű (szimultán) lerakás `UNRESOLVED`.
- A `layer_toolpath` és a `bead_scheduling` időadatai állandó sebességű becslések, csak összehasonlításra (20 / 100 / 10 mm/s).
- E-tengely-szinkron nincs.
- **Előfeltétel:** gépi dinamikai adatok (5. feladat, halasztott).

### 3.13 Irányhangolás, támaszcsökkentés, szerkezeti mérőszámok — `PARTIAL`

- **Forrás, döntések:**
  - `bead_scheduling.Scheduler._infill` (815): a kitöltés iránya és eltolása ott, ahol a legtöbb strand fekszik strandeken; `same_direction_max`;
  - `slicer` `cross_layer_infill` (894): `layer % 2` szerinti váltás;
  - `adaptive_layers`: döntés a túlnyúlás csökkentésére;
  - `build_orientation`: támasztérfogat és stabilitás;
  - `region_slicing` ár.
- **Forrás, mérőszámok:**
  - `layer_toolpath.Stack.summary`: lógó felület, strandeken fekvő hányad, stabilitási tartalék, ágak, támaszoszlopok;
  - `bead_scheduling.spans`: áthidalások, szabad végek;
  - `slicer.layer_support` (`ARC_LENGTH_SEGMENT_COVERAGE_V1`), `measure_layer_overlap`.
- **Hiányzik:**
  - strandenkénti mérőszámok: alátámasztott hányad, leghosszabb alátámasztatlan szakasz, irány a túlnyúlás irányához képest;
  - terhelésirány: kérésre FEA nélkül. Egyszerű helyettesítő a rétegközi érintkezési felület és az irányváltozatosság.

### 3.14 Önálló támaszgeometria és -tervezés — `MISSING`

- Csak mérés létezik:
  - `Stack` támaszoszlop-térfogat (felső becslés);
  - `build_orientation` támasztérfogat;
  - `hanging_regions`.
- A `path.SUPPORT` mozgástípus csak címke és megjelenítés.
- Támaszstrand nem keletkezik sehol.

### 3.15 Végső gyártási validálás és export — `PARTIAL`

- **Validálás:**
  - `deposition_path.evaluate_deposition_path` (699; hat független tengely) és `validate_deposition_record`;
  - `path_post.ConsistencyChecker` / `verify_stream`;
  - `nonplanar_motion.verify_bridge_plan`;
  - `region_slicing.verdict`, `bead_scheduling.verdict`;
  - `layer_toolpath` visszaolvasási ellenőrzések;
  - `motion_5d`: négy külön tanúsítvány.
- **Export:**
  - POST-IR: veszteségmentes, de csak `PATH_BRIDGE_01B_V1` rekordot fogad;
  - `path.py` CSV-segédek;
  - összehasonlító `palya.csv.gz`;
  - GUI `LAYER_SEQUENCE`: csak geometria.
- **Hiányzik:** G-code vagy vezérlőparancs. A fizikai állapot `NOT_QUALIFIED`, a gyártási állapot `NOT_READY`.

## 4. Rétegenkénti lerakást kikényszerítő feltételezések

**Osztályok:**
- **BLOKKOLÓ:** strand-módban kerülni vagy cserélni kell.
- **SZABÁLY:** függőségi élként kifejezhető, a hagyományos módban megtartandó.
- **GEOMETRIAI:** referenciafelületet ír le, maradhat.
- **TELJESÍTMÉNY:** sebességet vagy megjelenítést érint.

| ID | Hely | Feltételezés | Osztály | Teendő |
|---|---|---|---|---|
| LA-01 | `path.py:39`, `:73` | Minden pont egész rétegszámot hordoz, a szegmens rétege az első pontjáé: egy strand pontosan egy rétegé. | BLOKKOLÓ (adatmodell) | strand-rekord, benne `reference_surface_id` attribútum (STRAND-01) |
| LA-02 | `path.py:16`, `:71` | A szegmensazonosító folyamatszintű számlálóból jön, a generálási sorrendtől függ. | BLOKKOLÓ (azonosítás) | tartalom alapú azonosító (STRAND-01) |
| LA-03 | `slicer.py:704`, `:738` | `_planar_layers` és rétegenkénti ciklus: 1. réteg perem → kitöltés; 2. réteg az előzőhöz igazítva; `DEFAULT_ORIENTATION_LAYERS = (1,)` indexalapú dőlés. | SZABÁLY | a hagyományos mód alapvonala, változatlanul |
| LA-04 | `slicer.py:894` | A kitöltés iránya `layer % 2` szerint vált. | SZABÁLY | strand-attribútum lesz, nem sorrendfüggés |
| LA-05 | `slicer.py:677` | `_insert_travel_segments` a kibocsátási sorrendben láncol. | SZABÁLY | üresjárat a sorrendezés után |
| LA-06 | `seam_selection.py:123` | A varrat az előző réteg varratához horgonyzott lánc. | SZABÁLY | varrat a sorrend után (M17 `seam_dp`) |
| LA-07 | `reference_layer_sequence.py:897`, `:930` | A k+1. sík a k. sík + lépés az előző normális mentén; `previous_layer_id`; csak szomszédos párokat validál. | GEOMETRIAI | marad (referenciafelület) |
| LA-08 | `deposition_path.py:264–271`, `:279` | Összefüggő rétegablak és szigorú rétegsorrend kell. | BLOKKOLÓ (A-lánc) | strand-módban nem a PATH-BRIDGE validál (STRAND-03) |
| LA-09 | `deposition_path.py:477` | Egy réteg csak akkor rakható le, ha az előző kiválasztott réteggel alkotott párja VALID. | BLOKKOLÓ (A-lánc) | a DAG szülőire cserélni (STRAND-03) |
| LA-10 | `deposition_path.py:44`, `:75` | Csak `(0,0,1)` normálisú réteg rak le; rétegenként egy normális. | BLOKKOLÓ (A-lánc) | strandenkénti póz az M20 útján |
| LA-11 | `deposition_path.py:531–545` | Rétegenként egy `FlatSupport`; a `PriorBeadSupport` nincs bekötve, ezért a 2. rétegtől `SUPPORT_SURFACE_REQUIRED`. | BLOKKOLÓ (A-lánc) | M19 fedési szabály strandre (STRAND-01/03) |
| LA-12 | `learning/global_route.py:400` | `island_precedence`: különböző rétegek kontúrjai mindig rétegsorrendben. | SZABÁLY | a precedenciát a DAG adja (STRAND-02) |
| LA-13 | `learning/evolve_layer_travel.py` (modul-docstring), `evolve_deposition.py` | A réteg- és kontúrsorrend védett; csak varrat és üresjárat a szabadsági fok. | SZABÁLY | változatlan; a strand-mód nem ezen fut |
| LA-14 | `adaptive_layers.py:20`, `:261` | `LayerMachine`: egy motorállapot az egész rétegre, rétegenkénti dőléshatár. | SZABÁLY | hagyományos mód; strandenkénti póz az M20 útján |
| LA-15 | `adaptive_layers.Planner` | A rétegsíkok monoton családot alkotnak, a lerakottba nem merülnek, a 0. réteg vízszintes. | GEOMETRIAI | marad |
| LA-16 | `layer_toolpath.py:327`, `:483` | A `Stack.add` egész réteget (vagy a `BeadStack`-ben egész szigetet) ítél meg, a gépi ellenőrzés rétegenkénti. | SZABÁLY (felbontás) | strand-szintű ellenőrzés (STRAND-03) |
| LA-17 | `bead_scheduling.py:268`, `:857` | A legkisebb ütemezhető elem egy réteg egy szigete; benne rögzített sorrend: előbb a peremek, aztán a kitöltés. | SZABÁLY (felbontás) | csoport = strand vagy egység, választható (STRAND-02) |
| LA-18 | `bead_scheduling.py:312` | A függőségek magasság szerint rendezve, raszteren készülnek. | GEOMETRIAI (közelítés) | raszter előszűrés, pontos fedés (STRAND-01) |
| LA-19 | `bead_scheduling.Scheduler.advance` | Az előresietést a globálisan legalacsonyabb nyitott egységhez méri („rétegfront”). | SZABÁLY | `ahead` paraméter marad, front = DAG-front |
| LA-20 | `region_slicing.py:572` | Régión belül rétegsorrend; régiók közt `ahead`. | SZABÁLY | REGION szabály (STRAND-02) |
| LA-21 | `nonplanar_deposition.py:196`, `:644`, `:983–987` | `PathInput` egy szelethez tartozik; támasz csak az alatta lévő szint azonos foltjáról jöhet. A strandenkénti ellenőrzés sorrendfüggetlen, de a `LAYER_ORDER_DECREASES` jelzés miatt a terv nem lehet `MODEL_ACCEPTED`. | BLOKKOLÓ (tervszinten) | tervszinten DAG-elfogadhatóság (STRAND-03; az M19 változatlan) |
| LA-22 | `path_post.py:163` | A POST-IR csak `PATH_BRIDGE_01B_V1` rekordot fogad, a kontúrtábla rétegenkénti. | BLOKKOLÓ (kimenet) | új producer-típus vagy konverzió (STRAND-03, döntés) |
| LA-23 | GUI (`ui/reference_plane_preview.py`, `ui/layer_log.py`); TASK-04 `path_point_evaluator` | Léptetés, lejátszás és export rétegindex szerint; a TASK-04 anyagmodellje az előtagot hívásonként újraépíti. | TELJESÍTMÉNY / megjelenítés | nem kell hozzányúlni; a TASK-04-et a strand-lánc nem használja |

**Nem rétegfüggő, és ezt rögzíteni érdemes:**
- az M19 strandenkénti támasz-, anyag- és csúcsellenőrzése;
- az M20 `BLOCKED_BY_PREDECESSOR` szabálya, amely a támasz szülőjére épül;
- az M17 `RouteInstance` precedenciamodellje;
- a kumulatív E: bármely sorrendből származtatható.

## 5. Minimális integrációs architektúra

### 5.1 Elvek

1. **A réteg geometriai tulajdonság, nem sorrend.** A meglévő rétegsorozatok (rls, `adaptive_layers`, M18) változatlanul referenciafelületek maradnak. A strand rájuk hivatkozik.
2. **Egy strand-rekord, sok generátor.** Új geometriai kernel nincs. A meglévő generátorok kimenetét adapterek alakítják strand-rekorddá (AI-01).
3. **A sorrend az élekből következik.** Minden sorrendi kényszer (támasz, fejelérés, szabály) él egyetlen DAG-ban. A módok csak abban különböznek, milyen szabály-éleket adnak hozzá. Egy ütemező van.
4. **Egy anyagtörténet, LOD-lánccal.** Raszter az előszűréshez, M16 index a jelöltekhez, hasáb/SAT a döntéshez. Bizonytalan esetben `UNRESOLVED`, sosem „biztonságos”.
5. **Külön tanúsítványok.** GEOMETRY ∧ ACTUATOR ∧ MECHANICS ∧ INTERPOLATION, plusz SUPPORT és WORKPIECE. Ismeretlen ⇒ nem bizonyított.
6. **Alapértelmezett viselkedés bitre azonos.** Minden új elem opt-in.
7. **Nincs FEA és nincs kimerítő keresés.** Mohó, kész-halmaz alapú ütemezés korlátos visszalépéssel. Pontos sorrendkeresés csak az M17 5040-es határa alatt, fölötte korlátos helyi keresés.

### 5.2 Felépítés

```
STL ─► geometry_integration ─► referenciafelületek  (rls S0/S1/S2 · adaptive_layers · M18)      [változatlan]
                                     │
                                     ▼
       strandgenerátorok            (M02/M05/M07/M10 · layer_toolpath · bead_scheduling.phase_lines · M19 inset)  [változatlan]
                                     │ adapterek
                                     ▼
 ┌─ STRAND_V1 rekord ─────────────────────────────────────────────────────────────────────────────┐
 │ id = sha256(kanonikus: középvonal float-hex, w, h, M06-modell, típus, normális(ok), TCP-konvenció) │
 │ attribútumok: reference_surface_id, region/island, nyitott/zárt, szabad varrat/irány, provenance │
 └──────────────────────────────────────────────────────────────────────────────────────────────┘
                                     │
                                     ▼
 STRAND_DEPENDENCY_V1 DAG      élek: SUPPORT (pontos M19-fedés) · BRIDGE(l) / FREE_END (spans) ·
                               SHADOW (Reach) · ORDER (UNRESOLVED körül) · LEARNED (visszalépés)
                               előszűrés: layer_toolpath.Raster; döntés: M19 konvex kivonás
                                     │
                                     ▼
 SEQUENCE_POLICY               + POLICY élek és CHAIN kötések  (LAYER | REGION | CROSS_LAYER | HYBRID | CONTINUOUS)
                                     │
                                     ▼
 Ütemező                       bead_scheduling.Scheduler általánosítva: csoport = egység | strand;
                               kész halmaz, ahead, Reach, költség, ≤ N visszalépés;
                               a kész ablakon belül M17 search_local/seam_dp a DAG-precedenciával
                                     │
                                     ▼
 Strand-kiértékelő             egy hozzáfűzéses anyagtörténet (M16 index + M19 _History szemantika);
                               támasz, csúcs, munkadarab (WorkpieceModel / M20 csúcssík),
                               gép (Motion5DEngine, 4 tanúsítvány), póz (ContourMapper / M20 rögzített póz),
                               E=0 átmenetek (_travel_segments / LayerMachine.transition)
                                     │
                                     ▼
 STRAND_SEQUENCE_V1 rekord ─► POST-IR (új producer-típus) ─► [export: STRAND-05, halasztva]
```

### 5.3 A kért módok mint élhalmazok

| Mód | DAG-on felüli élek | Megjegyzés |
|---|---|---|
| Rétegenkénti (hagyományos) | POLICY: a k. referenciafelület minden strandje előbb, mint a k+1.-é; szigeten belül előbb a perem | Elfogadás: a mai sorrendet bitre azonosan adja vissza |
| Régiós | POLICY: rétegfront régión belül; régiók közt `region_slicing.order(plan, ahead)` | régió = `region_slicing.Region` |
| Rétegközi strand-sorrend | csak SUPPORT, SHADOW és `ahead` | a mai `bead_scheduling`, strand-felbontással |
| Hibrid | régiónként választott szabály (LAYER, REGION vagy CROSS_LAYER) | a szabály is a rekord része |
| Folytonos térbeli strand | CHAIN: egymást követő strandek kötelezően közvetlenül egymás után, E>0 átmenettel | Átmenet-törvény nélkül a CHAIN-kötés `UNRESOLVED`, nem fogadható el. Az ütemező kezeli, a kiértékelő nem fogadja el. |

### 5.4 Ami nem változik

- A rétegsorozatok, a metszet- és kontúrkernelek, az M06 anyagmodell és a 02.7.6B tanúsítványok.
- A PATH-BRIDGE / EVOLVE / PATH-POST A-lánc a mostani hatókörében.
- Az M18–M20 alapértelmezett útja.
- A GUI.
- A config-v1.2.

## 6. Megvalósítási feladatok

A hiányokat négy feladatba vontam össze. A sorrend: STRAND-01 → STRAND-02 → STRAND-03; a STRAND-04 a STRAND-01 után indulhat. Az ötödik adathiány miatt nem indítható.

```
STRAND-01 ──► STRAND-02 ──► STRAND-03 ──► (STRAND-05, adatok után)
    └───────► STRAND-04 ──────┘ (a támaszstrandek a 02/03 bemenetei)
```

Minden feladatra érvényes:
- az új teszt új fájlba kerül; a regiszterbejegyzés `PENDING`, amíg a tulajdonos jóvá nem hagyja;
- csak célzott tesztek futnak, teljes regresszió csak checkpointban;
- új külső függőség nincs.

### STRAND-01 – Strand-rekord és függőségi gráf

- **Lefed:**
  - 3: rekord és azonosító;
  - 6: támaszosztályozás;
  - 7: DAG;
  - 4: mintacímkék a meglévő jellemzőkből;
  - 13: strandenkénti mérőszámok.
- **Újrahasznosít:**
  - M19 fedési segédek (a `PriorBeadSupport`-on át);
  - `layer_toolpath.Raster`;
  - a `bead_scheduling.dependencies` élfajtái, valamint a `spans`, `Reach` és `neighbours`;
  - rls és `region_slicing` események;
  - `geometry_knowledge.parameters_sha256`.
- **Új:** egy modul, `core/slicing/strand_graph.py`, opt-in:
  - `Strand` és `strand_id`;
  - adapterek: `LayerPath`, `PathSegment`, M19 `PathInput`, PATH-BRIDGE `ContourTraversal`;
  - `build_dependencies`;
  - `classify` (ON_BED / SUPPORTED / BRIDGE(l) / FREE_END / UNRESOLVED);
  - címkék.
- **Elfogadási feltételek:**
  - **A1. Determinisztikus azonosító.** Két futás és megkevert bemenet ugyanazokat az azonosítókat és ugyanazt a gráf-hash-t adja.
  - **A2. Veszteségmentes adapterek.** A középvonal (float-hex), a w és a h azonos. A strandenkénti filament bitre egyezik a `LayerPath.filament` strandenkénti összegével.
  - **A3. Kompatibilitás.** A DAG körmentes. A SLICE-TRIAL-02 PLANAR sorrend (random-part, snakes) a DAG topologikus sorrendje, 0 sértéssel.
  - **A4. Egyezés az egységszintű gráffal.** Egységekre összevonva a SUPPORT/SHADOW élek egyeznek a `bead_scheduling.dependencies` éleivel a random-parton és a snakesen. Ahol a felbontás miatt eltérnek, az eltérés tételesen fel van sorolva.
  - **A5. Teljes osztályozás.** Minden strand pontosan egy támaszosztályt kap. A snakes ismert, 5 mm-nél hosszabb alátámasztatlan szakaszai (CHECKPOINT-07 §8: kb. 52–54 a `SELF_INTERSECTION` fölött, továbbá 101–107 mm-en) BRIDGE vagy FREE_END osztályt kapnak.
  - **A6. Mért futásidő.** A gráfépítés ideje mérve és riportolva, a mai egységszintű `dependencies` lépéssel összevetve.
  - **A7. Nincs mellékhatás.** A meglévő modulok hash-e és kimenete változatlan.
- **Döntést igényel:** `max_bridge_mm` (ma 5,0, „assumed”); részleges támasz lekerekített strandre (FUNCTIONAL-DEMO-03); mely mezők alkotják az azonosítót (javaslat: geometria, folyamat és típus; generátorverzió csak a provenance-ban).

### STRAND-02 – Szabályvezérelt ütemező és útvonalválasztás

- **Lefed:**
  - 5: rétegközi sorrend;
  - 7: alternatív sorrendek;
  - 11: útvonal és generációválasztás;
  - 13: kitöltésirány.
- **Újrahasznosít:**
  - `bead_scheduling.Scheduler` (`advance`, `cost`, `pick`, visszalépés), `dry_runs`;
  - `region_slicing.order`;
  - M17 `RouteInstance`, `admissible`, `search_local`, `seam_dp`: precedenciaként a DAG ablakra szűkített része, az `island_precedence` helyett.
- **Új:** `SequencePolicy` (élhalmaz-generátor az 5.3 szerint) és egy vékony réteg, amely az ütemezőt strandcsoportokkal hajtja. Ha a `Scheduler`-t paraméterezni kell, az alapértelmezett útnak bitre azonosnak kell maradnia.
- **Elfogadási feltételek:**
  - **B1. LAYER mód.** A random-part és a snakes strandsorrendje bitre azonos a SLICE-TRIAL-02 PLANAR soráéval. Az üresjárat és az extrudált hossz egyezik.
  - **B2. CROSS_LAYER mód, csoport = egység.** Pontosan visszaadja a SLICE-TRIAL-02 BEADS sorait:
    - snakes: üresjárat 24 622,77 mm, címkék KEEP 880 / ADVANCE 510 / SWITCH 27 / MERGE 74;
    - random-part: üresjárat 23 685,77 mm, 128 réteg.
  - **B3. REGION mód.** Visszaadja a REGIONS sort.
  - **B4. Független ellenőrzés.** Minden kiadott sorrend átmegy az `admissible(DAG ∪ POLICY)` ellenőrzésen, amely független az ütemezőtől.
  - **B5. Strand-felbontás.** A CROSS_LAYER strand-felbontású eredményei (üresjárat, emelések, asztalfordulások, előresietés) riportolva az egységszintűhöz képest. Javulási küszöböt nem állítunk fel, mert nincs adat hozzá.
  - **B6. Korlátos keresés.** Pontos keresés csak ≤ 5040 elfogadható sorrendnél; a keretek rögzítve. Kimerítő keresés nincs.

### STRAND-03 – Sorrendfüggetlen strand-validálás: anyag, póz, mozgás, rekord

- **Lefed:**
  - 8: egy anyagtörténet;
  - 10: strandenkénti póz;
  - 9: E=0 átmenetek;
  - 15: validálás és rekord;
  - az LA-08…11, LA-21 és LA-22 megkerülése.
- **Újrahasznosít:**
  - M16 `MaterialSpatialIndex`;
  - M19 támasz-, csúcs- és SAT-szabályok; síkbeli strandre lapos M18-profil, amely az M18 szerint ≤ 7e-15 eltéréssel a planáris szeletelőre redukál;
  - `WorkpieceModel`;
  - M20 `tip_plane_certificate`, `machine_check`, `ContourMapper`;
  - `Motion5DEngine` (4 tanúsítvány);
  - `deposition_path._travel_segments`, `LayerMachine.transition`.
- **Új:** `core/slicing/strand_evaluate.py`:
  - hozzáfűzéses történet;
  - `BLOCKED_BY_PREDECESSOR` a DAG-szülőkre;
  - tervszintű elfogadás DAG-elfogadhatósággal: az M19 `LAYER_ORDER_DECREASES` csak információ, az M19 maga változatlan;
  - `STRAND_SEQUENCE_V1` rekord és POST-IR-producer.
- **Elfogadási feltételek:**
  - **C1. Hagyományos kompatibilitás.** A FUNCTIONAL-DEMO-03 kétrétegű kockáján a hagyományos sorrend strandenként ugyanazt az elfogadást és elutasítást adja, ahol a modellek egyeznek (téglalap: 261 elfogadott, 499 elutasított). Ahol eltér, indoklással.
  - **C2. Rétegközi sorrend.** A random-part rétegközi sorrendjében minden strand vagy mind a hat tanúsítványt megkapja, vagy megnevezett `UNRESOLVED` okot. Forgó asztal anyaggal `UNRESOLVED` marad; enyhített feltétel nincs.
  - **C3. Sorrendfüggetlenség.** Két elfogadható sorrendben, azonos lekötött szülőhalmaz mellett a strand támaszítélete azonos (tulajdonságteszt).
  - **C4. Teljesítmény.** Anyagellenőrzés indexszel, pontonkénti O(N) újraépítés nélkül. A strandenkénti idő mérve a random-parton.
  - **C5. Nincs mellékhatás.** A PATH-BRIDGE, M19 és M20 alapértelmezett útjának hash-e változatlan; a célzott tesztek zöldek.
- **Döntést igényel:** a POST-IR sémabővítése (második elfogadott `pathir_version`) vagy konverzió `PATH_BRIDGE_01B_V1`-re.

### STRAND-04 – Önálló támaszstrandok

- **Lefed:** 14 és 13 (támaszcsökkentés mérése), a 2. képesség támaszrésze.
- **Újrahasznosít:**
  - `Stack.hanging_regions`, `build_orientation` támaszoszlopok: régió-felső becslés;
  - M05 `ScanRegion`: kitöltés a referenciafelületeken;
  - STRAND-01 osztályozás és DAG.
- **Új:** támaszstrandok csak a FREE_END / BRIDGE_TOO_LONG strandek és a lógó régiók alá. `SUPPORT` típusú strandként kerülnek a DAG-ba; szülőjük az asztal vagy a modell, gyermekük a megtámasztott strand. A határfelületi rés paraméter.
- **Elfogadási feltételek:**
  - **D1. Lefedés.** A `2x_house_v5`-ön és az `art_vase_3`-on minden korábban alátámasztatlan strandnek van szülőlánca az asztalig vagy a modellig, vagy megnevezett `UNRESOLVED` okot kap.
  - **D2. Nincs lebegő támasz.** A támaszstrandok maguk is átmennek a STRAND-01 osztályozáson.
  - **D3. Konzisztens térfogat.** A támasztérfogat ≤ a `build_orientation` oszlopbecslése.
  - **D4. Nincs mellékhatás.** Ahol nem kell támasz (random-part), ott 0 támaszstrand és változatlan kimenet.
- **Döntést igényel:** határfelületi rés, támasz-raszterköz, támaszkodhat-e a támasz a modellre, eltávolíthatósági mérőszám.

### STRAND-05 (halasztott) – Időtörvény, szinkron 5D mozgás, E>0 átmenetek, export

- **Lefed:** 12; a 9. képesség E>0 része; a 15. képesség exportrésze; a folytonos térbeli strand elfogadása.
- **Nem indítható.** A gépprofilban nincs tengelyenkénti sebesség-, gyorsulás- és rántásadat, nincs extruder-térfogatáram-korlát, és nincs vezérlőcél-döntés (Klipper). Ezek nélkül minden küszöb kitalált volna.

## 7. Felhasználói döntést igénylő kérdések

1. Az alátámasztatlan szakasz megengedett hossza (`max_bridge_mm`; ma 5 mm, „assumed”).
2. Részleges támasz szabálya lekerekített (M06) strandre, mert a teljes fedés elvben sem teljesülhet.
3. Szigeten belül a „perem a kitöltés előtt” kemény szabály (POLICY él) vagy csak alapértelmezés legyen-e.
4. Az `ahead` alapértéke strand-módban (eddig kipróbálva: 0 / 2 / 4 / 40 mm).
5. Mely mezők alkossák a strand-azonosítót.
6. POST-IR: sémabővítés vagy konverzió.
7. Gépi dinamikai adatok és exportcél (STRAND-05).
8. Az új teszt-regiszterbejegyzések jóváhagyása feladatonként.

## 8. Ellenőrzés

**Futtatott parancsok, mind csak olvasók:**
- forrásfa-listázás;
- AST-alapú fordított importgráf a `core`, `scripts`, `tests` és belépési pontok fölött (scratchpad-szkript);
- docstring- és szimbólumkivonatok;
- tesztmetódus-számlálás;
- `git rev-parse HEAD`;
- `git diff --stat` a core nem-GUI moduljaira és a konfigurációra;
- `git status --porcelain` sha256-tal a riport előtt.

**Nem futott:** egyetlen teszt sem; a teljes regresszió kifejezetten tiltva volt. A tesztelt státuszok a CHECKPOINT-07 regressziójára épülnek (1. fejezet).

**Csak olvasás ellenőrzése:**
- A riport előtt: `git status --porcelain` sha256 `a0762f9f…beaa`, 200 sor.
- A riport után 201 sor. Az egyetlen új sor `?? docs/reports/STRAND-00_REPORT.md`; nélküle a sha256 ugyanaz (`a0762f9f…beaa`). Más fájl nem változott.

## 9. Tények és javaslatok elkülönítése

- **Tény (kódból, gitből, meglévő futásokból):** az 1–4. fejezet, a 3. fejezet számai és a 8. fejezet.
- **Javaslat (nem valósítottam meg):** az 5–7. fejezet. A feladatnevek (STRAND-01…05) és a modulnevek (`strand_graph.py`, `strand_evaluate.py`) javaslatok. A küszöbök és szabályok a 7. fejezetben felsorolt döntésekig nyitottak.
