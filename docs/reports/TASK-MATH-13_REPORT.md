# TASK-MATH-13 · Adaptív pályafelbontás

**Állapot:**

- A kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29).
- Az aktív bekötés `PLANNED`: a termelési pálya kizárólag töröttvonal, valódi
  görbeforrás nincs.
- Nincs commit és tag, nem `VERSIONED`. A fizikai `NOT_QUALIFIED` változatlan.

**Eredmény röviden:**

- **Új önálló modul:**
  [path_subdivision.py](../../versions/v2.0.12/source/core/slicing/path_subdivision.py)
  (`CERTIFIED_CHORD_SUBDIVISION_V1`).
  - Egy görbedarab akkor váltható húrra, ha `M·h²/8 + δ ≤ tűrés`. Itt
    `M ≥ sup‖p″‖`, `h` a paraméterhossz, `δ` a kibocsátott csúcsok kerekítési hibája.
  - Az elfogadás egzakt racionális összehasonlítás (`Fraction`, négyzetekkel), a
    döntésben nincs kerekítés.
  - Támogatott korlátforrások:
    - egyenes szakasz (`EXACT_LINE`);
    - polinomiális Bézier n ≤ 7-ig (`BEZIER_HODOGRAPH`);
    - körív (`CIRCULAR_ARC`);
    - hívó által állított korlát (`CALLER_ASSERTED`).

    Az első három `CERTIFIED`, a hívói korlát csak `CONDITIONAL`. Korlát nélkül
    `UNRESOLVED`, minden más hiba is fail-closed.
- **Az élő kimenet bitre változatlan.** Egyetlen aktív modul sem importálja a kernelt.
  A `slicer.py`, a `calibration.py`, a `path.py` és az `extrusion_math.py` hash-e a
  bázisé.
- **Az élő egyenes-sűrítés bitre reprodukálva.** A kernel egyenes ága két valós hálón
  pontosan visszaadja a `_densify_segments` kimenetét: 2477 és 10755 pont, minden
  koordináta bitazonos.
  - Ez a sűrítés a saját szerződésén belül már minimális: `ceil(d/s)` a legkisebb
    egyenlő felosztás, amelynek névleges lépése ≤ `s`.
  - A pontjait egyenként fogyasztják. Ezért egyenesen nincs „fölösleges” minta, amit
    el lehetne hagyni.
- **Analitikus esetek:** minden esetben tényleges eltérés ≤ tanúsított korlát ≤ tűrés.
  - Körívnél a független szagitta-referenciával mérve.
  - Parabolánál a korlát szoros: a tényleges eltérés pontosan `M·h²/8`.
  - Szinusznál sűrű mintavétellel mérve.
- **Adverzális szinusz:**
  - Egy csak-középpontos elfogadás egyetlen húrt fogadna el 0,5 mm valódi eltéréssel.
  - A tanúsított szabály 50 húrt ad, a mért eltérés 9,87e-4 mm, a tűrés 1e-3 mm.
  - Hamis hívói korláttal (`M = 0`) az eredmény `CONDITIONAL`, nem `CERTIFIED`. Ezért
    marad a hívói korlát feltételes.
- **Adaptivitás őszintén:**
  - Köbös Bézier görbén a lokális korlát 22–24%-kal kevesebb húrt ad, mint a globális
    korláttal vett egyenletes felosztás (118 vs 152, 133 vs 174).
  - Állandó korlátú görbén (körív, parabola) az egyenletes felosztás optimális. A
    kernel itt pontosan a minimális darabszámot adja.
  - Ha a fogyasztó 0,25 mm-es húrkorlátot kér, gyakran az dominál. A köbös görbéken a
    kernel ekkor 15–35%-kal több húrt ad, mint az ívhosszon egyenletes 0,25 mm-es lépés.
- **Tesztek:** 12/12 új célzott teszt, burkoló 1/1, mindkettő kilépési kód 0.
  Közvetlenül érintett meglévő teszt nincs, mert az élő kód nem változott.

## GATE-0 · Audit

### Kiinduló állapot

- **HEAD:** `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e` (`math-01-08`), ág `evolve-03`.
- **Munkafa:** az M09–M12 munka commitolatlanul érintetlen. A felhasználói és kizárt
  fájlok érintetlenek: `.vscode/`, `demo/`, `TASK-MATH-*_Codex.md`, a GUI-exportok és
  a `fiveaxis-*.json` fájlok.
- **Rögzített bázis:**
  [baseline_state.txt](../../headless_results/task_math_13/baseline_state.txt). Ez
  tartalmazza a git állapotot és 26 releváns hash-t az implementáció előtt.
- **Előfeltételek** (ellenőrizve, hash-sel):
  - M12 kernel: `adaptive_integration.py` `c41bc650…`, a riport szerint.
  - M11B: `generate_planar_segments` alapértelmezése
    `alignment_policy=ALIGNMENT_GEOMETRY_PRESERVING`, `perimeter_placement=BOUNDARY_V0`.
  - `slicer.py` `22e9d3eb…`, ugyanaz, mint az M12-nél.

### Hol bont pályát az aktív kód

| Hely | Mit csinál | Fogyasztó / szerződés |
|---|---|---|
| `slicer._densify_segments` (slicer.py:211) | Egyenes szakaszok egyenlő felosztása: `steps = max(1, ceil(‖p1 − p0‖ / max_step))`, `p0 + (p1 − p0)·k/steps` | `generate_planar_segments` (slicer.py:915) és `calibration.generate_calibration_path` (calibration.py:301) |
| ugyanott | A végpontok változatlanok. A normális nlerp-pel, az `e` és az `f` lineárisan interpolálódik. A szakaszhatárok, a `segment_id`, a `kind` és a travel nem keverednek. | A `test_csv_pipeline` a `≤ PATH_FOLLOW_STEP_MM + 1e-9` lépést ellenőrzi |
| `path_point_evaluator.evaluate_calibration_path` | Minden sűrített pont külön póz/ütközés-ellenőrzés | A pontszám csökkentése ritkítaná az ütközés-mintavételt |
| `calibration_sweep`, GUI pályakövető | Pontonkénti feldolgozás és animáció | Ugyanaz |
| `toolpath_follower._check_motion` | `linspace` köztes minták két waypoint között | Gépmozgás-ellenőrzés (`M16` terület), nem módosítandó |
| `motion_bound` (`GEOM_BOUND_V2`), `motion_5d_bound` | Bizonyított intervallum-aritmetikai korlát gépmozgásra, csuklótérben | Biztonsági bizonyítás, nem pályafelbontás. Nem érintett. |
| `path_post` (`EXACT_COLLINEAR_MERGE_V1`) | Egzakt kollineáris összevonás a POST-IR-en | Sarokmegőrző egyszerűsítés, nem görbeközelítés. Nem érintett. |

**Görbereprezentáció:**

- Az aktív forrásban nincs ilyen. Nincs ív, Bézier, spline vagy G2/G3. A `PathPoint`
  és a `PathSegment` csak pontsorozat. A pályafajták: perimeter, infill, travel.
- A három eset különválasztva:
  - **Kollineáris újramintavétel:** ez a `_densify_segments`. Minden új pont az
    egyenesen van, a geometriai eltérés csak kerekítés.
  - **Sarokeltávolítás:** sehol nem történik. A `path_post` csak egzakt kollineáris
    pontot von össze.
  - **Görbeközelítés:** nincs görbe, amit közelíteni kellene.

**A sűrítés minimalitása:**

- Az `n = ceil(d/s)` a legkisebb egész, amelyre `d/n ≤ s`. Tehát a saját szerződésén
  belül nem ad fölösleges mintát.
- A ritkítás csak a lépésszerződés lazításával lenne lehetséges. Ez az ütközés- és
  pózellenőrzés mintasűrűségét csökkentené. Ezért az élő sűrítés nem változik.

**Az M12 szerepe:** az `ADAPTIVE_SIMPSON_V1` becsült integrál, nem eltéréskorlát. Az
M13 elfogadási döntésében nem szerepel. Csak diagnosztikaként használtam: egy görbe
hosszát becsli.

## GATE-1 · Kernel

### Szerződés és bizonyítás

Legyen egy `[u, v]` darab húrja `ℓ(t) = p(u) + (t − u)/(v − u)·(p(v) − p(u))`.
Ha `p ∈ C²[u, v]` és `M_uv ≥ sup_[u,v] ‖p″(t)‖`, akkor

```text
‖p(t) − ℓ(t)‖ ≤ M_uv · (v − u)² / 8
```

**Bizonyítás:** az `e = p − ℓ` függvény `u`-ban és `v`-ben nulla. Bármely `w`
egységvektorra a skalár `w·e`-re kétszer alkalmazva Rolle tételét
`w·e(t) = −½ w·p″(ξ)(t − u)(v − t)` adódik. Ebből `|w·e(t)| ≤ M(v − u)²/8`. Végül
`w = e(t)/‖e(t)‖` választással kész.

**Kerekítés:**

- A kibocsátott float csúcsok `q` hibája `δ`.
- A float húr `ℓ̃` és az egzakt húr `ℓ` különbsége a két csúcshiba konvex
  kombinációja, így legfeljebb `max(δ_u, δ_v)`.

**Elfogadási feltétel:** `M_uv·h²/8 + max(δ_u, δ_v) ≤ position_tol_mm`.

- Racionálisan, négyzetekkel ellenőrizve:
  `M²·h⁴ ≤ 64·(tol − δ)²`, ahol `tol − δ > 0`.
- Ez paraméter szerinti, kétirányú (Hausdorff) korlát. A görbe minden pontja a
  tűrésen belül van a töröttvonaltól, és fordítva.

| Forrás | `M` | `δ` (csúcshiba) | Státusz |
|---|---|---|---|
| `EXACT_LINE` | 0 | Koordinátánként `8·2⁻⁵³·max(\|p0ᵢ\|, \|p1ᵢ\|) + 4·2⁻¹⁰⁷⁴` (4 IEEE-művelet, legrosszabb eset). Végpontok változatlanok. | `CERTIFIED` |
| `BEZIER_HODOGRAPH` (n ≤ 7, t ∈ [0, 1]) | A `p″` Bézier kontrollpontjai `n(n−1)Δ²Pᵢ`, egzakt de Casteljau-val `[u, v]`-re szűkítve. A konvex burok miatt `M² = maxᵢ‖Rᵢ‖²`. | Egzakt kiértékelés, egy kerekítés: `Σᵢ ulp(qᵢ)/2` | `CERTIFIED` |
| `CIRCULAR_ARC` | `R²(max(‖a‖², ‖b‖²) + \|a·b\|)`. Bármely `a`, `b` tengelyre igaz, ortonormáltra `M = R`. | `Σᵢ 16·2⁻⁵²·(\|cᵢ\| + R(\|aᵢ\| + \|bᵢ\|))`. **Feltevés:** a libm `cos`/`sin` abszolút hibája ≤ 2⁻⁵². | `CERTIFIED` (feltevés listázva) |
| `CALLER_ASSERTED` | A hívó állítja | A hívó állítja | `CONDITIONAL`. `M = None` esetén `UNRESOLVED`. |

### Felbontás, töréspontok, korlátok

**Felbontás:**

- Determinisztikus: mélységi bejárás, balról jobbra.
- Egy elutasított darab a (lokális) korlát szerinti legkisebb egyenlő darabszámra
  oszlik. Minden gyereket egzaktul újra ellenőriz.
- Ha egy legalább harmadfokú Bézier lokális darabszáma 8 fölött van, a kernel felez,
  így a lokális korlát a görbület helyéhez igazodik.
- Húrkorlát esetén az egyenlő felosztást addig ismétli növekvő darabszámmal, amíg
  minden kibocsátott húr belefér. Erre azért van szükség, mert a szülő húrja
  alulbecsüli az ívet.

**Egyenes szakasz:**

- Pontosan a densify szabálya, numpy-val, azonos műveleti sorrendben.
- Belső pontot csak húrkorlát esetén ad. A szerződés névleges: az egyenesen a
  gyerekhúrt nem méri újra.

**Kötelező töréspontok:**

- a lánc két vége;
- minden spanhatár (sarok);
- a görbespan explicit belső töréspontjai.

Egyenes spanra töréspont nem adható, helyette kollineáris `LineSpan`-okra kell
bontani. A láncban az illesztésnek bitazonosnak kell lennie, különben
`SPAN_DISCONTINUITY`. Az ugrás topológiai törés (külön pálya vagy travel), a kernel
nem hidalja át.

**Tulajdonlás:**

- `chord_span[i]` és `chord_params[i]` megadja, melyik span melyik paraméterintervalluma
  az i-edik húr.
- `breakpoint_indices` a kötelező csúcsok indexe.

**Különálló korlátok:**

- **`position_tol_mm` (mm):** eltérés.
- **`max_chord_mm` (mm):** mintasűrűség. Görbén a kibocsátott float húrt méri.
- **Orientációs tűrés:** nem támogatott. Bármely érték
  `ORIENTATION_TOLERANCE_UNSUPPORTED`, mert ez az `M15` feladata. Ütközési logika
  nincs benne (`M16`).

**Költségkeret és hibák:**

- `max_points` (alapértelmezés 100 000) és `max_depth` (alapértelmezés 60, legfeljebb
  1100).
- Hibakódok:
  - bemenet: `INVALID_POINT`, `INVALID_PARAMETER`, `INVALID_SPAN`, `INVALID_TOLERANCE`,
    `INVALID_CHORD_LIMIT`, `INVALID_BUDGET`, `INVALID_BREAKPOINT`, `SPAN_DISCONTINUITY`;
  - korlát és tűrés: `NO_CERTIFIED_BOUND`, `ORIENTATION_TOLERANCE_UNSUPPORTED`,
    `TOLERANCE_BELOW_ROUNDING`;
  - minta: `NONFINITE_SAMPLE`;
  - költségkeret: `POINT_BUDGET_EXHAUSTED`, `DEPTH_LIMIT_REACHED`,
    `SUBDIVISION_STAGNATION`.
- Hiba esetén nincs részleges pontlista. A `SubdivisionError.status` mindig
  `UNRESOLVED`.

**Extrudálás:**

- A `chord_filament(result, filament_mm, e_start, extruding)` a kibocsátott húrokon
  halmozza az M06 `ΔE = A·L / A_filament` értéket. A gép a húrokon halad, ezért ez a
  lerakott anyag.
- Egyenes, állandó keresztmetszetű pályán ez az egzakt `A·L` (ellenőrizve: ≤ 64 ulp).
- Travelnél `ΔE = 0` pontosan.
- Az M12 hosszbecslés csak diagnosztika, nem korlát.

### Változatlan

- `slicer.py` (`22e9d3eb…`), `calibration.py` (`dd5ed3d7…`), `path.py` (`370c4355…`),
  `extrusion_math.py` (`8b6d2ce4…`), `adaptive_integration.py` (`c41bc650…`).
- Rétegelhelyezés, perimeter-eltolás, mindkét igazítási policy, támasz-diagnosztika,
  szerszámorientáció, gépprofil, ütközés, `GEOM_BOUND_V2`.
- Nincs új függőség. Csak `fractions`, `math` és a már meglévő `numpy`.

## GATE-2 · Célzott bizonyíték

Forrás: [evidence.json](../../headless_results/task_math_13/evidence.json)
(`scripts/task_math_13.py evidence`). Időmérés nincs, mert az élő sűrítés nem
változott.

### Élő sűrítés: pontszám és bitazonos reprodukció

A kernel a `path_step_mm = 1e9`-cel generált (sűrítetlen) töröttvonalakat bontja
újra 0,25 mm-es húrkorláttal. Ezt veti össze az élő `path_step_mm = 0,25` kimenettel.

| Eset | Szegmens (travel) | Csúcs sűrítés előtt | Élő pont | Kernel pont | Bitazonos | max húr / lépés |
|---|---:|---:|---:|---:|---|---:|
| Doboz 10×10×2, réteg 1,0 | 59 (29) | 132 | 2477 | 2477 | igen | 1,0 |
| Henger r = 10, h = 2, 64 szelet, réteg 0,5 | 153 (76) | 814 | 10755 | 10755 | igen | 0,99996 |

Egyik esetben sincs a lépésnél hosszabb mért húr. A szintetikus töröttvonalon a teszt
négy lépésközzel (0,25 / 0,3 / 1,0 / 100) és két pályafajtával is bitazonosságot mér.

### Egyenes

Szakasz `(0.1, 0.2, 0.3) → (123.456, −78.9, 4.25)`, húrkorlát 0,37:

- 397 húr, `CERTIFIED`.
- A tanúsított korlát 1,8e-13 mm (csak kerekítés).
- A csúcsok egyenestől mért egzakt (racionális) távolsága a korláton belül van.

### Körív R = 10 mm, 90° — független referencia: szagitta R(1 − cos(h/2))

| Tűrés (mm) | Húrkorlát | Húr | Minimális egyenletes | Kiért. | Korlát (mm) | Max. szagitta (mm) | Mért param. eltérés (mm) | 0,25 mm lépéssel |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1e-2 | – | 18 | 18 | 19 | 9,5193e-3 | 9,5178e-3 | 9,5178e-3 | 63 |
| 1e-3 | – | 56 | 56 | 57 | 9,8350e-4 | 9,8348e-4 | 9,8348e-4 | 63 |
| 1e-4 | – | 176 | 176 | 177 | 9,9569e-5 | 9,9569e-5 | 9,9569e-5 | 63 |
| 1e-2 | 0,25 | 63 | 18 | 120 | 7,7709e-4 | 7,7708e-4 | 7,7708e-4 | 63 |

- Tűrésvezérelt esetben pontosan a korlát szerinti minimum adódik.
- Húrkorláttal a 0,25 mm-es egyenletes lépés darabszáma adódik. 56 kiértékelés
  eldobott próbálkozás: az első becslés a húrból indul, az alulbecsüli az ívet.

### Parabola y = x²/2 (kvadratikus Bézier, p″ = (0, 16)) — szoros korlát

| Tűrés (mm) | Húr | Minimális egyenletes | Korlát (mm) | Egzakt max. param. eltérés (mm) |
|---|---:|---:|---:|---:|
| 1e-2 | 15 | 15 | 8,888888888889e-3 | 8,888888888889e-3 |
| 1e-3 | 45 | 45 | 9,876543209881e-4 | 9,876543209877e-4 |
| 1e-5 | 448 | 448 | 9,964923469832e-6 | 9,964923469493e-6 |

- A tényleges eltérés racionálisan számolva pontosan `M·h²/8`: a korlát éles.
- A csúcsok az analitikus `y = x²/2` görbén vannak.

### Köbös Bézier: adaptív és egyenletes összevetés

| Görbe | Tűrés | Adaptív húr | Globális `M` egyenletes | Mélység | Mért max. eltérés (mm) | 0,25 mm ívhossz-lépés | Adaptív + 0,25 húrkorlát |
|---|---|---:|---:|---:|---:|---:|---:|
| S-görbe | 1e-2 | 40 | 48 | 4 | 9,69e-3 | 96 | 110 |
| S-görbe | 1e-3 | 118 | 152 | 6 | 9,46e-4 | 96 | 130 |
| Enyhe végkanyar | 1e-2 | 43 | 55 | 4 | 9,63e-3 | 164 | 196 |
| Enyhe végkanyar | 1e-3 | 133 | 174 | 6 | 9,85e-4 | 164 | 203 |

- A mért eltérés egzakt racionális mintavétel, húronként 15 belső ponttal.
- **Értékelés:**
  - A lokális hodográf-korlát 17–24%-kal kevesebb húrt ad, mint a globális.
  - Fejlesztés közben a tiszta felezés egy esetben (globális 87) 128 húrt adott. Az
    ezt követő levélszintű egyenletes vágás javított rajta.
  - 1e-2 tűrésnél a tűrésvezérelt felbontás 2,4–3,8× kevesebb húrt ad, mint a
    0,25 mm-es egyenletes lépés. 1e-3-nál az S-görbén már több (118 vs 96).
  - A 0,25 mm-es húrkorlát mellett a kernel 15–35%-kal több húrt ad, mint az
    ívhosszon egyenletes lépés. A 35% az 1e-3-as S-görbéé, ahol a tűrés maga is
    118 húrt kér. A Bézier-paraméter nem ívhossz, ez nyitott optimalizálási
    lehetőség.

### Adverzális görbe: (t, 0,5·sin 2πt), t ∈ [0, 1], tűrés 1e-3 mm

| Módszer | Húr | Eredmény | Tényleges max. eltérés |
|---|---:|---|---:|
| Csak-középpont elfogadás | 1 | elfogad: a középpont eltérése 1,2e-16 mm | **0,5 mm** |
| Tanúsított, `M = 4π²a·(1 + 1e-12)` (analitikus: \|p″\| = 4π²a\|sin 2πt\|) | 50 | `CONDITIONAL` (hívói korlát) | 9,866e-4 mm (korlát 9,870e-4) |
| Korlát nélkül | – | `UNRESOLVED` · `NO_CERTIFIED_BOUND` | – |
| Hamis hívói állítás, `M = 0` | 1 | `CONDITIONAL` | 0,5 mm |

**Miért nem elég a középpont-próba:**

- A görbe középpontja a húron van.
- Az eltérés máshol jelentkezik: `t = 0,25`-nél 0,5 mm.

**Mit mutat a hamis állítás:** a hívói korlát ezért nem lehet `CERTIFIED`. A kernel
nem tudja ellenőrizni.

**Az M12 hosszbecslés nem korlát:**

- A becslés (`CONVERGED`, 1037 kiértékelés) 2,304893 mm.
- A tanúsított töröttvonal hossza 2,303709 mm, 0,05%-kal rövidebb.
- A kvadratúra konvergenciája a hosszról szól. Eltérésről nem mond semmit.

### Hibakezelés (fail-closed)

| Eset | Kód |
|---|---|
| Körív, tűrés 1e-6, `max_points = 50` | `POINT_BUDGET_EXHAUSTED` |
| Körív, `max_depth = 0` | `DEPTH_LIMIT_REACHED` |
| Köbös görbe, tűrés 1e-4, `max_depth = 2` | `DEPTH_LIMIT_REACHED` |
| Egyenes 1e6 mm-nél, tűrés 1e-12 | `TOLERANCE_BELOW_ROUNDING` |
| Körív, tűrés 1e-16 | `TOLERANCE_BELOW_ROUNDING` |
| 1 ulp széles intervallum, `M = 1,5e30` | `SUBDIVISION_STAGNATION` |
| Nem véges minta / rossz alakú minta | `NONFINITE_SAMPLE` |
| Orientációs tűrés megadva | `ORIENTATION_TOLERANCE_UNSUPPORTED` |
| Nem illeszkedő lánc (1e-12 mm rés) | `SPAN_DISCONTINUITY` |
| NaN tűrés / végtelen pont / 8. fokú Bézier | `INVALID_TOLERANCE` / `INVALID_POINT` / `INVALID_SPAN` |

**Degenerált esetek:**

- A nulla hosszú egyenes egy húr, hossza 0.
- Az egyetlen pontra zsugorodott Bézier egy húr.
- Az üres lánc `INVALID_SPAN`.

### Sarok, töréspont, determinizmus, aktív hívók

**Éles sarok (~177°):**

- A sarokcsúcs bitre megmarad.
- Húrok és spanjaik: 10 a 0-s spané, 11 az 1-esé. Töréspontindexek `(0, 10, 21)`.
- Nincs simítás.

**Lánc (egyenes → félkör → egyenes), 2 explicit belső törésponttal:** 6 kötelező
index. Az illesztési csúcsok bitazonosak a span végeivel.

**Determinizmus:** két futás JSON-ja azonos, sha256 `416df313…7fa86`.

**Aktív hívók:** egyetlen aktív modul sem hivatkozik a `path_subdivision`-ra, az
integráció `PLANNED`.

## GATE-3 · Szűkített lezárás

### Tesztválasztás

- Új: [test_path_subdivision.py](../../tests/test_path_subdivision.py), 12 teszt.
  - `StraightTest` (3): densify-bitazonosság, egzakt egyenes, éles sarok és
    tulajdonlás.
  - `CurveTest` (5): körív és szagitta, parabola szoros korlátja, köbös adaptív,
    adverzális szinusz, lánc és töréspontok.
  - `ContractTest` (4): fail-closed, érvénytelen és degenerált bemenet, extrudálás és
    travel, determinizmus.
- Burkoló: `ActivePathSubdivisionTests`, 1 teszt. Friss interpreterben ugyanazt a 12
  tesztet futtatja az aktív forráson. Nem számolom külön a 12-höz.
- Meglévő tesztek: **nincs közvetlenül érintett.** Az élő kód hash-e változatlan, a
  kernelnek nincs hívója. A `_densify_segments`-et az új teszt csak olvasva hívja, ezért
  nem futtattam meglévő tesztet.

### Futtatott parancsok (a repó gyökeréből)

| Parancs | Eredmény | Kilépési kód |
|---|---|---|
| `.venv-dev/bin/python -B tests/test_path_subdivision.py -v` | 12 teszt, OK (1,77 s) | 0 |
| `.venv-dev/bin/python -B -m unittest tests.test_path_subdivision -v` | 1 burkoló teszt, OK (2,65 s) | 0 |
| `.venv-dev/bin/python -B scripts/task_math_13.py evidence` | `evidence.json` megírva | 0 |
| `git diff --check` | tiszta. Az új fájlokban sorvégi szóköz-keresés: nincs találat. | 0 |

Fejlesztés közben a közvetlen tesztfájl két korábbi kernelváltozat után is lefutott,
mindkétszer 12/12 OK. Az első a levélszintű egyenletes vágás bevezetése előtt, a
második a húrkorlát-újraosztás előtt. A fenti táblázat a végleges kód egyetlen
futása, ismétlés nélkül.

### Kifejezetten elhalasztva, nem PASS

- teljes motor-, pipeline-, gép-, tanuló-, GUI- és render-tesztkészlet;
- az M01–M12 többi tesztfájlja;
- az `M09` teljes G3-regressziója (továbbra is `PARTIAL`);
- teljesítménymérés (nincs változás az élő sűrítésben).

### Környezet és hash-ek (sha256)

Python 3.9.6, numpy 1.26.4, macOS (Darwin 21.6.0).

| Fájl | sha256 |
|---|---|
| `core/slicing/path_subdivision.py` (új) | `28ec5d3fbff140014b4aabc1ca34dd7f0f3a5d4b36db6377d6a7c60116be949e` |
| `tests/test_path_subdivision.py` (új) | `89745a7bd4766d9b6e75311c8db6d8082fb4f36da94e9fac0c3fe566ee8458db` |
| `scripts/task_math_13.py` (váz lecserélve, a váz: `e956d260…`) | `a8df52ddce58c39002b6ec65759040f54cdb3ca80f7396ff16c48c48f080364d` |
| `headless_results/task_math_13/evidence.json` | `3985c9f5096e7863eb4bdf9474a4f75270ae7bb1eb8a5bee6900c4b1c2d88884` |
| `headless_results/task_math_13/baseline_state.txt` | `2b216ac0eed16d93b848656e2371894e0278ff45b6983b3aaa2737f3e6c46e68` |
| `core/slicer.py` (változatlan) | `22e9d3ebceb620b0657f07bf8c7a936ff950305e424be5c016aacfbdae008751` |
| `core/machine/calibration.py` (változatlan) | `dd5ed3d7955b74d4db07f8aa30c4602d944818ab2203bef6ca53b98bd3cff665` |
| `core/path.py` (változatlan) | `370c43552bd880c3b6c6fa47e0f519edb60d7d2ecb6fc4cbbf88dab61e5cb175` |
| `core/slicing/extrusion_math.py` (változatlan) | `8b6d2ce4f8117d3fc78d702e7a55ed2ea2ee1ee9805843132563aecbed01d299` |
| `core/slicing/adaptive_integration.py` (változatlan) | `c41bc6504cbb22eee4d3c98482ae75a970e7930b62053082abe15c8cd88ae25c` |

## Fennmaradó korlátok

1. **Nincs valódi görbeforrás.** A kernel önálló, bekötése `PLANNED`. Görbe csak egy
   jövőbeli forrásból jöhet (`M18`/`M19` görbült rétegek), explicit, verziózott
   módban. Az egyenes ág bitazonosan megtartja az élő szerződést.
2. **A körív `CERTIFIED` állapota platformfeltevésen áll:** a libm `cos`/`sin`
   abszolút hibája ≤ 2⁻⁵². Az IEEE 754 ezt nem írja elő. A kernel 16-szoros ráhagyást
   használ, és a feltevést az eredményben listázza.
3. **A hívói korlát (`CALLER_ASSERTED`) sosem tanúsított.** Hamis `M` esetén a
   kimenet hibás lehet. Ezt a teszt mutatja, a státusz ezért `CONDITIONAL`.
4. **A korlát paraméter szerinti.** Hausdorff-értelemben felső korlát, de nem éles
   (a parabolánál éles). Az egyenes ág lépésszerződése névleges. A mért húr a float
   kerekítés miatt elvben néhány ulp-vel átlépheti a lépést, ahogy az élő densify-nál
   is. A két valós esetben nem lépte át.
5. **Húrkorlát mellett a Bézier-felbontás nem ívhossz-optimális:** 15–35% többlet a
   0,25 mm-es ívhossz-lépéshez képest. Az ív esetén a húrból induló első becslés
   eldobott kiértékeléseket okoz (56 a 120-ból).
6. **A pozíciótűrés a görbe és a töröttvonal közötti eltérés.** A szerszámorientáció
   interpolációja (`M15`), az ütközés (`M16`), a gépmozgás és a gyorsulás nincs benne.
7. **A `chord_filament` idealizált anyagmodell** (M06), `IDEALISED_NOT_QUALIFIED`.
   A töröttvonal rövidebb a görbénél (szinusznál 0,05%), a lerakott anyag a húrok
   szerinti.

## Gráfállapot

- `M13` kernel szűkített `VERIFIED`, élő integráció `PLANNED`, nem `VERSIONED`.
  Frissítve: [check.md](logics/check.md), [check1.md](logics/check1.md).
- `M12` hibabecslése továbbra is heurisztika, nem korlát. Az M13 nem használja
  elfogadásra.
- `M09` `PARTIAL` marad: a teljes regresszió elhalasztva. Ez az `M16` előfeltétele.
- `M10` opt-in perimeter-korlátai változatlanok.
- `M11B` geometria-megőrző alapértelmezése változatlan.
- Fizikai állapot `NOT_QUALIFIED`.
- Nincs G-kód, gépmozgás, GUI-munka, commit, tag, merge vagy push. Az `M14` nem
  indult el.
