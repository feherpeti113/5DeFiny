# STRAND-04 – S3_DYNAMIC: rétegen belüli dinamikus szakaszsorrend (kísérlet)

**Állapot: LEZÁRVA (2026-12-18), kísérleti, alapból kikapcsolt.** Teljes 6 csomagos regresszió: 1906 egyedi teszt, 0 kihagyás, exit 0 (10. fejezet). Commit `STRAND-04` + helyi tag `strand-04`; a tesztregiszter #69–71 bejegyzéseit a tulajdonos 2026-12-18-án **jóváhagyta** (regiszter `1a793c62…`, 10.4).

Eredeti állapot a lezárás előtt: KÉSZ (célzott ellenőrzéssel). Az S3_DYNAMIC a közös adaptív motorban működik, GUI és headless egyaránt. A mérés 15 esetben, 3 ismétléssel futott.

| Eredmény | Érték |
|---|---|
| Új megfelelő terv | **9/15**, mind az eredeti ellenőrzővel visszajátszva |
| Gyorsabb az S0-nál | 6 esetben (−0,7 … −10,4 %) |
| Lassabb az S0-nál | 3 esetben (+0,9 … +2,9 %) |
| Bizonyítottan lehetetlen (ezekre a szabályokra) | 2 eset |
| Hiányzó fizikai támasz (nem sorrend) | 5 eset |
| Keret elfogyott | 1 eset (tartalék-sorrend jelölve) |
| A molingov6 3–8 és 5–13 ablak | az **L8:D** fizikai támaszhiánya miatt nem építhető, sorrenddel nem javítható |

- A tesztregiszter #69–71 bejegyzései **APPROVED** (tulajdonosi jóváhagyás 2026-12-18, 10.4); a regiszter sha `1a793c62…`.
- Teljes regresszió a STRAND-04 kódon: **lefutott a lezáráskor**, 1906 egyedi, 0 kihagyás (10. fejezet).

- Ág: `evolve-03`. Alap: a PERF-02 checkpoint `4db0dc3` (tag `perf-02`). A STRAND-04 a lezáráskor commitolva (`STRAND-04`, tag `strand-04`), push nélkül.
- Gép: Intel Mac (i5-6267U, 4 szál, 8 GB), macOS 12.7.6, Python 3.9.6. **Raspberry Pi 4-en semmi nincs mérve.**
- Gyártási státusz változatlan: `PREVIEW_ONLY`, `NOT_QUALIFIED`, `EXPORT_REFUSED`.
  - Nincs push, gépi parancs vagy gyártási export.
  - A gépprofil (config-v1.2) és a fizikai korlátok nem változtak.
  - Az élő tudástárba (`geometry_knowledge`, `learning_db`) a STRAND-04 nem ír.
- STRAND-05 (rétegváltás rétegen belül) és STRAND-06 (térbeli lerakás) **nem kezdődött el**.

---

## 1. Mit csinál

Az S3_DYNAMIC (`DYNAMIC_STRAND_ORDER_V1`, `core/slicing/strand_dynamic.py`) az adaptív motor **választható, alapból kikapcsolt** stratégiája.

- Minden virtuális lerakás után a réteg éppen végrehajtható szakaszai közül választja a következőt.
- Az S0/S1/S2/S2R/S2X változatlanul fut mellette, összehasonlításként.

**Nem változik:**

- a vágási pontok (minden hurok elsődleges darabolása);
- az anyag és a szálgeometria;
- a rétegsíkok.

**Szabályok** (`RULES`):

| Szabály | Tartalom |
|---|---|
| `ONE_REPRESENTATION_PER_STRAND` | egy szál vagy a darabjaival, vagy egészben szerepel, sosem mindkettővel |
| `LAYER_BOUNDARY` | a következő réteg csak a teljes aktuális réteg után indul (rétegen belüli rétegváltás: STRAND-05) |
| `PIECE_INDEX_ORDER` | egy hurok darabjai indexsorrendben (A1 → A2), a STRAND-03 folytatható illesztése szerint |
| `INFILL_AFTER_OWN_PERIMETERS` | egy sziget kitöltése a saját kerületei után (a STRAND-03 „minden kerület, utána a kitöltés” sorrendje is elérhető marad) |
| `BOTH_DIRECTIONS` | mindkét irány (`reverse=True`); a STRAND-03 ENTRY-alternatívája |

## 2. Állapot és ellenőrzés

A `simulate` belső lépését két függvényre bontottam: `check_step` (ellenőrzés) és `apply_step` (lerakás), az állapot a `BuildState` (jelen lévő anyag, felhő, lerakott elemek, darabok, utolsó kilépés).

- A `simulate` és az S3 **ugyanazt** a függvényt hívja.
- Az átszervezés bitre azonos: mind a 9 ablakon egyezik a content sha és a digest (`headless_results/strand_04/refactor_equality.log`, `ALL_EQUAL True`).

**Minden jelölt teljes ellenőrzést kap** abban az állapotban, amelyben lerakódna:

- támasz a ténylegesen jelen lévő anyagon;
- lerakási póz és munkadarab-távolság;
- tanúsított E=0 átmenet az utolsó kilépésből.

Más anyagállapotú szülőtől semmi nem öröklődik; csak az egzakt cache-ek közösek.

- **Csak COMPLIANT lépés bővül tovább.** NOT_PROVEN vagy REJECTED lépés lezárja az ágat, az okát a napló rögzíti.
- A kiválasztott sorrendet végül **az eredeti `simulate` játssza vissza**; az eredmény ennek a státusza. A keresés saját ítélete nem számít bizonyítéknak.

## 3. Keresés

**Gördülő előretekintésű, korlátos nyaláb (beam).** A rögzített állapotból `depth` szintig minden szint legjobb `beam` állapotát bontja ki.

- Állapotonként `candidates` teljes ellenőrzés fut, egy olcsó előszűrő után. Az előszűrő sorrendje:
  1. a statikus függőségek jelen vannak-e;
  2. XY-távolság a belépési ponthoz;
  3. a hagyományos sorrend rangja;
  4. az irány.
- Rögzítés: a legjobb túlélő vonal első lépése.
  - A horizonton belül elhaló vonal minden mélyebbre jutó vonal mögé kerül, így a zsákutca korán kiesik.
  - Azonos (lerakott halmaz, utolsó elem) állapotok közül csak a legjobb marad.
- Zsákutcánál legfeljebb `backtrack` döntést von vissza.

**Részleges tervek rangsora** (lexikografikus, kisebb a jobb):

1. A prefix becsült nem-extrudáló ideje: E=0 átmenetidő, plusz a lezárt extrudálási futások gyorsítási többlete (trapéz-profil, `machine_dynamics` sebesség/gyorsulás).
2. E=0 fejút (XY).
3. Szigetváltások száma.
4. Extrudálás-megszakítások száma.
5. Maga a sorrend (stabil holtverseny-feloldás a hagyományos rang szerint).

Az elemek extrudálási ideje minden sorrendben azonos, ezért nem része a rangsornak. A rangsor **heurisztika**: a teljes becsült nyomtatási idő (`total_s`) a visszajátszás eredménye, és lehet rosszabb, mint az S0-é (lásd 6. fejezet).

**Korlátok** (`DynamicParams`; NORMAL = alapértelmezés, státusz `ASSUMED`):

| Paraméter | NORMAL | Jelentés |
|---|---:|---|
| `candidates` | 5 | teljes ellenőrzés állapotonként |
| `beam` | 3 | megtartott állapot szintenként |
| `depth` | 4 | előretekintési mélység |
| `backtrack` | 3 | visszavonható döntés |
| `max_expansions` | 4000 | teljes lépés-ellenőrzés; ez a reprodukálható korlát |
| `max_states` | 20000 | élő állapotok |
| `exhaustive` | False | True: teljes mélységi keresés, előszűrő és nyaláb nélkül (a pontos teszthez) |
| `diagnostics` | False | True: ágankénti napló is |

- Az `interrupt.check()` minden teljes ellenőrzés előtt lefut.
- A futás a bővítési kerettel reprodukálható, nem az idővel.

**Kimenetek:**

| Státusz | Jelentés |
|---|---|
| `FOUND` | teljes COMPLIANT sorrend, visszajátszva |
| `NO_PLAN_BUDGET` | elfogyott egy keret; **nem bizonyítás** |
| `NO_PLAN_BACKTRACK` | zsákutca a visszalépési mélységen túl; **nem bizonyítás** |
| `PROVEN_INFEASIBLE` | minden sorrend megvizsgálva és egyik sem COMPLIANT: teljes keresésben, vagy a gyökérben, ha minden első lépés bukik; **csak ezekre a szabályokra érvényes bizonyítás** |

Terv nélkül a legjobb részleges sorrendet a hagyományos sorrenddel kiegészítve játssza vissza a bizonyítékhoz.

- Ennek a neve `S3_DYNAMIC+FALLBACK`, az alternatíva-típusa `S3_FALLBACK_COMPLETION`.
- Ha a visszajátszás COMPLIANT, attól még **nem S3-találat**: `new_order = False`.

**Azonosság.** Ha az S3 sorrendje egyezik egy korábbi stratégiáéval (lépések és irányok), a `same_order_as` megnevezi, és az nem új terv.

**Első akadály** (`obstacle`): a legmélyebb elhaló állapot, és ott minden próbált elem oka. Osztályok:

- `MISSING_PHYSICAL_SUPPORT`: az elem végállapotbeli támasza (minden alatta lévő anyag jelen) is REJECTED. **Egyetlen rétegen belüli sorrend sem javíthatja.**
- `ORDER_DEPENDENT`: a támasz bukik, de a végállapotban nem. A sorrend lehet az ok; ez **nincs bizonyítva**, csak nincs kizárva.
- `MACHINE_OR_TRANSITION`: póz, ütközés vagy átmenet.

## 4. Integráció

- **Motor.**
  - `AdaptiveParams.dynamic` (alapból `None`). `None` esetén a `to_json` nem tartalmazza, ezért a params hash és a digest **változatlan** S3 nélkül.
  - `with_dynamic(params, True|False|None|DynamicParams)`.
  - Az `AdaptiveResult.dynamic` (összegzés) a `to_json`-ban jelenik meg.
  - Az `AdaptiveResult.dynamic_log` a döntésnapló.
  - A `write_outputs` S3-mal `dynamic_decisions.jsonl.gz`-t is ír. Az `OUTPUT_FILES` változatlan.
- **GUI.**
  - Az adaptív panelen új jelölőnégyzet: „S3 dinamikus sorrend (kísérlet)” (`adaptive_s3`). Alapból ki, és nem mentődik.
  - A GUI ugyanazt az `asa.run`-t hívja.
  - Az S3 sorrend a többi stratégiához hasonlóan visszajátszható az előnézetben.
  - Az összegzés kiegészül ezzel: „S3=státusz/visszajátszás”.
- **Batch.**
  - `batch_slice.py … --adaptive-strand-scheduling --adaptive-s3 on [--adaptive-s3-bounds C,B,D,K,E]`, alapból `off`.
  - A `--adaptive-s3-bounds` csak `--adaptive-s3 on` mellett elfogadott.
- **Napló.**
  - A döntéspontok mindig naplózódnak: rögzített lépés, jelöltszám, gyerekszám, visszalépés.
  - Ágankénti napló csak `diagnostics=True` mellett készül.

## 5. Tesztek

### 5.1 Új tesztek

**`core/slicing/test_strand_dynamic.py` (21), a `tests/test_strand_04.py` wrapperen át.**

*Szkriptelt ellenőrző* (`ScriptedSearchTests`, 9). Hamis ablakon fut, a `check_step` és az `apply_step` helyére szkriptelt ítéletek kerülnek:

| Teszt | Mit igazol |
|---|---|
| olcsó zsákutca | a legolcsóbb első lépés után a B sziget sosem indulhat; az előretekintés ezt látja és elkerüli |
| visszalépés | egylépéses előretekintéssel az olcsó vonal elhal, a keresés visszalép és befejezi |
| visszalépési korlát | korláton túli zsákutca → `NO_PLAN_BACKTRACK` |
| alternatív kerülő | a közvetlen átmenet tiltott, a kerülő elérhető, és meg is találja |
| keret ≠ bizonyítás | elfogyó kibontási és állapotkeret → `NO_PLAN_BUDGET`, nem `PROVEN_INFEASIBLE` |
| minden első lépés bukik | `PROVEN_INFEASIBLE` és `DEAD_END_AT_ROOT` naplóbejegyzés; levágott jelölt mellett `NO_PLAN_BACKTRACK` (nincs bizonyítás) |
| megszakítás | az `interrupt` a belső ciklusban, ellenőrzés előtt érvényesül |
| determinizmus | azonos bemenet → azonos út és napló; stabil holtverseny-feloldás |
| réteghatár | a következő réteg csak a teljes réteg után; darab-indexsorrend |

*Pontos összevetés* (`ExactComparisonTests`, 3). Három sziget × két fix irányú darab egy rétegben (három torony, 3. réteg, kitöltés 0):

| Teszt | Mit igazol |
|---|---|
| kilencven sorrend | 6 darab, 3 hurok; a független felsorolás (permutációk, darabsorrend-szűrés) **90** sorrendet ad |
| teljes keresés = referencia | az eredeti `simulate` mind a 90-et visszajátssza; a korlátlan (`exhaustive`) S3 **ugyanazt az elfogadott halmazt** és **ugyanazt a Pareto-frontot** adja, és minden terve visszajátszva COMPLIANT |
| korlátos keresés | NORMAL korlátokkal elfogadott sorrendet talál, a teljes felsorolásnál olcsóbban |

Mért számok (`headless_results/strand_04/exact_90.json`, a teszt függvényeivel; szkript: `exact_90_stats.py` ugyanott):

- 90/90 sorrend COMPLIANT, a front 2 elemű.
- Teljes keresés: 270 ellenőrzés, 90 kész út.
- Korlátos: 42 ellenőrzés; az eredmény a legjobb sorrend (2,2258 s), rajta van a fronton. A legrosszabb elfogadott sorrend 3,6186 s.
- **Korlát:** ebben az esetben nincs elutasított sorrend, ezért az elfogadott halmazok egyezése itt gyenge bizonyíték. A front egyezése erősebb. Az elutasítási oldalt a szkriptelt tesztek és a floating-modell fedik.

*Modellek* (`ModelTests`, 9). Az egy sziget, tubes, branching és három sziget tesztek mindegyike lefuttatja az `assert_replay_complete` ellenőrzést az S3-tervre (az eredeti `simulate` visszajátszása után):

- COMPLIANT státusz, teljes lefedés, nincs kettős lerakás;
- `built_path_pct` = 100 (9 tizedesig);
- a lerakott térfogat a referenciatérfogat (`VOLUME_TOLERANCE_MM3`);
- 0 elutasított átmenet, minden átmenet ACCEPTED (nincs nem igazolt mozgás);
- minden elem pontosan egyszer, és pontosan a terv elemei;
- `search_matches_replay`.

| Teszt | Mit igazol |
|---|---|
| egy sziget | FOUND, visszajátszási ellenőrzés, 0 szigetváltás |
| több hurok szigetenként (tubes) | FOUND, visszajátszási ellenőrzés; a terv külső és belső hurkot is tartalmaz |
| alátámasztás alulról + réteghatár (branching, 9–10. réteg) | FOUND, visszajátszási ellenőrzés; a rétegsorrend monoton (a 10. réteg ágai a 9. törzs után, az arra támaszkodó anyagon) |
| lebegő kontroll (floating) | nincs megfelelő terv; FALLBACK jelölve és nincs a fronton; az akadály `MISSING_PHYSICAL_SUPPORT`, `order_can_fix = False` |
| három sziget két rétegben | FOUND, visszajátszási ellenőrzés; a kibontás a kereten belül; az újra megtalált sorrend azonosságnak számít (`new_order = not same_order_as`) |
| determinizmus | két futás azonos digesttel |
| alapból ki, változatlan | `dynamic=None` → nincs S3, a `to_json`-ban nincs `dynamic`, a params hash változatlan; érvénytelen korlát → `AdaptiveError` |
| bizonyítékfájlok | `dynamic_decisions.jsonl.gz` a kimenetben; üres napló → üres fájl (5.3); G-kód export elutasítva |
| batch kapcsoló | `--adaptive-s3 on` S3-mal fut, alapból nincs S3, `--adaptive-s3-bounds` csak `on` mellett |

**`core/ui/test_main_window_dynamic.py` (2):**

- A kapcsoló alapból ki és nem mentődik; a NORMAL korlátokat teszi a paraméterekbe.
- Az ablak a headless backenddel futtatja az S3-at (azonos digest), az S3-sorrend visszajátszható az előnézetben, és a bizonyítékfájlok tartalmazzák a döntésnaplót.

### 5.2 Ténylegesen lefuttatott tesztek

| Futás | Eredmény | Bizonyíték |
|---|---|---|
| `run_tests.py --suite pipeline --select tests/test_strand_04.py --select tests/test_adaptive_strand_scheduling.py --select tests/test_perf_02.py` | **SUBSET_COMPLETED**: 3 wrapper + 101 gyermek = 101 egyedi (21 STRAND-04 + 44 STRAND-03 + 36 PERF-02), 0 kihagyás, exit 0 | `headless_results/strand_04/tests/pipeline_select/` |
| `run_tests.py --suite gui` (teljes GUI-csomag) | **COMPLETED**: 228 egyedi (226 + 2 új), 0 kihagyás, exit 0 | `headless_results/strand_04/tests/gui_suite/` |
| S3 nélkül: 9 ablak a STRAND-04 kódon ↔ a PERF-02 checkpoint futása | content sha és digest **mind a 9 ablakon egyezik** | `s3_off_equality.log`, `s3_off_windows/` |
| A `simulate` átszervezése (S3 nélkül) | content sha és digest mind a 9 ablakon egyezik | `refactor_equality.log` |
| Teljes regresszió (6 csomag, lezárás) | **COMPLETED** mind a 6 csomag: 1906 egyedi, 0 kihagyás, exit 0 | `headless_results/strand_04/close/regression/` |

- A pipeline-futás első kísérlete a wrapperen elbukott, bár a 21 gyermekteszt mind OK volt. Ok: a teszt a `scripts/strand_03_trial.py`-ból töltötte a tubes és a floating modellt, a child-protokoll pedig a forrásfán kívüli first-party modult nem engedi. Javítás: a két modellépítő a tesztfájlba került, ugyanazzal a geometriával. A második futás sikeres.
- A teljes 6 csomagos regresszió a lezáráskor lefutott, lásd 10. fejezet.

### 5.3 Hibák, amelyeket a mérés talált és javítottam

1. **Üres döntésnapló.** Ha a keresés a gyökérben bukott el (vase, spiral), a `write_outputs` a napló helyett a döntések *darabszámára* (int) esett vissza, és `TypeError`-t dobott.
   - Javítás: üres napló → üres fájl.
   - Teszt: `test_the_evidence_files` kiegészítése. A régi kódon bukna.
2. **Gyökérbeli zsákutca naplózása.** Ez az eset nem került a naplóba.
   - Javítás: új `DEAD_END_AT_ROOT` bejegyzés (státusz, `root_cut`, elutasítások).
   - Teszt: `test_every_first_step_failing_is_a_proof` kiegészítése.
   - A digestet nem érinti.

## 6. Mérések

Futás: `scripts/strand_04_bench.py run --run s3_normal --reps 3`.

- NORMAL korlátok, minden eset × ismétlés külön gyermekfolyamatban (hideg kontextus, saját csúcsmemória).
- Az S3 mellett a korábbi stratégiák is lefutnak; a teljes futásidő ezeket is tartalmazza, az S3-keresés ideje külön oszlop.
- A keresési mód az új alapértelmezés (pruned).
- Bizonyíték: `headless_results/strand_04/bench/s3_normal/` (`raw.jsonl`, `summary.csv`, `decisions/<eset>/`), illetve `headless_results/strand_04/comparison.csv` és `summary.json`.

**Mérési megjegyzés.** A vase és a spiral 0. ismétlése a bizonyítékírásnál elhasalt (5.3. pont). Ezt a két futást a javítás után újrafuttattam bizonyítékírással; a hibás sorok a `raw_with_errors_rep0.jsonl`-ben megmaradtak. Az 1–2. ismétlés már a javított kódot töltötte be. A javítás a keresést és a döntéseket nem érinti, és a digest mindhárom ismétlésben azonos.

### 6.1 Eredmények (NORMAL, 3 ismétlés, minden esetben stabil digest)

| Eset | Elemek | Korábbi megfelelő | S3 keresés | S3 visszajátszás | Új terv | Fronton | Kibontás | Visszalépés |
|---|---:|---:|---|---|:-:|:-:|---:|---:|
| two_towers | 36 | 6 | FOUND | COMPLIANT | igen | igen | 514 | 0 |
| three_towers | 54 | 8 | FOUND | COMPLIANT | igen | igen | 1000 | 0 |
| tubes | 76 | 6 | FOUND | COMPLIANT | igen | – | 1555 | 0 |
| branching | 39 | 6 | FOUND | COMPLIANT | igen | igen | 455 | 0 |
| floating | 30 | 0 | NO_PLAN_BACKTRACK | REJECTED (FALLBACK) | nem | – | 534 | 66 |
| snakes_115 | 141 | 6 | FOUND | COMPLIANT | igen | igen | 3774 | 0 |
| snakes_122 | 167 | 8 | NO_PLAN_BUDGET | COMPLIANT (FALLBACK) | nem | igen | 4000 | 0 |
| snakes_300 | 99 | 8 | FOUND | COMPLIANT | igen | igen | 2140 | 0 |
| snakes_480 | 134 | 8 | FOUND | COMPLIANT | igen | igen | 3470 | 0 |
| snakes | 64 | 4 | FOUND | COMPLIANT | igen | igen | 1545 | 0 |
| vase | 98 | 0 | PROVEN_INFEASIBLE | REJECTED (FALLBACK) | nem | – | 2 | 0 |
| spiral | 2 | 0 | PROVEN_INFEASIBLE | REJECTED (FALLBACK) | nem | – | 2 | 0 |
| moling_L0 | 14 | 4 | FOUND | COMPLIANT | igen | – | 293 | 0 |
| moling_3_8 | 44 | 0 | NO_PLAN_BACKTRACK | REJECTED (FALLBACK) | nem | – | 500 | 31 |
| moling_5_13 | 58 | 0 | NO_PLAN_BACKTRACK | REJECTED (FALLBACK) | nem | – | 366 | 31 |

- **Új megfelelő terv: 9 eset a 15-ből.** Mindegyiket az eredeti `simulate` játszotta vissza COMPLIANT státusszal, és egyik sem egyezik korábbi stratégia sorrendjével.
- A **snakes_122** esetén a 4000-es keret elfogyott (`NO_PLAN_BUDGET`). A visszajátszott tartalék-sorrend COMPLIANT és a fronton van, de **nem S3-találat** (FALLBACK, `new_order = False`).
- A **vase** és a **spiral** esetén az S3 sorrendje azonos a korábbi stratégiákéval (`same_order_as`); új terv nincs.
- **Determinizmus:** a digest mindhárom ismétlésben azonos, minden esetben.

### 6.2 Számítási idő és memória (külön a nyomtatási időtől)

| Eset | Teljes futás medián [s] (min–max) | ebből S3-keresés medián [s] | Csúcsmemória [MB] | Élő állapot csúcs | Állapot-bájt csúcs |
|---|---:|---:|---:|---:|---:|
| two_towers | 7,8 (7,7–7,9) | 4,03 | 65,8 | 127 | 415 KiB |
| three_towers | 22,9 (22,8–24,5) | 10,29 | 90,8 | 200 | 953 KiB |
| tubes | 15,6 (15,3–16,1) | 9,81 | 97,1 | 285 | 1904 KiB |
| branching | 8,1 (8,0–8,7) | 4,49 | 58,1 | 116 | 293 KiB |
| floating | 2,4 (2,4–2,7) | 0,25 | 57,9 | 53 | 60 KiB |
| snakes_115 | 32,2 (31,9–44,4) | 21,06 | 168,4 | 617 | 7906 KiB |
| snakes_122 | 45,1 (45,1–54,2) | 30,09 | 182,4 | 651 | 8742 KiB |
| snakes_300 | 43,2 (42,7–49,6) | 18,63 | 201,5 | 377 | 3094 KiB |
| snakes_480 | 29,5 (28,1–31,0) | 17,04 | 134,0 | 555 | 6780 KiB |
| snakes | 9,0 (8,9–10,0) | 3,26 | 85,3 | 282 | 3556 KiB |
| vase | 6,2 (6,1–6,3) | 0,03 | 491,8 | 1 | 14 KiB |
| spiral | 73,1 (72,9–73,6) | 0,00 | 387,9 | 1 | 0 KiB |
| moling_L0 | 2,1 (2,0–2,1) | 0,33 | 216,6 | 87 | 104 KiB |
| moling_3_8 | 35,9 (35,8–36,1) | 3,04 | 216,8 | 96 | 284 KiB |
| moling_5_13 | 157,1 (156,6–158,6) | 2,01 | 216,6 | 66 | 144 KiB |

- A csúcsmemória a gyermekfolyamat egészére vonatkozik, a korábbi stratégiákkal együtt. A vase és a spiral magas értéke a szelet- és ablak-előkészítésből jön, nem az S3-ból (1 élő állapot).
- Az állapot-bájtok becslések: anyagmaszk + felhő + útvonal.
- **Raspberry Pi 4: nincs mérve.**

### 6.3 Becsült nyomtatási idő (visszajátszott `total_s`; csak a COMPLIANT S3-tervek)

| Eset | S3 becsült idő [s] | S0 [s] | Legjobb korábbi | Δ S0-hoz | Δ legjobb korábbihoz | Δ E=0 út a legjobb korábbihoz |
|---|---:|---:|---|---:|---:|---:|
| two_towers | 5,294 | 5,906 | S0 | −10,4 % | −10,4 % | −34,3 % |
| three_towers | 9,056 | 9,687 | S0 | −6,5 % | −6,5 % | −17,1 % |
| tubes | 7,913 | 7,846 | S0 | +0,9 % | +0,9 % | +4,4 % |
| branching | 3,594 | 3,791 | S0 | −5,2 % | −5,2 % | −17,5 % |
| snakes_115 | 46,221 | 45,760 | S0 | +1,0 % | +1,0 % | +27,6 % |
| snakes_122 (FALLBACK) | 47,287 | 47,771 | S0 | −1,0 % | −1,0 % | +15,7 % |
| snakes_300 | 22,902 | 23,688 | S0 | −3,3 % | −3,3 % | −8,5 % |
| snakes_480 | 44,838 | 45,761 | S0 | −2,0 % | −2,0 % | −6,6 % |
| snakes | 25,813 | 25,990 | S0 | −0,7 % | −0,7 % | −8,4 % |
| moling_L0 | 0,929 | 0,902 | S0 | +2,9 % | +2,9 % | +37,5 % |


- A legjobb korábbi terv minden esetben az S0.
- **Az S3 6 esetben gyorsabb az S0-nál (−0,7 … −10,4 %), 3 esetben lassabb (+0,9 … +2,9 %).** A lassabb esetek: tubes, snakes_115, moling_L0.
- A rangsor a prefix nem-extrudáló idejét becsli (E=0 átmenetidő + gyorsítási többlet). A visszajátszott `total_s` ezen felül az asztalmozgást és a csuklóvárakozást is tartalmazza. Mivel a rangsor heurisztika, és a visszajátszás nem garantál jobbat, a gyengébb S3-terv nem kerül a frontra; az S0 marad.
- **Az S3 a fronton 8 esetben** szerepel (snakes_122-ben a FALLBACK).
- Ahol az S3 nyer, ott jellemzően kevesebb szigetváltással nyer (pl. snakes_480: 9 ↔ 12; snakes_122 FALLBACK: 13 ↔ 24). Az E=0 út ilyenkor hosszabb is lehet. A kevesebb váltás önmagában nem elég: a snakes_115-ben is kevesebb (8 ↔ 14), az S3 mégis 1,0 %-kal lassabb.
- A becsült idők a gépprofil sebesség- és gyorsulásmodelljéből jönnek. Fizikai mérés **nincs**.

## 7. molingov6: első akadály

Fájl: `stl/SPIRAL GALAXY EARRING …/spiral-molingov6.stl`, a GUI-napló (`logs/slicer_runtime_0150.log`) beállításával:

- AUTO talp, B01, 180°;
- robust geometria;
- S2_VARIABLE_TILT „model”, 0,2 mm, S2X/TILT be.

**Azonosság a GUI-val** (`moling_identity.json`, S3 nélkül):

- 3–8 és 5–13: params hash és digest **bitre egyezik** a GUI-futással (22 stratégia, 0 megfelelő).
- 0. réteg: a params egyezik, a digest nem. A GUI-futás egy korábbi köztes kódon készült (PERF-02 jelentés 12.3).

| Ablak | Korábbi stratégiák | S3 | S3 legmélyebb pont | Első akadály |
|---|---|---|---|---|
| 0. réteg | 4/5 megfelelő (S2X NOT_PROVEN) | FOUND, COMPLIANT, új terv, +2,9 % | – | – |
| 3–8 (6 réteg, 44 elem) | 0/22: S0 a 21., S1/S2/S2R a 24–26. lépésnél bukik az **L8:D**-n; S2X/TILT már az L3:A1 lerakásánál NOT_PROVEN | NO_PLAN_BACKTRACK, 31 visszalépés, 500 kibontás | 28. lépés: az L8 minden más eleme lerakva (L8:D.r1, B, E, A) | **L8:D** (külső kerület, egész hurok): SUPPORT REJECTED, `SUPPORT_FLOATING_LOOP` |
| 5–13 (9 réteg, 58 elem) | 0/22: ugyanígy az **L8:D**-n (S0 13., S1/S2 16. lépés); S2X/TILT az első lépésnél | NO_PLAN_BACKTRACK, 31 visszalépés, 366 kibontás | 18. lépés, ugyanaz a helyzet | **L8:D**, ugyanaz |

**Szétválasztás: sorrenddel javítható vagy hiányzó fizikai támasz?** (`moling_obstacles.json`, `scripts/strand_04_bench.py obstacles`)

- **Az L8:D végállapotbeli támasza is REJECTED**, vagyis akkor is lebeg, ha alatta minden anyag jelen van. Ez **hiányzó fizikai támasz** (`MISSING_PHYSICAL_SUPPORT`): rétegen belüli sorrend nem javíthatja.
  - Az S3 ezt közvetlenül is mutatja: az L8 többi elemét mind lerakta, és csak az L8:D maradt.
- A statikus elemzés szerint a 3–13. rétegek összes többi eleme (3–8: 43 elem, 5–13: 57 elem) végállapotban támasztott. Más hiányzó támasz az ablakokban nincs.
- **Sorrend miatti (ORDER_DEPENDENT) bukást** a feltárt részben az S3 nem talált.
- A 9–13. réteg dinamikusan **nincs feltárva**, mert a keresés az L8-on megáll. Az ottani sorrendfüggő hibák lehetősége ezért **nincs kizárva**, csak a statikus támasz rendben.
- Az S2X/TILT változatok első akadálya más jellegű: deviált lerakás, NOT_PROVEN. Ez a kutatási ág minősítetlenségéből adódik, nem támaszprobléma.

**Következtetés.** A molingov6 3–8 és 5–13 ablaka a mostani szabályokkal **nem építhető**. Az ok az L8:D fizikai támaszhiánya, nem a sorrend. A megoldás a STRAND-04 hatókörén kívül esik:

- más tájolás vagy talp;
- támaszanyag;
- rétegen belüli rétegváltás (STRAND-05);
- térbeli lerakás (STRAND-06).

**Megjegyzés a keresésről.** Ha egy elem végállapotbeli támasza REJECTED, az S3 most a visszalépési keretig keres tovább (31 visszalépés), pedig a terv nyilvánvalóan lehetetlen. Ez akkor rövidíthető `PROVEN_INFEASIBLE`-re, ha a támasz monotonitása bizonyított: több anyag sosem ronthatja a támaszt. Ez a bizonyítás **nincs meg**, ezért nem vezettem be (döntési pont, 9. fejezet).

## 8. Módosított és új fájlok

Minden változás a PERF-02 checkpointhoz (`4db0dc3`) képest értendő; a lezáráskor egy `STRAND-04` commitba kerültek (10. fejezet).

**Módosított fájlok:**

- `versions/v2.0.12/source/core/slicing/adaptive_strand_scheduling.py`:
  - `BuildState`, `StepCheck`, `check_step`, `apply_step` (a `simulate` bitre azonos átszervezése);
  - `S3`, `DynamicParams`, `AdaptiveParams.dynamic`, `with_dynamic`, `AdaptiveResult.dynamic`/`dynamic_log`;
  - `run()` S3-ága;
  - `DYNAMIC_FILE` a `write_outputs`-ban;
  - `_MODULES` + `strand_dynamic.py`.
- `versions/v2.0.12/source/core/ui/adaptive_strand_view.py`: az S3 jelölőnégyzet, `params()`, összegzés.
- `versions/v2.0.12/source/core/ui/gui_actions.py`: a `reference_plane_preview.adaptive.s3_box` leltárbejegyzés.
- `batch_slice.py`: `--adaptive-s3 {off,on}`, `--adaptive-s3-bounds C,B,D,K,E`.
- `scripts/test_id_registry.json`: #69–71 (PENDING), sha `2a1a56d1…`.

**Új fájlok:**

- `versions/v2.0.12/source/core/slicing/strand_dynamic.py`: `DYNAMIC_STRAND_ORDER_V1`.
- `versions/v2.0.12/source/core/slicing/test_strand_dynamic.py`: 21 teszt.
- `versions/v2.0.12/source/core/ui/test_main_window_dynamic.py`: 2 GUI-teszt.
- `tests/test_strand_04.py`: child-protokoll wrapper.
- `scripts/strand_04_bench.py`: `run` / `child` / `summarize` / `identity` / `obstacles` / `deliver`.
- `docs/reports/STRAND-04_REPORT.md`: ez a jelentés.
- `headless_results/strand_04/`:
  - `commands.sh`, `comparison.csv`, `summary.json`;
  - `decision_samples/`;
  - `bench/s3_normal/`;
  - `moling_identity.*`, `moling_obstacles.*`;
  - `refactor_equality.log`, `s3_off_equality.log`, `s3_off_windows/`;
  - `tests/`.

## 9. Nyitott pontok és döntési pontok

**Hiányzó bizonyíték:**

1. **Raspberry Pi 4: nincs mérve.** Csak Macen mértem. A Pi-re vonatkozó idő- és memóriaértékek nem ismertek.
2. ~~Teljes regresszió a STRAND-04 kódon nem futott.~~ Lefutott a lezáráskor: 1906 egyedi, 0 kihagyás (10. fejezet).
3. A korlátok (NORMAL) és a rangsor súlyai **ASSUMED** állapotúak. Más korlátokkal nem mértem; a 4000-es keret a snakes_122-ben kevés volt.
4. A becsült nyomtatási idők modellértékek. Fizikai nyomtatás és mérés **nincs**.
5. A molingov6 9–13. rétegei dinamikusan nincsenek feltárva (7. fejezet).
6. A pontos 90-es teszt esetében nincs elutasított sorrend (5.1).

**Döntési pontok (tulajdonos):**

1. ~~**Regiszter:** a #69–71 jóváhagyása (`scripts/test_id_registry.json`, sha `2a1a56d1…`).~~ Jóváhagyva 2026-12-18 (10.4).
   - #69: pipeline wrapper.
   - #70: 21 gyermek-id.
   - #71: 2 GUI-id.
2. ~~Commit/checkpoint a STRAND-04-ről a teljes regresszió után.~~ Elkészült (10. fejezet).
3. **Marad-e kísérleti** az S3? Az új terv 9/15, de 3 esetben lassabb az S0-nál.
   - A front ezt kezeli: a lassabb S3-terv nem kerül rá.
   - Alapértelmezetté tételét **nem javaslom** a Pi-mérés előtt.
4. **Rangsor:** a mostani heurisztika a prefix nem-extrudáló idejét becsli.
   - Ha a cél a `total_s`, érdemes lehet az asztalmozgás és a csuklóvárakozás becslését is bevenni (az S0-nál rosszabb esetek miatt).
   - Ez a STRAND-04 szabályain belül marad.
5. **Statikus támaszhiány gyors bizonyítása:**
   - Ha egy elem végállapotbeli támasza REJECTED, a terv valószínűleg lehetetlen.
   - `PROVEN_INFEASIBLE`-ként csak akkor jelenthető, ha a támaszszabály monotonitása (több anyag nem ront) bizonyított. Ez most nincs bizonyítva.
6. **molingov6:** a támaszhiány megoldása (tájolás/talp, támaszanyag, STRAND-05/06) külön döntés.
   - **A STRAND-05 nem kezdődött el.**

## 10. Lezárás (2026-12-18)

### 10.1 Teljes regresszió

A végleges STRAND-04 forrás pillanatképén futott (rsync-másolat, 587 forrásfájl hash-e: `headless_results/strand_04/close/regression_snapshot_sources.sha256`). A futás után a pillanatkép és a munkafa forrása is egyezett a hash-listával.

- Időpont: 2026-12-18T09:22:11Z – 10:03:12Z.
- Regiszter: `2a1a56d1…` (#69–71 PENDING), runner `86885112…`.

| Csomag | Állapot | Egyedi teszt | Kihagyás |
|---|---|---:|---:|
| pipeline | COMPLETED | 1070 | 0 |
| machine | COMPLETED | 345 | 0 |
| learning | COMPLETED | 133 | 0 |
| render | COMPLETED | 6 | 0 |
| gui | COMPLETED | 228 | 0 |
| harness | COMPLETED | 124 | 0 |
| **összesen** | **exit 0** | **1906** | **0** |

A PERF-02 lezárásához (1883) képest +23: a 21 STRAND-04 gyermekteszt (pipeline 1049 → 1070) és a 2 GUI-teszt (226 → 228). Bizonyíték: `headless_results/strand_04/close/regression/`, `regression.console.log`.

### 10.2 Commit és tag

- Egy commit az `evolve-03` ágon, a `4db0dc3` (tag `perf-02`) után, üzenete `STRAND-04: …` kezdetű. Csak a 8. fejezet fájljai és a `headless_results/strand_04/` kerültek bele.
- Új helyi tag: `strand-04`. Meglévő tag nem mozdult. **Nincs push.**
- Kimaradt: a `geometry_knowledge/geometry_knowledge.sqlite` (index), a tulajdonos törölt fájljai (`GUI-01.2.md`, `conversation-2026-12-06-155930.txt`), a tulajdonos GUI-exportjai (`headless_results/strand_03/gui_exports/` öt új mappája, `headless_results/task_02_07_06b_vis_03/gui_exports/`) és a `headless_results/perf_02/.chain.sh`.

### 10.3 Lezárási státusz

- **Fejlesztési feladat: LEZÁRVA.** Az S3_DYNAMIC kísérleti, alapból kikapcsolt; kikapcsolva a kimenet bitre azonos a PERF-02-vel.
- **Regiszter #69–71:** a lezárási commitban PENDING, a tulajdonos ezután jóváhagyta (10.4).
- **Gyártási státusz változatlan:** `PREVIEW_ONLY`, `NOT_QUALIFIED`, `EXPORT_REFUSED`. Ennek megváltoztatására nincs igazolás.
- Nyitva marad: Pi 4-mérés, más korlátértékek, a molingov6 9–13. rétege, a 9. fejezet döntési pontjai 3–6.
- **A következő feladat (STRAND-05) nem kezdődött el.**

### 10.4 Regiszter-jóváhagyás (2026-12-18)

A tulajdonos jóváhagyta a #69–71 bejegyzéseket („jóváhagyom”, a lezárás után).

- Csak a három `reviewed` mező változott, előtaggal: `APPROVED: owner approval 2026-12-18 (STRAND-04 closeout, entries 69-71, original registry 2a1a56d1); was: …`. Azonosítók, baseline és forráskód változatlan.
- Regiszter sha: `2a1a56d1…` → **`1a793c62…`**.
- Ellenőrzés a jóváhagyott regiszterrel (`headless_results/strand_04/close/approval/`):
  - `--discover-only`, 6 csomag: mind DISCOVERED = regiszter (nem tesztfuttatás);
  - harness csomag: COMPLETED, 124 egyedi, 0 kihagyás, exit 0;
  - `--select tests/test_strand_04.py`: SUBSET_COMPLETED, 21 egyedi, 0 kihagyás, exit 0.
- Külön jóváhagyási commit a lezárási commit után; a `strand-04` tag a lezárási commiton marad.
- A gyártási státusz ettől nem változik: **NOT_QUALIFIED**.
