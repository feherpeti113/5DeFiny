# TASK-MATH-11 · Rétegeltolási heurisztika

**Állapot:** szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29). Nincs commit, nincs
tag, nem `VERSIONED`.

**Eredmény röviden:**

- A második réteg igazítása ugyanazt a jelöltkészletet, célfüggvényt és döntetlenszabályt
  használja, mint korábban, de olcsóbban:
  - a jelölteket tömbökön pontozza;
  - egyetlen támaszindexet használ;
  - pontosan megáll, amint egy jelölt eléri az 1,0-t;
  - a szerszámtengely-számítás vektorizált.
- A kimenet bitre azonos a befagyasztott M10 bázissal (32/32 eset, mindkét
  perimeter-módban). Az egyetlen kivétel az inset módban hozzáadott audit-kulcs.
- Gyorsulás az igazítási lépésben:
  - sűrű henger: 11-szeres;
  - sűrű, megállás nélküli rácseset: 4,7-szeres;
  - tórusz: 2-szeres.
- A `PathPoint`-másolatok száma 216 094-ről 8 042-re csökken.
- **Felderített konfliktus:** inset módban a rétegeltolás megsértheti az M10 inset-szerződést.
  Ezt a metaadat jelzi, javítás nincs.
- **Nyitott korlát:** a heurisztika célfüggvényének korlátai megmaradtak. Ezek nem
  implementációs hibák, és az alapértelmezett úton tilos csendben megváltoztatni őket.

## GATE-0 · Audit

### Kiinduló állapot

- `HEAD` = `866fd3f` (`evolve-03`, `math-01-08`), plusz a nem commitolt M09/M10 munkafa.
- A teljes `git status` és a forrás-hash-ek:
  [baseline_state.txt](../../headless_results/task_math_11/baseline_state.txt).
- Befagyasztott bázis: a teljes aktív forrás (`__pycache__` nélkül) másolata a
  scratchpadben.
  - A `core_file` a futtatások összevetésében ellenőrizve.
  - A `slicer.py` hash-e a másolásakor `8126829b…` (az M10 állapota).

### A meglévő algoritmus

Helye: `slicer._align_second_layer`, amelyet a `generate_planar_segments` hív a
rétegenkénti pályaépítés után, és a sűrítés előtt.

| Elem | Tartalom |
|---|---|
| Bemenet | A 0. és 1. réteg `external_perimeter` **csúcspontjai**, sűrítés előtt (`_segment_points`) |
| Keret | `_project_bed_xy`: merev asztaldöntés (`bed_tilt_deg`) a `bed_rotation_deg` irányában. A vetített koordináta `along·cos t + z·sin t`. Egység: mm |
| Jelöltek (51) | `(0,0)`; a középpont-eltolás (a csúcsátlagok különbsége, `MAX_LAYER_SHIFT = 2` mm-re vágva); a 9×9-es rács a ±2 mm-es négyzetben, a 2 mm sugarú körön belül (49 db) |
| Célfüggvény | Egy jelölt pontszáma a 0. réteg valamely vetített csúcsától legfeljebb `r = max(w, 1e-6)` távolságra eső eltolt réteg-1 csúcsok aránya (M09 predikátum) |
| Döntetlen | `max(candidates, key=…)`: az első maximum nyer |
| Korlát | Az eltolás normája legfeljebb 2 mm. Nincs minimális javulási küszöb |
| Tartalék | Üres 0. vagy 1. réteg esetén a szegmensek érintetlenek, `shift = (0,0)`, `overlap = 0` |
| Alkalmazás | A győztes eltolás az 1. réteg **összes** pontjára vonatkozik (perimeter, kitöltés); utána egyszer fut az `_apply_triangle_tool_axes` |
| Metaadat | `overlap`, `original_overlap`, `shift`, `minimum`, `bed_tilt_deg`, `bed_rotation_deg`, `tool_tilt_deg`, `orientation_layers`. `return_alignment` esetén az `overlap` kulcsot a `measure_layer_overlap` felülírja a sűrített pályán mért értékkel |

### A mért szűk keresztmetszet

Henger, 2000 szakasz, 0,5 mm-es rétegek, egy hívás. A teljes generálás 8,4 s, ebből
az igazítás 5,7 s:

- a jelöltenkénti `dataclasses.replace` másolás és listaépítés kb. 2,2 s
  (220 095 `PathPoint`-másolat);
- a 54 lefedettség-lekérdezés 1,41 s, mindegyik saját rácsot épít;
- az `_apply_triangle_tool_axes` 1,9–2,4 s.

Az M09 a szerszámtengely-számítást „jelöltenkénti” költségként írta le. Ez pontosítandó:
a számítás hívásonként **egyszer** fut, a győztesre. Azért drága, mert pontonként
10 háromszöget értékel ki kis numpy-tömbökkel.

### A győztesig halasztható műveletek

A pontszám, a megvalósíthatóság, a sorrend és a lebegőpontos szemantika nem változik:

| Művelet | Döntés | Indoklás |
|---|---|---|
| `PathPoint`-másolat jelöltenként | elhagyható | `xy + shift` ugyanaz az IEEE-összeadás, mint a `point.x + shift[0]`; utána ugyanaz a vetítés |
| Rácsépítés jelöltenként | egy index hívásonként | Ugyanaz a támasz (privát másolat), sugár és keret; az M09 szerint minden út bitre egyezik |
| Végső `overlap` újraszámítása | a győztes pontszáma | Ugyanaz a számítás ugyanazokon a koordinátákon |
| Jelöltek az első 1,0 után | kihagyható | A pontszám `n_fedett / n` legfeljebb 1,0, így később csak szigorúan nagyobb nyerhetne, ami lehetetlen |
| Réteg-1 pontok eltolása és tengelyek | egyszer, a győztesre | Így volt eddig is; a szerszámtengely a végleges koordinátákból számolódik |
| Pontonkénti háromszög-terület | vektorizált | A `b − a`, `c − a` és az `np.cross` elemenkénti IEEE-műveletek; a terület ugyanaz a `np.linalg.norm` soronként |

A jelöltkészlet, a célfüggvény és a döntetlenszabály változatlan, ezért verziózott
opt-in nem kellett.

### M10-szerződés

1. **Konzervatív inset, nem egzakt erózió.**
   - A `HALF_WIDTH_INSET_V1` minden középvonalpontja legalább `d = w/2` távolságra van a
     határtól (mért minimum: `d`).
   - Beforduló (reflex) saroknál az egzakt euklideszi erózió `d` sugarú körív a csúcs
     körül. Az M10 ott élesen zár (legfeljebb `2d` kinyúlás) vagy szögletes vágást ad, így
     a középvonal ott `d`-nél messzebb fut.
   - Az M10 tartománya tehát részhalmaza az egzakt eróziónak, de nem azonos vele.
2. **A minimális kitöltési távolság nem hézagmentes lefedés.**
   - A kitöltés legalább `w − τ` távolságra van a perimeter-középvonaltól. Ez csak az
     átfedés hiányát jelenti.
   - Hézag marad a konvex sarkoknál, a kitöltővonalak végeinél és 100% alatti sűrűségnél.
   - Az `E = A·L` nem modellezi a csíkok éles fordulóbeli önátfedését.
   - Ez a korlát itt, külön van rögzítve; a történeti M10-bizonyítékok változatlanok.
3. **Az eltolás megsérti az inset-szerződést.**
   - Az igazítás az inset **után** tolja el a teljes 1. réteget.
   - A rétegen belüli távolságok (perimeter–kitöltés, hossz, E) megmaradnak. A réteg
     saját anyaghatárától mért távolság viszont csak `d − |s|`-sel korlátos alulról,
     negatív érték esetén a pont az anyagon kívül is lehet.
   - Mérve a korlát éles: egységnyi eltolásnál −0,8 mm, 2 mm-nél −1,8 mm (lásd G2).
4. **Biztonsági állítás nincs.** A lefedettség csúcs–csúcs létezés-lekérdezés.
   Geometriai vagy fizikai biztonságot nem bizonyít.

### Felderített célfüggvény-korlátok

Ezek már a bázisban is így működtek. A kód nem változtat rajtuk; dokumentálva vannak.

- **Háromszögelés-függés.**
  - A pontszám a nyers kontúrcsúcsokat számolja, köztük az oldalátlók metszéspontjait,
    amelyek rétegről rétegre vándorolnak.
  - A függőleges keret+lyuk+sziget prizmán `BOUNDARY_V0` módban a középpont-eltolás
    `(0, −5/27)` mm nyer (0,519 → 0,556).
  - Inset módban a kollineáris csúcsok kiesnek, ott 0 az eltolás.
  - Az igazítás így módfüggő.
- **Nincs javulási küszöb.** A döntött tóruszon (12°/40°) a 0,0-s pontszám 0,023-ra nő,
  ehhez 2 mm-es eltolás tartozik.
- **Két különböző „overlap”.** A metaadat `overlap` értéke a sűrített pályán mért érték,
  nem az eltolást kiválasztó pontszám. A keret-fixture-ön a kettő 0,703, illetve 0,556.

### Érintett tesztek

- A `test_csv_pipeline` igazítási és szerszámtengely-tesztjei (6 a 15-ből).
- A `test_point_grid.SlicerIntegrationTest`: a `SupportGrid` cseréjére épül.
- A `test_perimeter_offset.SlicerIntegrationTest`: inset metaadat.
- A `test_extrusion_math.GeneratorIntegrationTests`: `return_alignment`.
- Eszközfüggés: a `task_math_09.py queries` a `slicer._point_coverage_xy` hívásait
  figyeli. Az M11 után a jelöltlekérdezések a `_ShiftScorer`-en át mennek, így egy
  újrafuttatás kevesebb lekérdezést látna. A történeti `queries.json` az M09-állapot
  bizonyítéka marad; nem futtattam újra.

## GATE-1 · Implementáció

Egyetlen forrásfájl változott, a [slicer.py](../../versions/v2.0.12/source/core/slicer.py);
a M09/M10 modulok bájtra azonosak.

- **`_project_bed_xy_arrays`:** a vetítés tömbös alakja, ugyanazokkal a műveletekkel. A
  `_project_bed_xy` erre delegál.
- **`_second_layer_shift_candidates`:** a régi jelöltlista szó szerint, ugyanabban a
  sorrendben.
- **`_ShiftScorer`:**
  - a réteg-1 XY/Z tömbök egyszer épülnek;
  - `score(shift)` = vetítés (`xy + shift`), majd lefedettség;
  - a diszpécselés a `point_grid.coverage` szerint: `GRID_MIN_PAIRS` alatt kimerítő,
    felette egyetlen, lustán épített `SupportGrid`;
  - a futásidőben feloldott `_point_grid.SupportGrid` (a M09-teszt cseréje így is
    érvényes);
  - csak az adott hívásig él, nincs elavult gyorsítótár.
- **`_best_shift`:** a `max` szemantikája (első maximum, szigorú `>`), pontos megállással
  1,0-nál.
- **`_segment_tool_axes`:**
  - a `_local_triangle` jelöltjei ugyanabban a sorrendben (`_triangle_pattern`,
    gyorsítótárazva);
  - egy menetben vektorizált élvektorok és keresztszorzat;
  - soronkénti `np.linalg.norm`, szigorú `>` keresés 0,0-ról;
  - a kiválasztott háromszög súlypont/azimut/normál kifejezései szó szerint a régiek;
  - darabolás 2048 pontonként (csak memóriakorlát).
  - A régi `_local_triangle` és `_triangle_tool_axis` érintetlen referencia maradt.
- **`_inset_shift_audit`:** csak inset módban, az
  `alignment['perimeter']['second_layer_shift']` alatt:
  - `shift_mm`, `shift_norm_mm`;
  - `centreline_inset_lower_bound_mm = d − |s|`;
  - `status`: `INSET_PRESERVED` (`|s| = 0`) vagy `INSET_NOT_GUARANTEED`.
  - Nincs javítás és nincs hatókör-bővítés. Az alapértelmezett metaadat változatlan.

Változatlan maradt:

- a rétegmagasságok;
- a kontúr-tulajdonlás;
- az extrúziós modell és az E;
- a travel `E = 0`;
- a normálok, a fix dőlés utólagos visszaállítása és a kalibrációs/legacy szerződések.

Új függőség nincs.

## GATE-2 · Ellenőrzés

### Új tesztek

Fájl: [test_layer_alignment.py](../../tests/test_layer_alignment.py), 16 teszt és egy
`discover`-burkoló.

Az orákulum (`reference_align`) a régi `_align_second_layer` szó szerinti másolata:

- `PathPoint`-másolat jelöltenként, `max`;
- a régi vetítés saját példányban;
- az M09 kimerítő referencia (`coverage_exhaustive`);
- a pontonkénti `_triangle_tool_axis` lánc.

Összevetve: a teljes szegmens-digest (minden mező bitre, beleértve a −0.0-t és a Python
típusokat), a metaadat `repr`-je és minden jelölt pontszáma.

| Teszt | Mit rögzít |
|---|---|
| `test_tool_axes_fast_path_bitwise` | 11 hossz (1…2100, darabolással) × 4 alak (véletlen, kollineáris, ismétlődő, kör) × 2 dőlés: normálok és utolsó azimut bitre |
| `test_apply_tool_axes_chain_across_segments` | Azimutlánc szegmenseken át, nem orientációs réteggel; `(1,)`, `(1,2)`, `()` |
| `test_perfect_overlap_stops_at_zero_shift` | Azonos rétegek: `(0,0)`, 1,0/1,0; 51 jelölt, **1** kiértékelés |
| `test_equal_score_tie_keeps_first_candidate` | Két 0,5-ös maximum: `(−1,0)` nyer, a támasz sorrendjétől függetlenül |
| `test_no_overlap_all_zero_keeps_zero_shift` | Mind az 51 pontszám 0, a győztes `(0,0)` |
| `test_best_shift_equals_max` | 204 pontszámsor: index és pontszám egyezik a `max`-szal; a kiértékelések száma az első 1,0-ig tart |
| `test_empty_and_sparse_support` | Üres réteg: ugyanaz az objektum jön vissza; 1 támaszpont: 1/3 |
| `test_random_clouds_match_reference` | 10 véletlen felhő (kimerítő és rács, döntött és forgatott keret) az orákulummal szemben |
| `test_one_support_index_per_call` | Pontosan 1 `SupportGrid` hívásonként (51 kiértékelésnél is), két hívás között nincs újrahasználat |
| `test_inset_shift_audit` | Állapot és korlát |
| `test_known_displacement_both_modes` | Ismert (1,0) eltolás mindkét módban; tiszta transzláció, E változatlan; inset módban mért −0,8 = korlát < 0 |
| `test_no_overlap_and_cap` | 15 mm-es elmozdulás: `(0,0)`. 2,2 mm-es: a vágott középpont-eltolás (1. index) nyer, normája legfeljebb 2 |
| `test_tilted_bed_frame` | `t = atan(0,5)`: `(−0,5; 0)` és `(0; −0,5)`, overlap 1,0 |
| `test_hole_island_both_modes` | Inset: `(0,0)`, `INSET_PRESERVED`; határmód: rögzített `(0, −5/27)` (célfüggvény-korlát) |
| `test_dense_grid_case_and_single_layer` | Gyűrűpár (1201×1201, rács): mind az 51 kiértékelve; egyrétegű doboz: érintetlen |
| `test_invalid_inputs_unchanged` | Asztaldöntés > 45°, NaN forgatás, negatív szerszámdőlés, `w = 0`: `ValueError` |

### Várt és kapott értékek

| Eset | Várt | Kapott |
|---|---|---|
| Egymásra rakott doboz, (1, 0) elmozdulás | eltolás ≈ (−1, 0), 1,0 | `(−1,0; 0,0)`, 1,0; 2/51 kiértékelés |
| Döntött asztal, `tan t = 0,5`, 0° | `(−0,5; 0)` | `(−0,5; 0,0)`, 1,0; 19/51 |
| Döntött asztal, 90° | `(0; −0,5)` | `(0,0; −0,5)`, 1,0; 26/51 |
| Vágás (2,2 mm) | normája 2, 1. index | `(−2,0; 0,0)`, 1. index; 2/51 |
| Nincs átfedés | `(0,0)`, 0, 51-es döntetlen | `(0,0)`, 0; 51 döntetlen |
| Inset + (1,0) eltolás | korlát `0,2 − 1 = −0,8` | mért −0,8000 |

### Független orákulum

Eredmény: [oracle.json](../../headless_results/task_math_11/oracle.json), **ALL_OK**.
A 32 esetből 28 futtatható; a 4 hibás topológiájú „snakes” eset az igazítás előtt
megáll.

- Mind a 28 egyezik a régi algoritmussal (digest és metaadat).
- Kiértékelések: ahol egy jelölt eléri az 1,0-t, 2–26 kiértékelés az 51-ből, egyébként
  51/51.
- A rácsút a gyűrűpárban fut (1201×1201), máshol kimerítő út.
- Inset módban a nem nulla eltolású 6 esetben a mért inset (aláírt távolság a réteg-1
  anyaghatártól) legalább a korlát:

| Eset | \|s\| | Korlát `d − |s|` | Mért |
|---|---:|---:|---:|
| Elmozdulás (1, 0) | 1,0 | −0,8 | −0,8000 |
| Vágás (2,2, 0) | 2,0 | −1,8 | −1,8000 |
| Döntött asztal, 0° és 90° | 0,5 | −0,3 | −0,3000 |
| Gyűrűpár | 1,0 | −0,8 | −0,8000 |
| demo_torus, döntött 12°/40° | 2,0 | −1,8 | −1,7990 |

### Bitazonosság a bázissal

Eredmény: [compare.json](../../headless_results/task_math_11/compare.json),
**ALL_EQUAL**.

- Lefedett esetek: 8 fixture és 4 valós STL (box, torus, definy, definy snakes), sík és
  döntött (12°/40°) asztallal, mindkét perimeter-módban: összesen **32/32**.
- A `generate_planar_segments` teljes kimenete bitre és típusra azonos, beleértve a
  travel-t, a sűrítést és a normálokat.
- A metaadat inset módban az audit-kulcs nélkül azonos. Az audit kulcs inset módban
  mindig megvan, alapértelmezett módban soha.
- A hibás topológiájú eset diagnosztikája azonos.

### Időmérés

Forrás: [timing.json](../../headless_results/task_math_11/timing.json).

- 3 felváltott kör, minden futás külön alfolyamatban, mintánként 3 hívás minimuma.
- A gép közös volt: a terhelés 4,6-ról 15,8-ra nőtt mérés közben.
- Az arányok körönként stabilak, mégsem teljesítmény-benchmarkok.

| Eset | Bázis | Új | Arány | `PathPoint`-másolat | Csúcsmemória |
|---|---:|---:|---:|---|---|
| Henger, 2000 szakasz (1. jelöltnél megáll) | 4,92 s | 0,43 s | 0,088 | 216 094 → 8 042 | 31,7 → 30,7 MB |
| Gyűrűpár, 2000 szakasz (rács, mind az 51) | 4,97 s | 1,06 s | 0,213 | 216 098 → 8 046 | 16,4 → 16,4 MB |
| demo_torus (kimerítő, mind az 51) | 0,199 s | 0,099 s | 0,499 | 7 336 → 576 | 1,2 → 1,2 MB |

## GATE-3 · Szűkített lezárás

### Tesztválasztás

- A változás egyetlen fájlra, a `slicer.py`-ra korlátozódik.
  - Érintett részek: `_project_bed_xy`, az igazítás és a szerszámtengely-alkalmazás,
    valamint egy új metaadatkulcs inset módban.
  - A `point_grid.py` és a `perimeter_offset.py` bájtra változatlan (`diff -rq` a
    bázissal: csak a `slicer.py` tér el).
- Fogyasztók:
  - a `generate_planar_segments`;
  - az M09 integrációs tesztje (`SupportGrid`-csere);
  - az M10 inset metaadata;
  - a pipeline igazítási és tengelytesztjei;
  - az M06 generátor-integráció.
- Az alapértelmezett és az inset út kimenete bitre azonos (32/32). Ezért csak az új
  tesztek és ezek a közvetlenül érintett osztályok futottak.

### Futtatott parancsok

| Parancs | Darab | Kilépési kód |
|---|---|---|
| `.venv-dev/bin/python -B tests/test_layer_alignment.py -v` | 16/16 OK | 0 |
| `.venv-dev/bin/python -B -m unittest tests.test_layer_alignment -v` (burkoló) | 1/1 OK | 0 |
| `.venv-dev/bin/python -B tests/test_point_grid.py -v SlicerIntegrationTest` | 3/3 OK | 0 |
| `.venv-dev/bin/python -B tests/test_perimeter_offset.py -v SlicerIntegrationTest` | 4/4 OK | 0 |
| `tests.test_csv_pipeline` (teljes modul, aktív `core` ellenőrizve) | 15/15 OK | 0 |
| `.venv-dev/bin/python -B tests/test_extrusion_math.py -v GeneratorIntegrationTests` | 5/5 OK | 0 |
| `scripts/task_math_11.py outputs` (bázis és aktív), `compare` | ALL_EQUAL 32/32 | 0 |
| `scripts/task_math_11.py oracle` | ALL_OK 28/28 | 0 |
| `scripts/task_math_11.py timing --rounds 3` | 18 futás | 0 |
| `git diff --check` | — | 0 |

Az új, nem követett fájlokban sorvégi szóköz nincs (`grep`).

### Kifejezetten elhalasztva, nem PASS

- A teljes motorregresszió: pipeline-, gép-, tanuló-, GUI- és render-csomagok.
- Az M01–M10 többi tesztfájlja és az M09 egyéb tesztjei.
- Az M09 teljes G3-regressziója.
- Ezek a következő integrációs mérföldkőnél esedékesek. GUI/render teszt itt nem futott.

### Környezet

- Python 3.9.6, numpy 1.26.4, `.venv-dev`, macOS (Darwin 21.6).
- Az aktív `core`: `versions/v2.0.12/source/core/slicer.py`. A bázis: a scratchpadbe
  másolt `m10base/source/core/slicer.py`. Mindkettő a `compare.json`-ban van rögzítve.

### Módosított és új fájlok

- [slicer.py](../../versions/v2.0.12/source/core/slicer.py): módosított.
- [test_layer_alignment.py](../../tests/test_layer_alignment.py): új.
- [task_math_11.py](../../scripts/task_math_11.py): a vázlat helyére.
- Ez a riport.
- [check.md](logics/check.md) és [check1.md](logics/check1.md): csak állapotok.
- [headless_results/task_math_11/](../../headless_results/task_math_11/): új
  bizonyítékok.

### SHA-256

Az első 16 hexadecimális jegy:

| Fájl | Hash |
|---|---|
| `versions/v2.0.12/source/core/slicer.py` | `0bf63b9643dc5d85` (bázis: `8126829b45100d9d`) |
| `tests/test_layer_alignment.py` | `92edebeb841793c4` |
| `scripts/task_math_11.py` | `54e3441146bfdf60` |
| `core/slicing/point_grid.py` (változatlan) | `3271a4fc8350063f` |
| `core/slicing/perimeter_offset.py` (változatlan) | `36b35b6dde8b9b1c` |
| `baseline_state.txt` | `d11c319a6f52d306` |
| `outputs_base.json` | `02612b6584f4eb15` |
| `outputs_new.json` | `7ef7fe00a7e0fead` |
| `compare.json` | `f637f04f601d683e` |
| `oracle.json` | `1a7ad4e1d0bd2e4f` |
| `timing.json` | `8f2c98e574f5e993` |

## Fennmaradó korlátok és nyitott döntések

1. **Célfüggvény.**
   - A csúcs–csúcs lefedettség háromszögelésfüggő, perimeter-módtól függő, és nincs
     javulási küszöbe (lásd G0).
   - A javítás szemantikai változás, ezért csak verziózott opt-in lehet, külön
     döntéssel és külön tesztekkel. Az alapértelmezés marad.
   - Specifikációs javaslat, nincs implementálva: `ALIGN_OBJECTIVE`, például
     `ARC_SAMPLED_SEGMENT_COVERAGE_V1`:
     - a réteg-1 középvonal egyenletes ívhossz szerinti mintavétele;
     - pont–szakasz távolság a réteg-0 középvonaltól;
     - minimális javulási küszöb (különben `(0,0)`);
     - módfüggetlen bemenet.
2. **Inset és eltolás.**
   - Nem nulla eltolásnál az M10 inset-garancia nem áll fenn. A korlát `d − |s|`, mérten
     éles.
   - A metaadat ezt jelzi, javítás nincs. A feloldás (például az eltolás korlátozása
     inset módban, vagy igazítás az inset előtt) külön döntés.
3. **Az M10 geometriai korlátai.** A konzervatív, nem egzakt erózió és az, hogy a
   minimális távolság nem hézagmentes lefedés, itt vannak rögzítve. Az M10 riport és
   bizonyítékai változatlanok.
4. **Gyorsulás.**
   - A közös gépen mért arányok jelzésértékűek.
   - A maradék költség az M09 lekérdezésen belüli páronkénti munka (a gyűrűpárban
     51 rácslekérdezés), valamint a soronkénti `norm` és a győztes háromszög numpy-ja.
5. **Az M18 (görbült rétegek)** ebből a csomópontból öröklődik; a célfüggvény-korlát ott
   is számít.

## Gráfállapot

- `M11` szűkített `VERIFIED`, nem `VERSIONED`.
- `M10` szűkített `VERIFIED` (változatlan).
- `M09` `PARTIAL` (elhalasztott G3; változatlan).
- `M08` helyesség `VERIFIED`, teljesítmény `PARTIAL`.
- `M07` EVOLVE/VIS integráció `PARTIAL`.
- `NOT_QUALIFIED` változatlan.
- Következő: `M12`, csak külön utasításra.
