# PERIMETER-ROBUSTNESS-01 – A MATH-10 perimeter-offset általános megerősítése

**Állapot:** kész (2026-12-06). A munka az `evolve-03` ágon, commit nélkül maradt.

**Minősítés:** csak geometria. A fizikai státusz `NOT_QUALIFIED`, gyártásra `NOT_READY`. Nem készült G-code, nem volt gépmozgás, teljes regresszió vagy commit. A tesztfutások részhalmazok (`SUBSET_COMPLETED`), nem PASS.

**Futáskönyvtár:** `headless_results/perimeter_robustness_01/run_20261206T1639Z_offset/`, a továbbiakban `RUN/`.

## 0. Röviden

1. **A hét `ZERO_LENGTH_EDGE` hibának egyetlen közös oka van.** A befelé tolás egy kontúrélt majdnem teljesen elfogyaszt, és a τ kontúrtűrésnél rövidebb, de valódi maradék él keletkezik. A kernel ezt pontosan számolja, a kimenet ellenőrzése viszont τ-n belül összevonja a pontokat, ezért nulla hosszú élt jelez.
2. **Az új, opt-in szabály mind a hetet megoldja**, és azt a három további hibás réteget is, amelyet a mintavétel talált (10/10). A pálya legfeljebb 0,017 µm-t mozdul, mindig az anyag belseje felé.
3. **A régi működés nem változott.** Alapértelmezésben a kód a feladat előttivel azonos eredményt ad (17/17 ellenőrzött metszet). Bekapcsolt szabállyal is bitre azonos minden metszet, amelyet a MATH-10 eddig elfogadott (92/92).
4. **A hét modellből egy szeletelhető végig: a lámpás (008).** Mind az 578 rétege hibátlanul lefutott, infillel együtt. A másik hatot későbbi rétegekben kontúrhiba állítja meg. Ez nem offsethiba, és nem része ennek a feladatnak.
5. **Döntésre vár:** az új tesztek átnézése a registryben (`PENDING`).

## 1. A hét hiba oka

Beállítások a rögzített batch-futás szerint: `robust` geometria-mód, rétegmagasság 0,2 mm, vonalszélesség 0,4 mm, tehát az offset d = 0,2 mm. A τ a modell legnagyobb méretének 10⁻⁷-szerese. A fájlok és a geometria azonosítója mind a hét modellnél egyezik a batch-futáséval.

| Modell | Réteg | τ (mm) | Maradék él (mm) | Él/τ | Gyűrű be → ki |
|---|---|---|---|---|---|
| 001 Santa | 24 | 8,00e-6 | 2,86e-6 | 0,36 | 1 → 1 |
| 002 albero_natale_1 | 144 | 1,90e-5 | 4 × 1,45e-5 | 0,76 | 8 → 8 |
| 003 deer_doe | 9 | 1,61e-5 | 7,55e-6 | 0,47 | 4 → 4 |
| 008 lámpás | 38 | 1,16e-5 | 4 × 1,39…1,60e-6 | 0,12–0,14 | 1 → 1 |
| 012 nobody-reflection | 5 | 1,17e-5 | 1,45e-6 | 0,12 | 24 → 8 |
| 014 zen-frog | 1 | 1,50e-5 | 3,41e-7 | 0,02 | 1 → 1 |
| 016 vejce | 26 | 3,05e-5 | 1,71e-5 | 0,56 | 1 → 1 |
| *003 deer_doe (új)* | 89 | 1,61e-5 | 7,82e-6 | 0,49 | 4 → 4 |
| *014 zen-frog (új)* | 568 | 1,50e-5 | 1,26e-5 | 0,84 | 1 → 1 |
| *016 vejce (új)* | 847 | 3,05e-5 | 1,28e-5; 6,28e-6 | 0,42; 0,21 | 2 → 2 |

A lehetséges okok vizsgálata mind a 10 esetben ugyanazt adta:

| Lehetséges ok | Eredmény |
|---|---|
| Hibás offset-kernel | Nem. A kernel racionális számokkal, pontosan számol; a gyűrűk a d távolságot tartják. |
| Kerekítés vagy gyűrűátalakítás | Nem. A pontos és a lebegőpontos élhossz egyezik, kerekítésből eredő dupla pont nincs. |
| Valóban eltűnő részlet | Nem ez okozta a hibát: a kernel egyetlen gyűrűt sem dobott el. A 012 modell 24 → 8 gyűrűje külön jelenség, lásd 4. pont. |
| **A tűrés eltérése** | **Igen.** A kernel a τ-nál rövidebb élt is megtartja, az ellenőrzés viszont összevonja. Ha az ellenőrzés a legrövidebb él felével mint tűréssel fut, mind a 10 metszet átmegy. |

A hiba ezért nem modellfüggő: bármelyik modellnél előfordulhat, ahol egy él hossza épp az offset határára esik.

## 2. Az új szabályok

Új modul: `core/slicing/perimeter_normalization.py`, verziója `PERIMETER_NORMALIZATION_V1`. Csak akkor fut, ha a hívó `PerimeterNormalizer`-t ad át.

| Szabály | Mit tesz |
|---|---|
| `OFFSET_EXACT_DUPLICATE_VERTEX_V1` | Az azonos lebegőpontos pontra kerekedő csúcsokat számolja. Az összevonás a MATH-10 meglévő működése. |
| `OFFSET_RESIDUAL_EDGE_V1` | **Ez a javítás.** Egy gyűrű egymást követő, τ-n belüli csúcsaiból egyet tart meg. |
| `OFFSET_TOPOLOGY_CHANGE_V1` | Csak jelent: eltűnt vagy kettévált sziget, összeolvadt vagy kinyílt lyuk, eldobott gyűrű. Nem változtat semmit. |
| `OFFSET_REGION_CERTIFICATE_V1` | Elfogadási feltétel minden javított metszetre. |
| `OFFSET_AMBIGUOUS_CONTACT_V1` | Csak elutasít: bezáródó nyak, összeérő falak, τ-nál szélesebb csúcscsoport, metsződés. |

**Miért biztonságos a javítás:**
- csak olyan csúcsot töröl, ahol a pálya balra fordul vagy egyenes (az anyag balra van), ezért a pálya csak az anyag felé mozdulhat;
- új koordináta nem keletkezik;
- az eltérés legfeljebb τ.

**A tanúsítvány** a kerneltől függetlenül ellenőrzi:
- a gyűrűk számát, irányát és egymásba ágyazását;
- a legalább d távolságot az anyaghatártól (csak lebegőpontos kerekítési ráhagyással);
- hogy minden gyűrű anyagban fut, és minden lyuk szabad marad.

Ha bármelyik sérül, a metszet elutasítva marad az eredeti MATH-10 hibakóddal, és egy `PERIMETER_NORMALIZATION_…` kód megadja az okot.

**A GR-ből átvett részek:** a τ-csoportosítás, a gyűrűellenőrzés, a policy-azonosító és a tudástár sémája. A GR pontválasztását nem vettem át, mert a koordináta szerint legkisebb pontot tartja meg, és ez akár τ-val is csökkenthetné a távolságot az anyaghatártól.

## 3. Ellenőrzés a valódi modelleken

Mintavétel: a hibás réteg, a szomszédai és az egész magasságból vett rétegek, összesen 102 metszet (`RUN/verify_a/`).

| Vizsgálat | Eredmény |
|---|---|
| MATH-10 által elfogadott metszet, bekapcsolt szabállyal | 92/92 bitre azonos, a statisztikával együtt |
| Eddig hibás metszet | 10/10 megoldva |
| Alapértelmezett út a feladat előtti kóddal összevetve | 17/17 azonos |
| Legnagyobb eltérés | 1,71e-5 mm (0,56 τ); arányban a legnagyobb 0,84 τ |
| Távolság az anyaghatártól, d-hez képest | legrosszabb −5,4e-14 mm (kerekítés) |
| Infill-próba (20 % és 97,5 %, 0° és 90°) | a vonalszám azonos a javítatlan gyűrűkével, a hosszeltérés legfeljebb 1,4e-7 mm, minden vonal az anyagban |
| Futásidő | 276,5 s helyett 279,7 s (+1,2 %) |

A 102 metszetből egyet (deer_doe 10. réteg) már az offset előtt elutasít a kontúrellenőrzés.

### Végigfuttatott modellek

**Lámpás (008):** a rögzített batch-futásban a 38. rétegnél elakadt, most mind az 578 rétege elkészült (`RUN/batch_lantern/`, 941 s).
- 7 réteget kellett javítani: 38., 133., 270., 282., 287., 292. és 427.; összesen 15 csúcs törlődött, a legnagyobb eltérés 1,06e-5 mm.
- Elutasított metszet nem volt.

**Santa (001):** 285 réteg (0–284.) átment, ebből kettő javítva (24. és 278.). A 285. rétegnél kontúrhiba állította meg (`RUN/batch_santa/`, 231 s).

## 4. Legitim topológiaváltozások

A befelé tolás a szálnál vékonyabb részleteket elhagyja. Ezt a MATH-10 eddig is így tette, csak nem jelentette.

A 102 metszetben 134 sziget maradt pálya nélkül: 133 a 012 modellben, 1 a 014-ben. Mindegyikről bizonyított, hogy a beírható sugara kisebb 0,2 mm-nél, tehát nem fér bele a szál (`RUN/vanished_b/`). Ugyanez igaz a lámpás 124 és a Santa 3 ilyen szigetére (`RUN/vanished_model/`).

A 012 modellben ezen felül 126 kinyílt lyuk, 22 kettévált sziget és 1 lyukösszeolvadás van a 15 vizsgált metszetben. **Gyakorlati következmény:** 0,4 mm-es vonallal a 012 modell finom részletei nem jelennek meg. Ez most a `perimeter_normalization.json`-ban rétegenként látszik.

## 5. Ami nyitva maradt

### A rögzített hat kontúrhiba
Külön rögzítve, megoldás nélkül (`RUN/knowledge/contour_failures.json`):

| Modell | Réteg | Hiba |
|---|---|---|
| definy test snakes | 105 | `SELF_INTERSECTION`, kétértelmű anyag |
| guinlet | 4 | `INTERSECTING_CONTOURS` |
| guinlet_flat_bottom | 0 | `INTERSECTING_CONTOURS` |
| koule1-meshed | 0 | `BRANCHED_GRAPH`, nyitott lánc |
| printable_trophy | 516 | `AMBIGUOUS_VERTEX` |
| voronoi_fox | 20 | `WINDING_CONSENSUS` |

### Kontúrhibák a hét modell többi rétegében
Mind az 5574 réteg kontúrját ellenőriztem, offset nélkül (`RUN/section_scan/`, 1178 s):

| Modell | Réteg | Hibás kontúrú | Első |
|---|---|---|---|
| 001 Santa | 400 | 5 | 285. |
| 002 albero_natale_1 | 950 | 3 | 714. |
| 003 deer_doe | 803 | 3 | 10. |
| **008 lámpás** | **578** | **0** | **–** |
| 012 nobody-reflection | 587 | 11 | 135. |
| 014 zen-frog | 731 | 9 | 113. |
| 016 vejce | 1525 | 121 | 73. |

A 152 hiba többsége `AMBIGUOUS_VERTEX`, tehát ez a következő kontúrfeladat legnagyobb csoportja.

### Egyéb
- A τ-n belül bezáródó nyak vagy fal továbbra is elutasítás, mert nem dönthető el, hogy összeér-e.
- A 002, 003, 012, 014 és 016 modell offsetje csak a mintarétegeken van ellenőrizve, nem mindegyiken.
- A szabály a Python API-ból és a `batch_slice.py`-ból kapcsolható be. A GUI és a `fiveaxis_headless.py` nem kapott kapcsolót, mert a UI-t nem módosíthattam.

## 6. Forrásváltozások

| Fájl | Változás |
|---|---|
| `core/slicing/perimeter_normalization.py` | új modul |
| `core/slicing/perimeter_offset.py` | `offset_rings(…, normalizer=None)`; a kimenet előállítása külön függvénybe került |
| `core/slicer.py` | `generate_planar_segments(…, perimeter_normalization=None)`; csak `HALF_WIDTH_INSET_V1` mellett, különben `ValueError` |
| `batch_slice.py` | új `--perimeter-normalization` kapcsoló, 6 új oszlop, modellenként egy JSON; kapcsoló nélkül a kimenet változatlan |
| `core/slicing/test_perimeter_normalization.py` | 40 új teszt |
| `tests/test_perimeter_normalization.py` | új wrapper a pipeline-csomaghoz |
| `scripts/test_id_registry.json` | 2 `PENDING` bejegyzés |

A `core/` útvonalak a `versions/v2.0.12/source/` alatt vannak. A diffek: `RUN/source_change/`.

## 7. Tesztek

| Futás | Eredmény |
|---|---|
| 15 tesztfájl a munkakönyvtárban (`RUN/tests_post_b/`) | 283 teszt sikeres, 0 kihagyás, `SUBSET_COMPLETED` |
| `test_planar_infill`, `test_triangle_index` ideiglenes másolatban (`RUN/tests_post_copy/`) | 36 teszt sikeres, 0 kihagyás, `SUBSET_COMPLETED` |
| Pipeline-felfedezés (`RUN/tests_discover/`) | 158 azonosító, egyezik a registryvel |
| Mutációs ellenőrzés (`RUN/mutation_c/`) | 23 szándékos hibából 23-at kiszűrtek az új tesztek |

**Két meglévő tesztfájl a munkakönyvtárban elbukik, nem e feladat miatt.** A `test_planar_infill` és a `test_triangle_index` a gyökérmappában keresi a `test.stl`-t és a `definy test snakes.stl`-t, ezek viszont már a `stl/` mappában vannak (`RUN/tests_post/`, FAILED). A fájlokat nem mozgattam vissza, és a teszteket sem írtam át. Az ideiglenes másolatban a forrás azonos volt, az STL-ek pedig a régi helyükön. Más, most nem futtatott teszteket is érinthet ugyanez.

**Az új tesztek lefedik:** hegyes sarkok, rövid élek, homorú nyakak, keskeny falak, lyukak és szigetek, eltűnő offset, elforgatás, eltolás és tükrözés, a τ két oldala, fölösleges csúcsok, tetszőleges gyűrűsorrend, infill, batch-kapcsoló, tudástár.

A teljes pipeline, a GUI- és a többi csomag nem futott.

## 8. Tudástár

A futás saját tudástára a meglévő 2-es sémával: `RUN/knowledge/perimeter_knowledge.sqlite`, JSON-exporttal.

- 19 szabály (14 meglévő és 5 új) és 875 megfigyelés, eredettel. Egy második, azonos gyűjtés 0 új megfigyelést adott.
- Elfogadott javítás: 17. Eredeti MATH-10 elutasítás, okkal együtt: 10. Elutasított szintetikus eset: 4.
- Topológiaváltozás: 669.
- Kontúrhiba: 158 (a rögzített 6 és a hét modell 152 hibája), mind nyitottként.

Az éles tudástár (`geometry_knowledge/`) és a tanulási adatbázis nem változott.

## 9. Állapot és költség

- **Állapotellenőrzés:** `RUN/state_post.json`. A HEAD és az index változatlan, csak a 6. pontban felsorolt fájlok módosultak; a UI-fájlok, az STL-ek és a korábbi bizonyítékok érintetlenek.
- **Gépidő:** összesen kb. 70 perc. A legnagyobb tételek: kontúrpásztázás 1178 s, lámpás 941 s, ellenőrzés 681 s, hibaelemzés 333 s, Santa 231 s.
- **Felülírt vagy félbemaradt futások, megőrizve:**
  - `sections_a`: rövid próba;
  - `diagnose`: a próbaszkript hibája miatt leállt;
  - `mutation`: egy mutációt nem szűrt ki, ezért új teszt készült (`test_narrow_walls_above_the_resolution_are_kept`);
  - `mutation_b`: a kimeneti mappa már létezett, csak a naplója maradt meg;
  - `vanished`: egy szomszédos szigetet is belemért;
  - `tests_post`: a fenti két STL-hiba.
