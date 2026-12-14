# TASK-MATH-11B · Geometria-megőrző rétegigazítás

**Állapot:** szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29). Nincs commit, nincs
tag, nem `VERSIONED`.

**Eredmény röviden:**

- **Új planáris alapértelmezés:** `GEOMETRY_PRESERVING_V1`. Egyetlen réteg sem mozdul
  el a modellkeretben. A szerszámtengely a korábbi módon számolódik, a támaszt a kód
  méri és jelenti, de nem javítja.
- **A régi heurisztika explicit opt-in maradt:** `LEGACY_VERTEX_SHIFT_V0`.
  - 18/18 reprezentatív esetben bitre azonos a befagyasztott M11-gyel.
  - Megmaradt a jelöltsorrend, a döntetlenszabály, a 2 mm-es korlát és a metaadat.
  - Jelölve van, hogy nem geometria-tanúsított.
- **Új, verziózott támaszdiagnosztika:** `ARC_LENGTH_SEGMENT_COVERAGE_V1`.
  - Ívhossz szerinti, szakasz-alapú lefedettség a vetített asztalkeretben.
  - Az M05 kapszula–egyenes kernelére épül.
  - Közelítő geometriai proxy: nem terület-, térfogat- vagy fizikai támasz.
- **Az M10/M11 konfliktus megszűnt az alapértelmezett úton.** Az inset minden rétegben
  0,2 mm. Ugyanezekben az esetekben a legacy −0,3 és −1,8 mm közé esik.

## GATE-0 · Audit

### Kiinduló állapot

- `HEAD` = `866fd3f` (`math-01-08`), plusz a nem commitolt M09/M10/M11 munkafa.
  Reset nem történt.
- A teljes `git status` és a hash-ek:
  [baseline_state.txt](../../headless_results/task_math_11b/baseline_state.txt).
- Befagyasztott bázis: a teljes aktív forrás másolata a scratchpadben (`m11base`),
  `slicer.py` = `0bf63b96…`, az M11 állapota.
- Az M09 szubnormális javítás jelen van (`point_grid.py:77`, `squared >= _TINY`). A
  hosszú M09-benchmarkokat nem futtattam újra.

### Koordinátakeretek

| Keret | Jelentés |
|---|---|
| Modellkeret | A szeletelt háló koordinátái (asztalra illesztve). Ebben készül a pálya, és ez a kimenet |
| Asztalkeret | A `_project_bed_xy` merev döntéssel vetített XY-ja (`bed_tilt_deg`, `bed_rotation_deg`). Csak diagnosztika |
| Világ- és gépkeret | Kinematika és gépprofil. A planáris szeletelő nem használja; ez a feladat nem érinti |

A legacy heurisztika az asztalkeretben választott eltolást **a modellkeretben**
alkalmazta. Az asztalvetítés azonban nem jogosít fel a modellkoordináták eltolására.

### Reprodukció

Forrás: [g0_reproduce.json](../../headless_results/task_math_11b/g0_reproduce.json),
a befagyasztott M11-en.

| Jelenség | Eset | Eredmény |
|---|---|---|
| Inset-sértés (`w = 0,4`) | Egymásra rakott dobozok, 1 mm-es elmozdulás, inset mód | Eltolás `(−1, 0)`; réteg-1 előjeles minimális inset −0,8000 mm (réteg 0: +0,2) |
| | 2,2 mm-es elmozdulás | Eltolás `(−2, 0)`; −1,8000 mm |
| Háromszögelés-függés | Ugyanaz a 10×10×2-es doboz | 9 csúcs: pontszám 0,556; felosztott hálóval (17 csúcs) 1,000 |
| | Keret+lyuk+sziget (függőleges prizma) | `(0, −5/27)` mm eltolás, 0,519 → 0,556 |
| Csekély nyereség, nagy eltolás | demo_torus, döntött 12°/40° | 0,0 → 0,023, ehhez \|s\| = 2 mm |

### Hívók és szerződések

- **A `generate_planar_segments` hívói:**
  - tesztek (M05–M11, pipeline, `test_path_topology`, `test_planar_*`,
    `test_stl_import_regression`);
  - a feladatszkriptek;
  - a `core/machine/test_path_point_evaluator.py` és a
    `core/learning/test_learning_db.py` (6×6×1-es doboz).
- **A GUI nem hívja.** A `core/ui` a `calibration.generate_mesh_raster_segments`
  raszteres generátorát használja, amelyben nincs rétegigazítás. A GUI-t ez nem érinti.
- **Egyéb belső hívók:**
  - `_align_second_layer`, `measure_layer_overlap`, `_apply_triangle_tool_axes`: csak a
    `slicer.py`-n belül és tesztekben;
  - `_project_bed_xy`: a metrikák vetítése.
- **Perimeter-módok:** mindkettő ugyanazon az igazítási úton megy. Az M10 inset-auditja
  (`perimeter.second_layer_shift`) mindkét policy alatt megmarad.

### A mérőszámok pontos jelentése

| Kulcs | Jelentés |
|---|---|
| `shift` | A ténylegesen **alkalmazott** modellkeretbeli eltolás. Alapértelmezett policy-nál mindig `(0, 0)` |
| `original_overlap` | Legacy csúcs–csúcs lefedettség nulla eltolásnál, sűrítés előtt, asztalkeretben |
| `overlap` | `return_alignment` nélkül: a csúcs-lefedettség az alkalmazott eltolásnál. `return_alignment` mellett a sűrítés utáni csúcs-lefedettség (`measure_layer_overlap`), mint eddig. Egyik sem az új támaszmetrika |
| `support` (új) | `ARC_LENGTH_SEGMENT_COVERAGE_V1` a kibocsátott 0. és 1. rétegen, sűrítés előtt |
| Hipotetikus legacy-eltolás | Nincs implementálva. Az alapértelmezett út nem keres jelöltet; ha kell, a legacy policy adja |

## GATE-1 · Implementáció

Egyetlen forrásfájl változott: [slicer.py](../../versions/v2.0.12/source/core/slicer.py).

- **`alignment_policy` paraméter** a `generate_planar_segments`-ben.
  - Alapértelmezés: `GEOMETRY_PRESERVING_V1`; ismeretlen érték esetén `ValueError`.
  - Új metaadat: `policy` és `policy_preserves_geometry`. A legacy alatt ez mindig
    `False`, nulla eltolásnál is.
- **`_preserve_second_layer` (GP):**
  - nincs jelöltkeresés és nincs koordináta-módosítás;
  - az `_apply_triangle_tool_axes` ugyanabban a feltételben fut, mint a legacy-ben
    (a 0. és 1. rétegnek is van perimetere);
  - a legacy metaadatkulcsok megmaradnak (`shift = (0, 0)`).
  - Az asztaldöntés, a szerszámorientáció és a kinematika nincs kikapcsolva. Az
    asztalparaméterek eddig sem mozgattak koordinátát, csak a legacy eltoláson át.
- **`_align_second_layer` (legacy):** változatlan M11-kód (gyorsítással), most csak
  explicit kérésre.
- **`layer_support`:**
  - Mindkét réteg perimeter-középvonalait az asztalkeretbe vetíti. Az affin vetítés
    szakaszt szakaszba visz.
  - A lefedettség sugara zárt: `r = w`.
  - Minden aktuális szakaszra a fedett halmaz az előző réteg szakaszaitól legfeljebb
    `r` távolságra eső paraméterek uniója. Egy szakaszpárnál ez egyetlen intervallum,
    mert a szakasztól mért távolság konvex.
  - Számítás:
    - befoglaló doboz előszűrés `2r` tartalékkal;
    - forgatás a szakasz keretébe;
    - az M05 `ScanRegion.forbidden` (kapszula ∩ egyenes, egyesítve) egy vékony
      adapterrel (`_SupportEdges`: csak élek, gyűrű és paritás nélkül);
    - a zárt predikátum `d ≤ r` a kernel nyitott `d < r⁺` alakjával, ahol `r⁺` a
      következő lebegőpontos szám `r` fölött.
  - Minden `PathSegment` külön vonallánc, gyűrűk között nincs összekötő.
  - Kimenet: összes és fedett hossz gyűrűnként, `score = fedett / összes`.
  - Állapotok:
    - `OK`;
    - `NO_PREVIOUS_PERIMETER` (`score = 0`);
    - `NO_CURRENT_PERIMETER` (`score = None`), nulla összhossznál is.
  - Csak `return_alignment` esetén fut, így a sima szeletelés nem lassul.
- **Az M11 teszt `capture` segédje** a legacy policy-t explicit kéri, ha a forrás
  ismeri. A régi bázison is fut. A történeti szándék megmarad.

Változatlan maradt:

- az M10 offset-szemantika;
- az M07 varratválasztás;
- az M06 extrúzió, `E = A·L` a tényleges hosszból;
- a travel `E = 0`;
- a réteg-Z és a topológia.

Új függőség nincs.

## GATE-2 · Célzott ellenőrzés

### Új tesztek

Fájl: [test_geometry_preserving_alignment.py](../../tests/test_geometry_preserving_alignment.py),
10 teszt és egy `discover`-burkoló.

| Teszt | Mit rögzít |
|---|---|
| `test_default_policy_and_validation` | Alapértelmezés GP, `shift = (0, 0)`; ismeretlen policy: `ValueError` |
| `test_xy_unchanged_and_axes_as_before` | 6 fixture × 2 mód. Lásd a bekezdést a táblázat alatt |
| `test_inset_kept_where_legacy_breaks_it` | Inset mód, 1 és 2 mm: GP +0,2 (`INSET_PRESERVED`); legacy −0,8 és −1,8 (`INSET_NOT_GUARANTEED`) |
| `test_legacy_explicit_grid_equals_exhaustive` | Az M09 rács = kimerítő egyezés a legacy úton (gyűrűpár, `(−1, 0)`) |
| `test_straight_segments_analytic` | Lásd a bekezdést a táblázat alatt |
| `test_disjoint_rings_have_no_connector` | Két különálló támaszszakasz: fedett 2·(2 + √0,15), nem 12; különálló gyűrű 0 |
| `test_collinear_vertices_and_reversal` | Extra kollineáris csúcsok és megfordított bejárás: eltérés < 1e-11 mm |
| `test_duplicates_and_empty` | Ismétlődő pontok, egypontos támasz (korong), üres előző, üres vagy nulla hosszú aktuális |
| `test_random_against_sampling_reference` | 8 véletlen eset a független mintavételes referenciával szemben (20 000 minta szakaszonként): relatív eltérés < 2e-4 |
| `test_tilted_frame_reported_not_reshaped` | `tan t = 0,5`, Δz = 1: a pontszám < 0,6, egyezik a referenciával; sík asztalon 1,0 |

A `test_xy_unchanged_and_axes_as_before` részletei (6 fixture: azonos, 1 és 2 mm-es
elmozdulás, döntött asztal, lyuk+sziget, különálló szigetek; mindkét módban):

- az igazítás utáni `x, y, z, e, f` minden rétegben és pályafajtában bitre és típusra
  azonos az igazítás előttivel;
- a normálok bitre a referencia-tengelylánccal egyeznek;
- a végső pálya pozíciói és E-értékei azonosak az előtte lévő pálya sűrítésével;
- travel-en `E = 0`;
- a perimeter dőlése réteg-1-en 5°, máshol 0°.

A `test_straight_segments_analytic` esetei (az előző réteg egyetlen szakasza `(0,0)–(10,0)`):

| Aktuális szakasz | Várt fedett hossz |
|---|---|
| teljesen fedett | 6 |
| fedetlen | 0 |
| részben fedett, végkoronggal | 5 + √0,07 |
| pontosan `r` távolságra (zárt) | 6 |
| `nextafter(r)` távolságra | 0 |
| hosszabb, mindkét végkoronggal | 10 + 2√0,12 |
| érintő | < 1e-7 |

Numerikus jellemzők: [support_numerics.json](../../headless_results/task_math_11b/support_numerics.json).

- Az invariancia tényleges legnagyobb eltérése 1,07e-14 mm.
- A mintavételes referenciától való legnagyobb relatív eltérés 2,0e-5. Ez a középpont-
  szabály felbontása, nem a módszer hibája.
- Érintésnél a hamis hossz 0.
- A módszer valós aritmetikában egzakt. A kollineáris csúcsokra és a bejárási irányra
  való invariancia csak kerekítési hibáig áll, a fenti mért mértékben; egzakt
  invarianciát nem állítok.

### Alapértelmezett policy, reprezentatív esetek

Forrás: [geometry.json](../../headless_results/task_math_11b/geometry.json),
**ALL_OK** (18/18). Esetek: 6 fixture, a gép- és tanulótesztek 6×6×1-es doboza,
box proba, demo_torus döntött; mindkét módban.

- Az igazítás előtti és utáni pontok mind bitre azonosak (összesen 17 598 pont).
- Az inset mód minimális előjeles insetje rétegenként mindig 0,2 mm (box proba: 20
  réteg, torus: 24 réteg). Ugyanott a legacy réteg-1-e:

| Eset | GP támasz | Legacy eltolás | Legacy réteg-1 inset |
|---|---:|---|---:|
| Egymásra rakott, azonos | 1,000 | `(0, 0)` | +0,2 |
| Elmozdulás 1 mm | 0,490 / 0,490 | `(−1, 0)` | −0,8 |
| Elmozdulás 2 mm | 0,440 / 0,438 | `(−2, 0)` | −1,8 |
| Döntött asztal, `atan(0,5)` | 0,491 / 0,492 | `(−0,5; 0)` | −0,3 |
| Keret+lyuk+sziget | 1,000 | határmód `(0, −0,185)`, inset `(0, 0)` | +0,2 |
| Különálló szigetek, (1; 0,5) | 0,100 / 0,111 | `(−1,22; −0,5)` és `(−1,2; −0,5)` | −1,044 |
| Doboz 6×6×1 (gép/tanuló fixture) | 1,000 | `(0, 0)` | +0,2 |
| box proba 20×20×5 | 1,000 | `(0, 0)` | +0,2 |
| demo_torus, döntött 12°/40° | 0,000 | `(2, 0)` | −1,799 |

- A GP és a legacy XY-különbsége a sűrítés előtt mindenhol pontosan \|s\|.
- A legacy eltolás kerekítés miatt megváltoztathatja a sűrítési pontszámot (17 → 19
  pont a keret egy 10 mm-es élén). Ez meglévő legacy-mellékhatás; 3 esetben fordul elő.
- A demo_torus döntött esetén a 0 támasz azt jelenti, hogy a geometria nem támasztott.
  A rendszer ezt jelenti, nem formálja át.

### Legacy kompatibilitás

Forrás: [legacy_compare.json](../../headless_results/task_math_11b/legacy_compare.json),
**ALL_EQUAL**.

- A régi bázis alapértelmezését vetettem össze az új kód explicit
  `LEGACY_VERTEX_SHIFT_V0`-jával. Ugyanaz a 9 eset, mindkét módban: 18/18.
- A pálya bitre azonos, a `segment_id` sorrenddel együtt.
- Mind a 8 M11-metaadatkulcs azonos. Új kulcs pontosan `policy`,
  `policy_preserves_geometry` és `support`; a jelzők `LEGACY_VERTEX_SHIFT_V0`, illetve
  `False`.

## GATE-3 · Szűkített lezárás

### Tesztválasztás

- Csak a `slicer.py` változott. Az új modul nem kellett; az M05 kernelt adapterrel
  használom újra.
- Közvetlenül érintett:
  - minden `generate_planar_segments`-hívó (alapértelmezés-váltás);
  - az M11 igazítási tesztek;
  - az M09 integráció (`SupportGrid`-csere);
  - az M10 inset-integráció;
  - a pipeline igazítási és tengelytesztjei;
  - az M06 E-szerződés.

### Futtatott parancsok

| Parancs | Darab | Kilépési kód |
|---|---|---|
| `.venv-dev/bin/python -B tests/test_geometry_preserving_alignment.py -v` | 10/10 OK | 0 |
| `.venv-dev/bin/python -B -m unittest tests.test_geometry_preserving_alignment -v` (burkoló) | 1/1 OK | 0 |
| `.venv-dev/bin/python -B tests/test_layer_alignment.py -v` (M11, legacy explicit) | 16/16 OK | 0 |
| `.venv-dev/bin/python -B tests/test_point_grid.py -v SlicerIntegrationTest` | 3/3 OK | 0 |
| `.venv-dev/bin/python -B tests/test_perimeter_offset.py -v SlicerIntegrationTest` | 4/4 OK | 0 |
| `.venv-dev/bin/python -B tests/test_extrusion_math.py -v GeneratorIntegrationTests` | 5/5 OK | 0 |
| `tests.test_csv_pipeline` (teljes modul, aktív `core` és `ALIGNMENT_POLICIES` ellenőrizve) | 15/15 OK | 0 |
| `scripts/task_math_11b.py reproduce --source m11base` | G0 rögzítve | 0 |
| `scripts/task_math_11b.py legacy` (bázis és aktív), `compare` | ALL_EQUAL 18/18 | 0 |
| `scripts/task_math_11b.py geometry` | ALL_OK 18/18 | 0 |
| `git diff --check` | — | 0 |

Az új, nem követett fájlokban sorvégi szóköz nincs.

Az első futásnál két új teszt bukott el. Mindkettő a tesztben volt hibás, és javítva
újrafutott:

- Az egy folyamaton belüli digest a globális `PathSegment.segment_id` számláló miatt
  tért el. A bázisban is így van; azóta ID nélküli geometriai digest a mérce.
- A döntött keretes esetnél Δz = 0,5 túl kicsi vetített eltolást adott.

### Lefelé irányuló kompatibilitás

- **Az alapértelmezés változott.**
  - Ahol a legacy nem nulla eltolást választott, a pálya réteg-1-e most \|s\|-sel más
    (a modell valódi geometriája).
  - Nulla eltolásnál az értékek azonosak. A legacy úton a réteg-1 csúcspontjainak `x, y`
    típusa `np.float64` volt; most `float` marad, a −0.0 pedig megmarad.
  - A történeti M05–M11 bitazonossági bizonyítékok fájlként érvényesek, de a régi
    `default` parancsok újrafuttatása eltérést mutatna. Ehhez
    `alignment_policy=LEGACY_VERTEX_SHIFT_V0` kell.
- **Az M09 `SlicerIntegrationTest`** az új alapértelmezés mellett nem keres jelöltet,
  ezért magától átmegy. A legacy rács–kimerítő egyezést az M11B teszt fedi le.
- **A gép- és tanulótesztek fixture-je** (6×6×1-es doboz): a legacy eltolás 0, a GP
  különbség 0. A csomagok el vannak halasztva.
- **GUI:** a planáris szeletelőt nem hívja, nem érintett.
- **Blokkoló hívói inkompatibilitást nem találtam.**

### Kifejezetten elhalasztva, nem PASS

- A teljes motorregresszió: pipeline-, gép-, tanuló-, GUI- és render-csomagok, köztük a
  `test_path_point_evaluator` és a `test_learning_db`.
- Az M01–M10 többi tesztfájlja; az M09 teljes G3-regressziója.
- Ezek a következő integrációs mérföldkőnél esedékesek.

### Környezet és hash-ek

Python 3.9.6, numpy 1.26.4, `.venv-dev`. Az aktív `core`:
`versions/v2.0.12/source/core/slicer.py`. A hash-ek első 16 jegye:

| Fájl | SHA-256 |
|---|---|
| `core/slicer.py` | `22e9d3ebceb620b0` (bázis `0bf63b9643dc5d85`) |
| `tests/test_geometry_preserving_alignment.py` (új) | `70a7a940aeb79104` |
| `tests/test_layer_alignment.py` (`capture`: legacy explicit) | `cbad6bf5dfec8bb7` |
| `scripts/task_math_11b.py` (új) | `3e782d07774ad521` |
| `baseline_state.txt` | `ab01a538eecef08e` |
| `g0_reproduce.json` | `ea11769e00ee7fa4` |
| `legacy_base.json` / `legacy_new.json` | `edf4cbc41ddd0999` / `1aa9d044f61a17c5` |
| `legacy_compare.json` | `51b5ec7f8f9dd589` |
| `geometry.json` | `cb01780407910f1e` |
| `support_numerics.json` | `0330f4885eab105c` |

A `point_grid.py`, a `perimeter_offset.py` és a `planar_infill.py` változatlan.

## Fennmaradó korlátok

1. **Támaszmetrika.**
   - Középvonal-távolság proxy, `r = w`. Azt jelzi, hogy a két csík lábnyoma érintkezik
     vagy átfed.
   - Nem terület, térfogat, csíkháló vagy fizikai támasz.
   - Döntött keretben a vetítés nem izometrikus (a döntés irányában `cos t`-szeres
     zsugorítás).
   - Csak az 1. és 0. réteget értékeli, az igazítás eddigi hatókörében.
2. **Az M05-kernel belső attribútumaira épül** (`a`, `b`, `low_y`, `high_y`,
   `max_span`, `stats`). A teszt rögzíti; ha az M05 változik, ezt is ellenőrizni kell.
3. **Az M10 korlátai változatlanok:**
   - konzervatív miter/szögletes inset, nem egzakt erózió;
   - a minimális kitöltési távolság nem hézagmentes lefedés;
   - vékony falak eltűnnek;
   - összecsípődésnél `TOUCHING_BOUNDARY` hiba.
4. **A `BOUNDARY_V0` szélességhibája** megmaradt: a csík w/2-vel túlnyúlik.
5. **Legacy.**
   - Elérhető, de az insetet megsértheti, és csúcs-alapú, háromszögelésfüggő,
     javulási küszöb nélküli.
   - A sűrítési pontszámot kerekítés miatt változtathatja.
   - Nem geometria-tanúsított.
6. **Nem nulla modellkeretbeli eltolás** csak külön opt-in szerződéssel lehetséges:
   felhasználó által jóváhagyott geometriai eltérési kerettel és konzervatív teljes
   szakasz/csík befoglalás-ellenőrzéssel. Ilyet nem implementáltam.
7. **`segment_id`:** folyamatonként globális számláló. Egy folyamaton belüli digest-
   összevetésnél ki kell hagyni (meglévő viselkedés).
8. **Fizikai minősítés nincs.** `NOT_QUALIFIED` változatlan.

## Gráfállapot

- `M11B` szűkített `VERIFIED`, nem `VERSIONED`. Új csomópont: `M11 → M11B → M18`.
- `M11` történeti eredményei változatlanok.
- `M09` `PARTIAL` (elhalasztott regresszió).
- `M12` előfeltétele (geometria-megőrző út és kompatibilitás) a vizsgált hatókörben
  teljesül; csak külön utasításra indul.
