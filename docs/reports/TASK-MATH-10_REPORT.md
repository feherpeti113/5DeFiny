# TASK-MATH-10 · Perimeter-eltolás

> Állapot: **szűkített (scoped) ellenőrzéssel `VERIFIED`**. A GATE-0…GATE-3 lefutott,
> a G3 az új, szűkített tesztpolitika szerint. A planáris perimeter-középvonal
> mostantól `line_width/2`-vel az anyagba tolható: ez az opt-in
> `HALF_WIDTH_INSET_V1` mód. Az alapértelmezett kimenet (`BOUNDARY_V0`) bitre
> változatlan. A teljes motor-regresszió el van halasztva, nem PASS. Commit, tag, merge,
> push nem történt. A fizikai `NOT_QUALIFIED` állapot változatlan.

## GATE-0 · Audit

### Kiinduló állapot

- **Alap:** `math-01-08` → `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e` (`evolve-03`) és a
  commitolatlan M09-munkafa.
- **Pillanatkép:** [baseline_state.txt](../../headless_results/task_math_10/baseline_state.txt)
  (git status és a `core/slicer.py`, a `core/slicing/*.py`, a gráffájlok, a sablon
  SHA-256-ja). A forrásfa másolata a scratchpadben készült az alapértelmezett mód
  összevetéséhez.
- **M09 záró ellenőrzés (előfeltétel):** megvan. A szubnormális `r²` visszaesése
  (`r² < float64.tiny` → `RADIUS`) és a két teszt a
  [TASK-MATH-09_REPORT.md](TASK-MATH-09_REPORT.md) „Záró ellenőrzés” szakaszában van.
  Nyitott helyességi kérdés nincs.
- **Érintetlenül hagyva:** az M09-munka, `.vscode/`, `demo/`, a két `gui_exports`
  könyvtár, `TASK-MATH-09_Codex.md`, `TASK-MATH-10_Codex.md`, a két
  `fiveaxis-*.json` és minden archívum.

### Hívók és a mai szemantika

| Szereplő | Hely | Mai viselkedés |
|---|---|---|
| perimeter | `slicer.generate_planar_segments` | `('external_perimeter', contour, island_id)`: a középvonal **maga a metszetkontúr**, eltolás nincs |
| kitöltés (M05) | `_infill_lines` → `planar_infill.infill_lines` | egzakt euklideszi beljebb húzás, `c = line_width`, `r = max(c − τ, τ)` |
| varrat (M07) | `seam_selection.select_layer_seams(contours)` | kanonikus gyűrűsorrend, varrat a gyűrű csúcsán |
| extrudálás (M06) | a szegmensciklus | `ΔE = A(w, h)·L / A_fil` a tényleges úthosszból; mozgásnál `E` változatlan |
| második réteg igazítása | `_align_second_layer`, `measure_layer_overlap` | a `external_perimeter` pontjain dolgozik |
| kalibráció, VIS-03, EVOLVE, PATH-BRIDGE | saját kontúrútjuk van | nem használják a planáris perimetert |

**Egységek és konvenciók:**

- mm, a réteg XY síkjában;
- tekercselés: külső CCW, lyuk CW (`_orient_rings`);
- hegesztési tolerancia `τ = max(kiterjedés·1e-7, 1e-8)`;
- rétegenként előbb a perimeter, aztán a kitöltés;
- a perimeter `island_id`-je a gyűrű indexe, a kitöltésé a külső gyűrű indexe.

**G0 reprodukció:**

- A 20×20-as dobozon a `BOUNDARY_V0` perimeter x ∈ [0, 20]. A névleges csík tehát
  [−0,2; 20,2], vagyis a külső méret `+w`, a lyuk `−w` (w = 0,4).
- A meglévő szerződés belül konzisztens: határon futó perimeter és `c = w` kitöltés
  pontosan érintkezik. A hiba a perimeter helye, nem a kitöltésé.

**Függőségek:** nincs `shapely` és nincs `pyclipper`; a `requirements.txt` csak numpy és
trimesh. Saját kernel készült a meglévő egzakt predikátumokra építve
(`planar_contours._turn`, `nesting`, `planar_infill.validate_rings`,
`reference_plane_slicing._inside/_shoelace`). Új függőség nincs.

### Szerződés

- **Előjeles eltolás** a réteg XY síkjában: a pozitív `d` az anyag felé mutat (a külső
  határ befelé megy, a lyuk nő). A középvonal az `Ω_d = {p ∈ Ω : dist(p, ∂Ω) ≥ d}`
  tartomány határa, miter-sarkokkal.
- **Első középvonal:** `d = w/2`. Több perimeter nincs, mert a szeletelőben nincs
  perimeter-szám vagy -lépésköz szerződés. A `w/2 + k·spacing` vonalak ezért nem
  készülnek.
- **Sarokszabály:**

  | Csúcs | Eljárás | Eredmény |
  |---|---|---|
  | konvex anyagcsúcs | kitérő az eredeti csúcson át, ezt az unió visszavágja | az `Ω_d` egzakt sarka |
  | reflex csúcs, `d/cos(θ/2) ≤ 2d` | miter | éles sarok |
  | reflex csúcs, efölött | négyzetes vágás a felezőre merőlegesen, `d` távolságra | levágott sarok |

  A sarokkinyúlás legfeljebb `max(2, √2)·d`.
- **Numerika:**
  - a nyers eltolás floatban készül;
  - minden metszés és felosztás egzakt racionális;
  - a megtartás a pozitív körüljárási szabály szerint dől el;
  - a végén a csúcsok floatra kerekítve, majd M02/M05-validáció;
  - a `|A|/P ≤ τ` szálkagyűrűk kiesnek, és ez jelentve van.
- **Kitöltés:** az eltolt gyűrűkön, változatlan `c = w` távolsággal fut. A kitöltés és a
  perimeter középvonala így legalább `w − τ` távolságra van egymástól, a két csík
  `τ`-n belül érintkezik: nincs dupla töltés és nincs rés.
- **Szándékos geometriaváltozás:** csak opt-in módban, a perimeter és a kitöltés
  helyében, valamint az E-ben (az új úthosszból).
- **Változatlan:**
  - az alapértelmezett kimenet;
  - Z, normálisok és TCP-szerződés;
  - extrudálási modell;
  - a mozgások `E = 0`;
  - kalibráció, VIS, EVOLVE, PATH-BRIDGE.

**GATE-0 PASS.** A szerződés rögzíthető volt, blokkoló nincs.

## GATE-1 · Implementáció

[perimeter_offset.py](../../versions/v2.0.12/source/core/slicing/perimeter_offset.py)
(`OFFSET_VERSION = 'PERIMETER_OFFSET_MITER_V1'`), `offset_rings(contours, distance,
tolerance, *, miter_limit=2.0, stats=None)`.

1. Bemenet: `validate_rings` (M02/M05). Hibás gyűrű → `ContourTopologyError`; nem
   véges vagy negatív paraméter → `ValueError`; üres bemenet → `[]`; `d = 0` → a
   bemenet változatlanul.
2. Tájolás mélység szerint, az anyag mindig balra (`nesting`).
3. Nyers eltolt út gyűrűnként, a fenti sarokszabállyal (a fordulás irányát az egzakt
   `_turn` dönti el). A 180°-os hajtűcsúcs → `PerimeterOffsetError('DEGENERATE_VERTEX')`.
4. Az összes nyers szegmens egzakt metszése: söprés x szerint, bbox-szűrő, `_turn`,
   majd `Fraction` paraméterek. Kollineáris átfedésnél felosztás az átfedés végpontjainál.
5. Osztályozás láncolatonként: körüljárási szám az él közepén, `+x` sugárral (vízszintes
   élnél elforgatott keretben), float előszűrővel és egzakt kiértékeléssel. A közös
   élcsoportok előjelesen számítanak. Az él akkor marad meg, ha balra `> 0`, jobbra
   `≤ 0`.
6. Összefűzés gyűrűkké. Egy csúcsból kétfelé induló határ →
   `PerimeterOffsetError('TOUCHING_BOUNDARY')`; nyitott lánc → `OPEN_BOUNDARY`.
7. Kerekítés, szálkaszűrés, M02/M05-validáció (`INVALID_OFFSET_RING:*`),
   tájolás és mélység egyezése (`ORIENTATION_MISMATCH`), sziget-tulajdon
   (`OWNERSHIP`).
8. Kanonikus kimenet: minden gyűrű a lexikografikusan legkisebb csúcsán kezdődik, a
   gyűrűk e szerint rendezve. A `stats` mezői: `source_island`, `collapsed_islands`,
   `crossings`, `detours`, `miter_joins`, `square_joins`, `max_join_extension`,
   `dropped_rings`.

**Bekötés** ([slicer.py](../../versions/v2.0.12/source/core/slicer.py)):

- új paraméter: `generate_planar_segments(..., perimeter_placement=PERIMETER_BOUNDARY)`,
  értékei `BOUNDARY_V0` (alapértelmezett) és `HALF_WIDTH_INSET_V1`; ismeretlen érték →
  `ValueError`;
- inset módban rétegenként `contours = offset_rings(contours, w/2, τ)` fut, a
  `select_layer_seams` **előtt**, így a varrat, a sorrend és a kitöltés is az új
  gyűrűkre épül;
- hiba → `PerimeterOffsetError` a réteg és a `slice_z_mm` diagnosztikájával;
- metaadat: `return_alignment['perimeter']` (mód, verzió, `offset_mm`, `miter_limit`,
  rétegstatisztika), **csak inset módban**; az alapértelmezett szótár változatlan;
- az E-t a meglévő ciklus számolja a tényleges új úthosszból, a mozgások `E = 0`-ja
  változatlan;
- kétszeres eltolás nincs: a perimeter egyszer tolódik, a kitöltés a meglévő `c = w`
  távolsággal az eltolt gyűrűkön fut.

**GATE-1 PASS.**

## GATE-2 · Ellenőrzés (minimális)

### Új tesztek

[test_perimeter_offset.py](../../tests/test_perimeter_offset.py): 16 teszt és a
`discover`-burkoló.

| Teszt | Várt | Kapott |
|---|---|---|
| téglalap 20×20, d = 0,2 | 19,6×19,6, sarkok (0,2; 0,2)…(19,8; 19,8), hossz 78,4 | egyezik, hiba ≤ 1e-12 |
| négyzetes lyuk 8…12 | nő, miter-sarkok 7,8 / 12,2, CW, hossz 17,6 | egyezik, 4 miter |
| `d = 0` | a bemenet bitre | egyezik |
| hibás bemenet | `ValueError` / `ContourTopologyError` (csokornyakkendő) | egyezik |
| eltűnés | 20×0,3-as csík és 0,39-es négyzet → `[]`, `collapsed_islands = [0]`; 0,41 → 0,01-es négyzet | egyezik |
| L alak, d = 0,5 | reflex miter (3,5; 3,5) | egyezik |
| V-bevágás | négyzetes vágás, kinyúlás ≤ 2d, távolság ≥ d | egyezik |
| hegyes háromszög | a beírt kör középpontjára vett hasonlóság, `(r − d)/r`; `d > r` → `[]` | eltérés ≤ 1e-9 |
| keskeny nyak (0,3 < 2d) | 2 gyűrű, ugyanaz a sziget; 0,6-os nyak → 1 gyűrű | egyezik |
| lyukak összenövése | 0,3-as rés → 1 lyuk; 0,5-ös → 2 lyuk; lyuk a külső határ mellett → 1 C-gyűrű | egyezik |
| sziget a lyukban | 3 gyűrű, mélység és tulajdon `[0, 0, 2]` | egyezik |
| invariancia | gyűrűsorrend, csúcsforgatás, tájolás-csere, ismétlés → bitre azonos | egyezik |
| távolság-orákulum | 12 véletlen csillag lyukkal, 3 `d`; csúcsok ≥ d és az anyagban; rácspontok: `dist < d` sosem, `dist > 2d` mindig benne | egyezik |
| szeletelő, alapértelmezett | = explicit `BOUNDARY_V0`, nincs `perimeter` kulcs; ismeretlen mód → `ValueError` | egyezik |
| szeletelő, doboz | 0,2…19,8, hossz 78,4, `ΔE = w·h·78,4/A_fil`, kitöltés ≥ w − 1e-5, mozgás `E` állandó | egyezik |
| szeletelő, lyuk + sziget | spanok (0,2; 19,8), (7,8; 12,2), (9,2; 10,8); kitöltés bent és ≥ w; 3 gyűrű/réteg | egyezik |
| hibaút | `PerimeterOffsetError` réteginformációval („0. réteg”) | egyezik |

### Analitikus várt és kapott ([geometry.json](../../headless_results/task_math_10/geometry.json))

| Eset | Várt | Kapott | Max. hiba |
|---|---|---|---|
| téglalap, d = 0,2 | 19,6×19,6, 78,4 mm | ugyanaz | 0 |
| téglalap és lyuk | 78,4 + 17,6 mm, lyuk 7,8…12,2 | ugyanaz | 0 |
| L alak, d = 0,5 | 36,0 mm, reflex (3,5; 3,5) | ugyanaz | 0 |

### Valós STL-ek és fixture inset módban

Ugyanez a fájl. Független ellenőrzések:

- az inset perimeter minden pontja a `BOUNDARY_V0` anyagában van, és ≥ w/2 távolságra
  a határtól;
- a kitöltés az inset gyűrűkön belül van, és ≥ `w − τ` távolságra tőlük;
- szegmensenként `|ΔE − w·h·L/A_fil|`;
- az 1. réteget csak akkor nézem, ha a két mód eltolása azonos.

| Modell | Rétegek (ellenőrzött) | Min. perimeter-távolság | Min. kitöltés-távolság (`w − τ`) | Max. E-hiba | Perimeterhossz (határ → inset) | Eltűnt sziget / négyzetes sarok / max. kinyúlás |
|---|---|---|---|---|---|---|
| box proba | 20 (20) | 0,199999999999999 | 0,3999980 (`τ = 2e-6`) | 8,0e-14 | 1600,0 → 1568,0 | 0 / 0 / 0 |
| demo_torus | 24 (24) | 0,199999999999989 | 0,3999896 (`τ = 1,04e-5`) | 1,7e-11 | 12 044,346 → 12 044,346 | 0 / 0 / 1,005 |
| definy test | 173 (173) | 0,199999999999991 | 0,3999874 (`τ = 1,26e-5`) | 5,5e-12 | 39 996,770 → 39 208,114 | 2 / 14 / 1,752 |
| definy snakes | — | `ContourTopologyError` (a bemenet hibás, mint eddig) | | | | |
| keret + lyuk + sziget | 2 (1) | 0,199999999999999 | 0,3999980 | 2,6e-14 | 104,0 → 102,4 | 0 / 0 / 1,414 |

A torusznál az összhossz nem változik: a külső kör `2πd`-vel rövidül, a lyuk ugyanennyivel
nő. **ALL_OK = True.**

### Az alapértelmezett kimenet változatlan

[default_baseline.json](../../headless_results/task_math_10/default_baseline.json) (a
`core` a pillanatképből töltődött),
[default_new.json](../../headless_results/task_math_10/default_new.json) (aktív fa),
[compare_default.json](../../headless_results/task_math_10/compare_default.json).

- A teljes `PathPoint`-kimenet SHA-256-ja `include_travel=True` mellett: box proba,
  demo_torus, definy test, keret-fixture.
- A `definy snakes` hibadiagnosztikájának SHA-256-ja.
- **ALL_EQUAL = True** (5/5).

### Idő és memória (egy futás, füstteszt, nem benchmark)

[smoke.json](../../headless_results/task_math_10/smoke.json):

| Modell | `BOUNDARY_V0` | `HALF_WIDTH_INSET_V1` |
|---|---|---|
| demo_torus | 2,00 s, 8,19 MB | 3,74 s, 8,14 MB |
| definy test | 3,89 s, 19,51 MB | 10,69 s, 19,03 MB |
| keret-fixture | 0,074 s, 0,20 MB | 0,116 s, 0,21 MB |

- Az inset mód 1,6–2,7-szer lassabb, a memória gyakorlatilag azonos.
- A költséget az egzakt `Fraction`-elrendezés adja. Egy kockázatmentes rövidítés már
  bent van: a közös végpontú, nem kollineáris pároknál nincs egzakt metszésszámítás.
  Ez 5,7 s-ról 3,7 s-ra vitte le a torust.
- A gépen háttérterhelés volt (load average ~5).

**GATE-2 PASS.**

## GATE-3 · Szűkített lezárás

**Tesztválasztás:**

- A M10 csak a `slicer.py`-t módosítja (új paraméter és opt-in ág), és új modult ad.
- Az M02/M05/M06/M07 modulokat csak olvasva használja; ezek bájtra változatlanok a
  pillanatképhez képest.
- Az alapértelmezett szeletelő-út bitre azonos (lásd fent).
- Ezért csak az új tesztek, a szeletelő pipeline-szerződése és az E-szerződés
  generátor-integrációja futott.
- A forrásexport `rglob`-bal gyűjt, az új modul automatikusan bekerül (nincs
  kockázat).

| Parancs | Darab | Kilépési kód |
|---|---|---|
| `.venv-dev/bin/python -B tests/test_perimeter_offset.py -v` | 16/16 OK | 0 |
| `.venv-dev/bin/python -B -m unittest tests.test_perimeter_offset -v` (burkoló) | 1/1 OK | 0 |
| `tests.test_csv_pipeline` (teljes modul, aktív `core` ellenőrizve) | 15/15 OK | 0 |
| `.venv-dev/bin/python -B tests/test_extrusion_math.py -v GeneratorIntegrationTests` | 5/5 OK | 0 |
| `scripts/task_math_10.py default` (pillanatkép és aktív fa) és `compare` | ALL_EQUAL 5/5 | 0 |
| `scripts/task_math_10.py geometry` | ALL_OK | 0 |
| `scripts/task_math_10.py smoke` | 6 futás | 0 |
| `git diff --check` | — | 0 |

**Kifejezetten elhalasztva (nem PASS):** a teljes motor-regresszió (`pipeline`,
`machine`, `learning`, `gui`, `render`), a többi M01–M09 tesztfájl ismétlése, GUI és
render. A következő nagyobb integrációs mérföldkőnél futnak.

**Környezet:** Python 3.9.6, macOS 12.7.6 x86_64, numpy 1.26.4, trimesh 4.6.13
(`.venv-dev`).

**SHA-256:**

| Fájl | SHA-256 |
|---|---|
| `core/slicing/perimeter_offset.py` | `36b35b6dde8b9b1cb137778e8b240c6ee11067fb77ffc26b40098d68bb25f67d` |
| `core/slicer.py` | `8126829b45100d9d84950341b6db499000e60b2452967fd30e65b030ba970670` (M09 után: `0ea1fd8a…`) |
| `tests/test_perimeter_offset.py` | `d1f036ddb5e66d003e03fd8d5b098b84d1f376d3d436fb7150c4b0bad96f48e4` |
| `scripts/task_math_10.py` | `26dd5368bb91919bec90f49b0f585851d414e54a48d90b55c0d6c95faac60e11` |
| `default_baseline.json` | `17ca798d6fb1373291c408ba02d0ea92b32e06903ef902366341ea3c4f894ee9` |
| `default_new.json` | `976d0eaceb9ccf66be75f299f3494838c7033867a672421f006be54a558f4659` |
| `compare_default.json` | `4cdf56ae7eeff4b962edf8499efb0a1484553bbaad00ed2465eb07c7c2969738` |
| `geometry.json` | `5c8f924e0a18c67acc5ea9b6af6185a48394cac12fef6e1bb50631052f6a84af` |
| `smoke.json` | `80a3a5443511c642483581bbab6a1455c21ae52471e50ff89d1dc0939b2a2ac8` |

A `core/` alatt a pillanatképhez képest csak a `slicer.py` változott, és csak a
`slicing/perimeter_offset.py` új. A meglévő tesztek és bizonyítékok (M07–M09
`headless_results`) érintetlenek.

**GATE-3 PASS (szűkített).**

## Kapuk

- [x] GATE-0 · Audit és szerződés: PASS
- [x] GATE-1 · Implementáció: PASS
- [x] GATE-2 · Minimális ellenőrzés: PASS
- [x] GATE-3 · Szűkített lezárás: PASS; a teljes regresszió elhalasztva

## Módosított fájlok

- [perimeter_offset.py](../../versions/v2.0.12/source/core/slicing/perimeter_offset.py)
  (új): `offset_rings`, `PerimeterOffsetError`, `OFFSET_VERSION`.
- [slicer.py](../../versions/v2.0.12/source/core/slicer.py): `PERIMETER_*` konstansok, a
  `perimeter_placement` paraméter, az inset ág és a metaadat.
- [test_perimeter_offset.py](../../tests/test_perimeter_offset.py) (új): 16 teszt és a
  burkoló.
- [task_math_10.py](../../scripts/task_math_10.py): a sablon helyett `default`,
  `compare`, `geometry`, `smoke`.
- `headless_results/task_math_10/` (új): `baseline_state.txt`, `default_baseline.json`,
  `default_new.json`, `compare_default.json`, `geometry.json`, `smoke.json`.
- Ez a riport, valamint a [check.md](logics/check.md) és a
  [check1.md](logics/check1.md) M10-sora.

Profil, kinematika, kalibráció, VIS/EVOLVE, GUI, extrudálási alapérték, G-kód és mozgás
változatlan.

## Korlátok

1. **Az eltolás opt-in.** Az alapértelmezés továbbra is a határon futó perimeter, a
   +w / −w méreteltéréssel. Az alapértelmezés átállítása minden planáris kimenetet és
   több meglévő tesztet érint; külön jóváhagyott döntés és teljes regresszió kell
   hozzá. A GUI-ban nincs kapcsoló (GUI-fejlesztés tiltva).
2. **Egy perimeter.** Nincs perimeter-szám/lépésköz szerződés, ezért nincs
   `w/2 + k·spacing`.
3. **Sarkok:** a reflex sarkoknál a miter vagy a négyzetes vágás mélyebbre megy, mint a
   kerek eltolás (legfeljebb 2d). Ott a perimeter és a kitöltés kissé beljebb fut; ez kis
   alultöltés lehet, de a csík sosem lóg ki az anyagból.
4. **Vékony részek:** a `w`-nél keskenyebb részek eltűnnek (`collapsed_islands`;
   definy: 2 eset). Résfeltöltés nincs, a hiány csak a metaadatban látszik.
5. **Érintkező határok:** a pontban érintkező eltolt határokat (pinch) a kernel nem
   bontja szét, hanem `PerimeterOffsetError('TOUCHING_BOUNDARY')`-t dob, vagyis a hiba
   kifejezett, nem csendes. A valós STL-eken nem fordult elő.
6. **Teljesítmény:** az inset mód 1,6–2,7-szer lassabb (egzakt elrendezés).
   Optimalizálás csak külön feladatként.
7. **3D:** a garancia a réteg középsíkjára vonatkozik (mint az M05-nél), nem a szálak
   3D térfogatára.
8. **Teljes regresszió elhalasztva** (lásd GATE-3).

## Gráfállapot

- **M07:** planáris `VERIFIED`; EVOLVE/VIS integráció `PARTIAL` (`SEAM-SYNC-01`
  `PLANNED`); `VERSIONED` (`math-01-08`). Változatlan.
- **M08:** helyesség `VERIFIED`, teljesítmény `PARTIAL`; `VERSIONED`. Változatlan.
- **M09:** `PARTIAL` (a halasztott G3 regresszió miatt); nem `VERSIONED`. Változatlan.
- **M10:** szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29). Opt-in
  `HALF_WIDTH_INSET_V1`, az alapértelmezés változatlan; a teljes regresszió elhalasztva;
  nem `VERSIONED`.
- **M11:** nem indult.
