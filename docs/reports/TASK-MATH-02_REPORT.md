# TASK-MATH-02 · Determinisztikus kontúrtopológia

## GATE-0 · Kiinduló állapot és hibareprodukció

A kiindulópont az `evolve-03` munkamappa a TASK-MATH-01 javításával.
A `VERSION` értéke `2.0.12`. A gyökérből betöltött `core.slicer` az aktív
`versions/v2.0.12/source/core/slicer.py` fájl. Ennek SHA-256 értéke a
módosítás előtt `887b8f5a667fe6eb3546577802a0a0ead5ad6f10022af4dfaff962b46887398d`.
Az `_connect_segments()` hívója az `_slice_contours()`, amelyet a planáris
`generate_planar_segments()` és a gépi STL-raszter `generate_mesh_raster_segments()`
hív. Mindkét hívó pontsorokat vár a kerületekhez.

Korábban a `round(XY/tolerancia)` egész cellakulcs döntött a pontazonosságról.
A bejárás bármely legalább hárompontú utat visszaadott. Elágazásnál az első
bejáratlan élt követte, külön zártsági és geometriai ellenőrzés nélkül.

| Próba | Kiinduló eredmény |
|---|---|
| Háromélű nyitott lánc | Egy kontúrként visszaadott nyitott pontsor |
| Négyzet egy T alakú mellékéllel | A négyzet kontúr, a mellékélnek nincs diagnosztikája |
| Masni alakú poligon | Egy zártnak látszó, önmetsző kontúr |
| Ugyanaz az él mindkét irányban | Egy oda-vissza futó pontsor |
| `τ = 1`, `(-.49, -.49)` és `(.49, .49)` | Azonos cella, pedig a távolság kb. 1,386 |
| `τ = 1`, `(.49, 0)` és `(.51, 0)` | Külön cella, pedig a távolság 0,02 |
| 2 mm-es négyzet `10¹⁴ mm` XY körül, `τ = 10⁻⁶ mm` | Egészre konvertálási figyelmeztetés, 0 kontúr |
| Oldallapján hiányos STL | Nyitott extrudáló kerület és 4 kitöltési szakasz |
| Vízzáró oktaéder, a sík a négy egyenlítői élen halad át | 8 háromszögszakasz, 2 egybeeső extrudált kerület |

A referenciasík-algoritmus a forrásháló éleinek azonosítóival köti össze a
háromszögek vágásait. Van előjeles terület, párossági besorolás és nyitott
láncokra vonatkozó diagnosztika. A bejárás elágazásnál ott is a következő
bejáratlan szomszédot választja. A síkbeli, forrásél-azonosító nélküli
szakaszokhoz az összefűzést önmagában ezért nem lehet átvenni. A shoelace
és párossági vizsgálat átvehető a referenciasík működésének érintése nélkül.

A végső célzott tesztek az eredeti kóddal 24 sikertelen ellenőrzést és
2 hibát adtak, utóbbiakat a hiányzó diagnosztikai felület miatt.

**GATE-0 PASS.** A kiinduló hibák az eredeti munkamappából másolt aktív
modullal reprodukálhatók.

## GATE-1 · Gráf és geometriai invariánsok

Az XY végpontok először lexikografikus sorrendbe kerülnek. Az egész
cellaindex `⌊x/τ⌋, ⌊y/τ⌋` csak a jelöltek keresésére szolgál. Két végpont
közelségét a `‖p − q‖₂ ≤ τ` feltétel igazolja. Egy közelségi csoport csak
akkor vonható össze, ha a csoport átmérője is legfeljebb `τ`. Az olyan
A–B–C csoport, ahol A és C már távolabb van ennél, hibás és nem olvad össze.
Elfogadott csoportban a lexikografikusan első eredeti koordináta a
képviselő. A cellaindexet egész aritmetika számítja.

A különálló gráfkomponensek bejárás után saját azonosítót kapnak. Egy
kontúr érvényességéhez legalább három külön csúcs, minden csúcson kettő
fokszám és `|V| = |E|` kell. A körbejárásnak ténylegesen vissza kell
érnie a kezdőpontra, miután a komponens összes csúcsát bejárta.
A többször előforduló irányítatlan éleket és az összeesett éleket a gráf
még azelőtt jelzi, hogy a komponens nyomtatási pontsorrá alakulna.

A geometriai vizsgálat egymást metsző befoglaló tartományú élpárokon
vizsgálja az `orient(a,b,c) = (bₓ−aₓ)(cᵧ−aᵧ) − (bᵧ−aᵧ)(cₓ−aₓ)`
előjelet. Kerekítésérzékeny esetben a tárolt koordinátákon egzakt
racionális előjelet használ. A közös végpont megengedett a szomszédos
éleken, a pozitív hosszú kollineáris átfedés ott is hiba. A vizsgálat a
külön gráfkomponensek éleinek közös pontjait is felismeri.

Az előjeles terület a lokális origójú shoelace-képletből adódik,
`A = ½ Σᵢ(xᵢyᵢ₊₁ − yᵢxᵢ₊₁)`. A `|A| ≤ τ²` terület degeneráltnak számít.
A referencia-szeletelőből átvett számítás a határ közelében egzakt
racionális újraszámítást kap. A pont-a-poligonban párosságvizsgálat a
kanonikus körök beágyazási mélységét adja. Páros mélységű határ az
óramutató járásával ellentétes, páratlan mélységű határ azzal egyező
irányú. A kanonikus geometria, komponensbesorolás és hibajegyzék az
irányítatlan bemenetre egyértelmű.

**GATE-1 PASS.** A háromszög, négyzet, nyitott lánc, fokszámhibák,
egymásba ágyazott körök, duplikálás, önmetszés, átfedés, toleranciahatárok
és átrendezett bemenetek ellenőrzése sikeres.

## GATE-2 · STL és diagnosztika

A síkban fekvő közös forrásélhez a két pontosan egyező 3D végpont és a
forrásháromszög harmadik csúcsa tartozik. Két különböző, a sík két oldalán
folytatódó incidens ugyanazt a vágási élt adja, így egy él kerül a gráfba.
Két különböző azonos oldali lap közös éle érintés. Az ismételt előállító
lapok, a többes metszeti incidenciák és az eltérő eredetű egybeeső
szakaszok eljutnak a gráfhoz. A tisztán koplanáris háromszög belseje és az
egypontos érintés önmagában nem állít elő kerületélt.

Az eddigi `τ = max(10⁻⁷ × max(méret_X, méret_Y, méret_Z), 10⁻⁸ mm)`
tolerancia megmaradt. A TASK-MATH-01 szerinti függőleges tűrés
`min(0,1τ, h_actual/4)`. Az igazolt pozitív, legfeljebb `0,1τ` hosszú
közönséges metszeti részlet egyetlen ponteseményként elfér egy érvényes
kör kétfokú csúcsán. Egy önálló vagy többször előforduló ilyen esemény,
illetve a pontosan nulla hosszú szakasz hibajelzést kap.

| Státuszkód | Jelentés |
|---|---|
| `OPEN_CHAIN` | Az érintett komponensnek végpontja van |
| `BRANCHED_GRAPH` | Kettőnél nagyobb fokszám |
| `AMBIGUOUS_VERTEX` | A közelségi csoport átmérője nagyobb a tűrésnél |
| `DEGENERATE_CONTOUR` | Hibás körbejárás vagy elfogadhatatlanul kis terület |
| `SELF_INTERSECTION` | Nem szomszédos élek találkozása ugyanabban a komponensben |
| `INTERSECTING_CONTOURS` | Különálló komponensek határainak találkozása |
| `DUPLICATE_EDGE` / `OVERLAPPING_EDGE` | Ismételt végpontpár vagy pozitív hosszú élátfedés |
| `ZERO_LENGTH_EDGE` / `INVALID_ENDPOINT` | Összeesett él vagy érvénytelen végpont |

A `ContourTopologyError` a planáris eredményt
`INVALID_CONTOUR_TOPOLOGY` státusszal elutasítja. A `diagnostics` listában
szerepel a nullától számozott réteg és komponens, a metszősík Z-je, a gráf
mérete és a hibakódhoz tartozó tanú. Az egész hívás hibával tér vissza,
ezért korábban összeállított részpálya sem jut el az exporthoz. Külön gráf
diagnosztikai lekérdezésnél a független, érvényes ciklusok megtekinthetők.

A valós STL-próbákon a hiányos oldalfal a második rétegben hibát adott.
A nem közös eredetű egybeeső élek hibát adtak. A vízzáró oktaéder
egyenlítőjén a kerületek száma 2-ről 1-re csökkent. Az egyetlen megmaradt
kerület hossza `4√2 mm`. Egy másik vízzáró test azonos oldali érintőéle
nem adott felesleges kerületet. A demó tórusz két rétegében a külső-belső
kerület megmaradt.

**GATE-2 PASS.** Az STL-integrációs próbákon hibás kontúrhoz nem készült
exportálható extrudáló pálya.

## Idő- és memóriakomplexitás

`P` a különböző végpontok, `E` a bemeneti metszeti szakaszok száma.
A pontok és élek rendezése `O((P+E) log(P+E))`. A szomszédos cellákból
érkező távolságvizsgálatok és a csoportátmérő mérése ritka cellákban kevés
párt vizsgál. Sűrű bemeneten a vizsgált párok száma `O(P²)) lehet.
A komponenskeresés és a ciklusbejárás `O(P+E)`. Az élvizsgálat X szerinti
rendezést és XY-befoglaló szűrést használ. Legrosszabb esetben `O(E²)`
élpárt ellenőriz. A kanonikus körök egymásba ágyazását a befoglalókon
átjutó poligonpárokon vizsgálja, ez is legfeljebb négyzetes.
A csomópontok, élek, aktív élhalmaz és komponensenkénti hibatanúk tárigénye
`O(P+E)`.

## GATE-3 · Regresszió és kompatibilitás

A szeletelő a már ellenőrzött kontúrban megőrzi az első forrásélből
származó kezdőpontot, bejárási irányt és a gyűrűk sorrendjét. A már ismert
STL így megtarthatja a meglévő varrat- és utazóútvonalát. Ez a lépés a
gráf döntéseitől elkülönül. Egy forrásfájl háromszögeinek átrendezése
változtathatja a megtartott bejárást, a kontúr topológiai érvényességét
és diagnosztikáját az irányítatlan élgráf alapján határozzuk meg.

| STL és lépés | Kontúrok régi → új | Összes lerakott térfogat régi → új (mm³) | Maximális mintavett kerületeltérés (mm) |
|---|---:|---:|---:|
| automatic_follow_cube, 0,25 mm | 8 → 8 | 85,36 → 85,36 | < 1,2 × 10⁻¹⁶ |
| automatic_follow_cube, 0,50 mm | 4 → 4 | 101,92 → 101,92 | < 1,2 × 10⁻¹⁶ |
| proba_20x20x5, 0,25 mm | 20 → 20 | 615,04 → 615,04 | < 1,2 × 10⁻¹⁶ |
| proba_20x20x5, 0,50 mm | 10 → 10 | 686,08 → 686,08 | 0 |
| demo_torus, 1,00 mm | 48 → 48 | 62 663,878867 → 62 663,878867 | < 1,1 × 10⁻¹⁴ |
| külön exportált gyűrű, 0,50 mm | 4 → 4 | 96,476020 → 96,476020 | < 1,2 × 10⁻¹⁶ |

A távolságmérés mindkét pálya csúcsait és élközéppontjait vetette össze a
másik pálya szakaszaival. A négy dobozpróbán minden pályapont, szakaszadat
és ágyra igazítási adat egyezett a generált szakaszazonosítókon kívül.
A tórusz és a külön gyűrű esetén a varrat, bejárási irány, mintaszám és
teljes geometriai úthossz egyezett. Néhány bitnyi koordinátaeltérés
keletkezett a determinisztikus csomópont-képviselő miatt. Az egyes
rétegekben a mozgástípusonként összegzett extrúziós térfogat mind a hat
próbán változatlan volt.

Kilenc projektmodell külön próbáján nyolc modell kontúr-, kitöltési és
utazószakaszainak száma és összes lerakott térfogata egyezett. A nem vízzáró
`definy test snakes.stl` a 10,694827 mm-es próbalépéssel a 2. rétegben,
`z = 16,042241 mm`-en `BRANCHED_GRAPH` hibát ad. Egy komponensben 1-es és
3-as fokszámú csúcs is volt. Két szigorúbb ponttűréssel is ugyanez az
elágazás maradt. A régi kód ezen a síkon 14 nyitott kerületet adott vissza.

Futtatott ellenőrzések

```sh
.venv-dev/bin/python -B tests/test_planar_contour_topology.py -v
.venv-dev/bin/python -B tests/test_planar_layer_height.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline
.venv-dev/bin/python -E -m unittest -v \
  core.machine.test_mesh_raster core.machine.test_calibration_sweep \
  core.machine.test_path_point_evaluator core.learning.test_learning_db
git diff --check
```

Mind a 28 új teszt és a TASK-MATH-01 mind a 14 tesztje sikeres. A teljes
pipeline 159 tesztet, a kapcsolódó modulok 55 tesztet futtattak sikeresen,
kihagyás nélkül. A `_planar_layers()` és a `_infill_lines()` a kiinduló
forrással egyezik. A Git HEAD továbbra is `fa517ef`.

**GATE-3 PASS.** A kiinduló munkaverzió rétegmagasság-számítása,
extrúziója és az érvényes referencia-STL-ek pályája a mért tartományban
megmaradt.

| Kapu | Állapot |
|---|---|
| GATE-0 · Kiinduló algoritmus és hibareprodukció | PASS |
| GATE-1 · Gráfelméleti és geometriai invariánsok | PASS |
| GATE-2 · STL és hibás metszetek diagnosztikája | PASS |
| GATE-3 · Regresszió, kompatibilitás és determinizmus | PASS |

## Módosított fájlok

- [Aktív szeletelő](../../versions/v2.0.12/source/core/slicer.py) ·
  A háromszögmetszet eredetének megőrzése és a rétegdiagnosztika átadása.
- [Metszeti gráf](../../versions/v2.0.12/source/core/slicing/planar_contours.py) ·
  Pontazonosítás, komponensek, geometriai ellenőrzés és zárt körök.
- [Tesztek](../../tests/test_planar_contour_topology.py) · Gráf-, STL-,
  diagnosztikai és determinisztikai esetek.
- [Jelentés](TASK-MATH-02_REPORT.md) · Kiinduló és végső eredmények.

## Fennmaradó korlátok

A vizsgálat az adott sík metszetét ellenőrzi. A koplanáris felület
kitöltését és az STL teljes térbeli topológiájának minősítését a meglévő
konvenció kezeli. A planáris kitöltő továbbra is külön kapja a gyűrűket,
így a kitöltés lyukkezelése a korábbi algoritmusé. A módszer a végpontok
tárolt felbontásán dolgozik. Az eredeti, ábrázoláskor elvesztett részletek
ebből nem állíthatók vissza.
