# STRAND-03 – Megszakítható kontúrpályák és adaptív szigetütemezés

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `d145e486` (ADAPT-01 + GEOMETRY-REPAIR-03) + nem véglegesített munkafa · 2026-12-17
**Gépprofil:** `config-v1.2` (alapértelmezett, gépujjlenyomat `c69fab729cff2435e904`). A validált gépgeometria **nem változott**, új gépparaméter nincs. A gépdinamika `PROVISIONAL` (`b96a53f0…`), ezért minden idő becslés.
**Előzmény:** [STRAND-00](STRAND-00_REPORT.md) (audit), [STRAND-01](STRAND-01_REPORT.md) (szál-réteg, támasz-gráf), [STRAND-02](STRAND-02_REPORT.md) (szál-ütemezés), ADAPT-01 (automatikus metszetjavítás), TASK-02.7.6B (5D mozgásellenőrző), TASK-MATH-20 (nem sík mozgáshíd, csúcssík-tanúsítvány).
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a hivatkozások ehhez képest relatívak. A `tests/`, a `scripts/`, a `docs/` és a `headless_results/` a repó gyökerében van.
**Fizikai státusz:** `NOT_QUALIFIED`. A kísérleti stratégia gyártási G-kód exportja tiltott (`EXPORT_REFUSED`), gépi parancs nem készült. Gyártásra **nem** kész; a gyártási alkalmasság státusza nem változott.
**Nem történt:** commit, tag, tesztregiszter-jóváhagyás (az új bejegyzések `PENDING`), teljes regresszió, a térben döntött kontúrgeometria fejlesztése.

## Eredmény

Elkészült az **„Adaptive Strand Scheduling – Experimental”** szeletelési mód. Alapból ki van kapcsolva. A meglévő láncra épül: rétegsorozat → szál-modell → támaszkernelek → 5D mozgásellenőrző. A GUI és a headless `batch_slice.py` ugyanazt a háttérmotort hívja (`adaptive_strand_scheduling.run`), ugyanazokkal a paraméterekkel és ellenőrzésekkel. A mód a következőket végzi:

1. A kontúrhurkokat két, egymástól függetlenül ütemezhető, folytatható szakaszra vágja. A vágási pontot jelöltek közül választja, nem automatikusan a felezőpontra teszi. Utána pontosan ellenőrzi, hogy a szakaszok az eredeti hurkot adják ki.
2. Több építési sorrendet generál: S0, S1, S2, S2R, szigetsorrend-változatok és az S2X kutatási változat.
3. Minden sorrendet dinamikus építési állapoton szimulál. A támaszt a ténylegesen lerakott anyaghoz méri, és minden E = 0 átmenetet a teljes mozgáson ellenőriz.
4. Hiba esetén alternatívákat próbál, végül a hagyományos sorrendet. Ez a tartalék naplózott, és soha nem számít a szegmentált stratégia sikerének.
5. 26 mutatót mér. A kötelező megfelelést a céloktól külön kezeli, a megfelelő stratégiákból súlyozás nélküli Pareto-frontot képez.

| Követelmény (feladat-§) | Állapot | Bizonyíték |
|---|---|---|
| §3 Kontúr két folytatható szakaszra; minden előírt mező | KÉSZ | `strand_segments.py`, 4. fejezet; `SplitTests` |
| §3 Vágási pont jelöltekből, nem automatikusan középen | KÉSZ | 5.2; elágazó modell: 0,28 / 0,72 arány saroknál; henger: a szomszédhoz legközelebbi |
| §3 Unió = eredeti geometria és térfogat; nincs kihagyás, nincs kettős lerakás | KÉSZ | 5.1; 9 eset × minden hurok `OK`; minden megfelelő stratégia: térfogateltérés 0,0 %, felépítve 100 % |
| §3 Kettőnél több szakaszra bővíthető adatszerkezet | KÉSZ (adatszerkezet); ütemezés: csak 2 | `split_loop` tetszőleges vágásszámmal; `test_more_than_two_pieces`; `count > 2` → `NOT_IMPLEMENTED_COUNT` |
| §4 S0, S1, S2 + szigetsorrend-változatok, változó szigetszám, korlátos keresés | KÉSZ | 6. fejezet; 1–3 sziget/réteg; esetenként 6–16 stratégia |
| §4 Előfeltétel előtt soha nincs végrehajtás | KÉSZ | 7. fejezet; `FailureTests.test_wrong_dependency` |
| §5 θ/φ szigetenként, radiális kifelé dőlés, külső oldali megközelítés | KÉSZ (vizsgálva) | S2X és `OUTSIDE` útvonal; az eltérített lerakás nem minősített → `NOT_PROVEN` (8. fejezet) |
| §5 Dőlés csak E = 0 átmenetben, 7 lépéses sablon, teljes mozgás ellenőrizve | KÉSZ | `strand_transitions.py`; `PlannerTests.test_the_table_turns_only_above_the_work` |
| §6 Dinamikus építési állapot minden szakasz után | KÉSZ | 7. fejezet; `ThreeIslandTests.test_the_build_state_after_every_step` |
| §7 Pontos elutasítási ok, alternatívák, naplózott tartalék | KÉSZ (eltéréssel a sorrendben) | 9. fejezet; `FailureTests` (7) |
| §8 Azonos bemenet, 26 mutató, külön kötelező megfelelés, Pareto súlyozás nélkül | KÉSZ | 10. fejezet |
| §9 Visszakereshető kísérletek, egyenként újrahasznosítható megoldások, a döntési szabályok változatlanok | KÉSZ | 11. fejezet; `ModeTests.test_attempts_go_to_an_explicit_store_only` |
| §10 Kísérleti mód (alapból ki), GUI = headless, előnézet, export tiltva, a hagyományos változatlan | KÉSZ | 12. fejezet; 4 GUI-teszt; `ModeTests` |
| §11 T1–T7 | KÉSZ | 13. fejezet: 44 új gyermekteszt + 4 GUI-teszt |
| §12 SNAKES, több egymást követő réteg | KÉSZ | 4 ablak, 3–4 réteg, 1→2 és 2→3 elágazás (14. fejezet) |

### Megvalósítási szintek

A „szimulációval igazolt” itt azt jelenti, hogy a szimulációban minden kötelező feltétel bizonyítottan teljesül: teljesség, nincs kettős lerakás, támasz, és a gépi tanúsítványok (GEOMETRY ∧ ACTUATOR ∧ MECHANICS ∧ INTERPOLATION, valamint a munkadarab csúcssíkja). Ez **nem** fizikai igazolás. A dinamika `PROVISIONAL`, az anyag- és hőmodell hiányzik.

| Elem | Megvalósítva | Integrálva | Tesztelve | Szimulációval igazolva | Gyártásra kész |
|---|---|---|---|---|---|
| Hurokvágás, partíció- és lefedésellenőrzés (`strand_segments`) | igen | igen (motor, GUI, headless) | igen (9 + hibaesetek) | igen: minden ablak minden hurka `OK` | **nem** |
| E = 0 átmenettervező, tanúsítványok (`strand_transitions`) | igen | igen | igen (10) | igen: az 56 megfelelő stratégia minden átmenete `ACCEPTED` | **nem** |
| Sorrendek, dinamikus állapot, metrikák, Pareto (`adaptive_strand_scheduling`) | igen | igen | igen (21 + 4 SNAKES) | igen: 56 `COMPLIANT` stratégia 8 esetben | **nem** |
| Hibakezelés, alternatívák, naplózott tartalék | igen | igen | igen (7) | igen: a lebegő esetben helyesen `FAILED_NOT_PROVEN` | **nem** |
| Radiális asztaldőlés (S2X, `TILT` alternatíva) | igen (kutatás) | igen | igen | **nem**: `NOT_PROVEN` (eltérített lerakás nem minősített) | **nem** |
| Kettőnél több szakasz | csak az adatszerkezet | nem | részben (`test_more_than_two_pieces`) | nem | **nem** |
| GUI-csoport és előnézeti ablak (`adaptive_strand_view`) | igen | igen (oldalsáv, akcióleltár) | igen (4 GUI-teszt + 13 érintett GUI-fájl) | – (megjelenítés) | **nem** (csak előnézet) |
| Headless kapcsoló (`batch_slice.py --adaptive-strand-scheduling`) | igen | igen | igen (`test_batch_slice_flag` + 3 meglévő batch-csomagoló) | – | **nem** (G-kód nincs) |
| Tanulás (`collect`, `known_shares`) | igen | igen (csak kifejezett tárútvonallal; a GUI nem ír) | igen | – | – |

**Tesztek:** 44 új gyermekteszt (pipeline, gyermekprotokollos csomagolón át) és 4 új GUI-teszt. Mellettük a közvetlenül érintett meglévő tesztek: a `batch_slice.py` 3 csomagolója (89 gyermekteszt) és 13 GUI-tesztfájl. Mind sikeres, kihagyás nélkül. A teljes regresszió nem futott. A regiszter 3 új bejegyzése `PENDING` (13. fejezet).

### Számszerű eredmény (9 eset, 74 stratégia, 15. fejezet)

- **Megfelelés.** 56 stratégia `COMPLIANT`, 2 `NOT_PROVEN` (az S2X mindkét vizsgált ablakban), 16 `REJECTED` (a szándékosan lebegő esetben mind). Minden megfelelő stratégia a pálya 100 %-át rakja le. A térfogateltérés 0,0 %, a támaszmegfelelés 100 %, kettős lerakás nincs, nem elfogadott átmenet 0. A fej–anyag minimum 0,05 mm, ez a csúcssík tűrése. A fej–gép minimum 2,00–35,04 mm, a dőlés 0°.
- **S1 (szegmentált, szigetenként egyben).** 8 megfelelő esetből 7-ben bitre azonos mutatókat ad, mint S0. A vágásnál az extrudálás folytatódik (`CONTINUATION`, nincs mozgás), ezért mindkettő a fronton van. Az elágazó modellen S1 +1,4 % időt és +11,1 % E = 0 utat ad. Ott az egyik ág varrata a törzs 20 %-os kitöltése fölé esik, alátámasztott vágás csak máshonnan indulva van, ezért a belépési pont 3,6 mm-rel arrébb kerül.
- **S2 (váltakozó, A1 B1 C1 A2 B2 C2)** a hagyományoshoz képest +3,7 … +25,3 % időt és +24,9 … +89,9 % E = 0 utat ad. A legjobb váltakozó változat (mindig S2R vagy S2R[oₖ]) +2,5 … +20,4 % idő és +20,5 … +71,7 % E = 0 út. **Egy esetben sem** került váltakozó változat a frontra, mert minden célban dominált. Minden további szigetváltás egy további megszakítást és tengelyenként +2 mm emelés-süllyesztést jelent, és a szigetek közti út is hozzáadódik. A kétfalú csöveknél a hurkok közti szigeten belüli ugrások is: +8 megszakítás jut +4 váltásra.
- **A legkisebb többletköltség** nagy, egymáshoz közeli szigeteknél jelentkezik: SNAKES 115–118 (rés 0,40–0,71 mm) +2,5 % / +3,7 %, SNAKES 122–125 (rés 0,46–1,34 mm) +4,3 % / +6,4 %. **A legnagyobb** kicsi, egymástól távoli szigeteknél: tornyok 20–26 mm, SNAKES 300 48 mm, +20 … +25 %.
- **Radiális dőlés (S2X).** `NOT_PROVEN` mindkét ablakban. Az okok: `DEVIATED_DEPOSITION_NOT_QUALIFIED`, `PLATE_MOVES_DURING_DEPOSITION` és `WORKPIECE_NOT_PROVEN`; 13, illetve 20 átmenet `UNRESOLVED`. Idő: +159 %, illetve +149 % (asztalidő 14,3 s és 30,1 s, összes orientációváltás 69° és 155°).
- **Lebegő sziget.** Mind a 16 sorrend `REJECTED` (`SUPPORT_FLOATING_LOOP`), a tartalék S0 is. Az eredmény ezért `FAILED_NOT_PROVEN`, `counted_as_segmented_success: false`.
- **Számítási idő:** ablakonként 2,2–36,8 s, rétegenként 1,1–12,3 s. A SNAKES-en S2X nélkül 3,9–5,7 s/réteg; ebből az S0-hoz szükséges előkészítés és szimuláció 55–67 %.

### Mikor előnyös a váltakozó szakaszépítés, és mikor nem alkalmazható?

**Előnyös (a mért célok szerint): ezekben az ablakokban soha.** Sík rétegen a váltakozás minden váltásnál egy nulla hosszú folytatást (`CONTINUATION`) cserél szigetváltásra (emelés, útvonal, süllyesztés). Így az idő, az E = 0 út, az asztalidő, a megszakítások és a szigetváltások száma csak nőhet. A leghosszabb illesztési várakozás a váltakozó változatokban az S0-énak 1,0–6,3-szorosa. Előnyt csak olyan cél hozhatna, amelyet a modell nem mér: például a szigetek hőháztartása, a rétegidő szigetenként vagy az illesztés hőmérséklete. Ilyen célhoz hőmodell és fizikai próba kell. A másik lehetőség az eltérített (dőlt szerszámos) lerakás minősítése, de az ma `NOT_PROVEN`. A szegmentált stratégia akkor a legkevésbé hátrányos, ha a lerakási idő dominál és a szigetek közel vannak (SNAKES 115–125: +2,5 … +6,4 %).

**Nem alkalmazható, vagy nincs mit váltogatni:**
- egyszigetes réteg: S2 = S1 (SNAKES 115, az elágazó modell 9. rétege);
- hurok alátámasztott vágási hely nélkül: egészben marad, `NO_SUPPORTED_CUT` (a lebegő doboz);
- hurok, amelynek darabjai rövidebbek 4 mm-nél (`min_segment_mm`), és nyitott szál (kitöltés): egészben marad;
- lebegő, alá nem támasztott sziget: minden sorrend elutasítva;
- dőlt asztallal lerakás: nem minősített (S2X csak kutatás);
- a modell fölötti ablak: `WINDOW_ABOVE_MODEL` (`NOT_APPLICABLE`);
- gyártási export: soha (`EXPORT_REFUSED`).

## 1. Kiinduló állapot (audit)

| Meglévő elem | Modul | Mit adott | Mi hiányzott ehhez a feladathoz |
|---|---|---|---|
| Rétegsorozat, metszetjavítás | `reference_layer_sequence`, `section_corrections` | sík (S0) és dőlt rétegek; automatikus javítás (ADAPT-01) | – |
| Szál-modell, támasz | `strand_graph` (STRAND-01) | kerület, kitöltés, varrat, szálazonosítók, `coverage` / `anchors` / `classify`, támasz-gráf | a hurok atomi egység: részleges lerakás és folytatás nincs |
| Szál-ütemezés | `strand_schedule` (STRAND-02) | építhetőség, 4 mód, generációk, Pareto | egész szálakkal dolgozik; élő hívója nincs; az átmenet egyenes E = 0 út emelési ráhagyással |
| Gyöngyütemezés | `bead_scheduling` (SLICE-TRIAL-02) | DAG, régiók | – |
| 5D mozgásellenőrző | `motion_5d` / `Motion5DEngine` (02.7.6B) | JOINT_LINEAR_5D, GEOMETRY/ACTUATOR/MECHANICS/INTERPOLATION tanúsítványok | csak gép–gép párok |
| Nem sík mozgáshíd | `nonplanar_motion` (M20) | `machine_check`, `tip_plane_certificate`, fix pózú szakaszok | forgó asztal alatti anyagtávolság nincs; egyidejű lerakás `UNRESOLVED` |
| Mozgáskorlát | `motion_bound` (GEOM_BOUND_V2) | intervallumos lemezkeret | – |
| Dinamika | `machine_dynamics` | trapézidő, `joint_linear_time_s` | `PROVISIONAL` |
| GUI | `reference_plane_preview` | rétegmód, oldalsáv | nincs szál- és gyöngylánc (ADAPT-00) |
| Headless | `batch_slice.py` | szeletelés, geometriai módok, tudástár | nincs szál-ütemezés |
| Tanulás | `geometry_knowledge` (schema 2) | megfigyelések, szabályok, gyűjtések | – |

A hurok mint atomi egység volt a fő akadály. A varratot (M07, M17, EVOLVE-03) lehetett mozgatni, de a hurkot kettévágni nem. A STRAND-02 módjai egész szálakat rendeznek, átmeneteik orientációváltást nem tanúsítanak a lerakott anyaggal szemben.

## 2. Modulkapcsolatok

```
STL → geometry_integration (legacy / normalized / robust) → reference_plane_slicing.prepare_mesh
    → reference_layer_sequence.generate_sequence   (S0 sík, a rétegmagasság a lépés, AUTOMATIC javítás)
    → strand_graph.layers_from_sequence + build    (kerület, kitöltés, varrat, szálazonosítók)
    → strand_segments.plan_strand                  (vágásjelöltek, SegmentRecord, check_partition)
    → adaptive_strand_scheduling.Window            (szigetek, címkék, statikus támasz, lerakási burkok)
         ├─ strategies / build_strategy            (S0, S1, S2, S2R, [oₖ], S2X)
         ├─ simulate                               (dinamikus állapot; sg.coverage / anchors / classify
         │     │                                    a ténylegesen lerakott anyaggal)
         │     └─ strand_transitions.TransitionPlanner   (7 lépés, DIRECT / OUTSIDE útvonal)
         │            ├─ nonplanar_motion.machine_check → Motion5DEngine (JOINT_LINEAR_5D)
         │            ├─ csúcssík: TIP_PLANE_SEPARATION_V1 / ROTATING_TIP_PLANE_SEPARATION_V1
         │            │            (motion_bound.plate_frame)
         │            └─ machine_dynamics.joint_linear_time_s (PROVISIONAL)
         ├─ alternatives / conclude                (hibakezelés, naplózott tartalék)
         ├─ pareto                                 (súlyozás nélkül)
         └─ AdaptiveResult ─ write_outputs         (result.json, strategies.csv, steps / transitions.jsonl.gz)
                          └ collect → GeometryKnowledgeStore (csak kifejezett útvonal)

GUI:      reference_plane_preview → AdaptiveStrandController → AdaptiveJob (háttérszál, 16 MB verem)
          → asa.run → AdaptiveStrandDialog (frame / draw_frame / report_text)
Headless: batch_slice.py --adaptive-strand-scheduling → asa.run → write_outputs
Próba:    scripts/strand_03_trial.py → asa.run → write_outputs + summary.json + comparison.csv
```

A `strand_graph`, `strand_schedule`, `bead_scheduling`, `nonplanar_motion`, `motion_bound`, `machine_dynamics`, `reference_layer_sequence`, `section_corrections` és a gépprofilok **nem változtak**. A motor csak hívja őket.

## 3. Új és módosított fájlok

| Fájl | Állapot | Tartalom |
|---|---|---|
| `core/slicing/strand_segments.py` | új, 714 sor (`STRAND_SEGMENTS_V1`) | vágásjelöltek, `SegmentRecord`, `split_loop`, `check_partition`, `check_coverage`, `SegmentPlan`, `plan_strand`, `loop_support` |
| `core/slicing/strand_transitions.py` | új, 709 sor (`STRAND_TRANSITION_V1`) | `TransitionPolicy`, `TransitionPlanner` (sablon, útvonalak, gépi és munkadarab-tanúsítvány, örökölt burok, FK-gyorsítótár) |
| `core/slicing/adaptive_strand_scheduling.py` | új, 1759 sor (`ADAPTIVE_STRAND_SCHEDULING_V1`) | paraméterek, gépkontextus, ablak, stratégiák, szimuláció, alternatívák, metrikák, Pareto, eredmény, bizonyítékfájlok, tanulás |
| `core/ui/adaptive_strand_view.py` | új, 569 sor | `AdaptiveJob`, `AdaptiveStrandController`, `AdaptiveStrandDialog`, `frame`, `draw_frame`, `report_text` |
| `core/ui/reference_plane_preview.py` | +10 sor | import, `ADAPTIVE_TITLE`, a vezérlő létrehozása, csoport mindkét elrendezésben, `shutdown`, `model_changed` modellváltáskor |
| `core/ui/gui_actions.py` | +43 sor | 6 új elem a főoldalon, 4 lusta elem az előnézeti ablakban (`window:adaptive`), bizonyíték-regexek |
| `batch_slice.py` (gyökér) | +66 / −3 sor | `--adaptive-strand-scheduling`, `--adaptive-first-layer`, `--adaptive-layers`, `--adaptive-prior-layers`; metaadat; `adaptive_*` oszlopok csak bekapcsolva; kilépési kód |
| `core/slicing/test_strand_segments.py` | új, 9 teszt | T1, partícióhibák |
| `core/slicing/test_strand_transitions.py` | új, 10 teszt | tanúsítványok, tervező |
| `core/slicing/test_adaptive_strand_scheduling.py` | új, 21 teszt | T2, T3, T4, T6, T7 |
| `core/slicing/test_adaptive_strand_snakes.py` | új, 4 teszt | T5 (SNAKES), kétfalú szigetek |
| `core/ui/test_main_window_adaptive_strand.py` | új, 4 GUI-teszt | T7 a GUI-ban |
| `tests/test_adaptive_strand_scheduling.py` | új | gyermekprotokollos csomagoló (a STRAND-02 mintájára) |
| `scripts/strand_03_trial.py` | új | próbafuttatás (15. fejezet) |
| `scripts/test_id_registry.json` | bővült (`PENDING`) | 13. fejezet |
| `docs/reports/STRAND-03_REPORT.md` | új | ez a riport |

A meglévő fájlokban csak hozzáadás történt; a `batch_slice.py` 3 törölt sora a kilépési kód és az összesítő sor bővítése. A kapcsoló nélkül a `batch_slice.py` kimenete bájtra azonos (13. fejezet és 15.7).

## 4. Új adatszerkezetek

**`SegmentRecord`** (szakasz). Mezői: `segment_id` (tartalomhash), `parent_strand_id`, `index` / `count`, `kind`, `layer_id`, `section_id`, `island_id`, `region_id`, `model_id`, `strand` (a darab saját `StrandRecord`-ja: pontok, vastagság, normálisok, szélesség), `arc_mm` (kezdet és vég a szülő első pontjától), `parent_length_mm`, `ends` (`SEAM` / `CUT` / `END`), `inserted` (beszúrt vágópont), `status` (`SPLIT` / `WHOLE`) + `reason`, `label` (pl. `L124:B2`), `approach` (megközelítési irányok), `orientations` (lehetséges asztalorientációk), `support` (támaszigény), `dependencies` (építési függőségek). Számított tulajdonságai: `start`, `end`, `length_mm`, `volume_mm3`, `layer_height_mm`, `width_mm`.

| §3 előírt mező | Hol |
|---|---|
| modell, réteg, sziget, szülőszál, szakasz azonosító | `model_id`, `layer_id`, `island_id`, `parent_strand_id`, `segment_id` |
| eredeti geometria, kezdő- és végpont, pályahossz | `strand.points`, `start`, `end`, `length_mm`, `arc_mm` |
| rétegmagasság, szélesség, extrudálási térfogat | `layer_height_mm`, `width_mm`, `volume_mm3` |
| megközelítési irányok | `approach` (belépés, kilépés, `RADIAL_OUTSIDE`) |
| támaszigény, építési függőségek | `support`, `dependencies` |
| lehetséges asztalorientációk | `orientations` (NOMINAL minősített, RADIAL kutatási) |

**`CutCandidate` és `SegmentPlan`.** Egy jelölt mezői: `entry_mm`, `cut_mm`, `share`, `on_vertex`, `corner_deg`, `neighbour_mm`, `balance`, `supported`, `long_enough`, `feasible`, `dominated`, `rank`, `source` (`GRID` / `CORNER` / `KNOWN` / `+ENTRY`). A terv mezői: `status`, `reason`, `chosen`, `candidates`, `segments`, `partition`. Minden jelölt megmarad az alternatívákhoz.

**`Transition` és `Move`** (átmenet). Egy átmenet mezői: `kind` (`CONTINUATION` / `INTRA_ISLAND` / `ISLAND_SWITCH` / `LAYER_CHANGE`), `route` (`DIRECT` / `OUTSIDE`), `status` (`ACCEPTED` / `REJECTED` / `UNRESOLVED`) + `reason`, `lift_mm` + `extra_lift_mm`, `moves`, `orientation_change_deg`, `alternatives` (a többi kipróbált útvonal), `path_plate` (előnézet). Egy mozgás (`Move`) mezői: `step`, `rotates`, `time_s`, `xy_mm`, `dz_mm` (Z1–Z3), valamint két külön tanúsítvány: `machine` és `workpiece`.

**`Window`** (ablak). Mezői: rétegek, előzetes rétegek, szigetek és címkéik (A, B, C, …), hurkok szigetenként, tételek (`items`: szakasz vagy egész szál), darabolás (`pieces`, `alt_pieces`), belépések, statikus támasz, lerakási burkok (`inherited`), referencia-térfogat és -hossz, függetlenség (`independence()`).

**`Strategy`, `StepRecord`, `StrategyResult`, `AdaptiveResult`.** A lépés a `StepRecord`: tétel, irány, orientáció, státusz, bizonyítási szint, okok, támasz, lerakás, átmenet, idők, állapot. Egy stratégia eredménye a `StrategyResult`: státusz, hibák, metrikák, lépések, átmenetek, megfelelés, lefedés. Az `AdaptiveResult` a teljes futás eredménye: eredmények, front, kísérletek, kimenet, azonosság, időzítések, megfigyelések, `digest`. Az `export_gcode` → `EXPORT_REFUSED`.

**Bizonyítékfájlok (`write_outputs`):**
- `result.json`: paraméterek, azonosság, ablak, szakasztervek, stratégiák, front, kísérletek, kimenet;
- `strategies.csv`: egy sor stratégiánként, minden mutatóval;
- `steps.jsonl.gz`;
- `transitions.jsonl.gz`.

A gzip `mtime=0`, a nem véges számok `null`. Ismételt futás bájtra azonos fájlokat ad (`ModeTests.test_deterministic`).

## 5. Matematikai összefüggések

### 5.1 Partíció és térfogat

Legyen a hurok $p_0, …, p_{n-1}, p_n = p_0$, ívhossza $s_i$, teljes hossza $L$. A vágás az $s$ ívhelyen, az $i$-edik élen fekszik:
$p(s) = p_i + \frac{s - s_i}{s_{i+1} - s_i}(p_{i+1} - p_i)$.
A két darab az $[s_a, s_b]$ és az $[s_b, s_a + L]$ ív. `check_partition` csak geometriából ellenőriz:
- az ívek lefedik a hurkot, hézag és átfedés nélkül;
- minden csúcs egyszer szerepel (az illesztési pont a két darab közös végpontja);
- a beszúrt vágópont a saját élén van (≤ `point_tolerance_mm` = 1e-9 mm);
- $\sum \ell_k = L$, és $\sum V_k = V$ az összegzési kerekítésen belül (`VOLUME_TOLERANCE_MM3`, EVOLVE-03 / PATH-POST).

A térfogat a `LayerPath`-képlet: élenként $V = \frac{\ell}{6}\left(A(0) + 4A(\tfrac12) + A(1)\right)$, ahol $A$ az M06 gyöngykeresztmetszet, amely a lineáris vastagságban legfeljebb másodfokú. A Simpson-szabály erre pontos, ezért egy kettévágott él két részének Simpson-térfogata pontos aritmetikában pontosan az él térfogata. `check_coverage` egy sorrendre ellenőrzi, hogy szülőnként a várt teljes darabcsoport pontosan egyszer szerepel: `SKIPPED_PATH`, `DOUBLE_DEPOSITION`, `FOREIGN_SEGMENT`.

### 5.2 A vágási pont kiválasztása

- **Kemény feltételek:**
  - a vágás két oldalán `support_margin_mm` (alapértelmezés: a gyöngyszélesség) hosszon a `strand_graph.coverage` aránya legalább a minimális átfedés; a darabok nyitott végei így sem konzolt, sem horgonyt nem igényelnek, a támaszszabály nem változik;
  - mindkét darab legalább `min_segment_mm` = 4 mm (`ASSUMED`);
  - az arány a [0,25; 0,75] tartományban.
- **Célok (súlyozás nélkül):**
  - saroknagyság (nagyobb a jobb, a csatlakozás rejtése; varrat-elhelyezés);
  - a folytatási pont távolsága a réteg legközelebbi másik szigetétől (kisebb a jobb, a váltakozó sorrend innen indul);
  - kiegyensúlyozottság $|\text{arány} - \tfrac12|$.
- **Jelöltek:** 11 egyenletes arány, a 8 legélesebb sarok (≥ 20°, 0,05 mm-es csúcsra igazítás), az ismert jó arányok (`KNOWN`, 11. fejezet).
- **Rendezés:** előbb a nem dominált jelöltek, majd a kulcsok szerint.

Sík rétegen a NOMINAL póz minden vágásnál azonos, így az aktuátorigény, a fej hozzáférhetősége és a rendelkezésre álló dőlésirányok nem különböztetik meg a jelölteket. Ezt a rekord rögzíti. A hozzáférhetőséget a sziget lerakási burka egészben tanúsítja (5.4). Ha a varratból indulva nincs alátámasztott vágás, a belépés a legközelebbi alternatív belépésre kerül (`+ENTRY`, `test_a_loose_seam_moves_the_entry`).

### 5.3 A munkadarab tanúsítványa (csúcssík)

A lerakott anyagot a gyöngydobozok sarkai képviselik konzervatívan (felső középvonal ± fél szélesség, lefelé a nagyobb végvastagsággal). 20 000 sarok fölött 1 mm-es cellánként befoglaló dobozok sarkai lépnek a helyükre. Egy pont világmagassága a lemezpont lineáris függvénye, ezért maximuma a doboz egy sarkán van. Az anyag akkor biztonságos, ha minden pontja a csúcssík alatt marad a fej csúcssík fölötti alkatrészeihez képest (`nonplanar_motion._covered_components`), a teljes mozgás alatt, tartalékkal:
- **Álló lemez (eltolás):** $z(u) = z_0 + u(z_1 - z_0)$ lineáris, a két végpont elég (`TIP_PLANE_SEPARATION_V1`; a statikus eset bitre egyezik `npm.tip_plane_certificate`-tel).
- **Forgó lemez:** a JOINT_LINEAR motorok $q(u) = q_0 + u(q_1 - q_0)$ alatt a lemezkeretet a GEOM_BOUND_V2 kifelé kerekített intervallum-aritmetikája zárja be (`motion_bound.plate_frame`). Egy anyagpont $h(u)$ világmagasságát minden $u$-darabon a középérték-alak korlátozza mindkét darabvégről (32 darab, szükség esetén 128). A mozgás elválasztott, ha a korlát a csúcs − tartalék alatt marad (`ROTATING_TIP_PLANE_SEPARATION_V1`).
- **Emelés:** a közös aktuátoreltolás a lemezt Z mentén tolja, így a szükséges többletemelés az a mennyiség, amennyivel a korlát túllép. A tervező hozzáadja (legfeljebb `max_lift_mm` = 30 mm, 3 iteráció), és az emelt mozgásokat újra tanúsítja.
- **Ellenőrzés:** a korlát egy 801 mintás FK-orákulumot mindig befoglal, és szoros (< 0,05 mm; `test_the_rotating_bound_encloses_the_table_motion`).

Az anyag ütközését a kerettel, kocsikkal, teleszkópokkal és a lemezzel a modul nem értékeli, ahogy a `nonplanar_motion` sem.

### 5.4 A gép tanúsítványa és az örökölt burok

Minden mozgás `nonplanar_motion.machine_check`: `Motion5DEngine`, JOINT_LINEAR_5D, GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED és a tanúsítványegyezés; a pontos mozgás szerint gyorsítótárazva. Tartományon kívüli állapot (pl. Z = 420,85 mm) → `REJECTED` / `ACTUATOR_LIMIT`, `STATE_OUT_OF_RANGE`.

Az örökölt burok egy sziget lerakási póztanúsítványa változatlan motorállás mellett a sziget fejtéglalapján ($[x_0, x_1] \times [y_0, y_1]$). A téglalap konvex, ezért ha egy forgás nélküli mozgás mindkét vége benne van ugyanazon motorállás mellett, az egész szakasz benne van, és a tanúsítvány öröklődik (`INHERITED_ISLAND_ENVELOPE`, az elfogadott burok távolságával). Ez csak szigeten belüli és folytatási mozgásra vonatkozik. Kívül eső végpontnál `None` (`test_an_island_envelope_certifies_only_inside_it`).

### 5.5 Idő és metrikák

- **Lerakási idő:** trapézprofil a dinamika névleges minimumsebességével. Az átmenet ideje mozgásonként `joint_linear_time_s` (`PROVISIONAL`). A teljes idő a kettő összege.
- **Asztalidő:** azon mozgások ideje, amelyekben Z1–Z3 változik. Az emelés és a süllyesztés is ide tartozik, mert az asztal mozog.
- **Illesztési várakozás:** a hurok minden pontjára, ahol két darabvég találkozik (vágás vagy egész huroknál a varrat), az első és a második érintés közti idő. A mutató ennek maximuma. Hőmodell nélkül csak jelző, nem minősített.
- **Dominancia:** $a \prec b \iff \forall i\; a_i \le b_i + \varepsilon \;\wedge\; \exists i\; a_i < b_i - \varepsilon$, $\varepsilon = 10^{-9}$. A front a `COMPLIANT` stratégiák nem dominált halmaza.

## 6. Stratégiák és kiválasztás

| Család | Sorrend rétegenként | Megjegyzés |
|---|---|---|
| S0 `S0_CONVENTIONAL` | a generálási sorrend, egész hurkok | a hagyományos referencia |
| S1 `S1_SEGMENTED_CONSECUTIVE` | A1 A2 B1 B2 C1 C2: minden hurok egyben | a vágásnál folytatás |
| S2 `S2_ALTERNATING` | A1 B1 C1 A2 B2 C2 | első kör minden szigeten, majd második kör |
| S2R `S2R_ALTERNATING_SERPENTINE` | A1 B1 C1 C2 B2 A2 | a második kör visszafelé |
| S2[oₖ], S2R[oₖ] | más szigetsorrend | a hagyományos + legközelebbi szomszéd szerinti sorrendek, legfeljebb `max_island_orders` = 3; ismétlődő sorrend nélkül |
| S2X `S2X_RADIAL_TILT_RESEARCH` | S2, a kerületek radiálisan kifelé döntve | kutatás: eltérített szerszám nem minősített → soha nem `COMPLIANT` |

- **Kitöltés:** minden stratégiában a réteg kerületei után, a hagyományos sorrendben következik; azonos kitöltés, azonos anyag.
- **Irány:** egy hurok második darabja a közelebbi vége felől indul.
- **Többfalú sziget:** S1-ben minden hurok egyben épül; S2-ben az első kör minden hurok első darabja, a második kör a többi darab.

**Kiválasztás:**
1. Kötelező megfelelés, minden feltétel bizonyítva:
   - teljes lefedés, nincs kettős lerakás;
   - partíció `OK`;
   - minden lépés támasza `ACCEPTED`;
   - a lerakás minősített orientációban, tanúsított pózzal;
   - a munkadarab csúcssíkja és minden átmenet `ACCEPTED`.
2. A megfelelők közül súlyozás nélküli Pareto-front 7 célon: `total_s`, `head_e0_path_mm`, `table_move_s`, `extrusion_interruptions`, `island_switches`, `total_orientation_change_deg`, `joint_wait_max_s`.
3. A többi mutatót a rekord tárolja, a front nem használja.

**Keresés:** korlátos. Legfeljebb 3 szigetsorrend családonként és stratégiánként legfeljebb 6 alternatíva; ugyanaz a lépéssor nem értékelődik kétszer.

## 7. Dinamikus építési állapot

- **Állapotok minden lépés után** (`StepRecord.state`):
  - tételenként `DEPOSITED` / `PENDING` / `REJECTED` (+ ok);
  - szigetenként a kontúrszakaszai szerint `NOT_STARTED` / `PARTIAL` / `COMPLETE` (a kitöltés a tételállapotokban számít; az előnézet ezért „szigetek kontúrja” felirattal mutatja);
  - a függő tételekre `BUILDABLE_NOW` / `LATER`, a pillanatnyi anyaggal számolt támasz szerint.
- **Támasz:** minden szakasz előtt a `strand_graph` kerneleivel (`coverage`, `anchors`, `classify`, változatlan szabályok) a ténylegesen lerakott anyaggal és a deklarált előzetes rétegekkel. Egy darab horgonyjóváírást nem kap.
- **Ütközés:** a munkadarab-tanúsítvány minden lépésnél a pillanatnyi anyagfelhővel számol.
- **Függőség:** egy szakasz soha nem kerül az előfeltétele elé; ha mégis (beinjektált hibás sorrend), a támasz `REJECTED` és `DEPENDENCY_NOT_MET`.

## 8. Átmenetek és asztaldőlés

| Lépés | Mozgás | Mikor marad ki |
|---|---|---|
| 1 `STOP_EXTRUSION` | – | folytatásnál |
| 2 `LIFT` | közös aktuátoremelés (`lift_mm` = 1 mm, `ASSUMED`) + tanúsítvány szerinti többlet | folytatásnál, szigeten belül (`intra_island_lift` = hamis) |
| 3 `ROUTE` | E = 0 út a biztonsági magasságon; `DIRECT` a következő belépés fölé, `OUTSIDE` a szigetek közös középpontjától radiálisan kifelé, a legtávolabbi anyagon 5 mm-rel túli pontig (`ASSUMED`) | – |
| 4 `ORIENT` | az asztal elfordul; ez az egyetlen forgó mozgás, mindig a munka fölött | orientációváltás nélkül |
| 5 `APPROACH` | a következő belépés fölé, a külső oldalról (`OUTSIDE`) | `DIRECT` útvonalnál |
| 6 `DESCEND` | ellenőrzött süllyesztés a lerakási magasságra | – |
| 7 `RESUME_EXTRUSION` | – | – |

- **Útvonalak:** a tervező mindkét útvonalat megtervezi és tanúsítja; a legjobb elfogadottat választja, a többit `alternatives` alatt rögzíti.
- **Átmenet státusza:**
  - `ACCEPTED`, ha minden mozgás bizonyított;
  - `REJECTED`, ha gépi sértés van (távolság, metszés, tengely, aktuátor, mechanika);
  - `UNRESOLVED` minden egyéb esetben.
- **Dőlés csak E = 0 átmenetben:** az S2X-ben is csak a 4. lépés forog. A lerakás közbeni lemezmozgást a motor `PLATE_MOVES_DURING_DEPOSITION` okkal jelöli.
- **Radiális dőlés:** szigetenként a radiális kifelé dőlés jelöltjei (θ ∈ {2,5°; 5,0°}, φ a közös középponttól kifelé) a `strand_orientation` tilt-térképén megvalósíthatók. A stratégia a legnagyobb megvalósíthatót használja. A minősített tartomány sík rétegen egyelemű (NOMINAL, 0°): eltérített szerszámhoz nincs lerakási kernel (tulajdonosi döntés, `max_deviation_deg` 5° `PROVISIONAL`). Ezért az S2X és a `TILT` alternatíva kutatás (`research: true`), és soha nem számít megfelelőnek.

## 9. Hibakezelés

| Sorrend (megvalósítva) | Mit próbál | Megjegyzés |
|---|---|---|
| 0 | más útvonal | minden átmenetnél, a tervezőn belül: `DIRECT` és `OUTSIDE`, tanúsítvány szerinti többletemelés |
| 1 `ENTRY` | más belépési pont: a hibás szakasz megfordítva | |
| 2 `SPLIT` | más vágási pont: a második legjobb jelölt | ha van alternatív terv |
| 3 `ISLAND_ORDER` | más szigetsorrend | a következő legközelebbi sorrend |
| 4 `TILT` | más dőlésirány: radiálisan kifelé | csak kutatás, csak ha `evaluate_deviated` |
| 5 tartalék | hagyományos sorrend (S0) | csak ha maga is `COMPLIANT`; naplózva, `counted_as_segmented_success: false` |

A `conclude` minden szegmentált családra (S1, S2, S2R) egy eredményt ad:
- `SUCCEEDED` (mely változatok által);
- `FAILED_FALLBACK_CONVENTIONAL` (a tartalék megfelelő);
- `FAILED_NOT_PROVEN` (a tartalék sem megfelelő).

Mellé rögzíti a kipróbált változatokat (`tried`) és az okokat (`why`: pozíció, tétel, címke, szakasz, státusz, ok).

**Eltérés a feladat sorrendjétől (§7: belépés → dőlésirány → szög → útvonal → vágás → szigetsorrend → hagyományos):**
- Az útvonal minden átmenetnél eleve kipróbálásra kerül, ezért elöl áll.
- A dőlésirány a végére került, mert sík rétegen az egyetlen minősített orientáció a NOMINAL: más irány vagy szög nem adhat megfelelő eredményt, csak kutatási adatot.
- Külön „más szög” alternatíva nincs. A két radiális szög jelöltként kiértékelődik, és a legnagyobb megvalósítható kerül a stratégiába.

Ha az eltérített lerakás minősítést kap, a sorrendet a feladat szerintire kell állítani (17. fejezet).

**Pontos okok (példák a tesztekből és a próbából):**
- `ORIENTATION_NOT_FEASIBLE`;
- `SUPPORT_FLOATING_LOOP`;
- `MACHINE_ACTUATOR_LIMIT:LIFT`;
- `MACHINE_CLEARANCE_VIOLATION:DESCEND`;
- `WORKPIECE_NOT_PROVEN:DESCEND`;
- `DEPENDENCY_NOT_MET`;
- `DOUBLE_DEPOSITION`;
- `SKIPPED_PATH`;
- `DEPOSITION_ACTUATOR_LIMIT`;
- `DEVIATED_DEPOSITION_NOT_QUALIFIED`.

## 10. Mutatók

Minden stratégia ugyanazon az STL-en, profilon, réteggeometrián, kitöltésen és anyagon fut (egy ablak, egy szál-modell). A 26 mutató (`METRICS`, `strategies.csv` és `comparison.csv`):
- teljes idő, extrudálási idő, E = 0 idő, asztalidő;
- fej teljes útja, fej E = 0 útja, Z1 / Z2 / Z3 mozgás;
- fejtávolság minimuma összesen, gép, anyag (csúcssík), egyéb gépi minimum;
- maximális asztaldőlés, összes orientációváltás;
- szigetváltások, rétegváltások, extrudálás-megszakítások;
- nem elfogadott átmenetek, elutasított útvonaljelöltek;
- támaszmegfelelés %, felépített pálya %, lerakott térfogat, térfogateltérés %;
- leghosszabb illesztési várakozás, számítási idő.

A kötelező megfelelés (`compliance`) külön mező. A front csak a 7 célt használja, súlyozás nélkül.

## 11. Tanulás

- **Megfigyelés:** `observations` minden kísérletre (minden stratégiára és alternatívára) egyet ad. Tartalma:
  - kiinduló állapot: ablak, előzetes rétegek, deklarált tételek;
  - környezet: szigetek rétegenként, függetlenség, referencia-térfogat;
  - darabolás: szülőnként státusz, ok, arány, hossz;
  - sorrend, használt orientációk;
  - átmenetek: státusz és útvonal szerint, a hibásak legfeljebb 20-ig;
  - hibák, metrikák, eltérés a hagyományostól, megfelelés.
- **Tárolás:** a meglévő szerkezet, `GeometryKnowledgeStore` (schema 2), egy tranzakcióban, mindent vagy semmit. Kimenet `STRAND_STRATEGY_<státusz>`, szabály `ADAPTIVE_STRAND_SCHEDULING_V1`, a paraméterek regisztrálva, gyűjtés kódhash-sel, duplikátum nélkül.
- **Újrahasznosítás:** `known_shares` ugyanarra a geometriára (`representation_sha256`) a megfelelő szegmentált kísérletek vágási arányait adja vissza extra jelöltként (`KNOWN`). Ezeket ugyanúgy ellenőrzi; a döntési szabályok nem változnak.
- **Csak kifejezett útvonal:** headless `--knowledge-store`, vagy `run(store=…)`. A GUI nem ír tárba. A tanulási adatbázis (`learning_db`) és az élő `geometry_knowledge` tár érintetlen (`ModeTests.test_attempts_go_to_an_explicit_store_only`).

## 12. GUI és headless

**GUI:**
- Az oldalsávon új csoport: **„Adaptive Strand Scheduling – Experimental”**, mindkét elrendezésben. Elemei: bekapcsoló (alapból ki, nem mentett beállítás; a beállítások száma marad 29), első réteg, rétegszám (1–12, alapértelmezés 3), Futtatás, Megszakítás, Előnézet, állapotsor.
- A futás háttérszálon megy (16 MB verem), előrehaladás-jelzéssel. A megszakítás, a kikapcsolás és a modellváltás eldobja a futást; egy régi modellre számolt eredmény nem jelenik meg.
- Az oldalsáv `minimumSizeHint` szélessége mindkét elrendezésben 290 px (≤ 330).
- Az előnézeti ablak (`adaptive_dialog`) stratégiaválasztót, lépéscsúszkát, bizonyítékmentést és bezárást tartalmaz. A rajz és a szöveg kizárólag a motor adataiból készül (`frame`). Megmutatja:
  - a szigeteket és a szakaszazonosítókat;
  - az építési sorrendet, a vágási és folytatási pontokat;
  - a tételek pillanatnyi állapotát;
  - a θ/φ dőlést;
  - az E = 0 átmeneteket útvonallal;
  - a hibás átmeneteket okkal;
  - a stratégiák összehasonlítását.
- A mentés csak a 4 bizonyítékfájlt írja; G-kódot nem.
- A GUI az aktív gépprofilt használja; érvénytelen profilnál `NO_VALID_MACHINE_PROFILE`.

**Headless:** `batch_slice.py --adaptive-strand-scheduling [--adaptive-first-layer N] [--adaptive-layers N] [--adaptive-prior-layers N]`.
- A modellenként futtatott motor azonos a GUI-éval, ugyanazzal a rétegsorozat-lánccal.
- Kimenet:
  - `<modell>/adaptive_strand_scheduling/` alatt a 4 fájl;
  - a `run.json` metaadata: verzió, mód, export, fizikai státusz, paraméterek és hash-ük, kódhash;
  - a `models.csv` `adaptive_*` oszlopai.
- Ha a szeletelés hibás: `NOT_RUN_SLICE_FAILED`; paraméterhibánál `AdaptiveError` → `NOT_APPLICABLE`; egyéb kivétel → `ERROR` és 1-es kilépési kód.
- **A kapcsoló nélkül a kimenet változatlan** (`ModeTests.test_batch_slice_flag`: nincs `adaptive_` oszlop, a `layers.csv` bájtra azonos).

**GUI = headless:** a GUI-teszt ugyanarra a modellre és ablakra ugyanazt a `digest`-et kapja, mint a headless `run` (`test_the_window_runs_the_headless_backend`).

## 13. Tesztek és tesztregiszter

**Futtatások (helyben, célzottan, a regiszterrel ellenőrzött futtatón át):**

```
.venv/bin/python -B scripts/run_tests.py --discover-only --out headless_results/strand_03/tests/discover
.venv/bin/python -B scripts/run_tests.py --suite pipeline --select tests/test_adaptive_strand_scheduling.py \
  --select tests/test_geometry_integration.py --select tests/test_perimeter_normalization.py \
  --select tests/test_geometry_closeout.py --out headless_results/strand_03/tests/run_targeted_pipeline
.venv/bin/python -B scripts/run_tests.py --suite gui --select …/test_main_window_{section_jobs,settings,actions,
  profiles,geometry_mode,reference_plane_preview,layout,model_jobs,layer_sequence,background,runtime_log,
  geometry_collect,slice_cache,adaptive_strand}.py --out headless_results/strand_03/tests/run_targeted_gui
```

| Futás | Státusz | Tesztek | Kihagyás | Idő |
|---|---|---|---|---|
| felderítés | mind a 6 csomag = regiszter | pipeline 170, machine 345, learning 133, render 6, gui 222, harness 124 | – | – |
| pipeline: új csomagoló + a `batch_slice.py`-t hívó 3 csomagoló | `SUBSET_COMPLETED` | 4 csomagoló + 133 gyermek = 133 egyedi (ebből 44 új) | 0 | 2 p 33 s |
| gui: 13 érintett fájl (az ADAPT-01.6 kijelölése, mert a `reference_plane_preview.py` változott) + az új | `SUBSET_COMPLETED` | 183 egyedi | 0 | 5 p 50 s |
| pipeline újra (`run_targeted_pipeline_2`): a bővített tárolási teszt után | `SUBSET_COMPLETED` | 1 csomagoló + 44 gyermek | 0 | – |
| gui újra (`run_targeted_gui_2`): a `szigetek kontúrja` felirat után; új + akciók + elrendezés | `SUBSET_COMPLETED` | 25 egyedi | 0 | – |

A `SUBSET_COMPLETED` csak a kiválasztott fájlokra vonatkozik, nem csomageredmény. **Teljes regresszió nem futott.** Más tesztről a riport nem állít semmit.

A két újrafuttatás oka:
- A `ModeTests.test_attempts_go_to_an_explicit_store_only` kiegészült: egy tárral futó `run` az ismert arányt `KNOWN` jelöltként kínálja fel, és ugyanúgy ellenőrzi.
- A GUI-szöveg pontosabb lett.

A motor forrása az első futások óta nem változott: a próba, a batch és a végleges fájlok hash-e azonos.

| Feladat-teszt | Tesztek | Mit és mihez képest |
|---|---|---|
| T1 egy hurok kettévágása | `SplitTests` (6), `PartitionFaultTests` (3) | minden hurok két pontos darab (csúcsok, ívek, hossz, térfogat ≤ 1e-9); a darabrekordok minden mezője; a vágás nem automatikusan középen (sarok 90°, illetve a szomszédhoz legközelebbi); nyitott, rövid és vágás nélküli hurok egészben; laza varrat → elmozdult belépés; 3 darab; átfedés, hézag, kettős, idegen geometria, hibás térfogat, egy sorrend lefedése |
| átmenetek | `CertificateTests` (5), `PlannerTests` (5) | statikus csúcssík = `npm.tip_plane_certificate`; gépi mozgás = `npm.machine_check`; a forgó korlát befoglal egy 801 mintás FK-orákulumot (< 0,05 mm szoros); tartományon kívüli állapot → `REJECTED` / `ACTUATOR_LIMIT`; burok csak belül; sablon és útvonalak; folytatásnál nincs mozgás; az asztal csak a munka fölött fordul (az `ORIENT` az egyetlen forgó mozgás, többletemelés > 0); emelés 400 mm → `MACHINE_ACTUATOR_LIMIT:LIFT`; süllyesztés −11 mm → `REJECTED`, −2 mm → `UNRESOLVED` `WORKPIECE_NOT_PROVEN:DESCEND` |
| T2 két torony | `TwoTowerTests` (3) | legalább 3 stratégia azonos ablakon, mind megfelelő, a térfogat ≤ 1e-9; S0 / S1 / S2 címkesor; front és kimenet |
| T3 három sziget | `ThreeIslandTests` (5), `TubeTests` (1) | S2 `A1 B1 C1 A2 B2 C2`, S2R; minden darab pontosan egyszer minden sorrendben; minden átmenet tanúsított; állapot minden lépés után; a radiális dőlés csak kutatás; kétfalú szigetek S1 / S2 sorrendje |
| T4 elágazás | `BranchingTests` (1) | a 10. réteg elágazó (közös szülő), a 11.-től független szigetek |
| T5 SNAKES | `SnakesTests` (3) | valódi elágazások 116 / 123; minden sorrend megfelelő a 115–118, 122–125, 300–302 ablakban; S2 címkék; S2 lassabb S0-nál |
| T6 szándékos hibák | `FailureTests` (7) | elérhetetlen szakasz + naplózott tartalék; sikertelen tartalék → `FAILED_NOT_PROVEN`; elégtelen támasz (`SUPPORT_FLOATING_LOOP`, alternatívák: `ENTRY`, tartalék); aktuátorhatár; hibás függőség (`DEPENDENCY_NOT_MET`); kettős lerakás; kihagyott pálya (`SKIPPED_PATH`) |
| T7 kikapcsolva változatlan; GUI = headless | `ModeTests` (5) + 4 GUI-teszt + a meglévő batch- és GUI-tesztek | alapból ki, export megtagadva; determinisztikus (bájtra azonos fájlok); bizonyítékfájlok; csak kifejezett tár (+ `KNOWN` jelölt); `batch_slice.py` kapcsoló nélkül bájtra azonos `layers.csv`, nincs `adaptive_` oszlop, a modell fölötti ablak `NOT_APPLICABLE`; GUI: alapból ki és nem mentett (29 beállítás), a GUI a headless motort futtatja (azonos `digest`), előnézeti ablak, megszakítás / kikapcsolás / új modell |

**Tesztregiszter** (`scripts/test_id_registry.json`, SHA-256 `f9f2a4e5…` → `fc93b3c0…`): csak hozzáadás, a `child_protocol.load_registry` visszajátszása rendben.
- `suites.pipeline.ids`: +1 (`test_adaptive_strand_scheduling.ActiveAdaptiveStrandSchedulingTests.test_active_adaptive_strand_scheduling`);
- `children["tests/test_adaptive_strand_scheduling.py"]`: új (aktív forrás, `require_core`, szanitizált profil, 44 azonosító, `baseline_sha256` az üres alapé);
- `suites.gui.ids`: +4 (`test_main_window_adaptive_strand.AdaptiveWindowTest.*`);
- `changes`: 3 új bejegyzés, #63 `suite:pipeline`, #64 `child:tests/test_adaptive_strand_scheduling.py`, #65 `suite:gui`, `task: STRAND-03`.

Mindhárom `reviewed: "PENDING: written by STRAND-03; ids = post-edit discovery; user review before any checkpoint"`. **Nincs jóváhagyva**: tulajdonosi döntés kell.

## 14. SNAKES: elágazás és független szigetek

`stl/definy test snakes.stl`, robusztus geometriai mód, automatikus metszetjavítás, h = 0,2 mm.

| Ablak | Szigetek rétegenként | Elágazás | Első független réteg | Legkisebb szigetrés [mm] |
|---|---|---|---|---|
| 115–118 | 1 / 2 / 2 / 2 | 116: 1 → 2, közös szülő | 117 | 0,40 (116) → 0,56 → 0,71 |
| 122–125 | 2 / 3 / 3 / 3 | 123: 2 → 3, közös szülő | 122 (124-től ismét) | 1,34 / 0,46 (123) → 0,61 → 0,77 |
| 300–302 | 3 / 3 / 3 | – | 300 | 47,9–48,3 |
| 480–482 | 3 / 3 / 3 | – | 480 | 59,9–60,1 |

A szigetek közötti rés a 116. réteg után rétegenként kb. 0,156 mm-rel nő. Mind a négy ablakban minden S0/S1/S2/S2R változat `COMPLIANT`, 100 %-ban felépítve. A címkék a modell szerkezetét követik; például S2 a 117. rétegen `A1 B1 A2 B2`, a 124. rétegen `A1 C1 B1 A2 C2 B2` (szigetsorrend a legközelebbi szomszéd szerint).

## 15. Próbafuttatás és összehasonlítás

```
.venv/bin/python -B scripts/strand_03_trial.py --run trial_20261217
```

Kimenet: `headless_results/strand_03/trial_20261217/`. Esetenként a 4 bizonyítékfájl, valamint `summary.json` (azonosság, ablak, függetlenség, kimenet, időzítés) és `comparison.csv` (74 sor). Napló: `headless_results/strand_03_trial_20261217.log`. Kilépési kód 0, 9/9 eset lefutott.

Kódhash-ek (a futás `summary.json`-jában is):

| Modul | SHA-256 |
|---|---|
| `strand_segments.py` | `919bbb72a15a201e4337374659a6a911f154d63ba9abf6b069368e205f1b0c24` |
| `strand_transitions.py` | `7c0774c334f2090dd7f14b4524e0a955b2c62f7f314881bc9a0b68304cfcad30` |
| `adaptive_strand_scheduling.py` | `c329c39135e476a211d5d5b6207838bb21667a3dbfb43ca018e6a64dce6f8652` |

### 15.1 Esetek

| Eset | Modell | Ablak | Megjegyzés |
|---|---|---|---|
| two_towers | 2 henger r 5 mm, 30 mm-re | 3–4 | |
| three_towers | 3 henger r 5 mm | 3–4 | + S2X |
| tubes | 2 cső (r 3–6 mm, két fal) | 3–4 | többhurkos szigetek |
| branching | törzs 12 × 5 × 2 mm + két 4 × 5 × 2 mm-es ág | 9–11 | 1 → 2 sziget |
| floating | henger + 2 mm-rel a tálca fölött lebegő doboz | 10–11 | szándékos támaszhiba |
| snakes_115 / 122 / 300 / 480 | `definy test snakes.stl`, robusztus | 115–118, 122–125, 300–302, 480–482 | 300: + S2X |

### 15.2 Összesítés

| Eset | Rétegek | Szigetek / réteg | S0 idő [s] | S2 ΔT | S2 ΔE=0 | Legjobb váltakozó | ΔT | ΔE=0 | Front | Futásidő [s] |
|---|---|---|---|---|---|---|---|---|---|---|
| two_towers | 3–4 | 2/2 | 5,906 | +25,3 % | +87,6 % | S2R[o1] | +15,4 % | +57,7 % | S0, S1 | 4,9 |
| three_towers | 3–4 | 3/3 | 9,687 | +24,0 % | +67,1 % | S2R[o2] | +19,7 % | +59,5 % | S0, S1 | 17,0 |
| tubes | 3–4 | 2/2 | 7,846 | +23,2 % | +89,9 % | S2R[o1] | +16,8 % | +71,7 % | S0, S1 | 8,0 |
| branching | 9–11 | 1/2/2 | 3,791 | +22,7 % | +83,2 % | S2R[o1] | +12,0 % | +46,1 % | S0 | 5,2 |
| floating | 10–11 | 2/2 | `REJECTED` | | | | | | – | 2,2 |
| snakes_115 | 115–118 | 1/2/2/2 | 45,760 | +3,7 % | +24,9 % | S2R[o1] | +2,5 % | +20,5 % | S0, S1 | 15,6 |
| snakes_122 | 122–125 | 2/3/3/3 | 47,771 | +6,4 % | +40,9 % | S2R[o2] | +4,3 % | +28,7 % | S0, S1 | 21,8 |
| snakes_300 | 300–302 | 3/3/3 | 23,688 | +23,8 % | +68,3 % | S2R[o2] | +20,4 % | +61,7 % | S0, S1 | 36,8 |
| snakes_480 | 480–482 | 3/3/3 | 45,761 | +15,1 % | +63,2 % | S2R | +13,4 % | +55,2 % | S0, S1 | 17,0 |

A „legjobb váltakozó” a legkisebb idejű megfelelő S2 vagy S2R változat. ΔT és ΔE=0 S0-hoz képest értendő.

**Közös értékek minden megfelelő stratégiában:**
- felépített pálya 100 %, támaszmegfelelés 100 %, térfogateltérés 0,0 %;
- 0 nem elfogadott átmenet és 0 elutasított útvonaljelölt;
- fej–anyag minimum 0,05 mm;
- maximális dőlés 0°, orientációváltás 0°.

A fej–gép minimum esetenként: 3,10 / 2,00 / 3,41 / 5,49 / 21,36 / 24,03 / 35,04 / 32,71 mm; az egyéb gépi minimum 38,2–47,1 mm. S2-ben Z1 = Z2 = Z3 út: 10,2 → 18,2 mm (két torony) … 28,4 → 46,4 mm (SNAKES 300/480), mert minden szigetváltás 1 mm emelés + 1 mm süllyesztés.

### 15.3 A váltakozás költségének összetevői

| Eset | Δ megszakítás | Δ szigetváltás | Δ asztalidő [s] | Illesztési várakozás S0 → S2 [s] |
|---|---|---|---|---|
| two_towers | +4 | +4 | +0,420 | 0,507 → 1,414 |
| three_towers | +6 | +6 | +0,630 | 0,507 → 2,268 |
| tubes | +8 | +4 | +0,420 | 0,612 → 2,190 |
| branching | +4 | +4 | +0,420 | 0,545 → 0,799 |
| snakes_115 | +6 | +6 | +0,630 | 2,810 → 3,157 |
| snakes_122 | +11 | +11 | +1,155 | 2,017 → 3,265 |
| snakes_300 | +9 | +9 | +0,945 | 0,685 → 3,346 |
| snakes_480 | +9 | +9 | +0,945 | 1,113 → 4,720 |

Az S2R a második kört visszafelé járja, így minden rétegen eggyel kevesebb távoli váltás kell (pl. three_towers 35 → 33 megszakítás). Ezért a legjobb váltakozó változat mindig S2R. A legközelebbi-szomszéd szigetsorrend ([oₖ]) S2R-rel tovább csökkenti a váltásokat (three_towers 14 → 12), S2-vel viszont növeli. Az extrudálási idő minden stratégiában csaknem azonos (pl. three_towers 6,090 s, illetve 6,110–6,120 s). Az eltérés teljes egészében az E = 0 részből jön.

### 15.4 Radiális dőlés (S2X, kutatás)

| Eset | Idő [s] | ΔT | Asztalidő [s] | Max. dőlés | Orientációváltás | Nem elfogadott átmenet | Fej–anyag korlát [mm] | Okok |
|---|---|---|---|---|---|---|---|---|
| three_towers | 25,108 | +159,2 % | 14,301 | 5,0° | 69,1° | 13 (mind `UNRESOLVED`) | −0,605 | `DEVIATED_DEPOSITION_NOT_QUALIFIED; PLATE_MOVES_DURING_DEPOSITION; WORKPIECE_NOT_PROVEN`, `TRANSITION_WORKPIECE_NOT_PROVEN:LIFT` / `:DESCEND` |
| snakes_300 | 58,934 | +148,8 % | 30,086 | 5,0° | 154,9° | 20 | −1,143 | ugyanezek |

A negatív érték a konzervatív alsó korlát, nem bizonyított ütközés; az eredmény ezért `NOT_PROVEN`, nem `REJECTED`. A forgó korlát 26, illetve 46 mozgáson futott. Az S2X adja a futásidő legnagyobb részét: 6,8 s a 17,0 s-ból, 20,0 s a 36,8 s-ból.

### 15.5 Hibaeset (lebegő sziget)

- A 10. rétegen a B sziget (a lebegő doboz alja) alatt nincs anyag, ezért a hurok vágás nélkül marad (`NO_SUPPORTED_CUT`).
- Minden sorrend a B szigetnél áll meg: `SUPPORT_FLOATING_LOOP`, a pálya 53,9 %-a épül fel.
- Kipróbált alternatívák családonként: `ENTRY`, `ISLAND_ORDER`. `SPLIT` nincs, mert a hurok egész; `TILT` nincs, mert ebben az esetben nincs kutatási változat.
- A tartalék S0 maga is `REJECTED`, ezért mindhárom család `FAILED_NOT_PROVEN`, `counted_as_segmented_success: false`, `why` a pontos lépéssel (pozíció 2, `L10:B`).

### 15.6 Számítási idő

| Eset | Előkészítés [s] | S0 [s] | S1 + S2-család [s] | S2X [s] | Alternatívák [s] | Összesen [s] | Rétegenként [s] | Gépi ellenőrzés (találat / számolt) | Örökölt mozgás | Forgó korlát |
|---|---|---|---|---|---|---|---|---|---|---|
| two_towers | 1,47 | 1,35 | 2,11 | – | – | 4,94 | 2,47 | 267 / 55 | 80 | 0 |
| three_towers | 3,06 | 2,52 | 4,60 | 6,82 | – | 17,00 | 8,50 | 724 / 190 | 172 | 26 |
| tubes | 3,16 | 1,42 | 3,38 | – | – | 7,96 | 3,98 | 249 / 73 | 240 | 0 |
| branching | 0,65 | 2,00 | 2,57 | – | – | 5,22 | 1,74 | 284 / 80 | 68 | 0 |
| floating | 1,19 | 0,69 | 0,14 | – | 0,17 | 2,20 | 1,10 | 107 / 5 | 137 | 0 |
| snakes_115 | 5,30 | 5,17 | 5,10 | – | – | 15,58 | 3,90 | 732 / 150 | 564 | 0 |
| snakes_122 | 5,30 | 6,93 | 9,59 | – | – | 21,83 | 5,46 | 1671 / 275 | 752 | 0 |
| snakes_300 | 6,89 | 3,72 | 6,14 | 19,99 | – | 36,76 | 12,25 | 1130 / 304 | 420 | 46 |
| snakes_480 | 5,93 | 3,50 | 7,57 | – | – | 17,02 | 5,67 | 974 / 188 | 655 | 0 |

Az „előkészítés” a rétegsorozat, a szál-modell, az orientációk, a darabolás, a statikus támasz és a lerakási burkok együtt. Az S0 ideje a hideg gyorsítótárakat is tartalmazza, ezért nagyobb, mint egy későbbi stratégiáé. Gépi ellenőrzés: a pontos mozgás szerinti gyorsítótár találatai, illetve a ténylegesen kiszámolt `Motion5DEngine`-ellenőrzések.

**Többletköltség:** a hagyományos S0 a szükséges előkészítéssel 1,9–12,2 s. A teljes kísérleti futás ennek 1,2–2,0-szerese S2X nélkül, és 3,0–3,5-szerese a kutatási S2X-szel (three_towers, snakes_300). Teljes modellre ez sok: a SNAKES 535 rétegén rétegenként 3,9–5,7 s mellett kb. 35–51 perc.

### 15.7 Headless: `batch_slice.py` a kapcsolóval és nélküle

Bemenet: a három tornyos modell STL-ként (`headless_results/strand_03/batch/inputs/three_towers.stl`, 480 lap, SHA-256 `fdc9399d…`). A modell a próba `towers()` függvényével készült. Napló: `headless_results/strand_03/batch/batch_20261217.log`.

| Futás | Kapcsolók | Eredmény |
|---|---|---|
| `off` | – | `SLICED_GEOMETRY_ONLY`; `models.csv` 14 oszlop |
| `on` | `--adaptive-strand-scheduling` (alapértelmezés: 0. réteg, 3 réteg, 1 előzetes) | `models.csv` 22 oszlop (+8 `adaptive_*`); `SIMULATED_PREVIEW_ONLY`; 9 stratégia, 8 megfelelő; front `S0;S1`; minden család `SUCCEEDED`; `digest` `6c9702c6…`; 47,1 s |
| `on_store1` | + `--knowledge-store` (új bizonyítéktár) | ugyanaz a `digest`; a tár: 10 megfigyelés (1 geometriai + 9 kísérlet: 8 `STRAND_STRATEGY_COMPLIANT`, 1 `STRAND_STRATEGY_NOT_PROVEN`), 15 szabály, 2 gyűjtés |
| `on_store2` | + ugyanaz a tár | ugyanaz a `digest`; 0 új megfigyelés (nincs duplikátum), provenancia 10 → 20, gyűjtés 4 |

A második tárral futás az ismert arányokat visszaolvasta (0,248569; 0,25; 0,65; 0,75). Ezek a rácsjelöltekkel pontosan egybeesnek, illetve csúcsra igazítás után a tartományon kívül esnek, ezért új jelölt nem lett, és az eredmény bitre azonos. A `KNOWN` jelölt útvonalát a bővített teszt nem rácsra eső aránnyal (0,37) ellenőrzi.

- **`off` és `on` összevetése:**
  - a közös `models.csv` oszlopok egyeznek, kivéve a `slice_seconds`-ot (10,569 és 7,937 s, időmérés);
  - a `layers.csv` mind a négy futásban bájtra azonos (`3ca782e4…`);
  - G-kód sehol nem keletkezett;
  - a `run.json` rögzíti a módot, az exportpolitikát (`PREVIEW_ONLY`), a fizikai státuszt (`NOT_QUALIFIED`), a paramétereket és a kódhash-t; ez egyezik a próbáéval.
- **Első ablak (0–2. réteg, előzetes réteg nélkül, a tálca a támasz):**
  - S0 21,426 s, E = 0 út 471,1 mm;
  - S2 24,915 s (+16,3 %), 762,6 mm (+61,9 %);
  - legjobb váltakozó S2R[o2] 24,468 s (+14,2 %), 751,6 mm (+59,5 %);
  - S2X `NOT_PROVEN`, 44,78 s.

  Az első réteg tehát alkalmazható. A tendencia ugyanaz, mint feljebb.

### 15.8 Előnézet a motor adataiból

`headless_results/strand_03/preview/`: 5 PNG és 5 szöveges jelentés, a GUI `frame`, `draw_frame` és `report_text` függvényeivel, ablak nélkül (Agg). A szkript (`render_preview.py`) a mappában van.
- **SNAKES 124. réteg, S2, lépés 72/134 (`L124:B2`):**
  - sorrend A1 (67) → C1 (68) → B1 (69) → A2 (70) → C2 (71) → B2 (72);
  - a vágási és folytatási pontok ×-szel, az E = 0 átmenetek pontozott vonallal;
  - állapot: lerakva 72, most építhető 28, később 34, elutasítva 0;
  - a 124. réteg szigeteinek kontúrja `COMPLETE`, a 125.-é `NOT_STARTED`.
- **Három torony, S2X, lépés 21/36 (`L4:C1`):**
  - θ = 2,5°, φ = 150°;
  - `NOT_PROVEN`: `DEVIATED_DEPOSITION_NOT_QUALIFIED; PLATE_MOVES_DURING_DEPOSITION; WORKPIECE_NOT_PROVEN`;
  - átmenet `ISLAND_SWITCH · DIRECT · UNRESOLVED · WORKPIECE_NOT_PROVEN:LIFT`, orientációváltás 6,61°;
  - a hibák listája lépésenként.

## 16. Munka közben talált és javított hibák (saját, új kód)

| # | Hiba | Javítás |
|---|---|---|
| 1 | Az örökölt burok nem gyorsított, mert az FK (`_rotates`, `tip_plane`) dominált | FK-gyorsítótár a tervezőben és a gépkontextusban; profilozott futás 26,2 → 19,0 s |
| 2 | A headless sorozat metszetjavítás nélkül készült, ezért a GUI és a headless `digest` eltért volna | `AdaptiveParams.sequence_params`: `corrections = AUTOMATIC` és `ExtrusionParams(w, h)`, mint a GUI-ban |
| 3 | Tartományon kívüli állapotnál (emelés 400 mm → Z = 420,85 mm) az FK `ValueError`-t dobott, a tervező összeomlott | a mozgás `REJECTED` / `ACTUATOR_LIMIT`, `STATE_OUT_OF_RANGE`; a lerakási ellenőrzés `DEPOSITION_ACTUATOR_LIMIT` |
| 4 | Egy kihagyott darab csak partíciós `GAP`-ként jelent meg, nem `SKIPPED_PATH`-ként | a lefedés szülőnként a teljes várt darabcsoporttal szemben |
| 5 | Többhurkos szigetnél S1 a hurkok első darabjait váltogatta | S1: minden hurok egyben (A1 A2, majd a következő hurok) |
| 6 | A gyermekprotokoll a nem tükrözött `TestCase`-ősosztályokat elutasítaná | `_ModelCase`, `_PlannerCase` mixinná alakítva |
| 7 | A `TILT` alternatíva S2 / S2R / S1 családban csak az S2X-ben vette figyelembe az orientációt | `build_strategy` minden családban a kért orientációt adja a kerületeknek; nem NOMINAL orientációnál `research = true` |
| 8 | A gépkontextus a profil neve szerint gyorsítótárazódott: egy szerkesztett, azonos nevű profil a régit kapta volna | kulcs: `profile_config_id` (név, konfigurációs fájl, gép- és világujjlenyomat) |

## 17. Ismert korlátok, hátralévő problémák, a következő lépés feltételei

1. **Csak sík (S0) rétegeken próbálva.** A kód bármely rétegsorozat-módot elfogad, de dőlt réteget a próba és a tesztek nem futtattak.
2. **Az eltérített (dőlt asztalos) lerakás nem minősített.** Az S2X és a `TILT` csak kutatási adat. A dőlés haszna csak akkor mérhető, ha a lerakási kernel a dőlt szerszámot is kezeli, és megoldódik az egyidejű lemezmozgás lerakás közben (M20 óta `UNRESOLVED`). Ez a térben döntött kontúrgeometria előfeltétele is.
3. **Nincs hő- és anyagmodell.** A váltakozás lehetséges előnyei (hőegyensúly, rétegidő szigetenként, illesztési hőmérséklet) nem mérhetők. Az illesztési várakozás csak jelző.
4. **A dinamika `PROVISIONAL`.** Az idők becslések; a sorrendek egymáshoz mérése értelmes, az abszolút érték nem minősített.
5. **A támasz a ritka kitöltés fölött.** A szál-modellben a fedőrétegek nem tömörek. Egy varrat ezért kerülhet 20 %-os kitöltés fölé, ilyenkor a vágás arrébb kerül, és S1 drágább lesz S0-nál (elágazó modell: +1,4 %). A támaszszabály szándékosan nem lazult.
6. **Kettőnél több szakasz** csak az adatszerkezetben van meg.
7. **A §7 sorrendjétől való eltérés** (9. fejezet): útvonal elöl, dőlés hátul, külön „más szög” alternatíva nincs.
8. **Számítási költség:** rétegenként 1–12 s. Teljes modellre ablakonkénti futtatás vagy gyorsítótár-újrahasznosítás kellene.
9. **A munkadarab-tanúsítvány** a fej csúcssík fölötti alkatrészeire vonatkozik; az anyag a kerettel, kocsikkal, teleszkópokkal és a lemezzel nincs értékelve (mint a `nonplanar_motion`-ban).
10. **`ASSUMED` paraméterek:** `lift_mm` 1 mm, `outside_margin_mm` 5 mm, `min_segment_mm` 4 mm, az aránytartomány [0,25; 0,75], `max_island_orders` 3, `max_alternatives` 6. Ezek tulajdonosi döntést igényelnek.
11. **A kutatási S2X alapból be van kapcsolva** a GUI-ban és a headlessben (`evaluate_deviated = true`). Ez a futásidő nagy része, ha van radiális jelölt. A tulajdonos döntése, hogy alapból maradjon-e.
12. **A GUI nem ír a tudástárba;** csak a headless kifejezett útvonallal.
13. **Teljes regresszió nem futott** (célzott tesztelés; 13. fejezet). A tesztregiszter 3 új bejegyzése (#63–65) `PENDING`.

**A következő lépés feltételei:**
- tulajdonosi döntés a regiszterbejegyzésekről és az `ASSUMED` paraméterekről;
- teljes regresszió a lezárás előtt;
- a dőlt lerakás kernele és az egyidejű lemezmozgás tanúsítása, mielőtt a dőlés bármely stratégiában megfelelő lehet;
- hő- vagy rétegidő-cél, ha a váltakozás előnyét igazolni kell.

## 18. Mellékhatás-ellenőrzés

- **Követett fájlok, amelyek változtak** (`git diff --name-only HEAD`):
  - `batch_slice.py`, `core/ui/gui_actions.py`, `core/ui/reference_plane_preview.py` (csak hozzáadás, 3. fejezet);
  - `scripts/test_id_registry.json` (csak hozzáadás, 13. fejezet);
  - a `geometry_knowledge/geometry_knowledge.sqlite` staged módosítása a feladat előtti (utolsó módosítás 2026-12-14 23:23:42); ehhez a feladat nem nyúlt.
- A `core/slicing` és a `core/machine` követett fájljai nem változtak (`git diff` üres).
- Az élő tudástárba és a `learning_db`-be (a mappa üres) nem került írás. A bizonyítéktár külön fájl: `headless_results/strand_03/batch/knowledge_evidence.sqlite`.
- A `headless_results/task_02_07_06b_vis_03/gui_exports/20261214-233125/` követetlen mappa a feladat előtti.
- A `batch_slice.py` kimenete kapcsoló nélkül változatlan (15.7; `ModeTests.test_batch_slice_flag`).
- A GUI-ban az új csoport alapból ki van kapcsolva:
  - a mentett beállítások száma marad 29;
  - az oldalsáv `minimumSizeHint` szélessége 290 px;
  - a 13 érintett meglévő GUI-tesztfájl sikeres (13. fejezet);
  - a hagyományos szeletelés és export útja nem változott (`EXPORT_REFUSED` csak a kísérleti eredményre vonatkozik).

## 19. Amit ez a feladat nem csinált

- nem írta át a szeletelőt; a meglévő geometriát, matematikát, kinematikát és ütemezést használja;
- nem változtatta meg a kontúrgeometriát; a dőlt vagy ívelt kontúrszakaszokhoz nem nyúlt;
- nem vett fel új gépparamétert, és nem változtatta a gépgeometriát, a támaszszabályokat vagy a tanulási döntési szabályokat;
- nem engedélyez gyártási G-kód exportot a kísérleti stratégiához;
- nem írt az élő `geometry_knowledge` tárba és a `learning_db`-be;
- nem hagyott jóvá regiszterbejegyzést, nem készített commitot vagy taget, és nem futtatott teljes regressziót;
- nem változtatta meg a gyártási alkalmasság státuszát (`NOT_QUALIFIED`).

## 20. Bizonyítékok

| Bizonyíték | Hely |
|---|---|
| Próbafuttatás (9 eset × 4 fájl, `summary.json`, `comparison.csv`) | `headless_results/strand_03/trial_20261217/` |
| A próba naplója | `headless_results/strand_03_trial_20261217.log` |
| Tesztfuttatások (`run_manifest.json`) | `headless_results/strand_03/tests/{discover, run_targeted_pipeline, run_targeted_gui, run_targeted_pipeline_2, run_targeted_gui_2}` |
| Tesztnaplók | `headless_results/strand_03/tests_20261217.log`, `tests_20261217_rerun.log` |
| Headless kapcsoló és tanulás | `headless_results/strand_03/batch/` (`inputs/`, `off/`, `on/`, `on_store1/`, `on_store2/`, `knowledge_evidence.sqlite`, `batch_20261217.log`) |
| Előnézeti képkockák | `headless_results/strand_03/preview/` (5 PNG, 5 TXT, `render_preview.py`) |

| Fájl | SHA-256 |
|---|---|
| `core/slicing/strand_segments.py` | `919bbb72a15a201e4337374659a6a911f154d63ba9abf6b069368e205f1b0c24` |
| `core/slicing/strand_transitions.py` | `7c0774c334f2090dd7f14b4524e0a955b2c62f7f314881bc9a0b68304cfcad30` |
| `core/slicing/adaptive_strand_scheduling.py` | `c329c39135e476a211d5d5b6207838bb21667a3dbfb43ca018e6a64dce6f8652` |
| `core/ui/adaptive_strand_view.py` | `67e11951be419173262f44313c3adb9c881fd036be885794e49bb958da661613` |
| `core/ui/reference_plane_preview.py` | `3caac6f7b158773f02c87c9e56bfce371055c9a8a2c2eeacdbca21651768411a` |
| `core/ui/gui_actions.py` | `7f254daf538a0e130d1536a9ef44b5c279c86ee9156eac8adfe166ab6ab7dc94` |
| `batch_slice.py` | `332bbdf125d3e51338c423f0ccb76dd5552fc5a0248b4afa60a34d11bf021742` |
| `scripts/test_id_registry.json` | `fc93b3c01525da026210b189a58e37d5b54a97b7030f068b19d979ed76bcde21` |

## Függelék: stratégiánkénti összehasonlítás

A `comparison.csv` kivonata (`headless_results/strand_03/trial_20261217/`). ΔT és ΔE=0 S0-hoz képest; „Megszak.” = extrudálás-megszakítások, „Illesztési várakozás” = a leghosszabb idő két darabvég találkozásáig (jelző), „Számítás” = a stratégia szimulációs ideje (az S0-é a hideg gyorsítótárakkal). A lebegő esetben nincs megfelelő S0, ezért ott nincs Δ.

### two_towers

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 5,906 |  | 140,6 |  | 19 | 4 | 0,533 | 0,507 | 1,35 |
| S1 | COMPLIANT | igen | 5,906 | +0,0 % | 140,6 | +0,0 % | 19 | 4 | 0,533 | 0,507 | 0,20 |
| S2 | COMPLIANT |  | 7,400 | +25,3 % | 263,8 | +87,6 % | 23 | 8 | 0,953 | 1,414 | 0,90 |
| S2R | COMPLIANT |  | 7,181 | +21,6 % | 240,7 | +71,2 % | 21 | 8 | 0,953 | 1,496 | 0,78 |
| S2[o1] | COMPLIANT |  | 8,094 | +37,1 % | 322,3 | +129,2 % | 23 | 10 | 1,163 | 1,414 | 0,18 |
| S2R[o1] | COMPLIANT |  | 6,817 | +15,4 % | 221,7 | +57,7 % | 21 | 6 | 0,743 | 1,496 | 0,06 |

### three_towers

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 9,687 |  | 290,1 |  | 29 | 8 | 0,953 | 0,507 | 2,52 |
| S1 | COMPLIANT | igen | 9,687 | +0,0 % | 290,1 | +0,0 % | 29 | 8 | 0,953 | 0,507 | 0,50 |
| S2 | COMPLIANT |  | 12,014 | +24,0 % | 484,7 | +67,1 % | 35 | 14 | 1,583 | 2,268 | 1,08 |
| S2R | COMPLIANT |  | 11,793 | +21,7 % | 461,0 | +58,9 % | 33 | 14 | 1,583 | 2,907 | 1,34 |
| S2[o1] | COMPLIANT |  | 12,428 | +28,3 % | 535,0 | +84,4 % | 35 | 14 | 1,583 | 2,418 | 0,87 |
| S2R[o1] | COMPLIANT |  | 12,248 | +26,4 % | 516,0 | +77,8 % | 33 | 14 | 1,583 | 2,941 | 0,43 |
| S2[o2] | COMPLIANT |  | 13,168 | +35,9 % | 598,9 | +106,4 % | 35 | 16 | 1,793 | 2,167 | 0,33 |
| S2R[o2] | COMPLIANT |  | 11,595 | +19,7 % | 462,6 | +59,5 % | 33 | 12 | 1,373 | 2,878 | 0,06 |
| S2X | NOT_PROVEN |  | 25,108 | +159,2 % | 517,0 | +78,2 % | 35 | 16 | 14,301 | 5,482 | 6,82 |

### tubes

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 7,846 |  | 172,5 |  | 43 | 4 | 0,533 | 0,612 | 1,42 |
| S1 | COMPLIANT | igen | 7,846 | +0,0 % | 172,5 | +0,0 % | 43 | 4 | 0,533 | 0,612 | 0,32 |
| S2 | COMPLIANT |  | 9,663 | +23,2 % | 327,6 | +89,9 % | 51 | 8 | 0,953 | 2,190 | 0,99 |
| S2R | COMPLIANT |  | 9,576 | +22,1 % | 321,3 | +86,2 % | 49 | 8 | 0,953 | 2,634 | 1,25 |
| S2[o1] | COMPLIANT |  | 10,370 | +32,2 % | 387,5 | +124,6 % | 51 | 10 | 1,163 | 2,190 | 0,38 |
| S2R[o1] | COMPLIANT |  | 9,160 | +16,8 % | 296,3 | +71,7 % | 49 | 6 | 0,743 | 2,634 | 0,43 |

### branching

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 3,791 |  | 56,3 |  | 18 | 4 | 0,646 | 0,545 | 2,00 |
| S1 | COMPLIANT |  | 3,843 | +1,4 % | 62,5 | +11,1 % | 18 | 4 | 0,646 | 0,545 | 0,32 |
| S2 | COMPLIANT |  | 4,652 | +22,7 % | 103,1 | +83,2 % | 22 | 8 | 1,066 | 0,799 | 0,78 |
| S2R | COMPLIANT |  | 4,542 | +19,8 % | 93,4 | +65,9 % | 20 | 8 | 1,066 | 0,904 | 0,68 |
| S2[o1] | COMPLIANT |  | 4,867 | +28,4 % | 104,5 | +85,6 % | 22 | 10 | 1,276 | 0,909 | 0,76 |
| S2R[o1] | COMPLIANT |  | 4,244 | +12,0 % | 82,2 | +46,1 % | 20 | 6 | 0,856 | 0,904 | 0,03 |

### floating

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,69 |
| S1 | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,08 |
| S2 | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2R | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2[o1] | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2R[o1] | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,02 |
| S1+ENTRY | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,02 |
| S1+ISLAND_ORDER | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,02 |
| S2+ENTRY | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2+ISLAND_ORDER | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2R+ENTRY | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2R+ISLAND_ORDER | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2[o1]+ENTRY | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2[o1]+ISLAND_ORDER | REJECTED |  | 2,548 |  | 38,9 |  | 10 | 0 | 0,113 | 0,507 | 0,02 |
| S2R[o1]+ENTRY | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,02 |
| S2R[o1]+ISLAND_ORDER | REJECTED |  | 2,480 |  | 31,9 |  | 9 | 0 | 0,113 | 0,507 | 0,02 |

### snakes_115

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 45,760 |  | 471,0 |  | 112 | 14 | 1,809 | 2,810 | 5,17 |
| S1 | COMPLIANT | igen | 45,760 | +0,0 % | 471,0 | +0,0 % | 112 | 14 | 1,809 | 2,810 | 1,00 |
| S2 | COMPLIANT |  | 47,453 | +3,7 % | 588,3 | +24,9 % | 118 | 20 | 2,439 | 3,157 | 1,63 |
| S2R | COMPLIANT |  | 47,123 | +3,0 % | 553,2 | +17,4 % | 115 | 20 | 2,439 | 3,151 | 1,20 |
| S2[o1] | COMPLIANT |  | 47,924 | +4,7 % | 607,8 | +29,1 % | 118 | 23 | 2,754 | 2,810 | 1,12 |
| S2R[o1] | COMPLIANT |  | 46,919 | +2,5 % | 567,5 | +20,5 % | 115 | 17 | 2,124 | 3,292 | 0,16 |

### snakes_122

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 47,771 |  | 524,8 |  | 122 | 24 | 2,859 | 2,017 | 6,93 |
| S1 | COMPLIANT | igen | 47,771 | +0,0 % | 524,8 | +0,0 % | 122 | 24 | 2,859 | 2,017 | 1,21 |
| S2 | COMPLIANT |  | 50,845 | +6,4 % | 739,6 | +40,9 % | 133 | 35 | 4,014 | 3,265 | 2,57 |
| S2R | COMPLIANT |  | 50,533 | +5,8 % | 719,7 | +37,1 % | 129 | 34 | 3,909 | 3,670 | 1,81 |
| S2[o1] | COMPLIANT |  | 51,191 | +7,2 % | 768,6 | +46,4 % | 133 | 36 | 4,119 | 2,910 | 2,21 |
| S2R[o1] | COMPLIANT |  | 50,175 | +5,0 % | 702,2 | +33,8 % | 129 | 32 | 3,699 | 3,703 | 0,73 |
| S2[o2] | COMPLIANT |  | 51,545 | +7,9 % | 785,8 | +49,7 % | 133 | 38 | 4,329 | 2,403 | 0,83 |
| S2R[o2] | COMPLIANT |  | 49,847 | +4,3 % | 675,3 | +28,7 % | 129 | 31 | 3,594 | 3,978 | 0,22 |

### snakes_300

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 23,688 |  | 805,3 |  | 62 | 12 | 1,486 | 0,685 | 3,72 |
| S1 | COMPLIANT | igen | 23,688 | +0,0 % | 805,3 | +0,0 % | 62 | 12 | 1,486 | 0,685 | 0,83 |
| S2 | COMPLIANT |  | 29,316 | +23,8 % | 1 355,5 | +68,3 % | 71 | 21 | 2,431 | 3,346 | 1,23 |
| S2R | COMPLIANT |  | 28,979 | +22,3 % | 1 318,8 | +63,8 % | 68 | 21 | 2,431 | 4,070 | 1,69 |
| S2[o1] | COMPLIANT |  | 30,808 | +30,1 % | 1 534,1 | +90,5 % | 71 | 21 | 2,431 | 3,373 | 1,01 |
| S2R[o1] | COMPLIANT |  | 30,231 | +27,6 % | 1 469,1 | +82,4 % | 68 | 21 | 2,431 | 4,345 | 0,61 |
| S2[o2] | COMPLIANT |  | 32,580 | +37,5 % | 1 709,7 | +112,3 % | 71 | 24 | 2,746 | 3,033 | 0,52 |
| S2R[o2] | COMPLIANT |  | 28,521 | +20,4 % | 1 302,5 | +61,7 % | 68 | 18 | 2,116 | 4,197 | 0,26 |
| S2X | NOT_PROVEN |  | 58,934 | +148,8 % | 1 573,2 | +95,3 % | 71 | 24 | 30,086 | 8,382 | 19,99 |

### snakes_480

| Stratégia | Státusz | Front | T [s] | ΔT | E=0 út [mm] | ΔE=0 | Megszak. | Szigetváltás | Asztalidő [s] | Illesztési várakozás max [s] | Számítás [s] |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S0 | COMPLIANT | igen | 45,761 |  | 1 109,2 |  | 97 | 12 | 1,486 | 1,113 | 3,50 |
| S1 | COMPLIANT | igen | 45,761 | +0,0 % | 1 109,2 | +0,0 % | 97 | 12 | 1,486 | 1,113 | 0,94 |
| S2 | COMPLIANT |  | 52,651 | +15,1 % | 1 810,2 | +63,2 % | 106 | 21 | 2,431 | 4,720 | 1,72 |
| S2R | COMPLIANT |  | 51,884 | +13,4 % | 1 721,9 | +55,2 % | 103 | 21 | 2,431 | 5,957 | 2,13 |
| S2[o1] | COMPLIANT |  | 54,492 | +19,1 % | 2 030,5 | +83,1 % | 106 | 21 | 2,431 | 5,057 | 1,37 |
| S2R[o1] | COMPLIANT |  | 53,862 | +17,7 % | 1 958,9 | +76,6 % | 103 | 21 | 2,431 | 6,120 | 0,68 |
| S2[o2] | COMPLIANT |  | 56,816 | +24,2 % | 2 272,2 | +104,8 % | 106 | 24 | 2,746 | 4,503 | 0,58 |
| S2R[o2] | COMPLIANT |  | 51,957 | +13,5 % | 1 768,6 | +59,4 % | 103 | 18 | 2,116 | 5,921 | 0,16 |
