# TASK-MATH-08 · Háromszögek indexelése

> Állapot: **helyesség PASS, teljesítmény PARTIAL**. GATE-0…GATE-3 lefutott. A jelöltmunka
> 93–99,8%-kal csökkent, de a teljes szeletelési idő a zajon belül maradt (−1,8%…+4,2%).
> A feladatleírás szerint a munka ezen a ponton megáll, hatókörbővítés nincs. Commit,
> tag, merge, push nem történt. A fizikai `NOT_QUALIFIED` állapot változatlan.

## GATE-0 · Audit

### Kiinduló állapot

- **HEAD:** `be68b550374851fbe02149c3425b9aa67dad7288` (`evolve-03`, a `math-01-06` címke
  ugyanide mutat).
- **Ellenőrzött MATH-07 pillanatkép:** a HEAD és a 7 MATH-07 fájl, commit nélkül. A
  fájlonkénti SHA-256:
  [m07_baseline_manifest.txt](../../headless_results/task_math_08/m07_baseline_manifest.txt).
  A manifeszt hash-e `0e4c4010a19a5d5542b4760cd76f583f07cc9b596ed3a1bcf37059cd110944f5`.
  Az alapállapot-futások ebből a pillanatképből (`git archive HEAD` + MATH-07 fájlok)
  készültek. A MATH-08 után a manifesztből csak a `slicer.py` tér el, szándékosan.
- **Érintetlenül hagyva:** `.vscode/`, `demo/`, `TASK-MATH-0x_Codex.md`, a két
  `gui_exports` könyvtár és minden archívum.
- **MATH-07 hatókör:** csak a planáris szeletelő. Az EVOLVE-02B/03 és a VIS-03
  varratintegrációja **PLANNED**, javasolt csomópont: `SEAM-SYNC-01`. Migráció nincs.

### Háromszög-szkennelések

| Hely | Sík | Szabály | Költség |
|---|---|---|---|
| `slicer.generate_planar_segments` | vízszintes Z | `z_min − z0 ≤ z + ε` és `z_max − z0 ≥ z − ε`, ahol `ε = min(0,1·tol, 0,25·h)` | O(T·L) numpy maszk |
| `calibration.generate_mesh_raster_segments` | vízszintes Z | `lower_z ≤ z + ε` és `upper_z ≥ z − ε`, ahol `ε = 0,1·tol` | O(T·L) numpy maszk |
| `reference_plane_slicing.slice_mesh` (VIS-03) | ferde, tetszőleges | előjeles csúcstávolság, vektorizált | O(V + F) síkonként; **nem cél**, Z-szűrés tilos |

**Forrássorrend-szerződés:**

- `triangles[mask]` növekvő forrásindexet ad. A kalibrációs raszter
  (`preserve_order=True`) erre épít.
- A planáris szeletelő a MATH-07 óta sorrendfüggetlen, de a diagnosztika és a
  bitazonosság miatt a sorrendet ott is megtartottam.

**Azonosság és gyorsítótár:** a planáris szeletelőnek nincs gyorsítótára. Az M04
`SliceCache` csak a VIS-03-hoz tartozik, és változatlan.

### Profil

A G0 mérés a MATH-07 állapoton készült.

| Modell | T | L | Szkennelés (maszk és gyűjtés) | Teljes idő |
|---|---:|---:|---:|---:|
| modellsphere | 960 | 100 | 5,7 ms | 102 s (cProfile) |
| definy test | 220 | 173 | 3,5 ms | 52 s (cProfile) |
| ikoszféra s6 | 81 920 | 200 | 94 ms | 18,5 s |

A teljes idő 80–85%-a a `_densify_segments`-ben telik; a narrow-phase a valós STL-eken
0,02–0,5 s.

**Következtetés:**

- A legkisebb hatékony cél a két vízszintes szkennelés.
- A tényleges metszésvizsgálatok száma nem csökkenthető, mert a maszk már pontosan
  ezeket adja át.
- A várható nyereség legfeljebb ~0,5%.

**GATE-0 PASS.** Blokkoló nincs.

## GATE-1 · Implementáció

[triangle_index.py](../../versions/v2.0.12/source/core/slicing/triangle_index.py)
(`INDEX_VERSION = 'Z_INTERVAL_BATCH_V1'`).

**Kötegelt Z-intervallum-index.** A lekérdezéseket `(hi, lo)` szerint rendezi. Ha a
`lo` is nemcsökkenő, az i-edik háromszöget megtartó lekérdezések egy összefüggő
`[a_i, b_i]` tartományt alkotnak:

- `a_i = searchsorted(hi, z_lo[i], 'left')`
- `b_i = searchsorted(lo, z_hi[i], 'right') − 1`

Ezek ugyanazok az IEEE-összehasonlítások, mint a maszkban, ezért a jelöltkészlet
**pontosan** a teljes szkennelésé, nem csak bővebb halmaza. Növekvő forrásindex,
háromszögenként legfeljebb egyszer, mint az `np.flatnonzero(mask)`.

**Bonyolultság:**

| | Költség |
|---|---|
| Építés | O((T + L)·log L + C) |
| Lekérdezés | O(1) szelet |
| Memória | O(C), ahol C az összes jelölt (= narrow-phase vizsgálatok) |

**Visszaesés a pontos teljes szkennelésre:**

- nem véges érték;
- a `lo`/`hi` nem rendezhető közösen monoton sorba;
- `C > 2^24`.

A visszaesés oka a `stats()` eredményében látszik.

**Élettartam.** Az index egy szeletelési hívásig él, az adott hívás tömbjeiből épül. Nem
maradhat elavult, és nem kell az M03/M04 azonossághoz kötni. A tetszőleges sorrendű,
ismételt és fordított lekérdezéseket kezeli; a nem monoton eseteket visszaeséssel.

**Bekötés:** [slicer.py](../../versions/v2.0.12/source/core/slicer.py) és
[calibration.py](../../versions/v2.0.12/source/core/machine/calibration.py), 4–8 sor
mindkettőben. Az `ε` és a `z ± ε` számítása ugyanaz a kifejezés, mint korábban. A
generátorokat listává alakítottam, az értékek azonosak.

**Nem változott:**

- a narrow-phase (`_plane_triangle_segment`), a metszésaritmetika és a diagnosztika;
- a topológia, a varratszabály és az STL-sorrend;
- a VIS-03 ferde szeletelő: ott továbbra is a meglévő teljes szkennelés fut.

**GATE-1 PASS.**

## GATE-2 · Ellenőrzés

### Jelöltkészlet ↔ független teljes szkennelés

Forrás: [candidates.json](../../headless_results/task_math_08/candidates.json). Az orákulum
`T·L ≤ 3·10⁶` esetén háromszögenkénti Python-kiértékelés, fölötte numpy teljes
szkennelés. Minden modellnél egyezik a jelöltkészlet.

| Modell | T | L | Teljes szkennelés: összevetés | Indexjelölt | Csökkenés | Építés (ms) | Összes lekérdezés (ms) | Indexméret (KiB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| box proba_20x20x5 | 12 | 20 | 240 | 160 | 33,3% | 0,59 | 0,05 | 1,4 |
| modellsphere | 960 | 100 | 96 000 | 6 336 | 93,4% | 0,83 | 0,11 | 50,3 |
| demo_torus | 2 048 | 24 | 49 152 | 3 072 | 93,8% | 1,71 | 0,09 | 24,2 |
| definy test | 220 | 173 | 38 060 | 6 409 | 83,2% | 1,16 | 0,36 | 51,4 |
| definy test snakes (hibás topológia) | 3 238 | 214 | 692 932 | 39 965 | 94,2% | 7,12 | 0,57 | 313,9 |
| szintetikus ritka spirál | 2 400 | 798 | 1 915 200 | 3 200 | 99,8% | 0,97 | 1,72 | 31,2 |
| ikoszféra s6 (sűrű) | 81 920 | 200 | 16 384 000 | 116 208 | 99,3% | 37,0 | 0,30 | 909 |
| ikoszféra s7 (hibás topológia) | 327 680 | 200 | 65 536 000 | 232 488 | 99,6% | 105,1 | 0,58 | 1 818 |

A narrow-phase vizsgálatok száma minden modellnél változatlan (= az indexjelölt oszlop).

### Kimenetek bitre: orákulum

Forrás: [compare.json](../../headless_results/task_math_08/compare.json),
`oracle_baseline.json`, `oracle_new.json`. **40/40 ellenőrzés egyezik, `ALL_OK = True`.**

- 8 modell × (3 planáris reprezentáció és 1 kalibrációs raszter), valamint
  modellenként a MATH-07 invariancia.
- A teljes kimenet hash-e: szegmensfajta, réteg, sziget, minden pont
  `layer, x, y, z, nx, ny, nz, e, f` bitre. Ezzel lefedett a kontúr, a körüljárás, a
  lyukak, a varrat, a kitöltés, az extrúzió és a travel.
- A hibás hálóknál (snakes, ikoszféra s7) a kivétel típusa, az üzenet és a diagnosztika
  hash-e is azonos.
- Az oracle és a teszt csak `ValueError` családú hibát rögzít, így egy programhiba
  nem tűnhet egyezésnek. Az első tervezetben a `PathPoint.feed` elírás pont ezt fedte
  volna el; javítva.

### Célzott tesztek

[test_triangle_index.py](../../tests/test_triangle_index.py): 14/14.

- **Kernel:**
  - üres bemenet és nincs találat;
  - határ `±ε` és `nextafter` ULP;
  - koplanáris és duplikált háromszög;
  - vékony és nagy koordináta (1e-9 … 1e7);
  - ismételt, fordított és véletlen lekérdezéssorrend;
  - 60 rögzített magú véletlen eset sok egzakt döntetlennel;
  - visszaesés: nem monoton, NaN, inf, memóriakorlát;
  - alakhibák és statisztika.
- **Integráció** (index ↔ erőltetett teljes szkennelés, ugyanazon interfész mögött):
  - valós STL-ek (planáris és raszter);
  - hibás topológia diagnosztikával;
  - réteg-középsíkra eső csúcsok, koplanáris lépcsőlap, nulla területű szilánk;
  - permutációk és MATH-07 invariancia;
  - megváltozott háló és transzformáció (nincs elavult jelölt), ismétlés;
  - ritka magas háló.

### Teljesítmény

Forrás: [bench.json](../../headless_results/task_math_08/bench.json). A mérés 6 körben,
váltakozó sorrendben, külön folyamatokban futott; `path_step_mm = 5`. Környezet: Intel
macOS 12.7.6, CPython 3.9.6, NumPy 1.26.4.

| Modell | Planáris medián (s), MATH-07 → MATH-08 | Szórás MATH-07 / MATH-08 | Raszter medián (s) | Csúcs-RAM (MB) |
|---|---|---|---|---|
| box | 0,2003 → 0,2088 (+4,2%) | 0,197–0,207 / 0,197–0,237 | 0,135 → 0,136 | 1,25 → 1,26 |
| demo_torus | 2,232 → 2,198 (−1,5%) | 2,21–2,44 / 2,17–3,85 | 1,351 → 1,367 | 21,10 → 21,12 |
| definy test | 4,880 → 4,810 (−1,4%) | 4,80–4,92 / 4,79–4,83 | 4,127 → 4,078 | 37,90 → 37,97 |
| ritka spirál | 1,053 → 1,037 (−1,5%) | 1,04–1,09 / 1,03–1,06 | 0,908 → 0,892 | 2,42 → 2,51 |
| ikoszféra s6 | 17,12 → 16,86 (−1,5%) | 16,97–17,17 / 16,80–19,06 | 15,56 → 15,45 | 51,79 → 52,61 |

**Értékelés: PARTIAL.**

- A jelöltmunka 93–99,8%-kal csökkent, és a G0 szerint a szkennelés ~0,1 s-ot ért az s6-on.
- A teljes idő változása minden modellnél a szóráson belül van. A box +4,2%-a
  egyetlen kiugró mintából jön (max 0,237 s).
- A csúcs-RAM +0,1…+3,6%; az indextömbök legfeljebb 1,8 MiB-ot foglalnak.
- **Gyorsulást nem állítok.**

**A maradék szűk keresztmetszetek** (ikoszféra s6, `path_step 0,25`, cProfile, 54,7 s):

| Függvény | Idő | Megjegyzés |
|---|---:|---|
| `_densify_segments` | 21,7 s (~40%) | |
| `connect_segments` | 20,8 s (~38%) | ebből az egzakt `Fraction`-alapú `_geometric_faults`/`_turn` ~13–15 s |
| `_plane_triangle_segment` (narrow-phase) | 3,4 s | |

Ezek nem az M08 hatókörébe tartoznak.

**GATE-2: helyesség PASS, teljesítmény PARTIAL.**

## GATE-3 · Regresszió

| Ellenőrzés | Eredmény |
|---|---:|
| MATH-01 `test_planar_layer_height.py` | 14/14 |
| MATH-02 `test_planar_contour_topology.py` | 28/28 |
| MATH-03 `test_model_identity.py` | 29/29 |
| MATH-04 `test_slice_cache_identity.py` | 18/18 |
| MATH-05 `test_planar_infill.py` | 22/22 |
| MATH-06 `test_extrusion_math.py` | 14/14 |
| MATH-07 `test_seam_selection.py` | 14/14 |
| MATH-08 `test_triangle_index.py` | 14/14 |
| Pipeline-csomag | 165/165 |
| Machine-csomag | 325/325 |
| Learning-csomag | 133/133 |
| GUI-csomag (offscreen Qt) | 84/84 |
| Render-csomag | 6/6 |
| `git diff --check` | hibátlan; az új fájlokban nincs záró szóköz |

**A pipeline-szám egyeztetése:** a MATH-06 végén 163 volt. Ehhez jön a MATH-07 és a
MATH-08 egy-egy `discover`-burkolója, ami 165. A burkolók a teljes tesztmodult friss
interpreterben, az aktív forráson futtatják. Kihagyott teszt nincs (`skipped` = 0), és
teszt sem gyengült.

**Védett fájlok:**

- a MATH-07 pillanatképpel bájtra azonos: `evolve_layer_travel.py`,
  `evolve_deposition.py`, `reference_plane_slicing.py`, `reference_layer_sequence.py`,
  `extrusion_math.py`, `planar_contours.py`, `planar_infill.py`, `seam_selection.py`;
- a követett `headless_results/` diffje üres;
- a `core/machine/` alatt csak a `calibration.py` változott (a raszter jelöltlekérdezése);
- profil és kinematika érintetlen.

Futtatott parancsok, mind 0-s kilépési kóddal:

```sh
git archive HEAD | tar -x -C <scratch>/m07 && cp <MATH-07 fájlok> <scratch>/m07/
.venv-dev/bin/python -B scripts/task_math_08.py oracle --root <scratch>/m07 --out headless_results/task_math_08/oracle_baseline.json
.venv-dev/bin/python -B scripts/task_math_08.py oracle --out headless_results/task_math_08/oracle_new.json
.venv-dev/bin/python -B scripts/task_math_08.py compare headless_results/task_math_08/oracle_baseline.json headless_results/task_math_08/oracle_new.json
.venv-dev/bin/python -B scripts/task_math_08.py candidates
.venv-dev/bin/python -B scripts/task_math_08.py bench --base <scratch>/m07 --rounds 6
.venv-dev/bin/python -B tests/test_<MATH-01…08>.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render
git diff --check
```

**GATE-3 PASS.**

## Kapuk

- [x] GATE-0 · Kiinduló hiba és reprodukció: PASS
- [x] GATE-1 · Matematikai szerződés és invariánsok: PASS
- [x] GATE-2 · Integrációs és diagnosztikai ellenőrzés: helyesség PASS, teljesítmény
  **PARTIAL**
- [x] GATE-3 · Regresszió, teljesítmény és kompatibilitás: PASS

## Módosított fájlok (a MATH-07-hez képest)

- [triangle_index.py](../../versions/v2.0.12/source/core/slicing/triangle_index.py)
  (új): `ZIntervalIndex`, `full_scan` (orákulum/referencia).
- [slicer.py](../../versions/v2.0.12/source/core/slicer.py): a planáris jelöltlekérdezés.
- [calibration.py](../../versions/v2.0.12/source/core/machine/calibration.py): a raszter
  jelöltlekérdezése.
- [test_triangle_index.py](../../tests/test_triangle_index.py) (új): 14 teszt és a
  burkoló.
- [task_math_08.py](../../scripts/task_math_08.py): `oracle`, `compare`, `bench`,
  `candidates`.
- `headless_results/task_math_08/` (új): manifeszt, orákulumok, `compare.json`,
  `candidates.json`, `bench.json`.
- Ez a riport, valamint a [check.md](logics/check.md) és a
  [check1.md](logics/check1.md) állapotsorai.

## Korlátok

1. **Teljesítmény PARTIAL.** A mai valós és szintetikus terhelésen az index nem hoz
   mérhető nyereséget. Haszna csak sokkal több háromszögnél vagy rétegnél lenne, ahol a
   T·L szkennelés már domináns, de ezt nem mértem.
2. **Ferde síkok** (VIS-03, PATH-BRIDGE): nincs index, a meglévő teljes szkennelés
   marad. Konzervatív vetítéses index csak külön, igazolt feladatként jöhet.
3. **Memóriakorlát:** `C > 2^24` jelölt fölött visszaesés történik. A mért legnagyobb
   C 232 488 volt.
4. **Javaslatok:**
   - a valódi gyorsítás célpontja a `_densify_segments` és az egzakt topológia-ellenőrzés;
   - mindkettő külön feladat, és nem M09.

## Gráfállapot

- **M07:** planáris rész `VERIFIED`; a közös EVOLVE/VIS integráció `PARTIAL`, és a
  `SEAM-SYNC-01` (`PLANNED`) migrációjáig az is marad.
- **M08:** helyesség `VERIFIED`, teljesítmény `PARTIAL`.
- **`VERSIONED`:** mindkettőnél külön, függőben (nincs commit vagy tag).
- **M09:** nem indult.
