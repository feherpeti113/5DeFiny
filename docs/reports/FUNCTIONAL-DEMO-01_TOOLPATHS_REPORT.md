# FUNCTIONAL-DEMO-01 – kiegészítés: teljes síkbeli szerszámpályák (M06 + M10)

**Állapot:** lefutott (2026-12-05, 17:51–18:26 UTC). Minden futás izolált környezetben ment; a repóban a futás előtti és utáni állapot azonos. Nem módosult forrás, teszt, gépkonfiguráció vagy korábbi bizonyíték. Nem volt regresszió, G-code vagy commit.
**Minősítés:** modellszintű eredmény. Az extrudálási modell `IDEALISED_NOT_QUALIFIED`. A fizikai minősítés `NOT_QUALIFIED`, gyártásra `NOT_READY`. Nyomtatási idő és tömeg: NEM ELÉRHETŐ.

- **Előzmény:** [FUNCTIONAL-DEMO-01_REPORT.md](FUNCTIONAL-DEMO-01_REPORT.md), 6. szakasz. Az a futás rétegvastagsága 0,25 / 1,0 / 0,5 mm volt, és a két opciót külön próbálta.
- **Futáskönyvtár:** `headless_results/functional_demo_01/run_20261205T1751Z_toolpaths/`, a továbbiakban `RUN/`.
- **Gépi összesítők:**
  - `RUN/summary.json`;
  - `RUN/models.csv` (291 sor);
  - `RUN/runs.csv` (7 futás);
  - `RUN/checksums.sha256` (84 fájl).

## 0. Röviden

Beállítás: `core.slicer.generate_planar_segments`, h = 0,2 mm, w = 0,4 mm, kitöltés 20 %, M06 `ROUNDED_RECTANGULAR_V1` és M10 `HALF_WIDTH_INSET_V1` együtt. Mindhárom modellre `OK`.

| | Kocka 20×20×5 | Tórusz 104×104×24 | Gömb Ø100 |
|---|---|---|---|
| Réteg | 25 | 120 | 500 |
| Pont / szegmens | 53 257 / 621 | 3 983 750 / 20 055 | 10 710 420 / 38 911 |
| Perem / kitöltés / üresjárat [m] | 1,960 / 5,377 / 5,708 | 60,222 / 262,949 / 663,416 | 121,752 / 1 249,624 / 1 287,637 |
| Üresjárat / extrudálás | 0,78 | **2,05** | 0,94 |
| Filament [mm] | 217,84 | 9 595,36 | 40 717,93 |
| Lerakott térfogat [mm³] (a modell %-ában) | 523,96 (26,2 %) | 23 079,54 (20,6 %) | 97 938,10 (19,0 %) |
| Generálás, falióra / CPU [s] | 2,0 / 1,7 | 133,1 / 115,4 | 462,8 / 348,3 |
| Helyzetbeli rés, nyitott perem, E-ugrás extrudáló szegmensek között | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Réteg kitöltés nélkül | – | – | 499. (csúcsréteg, Ø ≈ 1,6 mm) |

**Szakadás a pozícióban és a halmozott E-ben nincs.** Amit találtunk, mind az API ábrázolásából vagy a sorrendezésből adódik (7. szakasz):

- az `e` oszlop minden üresjáratnál 0-ra esik;
- a rétegváltás egyetlen ferde (XY és Z együtt) üresjárat;
- a z érték a réteg középsíkja;
- az 1. réteg minden pontja 5°-os szerszámtengelyt kap;
- a kitöltés egyirányú, és darabonként külön üresjárattal indul; a tóruszon ez az út kétszerese az extrudálásnak.

## 1. Kiindulás, forrásazonosság, izoláció

| Ellenőrzés | Eredmény |
|---|---|
| HEAD / ág / `math-01-20` tag | `46831e66…` / `evolve-03` / `06afc3ab…` → `4d0f1f4c…`, változatlan |
| Index | üres |
| Python | `.venv-dev` 3.9.6, `-I -B`; a v2.0.12 alatt a futás után sincs `__pycache__` |
| Betöltött első féltől származó forrás | 14 modul, mind `versions/v2.0.12/source/core/…`; mind bájtra egyezik a HEAD blobbal; `core.ui` modul nem töltődött be |
| Gépprofil | `config-v1.2`, sha256 `2247aacd…` (a szeletelő nem használja) |
| Tanuló adatbázis | a stat egyezik a CHECKPOINT-04 1. lépésével, előtte és utána is |
| Előtte = utána (`RUN/preflight/state_{pre,post}.json`) | 11/11 összevetés egyezik: refek, index, a módosított követett fájlok hash-e, minden futáson kívüli nem követett fájl hash-e (232 fájl, köztük a korábbi FUNCTIONAL-DEMO-01 futás és riport), kódmanifest, szeletelő-függőségek, tanuló DB, konfig, STL-ek, `__pycache__` |

**Eltérés a CHECKPOINT-04 óta (nem ez a futás okozta).** Négy követett fájl módosítva van a munkafában, mtime 2026-12-04 09:03–09:05 (helyi idő):

- `core/ui/headless_panel.py`
- `core/ui/main_window.py`
- `core/ui/reference_plane_preview.py`
- `core/ui/test_headless_panel.py`

Mellettük hat új, nem követett GUI-export mappa jelent meg: `headless_results/gui/config-v1.2/20261204-09*`.

Egyiket sem írta és nem töltötte be ez a futás. A hash-ük előtte és utána azonos. A kódmanifest a CHECKPOINT-04 step-2 térképtől pontosan ebben a négy fájlban tér el.

**Izoláció:**

- **Driver:** a FUNCTIONAL-DEMO-01 driverei. A `RUN/probes/run_script.py` bájtra azonos másolat. A `run.sh` másolatban egy eltérés van: az `MPLCONFIGDIR` ideiglenes mappáját előre felépített betűkészlet-gyorsítótárral (`probes/mpl_fontcache/fontlist-v330.json`) tölti fel, így a matplotlib nem indít `fc-list` alfolyamatot.
- **Védelem:** az audit-hook minden írást letilt a futás kimeneti mappáján és a rendszer ideiglenes mappáján kívül. Alfolyamat nem indult.
- **Eredmény:** mind a 7 futás izolált, letiltott írás nem volt.
- **Előzetes próba:** a demókódot előtte a kockán egy munkameneti scratch mappában (a repón kívül) próbáltuk ki. Az nem bizonyíték; a bizonyíték az alábbi izolált futás.

## 2. Beállítások

```python
generate_planar_segments(mesh, layer_height=0.2, infill=20.0, line_width=0.4,
    filament_diameter=1.75, include_travel=True,
    cross_section_model=extrusion_math.ROUNDED_RECTANGULAR_V1,     # M06
    perimeter_placement=slicer.PERIMETER_HALF_WIDTH_INSET,          # M10
    return_alignment=True)
```

**Alapértéken maradt minden más:**

- előtolás 1200 mm/min;
- `path_step_mm` 0,25 (sűrítés);
- `GEOMETRY_PRESERVING_V1` (nincs rétegeltolás);
- 5° rögzített szerszámdőlés az 1. rétegen;
- 0°/90° váltakozó kitöltés;
- egy külső perem kontúronként.

A háló a FUNCTIONAL-DEMO-01-gyel azonos módon töltődik be (`core.mesh_io.load_stl`). Az STL-ek:

- `tests/fixtures/proba_20x20x5.stl`;
- `modellsphere.stl`;
- `headless_results/task_02_07_06b_vis_01/models/demo_torus.stl`.

**Megjegyzések a beállítás értelméhez (API-tulajdonság, nem változtattunk rajta):**

- **A 0. réteg kitöltése rögzítetten 97,5 %** (`FIRST_LAYER_INFILL_PERCENT`). A 20 % az 1. rétegtől érvényes.
- **Keresztmetszet:** a ROUNDED modell h = 0,2 ≤ w = 0,4 mellett érvényes, ezért most mindhárom modellen lefutott (korábban h > w miatt REFUSED volt). A keresztmetszet A = h(w − h) + πh²/4 = 0,071416 mm²; ez 0,029691 mm filament egy mm útra.
- **Perem:** a peremközépvonal w/2 = 0,2 mm-rel befelé tolódik. A kitöltés a betolt gyűrűtől w = 0,4 mm-re marad.
- **Rétegrács:** `_planar_layers` a modell magasságára, mindhárom modellen 0,2 mm-es egyenletes rétegekkel; maradékréteg nincs.

## 3. A mentett teljes szerszámpályák

Modellenként a `RUN/toolpaths_v3/<modell>/` alatt:

| Fájl | Tartalom |
|---|---|
| `toolpath_<modell>.csv.gz` | a meglévő `core.path.export_csv` kimenete, minden visszaadott pont változatlanul; gzip, 6-os szint, mtime 0 |
| `segments_<modell>.csv` | szegmensenként egy sor: típus, `motion_type`, réteg, sziget, pontszám, kezdő- és végpont, hossz, E eleje, vége és ΔE |
| `layers_<modell>.csv` | rétegenként egy sor: z, vastagság, perem-, kitöltés- és üresjárathossz, filament, térfogat, darabszámok, az M10 inset statisztikái |
| `toolpath_<modell>.json` | beállítás, az API metaadata (`return_alignment`), hosszak, anyag, időzítés, folytonossági ellenőrzések |

A CSV oszlopai: `segment_type, layer, x_mm, y_mm, z_mm, nx, ny, nz, e_est_mm, f_mm_min, segment_id, island_id, layer_id, motion_type, extruding, extrusion_model`.

- Az XYZ, az E, a rétegazonosító és a mozgástípus tehát pontonként benne van.
- Az `e_est_mm` halmozott filamenthossz mm-ben.
- A sorok száma minden modellen pontosan pontszám + fejléc.

| Modell | Sorok (fejléc nélkül) | CSV tömörítetlen | sha256 (tömörítetlen) | .gz |
|---|---|---|---|---|
| Kocka | 53 257 | 6,3 MB | `76640883…` | 0,66 MB |
| Tórusz | 3 983 750 | 471,3 MB | `10ab7601…` | 72,6 MB |
| Gömb | 10 710 420 | 1 358,1 MB | `9bf8344a…` | 212,7 MB |

A futáskönyvtár teljes mérete 322 MB. A kocka CSV-je bájtra azonos a scratch-próbáéval, tehát a kimenet determinisztikus.

## 4. Úthosszak

A visszaadott (0,25 mm-re sűrített) pontok egymás közti 3D-távolságainak összege, mozgástípusonként.

| Modell | Perem [mm] | Kitöltés [mm] | Üresjárat, E = 0 [mm] | Extrudáló (E > 0) [mm] | Összesen [mm] | Szegmens P / I / T |
|---|---|---|---|---|---|---|
| Kocka | 1 960,0 | 5 376,8 | 5 708,0 | 7 336,8 | 13 044,8 | 25 / 286 / 310 |
| Tórusz | 60 221,7 | 262 949,1 | 663 416,2 | 323 170,8 | 986 587,1 | 240 / 9 788 / 10 027 |
| Gömb | 121 752,1 | 1 249 624,0 | 1 287 636,5 | 1 371 376,1 | 2 659 012,6 | 500 / 18 956 / 19 455 |

**Ellenőrzések:**

- **Kocka:** a rétegenkénti perem (78,4 mm) és kitöltés (188,0 mm; a 0. rétegen 864,8 mm) egyezik az előző demó M10 futásával; csak a rétegszám nőtt (20 → 25).
- **Tórusz:** a perem rétegenként állandó, 501,8 mm. Ez geometriai tény: a külső és a belső gyűrű sugarának összege állandó (2R), és a 0,2 mm-es betolás az egyiken csökkenti, a másikon növeli a sugarat.
- **Gömb:** a 0. réteg pereme 5,1 mm (Ø ≈ 1,6 mm a pólusnál), az 1. rétegé 17,8 mm.

Rétegenkénti bontás: `layers_<modell>.csv` és a `*_per_layer_length.png` grafikon.

## 5. Anyagfelhasználás

A filament a halmozott E-ből számolt ΔE összege az extrudáló szegmenseken. A térfogat = filament × 2,405282 mm² (Ø 1,75 mm).

| Modell | Perem filament / térfogat | Kitöltés filament / térfogat | Összes filament | Összes térfogat | Modelltérfogat | Arány |
|---|---|---|---|---|---|---|
| Kocka | 58,19 mm / 139,98 mm³ | 159,64 mm / 383,99 mm³ | **217,84 mm** | **523,96 mm³** | 2 000,0 mm³ | 26,2 % |
| Tórusz | 1 788,06 mm / 4 300,79 mm³ | 7 807,30 mm / 18 778,75 mm³ | **9 595,36 mm** | **23 079,54 mm³** | 112 244,2 mm³ | 20,6 % |
| Gömb | 3 614,98 mm / 8 695,04 mm³ | 37 102,95 mm / 89 243,06 mm³ | **40 717,93 mm** | **97 938,10 mm³** | 515 242,3 mm³ | 19,0 % |

- **Az E belső konzisztenciája:**
  - Az összes filament egyenlő a végső halmozott E-vel.
  - A térfogat független úton is kijön: Σ A(h_réteg)·L ugyanazt adja (relatív eltérés 0).
  - Szegmensenként ΔE / (A·L / A_fil) − 1 legfeljebb 3,7·10⁻¹⁴ (kocka), 3,5·10⁻¹¹ (tórusz), illetve 4,1·10⁻¹⁰ (gömb). Ez lebegőpontos kerekítés a halmozott E-n.
- **A ROUNDED modell hatása (levezetett, nem futtatott):** a RECTANGULAR_V1 ugyanezen a pályán 1,12021-szer (0,08 / 0,071416) ennyi filamentet adna: 244,02 / 10 748,71 / 45 612,15 mm. A pálya geometriája nem függ a modelltől.
- **Tömeg:** NEM ELÉRHETŐ. A projektben és a profilban nincs anyagsűrűség; tömeg = ρ · térfogat.
- **Értelmezés:** idealizált keresztmetszet-modell, nem mért és nem minősített lerakás.

## 6. Számítási idő

Falióra / CPU, másodpercben, egyszeri futás ezen a gépen (4 mag, 8 GB RAM).

| Lépés | Kocka | Tórusz | Gömb |
|---|---|---|---|
| STL betöltés | 1,13 / 0,77 | 0,62 / 0,53 | 0,83 / 0,70 |
| **`generate_planar_segments`** | **2,05 / 1,72** | **133,11 / 115,45** | **462,81 / 348,27** |
| `export_csv` (ideiglenes fájlba) | 0,52 / 0,46 | 57,51 / 48,21 | 197,39 / 132,59 |
| Pontok tömbbe másolása | 0,09 / 0,08 | 9,28 / 7,96 | 48,82 / 29,28 |
| gzip + sha256 | 0,18 / 0,15 | 18,47 / 15,64 | 62,73 / 45,13 |
| Elemzés + táblák | 0,06 / 0,05 | 3,92 / 3,15 | 18,04 / 11,16 |
| Első előnézetek | 8,52 / 6,64 | 19,12 / 14,75 | 42,47 / 25,58 |
| A teljes futás (driver) | 13,35 | 242,62 | 834,19 |
| Csúcs RSS | 129 MiB | 1 729 MiB | 1 867 MiB |

- A külön futások ideje: utólagos elemzés 123,2 s, végleges előnézetek 231,9 s.
- **A mérést háttérterhelés zavarta.** Két Safari WebContent folyamat egyenként kb. 70 % CPU-t vitt. Az 1 perces load average a generálás alatt 6,0–6,3 (kocka, tórusz), illetve 12,1–12,3 (gömb) volt, a swap 3,1 → 4,0 GB-ra nőtt. A falióra ezért felső becslés; a CPU-idő a megbízhatóbb.
- A korábbi demóval csak tájékoztató az összevetés: a gömb M10 futása 1,0 mm-en (100 réteg) 68,5 s volt, most 500 réteg 462,8 s.
- **Nyomtatási idő: NEM ELÉRHETŐ.** A pálya előtolást hordoz, de nincs gyorsulási, vezérlő- vagy extrudermodell. Hossz/előtolás becslést szándékosan nem adunk.

## 7. Folytonosság és szakadások

Az ellenőrzések a visszaadott pontokon futottak (`toolpath_<modell>.json` → `discontinuities`, kiegészítve: `RUN/post/post_analysis.json`).

**Nem találtunk szakadást (mindhárom modell):**

| Ellenőrzés | Kocka | Tórusz | Gömb |
|---|---|---|---|
| D1 helyzetbeli rés egymást követő szegmensek között (> 1e-9 mm) | 0 / 620 | 0 / 20 054 | 0 / 38 910 |
| D1 extrudáló szegmens közvetlenül extrudálóra, üresjárat nélkül | 0 | 0 | 0 |
| D2 szegmensen belüli lépés > 0,25 mm / nulla hosszú lépés | 0 / 0 | 0 / 0 | 0 / 0 |
| D3 nyitott perem | 0 / 25 | 0 / 240 | 0 / 500 |
| D4 halmozott E ugrása extrudáló szegmensek között / csökkenő E | 0 / 0 | 0 / 0 | 0 / 0 |
| D6 extrudálási arány eltérése (legnagyobb relatív) | 3,7e-14 | 3,5e-11 | 4,1e-10 |
| D7 z-változás extrudáló szegmensen belül / több z egy rétegen / csökkenő Z | 0 / – / nem | 0 / – / nem | 0 / – / nem |
| D8 üres réteg / M10 eldobott gyűrű / összeomlott sziget | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| D10 előtolás | 1200 | 1200 | 1200 |

**Amit találtunk (ábrázolás, sorrend vagy API-tulajdonság; a pályát nem változtattuk meg):**

1. **Az `e` oszlop üresjáratnál 0.**
   - Az `_insert_travel_segments` az üresjárat pontjaira `e = 0.0`-t ír. A nyers oszlop ezért minden üresjáratnál 0-ra esik, utána visszaugrik a futó összegre: 310 / 10 027 / 19 455 alkalommal.
   - A halmozott E az extrudáló szegmensek között folytonos (D4).
   - Ez nem modellezett visszahúzás: aki a CSV-t G-code-szerűen olvasná, csak az extrudáló sorokon tekintheti halmozottnak.
2. **Rétegváltás.**
   - Minden rétegváltás egyetlen egyenes üresjárat, ami Z-t (+0,2 mm) és XY-t egyszerre mozgatja. Előtte nincs emelés, z-hop vagy visszahúzás.
   - Darabszám: 24 / 119 / 499. XY-hossz: átlag 22,5 / 84,5 / 65,9 mm, legfeljebb 26,9 / 102,7 / 99,0 mm.
   - A már lerakott anyaggal való ütközést nem értékelte semmi.
3. **A z a szelet középsíkja.**
   - Az első réteg z = 0,1 mm h = 0,2 mm mellett, a többi 0,3; 0,5; …
   - Ez nem a lerakott réteg teteje, és nem a fúvóka magassága. A gépi értelmezést (+h/2 vagy más eltolás) egy későbbi utófeldolgozónak kell rögzítenie.
4. **Szerszámtengely az 1. rétegen.**
   - A `_apply_triangle_tool_axes` az 1. réteg minden szegmensére tengelyt ír, és ott a pont 5°-os dőlést kap. Ez érinti a peremet, a kitöltést és a rétegen belüli üresjáratot is.
   - Darabszám (kocka / tórusz / gömb): perem 317 / 2 050 / 97, kitöltés 770 / 2 076 / 37, üresjárat 772 / 20 039 / 36 pont.
   - Az 1. rétegre és a 2. rétegre lépő üresjárat a sűrítés miatt fokozatosan, 0° és 5° között interpolál.
   - Ugrás szegmenshatáron nincs (> 1°: 0). Az 1. réteg peremén belül két szomszédos 0,25 mm-es pont között az azimut legfeljebb 0,50° / 1,50° / 2,77°-ot fordul; > 1°: 0 / 94 / 5 lépés.
   - A `toolpath_<modell>.json` D9 megjegyzésszövege („csak a külső perem dől”) pontatlan. A számok helyesek; a pontos bontás a `post/post_analysis.json`-ban van (`summary.json` → `corrections`).
5. **Sok üresjárat.**
   - Az üresjárat és az extrudálás aránya 0,78 / 2,05 / 0,94. A kitöltővonalak mind egy irányba futnak (nem kígyózó minta), és minden vonaldarab külön szegmens, saját visszatérő üresjárattal.
   - **Tórusz:** a pásztavonalakat a lyuk két darabra vágja, és a darabok pásztasorrendben jönnek, így az üresjárat folyamatosan átjár a lyukon. A 0. rétegen (97,5 %, vékony gyűrű) 24,4 m üresjárat jut 1,0 m extrudálásra.
   - Ez a meglévő síkszeletelő sorrendje. Az opt-in M17 útvonal-optimalizálást ez a feladat nem kérte, és nem is futtattuk.
6. **Kitöltés nélküli gyűrűk.**
   - A peremek `island_id`-je a kontúr sorszáma, a kitöltés a külső gyűrű sorszámát kapja. A tórusz 120 „kitöltés nélküli” gyűrűje mind lyukgyűrű, ez várt.
   - Valódi külső gyűrű kitöltés nélkül csak egy van: a gömb 499. (legfelső) rétegén, 5,1 mm hosszú, Ø ≈ 1,6 mm. A w = 0,4 mm-es ráhagyás után nem marad hely kitöltővonalnak.
7. **Az API alátámasztási diagnosztikája (0. → 1. réteg peremközépvonala, `ARC_LENGTH_SEGMENT_COVERAGE_V1`, r = 0,4 mm).**
   - Értékek: kocka 1,0, tórusz 0,0, gömb 0,0.
   - Ívelt alj esetén az 1. réteg pereme több mint 0,4 mm-re esik a 0. rétegétől. Ez centrális-távolság szerinti proxy, nem fizikai alátámasztás; a 97,5 %-os 0. rétegű kitöltést nem veszi figyelembe.
   - Az M10 betolás az 1. rétegen megmaradt (`INSET_PRESERVED`, eltolás 0).

## 8. Előnézetek

A végleges képek a `RUN/previews/<modell>/` alatt vannak. A mentett CSV-ből épültek újra, szeletelőhívás nélkül, így azt is igazolják, hogy a mentett pálya teljes. A CSV-ből újraszámolt úthossz mindhárom típusban és modellen egyezik a JSON-nal.

**Rajzolás:** csak a kollineáris sűrítőpontok maradtak el (sin(fordulás) ≤ 1e-9); a rajzolt geometria azonos. A színek validáltak (perem kék, kitöltés narancs, üresjárat zöldeskék, szaggatott a 2D nézetben); minden képen van jelmagyarázat.

| Nézet | Fájl (`RUN/previews/<modell>/…`) |
|---|---|
| 3D, minden mozgás | `<modell>_3d_all.png` |
| 3D metszet (y ≥ középsík, a vágott oldal felénk néz) | `<modell>_3d_cutaway.png` |
| Csak perem | `<modell>_3d_perimeter.png` |
| Csak kitöltés | `<modell>_3d_infill.png` |
| Csak üresjárat | `<modell>_3d_travel.png` |
| Rétegek felülnézetben (0., 1., középső, 90 %-os réteg) | `<modell>_layers_xy.png` |
| Úthossz rétegenként | `<modell>_per_layer_length.png` |

A `RUN/toolpaths_v3/<modell>/png/` alatti első változatot ezek váltják. A régiekben a metszet a közeli felet mutatta, magas modellen a jelmagyarázat rálógott a tengelyfeliratra, és egy panelcím levágódott. Megmaradtak.

![Tórusz, rétegek felülnézetben](../../headless_results/functional_demo_01/run_20261205T1751Z_toolpaths/previews/torus/torus_layers_xy.png)

![Gömb, 3D metszet](../../headless_results/functional_demo_01/run_20261205T1751Z_toolpaths/previews/sphere/sphere_3d_cutaway.png)

![Gömb, úthossz rétegenként](../../headless_results/functional_demo_01/run_20261205T1751Z_toolpaths/previews/sphere/sphere_per_layer_length.png)

![Kocka, 3D metszet](../../headless_results/functional_demo_01/run_20261205T1751Z_toolpaths/previews/cube/cube_3d_cutaway.png)

## 9. Nem elérhető, korlátok

- **Nyomtatási idő:** NEM ELÉRHETŐ (6. szakasz).
- **Tömeg:** NEM ELÉRHETŐ, mert nincs sűrűség (5. szakasz).
- **Fizikai minősítés, ütközés, alátámasztás:** nem értékelt.
  - A kerekített keresztmetszet idealizált modell.
  - Az üresjárat és a nyomtatott anyag ütközését semmi nem vizsgálta.
  - Fizikai alátámasztás nincs (7.7). A gömb 0. rétegű felfekvése a pólusnál csak egy Ø ≈ 1,6 mm-es gyűrű.
- **Ötengelyes vonatkozás:** csak a síkszeletelő pályája készült. Gépi kinematikát, pózérvényességet és ütközést a pályára nem számoltunk.
- **Nem készült, a feladat szerint:** G-code, regresszió, commit. A meglévő kódot nem módosítottuk.

## 10. Futások és kilépési kódok

| Futás (`RUN/…`) | Belépési pont | Kilépés | Izolált | `core` eredete | Idő [s] | Megjegyzés |
|---|---|---|---|---|---|---|
| `toolpaths/cube` | `probes/toolpaths.py` | 1 | igen | – | 0,05 | felülírva: a demó-szkript argumentumhibája (a driver nem adja át a kimeneti mappát) |
| `models/cube` | `probes/toolpaths.py` | 1 | igen | v2.0.12 | 5,0 | felülírva: a demó elemzőhibája (`collapsed_islands` lista, nem szám) a generálás után |
| `toolpaths_v3/cube` | `probes/toolpaths.py` | 0 | igen | v2.0.12 (14 modul) | 13,3 | |
| `toolpaths_v3/torus` | `probes/toolpaths.py` | 0 | igen | v2.0.12 (14 modul) | 242,6 | |
| `toolpaths_v3/sphere` | `probes/toolpaths.py` | 0 | igen | v2.0.12 (14 modul) | 834,2 | |
| `post` | `probes/post_analysis.py` | 0 | igen | – (csak CSV-olvasás) | 123,2 | |
| `previews` | `probes/previews.py` | 0 | igen | – (csak CSV-olvasás) | 231,9 | |

Részletek: `RUN/runs.csv` és futásonként `_origin_record.json`. Ezek rögzítik a betöltött modulokat, az írásokat és a kimenetek hash-ét; alfolyamat egyik futásban sem indult. A két felülírt futás megmaradt.

## 11. Pontos parancsok (a repó gyökeréből)

```sh
RUN=headless_results/functional_demo_01/run_20261205T1751Z_toolpaths   # ismétléshez: új run_* mappa ugyanezzel a probes/ tartalommal
P=$PWD
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B $RUN/probes/state.py pre $P/$RUN/preflight/state_pre.json
for m in cube torus sphere; do
  $RUN/probes/run.sh script toolpaths_v3/$m $RUN/probes/toolpaths.py $P/$RUN/toolpaths_v3/$m $m
done
$RUN/probes/run.sh script post $RUN/probes/post_analysis.py $P/$RUN/post
$RUN/probes/run.sh script previews $RUN/probes/previews.py $P/$RUN/previews
env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0 \
  .venv-dev/bin/python -I -B $RUN/probes/state.py post $P/$RUN/preflight/state_post.json
.venv-dev/bin/python -I -B $RUN/probes/collect.py
```

A `probes/mpl_fontcache/` egyszer, a futások előtt készült: `MPLCONFIGDIR=$RUN/probes/mpl_fontcache .venv-dev/bin/python -I -B -c "import matplotlib.font_manager"`.

A `run.sh` nem írja felül a már létező kimenetet. Az útvonalakat a driverek a saját helyükből számolják.

## 12. Kimenetek

| Tartalom | Útvonal |
|---|---|
| Teljes szerszámpálya (export_csv, gzip) | `RUN/toolpaths_v3/<modell>/toolpath_<modell>.csv.gz` |
| Szegmens- és rétegtáblák | `RUN/toolpaths_v3/<modell>/{segments,layers}_<modell>.csv` |
| Hosszak, anyag, idő, folytonosság, API-metaadat | `RUN/toolpaths_v3/<modell>/toolpath_<modell>.json` |
| Szerszámtengely- és gyűrűbontás | `RUN/post/post_analysis.json` |
| Előnézetek | `RUN/previews/<modell>/*.png` (21 kép), `RUN/previews/previews.json` |
| Állapot előtte és utána | `RUN/preflight/state_{pre,post}.json` |
| Összesítés | `RUN/summary.json` (benne `corrections`), `RUN/models.csv`, `RUN/runs.csv` |
| Ellenőrzőösszegek | `RUN/checksums.sha256` |
| Demókód (csak a futáskönyvtárban) | `RUN/probes/` |
