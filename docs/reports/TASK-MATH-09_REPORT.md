# TASK-MATH-09 · Páronkénti pontkeresés leváltása

> Állapot: **helyesség PASS, teljesítmény PASS a célzott terhelésen, G3 regresszió nem
> futott → összesítve PARTIAL**. A GATE-0…GATE-2 lefutott. A teljes kimenet bitre
> azonos a `math-01-08`-cal. Sűrű és sok szigetből álló első rétegen a teljes szeletelési
> idő 82–95%-kal csökkent; a valós STL-eken semleges. A G3 regressziós teszteket
> felhasználói döntéssel (2026-11-29) kihagytam, ezek függőben vannak. A záró
> ellenőrzés talált egy kernelhibát (szubnormális `r²`), ezt javítottam és célzott
> teszttel lefedtem; a szeletelőből nem volt elérhető. Commit, tag, merge, push nem
> történt. A fizikai `NOT_QUALIFIED` állapot változatlan.

## GATE-0 · Audit

### Kiinduló állapot

- **Alap:** `math-01-08` → `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e` (`evolve-03`). A
  M07/M08 `VERSIONED` állapotát a feladat elején, külön sorban rögzítettem a
  [check.md](logics/check.md) és a [check1.md](logics/check1.md) fájlban; ez csak
  dokumentáció, a forrást nem érinti.
- **Pillanatkép:** [baseline_state.txt](../../headless_results/task_math_09/baseline_state.txt)
  (git status, a két gráffájl és a `slicer.py` SHA-256-ja a MATH-09 előtt).
  Az alapállapot-futások a `git archive math-01-08` kibontott fájából készültek.
- **Érintetlenül hagyva:** `.vscode/`, `demo/`, a két `gui_exports` könyvtár,
  `TASK-MATH-09_Codex.md`, a futás közben megjelent `fiveaxis-p1-populacio1.json` és
  `fiveaxis-retegek1_30D.json` (nem én hoztam létre), valamint minden archívum.
- **Előzmény-állapotok:** M07 planáris `VERIFIED`, EVOLVE/VIS integráció `PARTIAL`
  (`SEAM-SYNC-01` `PLANNED`); M08 helyesség `VERIFIED`, teljesítmény `PARTIAL`.

### Pontkeresések az aktív forrásban

| Hely | Fajta | Szabály | Költség | Döntés |
|---|---|---|---|---|
| `planar_contours._node_clusters` | végpont-illesztés, klaszterezés | egzakt `Fraction` cellaindex, tranzitív lezárás | már rácsos | **nem cél** |
| `seam_selection.nearest_vertex` (M07) | legközelebbi csúcs | egzakt `Fraction` holtverseny, majd lexikografikus | O(n) kontúronként, 1 horgony | nem páronkénti |
| `deposition_path` (`argmin` a horgonyhoz) | legközelebbi pont | float norma, első index | O(n), 1 lekérdezés | nem páronkénti |
| `reference_layer_sequence` 888–909 | pont–poligon, szakasz–szakasz | VIS-03, ferde sík | nem pontkeresés | nem cél |
| `slicer._point_coverage_xy` | **fix sugarú létezés** | lent | **O(N·M) minden hívásban** | **cél** |

**A cél szerződése** (`_point_coverage_xy(current, support, r)`):

- egy `current` pont *támasztott*, ha létezik `support` pont, amelyre
  `fl(fl(dx)² + fl(dy)²) ≤ fl(r²)` (IEEE binary64, az eredeti kifejezés pontosan);
- az eredmény `támasztott_db / len(current)`; üres bemenetre `0.0`;
- létezési kérdés: a sorrend, a holtverseny és a duplikátum nem számít, és a reláció
  nem tranzitív (láncolt közelség nem terjed);
- koordináta-rendszer: az ágy XY síkja a `_project_bed_xy` után (döntött ágynál is);
- hibaszemantika: nincs kivétel; NaN/inf bemenetre az eredeti numpy-viselkedés
  (a NaN összehasonlítás hamis).

**Hívók:**

- `_align_second_layer`: az eredeti, kb. 51 eltolásjelölt és a végső overlap, rétegpáronként
  összesen 54 hívás ugyanazzal a támasztóhalmazzal;
- `measure_layer_overlap`.

### Profil (`path_step = 5`, G0, `math-01-08`)

| Modell | Lefedettség aránya a teljes időből |
|---|---:|
| box proba | 1,1% |
| modellsphere | 0,1% |
| demo_torus | 1,5% |
| definy test | 0,1% |
| ikoszféra s6 | 0,1% (`_node_clusters` 10,6%) |
| henger, 2000 szakasz | **83,1%** (30,39 s / 36,59 s, 848 M pár) |
| henger, 8000 szakasz | **95,1%** (470,3 s / 494,7 s, 13,6 G pár) |

**Következtetés:**

- A mai valós STL-eken a keresés elhanyagolható.
- Sűrű vagy sok szigetből álló első rétegnél négyzetesen nő, és a teljes futást
  uralja.
- Egyetlen indokolt cél van; a `_node_clusters` már rácsot használ, és egzakt,
  így nem célpont.

**GATE-0 PASS.** Blokkoló nincs.

## GATE-1 · Implementáció

[point_grid.py](../../versions/v2.0.12/source/core/slicing/point_grid.py)
(`GRID_VERSION = 'FIXED_RADIUS_GRID_V1'`), új függőség nélkül (csak numpy).

**Egyenletes rács, egzakt végső predikátum:**

- cellaméret `h = 1,25·r`, cellaindex `floor(p / h)` (int64), 3×3 szomszédság;
- a támasztópontok cellakulcs szerint stabilan rendezve, `searchsorted`-alapú,
  vektorizált cellakeresés;
- minden felsorolt párra az **eredeti** kifejezés fut: `np.sum(d*d, axis=1) ≤ r*r`,
  ezért az eredmény bitre az eredeti.

**Teljességi bizonyítás** (nincs kihagyott jelölt):

- feltétel: `fl(r²) ≥ float64.tiny` (normális szám); ekkor tengelyenként vagy
  `fl(Δx²)` normális (relatív hibakorlát), vagy `Δx² < tiny ≤ fl(r²)`, a szubnormális
  különbség `fl(cx − px)` pedig egzakt;
- egy elfogadott pár valós távolsága `≤ r·(1 + 4ε)`, tehát `|Δx|/h ≤ 0,8 + 4ε`;
- a `|x|/h < 2^49` korlát mellett `fl(x/h)` (és `h` maga) legfeljebb néhány
  `|x/h|·ε ≤ 2^49·2^-53 = 1/16`-dal tér el;
- így `|fl(cx/h) − fl(px/h)| < 0,8 + 2/16 < 1`, a két `floor` index legfeljebb 1-gyel
  különbözik, és a pár benne van a 3×3 szomszédságban;
- duplikált jelölt nincs: a 9 eltolás 9 különböző cellát ad, a támasztópont pedig
  pontosan egy cellában van.

**Visszaesés a régi, teljes keresésre** (`mode = 'exhaustive'`, `reason`):

- `RADIUS`: `r` nem véges, `r ≤ 0`, `fl(r²)` nem véges vagy `< float64.tiny`
  (nulla, pl. `1e-200`, vagy szubnormális, pl. `r ≈ 1,6e-162`; lásd a záró
  ellenőrzést);
- `NON_FINITE`: NaN/inf a támasztópontokban;
- `COORDINATE_RANGE`: `|koordináta|/h ≥ 2^49`;
- `KEY_RANGE`: a cellakulcs-tartomány nem fér el int64-ben (`span_x·span_y ≥ 2^62`);
- lekérdezés-oldalon NaN/inf vagy túl nagy koordináta: az adott hívás a teljes
  keresésre esik vissza.

**Memóriakorlát:** a jelöltpárok kibontása darabokban történik, egyszerre legfeljebb
`max_pairs = 2^21` pár. Sűrű cellánál a költség legfeljebb a teljes keresésé, de a
válasz akkor is pontos.

**Elavult index kizárva:** a `SupportGrid` saját másolatot tart a támasztópontokról,
hívásonként épül, gyorsítótár nincs. A hálóváltozás vagy transzformáció új hívást, így
új rácsot jelent.

**Elosztó** (`coverage`): `N·M < GRID_MIN_PAIRS = 2^15` alatt a régi teljes keresés
fut, mert ott gyorsabb (mért fordulópont kb. 35 000 pár: N = M = 200 esetén 1,33 ms
teljes vs. 1,14 ms rács, 1000-nél 39,6 ms vs. 2,8 ms). Mindkét út bitazonos.

**Referencia:** a `coverage_exhaustive` szó szerint a korábbi `slicer` függvénytörzs
(a `math-01-08` változattal diffelve). A `slicer._point_coverage_xy` mostantól a
`point_grid.coverage`-t hívja.

**Komplexitás:**

| | Régi | Új |
|---|---|---|
| építés | — | O(M log M) idő, O(M) memória |
| lekérdezés | O(N·M) pár | O(N log K) cellakeresés + a 3×3 cellák párjai |
| csúcsmemória | ~250 000 pár blokkonként | ≤ `max_pairs` pár darabonként |

**GATE-1 PASS.**

## GATE-2 · Ellenőrzés

### Egységtesztek

[test_point_grid.py](../../tests/test_point_grid.py), 16 teszt és a `discover`-burkoló,
**16/16 OK** (eredetileg 14; a 2 szubnormális-sugár teszt a záró ellenőrzésből jön). Az
orákulum kétféle: a régi függvény (`coverage_exhaustive`) és egy
attól független, páronkénti Python-kiértékelés (`independent`).

- üres bemenetek;
- sugárhatár ±1 ULP, három irányban;
- olyan párok, ahol a lebegőpontos predikátum eltér a valós távolságtól (véletlen
  keresés, legalább egy talált eset);
- cellahatárok `k·h ± 1e-12`-vel, negatív koordináták;
- szélsőséges/NaN/inf koordináták, nulla, negatív, végtelen, NaN és alulcsorduló sugár,
  `KEY_RANGE`;
- 5000 duplikátum egy cellában, `max_pairs = 7` darabolással, a párszám ellenőrzésével;
- láncolt közelség (nem tranzitív);
- permutációk, ismételt lekérdezés, a hívó tömbjének utólagos módosítása;
- 150 rögzített magú véletlen eset 4 skálán (legalább 100 rácsos módban);
- az elosztó küszöbe (`2^15 ± 1` pár) mindkét úton;
- a referencia-törzs szövegőre;
- teljes szeletelő: rács vs. monkeypatch-elt teljes keresés (sűrű henger, döntött ágy,
  eltolt második réteg, szigetek, `measure_layer_overlap`), bitre egyezik.

### Orákulum a `math-01-08` ellen

[oracle_baseline.json](../../headless_results/task_math_09/oracle_baseline.json),
[oracle_new.json](../../headless_results/task_math_09/oracle_new.json),
[compare.json](../../headless_results/task_math_09/compare.json): **ALL_OK = True, 49
ellenőrzés**.

- 10 modell: 5 valós STL (köztük a hibás topológiájú `definy test snakes`),
  döntött ágy (10°/30°), ikoszféra s6, 2000 szakaszos henger, 300 sziget, `(1e6, −1e6)`
  eltolású doboz;
- modellenként a planáris kimenet háromféle bemenetre (eredeti, lappermutáció,
  csúcsforgatás), a kalibrációs raszter és a M07-invariancia;
- összehasonlítva: a teljes `PathPoint`-kimenet SHA-256-ja (`layer, x, y, z, nx, ny,
  nz, e, f`), az igazítási adatok (`overlap`, `original_overlap`, `shift`), a hibák és
  diagnosztikájuk.

Topológia, tekercselési irány, lyukak, varratok, kitöltés, extrudálás, `E = 0`
mozgások és kalibráció tehát bitre változatlan. Megmagyarázatlan eltérés nincs.

### Valós lekérdezések

[queries.json](../../headless_results/task_math_09/queries.json). A szeletelés közben
ténylegesen feltett lekérdezéseket rögzítettem, és mindegyiket lefuttattam a rácson, az
elosztón és a régi teljes keresésen. Mind egyezik; a rács mód mindenhol `grid`.

| Modell | Lekérdezés | N / M | Vizsgált pár (rács / teljes) | Idő (rács / teljes) |
|---|---:|---:|---:|---:|
| box proba | 54 | 9 / 9 | 494 / 4 734 | 0,040 / 0,002 s |
| modellsphere | 54 | 65 / 33 | 0 / 115 830 | 0,026 / 0,005 s |
| demo_torus | 54 | 130 / 130 | 252 / 916 760 | 0,048 / 0,031 s |
| demo_torus, döntött ágy | 54 | 130 / 130 | 344 / 916 760 | 0,047 / 0,030 s |
| definy test | 54 | 36 / 36 | 2 706 / 73 588 | 0,040 / 0,004 s |
| definy snakes | 0 | — | — | topológiahiba az igazítás előtt |
| ikoszféra s6 | 54 | 127 / 75 | 25 946 / 514 350 | 0,045 / 0,017 s |
| henger, 2000 szakasz | 54 | 4001 / 4001 | 10,9 M / 864 M | **0,62 / 27,7 s** |
| 300 sziget | 54 | 19 500 / 19 500 | 13,5 M / 20,5 G | **1,71 / 663 s** |
| doboz `(1e6, −1e6)` | 54 | 9 / 9 | 264 / 4 582 | 0,037 / 0,001 s |

A kis eseteken a kényszerített rács lassabb; ezért fut ott az elosztóban a régi keresés
(`N·M < 2^15`). A valós STL-ek lekérdezései mind e küszöb alatt vannak.

### Benchmark (felváltott sorrend, minden futás külön alfolyamatban)

- [bench.json](../../headless_results/task_math_09/bench.json): 6 kör, 5 modell, a
  `tracemalloc` csúcsa egy második futásból.
- [bench_real.json](../../headless_results/task_math_09/bench_real.json): 8 körös
  kontrollmérés a valós STL-ekre és a hengerre (indoklás lent).
- Alapállapot: a `math-01-08` kibontott fája; `path_step = 5`.

| Modell | Régi medián | Új medián | Változás | Szórás (régi / új) | Csúcsmemória (régi → új) |
|---|---:|---:|---:|---|---:|
| 300 sziget (`bench.json`, 6 kör) | 651,6 s | 34,5 s | **−94,7%** | 611–757 / 30,7–42,5 s | 75,9 → 75,9 MB |
| henger, 2000 szakasz (`bench_real`, 8 kör) | 31,45 s | 5,53 s | **−82,4%** | 30,3–52,8 / 5,44–20,7 s | 17,2 → 23,4 MB |
| henger, 2000 szakasz (`bench.json`, 6 kör) | 31,74 s | 5,91 s | −81,4% | 30,4–35,5 / 5,42–14,9 s | 17,2 → 23,4 MB |
| box proba (`bench_real`) | 0,169 s | 0,174 s | +3,1% | 0,162–0,186 / 0,166–0,200 s | 1,18 → 1,18 MB |
| demo_torus (`bench_real`) | 1,836 s | 1,812 s | −1,3% | 1,80–3,23 / 1,80–2,01 s | 21,1 → 21,1 MB |
| definy test (`bench_real`) | 4,187 s | 4,059 s | −3,0% | 4,03–4,89 / 3,99–4,44 s | 38,1 → 38,1 MB |

A folyamat teljes RSS-csúcsa (`ru_maxrss`, a `bench_real` alatt): régi 152,6 MB, új 152,0 MB.

**A kontrollmérés oka:**

- A fő mérésben a valós STL-ekre +3,4% (box), +51,5% (torus) és +20,0% (definy) jött ki.
- Az új kód 2–4. köre azonban minden modellen egyszerre lassult (box 0,90 s, henger
  14,9 s), miközben párhuzamosan futott egy Codex-folyamat és a VS Code (load average
  6,6, 4 logikai mag).
- Ezeken a modelleken minden lekérdezés `2^15` pár alatt van, tehát a régi úton fut, a
  számítás azonos.
- A 8 körös kontrollmérés a szóráson belüli eltérést mutat (−3,0%…+3,1%). Mérhető
  lassulás nincs.
- A szigetes modell külön RSS-mérése felhasználói döntéssel kimaradt; a memóriát
  a `tracemalloc` csúcs méri.

**Memória:** a hengeren a csúcs 6,2 MB-tal nőtt. Oka a jelöltpárok kibontása
hívásonként (~200 000 pár, egy darabban). A többi modellen a csúcs változatlan.

### Maradó szűk keresztmetszetek (cProfile, új kód)

Magas háttérterhelés mellett mértem, ezért csak az arányok számítanak. A `cProfile`
a sok Python-hívású kódot felnagyítja.

| Modell | Összesen | `_point_coverage_xy` | `connect_segments` (`_geometric_faults`, `_turn`) | `_densify_segments` | `_align_second_layer` összesen |
|---|---:|---:|---:|---:|---:|
| demo_torus | 2,49 s | 1,3% | 14,3% | 48,7% | 10,4% |
| henger, 2000 szakasz | 10,38 s | 7,7% | 18,9% | 2,5% | 75,8% |
| 300 sziget | 72,79 s | 4,2% | 25,1% | 3,4% | 65,0% |

A hengeren az `_align_second_layer`-en belül:

- `_apply_triangle_tool_axes`: 3,26 s;
- az eltolásjelöltenkénti `dataclasses.replace` másolás (~52·N `PathPoint`) a
  `max(..., key=...)` alatt.

Egyik sem páronkénti pontkeresés, ezért az M09 hatókörén kívül esik. A
`_densify_segments` és az egzakt topológiai predikátumok a feladatleírás szerint itt
nem optimalizálhatók.

**GATE-2:** helyesség **PASS**; teljesítmény **PASS** a célzott (sűrű, sok szigetes)
terhelésen, a valós STL-eken semleges.

## Záró ellenőrzés · szubnormális `r²` (M09 FINAL CHECK, 2026-11-29)

**Eset:** `u = nextafter(0, 1)`, `a = √u`, `r = 0,72·a`; `current = (0,85·a, 0)`,
`support = (2,05·a, 0)`, mindkettő 200-szor ismételve (40 000 pár ≥ `2^15`, tehát az
elosztó a rácsot választja).

**Reprodukció a tényleges kernelen (javítás előtt):**

- `fl(r²) = 5e-324` (szubnormális), `fl(Δx²) = fl(1,44·u) = 5e-324 ≤ fl(r²)`, tehát a
  pár elfogadott, bár a valós távolság `1,2·a > r`;
- cellaindexek: `floor(0,85a / 0,9a) = 0`, `floor(2,05a / 0,9a) = 2`, a különbség 2;
- teljes keresés `1,0`; `SupportGrid` (`mode = 'grid'`) és az elosztó `0,0`.
  **Megerősítve.**

**Ok:** a teljességi bizonyítás relatív hibakorlátot használt; szubnormális `fl(r²)`
esetén a kerekítés abszolút, így a korlát nem áll.

**Javítás** ([point_grid.py](../../versions/v2.0.12/source/core/slicing/point_grid.py)):

- `RADIUS` visszaesés, ha `fl(r²) < float64.tiny` (eddig: `≤ 0`);
- a bizonyítás kiegészítve a normális `r²` feltétellel (lásd GATE-1).

**Elérhetőség:** a szeletelő mindkét hívója (`_align_second_layer`,
`measure_layer_overlap`) `max(line_width, 1e-6)` sugarat ad át, így ott `r² ≥ 1e-12`,
a feltétel régen és most is igaz, az út változatlan. A hiba csak a `point_grid`
közvetlen API-ján (`coverage`, `SupportGrid`) volt elérhető. Ezért a korábbi
orákulum-, lekérdezés- és benchmark-bizonyíték érvényes; a fájlokat nem írtam felül
(`bench.json` és `bench_real.json` hash-e változatlan).

**Új tesztek** (`KernelTest`):

- `test_subnormal_squared_radius_falls_back`: a fenti eset; `mode = 'exhaustive'`,
  `reason = 'RADIUS'`, `SupportGrid`, elosztó és `slicer._point_coverage_xy` is `1,0`.
  A régi feltétellel (`_TINY = 5e-324`) futtatva **elbukik** (`'grid' != 'exhaustive'`),
  a javítással átmegy.
- `test_smallest_normal_squared_radius_keeps_grid_exact`: `r = 2^-511` (`r² = tiny`
  pontosan) még rács, `nextafter(r, 0)` már `RADIUS`; 12 sugár × 2 szórás (köztük
  szubnormális `Δx²`), 200×200 pont, a maszk egyezik a független kiértékeléssel.

**Célzott tesztpolitika:** csak az M09 tesztfájl és a közvetlenül érintett igazítási
tesztek futottak:

| Teszt | Eredmény |
|---|---|
| `tests/test_point_grid.py` (közvetlenül, 16 teszt) | 16/16 OK, kilépési kód 0 |
| `tests.test_point_grid` (`discover`-burkoló, friss interpreter) | 1/1 OK |
| `test_csv_pipeline.TestCsvPipeline.test_second_layer_alignment_reports_overlap` | OK |
| `test_csv_pipeline.TestCsvPipeline.test_second_layer_tool_axis_has_fixed_tilt` | OK |
| `test_extrusion_math.GeneratorIntegrationTests.test_models_change_only_the_material` (`return_alignment`) | OK |

Az aktív forrás ellenőrizve: `core.slicer` a `versions/v2.0.12/source` alól töltődött,
`point_grid._TINY = 2,2250738585072014e-308`.

**Kifejezetten elhalasztva:** minden más (lásd GATE-3), GUI/render nélkül.

## GATE-3 · Regresszió

**A teljes regresszió nem futott** (felhasználói döntés, 2026-11-29; a záró ellenőrzés
célzott tesztpolitikája szerint). Függőben:

- a célzott M01–08 tesztfájlok: `test_planar_layer_height`,
  `test_planar_contour_topology`, `test_model_identity`, `test_slice_cache_identity`,
  `test_planar_infill`, `test_extrusion_math` (egy metódus kivételével),
  `test_seam_selection`, `test_triangle_index`;
- az öt csomag: `pipeline`, `machine`, `learning`, `gui`, `render`. A MATH-08 után
  165 / 325 / 133 / 84 / 6 teszt volt. A pipeline várhatóan 166 lesz, a MATH-09
  burkolójával. Ezek **nem mért** számok.

Futtatandó parancsok (előre és utólag manifeszt-hash):

```sh
.venv-dev/bin/python -B tests/test_<MATH-01…09>.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render
```

**Ami lefutott:**

- `tests/test_point_grid.py`: 16/16 OK és a burkoló 1/1 (a javítás után);
- a 3 közvetlenül érintett igazítási teszt: OK (lásd a záró ellenőrzést);
- `git diff --check`: 0-s kilépési kód; az új fájlokban nincs sorvégi szóköz;
- `git diff --name-only 866fd3f`: csak a riport, a `check.md`, a `check1.md`, a
  `task_math_09.py` és a `slicer.py`. A `core/machine/`, a többi `core/slicing/`
  modul és a követett `headless_results/` diffje üres. Az archívumok érintetlenek.

**Környezet:** Python 3.9.6, macOS 12.7.6 x86_64, 4 logikai mag, numpy (`.venv-dev`).

**SHA-256 a riport idején:**

| Fájl | SHA-256 |
|---|---|
| `core/slicing/point_grid.py` | `3271a4fc8350063ff4023009cbc3a3232c6c736a03fdacd86896c44cd92ae6d8` (a mérések idején: `e499b06f…`) |
| `core/slicer.py` | `0ea1fd8a165dc142c7a6b721ecb4c50b2da3c54d38644731307b9d4b9ac3aede` |
| `tests/test_point_grid.py` | `f0c0fcf807f78a0b22157c28dbadd45e26082ff316312d153685bbce22dfa18e` |
| `scripts/task_math_09.py` | `52fe797dc8e9118bf9355b40a3c52aa89712556784ba028f78f2f55ef8be645e` |
| `oracle_baseline.json` | `218e646f3ffbdfcc296838fdad969852536f657ea8b75e021ef7e609e7a2af3c` |
| `oracle_new.json` | `f9aeb7dc0d42d992b00648b212673327dcc559ac9b0b0e2440ff5039ee6a250d` |
| `compare.json` | `d04f8fff390466c0657147895b6e711bea89b6e6e5b6e6bc8ff8e7cfab334a78` |
| `queries.json` | `a18c5538f91f3e9caaeee4198b29e7a24d1ea66f459c093f11483f14ad77e4c1` |
| `bench.json` | `0bdc87ccc3bfcbb76d5b3b1fd9f3f0b1d17f08cd66fe3f37249a3c59fad3a16a` |
| `bench_real.json` | `3e888967ddfe37fe239098b7c9109baa304af2f1ce729533e76523b1e8ac207c` |

**Futtatott parancsok** (mind 0-s kilépési kóddal; `<m08>` = a `math-01-08` kibontott
fája):

```sh
git archive math-01-08 | tar -x -C <m08>
.venv-dev/bin/python -B scripts/task_math_09.py oracle --root <m08> --out headless_results/task_math_09/oracle_baseline.json
.venv-dev/bin/python -B scripts/task_math_09.py oracle --out headless_results/task_math_09/oracle_new.json
.venv-dev/bin/python -B scripts/task_math_09.py compare headless_results/task_math_09/oracle_baseline.json headless_results/task_math_09/oracle_new.json
.venv-dev/bin/python -B scripts/task_math_09.py queries
.venv-dev/bin/python -B scripts/task_math_09.py bench --base <m08> --rounds 6
.venv-dev/bin/python -B scripts/task_math_09.py bench --base <m08> --rounds 8 --model 'box proba_20x20x5.stl' --model demo_torus.stl --model 'definy test.stl' --model 'cylinder 2000 sections (dense layer)' --out bench_real.json
.venv-dev/bin/python -B tests/test_point_grid.py -v
.venv-dev/bin/python -B -m unittest tests.test_point_grid -v
.venv-dev/bin/python -B -c '…TestCsvPipeline(test_second_layer_alignment_reports_overlap, test_second_layer_tool_axis_has_fixed_tilt)…'
.venv-dev/bin/python -B tests/test_extrusion_math.py -v GeneratorIntegrationTests.test_models_change_only_the_material
git diff --check
```

**GATE-3: függőben** (regresszió nem futott).

## Kapuk

- [x] GATE-0 · Kiinduló hiba és reprodukció: PASS
- [x] GATE-1 · Matematikai szerződés és invariánsok: PASS
- [x] GATE-2 · Integrációs és diagnosztikai ellenőrzés: helyesség PASS, teljesítmény
  PASS a célzott terhelésen
- [ ] GATE-3 · Regresszió, teljesítmény és kompatibilitás: **függőben** (regressziós
  tesztek nem futottak, felhasználói döntés)

## Módosított fájlok (`math-01-08`-hoz képest)

- [point_grid.py](../../versions/v2.0.12/source/core/slicing/point_grid.py) (új):
  `SupportGrid`, `coverage`, `coverage_exhaustive` (referencia/orákulum).
- [slicer.py](../../versions/v2.0.12/source/core/slicer.py): import és a
  `_point_coverage_xy` törzse (a `point_grid.coverage`-t hívja).
- [test_point_grid.py](../../tests/test_point_grid.py) (új): 16 teszt és a burkoló.
- [task_math_09.py](../../scripts/task_math_09.py): a sablon helyett `oracle`,
  `compare`, `queries`, `bench`.
- `headless_results/task_math_09/` (új): `baseline_state.txt`, `oracle_baseline.json`,
  `oracle_new.json`, `compare.json`, `queries.json`, `bench.json`, `bench_real.json`.
- Ez a riport, valamint a [check.md](logics/check.md) és a
  [check1.md](logics/check1.md): a M07/M08 `VERSIONED` sora és az M09 állapotsora.

A `calibration.py`, a profilok, a kinematika, az EVOLVE- és VIS-modulok, az extrudálás
alapértéke és a követett `headless_results/` változatlan.

## Korlátok

1. **G3 függőben.** A célzott M01–08 tesztek és az öt csomag nem futott; csak az M09
   tesztfájl és a 3 közvetlenül érintett igazítási teszt. Az M09 addig nem zárható le;
   a helyességet a G2 bitazonos orákuluma és a 16 célzott teszt igazolja.
2. **A valós STL-eken nincs nyereség.** A lekérdezések `2^15` pár alatt maradnak, ezért
   a régi út fut. A nyereség csak sűrű vagy sok szigetből álló első rétegen jelentkezik.
3. **Memória:**
   - a hengeren mért csúcs +6,2 MB;
   - elméleti felső korlát `max_pairs = 2^21` pár darabonként, ami becsülten ~80 B/pár,
     azaz ~170 MB ideiglenes memória, de csak nagyon sűrű cellákban;
   - a korlát csökkentése külön változtatás lenne.
4. **Hatókör:** csak a fix sugarú létezési lekérdezés került rácsra. A legközelebbi-pont
   keresések (varrat, lerakás) lineárisak, ezeket nem érintettem.
5. **Maradó szűk keresztmetszetek:** ezek nem M09-hatókörök, külön feladatot
   javaslok rájuk:
   - `_apply_triangle_tool_axes`;
   - az eltolásjelöltenkénti `PathPoint`-másolás az `_align_second_layer`-ben;
   - a `connect_segments` egzakt predikátumai;
   - a `_densify_segments`.
6. **Mérési zaj:** a fő mérés alatt párhuzamos terhelés volt, ezért a valós STL-eket
   kontrollméréssel ellenőriztem. A szigetes RSS-mérés kimaradt.
7. **`GRID_MIN_PAIRS`** a mért fordulóponton alapul, és gépfüggő. Mindkét út bitazonos,
   így csak az időt befolyásolja.

## Gráfállapot

- **M07:** planáris `VERIFIED`; EVOLVE/VIS integráció `PARTIAL` (`SEAM-SYNC-01`
  `PLANNED`); `VERSIONED` (`math-01-08` → `866fd3f`). Változatlan.
- **M08:** helyesség `VERIFIED`, teljesítmény `PARTIAL`; `VERSIONED` (`math-01-08` →
  `866fd3f`). Változatlan.
- **M09:** **`PARTIAL`**: a helyesség `VERIFIED` (G2), a teljesítmény a célzott
  terhelésen igazolt, a G3 regresszió függőben. Nem `VERSIONED` (nincs commit/tag).
- **M10:** nem indult.

## Utólagos G3-lezárás (TASK-MATH-16, 2026-11-29)

A fenti szöveg az M09 akkori, történeti állapota, változatlanul.

A függőben hagyott G3 motor-oldali része a TASK-MATH-16 nagy regressziójával zárult
le. A futás a mostani forráson, egyszer történt:

```sh
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning
```

**Eredmény:**

| Készlet | Tesztek | Eredmény |
|---|---:|---|
| pipeline | 174 | OK |
| machine | 325 | OK |
| learning | 133 | OK |

0 kihagyás, kilépési kód 0, 852 s.

**Lefedett szerződések:**

- az M01–08 célzott tesztfájlok, burkolókon át;
- `tests/test_point_grid.py` (16 teszt): a szubnormális `r²` javítás és az explicit
  legacy/`exhaustive` visszaesés;
- az M11B geometria-megőrző alapértelmezés.

**Új állapot:** `VERIFIED` (motor).

**Nem futott:**

- a terv szerinti `gui` és `render` csomag `NOT_RUN` (indoklás a
  [TASK-MATH-16 riportban](TASK-MATH-16_REPORT.md));
- a régi benchmark nem futott újra.

**Bizonyíték:** `headless_results/task_math_16/regression.log` és `regression_summary.json`.
