# TASK-MATH-12 · Adaptív numerikus integrálás

**Állapot:**

- A kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29).
- Az aktív bekötés `PLANNED`: az aktív kódban nincs valós, változó integrandusú
  fogyasztó.
- Nincs commit és tag, nem `VERSIONED`. A `NOT_QUALIFIED` változatlan.

**Eredmény röviden:**

- **Új önálló modul:**
  [adaptive_integration.py](../../versions/v2.0.12/source/core/slicing/adaptive_integration.py)
  (`ADAPTIVE_SIMPSON_V1`).
  - Globális adaptív Simpson-szabály Richardson-extrapolációval. Determinisztikus, új
    függőség nélkül.
  - Skalár függvények: `integrate`, `integrate_piecewise`. Pályafüggvények:
    `curve_length`, `bead_volume`, `bead_material`.
- **Az élő alapértelmezés bitre változatlan.** Egyetlen aktív modul sem importálja a
  kernelt. A `slicer.py` és az `extrusion_math.py` hash-e a bázisé. Az egyenes, állandó
  keresztmetszetű szakaszok az M06 egzakt `A·L` útján maradnak.
- **Analitikus esetek:** `rel_tol = 1e-10` mellett a sima esetek legnagyobb tényleges
  relatív hibája 1,8e-12, a tanh-rámpánál. Töréspont nélküli törésnél 1,9e-11, ezt lásd
  lent.
- **A hibabecslés nem korlát:**
  - Egy ismeretlen helyű keskeny csúcs teljesen kimaradhat: 5 kiértékelés, érték 0,
    becslés 0.
  - Meredek átmenetnél laza tűrésnél alulbecsül: rel 1e-3-nál a becslés 9,7e-5, a
    tényleges hiba 2,4e-3.
- **Egyenletes felosztással összevetve:**
  - Azonos szabállyal, sima integrandusnál az egyenletes felosztás ugyanannyi vagy
    kevesebb kiértékeléssel éri el a pontosságot.
  - Az adaptivitás a lokális átmenetnél nyer: 45 vs 537, illetve 265 vs 1281
    kiértékelés.

## GATE-0 · Audit

### Kiinduló állapot

- `HEAD` = `866fd3f` (`math-01-08`), plusz a nem commitolt M09–M11B munkafa. Reset nem
  történt, a felhasználói változtatások érintetlenek.
- Rögzítés az implementáció előtt:
  [baseline_state.txt](../../headless_results/task_math_12/baseline_state.txt). Tartalma:
  teljes `git status`, 19 fájl hash-e, és annak igazolása, hogy az új fájlok még nem
  léteztek.
- `slicer.py` = `22e9d3ebceb620b0…`, ez az M11B állapota.

### Az M11B alapállapot ellenőrzése

- **Igazítás:** az aktív importból `ALIGNMENT_POLICIES = ('GEOMETRY_PRESERVING_V1',
  'LEGACY_VERTEX_SHIFT_V0')`, az alapértelmezés `GEOMETRY_PRESERVING_V1` (nulla
  modellkeretbeli eltolás).
- **Újrahasznosított friss M11B bizonyíték:**
  - [geometry.json](../../headless_results/task_math_11b/geometry.json): ALL_OK 18/18;
  - [legacy_compare.json](../../headless_results/task_math_11b/legacy_compare.json):
    ALL_EQUAL 18/18;
  - `ARC_LENGTH_SEGMENT_COVERAGE_V1` diagnosztika.
- **Az M10/M11 eltolási konfliktus** csak a geometria-megőrző úton oldódott fel; a
  legacy továbbra is megsértheti az insetet.
- **Változatlan maradt:**
  - a `BOUNDARY_V0` alapértelmezés, az inset opt-in;
  - az M10 korlátai;
  - az M09 elhalasztott regressziója.
- A kvadratúrából semmilyen geometriai vagy fizikai biztonsági következtetés nem
  vonható le.

### Az M11B alapértelmezés-váltás után még nem futtatott esetek

A hívási helyeket a forrásban azonosítottam: a `small_stl_segments()` segédet
(6×6×1-es doboz, `generate_planar_segments`) hívó teszteket kerestem. Aktív import:
`versions/v2.0.12/source/core`.

| Eset | Eredmény |
|---|---|
| `core.machine.test_path_point_evaluator.MachineStateIsolationTests.test_evaluations_do_not_change_machine_or_world` | OK |
| `core.machine.test_path_point_evaluator.StlIntegrationTests.test_motion_type_filters` | OK |
| `core.machine.test_path_point_evaluator.StlIntegrationTests.test_slicer_output_is_unchanged_and_metadata_preserved` | OK |
| `core.learning.test_learning_db.StlPathTests.test_stl_path_points_saved_with_metadata_and_states` | OK |

**4/4 OK, 19,3 s.** Hiba nem volt, így az M12-munka indulhatott. A többi
gép- és tanulóteszt nem hívja a planáris generátort, ezért nem futott.

### Meglévő integrálás, ívhossz és E/térfogat az aktív forrásban

| Hely | Mennyiség | Integrandus | Ítélet |
|---|---|---|---|
| `slicer.generate_planar_segments` (`slicer.py:881`) | ΔE szakaszonként | Állandó `A`, egyenes szakasz | Egzakt (`CrossSection.filament_mm`, M06); marad |
| `calibration.generate_mesh_raster_segments` (`calibration.py:285`) | ΔE szakaszonként | Állandó `A`, egyenes szakasz | Egzakt; marad |
| `deposition_process.evaluate_deposition_segment` (`:237`) | `V = w · mean(h) · L` | Affin `h` egyenes szakaszon | Egzakt (a középérték lineárisra pontos); marad |
| `deposition_path` (`:788`, `:797`) | `E(s)` felhalmozása | Szakaszonkénti `filament_mm` | Változó magasságnál `VARIABLE_HEIGHT_BEAD_UNRESOLVED` (hibát jelez, nem számol); nem érintett |
| `slicer.layer_support` (M11B) | Ívhossz-lefedettség | Egyenes szakaszok | Analitikus intervallumok, nem kvadratúra |
| `motion_bound` (GEOM_BOUND_V2) | `∫ max‖c′‖` felső korlát | Kinematikai sarokpálya | Intervallum-aritmetikás, **bizonyított** korlát. Biztonsági tanúsítvány, kvadratúrával nem helyettesíthető; nem érintett |
| `motion_transition` (`arc_safety`) | Ív/húr arány | Polyline-mérés | Diagnosztika; nem érintett |

- **Nincs újrahasznosítható kvadratúra-kernel.** Az egyetlen integrál-jellegű kód a
  `motion_bound` intervallumos felső korlátja. Ez más célra készült (bizonyított
  szuprémum), és ütközési logika, ezért tilos hozzányúlni.
- **Nincs valós, változó integrandusú fogyasztó.** Minden kibocsátott pálya egyenes
  szakaszokból áll, szakaszonként állandó (vagy affin) keresztmetszettel, és ezekre
  egzakt képlet van.
- **A jövőbeli fogyasztók:**
  - görbült középvonal (`M18`, `M19`);
  - szakaszon belül változó keresztmetszet (`AI-03`);
  - adaptív pályafelbontás (`M13`).
- **Döntés:** önálló, tesztelt kernel; a bekötés `PLANNED`. Aktív hívót nem
  készítettem.

## GATE-1 · Kernel

### Képletek

Egy `[a, b]` levélintervallum öt csomópontja: `a`, `q1`, `m`, `q3`, `b` (felezőpont és
negyedpontok).

```text
S1 = (b − a)/6 · (f(a) + 4 f(m) + f(b))
S2 = (m − a)/6 · (f(a) + 4 f(q1) + f(m)) + (b − m)/6 · (f(m) + 4 f(q3) + f(b))
érték  = S2 + (S2 − S1)/15          (Richardson; ≤ 5. fokú polinomra egzakt)
becslés = |S2 − S1| / 15            (az S2 klasszikus becslése)
```

- **Lépés:** mindig a legnagyobb becslésű levél feleződik; egyenlőségnél a régebbi
  levél. A felezés az öt meglévő mintát újrahasznosítja, és pontosan 4 újat számol.
- **Leállás:** `Σ becslés ≤ max(abs_tol, rel_tol · |Σ érték|)`, mindkét összeg
  `math.fsum`-mal. A futó összeget a leállás előtt egzakt újraösszegzés erősíti meg.
- **Determinizmus:** rögzített csomópont-kifejezések, sorszámos egyenlőségfeloldás,
  sorrendfüggetlen `fsum`.

**Pályamennyiségek.** `p` mm-ben, `A` mm²-ben, a `t` paraméter egysége a hívóé.

```text
hossz    L = ∫ |p′(t)| dt              (mm)
térfogat V = ∫ A(t) · |p′(t)| dt       (mm³)
filament E = V / A_filament,  A_filament = π d²/4   (mm filament; M06 filament_area_mm2)
```

- `bead_material` a térfogatot integrálja. Az E és a becslése `A_filament`-tel osztva
  adódik, az `abs_tol` mm³-ben értendő.
- A kernelnek nincs travel-fogalma. Travel-re nem hívható: a hívónak kell `E = 0`-n
  tartania, ahogy a meglévő generátorok teszik. Csíkhálót nem épít.

### Skalár szerződés

| Eset | Viselkedés |
|---|---|
| Nem véges vagy nem valós határ (`NaN`, `inf`, `bool`, szöveg) | `INVALID_BOUND` |
| `b − a` túlcsordul | `INTERVAL_TOO_WIDE` |
| `a == b` | 0, kiértékelés nélkül (`ZERO_INTERVAL`) |
| `a > b` | Orientált integrál: `−∫_b^a`, `orientation = −1`. Bitre a fordított előjelű érték |
| Tűrés | `abs_tol ≥ 0`, `0 ≤ rel_tol < 1`, nem lehet mindkettő 0; különben `INVALID_TOLERANCE` |
| Költségkeret | Egész `max_evaluations ≥ 1` (alapértelmezés 20 000) és `0 ≤ max_depth ≤ 2000` (alapértelmezés 50); különben `INVALID_BUDGET` |
| Töréspont | Véges, `[a, b]`-n belüli; rendezve és duplikátum nélkül, a végpontok elhagyva; különben `INVALID_BREAKPOINT`. Minden töréspont egyszer kerül kiértékelésre |
| Nem véges minta | `NONFINITE_SAMPLE` (a `t`-vel) |
| Nem valós minta | `INVALID_SAMPLE` |
| Az integrandus saját kivétele | Változatlanul továbbmegy |
| A költségkeret elfogy | `EVALUATION_BUDGET_EXHAUSTED`; a keretet sosem lépi túl. Diagnosztika: részérték, részbecslés |
| A legrosszabb levél elérte a `max_depth`-et | `DEPTH_LIMIT_REACHED` (diagnosztikával) |
| Lebegőpontosan tovább nem felezhető (nincs 5 szigorúan növő csomópont) | `SUBDIVISION_STAGNATION`; az eleve 1–3 ulp széles intervallumra is |
| Ugrás az integrandus értékében | `integrate_piecewise`: darabonkénti egyoldali függvények, folytonos határokkal; különben `INVALID_PIECES` |

Nem konvergált eredményt a kernel sosem ad vissza értékként.

**Pályaszerződés:**

- `t0 > t1` → `REVERSED_INTERVAL`, mert anyagmennyiség nem lehet negatív.
- `A(t) < 0` → `NEGATIVE_AREA`.
- A derivált nem sorozat, vagy üres → `INVALID_DERIVATIVE`.
- Érvénytelen filamentátmérő → M06 `ExtrusionModelError`.

### Feltételezések és a kimaradó részletek kockázata

- **A becslés nem korlát.** Azt feltételezi, hogy minden levélen `f` sima (kb. négy
  folytonos deriválttal), és az S1, S2 hibája nagyjából 16:1 arányú.
- **Kimaradó részletek:** egy keskeny csúcs vagy egy ismeretlen helyű törés/ugrás a
  kezdeti minták között teljesen kimaradhat, miközben a kernel konvergenciát jelent.
- **A preaszimptotikus tartományban** (meredek átmenet, laza tűrés) a becslés
  alulbecsülhet; a mért példák a G2-ben.
- **Az ismert töréspontokat a hívónak kell átadnia** (törés, darabhatár, ugrás).
- **Kifejezetten tilos** a becslésből ütközési, támasz-, biztonsági vagy
  folyamatminősítési állítást levezetni.

### Változatlan

Hatókörön kívül maradt, és nem változott:

- a rétegelhelyezés és az offset;
- mindkét igazítási policy és a támaszdiagnosztika;
- a szerszámorientáció;
- a gépprofil és a kinematika;
- az ütközési logika;
- az M06 egzakt útja;
- a travel `E = 0`.

M13-munka nem történt.

## GATE-2 · Célzott bizonyíték

Forrás: [evidence.json](../../headless_results/task_math_12/evidence.json), a
[task_math_12.py](../../scripts/task_math_12.py) `evidence` parancsával.

### Analitikus referenciák

`abs_tol = 0`; `rel_tol = 1e-10`, a konstansnál `1e-12`. A törés- és ugráseseteknél
`abs_tol = 1e-12` és `rel_tol = 0`.

| Eset | Egzakt | Becslés | Tényleges hiba | Kiért. |
|---|---:|---:|---:|---:|
| Konstans 3 a `[0, 2]`-n | 6 | 0 | 0 | 5 |
| `t⁵ − 2t⁴ + t` a `[−1, 2]`-n | −1,2 | 1,2e-10 | 6,7e-16 | 989 |
| `sin` a `[0, π]`-n | 2 | 1,9e-10 | 1,1e-14 | 297 |
| Körív, r = 5, 270° (hossz) | 7,5π mm | 0 | 0 | 5 |
| Parabola `(t, t²)`, `t ∈ [0, 2]` (hossz) | √17 + asinh(4)/4 mm | 4,4e-10 | 1,6e-13 | 201 |
| Ciklois, r = 2, egy ív (hossz) | 16 mm | 1,6e-9 | 8,9e-14 | 297 |
| Parabola, `A = 0,08 + 0,02t` (térfogat) | `0,08·L + 0,02·(17^1,5 − 1)/12` mm³ | 4,7e-11 | 1,5e-13 | 185 |
| 5 mm egyenes, tanh-rámpa `A` (k = 200) (térfogat) | 0,48 mm³ | 4,7e-11 | 8,7e-13 | 265 |
| `abs(t − 1/e)`, töréspont `1/e`-nél | (c² + (1 − c)²)/2 | 0 | 0 | 9 |
| ugyanez töréspont nélkül | | 8,5e-13 | **5,2e-12** | 57 |
| Ugrás 1 → 3 `1/e`-nél, `integrate_piecewise` | c + 3(1 − c) | 0 | 0 | 10 |
| ugyanez egy függvényként | | 6,5e-13 | **1,3e-11** | 141 |

- A sima esetekben a becslés mindig fedte a tényleges hibát, többnyire sok
  nagyságrenddel. Az ötödfokú polinom egzakt, a becslése mégis pozitív, ami konzervatív.
- **Töréspont vagy darabolás nélkül** a törés és az ugrás esetén a becslés **nem** fedte
  a tényleges hibát: 5,2e-12, illetve 1,3e-11 az `abs_tol = 1e-12`-vel szemben. Ezért
  kell a töréspontot explicit megadni.
- A tesztek a csavarvonal hosszát is ellenőrzik: `4π·√4,25`, 1e-10-en belül.

### Szigorodó tűrés és a valós igazság

`abs_tol = 0`:

| Eset | `rel_tol` | Becslés | Tényleges hiba | Tényl./becsl. | Kiért. |
|---|---:|---:|---:|---:|---:|
| Parabola hossza | 1e-3 | 2,6e-3 | 8,2e-4 | 0,32 | 5 |
| | 1e-5 | 1,9e-5 | 6,1e-7 | 0,03 | 13 |
| | 1e-7 | 3,9e-7 | 1,1e-8 | 0,03 | 41 |
| | 1e-9 | 4,6e-9 | 1,6e-12 | 3e-4 | 113 |
| | 1e-11 | 4,4e-11 | 3,0e-14 | 7e-4 | 361 |
| | 1e-13 | 4,6e-13 | 0 | 0 | 1169 |
| Tanh-rámpa térfogata | 1e-3 | 9,7e-5 | **2,4e-3** | **25** | 17 |
| | 1e-5 | 2,7e-6 | **5,6e-6** | **2,1** | 33 |
| | 1e-7 | 3,3e-8 | **6,4e-8** | **1,9** | 61 |
| | 1e-9 | 4,6e-10 | 1,4e-10 | 0,30 | 161 |
| | 1e-11 | 4,6e-12 | 6,2e-14 | 0,014 | 461 |
| | 1e-13 | 4,8e-14 | 1,7e-16 | 0,004 | 1409 |
| `sin` a `[0, π]`-n | 1e-3 … 1e-13 | 2,9e-4 … 2,0e-13 | 1,7e-5 … 0 | ≤ 0,06 | 9 … 1689 |

- A szigorúbb tűrés minden esetben kisebb tényleges hibát adott, és a kiértékelésszám
  monoton nőtt.
- **A rámpán** (átmeneti szélesség kb. 1/200 a `[0, 1]`-en) a becslés 1e-3 és 1e-7
  között alulbecsült: a tényleges relatív hiba 5,0e-3 volt a kért 1e-3 helyett.
  - Egy próbafuttatásban (nem került az `evidence.json`-ba) az átmenet középpontjába
    tett töréspont csökkentette, de nem szüntette meg ezt.
  - 1e-9-től a becslés fedett.
  - Szigorú becslést a kernel nem állít.

### Összevetés egyenletes felosztással

Cél: legalább az adaptív futás tényleges hibája. Az egyenletes `n` duplázással és
felezéssel adódik. Mivel a hiba nem feltétlenül monoton, a talált `n` megfelel a célnak,
de nem bizonyított minimum.

| Eset @ `rel_tol` | Adaptív kiért. | Kompozit Simpson (2n + 1) | Azonos szabály egyenletes levelekkel (4n + 1) |
|---|---:|---:|---:|
| `sin` @ 1e-6 | 33 | 131 | 37 |
| `sin` @ 1e-10 | 297 | 3139 | 269 |
| Parabola hossza @ 1e-6 | 21 | **13** | 17 |
| Parabola hossza @ 1e-10 | 201 | 463 | **85** |
| Ciklois @ 1e-6 | 33 | 131 | 37 |
| Ciklois @ 1e-10 | 297 | 3139 | 269 |
| Tanh-rámpa @ 1e-6 | **45** | 389 | 537 |
| Tanh-rámpa @ 1e-10 | **265** | 869 | 1281 |

- A sima kompozit Simpsonhoz képesti nyereség nagy része a magasabb rendű,
  extrapolált szabályból jön, nem az adaptivitásból.
- Azonos szabállyal, sima integrandusnál az egyenletes felosztás egyenértékű vagy jobb.
- Valódi adaptív nyereség csak lokális jellegzetességnél van: a rámpán 3,3–12× kevesebb
  kiértékelés.
- **Rövid időmérés** (rámpa @ 1e-10, 3 futás minimuma; zajos):
  - adaptív: 0,86 ms, 265 kiértékelés;
  - kompozit Simpson: 0,56 ms, 869 kiértékelés.
  - Olcsó integrandusnál a halomkezelés többletköltsége miatt a falióraidő nem jobb.
    Haszon drága integrandusnál várható (például kinematika). Hosszú benchmark nem
    készült.

### Hibakezelés (fail-closed)

| Eset | Eredmény |
|---|---|
| `a == b` | `ZERO_INTERVAL`, 0, 0 kiértékelés |
| `∫_1^0 eᵗ` | −1,718281828459057, `orientation = −1`, 109 kiértékelés |
| Pálya `t0 > t1` | `REVERSED_INTERVAL` |
| `NaN` határ / nulla tűrés | `INVALID_BOUND` / `INVALID_TOLERANCE` |
| `inf` minta `t = 0,5`-nél | `NONFINITE_SAMPLE`, `t = 0,5` |
| `A(t) = 0,5 − t` | `NEGATIVE_AREA`, `t = 0,75` |
| `sin` a `[0, 3]`-on, `rel_tol = 1e-15`, legfeljebb 50 kiértékelés | `EVALUATION_BUDGET_EXHAUSTED` 49 kiértékelésnél; részérték 1,98999 |
| Lépcső 1/3-nál, `max_depth = 5` | `DEPTH_LIMIT_REACHED`, 25 kiértékelés |
| Lépcső 1/3-nál, `abs_tol = 1e-300` | `SUBDIVISION_STAGNATION` 52-es mélységben, 213 kiértékelés; a részérték 2/3, de a tűrés elérhetetlen |
| 2 ulp széles intervallum | `SUBDIVISION_STAGNATION`, 0 kiértékelés |

**Kimaradó részlet**, `exp(−((t − 0,37)/1e-3)²)` a `[0, 1]`-en, egzakt érték
`1e-3·√π`:

- **Töréspont nélkül:** `CONVERGED`, érték 0, becslés 0, 5 kiértékelés. Ez 100%-os
  hiba, és a kernel nem jelzi.
- **Töréspont az ismert helyen:** tényleges hiba 2,7e-14, becslés 1,7e-12, 669
  kiértékelés.

### Állandó keresztmetszet, egyenes szakasz (kompatibilitás)

`RECTANGULAR_V1`, `w = 0,4`, `h = 0,2`, `d = 1,75`. A három szakasz hossza 10, 8,04 és
0,5 mm.

- Az adaptív térfogat legfeljebb 1 ulp-pel tér el a `CrossSection.volume_mm3(L)`-től,
  az E 0 ulp-pel a `CrossSection.filament_mm(L)`-től.
- Szakaszonként 5 kiértékelés.
- Ez csak keresztellenőrzés: az éles út továbbra is az M06 egzakt kernel.

### Determinizmus és aktív hívók

- Két futás JSON-kimenete azonos, `sha256` = `f2c0ba81cfd9d3ba…`.
- Import-audit: az aktív `core` alatt egyetlen modul sem hivatkozik a kernelre, így a
  bekötés állapota `PLANNED`.
- `slicer.py`, `extrusion_math.py`, `deposition_process.py`, `calibration.py`: a hash-ek
  a bázisé.

## GATE-3 · Szűkített lezárás

### Tesztválasztás

- **Változott:** egy új modul, egy új teszt, a feladatszkript, ez a riport és a két
  gráffájl.
- **Közvetlenül érintett meglévő teszt nincs.**
  - A kernel csak olvassa az `extrusion_math.filament_area_mm2`-t; az M06 nem változott.
  - Hívó nincs.
- Az M06-teszteket ezért nem futtattam újra. A G0-ban előírt négy gép/tanuló eset lefutott.

### Futtatott parancsok

| Parancs | Darab | Kilépési kód |
|---|---|---|
| `cd versions/v2.0.12/source && ../../../.venv-dev/bin/python -B -m unittest -v <a G0 négy esete>` | 4/4 OK (19,3 s) | `OK` (a kód a shell pipe-ban nem rögzült; unittest-nél az `OK` 0-t jelent) |
| `.venv-dev/bin/python -B tests/test_adaptive_integration.py -v` | 12/12 OK | 0 |
| `.venv-dev/bin/python -B -m unittest tests.test_adaptive_integration -v` (burkoló, aktív forrás külön folyamatban) | 1/1 OK | 0 |
| `.venv-dev/bin/python -B scripts/task_math_12.py evidence` | `evidence.json` | 0 |
| Aktív import: `core.slicing.adaptive_integration.__file__` | `versions/v2.0.12/source/...` | 0 |
| `git diff --check` | — | 0 |

Ismételt futások:

- **Új tesztek:** az első futás is 12/12 volt. Utána a kernel docstringje változott, ezért
  egyszer újrafuttattam.
- **Evidence-szkript:** kétszer futott. A második az azonos szabályú egyenletes
  referencia hozzáadása után készült, ez az érvényes.
- Az új fájlokban sorvégi szóköz nincs.

Egy tesztfixture-hiba javítva: az `1/(t − 0,5)` Pythonban `ZeroDivisionError`-t dob,
nem `inf`-et, ezért explicit `inf` mintára cseréltem.

### Kifejezetten elhalasztva, nem PASS

- A teljes motorregresszió: pipeline-, gép-, tanuló-, GUI- és render-csomagok.
- Az M01–M11B többi tesztfájlja; az M09 teljes G3-regressziója.
- Ezek a következő integrációs mérföldkőnél esedékesek.

### Lefelé irányuló kompatibilitás

- Kimenet, alapértelmezés és meglévő API nem változott.
- A kernelnek nincs hívója, így GUI- vagy pipeline-hatása sincs.

### Környezet és hash-ek

Python 3.9.6, numpy 1.26.4, `.venv-dev`. A kernel csak a standard könyvtárat és az M06
modult használja. A hash-ek első 16 jegye:

| Fájl | SHA-256 |
|---|---|
| `core/slicing/adaptive_integration.py` (új) | `c41bc6504cbb22ee` |
| `tests/test_adaptive_integration.py` (új) | `9415edd27b66bf2a` |
| `scripts/task_math_12.py` | `4b51ad6f7f9b44ac` (váz: `5e574afa920636c9`) |
| `evidence.json` | `ed1761eddd1d011f` |
| `baseline_state.txt` | `d4abb5c663a53c24` |
| `core/slicer.py` (változatlan) | `22e9d3ebceb620b0` |
| `core/slicing/extrusion_math.py` (változatlan) | `8b6d2ce4f8117d3f` |

## Fennmaradó korlátok

1. **A becslés heurisztikus, nem bizonyított korlát.**
   - Kimaradó részlet esetén csendben téves lehet, és meredek átmenetnél laza tűrésnél
     alulbecsül.
   - Biztonsági, ütközési, támasz- vagy minősítési állítás nem vezethető le belőle.
2. **Az ismert töréspontok a hívó felelőssége.**
   - Értékugrásnál `integrate_piecewise` kell.
   - A kernel nem keres töréspontot.
3. **Az olcsó integrandusnál** az egyenletes felosztás falióraidőben gyorsabb lehet;
   sima integrandusnál az azonos szabályú egyenletes felosztás kiértékelésben is.
4. **A `rel_tol` a |∫f|-hez mért.** Nullához közeli integrálnál `abs_tol` kell.
5. **Az 1–3 ulp széles nem nulla intervallum** `SUBDIVISION_STAGNATION` hibát ad.
   Szándékos, de nem kezeli.
6. **A `bead_material`** két mennyiséghez nem osztja meg a mintákat: a hossz és a
   térfogat külön integrál.
7. **Nincs aktív fogyasztó** (`PLANNED`).
   - A görbült pálya reprezentációja még nem létezik.
   - Bekötni csak explicit, verziózott módon szabad, az egyenes, állandó szakaszok
     egzakt útját megtartva.
8. **Fizikai minősítés nincs.** `NOT_QUALIFIED`, idealizált anyagmodell.

## M13-készenlét

- Az `M12 → M13` előfeltétel a vizsgált hatókörben teljesül: ellenőrzött skalár- és
  pályakernel, dokumentált hibaszerződéssel.
- Az M13 (adaptív pályafelbontás) a `curve_length`-et görbült darabok ívhosszára
  használhatja, darabhatárokon töréspontokkal.
- A húrhiba vagy a pályatűrés garantálásához viszont az M13-nak saját, bizonyított
  korlátra van szüksége; ezt a kvadratúra-becslés nem pótolja.
- Az M13 csak külön utasításra indul.

## Gráfállapot

- `M12` kernel szűkített `VERIFIED`, az aktív bekötés `PLANNED`; nem `VERSIONED`.
- `M13` előfeltétele teljesül, `WAITING` (csak külön utasításra).
- `M19` vár: `M18` szükséges.
- Változatlan:
  - `M11B` és `M11` szűkített `VERIFIED`;
  - `M09` `PARTIAL`;
  - `M08` teljesítménye `PARTIAL`;
  - `M07` EVOLVE/VIS része `PARTIAL`.
