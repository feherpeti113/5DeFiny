# TASK-MATH-06 · Közös extrúziós keresztmetszeti kernel

## Kiinduló állapot

A munka az `evolve-03` ág v2.0.12 munkamappájában történt, a TASK-MATH-01–05
módosításaival együtt. A HEAD `fa517ef`, commit nem készült. A munkamappában korábban
törölt `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` fájlhoz nem nyúltam.

## GATE-0 · Forrásaudit

Az aktív forrásban mindössze két helyen számol a kód a vonalszélességből, a
rétegvastagságból és a pályahosszból filamentmennyiséget.

| Hely | Számítás | Kategória |
|---|---|---|
| `slicer.generate_planar_segments` (perimeter és infill) | `e += L·w·h_actual / (π(d/2)²)` szakaszonként, a `h_actual` a MATH-01 tényleges rétegvastagsága | Tényleges filamentigény; egyben a lerakott szál térfogati modellje (téglalap) |
| `calibration.generate_mesh_raster_segments` (perimeter és infill) | Ugyanaz a képlet. A `h` a raszter saját `_layer_midplanes` rétegének tényleges vastagsága | Ugyanaz a technológiai mennyiség, ezért a közös kernelre került |

**Elkülönített, nem módosított objektumok.**

| Objektum | Indok |
|---|---|
| `collision.py` (`deposited_radius_mm`, `deposited_height_mm` = 0,25 mm) | Geometriai ütközési burkoló, nem anyagmennyiség |
| `deposition_geometry.BeadSegment` (w × h prizma) | Ütközési modellszál |
| `deposition_process` (`RECTANGULAR_BEAD_V1`, PATH-BRIDGE) | A meglévő bizonyítéklánc keresztmetszeti szerződése; a feladat szerint nem változhat |
| `path_post.py:895` (`π d²/4`) | A PATH-POST ellenőrző filamentterülete, ugyanazon bizonyítéklánc része |
| `scripts/path_bridge_01b*.py` | Archivált PATH-BRIDGE eszközök |

A PATH-BRIDGE és a PATH-POST egységesítése a közös kernellel külön, későbbi
feladat. Ehhez a `RECTANGULAR_BEAD_V1` ↔ `RECTANGULAR_V1` megfeleltetést és a
bizonyítékok verzióváltását kell kezelni.

**Anyagáram és E-reprezentáció.**

- **Szorzó.** Anyagáram- vagy extrúziós szorzó (flow, extrusion multiplier) a
  kódban nem létezik, így duplán sem alkalmazható. A technológiai anyagáramot
  csak a `feed` (mm/perc) jelenti; ez nem anyagmennyiség.
- **Az E kumulatív.** A `PathPoint.e` kumulatív filamenthossz (mm). Egy szakasz
  anyaga `e_utolsó − e_első`. A sűrítés lineárisan interpolálja, a 2. réteg
  igazítása nem változtat rajta.
- **Travel.** A `_insert_travel_segments` által beszúrt travel pontjai
  `e = 0,0` értéket kapnak, `extruding = False` mellett. Ez a meglévő
  szerződés, változatlan.
- **CSV.** A CSV `e_est_mm` oszlopa ugyanezt a kumulatív értéket írja ki.

Az alapállapotot a `scripts/task_math_06.py baseline` rögzítette a módosítás előtt,
hét modellen és mindkét generátoron (`headless_results/task_math_06/baseline.json`).
A geometriai ujjlenyomat külön tartalmazza a geometriát és külön az anyagot:

| Ujjlenyomat | Tartalom |
|---|---|
| Geometria | Szegmenssorrend, típus, mozgástípus, `extruding`, réteg- és sziget-azonosító, pontok rétege, x, y, z, nx, ny, nz, f |
| Anyag | A pontok E értékei |

A `segment_id` folyamat-globális számláló, ezért kimarad.

**GATE-0 PASS.**

## GATE-1 · Kernel és analitikus tesztek

Új modul: [extrusion_math.py](../../versions/v2.0.12/source/core/slicing/extrusion_math.py),
`KERNEL_VERSION = FIVEAXIS_EXTRUSION_KERNEL_V1`.
Mértékegységek: hossz mm, terület mm², térfogat mm³, E mm filament.

| Modell | Keresztmetszet | Tartomány |
|---|---|---|
| `RECTANGULAR_V1` | `A = w·h` | `w > 0`, `h > 0` |
| `ROUNDED_RECTANGULAR_V1` | `A = h·(w − h) + π·h²/4` (stadion) | `0 < h ≤ w` |

Közös képletek: `A_filament = π·d²/4`, `V = A·L`, `ΔE = V / A_filament`.

**Bemenetek és hibák.** Minden bemenetnek véges valós számnak kell lennie (a bool
és a szöveg nem az), `w, h, d > 0`, `L ≥ 0`. `L = 0` esetén `V = ΔE = 0`. A
lekerekített modellnél a `h > w` `ExtrusionModelError`
(`ROUNDED_HEIGHT_EXCEEDS_WIDTH`) hibát ad, a generátorban a réteg és a szeletsík
megadásával. Csonkítás és automatikus modellváltás nincs. Ismeretlen modellnél
a hiba a szeletelés előtt jelentkezik.

**Kerekítési ráhagyás.** A tényleges `h` z-koordináták különbsége. A raszter egy
névleges 0,4 mm-es rétegét z ≈ 100 mm-nél `0,40000000000000036` értékre
számítja. Ezt a hívó explicit `height_allowance_mm = 4·ulp(max|z|)` értékkel
fogadja el; 100 mm-es modellnél ez 5,7e-14 mm. A `h` ilyenkor sem változik.
A ráhagyás felső korlátja `1e-9·w`, efölött hibát kapunk.

**Történeti reprodukálhatóság.** A `RECTANGULAR_V1` a régi kód lebegőpontos
sorrendjét követi: `((L·w)·h) / (π·(d/2)²)`. A `π·(d/2)²` matematikailag
azonos a `π·d²/4` kifejezéssel. A régi E értékek így bitre azonosak.

**Gyorsítótár.** A `CrossSectionCache` minden (modell, w, h, d) négyesre egyszer
számolja ki a keresztmetszetet, ezután rétegenként újrahasznosítja.

Tesztek: [test_extrusion_math.py](../../tests/test_extrusion_math.py), 14/14. A
független referencia 50 jegyű `Decimal` számítás: (w − h)·h téglalap plusz egy h
átmérőjű korong, illetve π(d/2)² filament.

| Ellenőrzés | Eredmény |
|---|---|
| Teljes mátrix: w 0,30/0,40/0,45/0,60/0,80; h 0,05–0,40 (7 érték); d 1,75/2,85; L 0/1/10/100/1000 | 690 érvényes kombináció: A, V és ΔE ≤ 1e-14 relatív eltérés |
| Érvénytelen kombináció | `ROUNDED`, w = 0,30, h = 0,40: elutasítva |
| `A_lekerekített ≤ A_téglalap` és pozitív | Igaz; a hiány pontosan `(1 − π/4)·h²` |
| `h = w` | Kör, `π·w²/4` |
| `h → 0` | Monoton nullához tart (h = w·10⁻ᵏ, k ≤ 11), `A/h → w` |
| Linearitás L-ben, `ΔE ∝ 1/d²`, `ΔE·A_f = V` | ≤ 1e-13 relatív eltérés |
| Szakasz felosztása 7, 400 és 4000 részre | Az összeg ≤ 1e-13 relatív eltéréssel egyezik |
| `RECTANGULAR_V1` = régi képlet | Bitre azonos a mátrix minden elemén |
| Érvénytelen bemenet | 0, negatív, NaN, ±∞, bool, szöveg, None, negatív vagy NaN hossz, ismeretlen modell: mind `ExtrusionModelError` |
| `h > w` lekerekítve, ráhagyás | Nincs csonkítás; a ráhagyás felett hiba |

**GATE-1 PASS.**

## GATE-2 · STL, perimeter, infill, travel, raszter, export

**Integráció.** Az `generate_planar_segments(..., cross_section_model=…)` és a
`generate_mesh_raster_segments(..., cross_section_model=…)` perimeter- és
infill-extrúziója a kernelt használja. Minden extrudáló szegmens
`extrusion_model` metaadatot kap; a travel szegmenseknél ez `None`. A
`return_alignment` eredménye `'extrusion'` kulccsal tartalmazza a kernel
verzióját, a modellt, a mértékegységeket, a ráhagyást és a hívásszámokat. A CSV
új utolsó oszlopa az `extrusion_model`; a korábbi oszlopok és értékeik
változatlanok.

**Alapértelmezett modell: `RECTANGULAR_V1`.** Indokok:

1. Paraméter nélküli régi hívás vagy rekord jelentése nem változhat észrevétlenül.
2. A lekerekített modell fizikailag nem kalibrált (`IDEALISED_NOT_QUALIFIED`).
3. A PATH-BRIDGE/POST lánc téglalapmodellt használ.

A `ROUNDED_RECTANGULAR_V1` explicit beállítás, és a metaadatokban azonosítható.

**Összehasonlítás.** A `scripts/task_math_06.py compare` eredménye
(`compare.json`, `ALL_OK = True`) 7 modellen × 2 generátoron:

- **Visszafelé kompatibilitás.** Az alapértelmezett futás geometria- és
  anyag-ujjlenyomata bitre egyezik a módosítás előtti alapállapottal (14/14).
- **Geometria.** A lekerekített és a téglalap futás geometria-ujjlenyomata
  bitre egyezik minden esetben (14/14). A pontok, normálisok, mozgástípusok,
  rétegek, szigetek és a szegmenssorrend változatlan.
- **Anyag.** A lekerekített E rétegenként egyezik a független
  `1 − (1 − π/4)·h/w` aránnyal. Az eltérés legfeljebb 4,5e-15 a kumulatív
  E-hez képest; ez a kumulatív E különbségképzésének kerekítése.
- **Elutasítás.** Ahol az eredeti rétegmagasság > w (gömb 1,0 mm, tórusz 0,5 mm,
  hasáb 0,5 mm), a lekerekített futás `ROUNDED_HEIGHT_EXCEEDS_WIDTH` hibát adott
  (réteg 0). Az összehasonlítás ezért h = 0,4 mm-en készült.

| Modell / generátor (h) | Perimeter L (mm) | Infill L (mm) | Travel L (mm) | Perimeter V téglalap / lekerekített (mm³) | Infill V téglalap / lekerekített (mm³) | Filament téglalap / lekerekített (mm) | Arány |
|---|---:|---:|---:|---:|---:|---:|---:|
| cube, planar (0,25) | 320,0 | 533,6 | 598,6 | 32,00 / 27,71 | 53,36 / 46,20 | 35,489 / 30,729 | 0,865874 |
| cube, raster (0,25) | 320,0 | 368,0 | 203,7 | 32,00 / 27,71 | 36,80 / 31,86 | 28,604 / 24,767 | 0,865874 |
| proba, planar (0,25) | 1600,0 | 4550,4 | 4779,1 | 160,00 / 138,54 | 455,04 / 394,01 | 255,704 / 221,407 | 0,865874 |
| proba, raster (0,25) | 1600,0 | 3840,0 | 704,6 | 160,00 / 138,54 | 384,00 / 332,50 | 226,169 / 195,834 | 0,865874 |
| sphere, planar (0,4) | 61 195,0 | 630 875,7 | 650 206,3 | 9 791,2 / 7 690,0 | 100 940,1 / 79 278,2 | 46 036,7 / 36 157,2 | 0,785398 |
| sphere, raster (0,4) | 61 195,0 | 632 090,7 | 48 406,0 | 9 791,2 / 7 690,0 | 101 134,5 / 79 430,9 | 46 117,6 / 36 220,6 | 0,785398 |
| torus, planar (0,4) | 30 110,9 | 136 007,6 | 341 925,8 | 4 817,7 / 3 783,8 | 21 761,2 / 17 091,2 | 11 050,2 / 8 678,8 | 0,785398 |
| torus, raster (0,4) | 30 110,9 | 134 554,3 | 108 191,1 | 4 817,7 / 3 783,8 | 21 528,7 / 16 908,6 | 10 953,6 / 8 602,9 | 0,785398 |
| furatos hasáb A, planar (0,25) | 448,0 | 409,4 | 749,4 | 44,80 / 38,79 | 40,94 / 35,45 | 35,645 / 30,864 | 0,865874 |
| furatos hasáb A, raster (0,25) | 448,0 | 252,8 | 342,0 | 44,80 / 38,79 | 25,28 / 21,89 | 29,136 / 25,228 | 0,865874 |
| beágyazott szigetek, planar (0,25) | 2880,0 | 2628,7 | 12 071,0 | 288,00 / 249,37 | 262,87 / 227,61 | 229,024 / 198,306 | 0,865874 |
| beágyazott szigetek, raster (0,25) | 2880,0 | 1571,2 | 4575,0 | 288,00 / 249,37 | 157,12 / 136,05 | 185,059 / 160,238 | 0,865874 |
| hasáb 2,1 mm, részleges réteg, planar (0,4) | 240,0 | 441,6 | 490,1 | 33,60 / 26,65 | 65,14 / 51,45 | 41,050 / 32,471 | 0,791006 |
| ugyanaz, raster (0,4) | 240,0 | 276,0 | 150,4 | 33,60 / 26,65 | 38,64 / 30,64 | 30,034 / 23,819 | 0,793063 |

**A számok értelmezése.**

- **Arányok.** h = 0,25 mm-nél az arány `1 − (1 − π/4)·0,625 = 0,865874`, h = w
  esetén `π/4 = 0,785398`.
- **Részleges réteg.** A részleges rétegű hasábnál (utolsó réteg h = 0,1 mm) az
  arány a vastagságok szerint súlyozott. Az utolsó réteg a MATH-01 tényleges
  vastagságával számít, nem a névlegessel (19. MATH-05 teszt és a kernel
  integrációs tesztje).
- **Travel.** A travel szakaszok anyaga minden esetben 0.
- **Raszter.** A két generátor geometriája eltér (sorelrendezés, kígyózás). A
  közös kernel miatt azonos h-nál azonos az arányuk.

**GATE-2 PASS.**

## GATE-3 · Regresszió, teljesítmény, kompatibilitás

### Tesztek

| Ellenőrzés | Eredmény |
|---|---:|
| TASK-MATH-06 új tesztek (`test_extrusion_math.py`) | 14/14 |
| TASK-MATH-01 (`test_planar_layer_height.py`, explicit téglalapmodell) | 14/14 |
| TASK-MATH-02 (`test_planar_contour_topology.py`) | 28/28 |
| TASK-MATH-03 (`test_model_identity.py`) | 29/29 |
| TASK-MATH-04 (`test_slice_cache_identity.py`) | 18/18 |
| TASK-MATH-05 (`test_planar_infill.py`) | 22/22 |
| Pipeline-csomag (162 korábbi + 1 új burkoló) | 163/163 |
| Machine-csomag (benne a raszter tesztjei) | 325/325 |
| Learning-csomag | 133/133 |
| GUI-csomag, offscreen Qt | 84/84 |
| Render-csomag | 6/6 |
| Alapállapot-összevetés (`compare.json`) | 14/14, `ALL_OK = True` |
| `git diff --check` | hibátlan |

Az öt csomag kilépési kódja 0, kihagyott teszt nem volt. Meglévő elvárt érték
nem változott és teszt sem gyengült.

Futtatott parancsok:

```sh
.venv-dev/bin/python -B scripts/task_math_06.py baseline    # a módosítás előtt
.venv-dev/bin/python -B scripts/task_math_06.py compare
.venv-dev/bin/python -B scripts/task_math_06.py bench
.venv-dev/bin/python -B tests/test_extrusion_math.py -v
.venv-dev/bin/python -B tests/test_planar_layer_height.py -v
.venv-dev/bin/python -B tests/test_planar_contour_topology.py -v
.venv-dev/bin/python -B tests/test_model_identity.py -v
.venv-dev/bin/python -B tests/test_slice_cache_identity.py -v
.venv-dev/bin/python -B tests/test_planar_infill.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render
git diff --check
```

### Teljesítmény

A mérési környezet Intel macOS 12.7.6, CPython 3.9.6 és NumPy 1.26.4. A nyers adat a
`headless_results/task_math_06/bench.json`. A „régi” számítás a korábbi soron
belüli `L·w·h/A_f` kifejezés, ugyanazokon a valós szakaszhosszakon mérve.

| Modell (h) | Lap | Szakasz | Kernelhívás | Keresztmetszet-számítás | ns/hívás: régi / téglalap / lekerekített | Kernel-többlet összesen | Teljes szeletelés téglalap / lekerekített (s) | Csúcsmemória (MB) | Filament téglalap → lekerekített (mm) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| cube (0,25) | 12 | 3 458 | 122 | 1 | 119 / 1670 / 1570 | 0,2 ms | 0,18 / 0,16 | 2,5 / 2,5 | 35,489 → 30,729 |
| beágyazott szigetek (0,25) | 396 | 22 943 | 2 133 | 1 | 134 / 1635 / 1597 | 3,2 ms | 2,22 / 2,21 | 29,8 / 29,8 | 229,024 → 198,306 |
| demo_torus (0,4) | 2 048 | 671 064 | 12 730 | 2 | 144 / 1615 / 1553 | 18,7 ms | 52,4 / 45,8 | 823,9 / 823,9 | 11 050,2 → 8 678,8 |
| ikoszféra s5, generált (0,4) | 20 480 | 659 242 | 47 087 | 2 | 114 / 1347 / 1319 | 58,0 ms | 31,8 / 31,4 | 496,4 / 496,4 | 10 553,7 → 8 288,9 |

**Hívásszám.** A kernel a sűrítés előtti pontpárokon fut, ezért a hívásszám a
generált szakaszokénál jóval kisebb. A keresztmetszet-számítás a különböző
rétegvastagságok számával egyezik (1 vagy 2), nem a hívásszámmal. Egy
`CrossSection.make` kb. 6–8 µs.

**Költség.** A hívásonkénti többletet (~1,2–1,5 µs) a hossz bemeneti
ellenőrzése okozza. Összesen legfeljebb 58 ms, a teljes szeletelési idő
0,2%-a. A teljes szeletelési idők különbsége a mérési zajon belül van; a
tórusz 52 s / 46 s eltérése nem a kernelből ered, az ugyanis legfeljebb 19 ms.

**Memória.** A csúcsmemória a két modellnél azonos. A gyorsítótár néhány
keresztmetszet-objektum, kb. 1 kB.

**GATE-3 PASS.**

## Kapuk

| Kapu | Állapot |
|---|---|
| GATE-0 · Extrúziós matematika és hívók feltérképezése | PASS |
| GATE-1 · Kernel analitikus tesztjei és invariánsai | PASS |
| GATE-2 · STL, perimeter, infill, travel, raszter, export | PASS |
| GATE-3 · Regresszió, teljesítmény, MATH-01–05 | PASS |

## Módosított fájlok

- [extrusion_math.py](../../versions/v2.0.12/source/core/slicing/extrusion_math.py) (új) ·
  Modellek, `CrossSection`, `CrossSectionCache`, `ExtrusionModelError` és
  `z_rounding_allowance`.
- [slicer.py](../../versions/v2.0.12/source/core/slicer.py) · Új
  `cross_section_model` paraméter, a kernel használata, `extrusion_model` a
  szegmenseken, `'extrusion'` metaadat.
- [calibration.py](../../versions/v2.0.12/source/core/machine/calibration.py) ·
  Ugyanez a raszteres generátorban.
- [path.py](../../versions/v2.0.12/source/core/path.py) · Opcionális
  `PathSegment.extrusion_model` mező és CSV-oszlop.
- Tesztek: új [test_extrusion_math.py](../../tests/test_extrusion_math.py). A
  [test_planar_layer_height.py](../../tests/test_planar_layer_height.py),
  [test_planar_contour_topology.py](../../tests/test_planar_contour_topology.py) és
  [test_planar_infill.py](../../tests/test_planar_infill.py) téglalapmodell-specifikus
  E-ellenőrzései most explicit `cross_section_model='RECTANGULAR_V1'`
  paraméterrel futnak; az elvárt értékek nem változtak.
- Szkript: [task_math_06.py](../../scripts/task_math_06.py). Mérési kimenetek a
  `headless_results/task_math_06/` mappában (`baseline.json`, `compare.json`,
  `bench.json`).

Nem változott a perimeterek és az infill geometriája, a MATH-01 rétegszámítás, a
MATH-02 topológia, a MATH-03 modellazonosság, a MATH-04 SliceCache, az ütközési
burkoló, a PATH-BRIDGE és a PATH-POST, a gépprofil, a kinematika, az EVOLVE, a GUI
és minden archivált bizonyíték. Új függőség és G-code nem készült.

## Fizikai és matematikai korlátok

- **Idealizált modell.** A lekerekített keresztmetszet idealizált technológiai
  modell. Sem a valódi szálalak, sem a szálak közötti átfedés nincs fizikailag
  igazolva (`IDEALISED_NOT_QUALIFIED`).
- **Térfogat ≠ geometriai unió.** Az összegzett száltérfogat nem azonos a
  lerakott anyag geometriai uniójának térfogatával. A perimeter és az infill
  átfedése, valamint a perimeter modellen kívül eső fele nincs levonva.
- **Ütközési burkoló.** Az ütközési burkoló nem csökkent: a
  `deposited_radius_mm`, `deposited_height_mm` és a `BeadSegment` prizma
  változatlan.
- **Rétegvastagság.** A keresztmetszet rétegenként állandó, a `h` a réteg
  tényleges vastagsága. A söpört 3D szálgeometria, a rétegtapadás és a változó
  keresztmetszet menti integrálás külön, későbbi feladat.
- **Ráhagyás.** A `h ≤ w` tartományvizsgálat a hívó által igazolt z-kerekítési
  ráhagyással (`4·ulp(max|z|)`) fut. Ennél nagyobb túllépés mindig hiba.
- **Két szerződés párhuzamosan.** A PATH-BRIDGE/POST továbbra is
  `RECTANGULAR_BEAD_V1` szerződéssel számol. Az egységesítés külön feladat.
