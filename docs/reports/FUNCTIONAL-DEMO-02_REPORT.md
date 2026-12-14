# FUNCTIONAL-DEMO-02 – A kocka teljes szerszámpályájának gépi kiértékelése (config-v1.2)

**Állapot:** lefutott (2026-12-05, 18:47–20:41 UTC). Minden futás izolált környezetben ment. A repóban a futás előtti és utáni állapot azonos. Nem módosult forrás, teszt, gépkonfiguráció vagy korábbi bizonyíték, a négy korábbi `core/ui` módosítás érintetlen. Nem volt regresszió, G-code, gépmozgatás vagy commit.

**Minősítés:** modellszintű eredmény. A fizikai minősítés `NOT_QUALIFIED`, a vezérlő-végrehajtás `NOT_ESTABLISHED`, gyártásra `NOT_READY`. Időtörvény (sebesség, gyorsulás) nincs.

- **Előzmény:** [FUNCTIONAL-DEMO-01_TOOLPATHS_REPORT.md](FUNCTIONAL-DEMO-01_TOOLPATHS_REPORT.md). Az ott mentett 25 rétegű kockapályát használtuk, változatlanul.
- **Futáskönyvtár:** `headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/`, a továbbiakban `RUN/`.
- **Gépi összesítők:**
  - `RUN/summary.json`;
  - `RUN/runs.csv` (18 futás);
  - `RUN/checksums.sha256` (122 fájl).

## 0. Röviden

**Művelet:** két egymást követő exportált pont közti mozgás egy szegmensen belül. A kockán 53 257 pont, 621 szegmens és 52 636 mozgás van, ebből 29 664 extrudálás és 22 972 üresjárat.

**Minősítési osztályok:**

- `REJECTED`: bizonyított határ- vagy ütközéssértés a modellben.
- `UNRESOLVED`: hibát nem bizonyítottunk, de legalább egy szükséges igazolás hiányzik.
- `MODEL_ACCEPTED`: minden elérhető ellenőrzés pozitív.

A „csak mozgás” minősítés ugyanez a két lerakódási-folyamat szabály nélkül (4. szakasz).

| | Első réteg (0.) | Mind a 25 réteg |
|---|---|---|
| Pont / mozgás | 7 328 / 7 235 | 53 257 / 52 636 |
| `MODEL_ACCEPTED` mozgás (hossz) | 3 423 (846,8 mm), mind üresjárat | 22 263 (5 531,6 mm), mind üresjárat |
| `UNRESOLVED` mozgás (hossz) | 3 812 (943,2 mm), mind extrudálás | 30 171 (7 463,1 mm) |
| `REJECTED` mozgás (hossz) | 0 | 202 (50,1 mm), az 1. réteg peremén |
| Csak a mozgás: elfogadva / nem eldöntött / elutasítva | 7 235 / 0 / 0 | 50 851 / 1 583 / 202 |
| Statikusan érvényes / érvénytelen pont | 7 328 / 0 | 53 057 / 200 |
| Folytonos 02.7.6B gépmozgás-ellenőrzés | 7 235 / 7 235 `NO_DETECTED_VIOLATION`, mind a négy tanúsítvánnyal | 52 434 / 52 434 kiértékelt ugyanígy; 202 nem kiértékelhető (végpont nem elérhető) |

**Fő megállapítások:**

1. **Extrudálás egyik rétegen sem fogadható el.** Ennek nem ütközés vagy aktuátorhatár az oka, hanem két hiányzó modell.
   - A pálya `ROUNDED_RECTANGULAR_V1` (M06) keresztmetszettel számolja E-t, a meglévő lerakódási folyamatmodell viszont csak a téglalapot ismeri (`BLOCKED_PROCESS_PARAMETERS:cross_section_model`).
   - A téglalap modell 1,1202× annyi filamentet adna.
   - Az 1. rétegtől felfelé ráadásul nincs gyöngy-a-gyöngyön alátámasztási modell (`SUPPORT_SURFACE_REQUIRED`).
2. **Az 1. réteg 5°-os szerszámdőlése a gép határán van.**
   - A perem 317 pontjából 200 nem érhető el, mert egy Z aktuátor 7 mm alá kerülne (a kért érték egészen −6,83 mm-ig megy). A hozzájuk tartozó 202 peremmozgás `REJECTED`.
   - Ugyanezen a rétegen a többi mozgás munkadarab-ütközésmentessége nem bizonyított: a dőlt asztal miatt csak mintavételes vizsgálat futott, ezért ezek `UNRESOLVED`.
3. **A 0. és a 2–24. réteg minden mozgása mozgásszinten elfogadott:** IK, folytonos gépmozgás és munkadarab-ellenőrzés.
   - Kivétel a 2. rétegre lépő üresjárat 74 mozgása, ahol a dőlés 5°-ról 0°-ra fordul vissza: ezek `UNRESOLVED`.
   - A sík rétegeken a gépi X/Y pontosan a lapkoordináta + 210 mm, és Z1 = Z2 = Z3 = 20 mm + a fúvókacsúcs z-je.
4. **A fúvókacsúcsot a rétegtető fölé kell tenni, nem az exportált középsíkra.**
   - Ha az exportált pont a csúcs (TCP_MID), a 0. rétegen 1 667 üresjárat-mozgásnál a csúcs bizonyítottan egy már lerakott gyöngy belsejében halad.
   - Az ajánlott konvenció (TCP_TOP = rétegtető + 0,05 mm) mellett ugyanezek bizonyítottan szabadok.
5. **Folytonosság:**
   - Szegmenshatáron sem a lap-, sem a gépi állapotban nincs ugrás (620 / 620 egyezik).
   - A rétegváltás egyetlen ferde, emelés nélküli üresjárat.
   - A gépi E (az utolsó extrudált értéken tartva) nem csökken, végértéke 217,839 mm.

## 1. Kiindulás, forrásazonosság, izoláció

| Ellenőrzés | Eredmény |
|---|---|
| HEAD / ág / `math-01-20` tag | `46831e66…` / `evolve-03` / változatlan |
| Index | üres |
| Python | `.venv-dev` 3.9.6, `-I -B`; a v2.0.12 alatt a futás után sincs `__pycache__` |
| Betöltött első féltől származó forrás | 52 fájl, mind `versions/v2.0.12/source/core/…`; mind bájtra egyezik a HEAD blobbal; `core.ui` modul nem töltődött be |
| `core` a `core/ui`-n kívül | mind a 109 követett fájl egyezik a HEAD blobbal, előtte és utána is |
| Gépprofil | `config-v1.2`, sha256 `2247aacd…`; gépazonosító `c69fab72…`, világ `66edf433…`, 02.7.6B motor sha256 `b1d8b390…` |
| Előtte = utána (`RUN/preflight/state_{pre,post}.json`) | 12/12 összevetés egyezik: refek, HEAD, index, a módosított követett fájlok hash-e, minden futáson kívüli nem követett fájl hash-e (318 fájl, köztük a FUNCTIONAL-DEMO-01 futás és riportjai), kódmanifest, szeletelő-függőségek, `core` a `core/ui`-n kívül, tanuló DB, konfig, STL-ek, `__pycache__` |
| Izoláció (`run_script.py`) | 18/18 futás izolált; blokkolt írás 0; alfolyamat 0; `core` modul a v2.0.12-n kívülről 0 |

**Ismert eltérés a CHECKPOINT-04 óta (nem ez a futás okozta).** A munkafában négy követett fájl módosítva van:

- `core/ui/headless_panel.py`
- `core/ui/main_window.py`
- `core/ui/reference_plane_preview.py`
- `core/ui/test_headless_panel.py`

Ezeket ez a futás nem írta és nem töltötte be; a hash-ük előtte és utána azonos.

## 2. Bemenet

| Elem | Érték |
|---|---|
| Pálya | `functional_demo_01/run_20261205T1751Z_toolpaths/toolpaths_v3/cube/toolpath_cube.csv.gz`, gzip sha256 `7bfd2caf…`, CSV sha256 `76640883…` |
| Metaadat / rétegtábla | `toolpath_cube.json` `955f9c10…`, `layers_cube.csv` `f92a7b24…` |
| Ellenőrzés | mind a négy hash egyezik az FD01 `checksums.sha256`-tal és JSON-jával (`summary.json` → `input.all_equal`) |
| Modell | `tests/fixtures/proba_20x20x5.stl` (`010c725c…`), 20×20×5 mm |
| Szeletelési beállítás | h = 0,2 mm, w = 0,4 mm, kitöltés 20 % (0. réteg 97,5 %), M06 `ROUNDED_RECTANGULAR_V1`, M10 `HALF_WIDTH_INSET_V1`, 1. réteg 5°-os szerszámtengely |

A pályát nem generáltuk újra és nem módosítottuk. Az új számítások mind a meglévő v2.0.12 API-kat hívják. Új matematikai algoritmus nem készült; a demókód csak olvas, indexel és táblázatot készít.

## 3. Koordináta-lánc: rétegközép → fúvókacsúcs → gép

1. **Modell → lap.**
   - `evolve_layer_travel.ModelPlacement` (a GUI `viewport_gl._local_points` szabálya): csak eltolás, (−20, −20, 0) mm.
   - A lap origója a modell XY-közepe, a modell alja z = 0.
2. **Rétegközép.**
   - Az exportált z a szelet középsíkja; mind a 29 975 extrudáló pontnál bitre egyezik a szeletelő `_planar_layers` táblájával.
   - 0. réteg z = 0,1 mm, 24. réteg z = 4,9 mm.
   - A szeletvastagság 0,2 mm, az utolsó szeleté 0,2 − 7·10⁻¹⁶ mm a szeletelő tizedes rácsa miatt.
3. **Rétegtető → fúvókacsúcs.**
   - **TCP_TOP**, a fő konvenció: rétegtető (z_közép + h/2) + 0,05 mm a lap +Z irányában.
     - Ez a PATH-BRIDGE `LOCAL_TIP_TO_BEAD_TOP_V1` szabálya.
     - A 0,05 mm a PATH-BRIDGE-01B, M17 és M20 kifejezett tesztértéke; nyomtatóértéket a projekt nem tartalmaz.
   - **TCP_MID**, összehasonlításként: maga az exportált pont.
4. **Lap → gép.**
   - `ContourMapper.orientation(n)` olyan asztalpózt old meg, amelyben a dőlt asztalon az exportált szerszámtengely a függőleges fúvókával esik egybe (R·n = +Z).
   - `map_point` ebből a pózból az `apply_local_target` segítségével adja a gépi állapotot: q = (X, Y, Z1, Z2, Z3). Utána előre-kinematikai visszaellenőrzés jön.
   - 498 különböző tengely, mind `MAPPED`; maradék ≤ 6,4·10⁻¹⁴°.
   - A visszaellenőrzés legnagyobb hibája 1,1·10⁻¹³ mm és 6,4·10⁻¹⁴°.

| Gépi koordináta (TCP_TOP) | Érték |
|---|---|
| Sík rétegek (51 217 pont) | X = x_lap + 210 mm, Y = y_lap + 210 mm (eltérés ≤ 3·10⁻¹⁴ mm); Z1 = Z2 = Z3 = 20 mm + z_csúcs |
| 0. réteg | X, Y ∈ [200,2; 219,8] mm, Z1–Z3 = 20,25 mm |
| 24. réteg | Z1–Z3 = 25,05 mm (rétegtető 5,0 + 0,05); a rétegváltó üresjáraton 24,85 → 25,05 |
| 1. réteg (5°) | X ∈ [198,53; 221,31], Y ∈ [197,81; 219,06]; Z1 ∈ [7,20; 46,15], Z2 ∈ [7,47; 44,02], Z3 ∈ [7,02; 20,25] mm; asztaldőlés 5°, elfordulás 0–343° |
| TCP_TOP − TCP_MID | sík rétegen ΔZ1 = ΔZ2 = ΔZ3 = +0,15 mm, ΔX = ΔY = 0; dőlt ponton ΔZ 0,1494–0,15 mm, |ΔX|, |ΔY| ≤ 0,013 mm |

A Z lefelé pozitív, határa [7; 300] mm; a laptető 20 mm-rel a csuklók fölött van. Magasabb réteghez az asztal lejjebb megy, ezért Z nő.

## 4. Statikus és folytonos ellenőrzés

| Ellenőrzés (meglévő API) | Statikus (pont) / folytonos (mozgás) | Hatókör | Mire jó, mire nem |
|---|---|---|---|
| IK + FK visszaellenőrzés (`ContourMapper`) | statikus | X/Y/Z-határok, gerendahatár, dőlés ≤ 30° | elérhetőség pontonként |
| TASK-04 `PathPointEvaluator`, statikus póz | statikus | modellezett gép + lerakott anyag (középvonal-cellák) | ütközés a pózban; a gépváz geometriája `MISSING`, ezért az állapot legfeljebb `UNKNOWN` + `CLEAR`, soha `SAFE` |
| TASK-02.7.6B `motion_5d` (`JOINT_LINEAR_5D`), az `evolve_path.evaluate_segment`-en át | folytonos, tanúsított | modellezett gépi testek (asztal, fej, gerenda, váz) | `GEOMETRY_OK`, `ACTUATOR_OK`, `MECHANICS_OK`, `INTERPOLATION_CHECKED` a teljes mozgásra |
| `deposition_geometry.WorkpieceModel` | folytonos | a fej (csúcs, a csúcsnál levágott fúvóka, fűtőblokk, burkolat) a már lerakott gyöngyök ellen | álló vagy eltolódó asztalnál söprési bizonyítás; forduló vagy dőlt asztalnál 5 mintavétel → ütközés nélkül `UNRESOLVED` |
| `deposition_process` + `_fixed_pose_contour` | folytonos (0. réteg) | lerakódási folyamat, csúcskövetési korlát | csak téglalap keresztmetszet és tálca-alátámasztás |
| TASK-04, `previous_state`-tel | mintavételes (2 mm / 1°) | mint a statikus | soha nem tanúsítvány, csak további elutasítási ok lehet |

**Minősítési szabály mozgásonként**, minden ok rögzítve, sorrendben (`machine_moves_cube.csv.gz` → `reasons`):

- **`REJECTED`**, ha bármelyik teljesül:
  - a végpont IK-ban elérhetetlen;
  - 02.7.6B-sértés;
  - `WORKPIECE_COLLISION`;
  - TASK-04 ütközés ugyanazon a pózon.
- **`UNRESOLVED`**, ha bármelyik teljesül:
  - 02.7.6B nem `NO_DETECTED_VIOLATION` mind a négy tanúsítvánnyal;
  - a munkadarab-szeparáció nem bizonyított;
  - extrudálásnál a folyamat nem `ESTIMATED` a téglalap modellel (`DEPOSITION_…`);
  - extrudálásnál a pálya saját M06 modelljével nem `ESTIMATED` (`E_MODEL_…`).
- **`MODEL_ACCEPTED`**: minden fenti ellenőrzés pozitív.

**Statikus pontminősítés:**

- IK-határok;
- TASK-04 statikus póz, ha az bitre ugyanaz.

## 5. Első réteg (0.)

| Ellenőrzés | Eredmény |
|---|---|
| IK (TCP_TOP és TCP_MID) | 7 328 / 7 328 elérhető mindkettőben; a szerszámtengely a rétegnormális (0°) |
| 02.7.6B | 7 235 / 7 235 `NO_DETECTED_VIOLATION`, mind a négy tanúsítvány; kritikus pár mindig `build_plate`–`head_cover`; tanúsított legkisebb rés 5,219 mm; az aktuátor-tartalék legalább 13,25 mm |
| Munkadarab, TCP_TOP | 7 234 `MODEL_WORKPIECE_CLEAR` (`STATIONARY_PLATE_SWEEP_DISJOINT`); az első mozgásnál még nincs anyag |
| Munkadarab, TCP_MID | 1 667 üresjárat `WORKPIECE_COLLISION` (`NOZZLE_TIP_INSIDE_PRIOR_BEAD`); 1 756 üresjárat és mind a 3 811 extrudálás `UNRESOLVED` |
| Lerakódás, téglalap | 3 812 / 3 812 `ESTIMATED`; csúcskövetési korlát (`FIXED_BED_POSE_AFFINE_BOUND_V1`, 47 / 47 szegmens) ≤ 3,1·10⁻¹² mm és 8,1·10⁻¹³°; a követő gépállapot bitre egyezik a leképezéssel |
| Lerakódás, M06 | 3 812 / 3 812 `BLOCKED_PROCESS_PARAMETERS:cross_section_model` |
| TASK-04 (7 328 pont, póz bitre azonos) | statikus és mozgás: mind `CLEAR` (állapot `UNKNOWN`, mert a gépváz hiányzik); legkisebb távolság 10,25 mm |

**Eredmény:**

- **Üresjárat:** mind a 3 423 `MODEL_ACCEPTED`.
- **Extrudálás:** mind a 3 812 `UNRESOLVED`, egyetlen okkal (`E_MODEL_…cross_section_model`).
- **Csak mozgás:** mind a 7 235 elfogadott.

![0. réteg gépi XY-ban](../../headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/tables_full_b/previews/layer0_verdict_machine_xy.png)

![Rétegközép → fúvókacsúcs](../../headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/tables_full_b/previews/tcp_conventions_section.png)

## 6. Mind a 25 réteg

| Réteg | Mozgás | Elfogadva | Nem eldöntött | Elutasítva | Csak mozgás: elfogadva / nem eldöntött / elutasítva | Statikusan érvénytelen pont | Fő ok |
|---|---|---|---|---|---|---|---|
| 0 | 7 235 | 3 423 | 3 812 | 0 | 7 235 / 0 / 0 | 0 | E-modell (M06 ≠ téglalap) |
| 1 | 1 945 | 234 | 1 509 | 202 | 234 / 1 509 / 202 | 200 | munkadarab-szeparáció nem bizonyított (dőlt asztal); 202 Z < 7 mm |
| 2 | 1 841 | 687 | 1 154 | 0 | 1 767 / 74 / 0 | 0 | alátámasztás hiányzik; 74 visszadőlő üresjárat |
| 3–24 (páratlan) | 1 944–1 948 | 868 | 1 076–1 080 | 0 | mind elfogadva | 0 | alátámasztás hiányzik |
| 4–24 (páros) | 1 837–1 841 | 761 | 1 076–1 080 | 0 | mind elfogadva | 0 | alátámasztás hiányzik |

Rétegenként a pontos számok: `RUN/tables_full_b/layers_summary.csv`. A 3–24. réteg két, egymást váltó kitöltési iránnyal ismétlődik.

**Szegmensenként** (`operations_segments.csv`):

- üresjárat: 298 `MODEL_ACCEPTED`, 12 `UNRESOLVED`;
- kitöltés: 286 `UNRESOLVED`;
- perem: 24 `UNRESOLVED`, 1 `REJECTED` (az 1. réteg pereme).

![Minősítés rétegenként](../../headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/tables_full_b/previews/layers_verdict_bars.png)

## 7. Elfogadott, nem eldöntött és elutasított műveletek okai

| Osztály | Elsődleges ok | Mozgás | Hossz [mm] | Hol |
|---|---|---|---|---|
| `MODEL_ACCEPTED` | – | 22 263 üresjárat | 5 531,6 | 0., 2–24. réteg (az 1. rétegen 234) |
| `REJECTED` | `ENDPOINT_ACTUATOR_LIMIT` | 202 extrudálás | 50,1 | 1. réteg pereme (a 47. szegmens 200 pontja) |
| `UNRESOLVED` | `DEPOSITION_SUPPORT_SURFACE_REQUIRED` | 24 776 extrudálás | 6 127,2 | 2–24. réteg |
| `UNRESOLVED` | `E_MODEL_…:cross_section_model` | 3 812 extrudálás | 943,2 | 0. réteg (minden extrudálásnál jelen van, 29 664×) |
| `UNRESOLVED` | `WORKPIECE_UNRESOLVED:CONTINUOUS_SEPARATION_UNPROVEN` | 874 extrudálás + 709 üresjárat | 392,8 | 1. réteg (1 509) és a 2. rétegre lépő üresjárat (74) |

**Az okok jelentése:**

- **`ENDPOINT_ACTUATOR_LIMIT`.**
  - A 200 pont a perem négy oldalán fekszik, a dőlés azimutja itt a peremet követi (2–3. ábra).
  - A kért Z1, Z2 vagy Z3 a 7 mm-es felső helyzet fölé kerülne. Ebből Z1 egyedül 78, Z2 egyedül 77, Z1 és Z2 együtt 24, Z3 egyedül 21 pontnál; a legkisebb kért érték −6,828 mm.
  - Az asztal a 0–1. rétegnél csak 13,25 mm-re van a felső határától. Az 5° dőlés a csuklóknál a vízszintes helyzethez képest −13 … +26 mm eltérést kér; a negatív irány bizonyos azimutoknál nem fér bele.
  - Az elérhető dőlt pontokon a legkisebb aktuátor-tartalék 0,022 mm (Z3 = 7,022 mm).
- **`SUPPORT_SURFACE_REQUIRED`.**
  - A v2.0.12 folyamatmodellje csak a tálca felső lapját ismeri alátámasztásként (`build_plate_support`); gyöngy-a-gyöngyön alátámasztás nincs.
  - Ez hiányzó bizonyítás, nem bizonyított hiba.
- **`E_MODEL`.**
  - A `FLAT_SUPPORT_RECTANGULAR_BEAD_V1` csak `RECTANGULAR_BEAD_V1`-et fogad. A pálya E-je viszont az M06 kerekített szelvényből jön (0,0714 mm² a 0,08 mm²-es téglalap helyett).
  - A két modell nem helyettesíthető egymással (8. szakasz).
- **`CONTINUOUS_SEPARATION_UNPROVEN`.**
  - **Dőlt, de álló asztal (1 287 mozgás):** a levágott fúvókadoboz a lap koordinátáiban dőlt. A befoglaló doboza átfedi a szomszédos gyöngyök celláit, ezért a söprési bizonyítás nem zárul.
  - **Forduló asztal (296 mozgás):** csak mintavétel van.
  - **Kimenet:** az 5 mintában ütközés nem volt, így a mozgások `UNRESOLVED`-ok, nem `REJECTED`-ek.
  - **Fizikai megjegyzés:** 5°-os dőlésnél a lejtő felőli gyöngyök a csúcstól r távolságban r·tan 5° ≈ 0,087·r-rel emelkednek. 0,05 mm-es hézagnál ez már ~0,6 mm-en túl eléri a fúvóka síkját. A kérdés tehát valódi, a valós fúvókageometriától függ.

## 8. Extrudálás szemantikája

| Ellenőrzés | Eredmény |
|---|---|
| Az `e` oszlop | halmozott filamenthossz (mm, Ø1,75 mm) az extrudáló sorokon; minden üresjárat-sorban 0,0. Ez nem parancsolt E = 0: az oszlop ott nincs kitöltve. A gépi táblában (`E_machine_mm`) az utolsó extrudált értéket tartjuk. |
| Tartott gépi E | nem csökken; végérték 217,839 mm (= FD01 filament) |
| Extrudáló szegmens kezdő E-je = előző extrudáló szegmens vége | 311 / 311 |
| ΔE mozgásonként > 0 | igen, mind a 29 664 extrudálásnál |
| ΔE az M06 `CrossSectionCache`-hez képest | legnagyobb relatív eltérés 3,4·10⁻¹² |
| ΔE a téglalap modellel / a pálya ΔE-je | 1,1202 (minden mozgásnál), összesen 244,02 mm a 217,84 mm helyett |
| Visszahúzás, előtöltés, z-hop | nincs a pályában (0) |

Következmény: a pálya E-értékei M06 szerint helyesek. A gépi lerakódási modell viszont 12 %-kal több anyagot adna ugyanerre a geometriára. Amíg a folyamatmodell nem ismeri az M06 szelvényt, az extrudálás nem fogadható el modellszinten.

## 9. Szerszámorientáció

- **Sík rétegek (0., 2–24.).** A gép által megvalósított szerszámtengely a rétegnormális; az eltérés 0°.
- **1. réteg.**
  - Mind az 1 966 pont, beleértve a rétegre lépő üresjáratot is, 5°-os dőlést kap; az azimut a peremen végig fordul.
  - A 2. rétegre lépő üresjárat 74 pontja 5°-ról 0,07°-ra fordul vissza.
  - Az FK szerint a megvalósított tengely és az exportált n eltérése ≤ 6,4·10⁻¹⁴°.
- **Két konvenció, nem összevonva.**
  - A `ContourMapper` (R·n = +Z) az n-t szerszámtengelynek veszi. A TASK-04 `PathPointEvaluator` ugyanezt a vektort kért lapnormálisnak veszi (R·e_z = n).
  - Függőleges n-re a kettő ugyanazt a pózt adja. A 0., 12. és 24. réteg minden pontján, és a 2. réteg 1 789 pontján bitre egyezik.
  - Az 1. rétegen eltér:
    - a TASK-04 saját konvenciójában az 1–2. rétegen 1 796 pont `ACTUATOR_LIMIT` (1 763 + 33, pl. Z1 = −4,5 mm), a `ContourMapper`-ében csak 200;
    - 145 pont fordítva: a `ContourMapper` szerint elérhetetlen, a TASK-04 saját pózában elérhető.
  - A minősítésbe a TASK-04 csak bitre azonos póznál számít bele.

![1. réteg: elérhetőség és szerszámtengely](../../headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/tables_full_b/previews/layer1_tilt_reachability.png)

## 10. Aktuátorhatárok

| Tétel | Érték |
|---|---|
| Profilhatár | Z1–Z3 ∈ [7; 300] mm, X, Y ∈ [0; 420] mm, gerenda ∈ [0; 420] mm, dőlés ≤ 30° |
| Elérhetetlen pont (TCP_TOP / TCP_MID) | 200 / 203, mind az 1. réteg peremén, mind `ACTUATOR_LIMIT` |
| Legkisebb tanúsított aktuátor-tartalék mozgás közben | 0. réteg 13,25 mm; 1–6. réteg 0,022 mm; 13–18. réteg 15,65 mm |
| X / Y tartomány | 198,53–221,31 / 197,81–219,80 mm, messze a határoktól |

![Aktuátorértékek és asztaldőlés](../../headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/tables_full_b/previews/actuators_trace.png)

## 11. Üresjárat-folytonosság

| Ellenőrzés | Eredmény |
|---|---|
| Szegmenshatár: lappont / gépi állapot azonos | 620 / 620 és 620 / 620; rés 0 mm |
| Üresjárat-szegmens | 310: 286 rétegen belüli, 24 rétegváltó |
| Rétegváltás | egyetlen ferde egyenes (XY 18,4–26,9 mm, Z +0,2 mm), emelés nélkül; minden üresjáratban z monoton és nem megy a végpontok fölé |
| Szerszámtengely-változás egy üresjáraton belül | legfeljebb 5,0° (a 0 → 1. és az 1 → 2. rétegváltáson) |
| Rétegváltó üresjáratok gépi ellenőrzése (24 szegmens, 2 173 mozgás) | 02.7.6B: mind elfogadott. Munkadarab: 1 991 mozgás `TRANSLATING_PLATE_SWEEP_DISJOINT` → `MODEL_ACCEPTED`. Az 1. rétegre lépő 108 és a 2. rétegre lépő 74 mozgásnál az asztal fordul, ezek `UNRESOLVED`-ok. |
| Forduló asztal: a csúcs eltérése az egyenes húrtól | legfeljebb 0,00096 mm (65 mintapont mozgásonként, nem korlát) |

A rétegváltás emelés nélkül a frissen lerakott réteg fölött 0,05 mm-re halad át. A modellezett fejtestekkel ez söprési bizonyítással ütközésmentes. Fizikai tartalék (z-hop) nincs, ezt egy utófeldolgozónak kell eldöntenie.

## 12. Ütközésvizsgálatok és hatókörük

- **02.7.6B:**
  - **Hatókör:** a modellezett asztal, fej, gerenda és váz.
  - **Hiányzik** (`MISSING`, ki van zárva):
    - `frame_posts`;
    - `z_carriage_1..3`;
    - `telescope_1..3`.
  - **Kizárt párok:**
    - fúvóka–asztal (tervezett érintkezés);
    - gerenda–fűtőblokk és gerenda–burkolat (szerkezeti kapcsolat).
  - **Jelzők minden mozgáson:** `MISSING_GEOMETRY_EXCLUDED`, `PLANNED_CONTACT_EXCLUDED`, `STRUCTURAL_CONNECTION_EXCLUDED`.
  - **Tanúsított legkisebb rés** (mindig `build_plate`–`head_cover`):

    | Réteg | Rés |
    |---|---|
    | 0. | 5,22 mm |
    | 1–6. | 2,50 mm (dőlt réteg) |
    | 7–12. | 6,42 mm |
    | 13–18. | 7,62 mm |
    | 19–24. | 8,82 mm |
- **Munkadarab:**
  - **Hatókör:** a fej modellezett testei a tervezett (nem a ténylegesen elfogadott) gyöngyök ellen, időrendben.
  - Minden tervezett gyöngy lerakódik, a saját mozgásának minősítésétől függetlenül.
  - **Gyöngy:** téglalap, 0,4 mm széles, szeletvastagságú.
  - Az asztal és más gépelemek a munkadarabbal nincsenek vizsgálva.
  - Erőforráshiba nem volt: 29 664 gyöngy a térbeli indexben, 108 vödör (4 mm-es rács).
- **TASK-04:**
  - **Rétegek:** 0., 1., 2., 12. és 24. réteg, összesen 14 880 pont.
  - **Eredmény:** azonos pózon mind `CLEAR`; a legkisebb távolság 10,25 / 12,45 / 14,85 mm a 0. / 12. / 24. rétegen. Állapot: `UNKNOWN`, mert a `machine_structure` hiányzik.
  - **Költség:** a lerakott anyaggal nő (0,15 s/pont a 0. rétegen, 1,2 s/pont a 24.-en, terhelés alatt). A teljes 1–24. réteg becslés szerint 6–8 CPU-óra lett volna, ezért a többi 20 réteg `TASK04_NOT_RUN`.
  - A TASK-04 a minősítésben csak elutasítási okot adhat, ezért a hiánya egyetlen minősítést sem változtat.
- **Nem vizsgált:**
  - a fúvóka valós kúpgeometriája;
  - a hőtágulás;
  - az anyag deformációja;
  - a vezérlő tényleges pályakövetése.

![Fúvókacsúcs-pálya 3D-ben](../../headless_results/functional_demo_02/run_20261205T1847Z_cube_machine/tables_full_b/previews/tcp_path_3d_verdict.png)

## 13. Korlátok, nem elérhető

- **Fizikai minősítés:** `NOT_QUALIFIED`; vezérlő-végrehajtás `NOT_ESTABLISHED`.
- **Időtörvény:** nincs; sebességet, gyorsulást és nyomtatási időt nem számoltunk.
- **G-code, gépmozgatás, regresszió, commit:** a feladat szerint nem készült.
- **TCP-hézag:** a 0,05 mm-es hézag tesztérték, nem nyomtatóparaméter.
- **Hiányzó modellek:**
  - gyöngy-a-gyöngyön alátámasztás;
  - M06-képes folyamatmodell.
- **Terhelés:** a gépen végig más alkalmazások is futottak (loadavg 3–46, 8 GB RAM, erős lapozás). Az időadatok (`runs.csv`, `*.json` → `timings_s`) ezért csak tájékoztatók.

## 14. Futások és kilépési kódok

| Futás (`RUN/…`) | Belépési pont | Rétegek | Kilépés | Idő [s] | Megjegyzés |
|---|---|---|---|---|---|
| `map_L0` | `probes/map_points.py` | 0 | 1 | 4,7 | felülírva: a demó-szkript ellenőrzése túl szigorú volt (az utolsó szelet 0,2 − 7·10⁻¹⁶ mm) → `map_L0b` |
| `map_L0b` | `probes/map_points.py` | 0 | 0 | 100,4 | |
| `map_all` | `probes/map_points.py` | 0–24 | 0 | 642,2 | a 0. réteg állapotai bitre egyeznek a `map_L0b`-vel |
| `motion_L0`, `motion_c1..c4` | `probes/motion.py` | 0; 1–6; 7–12; 13–18; 19–24 | 0 | 651,9; 1 032,4; 1 025,3; 1 024,2; 1 003,6 | ~88 ms / mozgás |
| `workpiece_L0` | `probes/workpiece.py` | 0, TCP_TOP + TCP_MID | 0 | 1 150,9 | |
| `workpiece_all` | `probes/workpiece.py` | 0–24, TCP_TOP | 0 | 751,7 | TCP_MID: `NOT_RUN` |
| `evaluator_L0`, `_L1_2`, `_L12`, `_L24` | `probes/evaluator.py` | 0; 1–2; 12; 24 | 0 | 1 115,2; 678,6; 1 024,5; 2 275,4 | |
| `tables_first` | `probes/tables.py` | 0 | 0 | 56,1 | felülírva: a táblák és a minősítések azonosak, a vázlatábra zsúfolt volt → `tables_first_b` |
| `tables_first_b` | `probes/tables.py` | 0 | 0 | 32,5 | a végső `tables.py` `first` módban bájtra ugyanezt adja (ellenőrizve) |
| `tables_full` | `probes/tables.py` | 0–24 | 0 | 236,1 | felülírva: a táblák és a minősítések azonosak, négy előnézet elrendezése hibás volt → `tables_full_b` |
| `tables_full_b` | `probes/tables.py` | 0–24 | 0 | 203,9 | |

Részletek: `RUN/runs.csv` és futásonként `_origin_record.json` (betöltött modulok, írások, kimeneti hash-ek). A felülírt futások megmaradtak.

## 15. Pontos parancsok (a repó gyökeréből)

```sh
RUN=headless_results/functional_demo_02/run_20261205T1847Z_cube_machine   # ismétléshez: új run_* mappa ugyanezzel a probes/ tartalommal
P=$PWD
GIT_OPTIONAL_LOCKS=0 env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH \
  .venv-dev/bin/python -I -B $RUN/probes/state.py pre $RUN/preflight/state_pre.json
$RUN/probes/run.sh script map_L0b    $RUN/probes/map_points.py $P/$RUN/map_L0b 0 0
$RUN/probes/run.sh script map_all    $RUN/probes/map_points.py $P/$RUN/map_all 0 24
$RUN/probes/run.sh script motion_L0  $RUN/probes/motion.py $P/$RUN/motion_L0 map_L0b 0 0
$RUN/probes/run.sh script motion_c1  $RUN/probes/motion.py $P/$RUN/motion_c1 map_all 1 6      # c2: 7 12, c3: 13 18, c4: 19 24
$RUN/probes/run.sh script workpiece_L0  $RUN/probes/workpiece.py $P/$RUN/workpiece_L0 map_L0b 0 top,mid
$RUN/probes/run.sh script workpiece_all $RUN/probes/workpiece.py $P/$RUN/workpiece_all map_all 24 top
$RUN/probes/run.sh script evaluator_L0  $RUN/probes/evaluator.py $P/$RUN/evaluator_L0 map_L0b 0 0
$RUN/probes/run.sh script evaluator_L1_2 $RUN/probes/evaluator.py $P/$RUN/evaluator_L1_2 map_all 1 2   # L12: 12 12, L24: 24 24
$RUN/probes/run.sh script tables_first_b $RUN/probes/tables.py $P/$RUN/tables_first_b first
$RUN/probes/run.sh script tables_full_b  $RUN/probes/tables.py $P/$RUN/tables_full_b full
GIT_OPTIONAL_LOCKS=0 env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH \
  .venv-dev/bin/python -I -B $RUN/probes/state.py post $RUN/preflight/state_post.json
.venv-dev/bin/python -I -B $RUN/probes/finalize.py
```

A `run.sh` nem írja felül a már létező kimenetet. A `probes/run_script.py` bájtra azonos az FD01 driverével; a `probes/mpl_fontcache/` az FD01-ből másolt betűtípus-gyorsítótár.

## 16. Kimenetek

| Tartalom | Útvonal |
|---|---|
| Gépi koordináták pontonként (53 257 sor: lap x/y, rétegközép z, csúcs z, n, X, Y, Z1–Z3, gépi E, IK-állapot, dőlés, statikus minősítés) | `RUN/tables_full_b/machine_points_cube.csv.gz` (0. réteg: `RUN/tables_first_b/…`) |
| Mozgásonként (52 636 sor: 02.7.6B, munkadarab TCP_TOP/TCP_MID, lerakódás, TASK-04, minősítések és okok) | `RUN/tables_full_b/machine_moves_cube.csv.gz` |
| Szegmensenként / rétegenként | `RUN/tables_full_b/operations_segments.csv`, `RUN/tables_full_b/layers_summary.csv` |
| Összesítés táblánként | `RUN/tables_full_b/tables.json`, `RUN/tables_first_b/tables.json` |
| Előnézetek | `RUN/tables_full_b/previews/*.png` (6), `RUN/tables_first_b/previews/*.png` (2) |
| Nyers vizsgálati kimenetek | `RUN/map_*/points.npz`, `RUN/motion_*/moves_motion.csv.gz`, `RUN/workpiece_*/{moves_workpiece.csv.gz,junctions.csv,travel_segments.csv}`, `RUN/evaluator_*/evaluator_points.csv.gz` és a futásonkénti `*.json` |
| Állapot előtte és utána | `RUN/preflight/state_{pre,post}.json` |
| Összesítés, futások, ellenőrzőösszegek | `RUN/summary.json`, `RUN/runs.csv`, `RUN/checksums.sha256` |
| Demókód (csak a futáskönyvtárban) | `RUN/probes/` |
