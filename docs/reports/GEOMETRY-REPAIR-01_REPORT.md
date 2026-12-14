# GEOMETRY-REPAIR-01 – Determinisztikus háló- és metszetnormalizálás (ZERO_LENGTH_EDGE)

**Állapot:** lefutott (2026-12-05, 22:36–23:21 UTC). Minden futás izolált környezetben ment.
- Egy követett forrásfájl módosult, az előre bejelentett `core/slicer.py` (+23/−4 sor). A változás egyetlen opt-in paraméter.
- Két új, nem követett fájl készült:
  - `core/slicing/geometry_normalization.py` (a szabályok);
  - `core/slicing/test_geometry_normalization.py` (paraméterezett fixture-ök, 15 teszt).
- A nem követett `batch_slice.py` két opt-in kapcsolót kapott: `--normalize-geometry` és `--out-root`.
  - Kapcsolók nélkül a kimenete mezőre és fájlra azonos a korábbi futáséval (csak a futásidő különbözik).
  - Az eredeti fájl bájtra pontosan rekonstruálva megvan: `RUN/source_change/batch_slice.py.orig`. Az sha256-ja egyezik a feladat előtti hash-sel.
- A négy `core/ui` módosítás, a FUNCTIONAL-DEMO-03 két nem commitolt fájlja és minden korábbi bizonyíték bájtra azonos.
- Csak célzott tesztek futottak, teljes regresszió nem. A tanulási adatbázisba nem írtunk. Nem volt G-code, gépmozgatás vagy commit.

**Minősítés:** geometriai normalizálás, gépi minősítés nélkül. A batch-eredmény `SLICED_GEOMETRY_ONLY`, a fizikai minősítés `NOT_QUALIFIED`, gyártásra `NOT_READY`.

- **Előzmény:** a `batch_slice.py` futása (`headless_results/batch_slice/run_20261205_230711_223685/`). Ott a `definy test snakes.stl` ezzel állt meg: `ContourTopologyError`, 46. réteg, `ZERO_LENGTH_EDGE`.
- **Futáskönyvtár:** `headless_results/geometry_repair_01/run_20261205T2236Z_normalization/`, a továbbiakban `RUN/`.
- **Gépi összesítők:**
  - `RUN/summary.json`;
  - `RUN/runs.csv` (9 futás, ebből 1 felváltott);
  - `RUN/compare/comparison.json` és `RUN/compare/verdicts.csv`;
  - `RUN/knowledge_records.json`;
  - `RUN/cost.csv`;
  - `RUN/checksums.sha256` (185 fájl).

## 0. Röviden

**A ZERO_LENGTH_EDGE gyökéroka a szeletelő saját osztályozási résében van, nem rossz csúcsokban.**
- A 46. rétegen (z = 9,3 mm) két keskeny, közel függőleges háromszöget 9,36e-6 és 9,73e-6 mm hosszú szakaszban vág a sík. Mindkét hossz a (0,1τ, τ] sávba esik; τ = 1,069e-5 mm.
- A `_slice_contours` csak a ≤ 0,1τ vágásokat adja át „ponteseménynek”.
- A `connect_segments` viszont τ sugarú klaszterekbe forrasztja a végpontokat. Így ezek a vágások egyetlen csomópontba esnek össze, és nem eseményként `ZERO_LENGTH_EDGE` hibát adnak.
- A rövidebb (≤ 0,1τ) és a hosszabb (> τ) vágás egyaránt elfogadott. A sáv tehát következetlen.

**A 46. réteg csak az első hiba.** A modell alapmódú, rétegenkénti végigpásztázása 535 rétegből 32 hibásat talál:

| Kód | Rétegek | Ok |
|---|---|---|
| `ZERO_LENGTH_EDGE` | 1 (46.) | a fenti sáv |
| `BRANCHED_GRAPH` | 29 | 10 nem sokaságú él, mindegyiken egy „lebegő lap” (flap) |
| `SELF_INTERSECTION` | 9 (105–110., 113–115.) | a háló felülete valóban metszi önmagát |

Hét rétegen két kód együtt szerepel, ezért a kódok összege nagyobb 32-nél.

**Új, opt-in szabályok** (`GEOMETRY_NORMALIZATION_V1`, policy-hash `5919927b…`). Alapértelmezésben semmi sem fut.
- **Hálószinten:**
  - pontos és közeli duplikált csúcsok összevonása;
  - összeesett lapok eltávolítása;
  - a lebegő lapok eltávolítása szigorú feltételekkel;
  - közel elfajult élek és szilánklapok jelentése (javítás nélkül).
- **Metszetszinten:**
  - a (0,1τ, τ] vágások pontesemény-kezelése;
  - τ alatti szigetek elhagyása.
- **Önmetszés:** csak elutasítás.
- Minden javítás és elutasítás rekordot kap: szabály, ok, tűrés, eltérés, eredeti és normalizált azonosító.

**Eredmény a gyökérkönyvtári STL-eken** (`batch_slice.py`, alapmód és `--normalize-geometry`):

| Modell | Alapmód | Normalizálva | Javítás | Max. eltérés |
|---|---|---|---|---|
| `definy test snakes.stl` | ERROR, 46. réteg `ZERO_LENGTH_EDGE` | ERROR, **105. réteg `SELF_INTERSECTION`** | 10 lebegő lap; 2 metszetesemény (46. réteg) | 0,0314 mm (háló), 9,73e-6 mm (metszet) |
| `definy test.stl` | SLICED | SLICED, bitre azonos | – | 0 |
| `modell.stl` | SLICED | SLICED, bitre azonos | – | 0 |
| `modellsphere.stl` | SLICED | SLICED, bitre azonos | – | 0 |
| `test.stl` (= `modell.stl`, azonos fájl) | SLICED | SLICED, bitre azonos | – | 0 |

- A snakes modellen a normalizálás után 535 rétegből csak a 9 önmetsző réteg hibás. A 29 elágazó és a 46. réteg rendben van.
- A háló zárt, irányított, sokaságú lett (térfogat 70 877,97 mm³). A befoglaló doboz nem változott.
- A modell **továbbra sem szeletelhető**. Az önmetszés feloldása kitöltési szabályról vagy logikai műveletről szóló döntés, ezért szándékosan elutasított (11. fejezet).
- A négy hibátlan modellen a normalizálás nem változtat semmin: ugyanaz a hálóobjektum, nulla metszetesemény, bitre azonos pálya.

**Ellenőrzések:**
- Alapmód, változás előtt és után: a négy szeletelhető modell pályája bitre azonos. A hibás modell ugyanazzal a hibával és diagnosztikával áll meg, a 32 hibás réteg listája egyezik.
- A `batch_slice.py` kapcsolók nélkül a korábbi futással mezőre és fájlra azonos.
- Szintetikus fixture-ök: 28/28 elvárás teljesül (17 háló- és 11 metszeteset).
- Tesztek:
  - új modul: 15/15;
  - 16 célzott wrapper: 257/257, előtte és utána ugyanazokkal az azonosítókkal.
  - Ez `SUBSET_COMPLETED`, nem teljes regresszió.

## 1. Feladat, keretek

- A feladat:
  - a meglévő STL-előkészítő, metszetképző és kontúrkezelő API-k átvizsgálása;
  - a `ZERO_LENGTH_EDGE` reprodukálása és a gyökérok azonosítása;
  - újrahasználható, determinisztikus háló- és kontúrnormalizálási szabályok: duplikált csúcsok, nulla hosszú élek, közel elfajult élek, sík-metszési elfajulások.
- **Meg kell őrizni:** topológia, lyukak, szigetek, érvényes geometria. A kétértelmű javítást el kell utasítani.
- **Rögzíteni kell:** eredeti és normalizált azonosítók, tűrések, szabályok, eltérések.
- **Bizonyíték:** paraméterezett fixture-ök, strukturált tudásrekordok; szintetikus esetek és minden gyökérkönyvtári STL a `batch_slice.py`-n át.
- **Keretek:**
  - meglévő kernelek újrahasznosítása;
  - a UI-változások és a korábbi bizonyítékok érintetlenek;
  - csak célzott tesztek;
  - riport, majd megállás commit nélkül.

**Tervezési elvek:**
- **Opt-in.**
  - `load_stl` és `generate_planar_segments` alapviselkedése nem változott.
  - A hálószabályokat a hívó futtatja (`normalize_mesh`).
  - A metszetszabályokat egy `SectionNormalizer` objektum viszi a szeletelőbe.
- **Az érvényesítés változatlan.** A metszetszabály csak átsorolhat egy τ alatti vágást ponteseménnyé. A döntést mindig a meglévő `connect_segments` hozza.
- **Determinizmus.** Pontos rácson futó klaszterezés, lexikografikus reprezentáns, koordináta szerint rendezett rekordok. Csúcs- és lapsorrend-permutációra az eredmény azonos (teszt).

## 2. Meglévő API-k (átvizsgálás)

| API | Szerep | Mit javított eddig |
|---|---|---|
| `core.mesh_io.load_stl` | bináris/ASCII STL beolvasása, Z = 0 normalizálás | bitre nulla területű háromszögek eldobása, bitre azonos csúcsok összevonása, ismételt lapok kiszűrése; tűrés nélkül |
| `core.mesh_identity` | `representation_sha256`, `geometry_sha256`, `context_sha256`, `file_sha256` | – (azonosítás) |
| `core.slicer.generate_planar_segments` | rétegezés; τ = max(1e-7 · legnagyobb befoglaló méret, 1e-8) mm; `plane_eps = min(0,1τ, h/4)` | – |
| `core.slicer._slice_contours` / `_plane_triangle_segment` | háromszög–sík metszés | a ≤ 0,1τ vágás pontesemény |
| `core.slicing.planar_contours.connect_segments` (+ `_node_clusters`) | szakaszokból gyűrűk, τ-rácson single-linkage csomópontokkal | semmit: a τ-nál nagyobb klaszter `AMBIGUOUS_VERTEX`, az összeesett nem-esemény szakasz `ZERO_LENGTH_EDGE`, a 2-től eltérő fokszám `BRANCHED_GRAPH`, a metszés `SELF_INTERSECTION` |
| `core.machine.calibration` | `_slice_contours` hívása | – (normalizáló nélkül hívja, változatlan) |

**Újrahasznosítás:**
- az új modul a `connect_segments`, `_node_clusters` és `ContourTopologyError` elemekre épül;
- az azonosítókat a `mesh_identity` adja;
- a hálós hegesztés a `_node_clusters` 3D-s megfelelője, ugyanazzal a pontos rácsos single-linkage módszerrel.

Új érvényesítő kernel nincs.

## 3. Reprodukció és gyökérok

A reprodukció bizonyítéka: `RUN/golden_pre/golden.json` (változás előtt) és `RUN/rootcause/rootcause.json`.

### 3.1 `ZERO_LENGTH_EDGE` (46. réteg)

- **Hely:** z = 9,3 mm, csomópont (2,98822; −9,84568) mm.
- **Tűrések:** τ = 1,0694827e-5 mm, 0,1τ = 1,0695e-6 mm.
- **Érintett háromszögek:** a 256. (csúcsok 1091, 1092, 1094) és az 1290. (1089, 1092, 1091).
  - A közös felső élük (1091–1092) 0,0158 mm hosszú (xy-ban 0,00225 mm), z ≈ 13,18–13,19 mm-en.
  - Innen ~4 mm hosszan futnak le a z = 9,2406 mm-en fekvő 1094. és 1089. csúcsig. Ez a két csúcs 0,0236 mm-re van egymástól.
- **A vágás:** a sík 0,059 mm-rel a háromszögek alsó csúcsa fölött vágja őket. A szakaszok hossza:

| Lap | Vágás hossza | Sáv |
|---|---|---|
| 1290. | 9,356e-6 mm | (0,1τ, τ] |
| 256. | 9,728e-6 mm | (0,1τ, τ] |

  A csomópont 0,05 mm-es környezetének többi hat vágása > τ, ezek rendben vannak.
- **A mechanizmus:**
  1. A `_slice_contours` csak a ≤ 0,1τ vágást teszi a pontesemények közé. Ez a két vágás közönséges szakasz marad.
  2. A `connect_segments` a végpontokat τ sugarú klaszterekbe forrasztja. A szakasz két vége ugyanabba a csomópontba kerül, így nulla hosszú él lesz.
  3. Pontesemény nem lévén ez `ZERO_LENGTH_EDGE` hiba.
- **Miért hiba ez és nem a háló hibája?**
  - Ugyanez a háromszög 0,1τ alatti vágással pontesemény lenne és rendben átmenne, τ fölött feloldott él lenne.
  - A hiba csak a (0,1τ, τ] sávban jelentkezik.
  - A hálóban itt nincs duplikált csúcs (a legrövidebb él 0,0024 mm ≫ τ). Van viszont 18 szilánklap, a legkisebb laptávolság 4,9e-8 mm. Ilyen lapoknál a sáv bármelyik rétegsíkon előfordulhat.

### 3.2 `BRANCHED_GRAPH` (29 réteg)

- **Topológia:** 1 626 csúcs, 3 238 lap, 4 862 él. Az élhasználat: 1 → 20 él, 2 → 4 832 él, 3 → 10 él. Van 10 azonos irányú élhasználat is.
- **Mind a 10 háromszoros él ugyanaz a minta, egy lebegő lap:**
  - egy háromszög, amelynek másik két éle nyitott (ez a 20 határél);
  - a csúcsát más lap nem használja;
  - térfogatot nem zár be;
  - a „magassága” (csúcs–él távolság) 0,0033–0,0314 mm.
- A 10 lap z-tartománya lefedi mind a 29 elágazó réteget (`all_branched_layers_covered: true`).
- **A lapok eltávolítása után a háló zárt, irányított, sokaságú:**
  - 1 616 csúcs, 3 228 lap, 4 842 él;
  - 0 határél, 0 nem sokaságú él, 0 azonos irányú élhasználat;
  - előjeles térfogat 70 877,97 mm³.

### 3.3 `SELF_INTERSECTION` (9 réteg, normalizálás után is marad)

- **Hely:** 105–110. és 113–115. réteg, z = 21,1–23,1 mm.
- **Okok:** a normalizált hálón 9 háromszögpár metszi egymást, valódi 3D-s metszéssel. A párok a 273., 279., 280. és 287. lap, illetve a 2369–2389. lapcsík között vannak:
  - 3 pár nem szomszédos;
  - 6 pár egy közös csúccsal érintkezik.
- **A felület valóban önátfedő.** A metszetben mindegyik rétegen egy kis hurok keletkezik:
  - legnagyobb terület 6,3e-5 mm², legnagyobb átmérő 0,038 mm;
  - 3 rétegen a hurok a gyűrűvel ellentétes irányú, 6 rétegen azonos irányú.
- **Az alapmód is ugyanezeket a rétegeket jelzi** `SELF_INTERSECTION` kóddal. Ez nem a normalizálás mellékhatása.

## 4. Szabályok és tűrések

**Tűrések:**
- τ = max(1e-7 · legnagyobb befoglaló méret, 1e-8) mm. Ez a `generate_planar_segments` kifejezése, az új modul `contour_tolerance` függvényként adja.
- A hegesztési tűrés alapértelmezésben w = τ.
- A pontesemény-felbontás 0,1τ (meglévő).
- A lebegő lap határa `max_flap_height_mm` = 0,05 mm.
- A jelentési határ 100τ.

| Szabály | Szint | Művelet | Elfogad, ha | Elutasít (ok) | Eltérés korlátja |
|---|---|---|---|---|---|
| `EXACT_DUPLICATE_VERTEX_V1` | háló | indexek összevonása | mindig (koordináta nem mozdul) | – | 0 |
| `NEAR_DUPLICATE_VERTEX_WELD_V1` | háló | csúcsok hegesztése a lexikografikusan legkisebb tagba | a klaszter átmérője ≤ w; a lépés után nincs új nem sokaságú él, azonos irányú élhasználat vagy ismételt lap | `AMBIGUOUS_VERTEX_CLUSTER` (átmérő > w), `TOPOLOGY_NOT_PRESERVED` (az egész lépés) | w |
| `COLLAPSED_FACE_V1` | háló | a hegesztéstől nulla hosszú élű lap eltávolítása | a hegesztési lépéssel együtt | ha a hegesztés elutasított | w |
| `DANGLING_FLAP_FACE_V1` | háló | lebegő lap eltávolítása | az él háromszoros; pontosan egy ilyen lap; saját csúcs; a maradó két lap ellentétes irányban járja az élt; magasság ≤ 0,05 mm | `FLAP_NOT_UNIQUE`, `APEX_SHARED`, `REMAINING_ORIENTATION_CONFLICT`, `FLAP_HEIGHT_ABOVE_LIMIT`, `NONMANIFOLD_EDGE_NOT_A_FLAP` | a lap magassága (egyoldali Hausdorff-távolság) |
| `NEAR_DEGENERATE_EDGE_V1` | háló | csak jelentés | – | soha nem javít (az összehúzás τ-nál többet mozdítana) | 0 |
| `SUB_TOLERANCE_SECTION_SEGMENT_V1` | metszet | (0,1τ, τ] vágás pontesemény | a csomópontba pontosan két másik szakaszvég fut be (közönséges gyűrűcsúcs); k ≥ 2 eseményből egy marad; a `connect_segments` elfogadja a metszetet | a metszet bármely hibája (`LAYER_REJECTED`, eredeti kódokkal); más fokszámú csomópont (`NODE_INCIDENCES_k`) | a hegesztési klaszter átmérője (≤ τ) |
| `SUB_TOLERANCE_SECTION_ISLAND_V1` | metszet | τ-n belüli csúcs miatti pontsziget elhagyása | a klaszter nem kétértelmű, más szakasz nem éri el, a többi metszet elfogadott | kétértelmű klaszter vagy bármely más hiba | a klaszter átmérője (≤ τ) |
| `SELF_INTERSECTION_V1` | metszet | csak elutasítás | – | mindig: kitöltési szabályról vagy logikai műveletről kellene dönteni | – |

**Topológia-megőrzés:**
- a hálószabályok nem hoznak létre új nem sokaságú élt vagy irányütközést;
- a lebegő lap eltávolítása 3 → 2-re csökkenti az élhasználatot;
- a metszetszabály csak gyűrűcsúcsot hagy el. A gyűrűk, lyukak és szigetek száma és egymásba ágyazása nem változik; τ-nál nagyobb sziget érintetlen.

**Policy:**
- a `NormalizationPolicy` befagyasztott és érvényesített; a szabályok egyenként kikapcsolhatók;
- a policy JSON-ja és sha256-ja minden rekordban szerepel;
- az alapértelmezett policy hash-e `5919927b65b2846fe8125915de6cd49bd5223f0fb4a0a5f4f927154471dbc5e7`.

## 5. Forrásváltozás

`RUN/source_change/`: `slicer.diff`, a két új fájl pillanatképe, `batch_slice.py.orig`, `batch_slice.diff`, `record.json`.

| Fájl | Állapot | Változás | sha256 (munkafa) |
|---|---|---|---|
| `versions/v2.0.12/source/core/slicer.py` | követett, módosítva | +23/−4: `section_normalization=None` paraméter a `_slice_contours`-ban és a `generate_planar_segments`-ben, docstringek | `38f595d1…` |
| `versions/v2.0.12/source/core/slicing/geometry_normalization.py` | új, nem követett | 614 sor | `75e0f81f…` |
| `versions/v2.0.12/source/core/slicing/test_geometry_normalization.py` | új, nem követett | 519 sor, 15 teszt | `e6323579…` |
| `batch_slice.py` | nem követett (a felhasználó fájlja) | +43/−2: `--normalize-geometry`, `--out-root`, a normalizálási oszlopok és `normalization.json` csak a kapcsolóval | `5abb2b7b…` (előtte `7558d740…`) |

**A `slicer.py` módosítása:**
- `section_normalization is None` esetén a kód útja változatlan. A pontesemény-határ ugyanaz (`xy_epsilon`), és a `connect_segments` hívása is ugyanaz.
- Normalizálóval a határ τ, és a hívás a `SectionNormalizer.connect`-en megy át. Ez előkészíti az eseményeket, majd ugyanazt a `connect_segments`-et hívja.
- A `slicer.py` és a `planar_contours.py` nem része a futásidejű algoritmus-hash-azonosítóknak (`deposition_path`, `nonplanar_motion`, `motion_5d`, `boundary_search`). Hash-emelés nem kell.
- A `core.machine.calibration` normalizáló nélkül hívja a `_slice_contours`-t, tehát változatlan.

## 6. Kiindulás, izoláció, állapot

- **Kiindulás:**
  - HEAD `46831e66` (`evolve-03`), tag `math-01-20` (`06afc3ab` → `4d0f1f4c`);
  - üres index.
- **Ismert, korábbi eltérések** (változatlanul maradtak):
  - a 4 `core/ui` fájl;
  - a FUNCTIONAL-DEMO-03 két nem commitolt fájlja: `deposition_process.py`, és a nem követett `test_deposition_support.py`. Mindkettő teljes sha256-tal rögzítve.
- **Állapotfelvételek:** `RUN/preflight/state_pre.json` és `state_post.json`.
  - Mind a 14 előtte–utána összevetés az elvárt (`RUN/summary.json` → `state.pre_vs_post`):
    - változatlan: git-refek, HEAD, üres index, a tanulási DB stat-értékei, `config-v1.2`, a gyökér-STL-ek, a FD-03 rögzített fájljai, a korábbi batch-futás (11 fájl), pycache (0);
    - a követett módosítások közül csak a `slicer.py` új;
    - a korábbi nem követett fájlok a `batch_slice.py` kivételével változatlanok;
    - új nem követett fájl csak a két tervezett.
  - A futások által betöltött első féltől származó forrás (16 fájl) a HEAD-del azonos, kivéve a 3 tervezett fájlt. `core.ui` nem töltődött be.
- **Izoláció:**
  - Minden futás a FUNCTIONAL-DEMO-01–03 drivere (`FUNCTIONAL_DEMO_01_SCRIPT_DRIVER_V1`) bájtazonos másolatán ment.
  - A driver a futás könyvtárán és a rendszer temp-könyvtárán kívül tiltja az írást, és tilt minden alfolyamatot, a csak olvasó git kivételével.
  - Környezet: `FIVEAXIS_MACHINE_PROFILE` és `PYTHONPATH` törölve, `-I -B`.
  - Új futásfajta a `script-root`: munkakönyvtár = a repó gyökere. Csak a `batch_slice.py`-hoz kell, mert az a munkakönyvtárból keresi a gyökérkönyvtári STL-eket. Az írási korlát ugyanaz; a kimenet a `--out-root` kapcsolóval a `RUN/batch_*` alá kerül.
- **A `unit` futás felváltva.**
  - A 15 teszt sikeres volt, de a `numpy.testing` importja `lscpu` alfolyamatot indított (numpy gh-22982).
  - A driver ezt blokkolta, ezért a kilépési kód 4 lett.
  - A tesztfájl ezután `np.testing` nélkül készült el. A `unit_b` ezt futtatta: 15/15.

## 7. Szintetikus esetek (28/28)

Bizonyíték: `RUN/synthetic/synthetic_cases.json` és `.csv`. A fixture-táblák (`MESH_CASES`, `SECTION_CASES`) a tesztmodulban vannak, a probe ugyanazokat használja.

**Háló (17 eset, 10 mm-es kocka, τ = 1e-6 mm):**

| Eset | Előtte | Utána | Alkalmazott / elutasított szabály |
|---|---|---|---|
| `box_valid` | zárt | zárt, változatlan | – |
| `edge_split_0.5tau`, `edge_split_1.0tau` | zárt (az alsó élbe szúrt csúcs d ≤ τ-ra a sarokponttól) | zárt, bitre a kocka geometriája | `NEAR_DUPLICATE_VERTEX_WELD_V1` = 1, `COLLAPSED_FACE_V1` = 2 |
| `edge_split_2tau` | zárt | változatlan (2τ > w) | – |
| `crack_0.5tau` | nyitott, 4 határél | zárt | `NEAR_DUPLICATE_VERTEX_WELD_V1` = 1 |
| `crack_3tau` | nyitott | nyitott, változatlan | – (a rés > w) |
| `ambiguous_cluster_0.75tau` | nyitott | nyitott | elutasítva: `AMBIGUOUS_VERTEX_CLUSTER` (lánc, átmérő > w) |
| `flap_plane_0.01` / `0.0314` / `0.05_limit` | 1 háromszoros él | zárt | `DANGLING_FLAP_FACE_V1` = 1 |
| `flap_plane_0.06` | 1 háromszoros él | változatlan | elutasítva: `FLAP_HEIGHT_ABOVE_LIMIT` |
| `flap_inside_0.02`, `flap_outside_0.02`, `flap_reversed_0.02` | 1 háromszoros él | zárt | `DANGLING_FLAP_FACE_V1` = 1 |
| `flap_orientation_conflict` | irányütközés | változatlan | elutasítva: `REMAINING_ORIENTATION_CONFLICT` |
| `flap_shared_apex` | megosztott csúcs | változatlan | elutasítva: `APEX_SHARED` |
| `flap_double_use4` | négyszeres él | változatlan | elutasítva: `NONMANIFOLD_EDGE_NOT_A_FLAP` |

**Metszet (11 eset, τ = 1e-6 mm, illetve a csípésnél 2e-6 mm):**

| Eset | Alapmód | Normalizálva | Szabály |
|---|---|---|---|
| `chain_w0.3tau`, `chain_w0.8tau`, `chain_w0.99tau` | `ZERO_LENGTH_EDGE` | elfogadva | `SUB_TOLERANCE_SECTION_SEGMENT_V1` = 1 (két láncolt vágásból egy esemény) |
| `chain_w3tau_partial` | `ZERO_LENGTH_EDGE` | elfogadva | ugyanaz (csak a τ alatti rész) |
| `chain_w20tau_resolved` | elfogadva | elfogadva, változatlan | – |
| `island_legacy_events` | `ZERO_LENGTH_EDGE` | elfogadva | `SUB_TOLERANCE_SECTION_ISLAND_V1` = 1 |
| `island_sub_tau` | `ZERO_LENGTH_EDGE` | elfogadva | `SUB_TOLERANCE_SECTION_ISLAND_V1` = 1 |
| `island_ambiguous` | `AMBIGUOUS_VERTEX` | `AMBIGUOUS_VERTEX` | – (kétértelmű, nem nyúl hozzá) |
| `island_resolved_kept` | elfogadva | elfogadva, a sziget megmarad | – |
| `pinch_chain` | `BRANCHED_GRAPH` | `BRANCHED_GRAPH` | rögzítve, de nem alkalmazva: `NODE_INCIDENCES_4` |
| `bowtie_self_intersection` | `SELF_INTERSECTION` | `SELF_INTERSECTION` | – (csak elutasítás) |

**A 15 egységteszt ellenőrzi:**
- a fenti táblákat;
- az eltérés korlátját és a rögzítését, beleértve a lebegő lap magassága = Hausdorff-távolság összefüggést;
- az azonosítók kötését: eredeti, normalizált, policy, kontextus;
- a determinizmust csúcs- és lapsorrend-permutációra;
- az idempotenciát;
- a szabályok kikapcsolhatóságát;
- a policy érvényesítését;
- hogy minden szabályhoz van tudásrekord;
- hogy normalizáló nélkül az alapszerződés változatlan;
- egy végponttól végpontig futó `generate_planar_segments` esetet.

## 8. Gyökérkönyvtári STL-ek a `batch_slice.py`-n át

**Futások** (sorban, a memória miatt):
- `RUN/batch_default/run_20261206_000800_745104/`: kapcsolók nélkül;
- `RUN/batch_normalized/run_20261206_001325_677154/`: `--normalize-geometry`.

Beállítások: h 0,2 mm, w 0,4 mm, 20 %, `ROUNDED_RECTANGULAR_V1`, `HALF_WIDTH_INSET_V1`, dőlés 0°, üresjárat be.

| Modell | Mód | Állapot / első hiba | Rétegek | Szegmensek | Pontok | Filament (mm) | Szeletelés (s) |
|---|---|---|---|---|---|---|---|
| `definy test snakes.stl` | alap | ERROR: 46. réteg `ZERO_LENGTH_EDGE` | – | – | – | – | – |
| | normalizált | ERROR: **105. réteg `SELF_INTERSECTION`** (javítás: 10 lap alkalmazva / 0 elutasítva; metszet: 2 esemény elfogadva / 0 elutasítva; max. eltérés 0,0314 mm) | – | – | – | – | – |
| `definy test.stl` | alap / normalizált | SLICED_GEOMETRY_ONLY, azonos | 432 | 28 707 | 3 442 262 | 11 567,89 | 79,6 / 81,4 |
| `modell.stl` | alap / normalizált | SLICED_GEOMETRY_ONLY, azonos | 71 | 1 037 | 51 087 | 218,34 | 3,1 / 3,3 |
| `modellsphere.stl` | alap / normalizált | SLICED_GEOMETRY_ONLY, azonos | 500 | 38 911 | 10 710 420 | 40 717,93 | 205,5 / 257,0 |
| `test.stl` | alap / normalizált | SLICED_GEOMETRY_ONLY, azonos | 71 | 1 037 | 51 087 | 218,34 | 2,5 / 3,1 |

- Az érvényes modelleken a normalizált futás `models.csv` alapmezői és `layers.csv` fájljai bájtra azonosak az alapmódéval.
- A normalizálási oszlopok: `normalization_changed` = False, 0 javítás, 0 esemény, eltérés 0, eredeti = normalizált `geometry_sha256`.
- A snakes modell rekordja: `RUN/batch_normalized/run_20261206_001325_677154/001_definy test snakes/normalization.json`. Tartalma: a 10 lap egyenként (él, csúcs, magasság, határ), a 2 metszetesemény (réteg, xy, vágáshossz, eltérés), a `NEAR_DEGENERATE_EDGE_V1` jelentés és a 105. réteg diagnosztikája.

**Ellenőrzések** (`RUN/compare/comparison.json`, mind igaz):

| Ellenőrzés | Eredmény |
|---|---|
| `golden_default_bit_identical_pre_post` | igaz |
| `golden_failing_sweep_identical_pre_post` | igaz |
| `golden_normalized_equals_default_for_valid_models` | igaz |
| `batch_default_reproduces_prior_run` (a korábbi felhasználói futással: `models.csv` mezők, `layers.csv`, `summary.json`, a futásidő kivételével) | igaz |
| `batch_normalized_equals_default_for_valid_models` | igaz |

**Egyéb megjegyzések:**
- A `run.json` `slicer_sha256` mezője szándékosan különbözik a korábbi futásétól, mert a `slicer.py` módosult.
- A `batch_slice.py` kilépési kódja mindkét módban 1. Ez a szkript saját jelzése arra, hogy legalább egy modell hibás; így volt a korábbi futásban is.
- **A snakes modell rétegenkénti pásztázása** (`RUN/golden_post/golden.json`):

| Mód | Hibás rétegek (535-ből) | Kódok | Gyűrűk az érvényes rétegeken |
|---|---|---|---|
| alapmód | 32 | `BRANCHED_GRAPH` 29, `SELF_INTERSECTION` 9, `ZERO_LENGTH_EDGE` 1 | 1 328 |
| csak hálószabályok | 10 (46., 105–110., 113–115.) | `SELF_INTERSECTION` 9, `ZERO_LENGTH_EDGE` 1 | 1 361 |
| háló + metszet | 9 (105–110., 113–115.) | `SELF_INTERSECTION` 9 | 1 362 |

  A 526 elfogadott normalizált rétegen a `HALF_WIDTH_INSET_V1` kerület-eltolás (`perimeter_offset.offset_rings`) hiba nélkül lefut. Ez a downstream ellenőrzés.

## 9. Azonosítók

**`definy test snakes.stl`** (fájl sha256 `a0262842…`):

| | Eredeti (a `load_stl` után) | Normalizált |
|---|---|---|
| `representation_sha256` | `330ee29994f2267ebe6fb462826331c9d74d28c5285da33f02b93acbcbc43880` | `d1689dcc4e638113a9edbccca7afc2c2e4242de20baecdcf52e5a4917578b908` |
| `geometry_sha256` | `d8a646d0219c838b5a0d514a055d9b99b6dc3254f4635345813e824990dce514` | `bed7ff4e0d244ad8afd8d1a5c9ab6939fd666fac5e4b3bacf160cc4a8ef9fe30` |
| `normalized_context_sha256` (a policy-hashhez és az eredeti geometriához kötve) | – | `497e7a72f6dd0c36709ec3439f61ef663cb563c66612fc9232857039e85b4946` |
| csúcs / lap / él | 1 626 / 3 238 / 4 862 | 1 616 / 3 228 / 4 842 |
| zárt, irányított sokaság | nem | igen (70 877,97 mm³) |
| befoglaló doboz | [−45,592; −50,718; 0] – [61,250; 52,989; 106,948] | változatlan |

**A többi modellen** az eredeti és a normalizált azonosító azonos, mert a `normalize_mesh` ugyanazt az objektumot adja vissza:

| Modell | `geometry_sha256` | τ (mm) |
|---|---|---|
| `definy test.stl` | `5edecab05ad4…` | 1,2579e-5 |
| `modell.stl` = `test.stl` | `f389c34a36d5…` | 1,7518e-6 |
| `modellsphere.stl` | `8c8b4735aeda…` | 1,0e-5 |

Modellenkénti rekord: `RUN/batch_normalized/run_20261206_001325_677154/<nnn>_<modell>/normalization.json`. Tartalma: háló- és metszetrekord, tűrések, policy, hibadiagnosztika.

## 10. Geometriai eltérések

| Forrás | Darab | Eltérés | Korlát |
|---|---|---|---|
| `DANGLING_FLAP_FACE_V1` (snakes) | 10 | 0,0033–0,0314 mm (a lap csúcsának távolsága a megmaradó éltől) | 0,05 mm |
| `SUB_TOLERANCE_SECTION_SEGMENT_V1` (snakes, 46. réteg) | 2 | 9,356e-6 és 9,728e-6 mm | τ = 1,069e-5 mm |
| hegesztés, összeesett lap, sziget | 0 | – | – |

- **A lebegő lap eltávolításának eltérése.** Az eltávolított lap minden pontja legfeljebb a csúcs–él távolságra van a megmaradó felülettől. Visszafelé az eltérés 0, mert a maradék felület része az eredetinek.
- **A metszetesemény eltérése** a hegesztési klaszter átmérője: a pontesemény ennyivel közelíti a vágást.
- **Közel elfajult elemek a snakes modellen, csak jelentve** (`NEAR_DEGENERATE_EDGE_V1`, határ 100τ = 1,07e-3 mm):
  - 0 rövid él;
  - 18 szilánklap, a legkisebb magasság 4,92e-8 mm;
  - nem javítottuk: az összehúzásuk τ-nál többet mozdítana.

## 11. Elutasított: önmetszés (`SELF_INTERSECTION_V1`)

Rétegenkénti hurkok (`RUN/rootcause/rootcause.json`):

| Réteg | z (mm) | Gyűrű csúcsai | Hurok területe (mm²) | Hurok átmérője (mm) | Irány a gyűrűhöz képest |
|---|---|---|---|---|---|
| 105. | 21,1 | 21 | 3,11e-5 | 0,0148 | ellentétes |
| 106. | 21,3 | 26 | 6,28e-5 | 0,0176 | ellentétes |
| 107. | 21,5 | 28 | 5,96e-5 | 0,0213 | ellentétes |
| 108. | 21,7 | 199 | 2,16e-5 | 0,0254 | azonos |
| 109. | 21,9 | 202 | 1,61e-9 | 0,0176 | azonos |
| 110. | 22,1 | 204 | 1,55e-10 | 0,0054 | azonos |
| 113. | 22,7 | 224 | 3,01e-9 | 0,0378 | azonos |
| 114. | 22,9 | 229 | 9,97e-9 | 0,0297 | azonos |
| 115. | 23,1 | 233 | 1,39e-9 | 0,0111 | azonos |

- **Miért nincs javítás?**
  - A hurok elhagyása vagy megtartása attól függ, hogy a felület melyik oldala anyag.
  - Az ellentétes irányú hurok páros-páratlan szabállyal lyuk, nemnulla szabállyal kitöltetlen.
  - Az azonos irányú hurok kétszeresen fedett terület.
  - Ez kitöltési szabályról vagy 3D-s logikai műveletről (egyesítés) szóló döntés. A feladat szerint a kétértelmű javítást el kell utasítani.
- A hurkok kicsik (≤ 0,038 mm, a 0,4 mm-es vonalszélesség < 10 %-a). Mérethatárt mégsem vezettünk be, mert a méret nem dönti el, melyik oldal anyag.

## 12. Strukturált tudásrekordok

`RUN/knowledge_records.json` (`GEOMETRY_REPAIR_01_KNOWLEDGE_V1`):
- a 8 szabály katalógusa (`geometry_normalization.knowledge_records()`). Mezők: hibatípus, felismerés, `accept_if`, `reject_if`, tűrés, eltéréskorlát, topológiai hatás;
- 33 megfigyelés:
  - 5 modell a `batch_slice.py --normalize-geometry` futásból. Mezők: azonosítók, policy-hash, szabályonként alkalmazott/elutasított darab, legnagyobb eltérés, első hiba;
  - 28 szintetikus eset.

A tanulási adatbázisba (`learning_db/`) nem írtunk. Az állapotfelvétel szerint a stat-értékei változatlanok.

## 13. Számítási költség

| Futás | Fal-idő (s) | Megjegyzés |
|---|---|---|
| `golden_pre` | 373,7 | 5 modell alapmódban + a snakes rétegpásztázása |
| `golden_post` | 891,5 | 5 modell alap és normalizált módban, a snakes 3 pásztázása, eltolás-ellenőrzés |
| `rootcause` | 46,6 | 3 hibaosztály |
| `synthetic` | 3,2 | 28 eset, mindkét módban |
| `unit_b` | 2,0 | 15 teszt (0,805 s) |
| `batch_default` | 317,8 | szeletelés: 79,6 + 3,1 + 205,5 + 2,5 s |
| `batch_normalized` | 386,4 | szeletelés: 81,4 + 3,3 + 257,0 + 3,1 s |
| `compare` | 0,04 | – |
| `tests_pre` / `tests_post` | 114,0 / 154,7 | a suite saját mérése (fal-idő 116,6 / 157,1 s) |

**Értelmezés:**
- **Érvényes modellek:** a normalizálás egy azonosítás és topológia-ellenőrzés, majd ugyanaz az objektum megy tovább.
  - golden_post, alap / normalizált: `definy test` 81,9 / 82,6 s, `modellsphere` 223,2 / 213,0 s.
  - batch: `modellsphere` 205,5 / 257,0 s. Itt fordított az eltérés, és a gép terhelése is más volt (loadavg 2,8, illetve 4,2 a futások végén).
  - Szisztematikus többletköltséget nem mértünk. Célzott, ismételt költségmérés nem készült.
- **A snakes modell idejei nem összemérhetők.** A normalizált szeletelés 26,8 s, az alapmód 8,1 s, mert a normalizált a 105. rétegig jut, az alap csak a 46.-ig.
- **A golden_post 214 s-os snakes-ideje** túlnyomórészt a probe saját downstream ellenőrzése: a `HALF_WIDTH_INSET_V1` eltolás minden elfogadott rétegen.
  - Egy kiegészítő, nem izolált mérés szerint, amely nem része a `RUN/`-nak: a teljes pásztázás alapmódban 8,65 s, normalizálva 8,31 s, az eltolás-ellenőrzés 117 s.

## 14. Tesztek (csak célzott)

- **Új modul** (`core.slicing.test_geometry_normalization`, `RUN/unit_b/`): 15/15 OK, 0,805 s.
  - A modul **nincs regisztrálva** a befagyasztott teszt-ID-nyilvántartásban, és nincs hozzá wrapper (16. fejezet).
- **16 célzott wrapper** (`RUN/probes/test_select.txt`), előtte és utána:
  - `planar_contour_topology`, `stl_import_regression`, `slice_cache_identity`;
  - `perimeter_offset`, `planar_infill`, `seam_selection`;
  - `extrusion_math`, `triangle_index`, `planar_layer_height`;
  - `layer_alignment`, `geometry_preserving_alignment`, `csv_pipeline`;
  - `model_identity`, `point_grid`, `path_topology`, `nonplanar_layers`.

| | Előtte (`tests_pre`) | Utána (`tests_post`) |
|---|---|---|
| egyedi teszt | 257 | 257 |
| hiba / kihagyás | 0 / 0 | 0 / 0 |
| idő | 116,6 s | 157,1 s |
| gyermekenként azonos várt ID-hash és OK | – | igen (16/16 wrapper) |

Ez `SUBSET_COMPLETED`, nem teljes regresszió. A GUI-tesztek nem futottak.

## 15. Futások és pontos parancsok (a repó gyökeréből)

```zsh
RUN=headless_results/geometry_repair_01/run_20261205T2236Z_normalization
# állapot előtte / utána
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B $RUN/probes/state.py pre  $RUN/preflight/state_pre.json
# célzott tesztek előtte / utána (16 wrapper)
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B scripts/run_tests.py $(cat $RUN/probes/test_select.txt) \
  --out $RUN/tests_pre      # ill. tests_post
# referencia-szeletelés változás előtt
$RUN/probes/run.sh script golden_pre  $RUN/probes/golden.py $RUN/golden_pre  default
# --- forrásmódosítás: slicer.py, geometry_normalization.py, test_geometry_normalization.py, batch_slice.py ---
$RUN/probes/run.sh script unit        $RUN/probes/run_unit.py $RUN/unit   core.slicing.test_geometry_normalization  # felváltva (lscpu)
$RUN/probes/run.sh script unit_b      $RUN/probes/run_unit.py $RUN/unit_b core.slicing.test_geometry_normalization
$RUN/probes/run.sh script synthetic   $RUN/probes/synthetic.py $RUN/synthetic
$RUN/probes/run.sh script rootcause   $RUN/probes/rootcause.py $RUN/rootcause
$RUN/probes/run.sh script golden_post $RUN/probes/golden.py $RUN/golden_post normalized
$RUN/probes/run.sh script-root batch_default    batch_slice.py --out-root $RUN/batch_default
$RUN/probes/run.sh script-root batch_normalized batch_slice.py --normalize-geometry --out-root $RUN/batch_normalized
$RUN/probes/run.sh script compare     $RUN/probes/compare.py $RUN/compare
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B $RUN/probes/state.py post $RUN/preflight/state_post.json
.venv-dev/bin/python -I -B $RUN/probes/finalize.py
```

Használat a saját gépen: `.venv-dev/bin/python -I -B batch_slice.py --normalize-geometry`. Kimenet: `headless_results/batch_slice/run_*/`, modellenként `normalization.json`.

## 16. Korlátok, kockázatok, nyitott döntések

1. **Önmetszés (snakes, 9 réteg).**
   - Ez a modell normalizálva sem szeletelhető. Két út van:
     - (a) a forrás-STL javítása CAD-ben (egyesítés, újrahálózás);
     - (b) egy explicit kitöltési szabály (páros-páratlan / nemnulla) vagy 3D-s egyesítés mint új, opt-in szabály.
   - Mindkettő a felhasználó döntése; a jelenlegi szabálykészlet szándékosan elutasít.
2. **`max_flap_height_mm` = 0,05 mm.**
   - Abszolút érték, a modellen mért maximum 0,0314 mm. Nincs a vonalszélességhez vagy τ-hoz kötve.
   - Ha más modellek ennél magasabb lebegő lapot hoznak, azok elutasítva maradnak (`FLAP_HEIGHT_ABOVE_LIMIT`). Ez biztonságos, de dönteni kell, hogy a határ policy-paraméter maradjon-e, vagy a vonalszélességből származzon.
3. **A teszt regisztrációja.**
   - A `test_geometry_normalization.py` nem követett, és nincs a befagyasztott ID-nyilvántartásban, nincs wrapper sem.
   - A regisztráció (VERIFY-TEST-HARDEN-01 folyamat) és a commit a felhasználó döntése.
4. **Bekapcsolás a termékben.**
   - A `load_stl`, a GUI és a headless panel nem használja a normalizálást. Csak a `batch_slice.py --normalize-geometry` és a közvetlen API-hívás.
   - Dönteni kell: legyen-e alapértelmezett, és hogyan jelenjenek meg a rekordok a felületen.
5. **Csak a sík szeletelő ágát fedi le.**
   - A metszetszabály a `generate_planar_segments` / `_slice_contours` útvonalon érhető el.
   - Nem érhető el a referencia-sík szeletelésben (`reference_plane_slicing`, saját `SliceCache` és `SLICE_ALGORITHM_VERSION`), sem a nemplanáris (M18) ágon.
   - A hálószabályok minden úton használhatók, mert a hívó előre lefuttathatja őket.
6. **Hiányzó hálószabály-esetek.**
   - A hegesztés és az összeesett lap szabályát valós modell nem aktiválta; csak szintetikusan ellenőriztük.
   - A közel elfajult éleket és szilánklapokat csak jelentjük.
7. **Tanulási adatbázis.** A tudásrekordok a `RUN/`-ban vannak; az adatbázisba nem írtunk. Az importálás a SAFE-only szabály szerint külön döntés.
8. **Nincs gépi minősítés.** A `batch_slice.py` geometriai szeletelés; ütközés-, mozgás- és extrudálás-ellenőrzés nem futott.

## 17. Kimenetek (`RUN/`)

| Útvonal | Tartalom |
|---|---|
| `probes/` | `run.sh`, `run_script.py` (driver), `state.py`, `golden.py`, `run_unit.py`, `synthetic.py`, `rootcause.py`, `compare.py`, `finalize.py`, `test_select.txt` |
| `preflight/state_pre.json`, `state_post.json` | állapotfelvételek |
| `tests_pre/`, `tests_post/` | célzott tesztfutások (manifest + gyermek-verdiktek) |
| `golden_pre/`, `golden_post/` | referencia-szeletelés és rétegpásztázás, előtte / utána |
| `unit/` (felváltva), `unit_b/` | az új tesztmodul |
| `synthetic/` | 28 fixture-eset, mindkét módban |
| `rootcause/` | a 3 hibaosztály gyökéroka |
| `batch_default/`, `batch_normalized/` | `batch_slice.py` futások |
| `compare/` | `comparison.json`, `verdicts.csv` |
| `source_change/` | diffek, pillanatképek, eredeti `batch_slice.py` |
| `knowledge_records.json`, `runs.csv`, `cost.csv`, `summary.json`, `checksums.sha256` | összesítők |
| `*.console.log` | konzolnaplók |
