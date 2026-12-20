# PERF-02 – Talpfelület kiválasztása, szálképzés és adaptív keresés

**Állapot: LEZÁRVA (2026-12-18, tulajdonosi jóváhagyás; teljes regresszió 1883/0 kihagyás; 12. fejezet).** A gyártási státusz változatlanul NOT_QUALIFIED. Az alábbi bekezdés a lezárás előtti állapotot írja le.

**Korábbi állapot: KÉSZ (célzott ellenőrzéssel).** Elkészült a kód és a §2–§5 bizonyítéka. Lefutott:

- a kilenc referenciaablak és a GUI-esetek előtte/utána mérése, 3 ismétléssel;
- a döntések egyezésének ellenőrzése;
- a válaszkészség- és megszakításmérés;
- a célzott tesztek (pipeline-részhalmaz és a teljes GUI-csomag, 8.2).

Nyitott pontok (11. fejezet):

- a GUI-fagyások megszűnése nem bizonyított;
- a megszakítás lassú (13,1 s);
- teljes regresszió a PERF-02 kódon nem futott;
- Raspberry Pi-n nincs mérés.

Ami nincs mérve, az itt nem szerepel mért eredményként.

- Ág: `evolve-03`, HEAD `d145e486` (a STRAND-03 és a PERF-02 nincs commitolva).
- Gép: Intel Mac (i5-6267U, 4 szál, 8 GB), macOS 12.7.6, Python 3.9.6.
- **Raspberry Pi 4-en semmi nincs mérve.** A Pi-re vonatkozó állítások csak becslések; mérés nélkül nem tekinthetők eredménynek.
- Gyártási státusz változatlan: `PREVIEW_ONLY`, `NOT_QUALIFIED`, `EXPORT_REFUSED`. A gépprofil (config-v1.2) és a fizikai korlátok nem változtak.
- A lezárás előtt nem készült commit, tag vagy push (a lezárás helyi checkpointja: 12.5). Gépi nyomtatás nem indult. Az élő tudástárba (`geometry_knowledge`, `learning_db`) a PERF-02 nem írt.

---

## 1. Indulás és jóváhagyások (§1)

- **Fejlesztési szabályok.** `AGENTS.md` nincs a repóban; a fejlesztési szabályokat a `DEVELOPMENT.md` tartalmazza. Ezt követtem: child-protokoll wrapper, tesztregiszter, `run_tests.py`.
- **A 3 STRAND-03 modul azonossága** egyezett a `headless_results/strand_03/trial_20261217/summary.json` hash-eivel.
- **Regiszter.**
  - A STRAND-03 #63–65 bejegyzéseit a feladat szövege alapján `APPROVED`-ra állítottam, indoklással. Előtte fc93b3c0, utána 446ebeed; csak a `reviewed` mezők változtak.
  - Az új PERF-02 bejegyzések (#66–68) **PENDING** állapotúak; a regiszter jelenleg dcc2ac64.
- **Teljes regresszió a STRAND-03 állapoton.**
  - Futás: 2026-12-17 18:58–19:34 UTC, a változatlan STRAND-03 forrás pillanatképén (333 forrásfájl hash-e a `snapshot_sources.sha256`-ban, a futás után is változatlan), a jóváhagyott regiszterrel.
  - Eredmény: mind a 6 suite `COMPLETED`, exit 0.
    - pipeline: 1013 egyedi (170 felső szint + 891 gyermek)
    - machine: 345
    - learning: 133
    - render: 6
    - gui: 222
    - harness: 124
    - összesen: **1843 egyedi teszt, 0 kihagyás**.
  - Hiba ezen az állapoton nem volt.
  - Bizonyíték: `headless_results/perf_02/regression_strand03/`.
  - **Ez a STRAND-03 előregressziója, nem a PERF-02-vel módosított változat eredménye.**

## 2. PERF-01 alapállapot (§2)

### 2.1 A kilenc referenciaablak, változatlan motor (eredeti elhelyezés)

Három ismétlés, mindegyik külön gyermekfolyamatban.

| beállítás | medián | tartomány | csúcsmemória | S2X-es esetek (three_towers, snakes_300) |
|---|---|---|---|---|
| eredeti (esetenkénti S2X) | **127,4 s** | 114,8–143,5 s | 219 MB | 51,2 s |
| S2X+TILT ki | 104,1 s | 86,1–116,0 s | 87 MB | 25,1 s |

- **Referencia:** PERF-01 Intel Mac 132,039 s, ebből a két S2X-es eset 26,806 s.
- **Gépellenőrzés-cache találati arány:** 82,3 %, ugyanaz, mint a referenciában.
- **Megjegyzés a „előtte” mérés zajára.**
  - A 2. ismétlés „original” futása átfedett a képrendereléssel: 146,2 s (`bench_overlap_notes.txt`).
  - A „előtte” tartomány a többi futásban is széles; ugyanazon kódnál a min/max eltérés eléri a ±13 %-ot.
  - Ezért az előtte/utána időkülönbséget **nem** tulajdonítom egyértelműen a kódnak. Megbízható összehasonlítás csak ugyanazon kódon belül, beállítások között van (2.3 és 7. fejezet).

### 2.2 A három GUI-export újraelőállítása

**Visszanyert paraméterek.** A `result.json` sequence id-jából, `rls.sequence_id_for` alapján:

- `S2_VARIABLE_TILT`, `s2_preset='model'`, irány 1, dőlés 0°, max. dőlés 30°
- lépés 0,2 mm, `max_layers` 4, `ExtrusionParams(0.4, 0.2)`, korrekciók `AUTOMATIC`
- robust geometria, skála 1,0
- 1–3. réteg, előzménynek a 0. réteg
- `evaluate_deviated=true`

Mindhárom export sequence id-ja pontosan egyezik.

**Modellazonosság.** Az exportált `mesh_representation_sha256` alapján ellenőriztem; STL-t nem írtam felül.

| export | modell | mesh sha (robust után) | GUI-idő (összes / szálmodell) |
|---|---|---|---|
| 20261217-185739-644649 | snakes | d1689dcc… | 7,289 / 0,670 s; 4/5 megfelelő, S2X nem igazolt |
| 20261217-190146-565909 | flower-vase | 93493a44… | 25,860 / 3,023 s; első hiba L1:A |
| 20261217-192815-176624 | SpiralEarring (130 114 lap, 17×17×30 mm, 802,88 mm³) | d47fa135… | 656,192 / 655,535 s; első hiba L2:A |

A mért síknormálisokat a mérőszkript elmenti (`planes` mező a `bench/gui_*/raw.jsonl`-ben). A dőlés mindhárom modellnél 0°, a normális (0, 0, 1).

### 2.3 Profil: hová megy az idő a Spiralon (régi kód)

cProfile-lal mérve a szálmodell felépítése 864,7 s (`profile/spiral_strand_model_before.*`).

- A `perimeter_offset._winding` **102 434 hívással kb. 800 s**-ot visz el, szinte mind `Fraction`-aritmetikában: 41 millió `Fraction`-művelet, ebből 290 s `math.gcd`.
- **Az ok:** a 0. rétegen 34 760 él és 17 158 önmetszés van; 17 158 csúcs 4-es, 444 csúcs 2-es fokszámú.
  - Emiatt a `boundary()` láncolása nem tudja újrahasznosítani a láncokat, és a besorolás élenként fut, minden élre egzakt körülfordulási számmal.

## 3. Talpfelület és kezdeti elhelyezés (§3)

### 3.1 Betöltési lánc (feltárás)

A lánc lépései:

1. STL
2. `mesh_io.load_stl`: duplikátumszűrés, majd `normalize_mesh_to_bed`, ami **csak Z-eltolás**
3. `gi.prepare` (robust)
4. `rps.prepare_mesh`: kanonikus forma, rendezett csúcsok
5. GUI `set_mesh` (skála)
6. rétegsorozat

Megállapítások:

- **Forgatás sehol nincs.** A `build_orientation.find_orientation` (SLICE-TRIAL-01) létezik, de a GUI, a batch és az adaptív mód sem hívja.
- A gép világkoordinátáiban a +Z lefelé mutat. A szeletelő modellkerete Z = 0-n az asztallal, felfelé növekvő Z-vel dolgozik.
- A `SpiralEarring.stl` **csúcsával lefelé** van megrajzolva: a metszet z = 0,1-nél 0,063 mm², a tetején egy 22,82 mm²-es, felfelé néző gyűrű van.

### 3.2 Új modul: `core/slicing/base_placement.py` (BASE_PLACEMENT_V1)

**Módok.**

- `ORIGINAL`: a betöltött póz.
- `AUTO`: automatikus talp.
- `MANUAL`: kézi lefelé-irány vagy lap; **a kézi mindig nyer**.
- Az `AUTO` csak akkor alapértelmezett, ha be van kapcsolva az adaptív mód (`--adaptive-strand-scheduling`). Nincs SUPPORTFREE-folyamat a repóban, ezt nyitott kérdésként rögzítem.
- **Hagyományos futásnál nincs változás:** a régi elhelyezés marad.

**Jelöltek.** Mind merev forgatás; a talp a szabályosan összefüggő geometriából adódik, nem a háromszögelés sűrűségéből.

- az eredeti póz;
- a szemközti vég (`OPPOSITE_END`);
- összefüggő, közel egysíkú lapcsoportok (`PLANAR_PATCH`): régiónövesztés közös éleken, a magtól mért normáliseltérés ≤ 1,0°, síktól mért eltérés ≤ 0,05 mm, legalább 1 mm²;
- a `build_orientation` sík- és tengelyirányai;
- a kézi irány.

**Kizárt pózok.** Kizárom azokat a pózokat, amelyek az asztalba hatolnának vagy kilógnának a munkatérből (400×400×280).

**Mért jellemzők.**

- érintkezési terület a lyukak nélkül;
- támaszpoligon;
- tömegközéppont-vetület margója;
- támaszigény-felső becslés.

A stabilitás `ESTIMATE_SOLID_HOMOGENEOUS` jelölésű (tömör, homogén feltevés); zárt héj híján `ESTIMATE_SURFACE_SHELL`. A gyűrűs talpat a lyukak levonásával kezeli.

**Kétlépcsős értékelés.**

1. **Olcsó előszűrés** minden jelöltre.
2. **Korai szálellenőrzés** csak a legjobb 3 alkalmas pózra, az eredetire és a kézire: az első 4 réteg S0-sorozata, szálmodell és alátámasztás-gráf. **Pózonként nincs teljes szeletelés.**

**Rangsor (SUPPORTFREE-sorrend).**

1. az igazoltan építhető első rétegek előrébb kerülnek;
2. kevesebb támasz;
3. hasznos érintkezés (egyenlőségi sávval);
4. alacsonyabb magasság;
5. kisebb forgatás.

Kiegészítő szabályok:

- Az idő önmagában nem zár ki pózt.
- Egy nagy oldallap egymagában nem talp.
- Ha különböző érintkezésű jelöltek holtversenyben vannak, az állapot `AMBIGUOUS`: az alternatívák listázva, választható.
- Azonos érintkezésnél az eredeti póz nyer, mert a rendezési kulcs a forgatás, majd az azonosító.

**Állapotok:** `ORIGINAL_KEPT`, `SELECTED`, `AMBIGUOUS`, `NO_ELIGIBLE_BASE`, `MANUAL_ACCEPTED`, `MANUAL_WITH_WARNINGS`. Munkatéren kívüli kézi pózra `MANUAL_OUT_OF_BUILD_VOLUME` hiba jön. A többi indok és a `FIRST_LAYERS_NOT_PROVEN` figyelmeztetésként jelenik meg.

**Egyszeri alkalmazás.**

- A `Placement.apply()` a kanonikus hálót transzformálja, a forrás-hash-t ellenőrzi.
  - Másodszori alkalmazásra `ALREADY_PLACED` hiba jön, idegen hálóra `SOURCE_MISMATCH`.
  - Az identitás ugyanazt az objektumot adja vissza.
- A GUI-előnézet, a szeletelő és a `batch_slice.py` ugyanazt a mátrixot pontosan egyszer alkalmazza.
- Mentett adatok: eredet, mátrix, érintkezés, elutasítások és indok (`placement.json` a batch-ben, `placement` mező az adaptív eredményben).
- Újraorientáláskor a GUI eldobja a metszet-, támasz- és pályaadatokat (`model_changed`). Egy eltűnt modellhez tartozó talpat nem alkalmaz.

## 4. SpiralEarring A/B/C (§4)

Az A/B/C pózon kívül minden beállítás azonos.

| | A – eredeti (csúcsán) | B – kézi talp (+Z lefelé) | C – automatikus |
|---|---|---|---|
| választás | – | `MANUAL_ACCEPTED` (B13) | `SELECTED` (B01, `OPPOSITE_END`): „first layers proven buildable; least support (1461,4 mm³ felső becslés), usable contact 22,82 mm²” |
| méret (mm) | 17,031 × 17,003 × 29,999 | ugyanaz | ugyanaz |
| térfogat-eltérés | – | 1e-12 mm³ | 1e-12 mm³ |
| z_min | 0 | 0 | 0 |
| 0. réteg metszete | 0,063 mm² | 23,598 mm² (gyűrű, 2 kontúr) | 23,598 mm² |
| 0. réteg perem-középvonala | **0** | 2 | 2 |
| első réteg szállal | **2.** | 0. | 0. |
| az 1–3. réteg ablaka | L1: 0 szál; L2:A `FLOATING_LOOP`; L3:A elfogadva (BRIDGED) | 9/9/9 elem, mind elfogadva | ugyanaz, mint B |

- **B és C ugyanazt a talpat adja** (azonos érintkezés és rétegek). A különböző jelöltazonosító oka, hogy a kézi irányt külön jelöltként veszem fel.
- Mivel B működik és C is, **a választást nem kellett javítani.**
- Az A póz hibája valódi, nem programhiba (lásd 5.1).
- Képek ugyanabból a nézetből, az asztalsíkkal együtt:
  - `headless_results/perf_02/images/spiral_abc_preview.png`
  - 0–3. réteg metszet + perem-középvonal: `images/spiral_abc_layers.png`
  - táblázat: `images/abc.json`

## 5. Alátámasztás és szálak (§5)

A küszöbök változatlanok:

- min. átfedés 0,50, preferált 0,75
- konzol 0,5 mm, híd 5 mm
- kontakttűrés 0,05 mm, mintavétel 0,1 mm

Nincs automatikus vagy virtuális támasz, és nincs lazított küszöb. Rétegenkénti adatok (metszet, eltolt kontúr, sziget, szál, elemenkénti verdikt, ok, legkisebb arány, alátámasztott hányad, egész maradó hurok oka): `headless_results/perf_02/layers/<futás>/layers.{json,csv}`.

### 5.1 SpiralEarring, eredeti póz

| réteg | metszet | perem-középvonal (0,2 mm befelé) | sziget (elveszett) | szál | verdikt |
|---|---|---|---|---|---|
| 0 (előzmény) | 0,063 mm² | 0 | 1 (1) | 0 | – |
| 1 | 0,253 mm² | 0 | 1 (1) | 0 | – |
| 2 | 0,541 mm² | 1 (0,005 mm²) | 1 | 1 | L2:A `FLOATING_LOOP`, arány 0, alátámasztott 0 |
| 3 | 0,942 mm² | 1 | 1 | 1 | L3:A elfogadva (BRIDGED, 0,4 alátámasztott) |

- **Ok: vékonyfal- és csúcsveszteség.** A 0. és 1. rétegen van metszet, de a fél szálszélességgel (0,2 mm) befelé tolt kontúr üres, így nincs középvonal és nincs szál. A szigetet a modell felismeri, de elveszettnek jelöli.
- Ezért L2:A alatt nincs lerakott anyag, és a lebegés valódi.
- A „0-tól indítva” és az „előzménnyel (0. réteg)” futás ugyanazon a fizikai rétegen geometriában és verdiktben is **azonos**, tehát indexelési hiba nincs.
- A korábbi „2 × `LOOP_TOO_SHORT`” a felosztásra vonatkozik: a hurok túl rövid a 4 mm-es minimális szegmenshez, ezért egészben marad. Ez nem ok a kiesésre.
- Az asztali érintkezés csúcspont, nem felület.

### 5.2 Flower vase, eredeti póz

| réteg | metszet | egyenértékű sugár | sugárlépés | L·:A (külső perem) |
|---|---|---|---|---|
| 0 (előzmény) | 2944,8 mm² | 30,616 mm | – | – |
| 1 | 3028,1 mm² | 31,046 mm | **0,43 mm** | `FLOATING_LOOP`, min. arány 0 |
| 2 | 3080,9 mm² | 31,316 mm | 0,27 mm | `FLOATING_LOOP`, min. arány 0,326 < 0,50 |
| 3 | 3119,7 mm² | 31,513 mm | 0,20 mm | elfogadva (SUPPORTED_MIN, 0,508) |

- **Ok: valódi túlnyúlás a váza talpánál.** Az L1-en a külső fal 0,43 mm-rel lép kifelé, ami több, mint a 0,4 mm-es szálszélesség, így nincs átfedés. Az L2-n az átfedés 0,33, ami a 0,50-es küszöb alatt van.
- A többi elem (30 + 31 szál) elfogadott.
- **A váza talpa önmagában** (a 0. rétegtől indítva): 152/152 elem `ON_BED`, elfogadva.
- Az automatikus talpválasztás a vázánál és a snakesnél az eredeti pózt tartja meg.

### 5.3 Snakes, egyszigetes ellenőrzés

- A 20261217-185739 exportban az S1, S2 és S2R lépéssora és mutatói azonosak (csak a `compute_s` tér el), és mindhárom szigetváltása 0.
- Az S2/S2R Pareto-tagsága tehát **nem bizonyítja** a váltakozó sorrend előnyét.
- Új diagnosztika: `AdaptiveResult.equivalent_orders()`. Jelöli az előző stratégiával azonos sorrendű stratégiákat (`same_order_as`, `zero_switch`, `pareto`); bekerül a `result.json`-ba, de a digestbe nem.

## 6. Teljesítmény és GUI (§6)

### 6.1 A legdrágább ismétlődő művelet: `_winding` lebegőpontos szűrővel

A `perimeter_offset._winding` most vektorizált.

1. Ugyanazzal a jelöltszűrővel lebegőpontosan számolja a sugár–él metszéseket.
2. Hibakorlátot használ: S = max|koordináta| + 1, különbségtűrés S·2⁻⁴⁹, determinánstűrés S²·2⁻⁴⁴.
3. Ahol az előjel nem dönthető el, ott élenként az egzakt `Fraction`-ágra vált (`_edge_exact`).

Az eredeti algoritmus `_winding_exact` néven referenciaként megmaradt, a `FLOAT_FILTER` kapcsolóval vissza is lehet rá állni.

**Ellenőrzés a Spiral 0–3. rétegén** (`profile/spiral_winding_exact_vs_filtered.txt`): a kimenet **mind a 4 rétegen azonos** az egzakttal.

| réteg | `_winding`-hívás | egzakt élre visszaesés | eltolás, szűrt | eltolás, egzakt |
|---|---|---|---|---|
| 0 | 34 317 | 15 | 42,2 s | 321,9 s |
| 1 | 24 327 | 0 | 22,2 s | 136,0 s |
| 2 | 23 533 | 8 | 16,8 s | 106,4 s |
| 3 | 20 257 | 7 | 13,4 s | 79,7 s |

**Hatás a Spiral ablakára.** A szálmodell az egyszeri diagnosztikai futásban **71,0 s**, szemben a GUI-export 655,5 s-ával (ugyanaz a csúcsán álló póz, ugyanaz az ablak).

**Ismételt GUI-mérés** (3 ismétlés, külön gyermekfolyamatok, egymás után, párhuzamos CPU-munka nélkül). Medián, zárójelben min–max, másodpercben; a „szálmodell” a medián `strand_model` idő. Forrás: `bench/gui_before`, `bench/gui_before_s2x_off`, `bench/gui_after`, `comparison.csv` (`gui:` sorok).

| eset | előtte, eredeti | utána, eredeti | utána, feltételes+cache | előtte, S2X ki | utána, S2X ki |
|---|---|---|---|---|---|
| Spiral csúcsán | **553,3** (549,2–583,4); szálmodell 552,8 | **80,1** (71,6–109,9); szálmodell 79,5 | 78,9 (78,8–80,9) | nincs mérve | 86,4 (75,0–89,4) |
| Spiral talpán (`spiral_base`) | 8,5 (8,2–8,8) | 8,6 (8,0–15,7) | 7,9 (7,1–8,5) | 4,0 (4,0–4,4) | 4,3 (3,7–4,4) |
| snakes | 6,8 (6,1–7,0) | 6,1 (6,0–6,7) | 5,4 (5,0–5,4) | 3,2 (3,1–3,5) | 3,7 (3,0–6,3) |
| flower-vase | 5,9 (5,3–5,9) | 5,7 (5,5–6,1) | 5,9 (5,4–6,0) | 4,8 (4,8–5,6) | 5,1 (4,6–6,5) |
| **összesen (4 eset)** | **573,3** (570,4–604,9) | **101,5** (91,3–137,1), −82,3 % | 98,7 (96,4–100,2), −82,8 % | – | – |

- **Döntések:** minden eset és beállítás eredmény-digestje egyezik a referenciával. Az „eredeti” és a „feltételes+cache” beállítást az előtte/eredeti méréshez, az „S2X ki” beállítást az előtte/S2X ki méréshez vetettem össze. A Spiral csúcsán „S2X ki” beállításhoz nincs előtte-mérés: az ~9 perc lett volna ismétlésenként, ezért kihagytam.
- **A nyereség szinte teljesen a Spiral csúcsán jelentkezik**, mert ott a `_winding` dominál (553 → 80 s, ~6,9×).
- **A kis eseteken nincs mérhető különbség.** A snakes, a vase és a talpán álló Spiral eltérése −11 % és +16 % közé esik. A tartományok átfedik egymást, a kiugrók (pl. 15,7 s, 6,3 s) egyedi ismétlések.
- **Memória:** a csúcs-RSS mindkét változatban ~416–419 MB.

**Mi változott az időben a pózváltás miatt, és mi az algoritmus miatt:**

- Talpra állítva (B/C) a szálmodell **1,4 s** és az előkészítés 2,7 s, mert ott nincs több ezer önmetszés a vékony csúcson. Ez a pózváltás hatása.
- A csúcsán álló pózon mért 655 s → 71 s az algoritmus hatása.
- A két hatást külön mérem: a Spiral csúcsán és a talpán álló pózát is futtatom előtte- és utána-kóddal (`spiral_base` eset: a talpra állított póz STL-ként, `inputs/SpiralEarring_on_base.stl`).

**Topológia, lyukak és térfogat:** a szűrő azonos eltolt gyűrűket ad, ezért a szálak és a lefedés is azonos. Ezt a kilenc referenciaablak döntésazonossága is mutatja (7.2).

### 6.2 Fagyások a `slicer_runtime_0148.log`-ban

45 fagyás, ebből a leghosszabb 34,8 s.

| fázis | fagyás | összesen | leghosszabb | helye |
|---|---|---|---|---|
| modellbetöltés (robust geometria-normalizálás, a Spiral betöltése) | 25 | 218,8 s | **34,8 s** | `geometry_normalization.topology_summary`, `_edge_faces` |
| adaptív fázis (Spiral) | 19 | 127,4 s | 10,0 s | `perimeter_offset._winding` |
| adaptív fázis (vase) | 1 | 2,6 s | 2,6 s | `strand_segments.check_partition` |

- **A leghosszabb fagyás nem az adaptív fázisban volt**, hanem a betöltéskor. Ezt a PERF-02 nem javítja (nyitott kérdés).
- Az adaptív fázis fagyásainak forrása a `_winding`, ezt a 6.1 szerinti gyorsítás célozza.

**Megszakíthatóság.**

- A szálmodell rétegenként `interrupt.check()`-et hív (`strand_graph.build`).
- A GUI `AdaptiveJob`-ja `interrupt.checked_by` alatt fut, így a Mégse már a szálmodell közben is hat.
- Új modell vagy kikapcsolás eldobja a futást és a talpkeresést; elavult eredmény nem jelenik meg (`test_main_window_adaptive_strand`, `test_main_window_placement`).

**Válaszkészség és megszakítás, mérve** (`scripts/perf_02_gui_latency.py`, `gui_latency/*.json`, `commands.sh` 6. pont).

**Módszer.** A GUI `AdaptiveJob.run` munkaszálon fut. Közben a főszál 10 ms-os lépéseket tesz, és minden lépésnél méri, mennyit késik (várakozás az interpreterre, GIL). Egy-egy futás készült, nincs ismétlés.

| futás | idő | lépés | késés > 0,1 s | > 0,5 s | > 2 s | leghosszabb | megszakítás |
|---|---|---|---|---|---|---|---|
| előtte, Spiral csúcsán | 300 s-nál leállítva (nem ért véget) | 19 594 | 11 | 0 | 0 | 0,265 s | – |
| utána, Spiral csúcsán | 97,0 s (adaptív 96,2 s) | 6 995 | 13 | 0 | 0 | 0,258 s | – |
| utána, Spiral, Mégse 20 s után | 33,1 s | 2 447 | 1 | 0 | 0 | 0,146 s | **13,1 s** |
| előtte, vase | 9,4 s | 743 | 0 | 0 | 0 | 0,056 s | – |
| utána, vase | 9,0 s | 683 | 0 | 0 | 0 | 0,064 s | – |

- **A 0148-as napló fagyásait ez a mérés nem reprodukálja.** Sem az előtte-, sem az utána-kódnál nincs 2 s-nál hosszabb várakozás. A leghosszabb késés mindkettőnél ~0,26 s. Ebből tehát **nem állítható**, hogy a PERF-02 megszüntette a GUI-fagyásokat. Annyi állítható, hogy az adaptív fázis a Spiralon ~6,9×-esen rövidebb, így a fagyásra hajlamos szakasz is ennyivel rövidebb.
- **A naplóbeli fagyások oka nincs bizonyítva.** Feltevés, nem bizonyított: a valódi GUI-ban a főszálnak hosszabb, Qt-oldali munkája is van (rajzolás, eseményfeldolgozás), és ez a mérési elrendezés ezt nem tartalmazza. A tisztázáshoz a valódi GUI-ban, a `freeze_watch`-csal kell előtte/utána mérni.
- **A megszakítás lassú: 13,1 s** telt el a Mégse kérésétől a leállásig. A szálmodell csak rétegenként ellenőriz (`interrupt.check()` a `strand_graph.build`-ban), a Spiral csúcsán pedig egy réteg eltolása 13–42 s. A finomabb megszakításhoz a `perimeter_offset` belső ciklusában is ellenőrizni kellene; ezt a PERF-02 nem csinálta meg (11. fejezet). A futás nem hagyott hibát és nem jelentett eredményt (`cancelled: true`, `error: null`).

## 7. Keresés és cache (§7)

### 7.1 Kapcsolók

- **Az adaptív mód opt-in.** Hagyományos módban nincs változás.
- **Közös paraméter a GUI-ban és a `batch_slice.py`-ban:**
  - S2X és TILT külön kapcsolható: `--adaptive-s2x on|off`, `--adaptive-tilt on|off`; a GUI-ban „S2X (kutatás)”, „TILT (kutatás)”.
  - Kikapcsolt állapotban a csak kutatáshoz kellő radiális előkészítés kimarad (`research_switches()`: `radial_preparation: SKIPPED`), és a naplóba bekerül.
- **Keresési mód:** `--adaptive-search reference|pruned`; a GUI-ban „Teljes” / „Feltételes”. **Alapértelmezés: teljes (referencia).**
- **Terv-cache:** `--adaptive-plan-cache N`, alapértelmezés 0 (ki).
- Alapállásban a paraméterek JSON-ja és hash-e azonos a STRAND-03-éval.

### 7.2 Feltételes keresés: bizonyított OUTSIDE-kihagyás (`OUTSIDE_LOWER_BOUND_V1`)

**Algoritmus.**

1. Mindig a DIRECT tervezése az első. REJECTED vagy UNRESOLVED esetén az OUTSIDE mindig tervezésre kerül.
2. Elfogadott DIRECT után az OUTSIDE csak akkor marad ki, ha egy konzervatív alsó korlát bizonyítja, hogy nem nyerhet.

**Miért alsó korlát a becslés.**

- A `joint_linear_time_s` minden |Δq|-ban monoton nemcsökkenő (trapéz: 1, min v/d, min a/d).
- A pótlólagos emelés csak hosszabbítja az emelést és a leszállást.
- Ezért az OUTSIDE-sablon kinematikus ideje a házirend szerinti emeléssel és 0 pótlólagos emeléssel alsó korlát.

**Kiválasztási szabály:** (státuszrang, idő, DIRECT előbb). Az OUTSIDE tehát csak elfogadott és szigorúan gyorsabb állapotban nyerhetne.

**Kihagyási feltétel:** korlát > DIRECT·(1 + 1e-9) + 1e-12; holtverseny vagy bizonytalanság esetén mindkettő tervezésre kerül.

**Naplózás:** a kihagyás külön, `SKIPPED_PROVEN_NOT_FASTER` státusszal jelenik meg, **nem elutasításként**. A `rejected_transition_candidates` nem számolja.

A referencia (teljes) mód megmaradt.

### 7.3 Terv-cache (futáson belüli, korlátos LRU)

- **A kulcs része:**
  - gépazonosító és profilnév, dinamika-hash, házirend-JSON, szerszámcsúcs-z, verzió;
  - végpontok bájtjai, orientációk;
  - réteg, sziget, elem;
  - a lerakott anyag láncolt sha256-ja (`MaterialCloud.digest`);
  - szélesség, középpont, sugár, útvonalak, burkoló tartalomhash.
- Találatkor és beíráskor privát mély másolat készül, így nincs megosztott, módosítható eredmény.
- Mérve: találatok, újraszámolások, kiszorítások, csúcsméret, kulcsidő.
- A régi cache-ek közül a gépellenőrzés-cache (`machine_hits`/`misses`) változatlan.
- Az élő tudástárat a cache nem írja.

### 7.4 Mérés: kilenc referenciaablak, utána-kód, 3 ismétlés

Ugyanaz a gép, eredeti elhelyezés.

| beállítás | medián | tartomány | vs. „original” | csúcsmemória | S2X-esetek medián |
|---|---|---|---|---|---|
| original (STRAND-03 beállítás) | 102,5 s | 101,8–104,0 | – | 219 MB | 41,1 s |
| s2x_off | 80,4 s | 80,0–86,6 | −21,6 % | 87 MB | 19,9 s |
| pruned (feltételes keresés) | **82,5 s** | 82,2–85,0 | **−19,5 %** | 219 MB | 35,9 s |
| cache (2048 tétel) | 103,1 s | 102,4–103,1 | +0,6 % | 223 MB | 41,1 s |
| both (pruned + cache) | 84,0 s | 83,5–92,0 | −18,1 % | 223 MB | 36,1 s |
| s2x_off_both | **62,5 s** | 62,5–76,3 | −39,0 % | 91 MB | 15,2 s |

**Útvonal-számlálók** (a 9 ablak összesen, 1. ismétlés):

| beállítás | DIRECT | OUTSIDE tervezve | OUTSIDE bizonyítottan kihagyva | korlát nem döntött | nyertes kerülő | feloldatlan átmenet |
|---|---|---|---|---|---|---|
| original | 1047 | 1047 | 0 | 0 | 0 | 33 |
| both | 975 | 33 | **942** | 0 | 0 | 33 |

- A korlát számítása összesen 0,20 s.
- A 33 nem kihagyott OUTSIDE pontosan a 33 feloldatlan DIRECT-hez tartozik; ezeknél az OUTSIDE kötelező.
- Kerülő egyetlen esetben sem nyert.
- A korábbi „1014 lassabb kerülő” állítást nem használtam bizonyítékként; itt a kihagyások szám szerint bizonyítottak.

**Cache:** 461 találat 4277 kérésből (10,8 %); csúcs 989 tétel, kb. 2,8 MB; kulcsidő 0,56 s; nincs kiszorítás. **Mérhető haszna nincs** (+0,6 %), ezért **kikapcsolva marad** (alapértelmezés 0).

**Döntésazonosság.** A `bench/*/decisions.json` digest-összevetése a megfelelő teljes keresésű referenciával (original → before/original, s2x_off* → before/s2x_off) mind a 9 eseten és mind a 6 beállításon **egyezik**. Az összevetés kiterjed:

- az elfogadásra;
- a lépésekre és a bizonyításokra;
- a választott útvonalakra (route, státusz, ok, idő, emelés);
- a célmutatókra, a térfogatra és a lefedésre;
- a Pareto-frontra és a kimenetre.

Csak az időmérés és a kihagyási diagnosztika tér el.

**Számok:** 74 terv / 56 megfelelő / 16 lebegés miatt elutasított / 2 nem igazolt (S2X) – **egyezik**.

- S2X+TILT ki: 72 terv / 56 / 16, a 2 S2X-terv nélkül.
- S1 = S0 bitre azonos mutatókkal 8 megfelelő ablakból 7-ben – **egyezik**. Az eltérő a branching: +1,4 % idő, +11,1 % E = 0 út, ahogy a STRAND-03-ban.
- A 2 S2X-eset kutatási marad.

**Becsült nyomtatási idő, építhetőség, támaszigény:**

- Az S2X ki/be beállítás csak a kutatási S2X-stratégiát veszi el. A megmaradó S0/S1/S2/S2R tervek nyomtatási ideje és építhetősége azonos (döntésazonosság).
- Támaszmodell nincs, ezért a támaszigény **nincs mérve**.

**Javaslat (tulajdonosi döntés):**

- A feltételes keresés −19,5 %-ot hoz azonos döntésekkel, ezért érdemes lehet alapértelmezetté tenni.
- Ezt nem kapcsoltam át, mert a paraméter-hash, és így a result digest is megváltozna a STRAND-03 bizonyítékhoz képest.
- A GUI-ban és a batch-ben választható.

## 8. Tesztek (§8)

### 8.1 Új és módosított tesztek

A forrásban:

- **`core/slicing/test_base_placement.py`** (17 teszt):
  - csúcsán álló kúp, fejjel lefelé betöltött pohár, gyűrűs talp, újraháromszögelt lapok;
  - nagy oldallap önmagában nem talp;
  - kézi lap nyer; érvénytelen kézi póz figyelmeztet vagy elutasít;
  - egyszeri alkalmazás, méret és térfogat megmarad;
  - valóban lebegő rész rögzített pózban elutasítva marad;
  - ismételt betöltés azonossága.
- **`core/slicing/test_perf_02.py`** (19 teszt):
  - **PruneTests** (7):
    - a korlát sosem nagyobb a tervezett kerülőnél;
    - kihagyás csak, ha nem nyerhet;
    - DIRECT hibás, OUTSIDE sikeres;
    - mindkettő hibás;
    - szoros holtverseny;
    - a kihagyás nem elutasítás;
    - a referencia-házirend a STRAND-03-é.
  - **CacheTests** (4):
    - privát másolat;
    - más anyag azonos végpontokkal nem találat;
    - azonos nevű, más dinamikájú profil;
    - kiszorítás.
  - **WindowEqualityTests** (1): pruned + cache = referencia.
  - **SwitchTests** (2).
  - **WindingFilterTests** (2): szűrt = egzakt; elfajult sugarak.
  - **EquivalentOrderTests** (3): egy sziget, két sziget, digesten kívül.
- **`core/ui/test_main_window_placement.py`** (4 teszt):
  - az adaptív mód talpra állít (GUI = headless mátrix és reprezentáció);
  - kézi talp és eredeti póz;
  - eltűnt modell talpa eldobva;
  - kapcsolók és keresési mód.
- **`core/ui/test_main_window_adaptive_strand.py`**: csak várakozás az aszinkron talpkeresésre; azonosító nem változott.

Wrapper: `tests/test_perf_02.py` (child-protokoll, 10 tükrözött osztály, 36 gyermek-ID).

Regiszter: #66 (pipeline wrapper), #67 (child 36 ID), #68 (gui 4 ID) – **PENDING**, tulajdonosi átnézésre.

### 8.2 Ténylegesen lefuttatott tesztek

**A fejlesztés közben, közvetlen `unittest`-tel:**

- `test_base_placement` 17/17 OK;
- `test_perf_02` Prune + Cache + Winding 13/13, Cache + Switch 6/6, WindowEquality 1/1 OK;
- `test_main_window_placement` 4/4 OK;
- `test_main_window_adaptive_strand` 4/4 OK (a címkerövidítés után).

**A helyi futtatóval, a végleges kódon** (`scripts/run_tests.py`; bizonyíték: `headless_results/perf_02/tests/`):

| futás | eredmény | tesztek | kihagyás |
|---|---|---|---|
| pipeline, `--select tests/test_perf_02.py tests/test_adaptive_strand_scheduling.py tests/test_perimeter_offset.py` | **SUBSET_COMPLETED**, exit 0 (231 s) | 3 wrapper, 96 egyedi child-teszt; a felfedezés egyezik a regiszterrel | 0 |
| GUI-csomag, teljes, 1. futás | **FAILED**, 225/226 | `test_main_window_actions…test_every_interactive_widget_has_one_entry`: a négy új vezérlő (`adaptive_placement`, `adaptive_s2x`, `adaptive_tilt`, `adaptive_search`) hiányzott az akcióleltárból | 0 |
| GUI-csomag, teljes, 2. futás (a leltár kiegészítése után) | **COMPLETED**, exit 0 (481 s) | 226/226 | 0 |

- A pipeline-futás tartalmazza az új `EquivalentOrderTests`-et (3), a `batch_slice.py` zászló-tesztet (automatikus talpválasztással) és a `perimeter_offset` (M10) tesztjeit a szűrt `_winding`-gal.
- A javítás csak a `gui_actions.py` leltárát érinti (9. fejezet). Utána a `test_main_window_actions` modult (12/12 OK) a sortördelés után közvetlen `unittest`-tel is lefuttattam.
- A STRAND-03 állapoton futott teljes regresszió (1843 egyedi teszt) **nem** a PERF-02 kódon futott. A PERF-02-re teljes pipeline-/machine-/learning-regresszió nem készült; a fenti futások célzottak (SUBSET_COMPLETED ≠ suite PASS).

### 8.3 Mérési táblák

- **Kilenc referenciaablak, eredeti elhelyezés:** 2.1 és 7.4; `comparison.csv`, `bench/trial_before`, `bench/trial_after`.
- **GUI-esetek, előtte/utána:** 6.1 táblázata; `bench/gui_before`, `bench/gui_before_s2x_off`, `bench/gui_after`.
- **Új orientációk (külön tábla), utána-kód, 3 ismétlés:**

  | póz | medián (min–max) | szálmodell |
  |---|---|---|
  | A – csúcsán (`gui_after` spiral) | 80,1 s (71,6–109,9) | 79,5 s |
  | B – kézi talp | 9,1 s (8,5–11,1) | 1,3 s |
  | C – automatikus talp | 9,9 s (9,8–10,6) | 1,5 s |

  - B és C eredmény-digestje azonos.
  - A B/C idő a talpkeresést is tartalmazza: C esetén az automatikus jelöltkeresést, B esetén a kézi irány ellenőrzését.
  - A `spiral_base` 8,6 s-a ugyanaz a póz, de előre forgatott STL-ből, talpkeresés nélkül. A digestje eltér a B/C-étől, mert a forgatott STL float32-re kerekített csúcsokat tartalmaz, ez pedig más szegmensazonosítókat és ~1e-8 nagyságú metrikaeltéréseket ad. Ellenőriztem: a stratégiák lépéssorrendje és állapota azonos, a front ugyanaz a két stratégia (S0, S1), csak a holtversenyük sorrendje fordul meg.

## 9. Módosított és új fájlok

A STRAND-03 állapothoz képest; a STRAND-03 maga sincs commitolva.

**Módosított:**

- `batch_slice.py`: talp- és kapcsoló-argumentumok, `placement.json`, sorok;
- `core/slicing/perimeter_offset.py`: szűrő, `_winding_exact`, statisztika;
- `core/slicing/strand_graph.py`: `interrupt.check()`;
- `core/slicing/strand_transitions.py`: pruning, cache, anyag-digest;
- `core/slicing/adaptive_strand_scheduling.py`: kapcsolók, keresési mód, `placement`, `equivalent_orders`;
- `core/ui/adaptive_strand_view.py`: talp, kapcsolók, keresés, megszakítás;
- `core/ui/reference_plane_preview.py`: egyszeri talp-alkalmazás;
- `core/ui/test_main_window_adaptive_strand.py`;
- `core/ui/gui_actions.py`: 4 új leltárbejegyzés (talp, S2X, TILT, keresés); a GUI-csomag leltártesztje ezt követelte meg (8.2);
- `scripts/test_id_registry.json`.

**Új:**

- `core/slicing/base_placement.py`;
- `core/slicing/test_base_placement.py`;
- `core/slicing/test_perf_02.py`;
- `core/ui/test_main_window_placement.py`;
- `tests/test_perf_02.py`;
- `scripts/perf_02_bench.py`, `perf_02_inputs.py`, `perf_02_layers.py`, `perf_02_images.py`, `perf_02_gui_latency.py`.

**Nem érintett:** `strand_segments.py`, a gépprofil és a STRAND-03 tesztjei.

## 10. Használat

**GUI** (Adaptív szál-ütemezés panel):

1. A bekapcsolás után a háttérben talpkeresés indul. A „Talp” lista tartalmazza:
   - az automatikus javaslatot;
   - az eredeti pózt;
   - a jelölteket („MANUAL:x,y,z”).
2. Alatta látható az állapot és az indok.
3. Futás közben a „Futtatás” tiltva van.
4. „S2X (kutatás)”, „TILT (kutatás)”; „Keresés”: Teljes / Feltételes.
5. A Mégse a szálmodell közben is hat.

**CLI:**

```
.venv/bin/python batch_slice.py MODEL.stl --adaptive-strand-scheduling \
    [--placement original|auto|manual --base-down 0,0,1 | --base-face N] \
    [--adaptive-s2x on|off] [--adaptive-tilt on|off] \
    [--adaptive-search reference|pruned] [--adaptive-plan-cache N]
```

Zászló nélkül minden a régi. A mérések parancsai: `headless_results/perf_02/commands.sh`.

## 11. Nyitott kérdések és korlátok

1. **Raspberry Pi 4: nincs mérve.** A memóriahatás a Macen: S2X+TILT ki 219 → 87–91 MB csúcs; a cache +4 MB. A CPU-időt Pi-n mérni kell.
2. **GUI-fagyások:**
   - A válaszkészség-mérés (6.2) a 0148-as napló fagyásait sem az előtte-, sem az utána-kódon nem reprodukálja. A fagyások megszűnése ezért **nem bizonyított**; ehhez a valódi GUI-ban, `freeze_watch`-csal kell előtte/utána mérni.
   - A megszakítás a Spiral csúcsán 13,1 s-ig tart, mert csak rétegenként van ellenőrzés. Javaslat: `interrupt.check()` a `perimeter_offset` eltolási ciklusában is. Ez nincs megcsinálva.
3. ~~A PERF-02 kódon csak célzott tesztek futottak.~~ Lezárva: a teljes regresszió lefutott (12.4).
4. A betöltéskori fagyások (25, max. 34,8 s) a robust geometria-normalizálásban vannak; a PERF-02 ezeket nem kezeli.
5. Az „előtte” időmérés zajos (±13 %). Az előtte/utána különbség az azonos kódú konfigurációk közötti különbségnél gyengébb bizonyíték.
6. A talpválasztás paraméterei **ASSUMED** állapotúak: normálistűrés 1,0°, síkosság 0,05 mm, minimális folt 1 mm², 40 folt, 4 korai réteg, 3 korai jelölt. A stabilitás becslés (homogén tömör test).
7. SUPPORTFREE-folyamat nincs a repóban; a sorrendet a `base_placement` valósítja meg. Támaszmodell sincs, ezért a támaszigény mérése nincs mérve.
8. ~~A feltételes keresés alapértelmezetté tétele tulajdonosi döntés.~~ Lezárva: 2026-12-18 óta a pruned az alapértelmezés (12.2).
9. ~~A #66–68 bejegyzések PENDING állapotúak.~~ Lezárva: APPROVED, a regiszter `e7632df4…` (12.1).

---

## 12. Lezárás (TASK-PERF-02_CLOSE, 2026-12-18)

A tulajdonos 2026-12-18-án jóváhagyta a PERF-02 döntéseit, a #66–68 regiszterbejegyzéseket és a folytatást. Ez a fejezet a lezárás lépéseit rögzíti. A korábbi fejezetek (1–11) a lezárás előtti állapotot írják le; ahol ez eltér, ez a fejezet az érvényes.

### 12.1 Szabályok és regiszter

- `AGENTS.md` nincs a repóban; a szabályok forrása továbbra is a `DEVELOPMENT.md`.
- A #66–68 bejegyzéseknek csak a `reviewed` mezője változott, ezzel az előtaggal:
  „APPROVED: owner approval 2026-12-18 (PERF-02 closeout, entries 66-68, original registry dcc2ac64); was: …”
  - Előtte: `dcc2ac64…` (egyezett a várttal).
  - Utána: `e7632df4151eae058e9430d16a1c7e4b4eadf990cd5560e864ced463b4dffa58` (egyezik a jóváhagyott értékkel).
  - A szerkezeti összevetés szerint más mező nem változott.

### 12.2 Alapértelmezések

| Beállítás | Lezárás előtt | Lezárás után |
|---|---|---|
| Keresés (motor, GUI, `batch_slice.py`) | `reference` | **`pruned`** (`OUTSIDE_LOWER_BOUND_V1`); a `reference` kifejezetten választható |
| `TransitionPolicy.outside_pruning` | `False` | **`True`** |
| Terv-cache | 0 (mérhető haszon nélkül) | **0** |
| Adaptív mód | külön kapcsoló | változatlan: külön kapcsoló, AUTO talp, kézi felülbírálás |
| S2X / TILT | kutatási kapcsolók | változatlan |

**Hash-különbségek.** A paraméter-hash és így a result digest a keresési móddal együtt változik, a döntések nem:

- A `reference` policy `to_json`-ja nem tartalmazza az `outside_pruning` mezőt. Ezért a hash-e **bájtra azonos a STRAND-03-éval** (`db61057e1135…`), így a régi bizonyíték kifejezetten reprodukálható.
- A `pruned` policy két mezővel bővül (`outside_pruning: true`, `outside_pruning_rule`), ezért más a params hash.
- CLI-példa (`001_three_towers`): default `c8c91e2f…`, reference `f7729317…`.

### 12.3 Ellenőrzések

**Kilenc referenciaablak, default ↔ explicit reference** (`scripts/perf_02_close_check.py`, `headless_results/perf_02/close/windows/`, `close/windows.log`):

- Mind a 9 ablak tartalomra azonos. Az összevetés kiterjed a döntésekre, az útvonalakra, a lefedésre, a térfogatra és a Pareto-frontra. Csak az időmérés és a kihagyási diagnosztika tér el.
- 74 terv / 56 COMPLIANT / 16 REJECTED / 2 NOT_PROVEN, mindkét beállításon – **egyezik**.
- S1 = S0 (célmutatók 9 jegyre) 7 esetben a 8 megfelelőből, mindkét beállításon. Az eltérő a branching; a floating nem megfelelő.

**GUI = CLI** (`scripts/perf_02_close_gui_cli.py`, `close/gui_cli/gui_cli.json`, `passed: true`):

- A GUI-kezelő alapállapota pruned keresés és AUTO talp, S2X és TILT bekapcsolva. A GUI és a CLI ugyanazt a transition policyt állítja elő.
- A GUI digestje egyezik a motoréval (`62b8f301…`).
- A CLI default és reference futása tartalomra azonos (időmérés, alternatívák és azonosítók nélkül).
- A reference futás paramétereiben nincs pruning-mező.
- A hagyományos (nem adaptív) kimenet változatlan: a `layers.csv` és a modellsor bájtra azonos a STRAND-03 kódéval, adaptív oszlop nincs.

**GUI-napló (molingov6, `logs/slicer_runtime_0150.log`), headless újrafuttatás** (`headless_results/perf_02/close/moling_identity/`; másolat a STRAND-04 mérőszkript `identity` parancsának kimenetéből):

- 3–8 és 5–13 ablak (reference): a params hash és a digest **bitre egyezik** a GUI-futással.
- 0. réteg (pruned, cache 0): a params hash egyezik (`d8f30e0d…`). A státuszok, a front és a becsült idők is egyeznek: 4/5 megfelelő, S2X NOT_PROVEN. A digest viszont eltér (`14a9ee9d…` ↔ `b5ef36ef…`).
  - A GUI-futás 2026-12-17 23:56 CET-kor készült, az `adaptive_strand_scheduling.py` és a `strand_transitions.py` utolsó lezárási módosítása (00:28 CET) előtt.
  - Az akkori köztes kódállapot nincs meg, ezért az eltérés oka **nincs bizonyítva**.
  - A jelenlegi kódon a digest két futás között stabil.

### 12.4 Teljes regresszió a végleges PERF-02 kódon

- **Futás:** 2026-12-17 23:44:19 – 2026-12-18 00:19:11 UTC. A végleges PERF-02 forrás pillanatképén futott, a jóváhagyott regiszterrel (`e7632df4…`). A 582 forrásfájl hash-e (`close/regression_snapshot_sources.sha256`) a futás után is változatlan.
- **Parancs:** `.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite render --suite gui --suite harness --suite-timeout 7200 --out headless_results/perf_02/close/regression`
- **Eredmény:** mind a 6 suite `COMPLETED`, exit 0, 0 hiba, 0 kihagyás.

| Suite | Egyedi teszt | STRAND-03 előregresszió | Különbség |
|---|---:|---:|---:|
| pipeline (171 felső szint + 927 gyermek) | 1049 | 1013 | +36 (PERF-02 wrapper és gyermekei) |
| machine | 345 | 345 | 0 |
| learning | 133 | 133 | 0 |
| render | 6 | 6 | 0 |
| gui | 226 | 222 | +4 (placement-ablak tesztjei) |
| harness | 124 | 124 | 0 |
| **összesen** | **1883** | **1843** | **+40** |

- **Regresszió a PERF-02 miatt:** nem volt, javítani nem kellett. A futás előtt két hibát javítottam: a `test_perf_02` referenciakeresését és a GUI-akciók leltárát (4 elem). Ezek az új alapértelmezésből, illetve az új kezelőkből adódtak (8.2).
- **Bizonyíték:** `headless_results/perf_02/close/regression/` (`run_manifest.json`, suite-onként discovery/execution) és `close/regression.console.log`.
- A STRAND-04 kódja nincs benne: a pillanatkép a STRAND-04 munka előtt készült.

### 12.5 Checkpoint

A projekt szokása szerint két helyi commit készült az `evolve-03` ágon (push nincs, meglévő tag nem mozdult):

1. **STRAND-03** állapot: a regiszter `446ebeed` (#63–65 APPROVED), a STRAND-03 forrás, tesztek, jelentés és bizonyíték. A PERF-02 erre épül, ezért ez külön előzetes commit.
2. **PERF-02** – csak a PERF-02 változásai:
   - a végleges PERF-02 forrás (= a regressziós pillanatkép);
   - a regiszter `e7632df4`;
   - a szkriptek;
   - ez a jelentés;
   - a `headless_results/perf_02/` (a `.chain.sh` segédfájl nélkül).
   - Helyi tag: `perf-02`.

Nem kerültek bele:

- a STRAND-04 munka;
- a felhasználó saját változásai: az indexben lévő `geometry_knowledge.sqlite`, a törölt `GUI-01.2.md` és `conversation-…txt`, a `gui_exports/` alatti saját GUI-exportok.

A commit-azonosítók a git naplóban és a lezárás összefoglalójában szerepelnek, mivel egy commit nem tartalmazhatja a saját hash-ét.

### 12.6 PERF-03-ra marad

- A GUI-fagyások valódi mérése a GUI-ban, előtte/utána, `freeze_watch`-csal.
- A 13,1 s-os megszakítási késleltetés csökkentése: `interrupt.check()` az eltolási ciklusban.
- Raspberry Pi 4-es mérés valódi Pi-n.
