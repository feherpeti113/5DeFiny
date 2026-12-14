# TASK-MATH-07 · Determinisztikus varratpontkeresés

> Állapot: **PASS** (GATE-0…GATE-3). Alap: `evolve-03`, `math-01-06` →
> `be68b550374851fbe02149c3425b9aa67dad7288` (HEAD egyezik). Commit, tag, merge, push nem
> történt. A fizikai `NOT_QUALIFIED` állapot változatlan.

## Cél és hatókör

A planáris szeletelő (`core/slicer.py`) kerületeinek varratpontja, körüljárása és
kontúrsorrendje eddig a hálóháromszögek forrássorrendjéből adódott
(`connect_segments(preserve_order=True)`). A cél ezért egy geometriailag determinisztikus
varratválasztás volt, amely független a háromszögsorrendtől, a háromszögön belüli
csúcssorrendtől, a csúcsindexeléstől, a gyűrű kezdőpontjától és az ekvivalens fordított
bejárástól.

A hatókörön kívül maradt az EVOLVE-02B/03, a VIS-03 referenciasík-szeletelő, a
kalibrációs raszter, a profil, a kinematika, az extrúziós alapértelmezés, a G-kód és a
mozgás.

## GATE-0 · Audit és reprodukció

### Varratforrások

| Forrás | Hely | Szabály | Sorrendfüggés |
|---|---|---|---|
| Planáris szeletelő | `slicer._slice_contours` → `connect_segments(preserve_order=True)` | A kezdőpont és az irány az első forrásszegmensből, a kontúrsorrend a forrásszegmens indexéből adódik. | Háromszögsorrend és csúcsrotáció. A csúcsindex-permutáció nem számít. |
| EVOLVE-02B | `evolve_layer_travel.build_layer_travel_problem`, `START_VERTEX_RULE`, `ContourAnchor` | Az első kontúr 0. csúcsa, utána a legközelebbi csúcs (3D lemezkeret, `argmin`, egyenlőségnél a legkisebb index). | A VIS-03 lánckezdet (`slice_mesh`) adjacency-dict sorrendből jön, ezért reprezentációfüggő. |
| EVOLVE-03 | `evolve_deposition.SeamProblem`, `seams_valid`, `seam_nearest` operátor | Csúcsindexek, a referencia a 02B horgonyai. A `seam_nearest` XY `argmin`, egyenlőségnél a legkisebb index. | A 02B-t örökli. |

### Szerződések

- **Jelölt:** egy validált zárt gyűrű középvonal-csúcsa, `connect_segments` után,
  szálmodell nélkül.
- **Geometriai azonosság:** a varrat a csúcs (x, y) koordinátája. A reprezentációs index
  (pozíció a gyűrűben) ebből explicit leképezéssel adódik
  (`select_layer_seams → (forrásgyűrű, index, (x, y))`).
- **Horgony:** a nyomtatás első varratának nincs horgonya. Minden további varrat
  horgonya az előző kontúr varratpontja, rétegen belül és rétegek között is, mert a
  zárt hurok a varratán ér véget.
- **Döntetlen:** egzakt racionális távolság-összevetés, majd a lexikografikusan
  legkisebb (x, y). Index soha nem dönt.
- **Koordináták:** XY a modell bed-keretében. A réteg z-je közös, ezért a varratválasztás
  2D.

### Reprodukció

[task_math_07.py](../../scripts/task_math_07.py) `fingerprint --root <HEAD export>`, öt
reprezentációs változat (eredeti, háromszög-permutáció, csúcsrotáció,
csúcsindex-permutáció, kombinált).

Az eredmény: **a régi kódban mind a 8 modellnél 4 különböző varrat-ujjlenyomat** volt az
5 változatra. Csak a csúcsindex-permutáció volt stabil. A varrat helye mellett a
körüljárás (CW/CCW) és a kontúrsorrend (`island_id`) is változott. A gyűrűk csúcshalmaza
viszont minden változatban bitre azonos volt, vagyis a geometria stabil, csak a választás
nem.

### Blokkoló inkompatibilitás

Nincs. Egy korlát tudatos (lásd GATE-1): a 02B/03 nem hívja az új kernelt.

**GATE-0 PASS.**

## GATE-1 · Implementáció

### Egyetlen kiválasztó kernel

[seam_selection.py](../../versions/v2.0.12/source/core/slicing/seam_selection.py)
(`SEAM_RULE_VERSION = 'PLANAR_SEAM_V1'`):

- `lexicographic_min`: az első varrat.
- `nearest_vertex(points, anchor, tie_break=...)`:
  - `'geometric'`: XY, egzakt döntetlenkezelés, lexikografikus tie-break.
  - `'index'`: a 02B/03 régi szabálya bitre (`argmin` a float normán, egyenlőségnél a
    legkisebb index).
- `contour_order`: a réteg kontúrjai a saját lexikografikus minimumcsúcsuk szerint.
  Diszjunkt validált gyűrűk nem osztoznak csúcson, ezért a kulcs egyedi; ütközéskor
  `SeamSelectionError`.
- `select_layer_seams`: a sorrend, a varrat és a forgatás együtt, plusz a forrásindex
  leképezése. A körüljárást megőrzi.
- Érvénytelen bemenetre (üres, 3-nál kevesebb csúcs, nem véges érték, ismeretlen
  tie-break) explicit `SeamSelectionError`/`ValueError` jön.

### Bekötés

A [slicer.py](../../versions/v2.0.12/source/core/slicer.py) két változtatást kapott:

1. `_slice_contours(..., preserve_order=True)`. Az alapértelmezés a régi forrássorrend,
   ezt használja a kalibrációs raszter, bitre változatlanul. A planáris szeletelő
   `preserve_order=False`-t kér, és így a meglévő `connect_segments` geometriai formáját
   kapja: a külső gyűrű CCW, a lyuk CW (`_orient_rings`).
2. Rétegenként `select_layer_seams(contours, seam_anchor)`, a horgony átvitelével a
   következő rétegre.

Nem változott a topológia, a validálás, a kontúrtulajdon (sziget, lyuk), az extrúziós
modell, a zárt hurok hossza és a kitöltési algoritmus. Az `island_id` mostantól a
kanonikus kontúrsorrend indexe.

Egy kipróbált és **visszavont** lépés: a metszéspont kanonikus élirányú interpolációja.
Ulp-szinten elmozdította a geometriát, pedig a régi gyűrűk már bitstabilak voltak, így
nem volt rá szükség.

### 02B/03 kompatibilitás (nincs csendes migráció)

Az `evolve_layer_travel.py` és az `evolve_deposition.py` **bájtra változatlan**. Az
EVOLVE-03 `task` rekordja tartalmazza az `evolve_deposition_sha256 = module_sha256()`
értéket, tehát bármilyen forrásmódosítás megváltoztatná a `task_sha256`-ot, és
érvénytelenítené az archivált jelölteket, illetve a varratindex-szemantikát.

Ezért a kernel `tie_break='index'` módja a 02B/03 szabály pontos megfelelője, amit két
teszt igazol:

- 200 véletlen, sok egzakt döntetlent tartalmazó eset;
- forrásszöveg-őr, amely jelez, ha a 02B/03 kifejezés megváltozik.

A 02B/03 átkötése a kernelre csak egy archívum-verzióváltással együtt lehetséges. Ez
külön feladat.

**GATE-1 PASS.**

## GATE-2 · Ellenőrzés

### Célzott tesztek

[test_seam_selection.py](../../tests/test_seam_selection.py): 14/14.

| Lefedett eset | Teszt |
|---|---|
| Gyűrűrotáció és fordított bejárás: azonos geometriai varrat | `test_lexicographic_first_seam_is_rotation_and_reversal_invariant`, `test_connect_segments_rings_are_traversal_invariant` |
| Egyenlő távolságú döntetlen (egzakt és float-kerekített tükörpár) | `test_nearest_vertex_exact_tie_…`, `test_float_rounded_mirror_tie_…` |
| Kontúrsorrend-invariancia | `test_contour_order_is_input_order_invariant` |
| Index-leképezés | `test_mapping_points_back_to_source_index` |
| Érvénytelen gyűrű | `test_invalid_rings_are_rejected_explicitly` |
| 02B/03 egyenértékűség | `test_index_mode_is_the_legacy_02b_and_03_rule`, `test_legacy_expressions_are_unchanged_in_02b_and_03` |
| Háromszög-, csúcsrotáció- és csúcsindex-permutáció: bitazonos teljes pálya (kerület, kitöltés, travel, E) | `test_triangle_vertex_and_index_permutations_give_identical_paths` |
| Lyukak, szigetek, beágyazott sziget, körüljárás | `test_winding_holes_and_islands` |
| Első és további horgonyok | `test_first_and_subsequent_anchor_rules` |
| Travel E = 0, anyagösszeg invariáns | `test_travel_has_zero_extrusion_and_material_is_invariant` |

### Valós STL-ek és szintetikus esetek

Forrás: `compare.json`. Az összevetés alapja a HEAD exportjának eredeti változata, az új
kód mind az 5 változaton futott.

| Modell | Varrat-ujjlenyomat régi → új | Jelöltszám (kerületcsúcs) | Gyűrűcsúcs-eltérés (mm) | Kitöltésvégpont-eltérés (mm) | Hurokhossz-eltérés (mm) | Teljes E relatív eltérés | Travel E = 0 |
|---|---|---:|---:|---:|---:|---:|---|
| test.stl | 4 → 1 | 545 | 0 | 0 | 7,1e-15 | 2,1e-16 | igen |
| modell.stl | 4 → 1 | 545 | 0 | 0 | 7,1e-15 | 2,1e-16 | igen |
| definy test.stl | 4 → 1 | 6 409 | 0 | 7,1e-15 | 1,1e-13 | 4,0e-16 | igen |
| modellsphere.stl | 4 → 1 | 6 336 | 0 | 7,1e-15 | 5,7e-14 | 0 | igen |
| proba_20x20x5.stl | 4 → 1 | 160 | 0 | 0 | 0 | 1,1e-16 | igen |
| demo_torus.stl | 4 → 1 | 3 072 | 0 | 7,1e-15 | 5,7e-14 | 1,6e-16 | igen |
| szintetikus: szigetek + lyuk + beágyazott sziget | 4 → 1 | 640 | 0 | 3,6e-15 | 7,1e-15 | 0 | igen |
| szintetikus: szimmetrikus döntetlenek | 4 → 1 | 128 | 0 | 0 | 0 | 0 | igen |

Az új kód minden modellen az 5 változatra **bitazonos** varratot, gyűrűhalmazt és
kitöltést adott. Az alapállapothoz képest a gyűrűcsúcsok halmaza bitre azonos, minden
hurok zárt, és `ALL_OK = True`.

A maradék eltérések lebegőpontos szintűek:

- **Hurokhossz és E:** ugyanazon élek más összegzési sorrendje okozza.
- **Kitöltés:** a normalizált körüljárás miatt az él–pásztázóvonal metszés más
  végpontból kerekít.

### EVOLVE-kompatibilitás

A 02B/03 forrás és a célfüggvény változatlan, a learning-csomag 133/133. Az EVOLVE-03
`seams_valid`, az operátorok és az archivált indexek érintetlenek.

**GATE-2 PASS.**

## GATE-3 · Regresszió, teljesítmény, kompatibilitás

### Tesztek

| Ellenőrzés | Alapállapot (HEAD export) | Új |
|---|---:|---:|
| MATH-07 (`test_seam_selection.py`) | – | 14/14 |
| MATH-01 (`test_planar_layer_height.py`) | | 14/14 |
| MATH-02 (`test_planar_contour_topology.py`) | | 28/28 |
| MATH-03 (`test_model_identity.py`) | | 29/29 |
| MATH-04 (`test_slice_cache_identity.py`) | | 18/18 |
| MATH-05 (`test_planar_infill.py`) | | 22/22 |
| MATH-06 (`test_extrusion_math.py`) | | 14/14 |
| Pipeline-csomag | 163/163 | 164/164 (+1 MATH-07 burkoló) |
| Machine-csomag | 325/325 | 325/325 |
| Learning-csomag | 128 + 2 kihagyva¹ | 133/133 |
| GUI-csomag (offscreen Qt) | 84/84 | 84/84 |
| Render-csomag | 6/6 | 6/6 |
| Kalibrációs raszter (3 STL, teljes kimenet-hash) | `1eadd779…` | `1eadd779…` (azonos) |
| `git diff --check` | | hibátlan; az új fájlokban nincs záró szóköz |

¹ Az exportban nincs `.git`, ezért két, referencia-commitot igénylő teszt kihagyódott. A
munkafán mind lefut.

Az első új pipeline-futásban az új tesztmodul `discover` alatt a v2.0.11 `core`-t
importálta (ImportError). A javítás a meglévő mintát követi: a modul friss
interpreterben, az aktív forráson fut (`ActiveSeamSelectionTests`). Az ismételt futás
164/164. Kihagyott vagy gyengített teszt nincs, meglévő elvárt érték nem változott.

Futtatott parancsok. A végső futások kilépési kódja 0. Az első teljes csomagfuttatás a pipeline-ban 1-gyel lépett ki a fenti importhiba miatt; az ismételt pipeline-futás 0:

```sh
git archive HEAD | tar -x -C <scratch>/base
(cd <scratch>/base && .venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render)
.venv-dev/bin/python -B scripts/task_math_07.py fingerprint --root <scratch>/base --out headless_results/task_math_07/fingerprint_baseline.json
.venv-dev/bin/python -B scripts/task_math_07.py fingerprint
.venv-dev/bin/python -B scripts/task_math_07.py compare headless_results/task_math_07/fingerprint_baseline.json headless_results/task_math_07/fingerprint_new.json
.venv-dev/bin/python -B scripts/task_math_07.py bench --root <scratch>/base --out headless_results/task_math_07/bench_baseline.json
.venv-dev/bin/python -B scripts/task_math_07.py bench
.venv-dev/bin/python -B tests/test_seam_selection.py -v      # és a MATH-01–06 tesztfájlok -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render
.venv-dev/bin/python scripts/run_tests.py --suite pipeline   # a burkoló javítása után
git diff --check
```

### Védett fájlok

SHA-256 a HEAD-del egyezik: `evolve_layer_travel.py`, `evolve_deposition.py`,
`reference_plane_slicing.py`, `reference_layer_sequence.py`, `extrusion_math.py`,
`deposition_path.py`, `path_post.py`, `planar_contours.py`, `planar_infill.py`. A teljes
`core/machine/`, `core/learning/` és a követett `headless_results/` diffje üres. A
config-v1.2 és a kinematika nem változott, archívum nem íródott felül.

### Teljesítmény

Mérési környezet: Intel macOS 12.7.6, CPython 3.9.6, NumPy 1.26.4. Nyers adat:
`bench_baseline.json`, `bench_new.json`, `bench_interleaved.json`.

| Modell (h) | Jelölt | Kernelhívás/futás | Kernelidő/futás | Teljes szeletelés régi → új | Csúcsmemória régi → új (MB) |
|---|---:|---:|---:|---|---|
| test.stl (0,5) | 545 | 29 | 7,0 ms | 0,666 → 0,661 s² | 8,8 → 8,8 |
| modell.stl (0,5) | 545 | 29 | 6,8 ms | 0,664 → 0,652 s² | 8,8 → 8,7 |
| definy test.stl (0,5) | 6 409 | 173 | 80 ms | 34,2 / 33,8 → 33,6 / 33,2 s³ | 552,4 → 550,2 |
| modellsphere.stl (1,0) | 6 336 | 100 | 28 ms | 47,06 → 46,72 s | 827,1 → 827,1 |
| proba_20x20x5.stl (0,25) | 160 | 20 | 3,6 ms | 1,044 → 1,034 s² | 17,2 → 17,3 |
| demo_torus.stl (1,0) | 3 072 | 24 | 12 ms | 19,11 → 19,20 s | 336,2 → 336,3 |

² 9 futás mediánja, váltakozó sorrendben, két körben; a különbség zajon belüli.
³ Két-két egymás utáni futás. A futásidőt a `_densify_segments` uralja (~36 s cProfile
alatt mindkét változatban).

Az első, 3 ismétléses benchmark +11…+29%-ot mutatott a kis modelleknél és a definynél.
Az ismételt, váltakozó mérés és a profil szerint ez mérési zaj volt. A varratkernel
költsége a teljes szeletelés legfeljebb ~1%-a, kis modellen 7 ms. Gyorsulást nem állítok,
mert nem volt cél, és nem is mértem. A memóriaváltozás a ±0,4%-os zajon belül van.

**GATE-3 PASS.**

## Kapuk

- [x] GATE-0 · Kiinduló hiba és reprodukció: PASS
- [x] GATE-1 · Matematikai szerződés és invariánsok: PASS
- [x] GATE-2 · Integrációs és diagnosztikai ellenőrzés: PASS
- [x] GATE-3 · Regresszió, teljesítmény és kompatibilitás: PASS

## Módosított fájlok

- [seam_selection.py](../../versions/v2.0.12/source/core/slicing/seam_selection.py)
  (új): a varratkernel.
- [slicer.py](../../versions/v2.0.12/source/core/slicer.py): `_slice_contours`
  `preserve_order` paraméter (alapértelmezés: régi), a planáris szeletelő geometriai
  gyűrűket és varratot kér.
- [test_seam_selection.py](../../tests/test_seam_selection.py) (új): 14 teszt és a
  `discover` burkoló.
- [task_math_07.py](../../scripts/task_math_07.py): a vázlat helyett `fingerprint`,
  `compare` és `bench`.
- `headless_results/task_math_07/` (új): ujjlenyomatok, `compare.json`, benchmarkok.
- Ez a riport, valamint a [check.md](logics/check.md) és a
  [check1.md](logics/check1.md) állapotsorai.

## Fennmaradó korlátok

1. **Viselkedésváltozás.** A planáris kerületek kezdőpontja, körüljárása (külső CCW,
   lyuk CW) és sorrendje (`island_id`) más, mint a MATH-06 állapotban. Ugyanazon
   reprezentációra a kimenet nem bitazonos a régivel, a geometria igen.
2. **A 02B/03 nincs átkötve** a kernelre (hash-kötött archívumok). A VIS-03
   `slice_mesh` lánckezdete, és így a 02B referenciahorgonya továbbra is
   reprezentációfüggő. Javításához verzióváltás és archív-migráció kell.
3. **A kalibrációs raszter** szándékosan forrássorrendű maradt, bitre változatlan.
4. **A kontúrsorrend** kanonikus, de nem optimalizált (nem legközelebbi szomszéd). Az
   utazási út optimalizálása M17 / EVOLVE hatókör.
5. **A kitöltés végpontjai** ~1e-14 mm-rel térnek el a régi állapottól a megfordult
   élirány miatt. Az új kódon belül bitstabilak.

## Következő lépés

A MATH-08 előfeltételei a gráf szerint adottak (`M04`). Indítás csak külön utasításra.
