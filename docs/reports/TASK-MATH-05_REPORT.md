# TASK-MATH-05 · Lyukhelyes infill és poligonmetszési matematika

## Kiinduló állapot és audit

A munka az `evolve-03` ág v2.0.12 munkamappájában történt, a TASK-MATH-01–04
módosításaival együtt. A HEAD `fa517ef`, commit nem készült.

| Elem | Korábbi működés |
|---|---|
| `slicer._infill_lines()` | Egyetlen közvetlen hívója a `generate_planar_segments()`. Közvetett hívók: a learning (`test_learning_db`), a gépi (`test_path_point_evaluator`), a CSV-, topológia-, STL- és MATH-01/02 tesztek. A függvény minden kontúrt **külön** töltött ki. Minden egyenesen csak az adott kontúr metszéspontjait párosította. A külső kontúr kitöltése így áthaladt a lyukakon, és minden lyuk és sziget saját kitöltést is kapott. A margó a pásztázási tartomány két szélén (közös befoglaló téglalap) és a metszéspárok végein, az egyenes mentén csökkentett `c` értékkel érvényesült |
| `generate_planar_segments()` | Rétegenként `_slice_contours` → `connect_segments(preserve_order=True)` (MATH-02), majd a kerületek és az `_infill_lines` kitöltése. `V = L·w·h_actual` (MATH-01) |
| `calibration.generate_mesh_raster_segments()` | Saját `_section_islands` csoportosítás (külső gyűrű és a közvetlen lyukai). A `_raster_spans` szigetenként páros-páratlan szabállyal metszett, így lyukat nem töltött ki. A margót viszont szintén az egyenes mentén, a metszéspárok végein alkalmazta |
| `planar_contours` (MATH-02) | Validált, diszjunkt gyűrűk. A beágyazási mélységet az `_orient_rings` számolta (befoglaló téglalap, terület, pont-a-poligonban) |

## GATE-0 · Hibareprodukció

A `scripts/task_math_05.py gate0 --label baseline` futtatás a módosítás előtt
készült. Kimenete: `headless_results/task_math_05/gate0_baseline.json`. Az analitikus
próbatestek vízzáró, 2 mm magas hasábok; a cellánkénti háromszögelés T-csomópontot nem
tartalmaz. Beállítások: 1 mm-es rétegek, 50% infill, 0,4 mm vonalszélesség, a 0. réteg
97,5%, az 1. réteg 90°-kal elforgatva.

**Független ellenőrző.** Bemenete a kimeneti extrudáló infill szakaszok és a réteg
kerülete (vagy az analitikus Ω). A szakaszokat minden határmetszésnél felbontja, és
minden darabot a felezőpontjával osztályoz: anyag, üreg (páros, nullánál nagyobb
mélység), modellen kívül, illetve határon (legfeljebb 1e-6 mm-re ∂Ω-tól). Méri ezen
felül a kollineáris duplikált lefedést és a középvonal ∂Ω-tól mért pontos minimális
távolságát.

| Eset (síkbeli szeletelő) | Infill (mm) | Üregben (mm) | Határon (mm) | Duplikált (mm) | Üregbe rakott térfogat (mm³) | Filament összesen / üregben (mm) | Min. távolság ∂Ω-tól (mm) |
|---|---:|---:|---:|---:|---:|---:|---:|
| A: 10×10, 4×4 lyuk, 0° | 370,000 | 108,000 | 0 | 48,000 | 43,20 | 61,53 / 17,96 | 0 |
| A, 30° | 373,146 | 103,092 | 0 | 43,840 | 41,24 | 62,05 / 17,14 | 0 |
| B: 20×20, 10×10 üreg, 4×4 sziget, 0° | 1770,800 | 590,400 | 0 | 370,000 | 236,16 | 294,49 / 98,18 | 0 |
| B, 30° | 1769,026 | 580,904 | 0 | 373,567 | 232,36 | 294,19 / 96,60 | 0 |
| C: két különálló négyzet, 0° | 653,200 | 0 | **9,200** | 0 | 0 | 108,63 / 0 | 0 |
| C, 30° | 658,805 | 0 | 0 | 0 | 0 | 109,56 / 0 | 0,200 |

| Eset (STL-raszter) | Infill (mm) | Üregben | Határon (mm) | Min. távolság (mm) |
|---|---:|---:|---:|---:|
| A, 0° | 172,800 | 0 | **8,000** | 0 |
| A / B / C, 30° | 171,2 / 697,7 / 445,9 | 0 | 0 | **0,200** |
| Hatszög-hasáb (síkbeli, 0°/90°) | – | 0 | 0 | **0,200** (előírt 0,4) |

Reprodukált hibák:

1. **Kitöltés a lyukban és duplikáció.** A síkbeli szeletelő az A-ban 108 mm,
   a B-ben 590 mm extrudáló infillt rakott üregbe. Ebből 48, illetve 370 mm
   kétszer fedett szakasz. A filament 29%-a, illetve 33%-a került az üregbe.
2. **Kitöltés a kerületen.** A C-ben a 90°-os rétegen egy egyenes pontosan az
   x = 10 kontúrélen halad (y = 0,4…9,6). Ok: a pásztázás csak a közös befoglaló
   téglalapon kapott margót, kontúronként nem. A raszter az A-ban a lyuk élén
   halad végig 8 mm-en.
3. **A margó nem merőleges.** Az egyenes mentén mért `c` ferde élnél csak
   `c·|sin θ|` távolságot ad. Ez a hatszögnél és a 30°-os eseteknél 0,2 mm a
   0,4 mm helyett, a gömbnél 0,022 mm.

A végpontok önmagukban egyik esetben sem jeleztek hibát. Az A-ban minden végpont
anyagban volt, a szakasz közepe mégis a lyukon haladt át.

**GATE-0 PASS.**

## GATE-1 · Matematika, topológia, paritás, intervallumok

Új modul: [planar_infill.py](../../versions/v2.0.12/source/core/slicing/planar_infill.py).

**Anyagtartomány.** A réteg összes validált gyűrűjére a páros-páratlan szabály
érvényes: Ω = {p : p páratlan számú gyűrűben van}. A gyűrűk diszjunktak (MATH-02),
ezért ez egyenértékű a beágyazási mélység paritásával: 0 külső határ, 1 üreg,
2 sziget, 3 újabb üreg, tetszőleges mélységig. A mélység és a közvetlen szülő a
MATH-02 szabályából jön. Az `_orient_rings` belső ciklusát változatlan predikátummal
a közös `planar_contours.nesting()` függvénybe emeltem, így nem jött létre
párhuzamos osztályozó. Minden anyagkomponenst a páros mélységű külső gyűrűje
azonosít, ez az infill `island_id`.

**Egyenesek.** L_k = {p : p·n = d0 + k·spacing}. Az egyenescsalád és a
pásztázási keret megegyezik a korábbival: forgatás `angle` szöggel a modell
XY-középpontja körül, `y_k = y_min + c + k·spacing`, legfeljebb `y_max − c`-ig.

**Metszés, fél-nyílt szabály.**
`X_k = sort{ x : (a_y > y_k) ≠ (b_y > y_k) }` az összes gyűrű összes élére.
Ennek következményei:

- A síkra eső csúcsot a két szomszédos él közül pontosan az egyik vagy egyik sem
  számolja.
- Az egyenesen fekvő él soha nem számít.
- Az érintő csúcs nulla vagy két egybeeső metszést ad.

Zárt gyűrűkön |X_k| páros, és I_k = L_k ∩ Ω = ⋃ [X_k[2i], X_k[2i+1]]. Páratlan
darabszám csak numerikus hibából adódhat. Ilyenkor az egyenes nem kap extrúziót
(`odd_parity_lines`, a méréseken 0).

**Margó (Euklideszi szűkítés).** A középvonal az Ω_c = {p ∈ Ω : dist(p, ∂Ω) ≥ c}
halmazban halad. A külső határ befelé húzódik, a lyukak és üregek kerekített
sarokkal bővülnek. Egy él `r`-nél közelebbi pontjai az egyenesen a kapszula
(két végkör és a sáv) és az egyenes metszetei. Ez konvex halmaz, így egyetlen
nyílt intervallum. A darabok az I_k és ezen intervallumok uniójának különbségei.

**Tolerancia.** A sugár `r = max(c − τ, τ)`, ahol τ a kontúr-összevonási
tolerancia (`max(1e-7·modellméret, 1e-8)`). A τ-nál közelebbi koordináták a
kontúrmodellben egy pontot jelentenek. Ezért a csúcson átmenő, élen futó, érintő
vagy τ-n belül haladó középvonal numerikusan eldönthetetlen, és nem kap
extrúziót. A τ-nál nem hosszabb darab elmarad.

**A garancia hatóköre.** A középvonal az Ω_{c−τ} halmazban van. `c = w` mellett
a névleges 2-D szálfoltprint (középvonal ⊕ w/2 sugarú kör) a középsík Ω-jában
marad, legalább w/2 − τ ráhagyással. Ez nem igazolja a 3-D szál térfogatának
elhelyezhetőségét a réteg két lapja között. Ferde falnál a szelet a réteg
középsíkján van (MATH-01). A kerület-algoritmus és a keresztmetszeti modell nem
változott.

**Ellenőrzés.** A [test_planar_infill.py](../../tests/test_planar_infill.py) 20
kötelező és 2 kiegészítő esetet tartalmaz. Minden eset egy implementációtól
független orákulummal is fut:

- minden darab pontos szakasz-határ távolsága legalább `r`;
- a felezőpont Ω-ban van, így a teljes darab Ω-ban van;
- a darab maximális: a vég mögötti pont Ω-n kívül vagy `r`-nél közelebb van;
- az egyenes minden biztosan Ω_c-beli mintapontját lefedi egy darab;
- a darabok nem fedik át egymást.

Analitikus intervallumokat is ellenőriz.

| # | Eset | Ellenőrzött elvárás |
|---|---|---|
| 1 | Négyzet | 10 egyenes, mind `[r, 10 − r]` |
| 2 | Egy lyuk | y = 5: `[r, 3−r]`, `[7+r, 10−r]`. y = 2,8: lekerekített sarok `3 ∓ √(r² − 0,2²)` |
| 3 | Több lyuk | Három darab y = 5-nél, 0,3 rad szög |
| 4 | Sziget az üregben | `[r,5−r]`, `[8+r,12−r]`, `[15+r,20−r]`, sziget-id 0/2/0 |
| 5 | 5 mélység (0–4) | Mélység `[0,1,2,3,4]`, szülők, 5 darab, sziget-id 0/2/4/2/0 |
| 6 | Két külső kontúr | Sziget-id 0/1; a 90°-os régi hibás eset is |
| 7 | Konkáv L | Konkáv sarok körüli kerekítés, ±45° és 1 rad |
| 8 | Konkáv C | y = 5: csak `[r, 3−r]`. 90°-on a nyílás két darabra bont |
| 9 | 64-szögű furat | Minden darab legalább `R_beírt + r` távolságra a középponttól |
| 10 | 0°, 45°, 90°, 37,3° | Orákulum, a 0° és a 90° összhossza egyezik |
| 11 | Csúcson átmenő egyenes | Rombusz: `[−5+√2τ, 5−√2τ]`, érintő csúcsnál üres; L konkáv csúcsa |
| 12 | Élen futó egyenes | y = 0, 10: üres. A lyuk élén csak a két oldalsó darab |
| 13 | Keskeny anyag | 0,79 mm: üres, 0,81 mm: egy darab. `c = 0` és vastagság < 2τ: üres |
| 14 | Keskeny üreg | 0,2 mm-es rés, a rés környezetében nincs áthaladó darab |
| 15 | Nagy koordináta | 10⁶ eltolás, darabok ±1e-8 mm-en belül |
| 16 | Fordított irány | Bármely irány-kombináció azonos darabokat ad |
| 17 | Átrendezett kontúrok | Azonos darabok, sziget-id konzisztens átcímkézéssel |
| 18 | Üres tartomány | Üres lista, vékony keret szeletelve sem ad infillt |
| 19 | Részleges utolsó réteg | `h = 0,1`, minden infill: `ΔE = L·w·h/A`. Nincs E-ugrás. Travel: `extruding = False`, `E = 0` |
| 20 | Hibás kontúr | Masni, átfedő, érintkező, degenerált: `ContourTopologyError`. NaN: `ValueError`. A snakes STL továbbra is hibát ad |
| + | Hasáb lyukkal és szigettel | Minden infill a kerülettől legalább `r`-re, anyagban |
| + | Statisztika | Sziget-szám, mélység, darabszám, paritás |

**GATE-1 PASS.**

## GATE-2 · STL, extrúzió és travel

A `scripts/task_math_05.py stl` (kimenet: `headless_results/task_math_05/stl_audit.json`)
ugyanazokkal a beállításokkal futtatta mindkét generátort a régi (verbatim
visszahelyezett) és az új kóddal. Beállítások: 30% infill, 20° szög,
`include_travel=True`. Az ellenőrző ugyanaz, mint a GATE-0-ban.

| STL (síkbeli) | Régi infill / üregben / duplikált (mm) | Régi üregbe rakott térfogat (mm³) | Régi min. távolság | Új infill (mm) | Új üregben, határon, duplikált | Új min. távolság |
|---|---|---:|---:|---:|---|---:|
| automatic_follow_cube.stl | 420,6 / 0 / 0 | 0 | 0,137 | 394,5 | 0 | 0,399999 |
| proba_20x20x5.stl | 3488,2 / 0 / 0 | 0 | 0,137 | 3388,4 | 0 | 0,399998 |
| demo_torus.stl | 393 108 / **225 390** / **111 765** | **45 078** | 0 | 163 085 | 0 | 0,399990 |
| modellsphere.stl | 191 468 / 0 / 0 | 0 | 0,022 | 189 961 | 0 | 0,399990 |
| Generált furatos hasáb (A) | 324,6 / **89,1** / **38,2** | **35,65** | 0 | 196,4 | 0 | 0,399999 |
| Generált, 0–4 mélységű szigetek | 6021 / **2868** / **3249** | **1147** | 0 | 1266 | 0 | 0,399997 |

A raszterben a régi kód sem rakott üregbe anyagot. Az új kód a régi 0,137 /
0,137 / 0,022 / 0,022 / 0,137 / 0,137 mm-es minimális margót mindenhol
0,4 mm − τ-ra emeli, és a modellen kívüli, határon futó és duplikált hossz
mindenütt 0.

**Lyuk nélküli modellek.** Az alapértelmezett 0°/90° beállítással a kocka és a
proba darabszáma (58, 237), sorrendje és szigetazonosítója változatlan. A
végpontok pontosan τ-val (1e-6, illetve 2e-6 mm) mozdultak, ΔE relatív változása
+2·10⁻⁷. A kerületek bitre azonosak. A gömbnél 1995 → 1945 darab, ΔE −0,82%: a
régi kód az íves határ közelében 0,022 mm-re megközelítette a kerületet. A 20°-os
szögnél a kocka és a proba hossza 6,2%, illetve 2,9%-kal csökken, mert a régi margó
ott csak `0,4·sin 20° = 0,137` mm volt. Minden eltérés az új szerződés (dist ≥ c − τ)
közvetlen következménye.

**Extrúzió és travel.** `V_i = L_i·w·h_actual`, `ΔE_i = V_i / A_filament`
változatlan, és a MATH-01 tényleges rétegvastagságát használja (19. teszt,
h = 0,1 mm-es utolsó rétegen is). Egy egyenes üregek által szétvágott darabjai
külön extrudáló szegmensek, közöttük nincs E-növekmény. Az ellenőrzött STL-futásokban
az extrudáló szegmenshatárokon 0 E-ugrás volt, és 0 travel extrudált.
`include_travel=True` esetén az összekötés `travel` típusú, `motion_type = 'TRAVEL'`,
`extruding = False`, `E = 0`. Ezek az utazások nincsenek ütközésmentesnek jelölve,
az ütközés- és pályavalidáció nem változott.

**`definy test snakes.stl`.** A régi és az új kód is `ContourTopologyError`
(`ZERO_LENGTH_EDGE`, 18. réteg) hibát ad. A hibás geometriát nem kerültük meg.

**GATE-2 PASS.**

## GATE-3 · Regresszió, teljesítmény, kompatibilitás

### Tesztek

| Ellenőrzés | Eredmény |
|---|---:|
| TASK-MATH-05 új tesztek (`test_planar_infill.py`) | 22/22 |
| TASK-MATH-01 (`test_planar_layer_height.py`) | 14/14 |
| TASK-MATH-02 (`test_planar_contour_topology.py`) | 28/28 |
| TASK-MATH-03 (`test_model_identity.py`) | 29/29 |
| TASK-MATH-04 (`test_slice_cache_identity.py`) | 18/18 |
| Pipeline-csomag (161 korábbi + 1 új burkoló) | 162/162 |
| Machine-csomag (benne a 3 raszterteszt) | 325/325 |
| Learning-csomag | 133/133 |
| GUI-csomag, offscreen Qt | 84/84 |
| Render-csomag | 6/6 |
| `git diff --check` | hibátlan |

Az öt csomag kilépési kódja 0, kihagyott teszt nem volt. Meglévő teszt nem
módosult. A MATH-02 `_orient_rings` kimenete a teljes MATH-02 tesztsorral
igazoltan változatlan.

Futtatott parancsok:

```sh
.venv-dev/bin/python -B scripts/task_math_05.py gate0 --label baseline   # a módosítás előtt
.venv-dev/bin/python -B scripts/task_math_05.py gate0 --label fixed
.venv-dev/bin/python -B scripts/task_math_05.py stl
.venv-dev/bin/python -B scripts/task_math_05.py bench
.venv-dev/bin/python -B tests/test_planar_infill.py -v
.venv-dev/bin/python -B tests/test_planar_layer_height.py -v
.venv-dev/bin/python -B tests/test_planar_contour_topology.py -v
.venv-dev/bin/python -B tests/test_model_identity.py -v
.venv-dev/bin/python -B tests/test_slice_cache_identity.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render
git diff --check
```

### Teljesítmény

A mérési környezet Intel macOS 12.7.6, CPython 3.9.6 és NumPy 1.26.4. A
`generate_planar_segments` alapértelmezett szögekkel (0°/90°), 20% infillel és
0,4 mm vonalszélességgel futott. Az infill-idő az `_infill_lines` hívások összege,
a teljes idő a teljes szeletelésé (sűrítéssel együtt). A memória a
`tracemalloc` csúcsa egy teljes szeletelés alatt. A nyers adat a
`headless_results/task_math_05/bench.json`.

| Modell | Lap / réteg | Infill-idő régi → új (s) | Teljes idő régi → új (s) | Darab régi → új | Infillhossz régi → új (mm) | Térfogat régi → új (mm³) | Csúcsmemória régi → új (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| automatic_follow_cube.stl | 12 / 8 | 0,002 → 0,018 | 0,10 → 0,13 | 58 → 58 | 533,6 → 533,6 | 53,4 → 53,4 | 1,5 → 1,5 |
| Generált, 0–4 mélység | 396 / 20 | 0,189 → 0,162 | 4,06 → 2,07 | 1073 → 1073 | 22 740 → 5 437 | 2 274 → 544 | 49,9 → 22,3 |
| demo_torus.stl | 2 048 / 48 | 0,628 → 0,790 | 25,80 → 12,97 | 4140 → 4102 | 269 957 → 109 544 | 53 991 → 21 909 | 476,6 → 219,9 |
| modellsphere.stl | 960 / 100 | 0,498 → 1,137 | 23,60 → 24,39 | 3926 → 3826 | 254 506 → 252 454 | 101 802 → 100 982 | 451,7 → 448,3 |
| Ikoszféra s5, generált | 20 480 / 60 | 0,759 → 0,437 | 7,75 → 7,54 | 1439 → 1418 | 55 582 → 54 719 | 22 233 → 21 888 | 107,0 → 105,6 |

Metszési műveletek (új algoritmus, összesen):

| Modell | Egyenes | Él-teszt (= metszés) | Kapszula-teszt | Anyagintervallum | Darab | Páratlan paritás | Max. mélység |
|---|---:|---:|---:|---:|---:|---:|---:|
| cube | 58 | 116 | 125 | 58 | 58 | 0 | 0 |
| nested | 357 | 2 146 | 2 852 | 1 073 | 1 073 | 0 | 4 |
| torus | 2 538 | 8 286 | 10 686 | 4 143 | 4 102 | 0 | 1 |
| sphere | 3 926 | 7 852 | 10 360 | 3 926 | 3 826 | 0 | 0 |
| ikoszféra s5 | 1 439 | 2 878 | 9 958 | 1 439 | 1 418 | 0 | 0 |

Az él-tesztek száma a rendezett élekből `searchsorted`-del választott jelöltekre
korlátozódik. Az ikoszféra 17 416 élét a teljes futás csak 2 878 él-teszttel
érintette (a régi kód egyenesenként minden élt bejárt). Lyukas modelleken a
teljes szeletelés a felére gyorsult, mert nincs üregbeli és duplikált pálya. A
lyuk nélküli kis modelleken az infill-lépés numpy-állandó költsége miatt lassabb,
a gömbnél 0,64 s többlet a 24 s teljes időből (2,7%).

**Komplexitás.** Jelölések: E a réteg éleinek száma, R a gyűrűk száma, V̄ az átlagos
gyűrűméret, K az egyenesek száma, m_k a k-adik egyenes jelölt éleinek száma
(y-kiterjedésük ±r-rel lefedi az egyenest). A felépítés rétegenként egyszer
történik: forgatás, élek y szerinti rendezése O(E log E), mélységek a MATH-02
szabállyal O(R²·V̄) legrosszabb esetben. Egyenesenként a költség
O(log E + m_k log m_k), vektorizált numpy-val, a poligonhalmaz újraépítése
nélkül. A tár O(E + kimenet). A régi algoritmus egyenesenként és kontúronként
Python-ciklusban járta be az összes élt: O(K·E) Python-művelet, kontúronként
független paritással.

**GATE-3 PASS.**

## Kapuk

| Kapu | Állapot |
|---|---|
| GATE-0 · Hibás lyukkitöltés reprodukciója | PASS |
| GATE-1 · Topológia, paritás, intervallumok, invariánsok | PASS |
| GATE-2 · STL, extrúzió, travel | PASS |
| GATE-3 · Regresszió, teljesítmény, MATH-01–04 | PASS |

## Módosított fájlok

- [planar_infill.py](../../versions/v2.0.12/source/core/slicing/planar_infill.py) (új) ·
  `ScanRegion`, `infill_lines`, `validate_rings`.
- [slicer.py](../../versions/v2.0.12/source/core/slicer.py) · Az `_infill_lines`
  az új modulra delegál. A szignatúra megmaradt, opcionális `validate` és `stats`
  paraméterrel bővült.
- [planar_contours.py](../../versions/v2.0.12/source/core/slicing/planar_contours.py) ·
  A beágyazási predikátum közös `nesting()` függvénybe emelve. Az `_orient_rings`
  eredménye változatlan.
- [calibration.py](../../versions/v2.0.12/source/core/machine/calibration.py) ·
  A `_raster_spans` a közös `ScanRegion`-t használja. A sorok helye és a kígyózó
  sorrend változatlan.
- Új tesztek: [test_planar_infill.py](../../tests/test_planar_infill.py). Szkript:
  [task_math_05.py](../../scripts/task_math_05.py). Mérési kimenetek a
  `headless_results/task_math_05/` mappában.

Nem változott a MATH-01 rétegszámítás, a MATH-02 kontúrképzés, a MATH-03
modellazonosság és a MATH-04 cache. Szintén változatlan a keresztmetszeti modell,
a kerület-algoritmus, a gépprofil, a kinematika, az ütközésvizsgálat, az EVOLVE,
a PATH-BRIDGE, a PATH-POST, a GUI és minden archivált bizonyíték. Új függőség és
G-code nem készült. A projektben nincs poligonoffset-könyvtár (shapely,
pyclipper); a pontos szűkítés egyenesenként, kapszulametszéssel készül, ehhez
nincs rá szükség.

## Fennmaradó korlátok

- **2-D garancia.** A garancia a középvonalra és a középsík névleges 2-D
  foltjára vonatkozik, nem a 3-D szálra. Lejtős falnál a réteg alsó vagy felső
  lapján az anyagtartomány kisebb lehet.
- **A kerület középvonala a határon fut.** A kerület szála a modellen kívülre is
  kinyúlik. Ez a perimeter-algoritmus jelenlegi működése, nem e feladat része.
- **A 2. réteg igazítása.** Az `_align_second_layer` eltolása a kerületet és az
  infillt együtt mozgatja. A garancia az eltolt kontúrhoz képest érvényes, a
  háló valódi metszetéhez képest nem.
- **Eldönthetetlen sáv.** A τ-n belül futó középvonal nem kap extrúziót, a margó
  τ-val (≤ 1e-7·modellméret) kisebb a névlegesnél.
- **Teljesítmény kis modelleken.** A numpy egyenesenként kb. 0,1–0,3 ms
  állandó költséget ad. Lyuk nélküli kis modellen az infill-lépés lassabb lehet
  a réginél, a teljes szeletelési időnek azonban kis része.
- **A travel nincs igazolva.** A travel egyenes vonalú és nincs
  ütközésmentesnek igazolva. Üreg felett is áthaladhat, de extrúzió nélkül.
