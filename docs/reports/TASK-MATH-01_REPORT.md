# TASK-MATH-01 · Planáris rétegmagasság és extrúzió

## GATE-0 · Kiinduló állapot és reprodukció

A `VERSION` értéke `2.0.12`, a munkaág `evolve-03`, a kiinduló HEAD
`fa517ef`. A gyökérből importált `core.slicer` a
`versions/v2.0.12/source/core/slicer.py` fájlra oldódik fel. A
`generate_planar_segments()` hívóit és a CSV-, topológia-, STL-, gépi
pályaértékelő és tanulási teszteket a módosítás előtt ellenőriztük.

A korábbi kód a `ceil(H/h)` rétegszámhoz `z_min + (k + 0,5)h`
metszősíkot keresett, a maradék vastagságától függetlenül. A sík így a
modellen kívülre kerülhetett. Ha még metszette a modellt, a pálya
extrúziója `V = L × szélesség × h` képlettel, névleges vastagsággal készült.

A módosítás előtt, 4 × 4 mm alapterületű hasábon, 0,40 mm vonalszélességgel
és 0,25 mm névleges rétegmagassággal az alábbi hibák jelentkeztek.

- `H = 0,10 mm` esetén 1 metszéskísérletből 0 kontúrréteg készült.
- `H = 0,60 mm` esetén az utolsó réteg elmaradt. Csak a 0,125 és
  0,375 mm-es metszet és összesen 3,20 mm³ kerület-extrúzió készült.
- `H = 0,70 mm` esetén a felső metszet `z = 0,625 mm` volt. A felső
  kerület térfogata 1,60 mm³ lett a 0,20 mm maradékhoz tartozó 1,28 mm³ helyett.
- `H = 0,081 mm`, `h = 0,009 mm` esetén a lebegőpontos hányados
  `9,000000000000002` lett. A 9 réteghez 10 metszéskísérlet tartozott.

Környezet · CPython 3.9.6, NumPy 1.26.4, trimesh 4.6.13.
A kiinduló modullal futtatott 13 célzott tesztben 23 ellenőrzés jelzett hibát.

**GATE-0 PASS.** A fenti hibák a módosítás előtti aktív kóddal reprodukálhatók.

## GATE-1 · Rétegintervallum és metszősík

Ideális aritmetikában `N = ceil(H/h)`, ahol `H = z_max − z_min`. A `k`-adik
rétegre `z_lower = z_min + k × h`, `z_upper = min(z_lower + h, z_max)`,
`h_actual = z_upper − z_lower`, `z_slice = (z_lower + z_upper) / 2`.
A számítás `z_min`-hez viszonyított koordinátában történik. Így a tényleges
vastagság a `min(h, H − k × h)` egyenértékű alakból számítható, a középsík
pedig `k × h + h_actual/2`. Teljes vastagságú rétegen a meglévő
`(k + 0,5) × h` lokális kifejezés és extrúziós szorzási sorrend használható.

A `ceil` után az utolsó intervallum csak akkor szűrhető ki kerekítési
maradékként, ha a névleges magasság `√ulp(1) ≈ 1,49 × 10⁻⁸` részénél nem
vastagabb. E korlát alatt elegendő a teljes modellmagasság legfeljebb két
ULP-ja. Az ULP az adott értéknél egy lebegőpontos egységnyi lépés. Ha az
eltolt végpontok kivonásakor ennél nagyobb maradék keletkezik, akkor a
bemenetek decimális alakjában igazolt pontos oszthatóság dönt. A pozitív,
feloldható részréteg nagy abszolút Z-koordinátán is megmarad. Az
XY-toleranciák megegyeznek a kiinduló kód értékeivel. Vékony rétegnél
a síkmetszés Z-toleranciáját a tényleges vastagság negyede korlátozza.

A kimenetben ágyra igazítva `bed_z + z_slice_local`, igazítás nélkül
`z_min + z_slice_local` a pálya magassága. Az ágyra igazítás a kimeneti
koordinátát tolja el, a modell metszési helyét a réteg határai adják.
A pozitív paramétereknél az értéknek végesnek is kell lennie. Az aktív
ágyeltolás és a kitöltési szög véges értékét szintén a függvény elején
ellenőrizzük.

| H (mm) | Elvárt és mért effektív vastagságok h = 0,25 mm esetén | Kontúrrétegek régi → új | Utolsó pálya-Z régi → új (mm) |
|---:|---|---:|---:|
| 0,10 | 0,10 | 0 → 1 | – → 0,050 |
| 0,25 | 0,25 | 1 → 1 | 0,125 → 0,125 |
| 0,50 | 0,25 + 0,25 | 2 → 2 | 0,375 → 0,375 |
| 0,60 | 0,25 + 0,25 + 0,10 | 2 → 3 | 0,375 → 0,550 |
| 0,70 | 0,25 + 0,25 + 0,20 | 3 → 3 | 0,625 → 0,600 |
| 1,10 | 4 × 0,25 + 0,10 | 4 → 5 | 0,875 → 1,050 |
| 10,00 | 40 × 0,25 | 40 → 40 | 9,875 → 9,875 |

A 0,081 / 0,009 mm-es esetben 10-ről 9-re csökkent a metszéskísérletek
száma. A `10,0–10,3 mm` tartomány 0,10 mm-es lépéssel három réteget ad.
A `10¹⁵ mm` Z-eltolású, 0,125 mm magas kontrollmodell egyetlen rétegének
ágyhoz igazított Z-je 0-ról 0,0625 mm-re változott. A 0,10 mm-es lépésnél
ugyanennek a modellnek a 0,025 mm-es felső rétege megmarad.

**GATE-1 PASS.** A 14 célzott tesztesetben minden megadott rétegsorozat,
lebegőpontos és érvénytelen bemeneti eset megfelelt. Egy külön ellenőrzés
14 730 pontos decimális többszörös rétegszámát vizsgálta –20 és 29 mm
közötti Z-kezdőpontokon. Minden darabszám egyezett az egzakt értékkel.

## GATE-2 · Tényleges STL-metszet, lerakott térfogat és CSV

A téglalap keresztmetszetet ugyanaz a modell adja. A `L` hosszú szakasz
térfogata `V = L × w × h_actual`, az extrudált filamenthossz növekménye
`ΔE = V / (π(d/2)²)`. Az utazó szakaszokon az `E` továbbra is 0. A táblázat
a GATE-0 4 × 4 mm-es hasábjainak kerületeit összegzi, a kitöltés nélkül.

| H (mm) | Régi V (mm³) | Új V (mm³) | Analitikus 16 × 0,40 × H (mm³) |
|---:|---:|---:|---:|
| 0,10 | 0,00 | 0,64 | 0,64 |
| 0,25 | 1,60 | 1,60 | 1,60 |
| 0,50 | 3,20 | 3,20 | 3,20 |
| 0,60 | 3,20 | 3,84 | 3,84 |
| 0,70 | 4,80 | 4,48 | 4,48 |
| 1,10 | 6,40 | 7,04 | 7,04 |
| 10,00 | 64,00 | 64,00 | 64,00 |

A teszt ferde falú hasábbal a tényleges háromszögmetszet helyzetét is
ellenőrzi. Az `automatic_follow_cube.stl` 2 mm magas modellje 0,60 mm-es
lépéssel a CSV-ben 3 helyett 4 réteget ad. A negyedik réteg Z-je 1,90 mm,
kerületének extrúziós térfogata 3,20 mm³. A tesztek külön összevetik a
kerület és a kitöltés `ΔE` értékeit a pályahosszal és a helyi vastagsággal.

**GATE-2 PASS.** A valós STL és az analitikus próbatestek metszete,
anyagbecslése és CSV-exportja megfelelt a célzott teszteknek.

## GATE-3 · Regresszió és kompatibilitás

Futtatott ellenőrzések

```sh
.venv-dev/bin/python -B tests/test_planar_layer_height.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline
.venv-dev/bin/python -E -m unittest -v \
  core.machine.test_path_point_evaluator core.machine.test_calibration_sweep \
  core.machine.test_mesh_raster core.learning.test_learning_db
git diff --check
```

A pipeline mind a 158 tesztje és az érintett modulok további 55 tesztje
sikeres volt. A 14 célzott tesztet a pipeline egy elkülönített tesztesetből
is futtatta. Kihagyás egyik futásban sem volt. A `git diff --check` sikeres.

A 2 mm magas `automatic_follow_cube.stl` és az 5 mm magas
`proba_20x20x5.stl` 0,25 és 0,50 mm-es teljes rétegeit régi és új kóddal
is előállítottuk. Mind a négy futásban pontosan egyeztek a pályapontok
(XYZ, normál, E és feed), a szegmenstopológia, az ágyra igazítás eredménye
és a CSV bájtjai, miután az automatikusan kiosztott szegmensazonosítókat
egységesítettük.

Az érintett kalibrációs, rácsmetszeti, gépi pályaértékelő és tanulási
modultesztek az aktív forrást futtatták. A feladat előtti ZIP mintájával
összevetve a 216 szomszédos fájl bájtra egyezett. Az összevetés érintette
a v1.2 profilt, a kinematikát, az ütközésvizsgálatot, az EVOLVE,
PATH-BRIDGE és PATH-POST modulokat, a GUI-t és a régi forráspéldányokat.
A Git HEAD a kiinduló `fa517ef`.

**GATE-3 PASS.** Az érintett regressziós csomagok és a teljes rétegek
pálya- és CSV-kompatibilitása igazolt.

| Kapu | Állapot |
|---|---|
| GATE-0 · Kiinduló működés és hibareprodukció | PASS |
| GATE-1 · Rétegmagasság és lebegőpontos határok | PASS |
| GATE-2 · STL, extrúzió és CSV | PASS |
| GATE-3 · Regresszió és kompatibilitás | PASS |

## Módosított fájlok

- [Aktív `slicer.py`](../../versions/v2.0.12/source/core/slicer.py) ·
  Rétegmagasság, lokális metszősík, extrúzió és bemeneti ellenőrzés.
- [Teszt](../../tests/test_planar_layer_height.py) · Matematikai,
  geometriai, ágyra igazítási és CSV-esetek. A pipeline futtató külön
  folyamatban tölti be a `VERSION` szerinti aktív szeletelőt.
- [Jelentés](TASK-MATH-01_REPORT.md) · Reprodukció, mérések és kapuk.

## Fennmaradó korlátok

A binárisan tárolt háló eredeti, kerekítés előtti koordinátái nem
állíthatók vissza. Nagy abszolút Z-nél az igazítás nélküli kimenet is
a tárolt koordináta pontosságára kerekedik. Eltolt tizedes koordinátáknál
a lokális számítás miatt a teljes réteg koordinátái is eltérhetnek az
utolsó néhány lebegőpontos bitben. A névleges magassághoz képest
kellően kicsi, legfeljebb két lokális ULP-os maradékot a rétegszámlálás
numerikus zajként kezeli. A korábbi PATH-BRIDGE és EVOLVE futások
fájlhash-sel rögzítik a kiinduló `slicer.py`-t. A módosított fájl hash-e
eltér az archivált futások referenciájától.
