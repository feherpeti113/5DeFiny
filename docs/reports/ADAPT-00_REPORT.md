# ADAPT-00 – Audit: a szeletelési lánc, a szürke rétegek, a vastagság és a generációk útja

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `f423869b` (tag `strand-02`) + a meglévő, nem véglegesített munkafa · 2026-12-12
**Jelleg:** csak olvasó audit. Termékkód, teszt, tesztregiszter, gép- és szeletelési profil **nem változott**. Commit, tag, G-kód, teljes regresszió és ADAPT-01 nem készült.
**Fizikai státusz:** `NOT_QUALIFIED`. A riport gyártási alkalmasságot nem állít.
**Útvonalak:** a forrás a `versions/v2.0.12/source/` alatt van. A `core/...` hivatkozások ehhez képest relatívak, a `fájl:sor` a jelenlegi munkafa sorszáma. A `scripts/`, `headless_results/`, `logs/`, `main.py`, `batch_slice.py` és `fiveaxis_headless.py` a repó gyökerében van.

## Eredmény

1. **A GUI nem futtatja a szál- és gyöngyláncot.** A `main.py` → `MainWindow` út csak referenciasíkos metszeteket készít és rajzol (`reference_plane_slicing` + `reference_layer_sequence`). Szigetet, gyöngypályát, szálat, ütemezést és anyagmennyiséget nem számol. A gépnézet szerszámpálya-vonalai kizárólag a kalibrációs kocka pályáját mutatják (`core/ui/main_window.py:156`, `:2924`). A `layer_toolpath`, `bead_scheduling`, `strand_graph`, `strand_orientation`, `strand_schedule`, `adaptive_layers` és `region_slicing` modult csak a `scripts/` próbaszkriptjei érik el (1.1).
2. **A szürke réteg a GUI-ban `UNRESOLVED` vagy `NOT_VALIDATED` státuszt jelent** (`#8c8c8c`, `core/ui/reference_plane_preview.py:83–88`, szerep: `:1271`, `:1278`). A snakes legutóbbi GUI-futásában (2026-12-10, legacy mód) a 36 szürke réteg oka **nem `SELF_INTERSECTION`**. Az okok:
   - `DEGENERATE_SLICE`: nyitott lánc és nem-manifold él a javítatlan hálón;
   - `ADJACENT_PAIR_UNRESOLVED`: egy degenerált szomszéd továbbterjedése.

   Robusztus módban ugyanezek a lappárok `SECTION_AMBIGUOUS_MATERIAL` jelzéssel szürkítik a rétegeket, továbbterjedés nélkül (2.4–2.6).
3. **A kilenc korábbi `SELF_INTERSECTION` sor most is ugyanaz.** A kilenc réteg (síkszeletelő 105–110. és 113–115.) a jelenlegi próbaúton is elutasított, **mind az öt** vágási aránynál (0,5 / 0,4 / 0,6 / 0,3 / 0,7). A keresztező lapok ugyanazok: 287×2371, 287×2370, 279×2380, 280×2379. A keresztezési pontok ≤ 1e-9 mm-en belül egyeznek a GEOMETRY-REPAIR-01 koordinátáival (2.5).
4. **A GUI rétegszáma és vágósíkja nem egyezik a síkszeletelőével.** GUI: n. réteg (1-től) a z = 0,2·n síkon. Síkszeletelő: k. réteg (0-tól) a középsíkon, z = 0,2·(k + 0,5). A próbaút a réteg tetejétől lefelé vág. A GUI „105. réteg” tehát a z = 21,0 mm sík, a történeti „105. réteg” a z = 21,1 mm sík (2.4).
5. **A 0,05–0,30 mm-es vastagságtartományt semmi nem generálja, csak a `strand_schedule` ellenőrzi** (`core/slicing/strand_schedule.py:156–157`, `:510–514`). A ténylegesen keletkező vastagság:
   - GUI: nincs; a lépésköz vizualizációs, legalább 0,2 mm, egy tizedesjegy;
   - síkszeletelő: egyenletes;
   - dőlő/regionális rétegek: [0,5·lépés, min(1,5·lépés, szélesség)] (`min_gap_ratio` = 0,5), vagyis 0,2 mm-es lépésnél 0,10–0,30 mm.

   A csúcsonkénti vastagság a szálrekord JSON-jában min/max párrá lapul, a `PathPoint`-ban egyáltalán nincs (3. fejezet).
6. **A generációkat semmi nem olvassa vissza.** A STRAND-02 generációi csak a `headless_results/` fájljaiba kerülnek. A következő szeletelési futás egyetlen tárolt jelöltet sem használ, és geometriát sem változtat. Futások között csak a STRAND-01 orientáció-gyorsítótára kerül újra felhasználásra, azt is csak a `scripts/strand_02_trial.py`, azonosság-ellenőrzés után. A geometriai tudástárból a GUI csak egy tájékoztató szöveget olvas ki (4. fejezet).
7. **A legkisebb ADAPT-01 javasolt hatóköre** (7. fejezet): a STRAND-02 front tárolása verziózott, azonosság-kulcsos formában, és visszaolvasása a következő headless futás 0. generációjába. A tárolt megfigyelésből így jelölt-újrahasznosítás lesz. Geometria-, GUI- és algoritmusváltozás nélkül.

## 0. Módszer, jelölések

- **Forrás:** a kód olvasása, a meglévő bizonyítékok (GEOMETRY-REPAIR-01/02, SLICE-TRIAL-02, STRAND-01/02, GUI-export, futási napló) és két új, csak olvasó diagnosztika a `headless_results/adapt_00/diag/` alatt. A diagnosztikák termékkódot nem módosítanak, csak ebbe a mappába írnak:
  - `snakes_sections.py` → `snakes_sections.json`, futásidő 47,7 s;
  - `reachability.py` → `reachability.json`;
  - a keresztezési pontok számítása → `crossings.txt`.
- **Tesztet nem futtattam.** A feladat nem kért tesztet, a teljes regressziót kizárta, és kód nem változott.
- **Rétegszámozás**, mert három különböző van:
  - a GUI üzenetei és a futási napló 1-től számoz;
  - a GUI-export (`LAYER_METRICS.csv` `index`) és a síkszeletelő/próbaút `k` értéke 0-tól.
- **Koordinátakeretek:**
  - GUI és GEOMETRY-REPAIR-01: az eredeti STL XY-ja, Z = 0 a legalsó ponton;
  - próbaút (SLICE-TRIAL/STRAND): a `build_orientation` mátrixa szerint XY-ban (−7,829092; −1,135414) mm-rel eltolva, forgatás 0°, Z azonos (`orientation_matrix`, `snakes_sections.json`).

## 1. Belépési pontok és átadások

### 1.1 Elérhetőség (statikus importgráf)

Forrás: `headless_results/adapt_00/diag/reachability.json`. Ez statikus importgráf: egy elérhető modul nem bizonyítja, hogy minden függvénye fut.

| Belépési pont | Elért `core` modul | Szeletelési modulok |
|---|---|---|
| `main.py` (GUI) | 82 / 114 | `slicer`, `path`, `reference_plane_slicing`, `reference_layer_sequence`, `geometry_*`, `planar_*`, `perimeter_*`, `extrusion_math`, `seam_selection`, `triangle_index`, `point_grid`, `nonplanar_layers`, `path_subdivision` |
| `fiveaxis_headless.py` | 49 | ugyanezek (a `geometry_integration` miatt) |
| `batch_slice.py` | 48 | ugyanezek |

- **Csak szkriptből elérhető (kísérleti), 27 modul:**
  - `adaptive_layers`, `region_slicing`, `build_orientation`, `layer_toolpath`, `bead_scheduling`, `strategy_knowledge`;
  - `strand_graph`, `strand_orientation`, `strand_schedule`, `machine.machine_dynamics`, `learning.global_route`;
  - a `deposition_*` és `nonplanar_deposition` / `nonplanar_motion` modulok, a `path_post`, az `evolve_*` modulok, a `motion_5d*` és a `logcode`.
- **A gráfból egyik sem éri el, 5 modul:** `core.ui.gui_actions` (csak a `test_main_window_actions.py` használja), `machine.klipper`, `machine.toolpath_follower`, `machine.workspace_map`, `learning.kinematic_reference`. Az utóbbit két szkript nem szabványos importtal tölti be. Ezt nem vizsgáltam tovább.

### 1.2 Aktív GUI-lánc (STL → metszetek → rajz)

| # | Átadás | Hely |
|---|---|---|
| 1 | Indítás: `MainWindow(...)` | `main.py:27` |
| 2 | STL-választás → háttérfeladat | `core/ui/main_window.py:3118` `import_stl` → `:3126` `_start_model_job('load', …)` (húzás: `:3147`) |
| 3 | Betöltés a munkaszálban | `core/ui/model_jobs.py:87` `_load` → `:91` `load_stl` → `:97` `gi.prepare(mode)` (nem legacy) → `:101` `_prepare_slicing` → `:109` `rps.prepare_mesh` |
| 4 | Eredmény a GUI-szálon | `core/ui/main_window.py:2694` `_model_job_succeeded` → `:2699` `_accept_geometry_preparation` → `:2700` `use_prepared` → `:2701` `_replace_model` |
| 5 | Metszet-ellenőrző bekötése | `core/ui/main_window.py:1821` `_apply_geometry_preparation` → `:1829–1830` `section_validator` (`core/slicing/geometry_integration.py:227–232`: legacy módban `None`) |
| 6 | Modell a szeletnézetbe | `core/ui/main_window.py:1718` `_sync_reference_plane_model` → `:1741` `preview.set_mesh` → `core/ui/reference_plane_preview.py:642` |
| 7 | Egy sík (nem rétegsorozat) | `core/ui/reference_plane_preview.py:684` `update_view` → `:692` `rps.slice_at` → `:695–696` ellenőrző |
| 8 | „Rétegek generálása” | `core/ui/reference_plane_preview.py:1027` `start_layer_generation` → `:1041` `rls.LayerSequenceBuilder` |
| 9 | Háttérszál | `core/ui/reference_plane_preview.py:1058` `_poll_generation` → `:1066` `LayerJob` → `core/ui/model_jobs.py:205` `launch` → `core/ui/layer_jobs.py:37` `run` → `:40` `builder.step` |
| 10 | Metszetsík és metszés | `core/slicing/reference_layer_sequence.py:878` `step` → `:893–897` sík-Z → `:905` `ReferencePlane.make` → `:914` `SliceCache.get` → `:917` `rps.slice_mesh` (`core/slicing/reference_plane_slicing.py:464`) |
| 11 | Rétegellenőrzés | `core/ui/layer_jobs.py:51` `check` → `:55` `builder.finish` → `core/slicing/reference_layer_sequence.py:945` `validate_sequence` (`:1156`) |
| 12 | Metszet-érvényesség (normalizált / robusztus) | `core/ui/layer_jobs.py:58` → `core/slicing/geometry_integration.py:411` `apply_to_layer_sequence` |
| 13 | Átvétel és rajz | `core/ui/reference_plane_preview.py:1126` `_finish_generation` → `:1150` `layers_finished` → `:1187` `set_active_layer` → `:782` `redraw` → `:1320` `_draw_layers` (3D `:1337`, XY `:1408`, U–V `:1449`) |
| 14 | Tudásgyűjtés (opt-in) | `core/ui/main_window.py:1797` jel → `:1878` `_collect_layer_validity` → `:1855` `_collect_geometry` |

- **Sziget a GUI-ban nincs külön objektumként.** Csak zárt kontúrok vannak, `nesting_depth` értékkel: a páratlan mélységű kontúr lyuk (`core/ui/reference_plane_preview.py:98`, `:1467`).
- **Gyöngypálya, szál és anyagszámítás a GUI-ban nincs.** Az `ExtrusionParams` csak egy névleges túlnyúlás-címkét ad (`gyárthatóság: NOT_EVALUATED`, `core/ui/reference_plane_preview.py:955–958`).
- **A gépnézet** (`core/ui/viewport_gl.py:117–128`, `:383–399`) a `self.segments` listát rajzolja. Ez csak a kalibrációs kocka pályája (`core/machine/calibration.py:94`, `core/ui/main_window.py:2911–2924`). Új STL betöltésekor üres lesz (`core/ui/main_window.py:2812`).

### 1.3 Aktív headless utak

| Út | Lánc | Szál / gyöngy / anyag |
|---|---|---|
| `fiveaxis_headless.py` (a GUI HEADLESS lapja indítja `QProcess`-szel, `core/ui/headless_panel.py:276`) | kinematika és ütközés-visszajátszás. STL-nél `prepare_stl_geometry` (`fiveaxis_headless.py:405`) → `:413` `gi.prepare_file`; a csúcs-STL vizsgálat az **eredeti** felülettel (`:407–408`, `add_stl_check` `:444`) | nem szeletel |
| `batch_slice.py` | `main` (`:36`) → `slicer.generate_planar_segments` (`:197`; `core/slicer.py:738`) → `_planar_layers` (`core/slicer.py:857`) → `_slice_contours` (`:870`) → szigetazonosítók (`:904`) → `sections.section(thickness)` (`:912`) → `e` (`:922`) → `PathPoint` / `PathSegment` (`:923`, `:927`) | kontúr- és kitöltőpálya, `e`, anyagmennyiség: Δe·A<sub>fil</sub> (`batch_slice.py:218–219`). Szál és ütemezés nincs |

### 1.4 Kísérleti lánc (csak szkript)

| Lépés | Hely |
|---|---|
| Modell: tájolás + ROBUST előkészítés | `scripts/slice_trial_01_toolpaths.py:418` `load` (`bo.find_orientation`, `gi.prepare(…, gi.ROBUST)`) |
| Síkrétegek | `core/slicing/adaptive_layers.py:158` `planar_layers`; dőlő: `adaptive_planes` (`scripts/slice_trial_01_toolpaths.py:457`) |
| Metszet, szigetek, belső eltolás, kitöltés | `core/slicing/layer_toolpath.py:102` `layer_geometry` (vágási arányok: `PathSettings.shares`, `:52`; szigetek: `islands_of`, `:89`) |
| Gyöngypálya | `core/slicing/layer_toolpath.py:211` `layer_path` → `:183` `LayerPath` |
| Gyöngyütemezés | `scripts/slice_trial_02_beads.py:103–105` → `core/slicing/bead_scheduling.py:268` `units_of`, `:306` `dependencies`, `:1037` `schedule` |
| Szálmodell | `scripts/strand_01_trial.py:99–102` → `core/slicing/strand_graph.py:461` `build` → `:489` `layer_geometry` → `:513` `layer_path` → `:519` `make_strand` |
| Orientációk | `core/slicing/strand_orientation.py` (`PoseEvaluator`, `scripts/strand_02_trial.py:386`) |
| Szálütemezés, generációk | `scripts/strand_02_trial.py:222` `StaticCache` → `:223` `UnitPlan` → `:243` `schedule_mode` → `:273` `optimise` (`core/slicing/strand_schedule.py:1622`) |
| Anyag | `core/slicing/layer_toolpath.py:198–206` (térfogat Simpson-szabállyal a gyöngykeresztmetszetből), `:472` `Stack._mass` (térfogat, tömegközéppont, stabilitás). A szálmodellben: `core/slicing/strand_graph.py:528` |
| Rajz | matplotlib PNG a szkriptekben (`draw_layers`, `draw_view`, `scripts/slice_trial_01_toolpaths.py:275`, `:334`). A GUI nem rajzolja |

### 1.5 Összegzés szakaszonként

| Szakasz | GUI (aktív) | `batch_slice.py` (aktív) | Próbaszkriptek (kísérleti) |
|---|---|---|---|
| Metszet | referenciasík (`rps.slice_mesh`) | `slicer._slice_contours`, középsík | `layer_geometry`, 5 vágási arány |
| Sziget | nincs (csak kontúr + mélység) | `island_id` a szegmensen | `islands_of`, `IslandRecord` |
| Gyöngypálya | nincs | `PathSegment` (perimeter / infill) | `LayerPath` |
| Szálütemezés | nincs | nincs | `bead_scheduling`, `strand_schedule` |
| Anyag | nincs (`NOT_EVALUATED`) | Δe·A<sub>fil</sub> | `LayerPath.volume`, `Stack._mass` |
| Rajz | matplotlib (3 nézet) + GL gépnézet | CSV | PNG |

## 2. Szürke színek, státuszjelzők, kiválasztás

### 2.1 Hol keletkezik szürke

| Szín | Jelentés | Hely |
|---|---|---|
| `#8c8c8c` | réteg `unresolved` szerepben: `UNRESOLVED` **vagy** `NOT_VALIDATED` | `core/ui/reference_plane_preview.py:83–88` (`LAYER_COLORS`, `LAYER_STATUS_COLORS`), szerep: `:1271`, `:1278` |
| `#8a8a8a` | `EMPTY_SLICE` felirat az U–V nézetben (a `DEGENERATE_SLICE` felirata piros) | `:57–58`, `:1494–1498` |
| `#aec7e8` (halványkék, szürkének látszhat) | `later`: az aktív utáni rétegek, csak „Teljes rétegsorozat” módban | `:83`, `:1275–1276` |
| `#9fb3c8` / `#7d8fa3` | az STL-háló (kékesszürke, áttetsző) | `:1345` |
| `#999999` / `#aaaaaa` | szomszédos referenciasíkok (egysíkos nézet) | `:825–826` |
| `#bbbbbb`, `#cccccc`, `#e3e3e3` | befoglaló doboz, tengelyek, rács | doboz: `:924`, `:1416`; tengely: `:919–920`; rács: `:918`, `:1414`, `:1458` |
| `(.50, .50, .50, .25)` | átmeneti mozgás a gépnézetben (csak a kalibrációs kockáé) | `core/ui/viewport_gl.py:121` |
| `(.55, .55, .55, .55)` | gerenda a gépnézetben | `core/ui/viewport_gl.py:90` (CPU: `core/ui/viewport.py:67`) |

### 2.2 A státusz útja a színig

1. **`rps.slice_mesh`** (`core/slicing/reference_plane_slicing.py:520–522`). `DEGENERATE_SLICE`, ha:
   - a sík lapot tartalmaz,
   - nyitott lánc van,
   - nem-manifold él van,
   - érintő hurok van,
   - csak töredék vagy csak érintés keletkezik.

   `usable` csak `VISIBLE` / `MULTI` lehet.
2. **`validate_sequence`** (`core/slicing/reference_layer_sequence.py:1200–1225`):
   - jelzők: `EMPTY_SLICE`, `DEGENERATE_SLICE`, `TILT_ABOVE_PROFILE_MAX`, `ADJACENT_PAIR_INVALID`, `ADJACENT_PAIR_UNRESOLVED`, `NONADJACENT_CROSSING`;
   - bármely jelző, amely nem hiba, `UNRESOLVED` (`:1221`);
   - a párelemzés degenerált szomszédnál `UNRESOLVED` (`:1086–1135`), ezért **a degenerált réteg mindkét szomszédja is szürke lesz** (`:1215`);
   - alapérték: `NOT_VALIDATED` (`:541`).
3. **`gi.apply_to_layer_sequence`** (`core/slicing/geometry_integration.py:411–431`, csak normalizált vagy robusztus módban):
   - egy `REJECTED` metszet `SECTION_<ok>` jelzőt kap (`:422`);
   - a `GEOMETRY_OK` státusza `UNRESOLVED` lesz (`:426`);
   - **a párelemzés nem fut újra**, ezért itt a szomszédok nem szürkülnek.
4. **`layer_styles`** (`core/ui/reference_plane_preview.py:1256–1285`):
   - az aktív előtti nem-`OK` réteg `unresolved` szerepet kap, kivéve a `GEOMETRY_INVALID`-ot;
   - ha a „Hibás rétegek kiemelése” be van kapcsolva (alapérték: igen, `:353–355`), **minden** nem-`OK` réteg látható és szürke, az aktív utániak is (`:1277–1279`);
   - a rétegnézet alapértéke „Összes korábbi” (`:351`).

### 2.3 Kiválasztás

- **Megjelenítési módok** (`core/ui/reference_plane_preview.py:80–82`): aktív, szomszédok, összes korábbi, teljes, aktív + hibás. Ezek csak láthatóságot és vastagságot állítanak, újraszeletelés nincs (`:1251–1254`).
- **Ritkítás:** 100 000 pont felett (`core/ui/layer_outlines.py:8`, `:14–17`) a `choose` (`:46–61`) mindig kirajzolja az aktív réteget és két szomszédját. Utána a hibásakat (`invalid` / `unresolved`) a keret feléig, végül a többit egyenletesen.
- **A snakes exportjában 99 816 pont van**, közvetlenül a ritkítási küszöb alatt, így mind a 36 szürke réteg kirajzolódott. Az export állapota: `display_mode = previous`, `show_invalid = true`, aktív réteg 0 (`LAYER_SEQUENCE.json` `gui_state.layer_sequence`). A képen tehát az 1. réteg piros, a 36 nem igazolt réteg szürke, a többi rejtett.

### 2.4 A kilenc történeti sor és a jelenlegi futások

**Modell:** `definy test snakes.stl`, fájl-SHA `a0262842…`.

**A négy összevetett forrás:**

| Forrás | Futás | Profil | Háló |
|---|---|---|---|
| Történeti (GEOMETRY-REPAIR-01 / -02) | `rootcause/rootcause.json`, `shared_api_c/shared_api.csv` (2026-12-05/06) | gépprofil nélkül (`env_profile: null`); csak geometria, rétegmagasság 0,2 mm | GR-01 normalizált, ill. GR-02 előkészített, 3228 lap |
| Jelenlegi próbaút | SLICE-TRIAL-02 `vizszintes/retegek.csv` (2026-12-09); erre épül a STRAND-01/02; újraszámolva: `adapt_00/diag` | `config-v1.2` | ROBUST, `ced06f01…`, 3228 lap, eltolt XY-keret |
| Jelenlegi GUI | 2026-12-10, `logs/slicer_runtime_0136.log`; export: `headless_results/task_02_07_06b_vis_03/gui_exports/20261210-164627` | `config-v1.2` | legacy háló `330ee299…`, 3238 lap, nem-manifold |
| GUI robusztus módban | **csak a diagnosztikában** számolva; a naplóban nincs snakes-futás robusztus módban | `config-v1.2` | `d1689dcc…`, 3228 lap, döntés `ACCEPTED` |

**Síkszeletelő réteg és a valódi vágósíkok** (mm):

| k (0-tól) | Történeti vágás (középsík) | Próbaút: réteg teteje (`height_mm`) | Próbaút: az 5 vágás (0,5 / 0,4 / 0,6 / 0,3 / 0,7) | Próbaút eredménye | GUI-síkok a réteg körül (1-től számozva) |
|---|---|---|---|---|---|
| 105 | 21,1 | 21,2 | 21,10 / 21,12 / 21,08 / 21,14 / 21,06 | mind elutasítva | L105: z 21,0; L106: z 21,2 |
| 106 | 21,3 | 21,4 | 21,30 / 21,32 / 21,28 / 21,34 / 21,26 | mind elutasítva | L106: z 21,2; L107: z 21,4 |
| 107 | 21,5 | 21,6 | 21,50 … 21,46 | mind elutasítva | L107: z 21,4; L108: z 21,6 |
| 108 | 21,7 | 21,8 | 21,70 … 21,66 | mind elutasítva | L108: z 21,6; L109: z 21,8 |
| 109 | 21,9 | 22,0 | 21,90 … 21,86 | mind elutasítva | L109: z 21,8; L110: z 22,0 |
| 110 | 22,1 | 22,2 | 22,10 … 22,06 | mind elutasítva | L110: z 22,0; L111: z 22,2 |
| 113 | 22,7 | 22,8 | 22,70 … 22,66 | mind elutasítva | L113: z 22,6; L114: z 22,8 |
| 114 | 22,9 | 23,0 | 22,90 … 22,86 | mind elutasítva | L114: z 22,8; L115: z 23,0 |
| 115 | 23,1 | 23,2 | 23,10 … 23,06 | mind elutasítva | L115: z 23,0; L116: z 23,2 |

A STRAND-01 riport „21,2–23,2 mm”-es kilenc metszete ugyanez a kilenc réteg, a réteg **tetejével** megadva. A GUI a z = 0,2·n síkokon vág, ezért egyik történeti középsíkot (21,1 … 23,1) sem metszi el.

### 2.5 Diagnosztika: vágási arányok, keresztező szegmensek, koordináták

**Próbaút, 103–117. réteg** (`snakes_sections.json` `path_a_trial`):
- A 9 réteg mind az 5 aránynál `REJECTED`:
  - normalizáló nélkül: `SELF_INTERSECTION`;
  - a próbaút robusztus normalizálójával: `ARRANGEMENT_AMBIGUOUS_MATERIAL` + `SELF_INTERSECTION`.

  A `layer_geometry` státusza `UNRESOLVED`, sziget nem keletkezett.
- A szomszédok (103, 104, 111, 112, 116, 117) a 0,5-ös aránynál elfogadottak.
- A **112. réteg 0,3-as aránya** (z = 22,54) szintén elutasított, a 279×2380 lappár miatt. A 0,5-ös arány (z = 22,5) viszont elfogadott, és a futás azt használta. A keresztezés tehát z-ben a kilenc rétegnél szélesebb sávban van jelen.

**A keresztező szegmensek a 0,5-ös aránynál** (lapazonosító = az előkészített háló lapsorszáma; a szegmens forráslapja a tanú-élek végpontjai alapján, ≤ 10·τ távolságon belül, τ = 1,0695e-05 mm):

| k | Vágás z | Keresztező lapok | Keresztezés XY (próbaút) | Keresztezés XY (eredeti STL) | GR-01 `crossing_xy` | Eltérés |
|---|---|---|---|---|---|---|
| 105 | 21,1 | 287 × 2371 | (−7,317887; −0,430903) | (0,511205; 0,704512) | (0,511205; 0,704512) | 9,5e-10 mm |
| 106 | 21,3 | 287 × 2371 | (−7,199058; −0,225841) | (0,630034; 0,909573) | azonos | 1,0e-10 mm |
| 107 | 21,5 | 287 × 2371 | (−7,080230; −0,020780) | (0,748862; 1,114635) | azonos | 6,0e-10 mm |
| 108 | 21,7 | 287 × 2371 | (−6,961401; 0,184282) | (0,867691; 1,319696) | azonos | 7,8e-10 mm |
| 109 | 21,9 | 287 × 2370 | (−6,842875; 0,387367) | (0,986217; 1,522782) | azonos | 6,5e-10 mm |
| 110 | 22,1 | 287 × 2370 | (−6,724571; 0,589002) | (1,104521; 1,724416) | azonos | 1,6e-10 mm |
| 112 (0,3) | 22,54 | 279 × 2380 | (−6,347285; 1,127074) | (1,481807; 2,262489) | – (nem volt a 9 között) | – |
| 113 | 22,7 | 279 × 2380 | (−6,130905; 1,503061) | (1,698187; 2,638475) | azonos | 1,6e-10 mm |
| 114 | 22,9 | 280 × 2379 | (−5,890974; 1,934355) | (1,938118; 3,069769) | azonos | 2,6e-10 mm |
| 115 | 23,1 | 280 × 2379 | (−5,674241; 2,313142) | (2,154851; 3,448556) | azonos | 7,5e-10 mm |

- A lappárok mind szerepelnek a GR-01 `crossing_face_pairs` listájában.
- A tanú-élek mindkét végpontja és a többi arány koordinátái a `snakes_sections.json` fájlban vannak.
- A `retegek.csv` `box` mezője a síkhoz közeli lapok befoglaló doboza, **nem** a keresztezés helye.

**GUI legacy (diagnosztika = export)** (`path_b_gui_legacy`):
- A háló-SHA `330ee299…`, ugyanaz, mint a 2026-12-10-i exportban.
- Az L103–L117 mind a 15 síkján egyezik az exporttal a szeletstátusz, a geometriai státusz, a z, a nyitott láncok száma és a jelzők.
- A sorozat-azonosító eltér, mert a diagnosztika `max_layers` = 119 értékkel épít, az export 0-val (korlát nélkül).
- Az L103–L117 síkok (z 20,6–23,4) az L115–L116 kivételével `DEGENERATE_SLICE`. Az okok:
  - 1–14 nyitott lánc;
  - 2–4 nem-manifold él.

  Az L115–L116 (z 23,0; 23,2) `VISIBLE_SLICE`, de egy degenerált szomszéd miatt `ADJACENT_PAIR_UNRESOLVED`.
- **`SELF_INTERSECTION` a GUI legacy útján nem keletkezik.** A referenciasíkos szeletelő nem futtat kontúr-topológia ellenőrzést, és a legacy módban nincs metszet-ellenőrző.

**GUI robusztus módban (csak diagnosztika, a GUI-ban nem futott)** (`path_c_gui_robust`):
- Natívan minden sík `VISIBLE` / `MULTI` és `GEOMETRY_OK`.
- A `SectionValidator` az **L105–L110 és L113–L116** síkokat (z 21,0–22,0 és 22,6–23,2) `REJECTED` / `AMBIGUOUS_MATERIAL` ítélettel elutasítja (`ARRANGEMENT_AMBIGUOUS_MATERIAL`, `SELF_INTERSECTION`). Ezek `UNRESOLVED` + `SECTION_AMBIGUOUS_MATERIAL` állapotot kapnak.
- Az L103, L104, L111, L112 és L117 `GEOMETRY_OK` marad.
- Csak a 103–117. réteget vizsgáltam, a modell többi részét ebben a módban nem.

**Referenciasík a legacy hálón, a történeti középsíkokon** (`path_d_…`):
- 20,7–21,9, 22,3–22,9, 23,3–23,5: `DEGENERATE`;
- 22,1 és 23,1: `VISIBLE`.

A GEOMETRY-REPAIR-02 megállapítása („a referenciasík ezeket a szinteket használhatónak jelöli”) az **előkészített** hálóra érvényes, a legacy hálóra nem.

### 2.6 Következtetések

- A snakes szürke rétegei a GUI-ban legacy módban a javítatlan háló miatt degeneráltak. Robusztus módban ugyanazon négy lappár kétértelmű anyaga okozza őket. A két mód más rétegeket szürkít: legacy 36 (79–89, 99–123), robusztus a vizsgált ablakban 10, továbbterjedés nélkül.
- A GUI nem mutatja meg az okot külön színnel. Csak az állapotsor és a 3D-cím írja ki a jelzőket (`core/ui/reference_plane_preview.py:1220–1234`).
- **Hiányzó szigetet nem következtettem ki.** A szálmodell az `UNRESOLVED` metszetet sziget nélkül, a próbált arányokkal rögzíti (`core/slicing/strand_graph.py:491–497`), és a fölötte lévők `BLOCKED_BY_PARENT` állapotúak (STRAND-02).

## 3. Vastagság: a UI-tól a rajzpufferig

### 3.1 Lánc

| Szakasz | Mi történik | Hol lapul vagy vész el | Hely |
|---|---|---|---|
| UI | „Lépésköz” 0,2–20,0 mm, **1 tizedes**, „nem gyártási rétegvastagság”. „Rétegmagasság” 0,05–1,0 mm, **csak paraméter** | a rétegmagasság a geometriába **nem jut el** | `core/ui/reference_plane_preview.py:311–319`, `:375–381`; beállítás: `core/ui/main_window.py:752`, `:768` |
| Paraméter | `SequenceParams.step_mm`; az `ExtrusionParams.layer_height_mm` csak a túlnyúlás-címkéhez és a JSON-hoz | a sorozat-azonosítóban a lépés 9 tizedesre kerekítve, a rétegmagasság benne sincs | `core/slicing/reference_layer_sequence.py:86–110`, `:143–145`, `:161–164`; napló: `core/ui/layer_log.py:97` |
| Rétegsík | z += lépés / n<sub>z</sub> (az előző normálisé) | GUI-ban rétegvastagság nincs; csak a párok δ-ja (min/max), amely a `LAYER_METRICS.csv`-be 6 tizedesre kerül | `core/slicing/reference_layer_sequence.py:893–897`, `:1086–1135`, `:759` (`metric_rows`) |
| Síkszeletelő | `_planar_layers`: egyenletes h, az utolsó réteg maradék (`min(h, magasság − alsó)`) | a pont z-je a **középsík** | `core/slicer.py:704–735`, `:890` |
| Síkszeletelő pont | `section(thickness)` → `e` | a **`PathPoint`-ban és a `PathSegment`-ben nincs vastagság**, csak `e`-be olvad | `core/slicer.py:912`, `:922–923`; `core/path.py:37–62` |
| Próbaút, rétegterv | `TrialLayer.thickness` (pontonként, a felső sík normálisa mentén) | – | `core/slicing/adaptive_layers.py:148–151` |
| Próbaút, generálás | dőlő: [r·lépés, (2 − r)·lépés], r = `min_gap_ratio` = 0,5, vagyis [0,5·lépés, 1,5·lépés]. Gyöngy-régió: `t_lo` = r·lépés, `t_hi` = min((2 − r)·lépés, szélesség) | **0,05 mm alá nem generál**; 0,2 mm-es lépésnél 0,10–0,30 mm | `core/slicing/adaptive_layers.py:10`, `:51`, `:63`; `core/slicing/bead_scheduling.py:140–141` |
| Pontminta | `LayerPath.thickness` pontonként | `palya.csv.gz`: `%.4f` (0,1 µm) | `core/slicing/layer_toolpath.py:198`; `scripts/slice_trial_01_toolpaths.py:103–117` |
| Szálrekord | `StrandRecord.thickness` csúcsonként (n,) | a `to_json` **min/max párrá lapítja**, a pontok csak `geometry=True` esetén mennek ki | `core/slicing/strand_graph.py:331`, `:357–358`, `:519–528` |
| Térfogat | gyöngykeresztmetszet `settings.area(h)` (M06 másodfokú illesztés), Simpson-szabály pontpáronként. Síkszeletelő: Δe·A<sub>fil</sub> | – | `core/slicing/layer_toolpath.py:66`, `:204–205`; `batch_slice.py:218–219` |
| Ellenőrzés | gyöngy-stack: `TOO_THIN` / `TOO_THICK` a `min_gap_ratio` tartományhoz. STRAND-02: 0,05–0,30 → `THICKNESS_OUT_OF_RANGE` | **csak ellenőrzés** | `core/slicing/bead_scheduling.py:573–578`; `core/slicing/strand_schedule.py:156–157`, `:510–514` |
| Rajzpuffer | GUI: csak kontúrpontok. Próbarajz: csak x, y, z | a vastagság **nem kerül rajzpufferbe** | `core/ui/reference_plane_preview.py:1287–1301`; `scripts/slice_trial_01_toolpaths.py:351–354` |

### 3.2 A 0,05–0,30 mm-es tartomány

- **Generálva nincs**: egyik rétegtervező sem céloz 0,05 mm-t, a GUI lépésköze legalább 0,2 mm.
- **Ellenőrizve van**: a `strand_schedule` végrehajtási készenlétében (`PROVISIONAL`, `core/slicing/strand_schedule.py:182`). A gyöngy-stack egy másik, a `min_gap_ratio`-hoz kötött tartományt ellenőriz.
- **A síkszeletelő utolsó rétege** a magasság maradéka. Ha ez 0,05 mm alá esik, a STRAND-02 `THICKNESS_OUT_OF_RANGE`-nek jelölné. Ezt valós modellen nem láttam: a snakes 106,948 mm-es magasságánál a maradék 0,148 mm.

### 3.3 Rajzolás csoportosítása és a gyorsítótárak érvénytelenítése

**Csoportosítás (GUI szeletnézetek):**
- 3D és XY: egyetlen `Line3DCollection` / `LineCollection` minden réteg minden kontúrjára (`core/ui/reference_plane_preview.py:1349`, `:1418`). Rétegváltáskor csak `set_color` / `set_linewidth` hívódik (`:1385`, `:1434`).
- U–V: minden váltáskor `cla()` és újrarajzolás, 20 kontúr fölött csoportosítva (`:92`, `:900`, `:1449–1507`).
- STL: legfeljebb 6000 lap egyenletes mintával (`:60`, `:663–665`).
- 2D elrendezés: lépegetés közben befagyasztva (`:1309–1318`).

**Csoportosítás (gépnézet):** GL elemek fajtánként (perimeter / infill / travel / support; `core/ui/viewport_gl.py:117–128`). A párok gyorsítótár-kulcsa `(id(mesh), id(segments), skála)` (`:384`).

**Érvénytelenítés:**
- `SliceCache`: pontos kulcs (háló-SHA + sík-bitek + max dőlés, V2), LRU 4096 (`core/slicing/reference_layer_sequence.py:444–520`). A panel élettartamáig él (`core/ui/reference_plane_preview.py:161`). Modellváltáskor nem ürül, mert a kulcs tartalmazza a háló-SHA-t. Csak akkor cserélődik, ha egy megszakított háttérfeladat még használhatja (`:996–998`).
- Előkészített háló: újrahasznosítva, ha a reprezentáció-SHA egyezik (`:655–656`).
- `_layer_art`: törlés `clear_layers`-ben (`:1011`); teljes újraépítés, ha a sorozat-objektum vagy a kamera változik (`:1321–1322`).
- Gépnézet: `invalidate_geometry` (`core/ui/viewport_gl.py:225–229`, hívás: `core/ui/main_window.py:2060`, `:2821`, `:2925`) üríti a háló- és pálya-gyorsítótárat. A `_pair_key`-t **nem** nullázza.
- **NEM IGAZOLT kockázat:** az `id()`-alapú kulcs egy felszabadított és újra kiosztott lista esetén elavult párokat adhat. Ezt nem figyeltem meg, és nem is próbáltam előidézni.

## 4. Generációk tárolása és a következő futás olvasási útja

| Tár | Ki írja | Ki olvassa | Hatás a következő futásra | Fajta |
|---|---|---|---|---|
| STRAND-02 generációk: `candidates.jsonl.gz`, `generations.csv`, `summary.json` | `scripts/strand_02_trial.py:276`, `:335` | **senki** (sem termékkód, sem szkript) | nincs | megfigyelés (fájl) |
| Futáson belüli jelöltek | `core/slicing/strand_schedule.py:1622` `optimise` (szülő → gyermek, inkrementális értékelés) | ugyanaz a futás | csak a futáson belül | jelölt-újrahasznosítás (memória) |
| STRAND-01 orientáció-gyorsítótár (`orientations_planar.jsonl.gz`) | `scripts/strand_01_trial.py` | `scripts/strand_02_trial.py:58`, `:81` (`cache_identity`), `:123–151` | azonosság-egyezésnél nem számol újra; különben újraszámol és jelzőfájlt ír | jelölt-újrahasznosítás futások között (csak szkript) |
| Geometriai tudástár (`geometry_knowledge/geometry_knowledge.sqlite`) | GUI, ha a gyűjtés be van kapcsolva (`core/ui/main_window.py:1855–1876`, `:1878–1891`); `batch_slice.py`, `fiveaxis_headless.py:430–440` `--knowledge-store` | GUI: `gi.lookup` (`core/ui/main_window.py:1839`, `core/slicing/geometry_integration.py:648`); `scripts/slice_trial_01_toolpaths.py:438` `known` | csak szöveg („N korábbi megfigyelés”), ill. a `known_before` rekord | megfigyelés |
| Stratégia-megfigyelések | `core/slicing/strategy_knowledge.py:115` `collect` (`slice_trial_01 --collect`) | nincs olyan olvasó, amely döntést hozna | nincs | megfigyelés |
| Tanuló-adatbázis (`learning_db/`) | gyors kockakalibráció (`core/ui/model_jobs.py:149`) | szeletelés nem olvassa | nincs | gépi mintavétel |
| Szeletelési profilok (`profiles/`) | GUI | GUI indításkor (`core/ui/main_window.py:904`, `:924`) | a lépésköz és a rétegmagasság mezők értéke | paraméter, nem generáció |
| `SliceCache` | GUI | ugyanaz a GUI-munkamenet | csak a munkameneten belül | metszet-gyorsítótár |
| Dőléstérkép | korábbi feladat (`headless_results/task_02_07_02`) | `core/slicing/strand_orientation.py:82` (termékmodul olvas a bizonyítékmappából) | orientációs jelöltek | bemenet |

**Tényleges geometriaváltozás generációból: nincs.** A szálmodell, a metszetek és a pályák minden futásban a hálóból és a paraméterekből számolódnak újra. A generáció csak sorrendet, irányt, varratot, régió- és szigetsorrendet választ egy már létező modellen (V01–V08). A V09/V10 a valós modelleken nem hat (STRAND-02 §4).

**NEM IGAZOLT, külön jelölve:**
- Hogy a GUI robusztus módban a snakes-en pontosan a diagnosztika eredményét mutatná. Ugyanazokkal a függvényekkel újraszámoltam, de GUI-futás nem volt.
- Hogy a `kinematic_reference` két szkriptje ténylegesen eléri-e a modult (1.1).
- Hogy a gépnézet `id()`-kulcsa okoz-e valaha elavult rajzot (3.3).
- Hogy a STRAND-02 generációs eredmény egy következő futásban ugyanazt adná. Erre nincs olvasási út, ezért nem is vizsgálható.

## 5. Hiányok

| # | Hiány | Hatás |
|---|---|---|
| G1 | A GUI nem futtatja a sziget-, gyöngy-, szál- és ütemezési láncot, és anyagot sem számol | a GUI-ban látott réteg nem az, amit a próbaút lerakna |
| G2 | A GUI és a síkszeletelő/próbaút más síkon vág (0,2·n ↔ 0,2·(k + 0,5) és a tetőtől számolt arányok), és más rétegszámozást használ | a „105. réteg” két különböző sík; a hibák nem vethetők össze rétegszám alapján |
| G3 | A legacy GUI-mód a javítatlan hálót metszi (3238 lap, nem-manifold); a próbaút mindig ROBUST hálót | a szürke ok módfüggő |
| G4 | A metszet-érvényesség (normalizált / robusztus) a párelemzés után kerül rá, a szomszédokra nem terjed | a legacy és a robusztus szürke nem összemérhető |
| G5 | A szürke szín két státuszt (`UNRESOLVED`, `NOT_VALIDATED`) és sok okot fed le; okonként nincs megkülönböztetés | a felhasználó nem látja, miért szürke egy réteg |
| G6 | A 0,05–0,30 mm-es tartomány csak ellenőrzés; generálás 0,10–0,30 (vagy egyenletes) | a STRAND-02 tartomány alsó része sosem keletkezik |
| G7 | A vastagság a `PathPoint`-ból hiányzik, a szálrekord JSON-ban min/max-ra lapul, a rajzban nincs | export és megjelenítés nem tudja visszaadni a helyi vastagságot |
| G8 | A generációs eredményt semmi nem olvassa vissza; a front futásonként elvész | nincs tényleges „adaptáció” futásról futásra |
| G9 | A `strand_orientation` termékmodul a `headless_results/` alól olvas (dőléstérkép) | a termék egy bizonyítékmappától függ |
| G10 | A snakes kilenc rétege (és a 112. réteg 0,3-as aránya) a négy lappár miatt geometriailag nem dönthető el | a fölöttük lévő rész nem építhető (STRAND-02); javítás nélkül marad |

## 6. Újrahasznosítási térkép

| Szükséglet | Meglévő elem | Állapot |
|---|---|---|
| Azonosság-kulcs (kód, profil, policy, bemenet) | `scripts/strand_02_trial.py:73` `code_hashes`, `:81` `cache_identity` | működik, szkriptben |
| Végrehajtás- és generációazonosító | `core/slicing/strand_graph.py:195` `execution_id`, `core/slicing/strand_schedule.py:1610` `generation_id` | determinisztikus |
| Jelölt, front, értékelés | `core/slicing/strand_schedule.py:1567` `Candidate`, `:1221` `front`, `:1034` `ExecutionEvaluator`, `:1229` `validate` (M17) | tesztelt (STRAND-02, 14 teszt) |
| Generációs motor seed-kezeléssel | `core/slicing/strand_schedule.py:1616` `_rng`, `:1622` `optimise` | determinisztikus, gyökérlistát kap |
| Tömörített JSONL író/olvasó | `scripts/strand_02_trial.py:64` `read_jsonl` + az író | működik |
| Metszet-érvényesség és okok | `core/slicing/geometry_integration.py:348` `reference_plane_validity`, `:131` `reason_of` | működik |
| Keresztezés-tanú (élkoordináták) | `core/slicing/planar_contours.py:125–145`, `:284–285` (`edges_xy`) | működik; lapazonosítót nem ad |
| Rétegsík ↔ réteg megfeleltetés | `core/slicing/adaptive_layers.py:153` `section_level`, `:158` `planar_layers`; `core/slicer.py:704` | működik |
| Helyi vastagság | `core/slicing/adaptive_layers.py:148` `TrialLayer.thickness`, `core/slicing/layer_toolpath.py:198` | működik, de nem jut el exportig és rajzig |
| Rétegszínezés szerepenként | `core/ui/reference_plane_preview.py:1256` `layer_styles`, `core/ui/layer_outlines.py:46` `choose` | működik |
| Tudástár (megfigyelés) | `core/slicing/geometry_knowledge.py`, `core/slicing/strategy_knowledge.py:115` | működik; döntést nem befolyásol |

## 7. A legkisebb ADAPT-01 hatókör (javaslat)

**Javaslat:** a generációs eredmény tárolása és visszaolvasása, headless, opt-in. Ez a G8 hiányt zárja, vagyis a megfigyelést (fájl) jelölt-újrahasznosítássá teszi. Geometria nem változik.

1. **Tárolás:** az `optimise` frontja egy verziózott fájlba kerül (pl. `STRAND_GENERATION_STORE_V1`). Tartalma jelöltenként:
   - `generation_id`, szülő, mutációk;
   - a végrehajtás lépései (`steps_id`) és célértékei;
   - az azonosság-kulcs: modell-SHA, gráf-ID, kódhash-ek, `ScheduleParams`, profil.

   Ehhez a meglévő `Candidate`, `generation_id` és `cache_identity` elemek elegendők.
2. **Olvasás:** a következő `strand_02_trial` futás `--seed-from` kapcsolóval beolvassa a fájlt.
   - Pontos azonosság-egyezésnél a tárolt jelölteket a 0. generáció gyökerei mellé veszi.
   - Eltérésnél elutasít, okkóddal, és úgy fut tovább, mintha nem kapott volna magot.
   - A visszaolvasott jelölt újraértékelésen és M17-validáláson megy át. Tárolt célértéket nem vesz át ellenőrzés nélkül.
3. **Elfogadási feltételek** (célzott tesztek, helyben):
   - azonos azonosságnál a visszaolvasott jelölt értékelése bitre azonos a tárolttal;
   - bármely kulcsmező eltérésekor elutasítás;
   - a mag nélküli futás eredménye változatlan (STRAND-02 kompatibilitás);
   - a front nem lesz rosszabb a tárolt frontnál.
4. **Nem része:** GUI-bekötés (G1, G5), vastagság-generálás 0,05 mm-ig (G6), csúcsonkénti vastagság-export (G7), síkszámozás egységesítése (G2), a snakes javítása (G10), G-kód.

**Miért ez a legkisebb:**
- egy új opt-in függvénypár és egy szkriptkapcsoló;
- a meglévő, tesztelt azonosítókra és értékelőre épül;
- nem érint algoritmust, profilt és GUI-t;
- a regiszterbe csak hozzáadás kerül (új tesztek, `PENDING`).

**Alternatívák, ha a tulajdonos mást tart előbbre valónak** (mindkettő kicsi, de más hiányt zár):
- **A)** csúcsonkénti vastagság és vágósík (z, arány) a szálrekord-exportban (G7);
- **B)** a szürke rétegek okának megkülönböztetése a GUI-ban (G5). Ez GUI-változás.

**Tulajdonosi döntések az ADAPT-01 előtt:**
1. A tár helye: külön fájl a `headless_results/` alatt, vagy a geometriai tudástár új szabályazonosítóval.
2. Az azonosság-kulcs mezői, különösen hogy a profilváltozás érvénytelenítsen-e.
3. A javaslat vagy az A/B alternatíva legyen az ADAPT-01.
4. A 0,05–0,30 mm-es tartomány generálása (G6) ADAPT-02 legyen-e. Ez rétegtervezési (algoritmus-) változás.

## 8. Git-állapot

**Előtte** (`headless_results/adapt_00/git_status_before.txt`, 2026-12-12T21:48:01Z):
- HEAD `f423869b0ed6ff8df7d25cefcf910ea0ed79c6d0`, tag `strand-02`, ág `evolve-03`.
- Követett változás: a gyökér 5 STL-jének törlése (`definy test snakes.stl`, `definy test.stl`, `modell.stl`, `modellsphere.stl`, `test.stl`). Ez a STRAND-02 előtt is fennállt.
- Nem követett: 180 felső szintű bejegyzés, 1902 fájl. A 180-ba már beletartozik az e feladat elején létrehozott `headless_results/adapt_00/`.

**Utána:** lásd a 8.1 pontot, amely a riport megírása után készült.

### 8.1 Utána

`headless_results/adapt_00/git_status_after.txt`, 2026-12-12T22:08:33Z:
- HEAD, ág és tag változatlan: `f423869b…`, `evolve-03`, `strand-02`. Új commit, tag és stash nincs.
- Követett változás: **ugyanaz az 5 STL-törlés**, más nincs. A `git diff --stat` 5 fájlt mutat, 0 beszúrással és 0 törléssel, vagyis csak a törléseket.
- Nem követett: 181 felső szintű bejegyzés, 1910 fájl. A 8 új fájl (1902 → 1910):
  - `docs/reports/ADAPT-00_REPORT.md`;
  - `headless_results/adapt_00/diag/`: `snakes_sections.py`, `.json`, `.log`, `reachability.py`, `.json`, `crossings.txt`;
  - `headless_results/adapt_00/git_status_after.txt`.
- Minden korábbi helyi változás érintetlen. Az előtte-lista minden sora szerepel az utána-listában.

## 9. Bizonyítékok

| Hely | Tartalom |
|---|---|
| `headless_results/adapt_00/git_status_before.txt`, `git_status_after.txt` | git-állapot előtte és utána |
| `headless_results/adapt_00/diag/snakes_sections.py`, `.json`, `.log` | csak olvasó diagnosztika: próbaút (5 arány, kódok, tanú-élek, lapazonosítók), GUI legacy, GUI robusztus, referenciasík a középsíkokon |
| `headless_results/adapt_00/diag/crossings.txt` | keresztezési pontok mindkét keretben, összevetve a GR-01 adataival |
| `headless_results/adapt_00/diag/reachability.py`, `.json` | statikus importgráf a három belépési pontból és a szkriptekből |
| `headless_results/geometry_repair_01/run_20261205T2236Z_normalization/rootcause/rootcause.json` | történeti hibás rétegek, keresztező lappárok, `crossing_xy` |
| `headless_results/geometry_repair_02/run_20261206T0837Z_robustness/shared_api_c/shared_api.csv` | a 9 történeti sor (`gr01_faulty_layer`) |
| `headless_results/slice_trial_02/beads_20261209_084522/definy test snakes/vizszintes/retegek.csv`, `osszefoglalo.json` | jelenlegi próbaút: 9 `UNRESOLVED` réteg, 5-5 `SELF_INTERSECTION` |
| `headless_results/task_02_07_06b_vis_03/gui_exports/20261210-164627/` | a snakes legutóbbi GUI-exportja (legacy, 36 nem igazolt) |
| `logs/slicer_runtime_0136.log`, `logs/slicer_runtime_0137.log` | GUI-események (snakes 2026-12-10; legutóbbi GUI-munkamenet 2026-12-11, snakes nélkül) |
| `headless_results/strand_02/trial_20261212/` | STRAND-02 generációs kimenetek (amelyeket semmi nem olvas vissza) |

## 10. Amit ez a feladat nem csinált

- Nem módosított termékkódot, tesztet, tesztregisztert, gép- vagy szeletelési profilt.
- Nem futtatott tesztet vagy teljes regressziót; nem készített commitot, taget vagy G-kódot.
- Nem javította a snakes geometriáját, és hiányzó szigetet nem következtetett ki.
- Nem kezdte el az ADAPT-01-et. Felhőben semmi nem futott.
