# TASK-MATH-04 · Egzakt geometriai cache-azonosság

## Kiinduló állapot

A munka az `evolve-03` ág v2.0.12 munkamappájában történt, a TASK-MATH-01–03
módosításaival együtt. A Git HEAD `fa517ef`, commit nem készült. Az aktív forrás a
`versions/v2.0.12/source/core`.

A forrásaudit eredménye:

| Elem | Szerep |
|---|---|
| `SliceCache` ([reference_layer_sequence.py](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py)) | LRU-cache, legfeljebb 4096 bejegyzés. A `SliceResult` objektumokat tárolja |
| `LayerSequenceBuilder.step` | A cache egyetlen közvetlen hívója. Rétegenként kulcsot képez, találatkor a tárolt eredményt adja vissza |
| `ReferencePlanePreview.layer_cache` ([reference_plane_preview.py](../../versions/v2.0.12/source/core/ui/reference_plane_preview.py)) | A GUI egy közös példányt használ minden rétegsorozathoz és modellállapothoz |
| Egysíkos előnézet (`update_view`) | Nem használ cache-t. Az állapotazonosító már a TASK-MATH-03 óta egzakt `context_sha256` |
| `mesh_identity` | A reprezentációs SHA-256 a `MeshData` objektumon egyszer számolódik (`cached_property`) |

### A `slice_mesh` tényleges bemenetei

A `rps.slice_mesh(md, plane, max_tilt_deg)` eredményét az alábbi bemenetek határozzák meg:

- A háló csúcs- és háromszögtömbje. A határok, az átló, a tolerancia és az élincidencia mind ezekből származik.
- A `ReferencePlane` minden mezője: irány, dőlés, Z, origó, normális és a síkbeli `u`, `v` bázis. A sík objektum maga is része a visszaadott eredménynek.
- A `max_tilt_deg`. Ez dönti el a `usable` értékét és egy figyelmeztetés megjelenését.
- A `_REL_TOL` relatív távolságtolerancia.
- A függvénybe beégetett állandók: a töredékhossz-szorzó 10, az érintő hurkok rácsa 1e3·tol, a dőlési ráhagyás 1e-9°.

A rétegsorozat címkéje, módja, lépésköze, azonosítója és a megjelenítési beállítások
nem bemenetei a metszésnek.

## GATE-0 · Kerekítésből eredő kulcsütközés

A régi kulcs `(model_id, direction, round(tilt, 9), round(z, 9), round(max_tilt, 9))`
volt. A pivot, az origó és a bázis nem szerepelt benne. Az eltérő síkok tehát egy
kulcsot kaptak, ha 9 tizedesjegyre azonosra kerekültek. Egy ilyen kerekítési
tartományba z = 5 körül 1 125 899, z = 1000 körül 8797, z = 10⁵ körül 69 különböző
float64 érték esik. A mérés pontos bitszámlálással készült.

A reprodukció a `scripts/task_math_04.py gate0 --label baseline` futtatás, még a
módosítás előtt. Kimenete a `headless_results/task_math_04/gate0_baseline.json`.
Minden esetben két rétegsorozat futott ugyanazzal az élő `LayerSequenceBuilder`
és közös `SliceCache` mellett. A második sorozat visszaadott metszetét egy friss
számítással vetettük össze.

| Eset | Kért síkok | Régi kulcs | Visszaadott (cache) | Helyes (friss) |
|---|---|---|---|---|
| L-hasáb, lépcsőlap z = 5-nél | z = 5 − 3e-10, majd 5 + 1e-10 | azonos, `z = 5.0` | 12 pontos kontúr, 100 mm², 40 mm, sík z = 4,9999999997 | 8 pontos kontúr, 50 mm², 30 mm, sík z = 5,0000000001 |
| Ugyanez \|x\|, \|y\| = 10⁶ eltolással | ugyanaz | azonos | 100 mm² | 50 mm² |
| Kocka, egy ULP | z = 5 és `nextafter(5)` | azonos | idegen kontúr, eltérés 8,9e-16 mm | – |
| Kocka, S1 dőlés | 15° és `nextafter(15°)` | azonos | idegen sík és kontúr, eltérés 1,8e-15 mm, terület az utolsó biten eltér | – |
| `max_tilt` | 30 és 30 + 4e-10, a dőlés 30 + 1,2e-9 | azonos | `usable = False` + figyelmeztetés | `usable = True`, figyelmeztetés nélkül |

**Tényleges geometriai következmények.** Az L-hasábnál a kulcsütközés topológiailag
és geometriailag hibás metszetet adott. A szelvény mérete 10 × 10 mm helyett
5 × 10 mm, a terület kétszeres. A rétegben tárolt síkadatok (`z_level_mm`, origó)
a másik, korábban kért síkéi lettek, nem a builder által ténylegesen kért értékek.
A sík egyetlen ULP-nyi eltolása ugyanezen a hálón szintén 100 → 50 mm²-es váltást
okoz (z = 5,0 és `nextafter(5,0)`). Az egzakt kulcs ezért nem csupán formai
követelmény. A sima felületű eseteknél az eltérés a kerekítési hiba nagyságrendjében
volt. Ezt is idegen eredménynek tekintjük, mert a visszaadott sík nem a kért sík.

A GATE-3 tesztfolyamatában a régi szabály a teljesen szokványos bemenetek mellett is
téves találatokat adott volna (31–35 a négy közül három modellen, lásd alább). A
felezett lépésközű sorozat síkjai lebegőpontos összegzés miatt néhány ULP-vel
eltértek az eredeti sorozat síkjaitól.

**GATE-0 PASS.**

## GATE-1 · Egzakt kulcs, szerializálás, integritás

### Az új kulcs pontos tartalma

A kulcs `SliceCacheKey(digest, payload, mesh_sha256, algorithm, schema)`, a
`slice_cache_key(mesh_sha256, plane, max_tilt_deg)` függvény állítja elő. Ugyanez
a függvény `SliceCache.key` néven is elérhető.

```
payload = ASCII "FIVEAXIS_SLICE_CACHE_V2"            (cache-séma)
          NUL ASCII "FIVEAXIS_REFERENCE_PLANE_SLICE_V1" (rps.SLICE_ALGORITHM_VERSION)
          NUL ASCII mesh_sha256 (64 hex)          (TASK-MATH-03 reprezentációs hash)
          NUL <q  direction_index
              <14d tilt, z, origin[3], normal[3], u[3], v[3]
              <2d  max_tilt_deg, rps._REL_TOL
digest  = "slk-" + SHA-256(payload)
```

A változó hosszúságú mezők nem tartalmaznak NUL bájtot, a bináris rész fix hosszú,
így a kódolás injektív. A dict-kulcs a digest. A találathoz azonban a teljes
`SliceCacheKey` egyezése kell, ami a payload bájtonkénti összevetését is jelenti.
Így egy elméleti SHA-256-ütközés sem adhat hamis találatot.

- **Veszteségmentesség.** A lebegőpontos mezők nyers IEEE-754 little-endian bitjei
  szerepelnek, ugyanabban a `<f8` konvencióban, mint a TASK-MATH-03 hálóhash-ében.
  Kerekítés nincs. Az előjeles nulla megmarad, mert a visszaadott sík hordozza:
  a `z = −0.0` egy `−0.0`-s `z_level_mm`-et ad. A NaN, a ±∞, a bool és a
  float64-re pontosan nem alakítható érték (pl. `longdouble` 4 + 2⁻⁶⁰)
  `UncacheableSliceInput` hibát ad. A rövidített `mdl-…` azonosító helyett a
  teljes SHA-256 szükséges.
- **Nincs automatikus síkazonosítás.** Az ellentétes normális, a fordított `u`, `v`
  bázis (pl. az 1-es és a 37-es irány 0°-on) és az eltérő pivot eltérő kulcsot ad,
  még ha a ponthalmaz azonos is. Ezekben az esetekben a kontúrok síkkoordinátái
  vagy a visszaadott síkadatok ténylegesen különböznek.
- **Kizárt mezők.** A sorozat címkéje, a lépésköz, a mód, a sorozat- és
  rétegazonosító és minden megjelenítési beállítás kimarad. Két eltérő lépésközű
  sorozat a bitre azonos síkjain közös bejegyzést használ (teszt 9 és GUI-teszt).
- **Újrahasznosítás.** A modellazonosság a TASK-MATH-03 `representation_sha256`
  értéke, amelyet a `MeshData` egyszer számol ki. Az `is_sha256` ellenőrzést szintén
  átvettük. A `context_sha256` JSON-kódolása helyett nyers bitkódolás készült, mert
  a JSON-út ezen a gépen kulcsonként ~100 µs volt, a nyers bitkódolás ~21 µs. A
  kódolási konvenció (`<f8`, verziójel, NUL elválasztó) azonos maradt.
- **A bemenet változatlan.** A builder előbb elkészíti a `ReferencePlane`
  objektumot, ebből képezi a kulcsot, és ugyanezt adja a `slice_mesh`-nek. A kulcs
  nem módosítja a bemenetet.

### Tárolási és érvénytelenítési szerződés

| Művelet | Viselkedés |
|---|---|
| `put(key, result)` | Csak aktuális `SliceCacheKey` fogadható el, más esetben `TypeError`. A tárolás előtt újraszámolt kulcsnak egyeznie kell (`mesh_sha256`, sík, `max_tilt`). Más bemenet eredménye `False`-t ad és a `refused_puts` nő. A tárolt adat privát pillanatkép: a tömbök `bytes`, a kontúrok és figyelmeztetések tuple-ök, a bejegyzés `frozen` dataclass, mellette SHA-256 tartalmi digest. A hívó objektumára nem marad hivatkozás |
| `get(key)` | Akkor találat, ha a séma, a teljes kulcs és a tartalmi digest is egyezik. Ilyenkor új, írható `SliceResult` másolatot ad vissza. Más esetben a bejegyzést törli, a `rejected` és a `misses` nő, a hívó pedig friss számítást végez |
| Régi és inkompatibilis adat | A régi tuple-kulcsok és a V1 sémájú vagy nyers `SliceResult` bejegyzések soha nem adnak találatot. Ugyanígy nem ad találatot a más algoritmusverziójú, a megcsonkított és a módosított bejegyzés |
| Méretkorlát, törlés | Változatlan: 4096 bejegyzés, LRU (`move_to_end`, a legrégebbi kiesik), `clear()` |
| Statisztika | `entries`, `hits`, `misses`, `max_entries`, valamint az új `rejected`, `refused_puts`, `uncacheable`, `approx_bytes`, `schema` |

**GATE-1 PASS.** A 16 kötelező esetet és két kiegészítő esetet (előjeles nulla,
LRU-korlát) a [test_slice_cache_identity.py](../../tests/test_slice_cache_identity.py)
fedi le. Minden eset a tényleges `SliceResult` tartalmát hasonlítja: a sík összes
mezőjét bitre, a kontúrpontokat és síkkoordinátákat bájtra, a hosszt, az előjeles
és a nettó területet, a zártságot, a fészkelést, a kontúrszámot, a státuszt, a
`usable` értéket, a figyelmeztetéseket és a diagnosztikai számlálókat. Sorozatoknál
ehhez jönnek a párok, a nem szomszédos sértések és a sorozatállapot.

| # | Teszt | Ellenőrzött eredmény |
|---|---|---|
| 1 | Azonos bemenet | Azonos kulcs, a második sorozat 100% találat, egyezik a cache nélküli sorozattal |
| 2 | 1 ULP síkeltolás | Régi kulcs azonos, új eltér, 0 találat, a visszaadott z a kért z |
| 3 | 9 tizedesre azonos síkok | L-hasáb: friss 100 / 50 mm², a cache-ből is 50 mm² |
| 4 | Normális minimális módosítása | `nextafter` dőlés és normáliskomponens: három különböző kulcs |
| 5 | Ellentétes normális | Más kulcs, más sík az eredményben, nincs kereszttalálat |
| 6 | Más lokális bázis vagy origó | 1/37 irány, fordított u, v és más pivot: más kulcs, eltérő `points_2d` |
| 7 | Metszési tolerancia | `_REL_TOL` = 1e-6: más kulcs, eltérő `touching_vertices` és figyelmeztetés |
| 8 | Más modell | Más reprezentáció, más kulcs. A címke változása találat, idegen modellnél 0 |
| 9 | Más számítási kontextus | `max_tilt` 30 / 20: `usable` True / False, 0 találat. A felezett lépésköz a közös síkokon talál |
| 10 | NaN és végtelen | Tíz hibás bemenet `UncacheableSliceInput`. Régi kulccsal a `put` `TypeError`. NaN/∞ `max_tilt`-tel a sorozat cache nélkül és cache-sel is hibát ad, a cache üres marad |
| 11 | Nagy koordináták | 10⁶ eltolás: a régi kulcs azonos, az új eltér, a terület 100 / 50 mm² helyes |
| 12 | Csúcsot vagy élt érintő síkok | Tíz egymáshoz közeli sík, mind külön kulccsal. Mindegyik a saját friss eredményét adja; z = 5 és `nextafter(5)` 100 / 50 mm² |
| 13 | Régi bejegyzés | V1 tuple, nyers V2-érték, V1 séma, régi algoritmus és csonka bejegyzés: mind elutasítva (`rejected` = 5), a builder újraszámol |
| 14 | Külső módosítás | A hívó objektumának és a visszaadott másolatnak a módosítása nem hat a tárolt adatra. A `frozen` bejegyzés megkerülése az integritásellenőrzésen elbukik. Idegen eredmény tárolása elutasítva |
| 15 | Külön Python-folyamat | Két különböző `PYTHONHASHSEED` mellett azonos digest, egyezik a helyi értékkel |
| 16 | Cache nélkül és cache-ből | S0, S1, S2 ramp és S2 crossing módban a hiány- és a találati út bájtra azonos a cache nélküli sorozattal, a `to_json` is azonos |

## GATE-2 · STL, referenciasík, rétegsorozat és GUI

- **STL.** A 15. teszt a `tests/fixtures/automatic_follow_cube.stl` fájlt
  `load_stl` → `prepare_mesh` úton tölti be. A GATE-3 mérése négy STL-modellen
  futott, köztük generált bináris STL-en is. Minden találatot friss számítással
  ellenőriztünk.
- **Referenciasík.** A `ReferencePlane.make` és a közvetlenül módosított síkok
  (`dataclasses.replace`) a kulcson keresztül ugyanazt a `slice_mesh` eredményt
  adják.
- **Rétegsorozat.** A builder már csak a ténylegesen átadott síkkal kérdez a
  cache-ből. A korábbi utólagos `mesh_sha256`-ellenőrzés helyét a teljes kulcs
  egyezése vette át. A `sequence_id`, a `model_id` és a `require_matching_mesh`
  (TASK-MATH-03) változatlan.
- **GUI.** Új, offscreen teszt készült:
  [test_main_window_slice_cache.py](../../versions/v2.0.12/source/core/ui/test_main_window_slice_cache.py).
  A főablak közös `layer_cache`-ével az ismételt generálás 100% találat. Az
  egysíkos előnézet nem érvényteleníti a cache-t. Skálaváltás után 0 idegen
  találat van. A 2 mm-es lépésköz a 4 mm-es sorozat síkjain talál, a többit
  kiszámolja. Minden réteg bájtra egyezik a cache nélküli számítással. A GUI
  felépítése és kódja nem változott.

**GATE-2 PASS.**

## GATE-3 · Regresszió, teljesítmény, korábbi feladatok

### Tesztek

| Ellenőrzés | Eredmény |
|---|---:|
| TASK-MATH-04 új tesztek | 18/18 |
| TASK-MATH-04 GUI-teszt | 2/2 |
| TASK-MATH-01 (`test_planar_layer_height.py`) | 14/14 |
| TASK-MATH-02 (`test_planar_contour_topology.py`) | 28/28 |
| TASK-MATH-03 (`test_model_identity.py`) | 29/29 |
| Pipeline-csomag (160 korábbi + 1 új burkoló) | 161/161 |
| Learning-csomag | 133/133 |
| GUI-csomag, offscreen Qt (82 korábbi + 2 új) | 84/84 |
| Render-csomag | 6/6 |
| `git diff --check` | hibátlan |

A négy csomag kilépési kódja 0, kihagyott teszt nem volt.

A TASK-MATH-03 egyik tesztjében
(`test_cache_recomputes_a_foreign_slice_under_a_current_key`) a régi, ötparaméteres
`cache.key(...)` hívás az új `cache.key(mesh_sha256, plane, max_tilt)` hívásra
változott. A teszt szándéka megmaradt: idegen metszet nem kerül a kulcs alá, a
sorozat újraszámol, és a helyes metszetet tárolja. Más TASK-MATH-01–03 teszt nem
változott.

Futtatott parancsok:

```sh
.venv-dev/bin/python -B scripts/task_math_04.py gate0 --label baseline   # a módosítás előtt
.venv-dev/bin/python -B scripts/task_math_04.py gate0 --label fixed
.venv-dev/bin/python -B scripts/task_math_04.py bench
.venv-dev/bin/python -B tests/test_slice_cache_identity.py -v
.venv-dev/bin/python -B tests/test_model_identity.py -v
.venv-dev/bin/python -B tests/test_planar_layer_height.py -v
.venv-dev/bin/python -B tests/test_planar_contour_topology.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite learning --suite gui --suite render
git diff --check
```

### Teljesítmény

A mérési környezet Intel macOS 12.7.6, CPython 3.9.6 és NumPy 1.26.4. Minden modellen
S1 sorozat futott (3. irány, 15°), a lépésköz a modellmagasság 1/40-e. Az időértékek
rétegenkénti mediánok. A „kulcs + találat” a builder tényleges találati útja. A
nyers adat a `headless_results/task_math_04/bench.json`.

| STL | Csúcs / lap | Réteg | Kulcs µs (régi) | Találat µs | Kulcs + találat µs | Cache nélkül µs | Gyorsulás | Put µs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| automatic_follow_cube.stl | 8 / 12 | 98 | 33,6 (4,9) | 53,5 | 68,7 | 688 | 10× | 139 |
| modellsphere.stl | 482 / 960 | 39 | 20,7 (2,6) | 54,2 | 78,1 | 1 600 | 20× | 83 |
| definy test snakes.stl | 1 626 / 3 238 | 45 | 21,3 (2,6) | 88,6 | 114,6 | 4 479 | 39× | 124 |
| icosphere s6, generált bináris STL | 40 962 / 81 920 | 39 | 22,7 (3,0) | 165,4 | 210,3 | 23 286 | 111× | 218 |

A teljes sorozat (generálás és validálás) ideje cache nélkül, illetve 100%-os
találattal: 150 → 95, 127 → 61, 330 → 156 és 1093 → 300 ms. A találati út a régi
dict-keresésnél drágább, mert integritást ellenőriz és másolatot ad. A kis kocka
kivételével azonban 2%-nál kisebb része a cache nélküli metszésnek. A gyorsítótár
haszna megmaradt.

**Találati arány.** A tesztfolyamat négy sorozatból állt: hideg futás, ismétlés,
felezett lépésköz, majd `max_tilt` = 20. Ezt egy ellenséges folyamat egészítette ki,
amelyben a lépésköz 1e-10 mm-rel módosult. Minden találatot friss `slice_mesh`
eredménnyel vetettünk össze.

| STL | Lekérdezés | Új találat | Bitre ismételt sík | Téves új találat | Régi kulcs találata / ebből téves | Ellenséges: új / régi téves |
|---|---:|---:|---:|---:|---:|---:|
| cube | 491 | 192 (39%) | 192 | 0 | 196 / 4 | 0 / 7 |
| modellsphere | 196 | 43 (22%) | 43 | 0 | 78 / 35 | 0 / 3 |
| snakes | 225 | 56 (25%) | 56 | 0 | 90 / 34 | 0 / 4 |
| icosphere s6 | 196 | 47 (24%) | 47 | 0 | 78 / 31 | 0 / 5 |

Az új találatok száma minden modellen egyenlő a bitre ismételt kérések számával.
Ez azt jelenti, hogy nincs szükségtelen érvénytelenítés. A régi szabály többlet-
találatai hibásak voltak, téves találati arányuk 2–45%. A hálóhash
folyamatonként és modellenként egyszer számolódott (`_mesh_sha256` hívásszám = 1).

**Memória.** A `tracemalloc` a feltöltött cache teljes többletét mérte.

| STL | Bejegyzés | Tömbbájt | Mért többlet (bájt) | Bájt / bejegyzés |
|---|---:|---:|---:|---:|
| cube | 98 | 27 640 | 134 397 | 1 371 |
| modellsphere | 39 | 106 640 | 139 261 | 3 571 |
| snakes | 45 | 291 200 | 346 367 | 7 697 |
| icosphere s6 | 39 | 941 280 | 975 973 | 25 025 |

A régi cache ugyanazokat a `SliceResult` objektumokat tartotta életben, mint a
rétegek, közös és módosítható hivatkozással. Az új cache saját bájtmásolatot tart.
A bejegyzésenkénti többlet a kontúrtömbökön felül ~1 kB. Amíg egy sorozat rétegei
is élnek, ugyanaz a metszet két példányban van jelen.

**GATE-3 PASS.**

## Kapuk

| Kapu | Állapot |
|---|---|
| GATE-0 · Kerekítési kulcsütközés reprodukciója | PASS |
| GATE-1 · Egzakt kulcs, szerializálás, cache-integritás | PASS |
| GATE-2 · STL, referenciasík, rétegsorozat, GUI | PASS |
| GATE-3 · Regresszió, teljesítmény, TASK-MATH-01–03 | PASS |

## Módosított fájlok

- [reference_layer_sequence.py](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py) ·
  `SLICE_CACHE_SCHEMA`, `UncacheableSliceInput`, `SliceCacheKey`,
  `slice_cache_key`, immutábilis `_CacheEntry` és az új `SliceCache`. A builder
  a ténylegesen átadott síkból képzi a kulcsot.
- [reference_plane_slicing.py](../../versions/v2.0.12/source/core/slicing/reference_plane_slicing.py) ·
  Csak az új `SLICE_ALGORITHM_VERSION` állandó. A metszési számítás nem változott.
- [test_model_identity.py](../../tests/test_model_identity.py) · Egy hívás átállítva
  az új kulcs-API-ra.
- Új fájlok: [test_slice_cache_identity.py](../../tests/test_slice_cache_identity.py),
  [test_main_window_slice_cache.py](../../versions/v2.0.12/source/core/ui/test_main_window_slice_cache.py),
  [task_math_04.py](../../scripts/task_math_04.py), a
  `headless_results/task_math_04/` mérési kimenetei (`gate0_baseline.json`,
  `gate0_fixed.json`, `bench.json`) és ez a jelentés.

Nem változott a metszési matematika, a rétegmagasság- és orientációszámítás, a
kontúrtopológia, az infill, a gépprofil, a kinematika, az ütközésvizsgálat, az
EVOLVE, a GUI felépítése és egyetlen archivált bizonyíték sem. Új függőség és G-code
nem készült.

## Fennmaradó korlátok

- **A `SLICE_ALGORITHM_VERSION` kézi karbantartást igényel.** A `slice_mesh`
  beégetett állandói (10, 1e3, 1e-9) nem külön kulcsmezők. A függvény eredményét
  érintő bármely változtatásnál a verziót kézzel kell léptetni. A `_REL_TOL` külön
  kulcsmező.
- **A találati arány közeli síkoknál csökken.** A lebegőpontos összegzés miatt
  néhány ULP-vel eltérő síkok (pl. felezett lépésköz) már nem kapnak régi
  találatot. Ez szándékos, mert ezek a régi találatok hibásak voltak.
- **Kétszeres tárolás.** Amíg a rétegek élnek, a metszet a rétegben és a cache
  pillanatképében is jelen van. A méretkorlát változatlanul 4096 bejegyzés. Nagy
  hálónál (25 kB/bejegyzés) ez legrosszabb esetben ~100 MB.
- **Az integritás ellenőrzés, nem hitelesítés.** A tartalmi SHA-256 a véletlen
  vagy belső módosítást ismeri fel. A folyamatba belenyúló támadó ellen nem véd.
- **A cache csak memóriában él.** Perzisztens slice-cache nincs, így a régi séma
  csak a futás közbeni bejegyzéseket érinti. A régi, ötparaméteres
  `SliceCache.key(model_id, direction, tilt, z, max_tilt)` API megszűnt.
- **Nem véges `max_tilt` mellett nincs sorozat.** A TASK-MATH-03 sorozatazonosítója
  miatt egy NaN vagy végtelen `max_tilt` cache nélkül is hibát ad. Az
  `uncacheable` út ezért csak a közvetlen kulcs-API-n keresztül érhető el.
- **Az egysíkos előnézet nincs gyorsítótárazva.** Ez a korábbi viselkedés. Minden
  állapotváltás friss számítás.
