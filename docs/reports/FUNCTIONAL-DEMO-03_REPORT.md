# FUNCTIONAL-DEMO-03 – Kétrétegű lerakódás integrációja (kocka, 0. és 1. réteg)

**Állapot:** lefutott (2026-12-05, 20:54–21:26 UTC). Minden demófutás izolált környezetben ment.
- Egyetlen aktív forrásfájl módosult, az előre bejelentett `core/slicing/deposition_process.py`. Mellé egy új tesztfájl került: `core/slicing/test_deposition_support.py`, nem követett.
- Más forrás, teszt, gépkonfiguráció és korábbi bizonyíték nem változott. A négy korábbi `core/ui` módosítás bájtra azonos.
- Csak célzott tesztek futottak, regresszió nem. Nem volt G-code, gépmozgatás vagy commit.

**Minősítés:** modellszintű eredmény. A fizikai minősítés `NOT_QUALIFIED`, a vezérlő-végrehajtás `NOT_ESTABLISHED`, gyártásra `NOT_READY`. Időtörvény (sebesség, gyorsulás) nincs.

- **Előzmény:** [FUNCTIONAL-DEMO-02_REPORT.md](FUNCTIONAL-DEMO-02_REPORT.md). Ott egyetlen extrudálás sem volt elfogadható, két hiányzó modell miatt:
  - az M06 keresztmetszetet a folyamatmodell nem ismerte;
  - nem volt gyöngy-a-gyöngyön alátámasztás.
- **Futáskönyvtár:** `headless_results/functional_demo_03/run_20261205T2053Z_two_layer/`, a továbbiakban `RUN/`.
- **Gépi összesítők:**
  - `RUN/summary.json`;
  - `RUN/runs.csv` (16 futás, ebből 5 felváltott);
  - `RUN/cost.csv`;
  - `RUN/checksums.sha256` (177 fájl, ellenőrizve).

## 0. Röviden

**Művelet:** két egymást követő exportált pont közti mozgás egy szegmensen belül. A kocka 0–1. rétegén 9 295 pont és 9 180 mozgás van:

| Réteg | Kerület | Kitöltés | Üresjárat |
|---|---|---|---|
| 0. | 316 | 3 496 | 3 423 |
| 1. | 316 | 760 | 869 |

A két rétegen 4 888 extrudáló és 4 292 üresjárat-mozgás van.

**Változatok:**
- **kontroll (`rect`):** a szeletelő pályája `RECTANGULAR_V1` keresztmetszettel;
- **M06 (`m06`):** ugyanez a pálya `ROUNDED_RECTANGULAR_V1` keresztmetszettel.

Mindkettő explicit 0° szerszámdőléssel készült. A két változat geometriája bitre azonos, csak E különbözik.

**Minősítési osztályok:**
- `REJECTED`: legalább egy tengely bizonyított hibát talált (nem elérhető végpont, gépmozgás-sértés, munkadarab-ütközés, bizonyítottan hiányos alátámasztás, ellentmondó E).
- `UNRESOLVED`: hibát nem bizonyítottunk, de legalább egy igazolás hiányzik.
- `ACCEPTED`: minden tengely pozitív.

| | kontroll (`rect`) | M06 (`m06`) |
|---|---|---|
| 0. réteg: elfogadott / elutasított / nem eldöntött | 7 235 / 0 / 0 | 7 235 / 0 / 0 |
| 1. réteg kerület | 316 / 0 / 0 (`FULL_COVER`) | 316 / 0 / 0 (`FULL_COVER`) |
| 1. réteg kitöltés | **261 / 499** / 0 | **0 / 760** / 0 |
| 1. réteg üresjárat | 869 / 0 / 0 | 869 / 0 / 0 |
| **Összesen** | **8 681 / 499 / 0** | **8 420 / 760 / 0** |
| Extrudálás hossza: elfogadott / elutasított | 1 086,2 / 123,4 mm | 1 021,6 / 188,0 mm |
| E-konzisztencia (minden becsült mozgáson) | 4 389 / 4 389, max. \|ΔE\| eltérés 6,0e-15 mm | 4 128 / 4 128, max. 3,2e-15 mm |
| Első nem elfogadott mozgás | 7736: az 1. réteg első kitöltő mozgása | 7736: ugyanaz |
| Elfogadott időrendi előtag | 7 736 mozgás | 7 736 mozgás |

Az elutasítások egyetlen oka `SUPPORT_PARTIAL_SUPPORT`: a FULL_BOTTOM_FACE_COVER_V1 szabály ellenőrzött tanúponttal bizonyítja, hogy a tervezett alsó lapnak van alá nem támasztott pontja. `UNRESOLVED` egyik változatban sincs.

**Fő megállapítások:**

1. **Az extrudálási szemantika egységes.**
   - A folyamatmodell az új, opt-in ágon ugyanazzal az M06 kernellel számol, mint a szeletelő. Mindkét változat minden becsült mozgásán a pálya ΔE-je és a folyamat ΔE-je a tűrésen belül egyezik; a legnagyobb eltérés a tűrés ~1e-4-szerese.
   - A régi `RECTANGULAR_BEAD_V1` folyamatmodell az M06 pályán 1,1202× filamentet adna (max. 8,9e-4 mm mozgásonként). Ez az a következetlenség, ami a FUNCTIONAL-DEMO-02-ben minden extrudálást blokkolt.
2. **A 0. réteg teljes egészében elfogadott, mindkét változatban.**
   - IK: minden pont elérhető.
   - Folytonos gépmozgás: `NO_DETECTED_VIOLATION`, mind a négy tanúsítvánnyal.
   - Munkadarab-söprés: diszjunkt.
   - Alátámasztás: a tálca teljes lábnyomon.
   - E: konzisztens.
3. **Az 1. réteg kerülete mindkét változatban elfogadott.** Pontosan a 0. réteg kerülete fölött fut, így alsó lapja teljesen fedett.
4. **Az 1. réteg kitöltése a meglévő alátámasztási szabály miatt bukik, nem gépi vagy ütközési ok miatt.**
   - A 0. réteg 97,5%-os sűrűségű: 0,41026 mm osztás, 0,4 mm széles sávok, közöttük 10,3 µm-es rések.
   - A téglalap modellben a 0,4 × ~0,25 mm-es alsó lap csak akkor fedett, ha nem keresztez rést (261 mozgás).
   - Az M06 modellben a 0. réteg sávjainak lapos teteje csak w − h = 0,2 mm széles, a rések 0,21 mm-esek. A ~0,25 mm hosszú, merőlegesen keresztező lap így egyszer sem lehet teljesen fedett: a legjobb lefedettség 0,81.
   - A `REJECTED` itt azt jelenti, hogy a szabály szerint bizonyítottan nem teljes az alátámasztás. Hídképzési modell nincs. Ez nem fizikai lehetetlenség, és a 10 µm-es rést a valóságban az anyag nyilván áthidalja. A döntés modellezési kérdés (15. szakasz).
5. **Gép és munkadarab: nincs akadály.**
   - Mind a 9 180 mozgás `NO_DETECTED_VIOLATION`, `cert_bits` = 15, legkisebb tanúsított távolság-alsókorlát 5,219 mm.
   - A Z-aktuátor tartaléka a 7 mm-es alsó határig 13,25 mm.
   - Az 1. réteg minden mozgása munkadarab-szempontból bizonyítottan szabad, a rétegváltás 108 Z-emelő üresjárat-mozgása is (`TRANSLATING_PLATE_SWEEP_DISJOINT`).
6. **A kanonikus PATH-BRIDGE útvonal változatlan.**
   - A régi bemenetekre (`RECTANGULAR_BEAD_V1`, `FlatSupport` vagy `None`) a folyamatmodell 3 015 kiértékelésből álló arany-rekordja a változtatás előtt és után bájtra azonos (sha256 `006fcabe…`).
   - A célzott tesztkészlet előtte és utána ugyanazzal a 155 egyedi teszttel fut le (131 + 24), plusz az új modul 11 tesztje.

## 1. Feladat, keretek

- **Feladat:** a cube + M06 + M10 + v2.0.12 API-kkal az első két réteg kiértékelése explicit nulla dőléssel; az extrúziós modell szemantikájának egységesítése; az M19 korábbi-gyöngy alátámasztás újrahasznosíthatóságának vizsgálata a síkbeli lerakódási láncban.
- **Feltétel:** alátámasztásként csak korábban elfogadott anyag számít.
- **Sorrend:** előbb téglalap-kontroll, utána az M06 útvonal. Csak minimális, szükséges forrásmódosítás. A meglévő algoritmusok, gépi határok, UI-módosítások és korábbi bizonyítékok érintetlenek.
- **Kötelező:** konzisztens extrúzió, elérhető pózok, explicit alátámasztási és ütközési verdikt.
- **Nem megkerülhető:** megoldatlan ellenőrzés.
- **Kizárva:** teljes regresszió, G-code, gépmozgatás, commit.

## 2. Forrásváltozás

Egyetlen követett fájl változott: `versions/v2.0.12/source/core/slicing/deposition_process.py`.
- Méret: 247 → 478 sor, +257 / −26.
- HEAD blob `1b3a16e4…` → munkafa `969e47df…`.
- Diff és hash-ek: `RUN/source_change/`.

| Elem | Mit csinál | Miért szükséges |
|---|---|---|
| `ProcessParams.invalid_parameters` | A `cross_section_model` mezőben a régi `RECTANGULAR_BEAD_V1` mellett az M06 két neve (`RECTANGULAR_V1`, `ROUNDED_RECTANGULAR_V1`) is érvényes. Más név továbbra is `BLOCKED_PROCESS_PARAMETERS`. | Enélkül az M06 pálya folyamatmodellje csak blokkolt lehet (FUNCTIONAL-DEMO-02). |
| M06 ág az `evaluate_deposition_segment`-ben | Nem alapértelmezett modellnél a térfogatot és a filamentet az M06 `CrossSection.make(model, w, h_közép, d)` adja: ugyanaz a kernel, amit a szeletelő használ. Tartományhiba (pl. h ≥ w a lekerekítettnél) → `BLOCKED_PROCESS_PARAMETERS` / `CROSS_SECTION_MODEL_DOMAIN`, anyag nélkül. | Egységes szemantika: a pálya és a folyamat E-je ugyanabból a képletből jön. |
| `support_face_width_mm`, `bead_face_xy` | Egy egyenes gyöngy lapos alsó/felső lapjának szélessége: téglalapnál w; az M06 lekerekítettnél w − h, és 0, ha h ≥ w. A lap a középvonal körüli CCW téglalap. | Az alátámasztó és az alátámasztandó felület modellfüggő. |
| `PriorBeadSupport` | Egy vízszintes síkban a korábban **elfogadott** gyöngyök felső lapjai. Ellenőrzi: egyedi azonosítók; véges, CCW, pozitív területű sokszögek; azonos sík ≤ 1e-9 mm. A `cover()` a TASK-MATH-19 `FULL_BOTTOM_FACE_COVER_V1` döntési eljárását hívja (M19 `_History` segédfüggvényei, 1e-9 mm margó, 4 096 darabos költségkeret), előtte AABB-előszűréssel. | Az M19 szabály újrahasznosítása a síkbeli láncban, saját duplikált geometria nélkül. |
| Kétlépcsős alátámasztás-döntés | 1) A tervezett alsó lap. 2) A fúvókacsúcs-korláttal felfújt lap: pozíciókorlát + rés·tan(orientációkorlát), mindkét végén is. Ha csak a 2) bukik: `SUPPORT_UNKNOWN` / `SUPPORT_UNDER_TIP_BOUND_UNPROVEN`, `DEPOSITION_UNRESOLVED`. Részleges vagy hiányzó fedés tanúval: `UNSUPPORTED`. Költségkeret vagy ellenőrizetlen tanú: `SUPPORT_UNKNOWN`. | Megoldatlan eset soha nem lesz elfogadott. |
| `ProcessEvidence` | Két új, záró mező (`cross_section_model`, `support_detail`). A `to_json` a régi kulcssorrendet adja; az új kulcsok csak nem alapértelmezett modellnél, illetve korábbi-gyöngy alátámasztásnál jelennek meg. | A régi bizonyítékrekord bájtra azonos marad. |

Nem változott:
- a `FlatSupport` ág;
- a régi `RECTANGULAR_BEAD_V1` képlet (L·w·h/A_f, történeti sorrendben);
- a magasság- és csúcsszabályok;
- a `deposition_path`, a `deposition_geometry`, a `nonplanar_deposition` (M19), az `extrusion_math` (M06) és a szeletelő.

Az utóbbiak a HEAD blobbal azonosak (`state_post.json` → `slicer_dependencies_equal_head`).

**Új tesztfájl:** `core/slicing/test_deposition_support.py`, 219 sor, sha256 `052f29f9…`, pillanatkép a `RUN/source_change/` alatt.
- `UnifiedCrossSectionTests` (5 teszt):
  - az alapértelmezett rekord a régi kulcssorrenddel és képlettel bitre azonos;
  - az M06 modellek bitre a szeletelő kerneljét adják;
  - a két téglalap modell egyezik, a lekerekített a stadion;
  - tartományhibán és ismeretlen modellnél nincs anyag;
  - a lapszélesség modellfüggő.
- `PriorBeadSupportTests` (6 teszt):
  - pontos rárakás → teljes fedés mindkét modellben;
  - a margónál nagyobb csúcskorlát → `UNKNOWN`, nem elutasítás;
  - részleges és hiányzó alátámasztás → elutasítás tanúval;
  - a lekerekített lapok két szomszédos sávot nem hidalnak át;
  - döntött normális és síkeltérés → zárt hiba;
  - a döntés hat esetben (rárakás, eltolás, szomszédos, rés, kereszt, semmi) azonos az M19 `_History` szabályával.

## 3. Kiindulás, izoláció, állapot

- **HEAD:** `46831e6` (`evolve-03`), tag `math-01-20` → `4d0f1f4`. Index üres, `FIVEAXIS_MACHINE_PROFILE` nincs beállítva.
- **Előzetes állapot (`RUN/preflight/state_pre.json`, 20:54 UTC): PASS.**
  - A szándékolt fájl a HEAD-del azonos volt.
  - Az új fájl nem létezett.
  - A tervezett útvonalakat a módosítás *előtt* rögzítettük a `probes/state.py`-ban.
- **Utólagos állapot (`state_post.json`, 21:25 UTC): PASS.**
  - Követett módosítás = a négy ismert `core/ui` eltérés + `deposition_process.py`.
  - A `core/` UI-n kívül csak ez az egy fájl tér el a HEAD-től.
  - Új nem követett fájl a futáson kívül csak a tesztfájl. Ez az állapotkép e riport megírása előtt készült, ezért a riport, a második megengedett új fájl, még nincs benne.
  - A korábbi 444 nem követett fájl a futáson kívül (FD-01, FD-02 és a többi bizonyíték) bájtra azonos.
  - A tanulási adatbázis, a config-v1.2 (`2247aacd…`) és a kocka STL azonos.
  - Nincs `__pycache__`.
- **Izoláció:** minden demószkript a `probes/run.sh` → `probes/run_script.py` meghajtón futott:
  - friss, üres ideiglenes munkakönyvtár, `python -I -B`;
  - írás csak a saját kimeneti könyvtárba;
  - nincs alfolyamat;
  - a `core.ui` nincs betöltve (`summary.json`).

  A meghajtó bájtra azonos az FD-02 példányával. A betöltött 55 elsőfelű forrásfájlból csak a két szándékolt fájl tér el a HEAD-től.

## 4. Bemenet: két pályaváltozat explicit 0° dőléssel

- **STL:** `tests/fixtures/proba_20x20x5.stl`, 25 réteg × 0,2 mm.
- **Szeletelő:** `core.slicer.generate_planar_segments`, a beállítások pontosan:
  - `tool_tilt_deg = 0.0` (az alapértelmezett 5° nincs használva);
  - `orientation_layers = [1]`;
  - `perimeter_placement = HALF_WIDTH_INSET_V1` (M10);
  - `alignment_policy = GEOMETRY_PRESERVING_V1`;
  - infill 20 %, első réteg 97,5 %;
  - vonalszélesség 0,4 mm, filament 1,75 mm, lépés 0,25 mm.
- **Változatok:** azonos hívás, csak a `cross_section_model` (`RECTANGULAR_V1` / `ROUNDED_RECTANGULAR_V1`) különbözik.
  - 621 szegmens, 53 257 pont.
  - xyz, normálisok és szerkezet bitre azonos; csak a `segment_id` és az E tér el.
  - E-arány rect/m06 = 1,1201983070231 (állandó).
  - E az 1. réteg végén: 40,2315 mm (rect), 35,9146 mm (m06).
- **Az ablak szerszámtengelye** minden ponton pontosan függőleges (8 darab −0,0 komponens).
- **Összevetés az FD-01 mentett pályájával** (`toolpaths_v3/cube`):
  - xyz és az m06 E bitre azonos;
  - a szerszámtengely 2 040 ponton tér el. Ez pontosan az FD-01 1. rétegének 5°-os (0,046°–5°) dőlése: 317 kerület-, 770 kitöltő- és 953 üresjárat-pont, ebből 74 a 2. rétegre vezető üresjáraton.
  - A 0° tehát valóban csak a dőlést vette ki.

## 5. Koordináta-lánc és elérhetőség

- **Lánc:** az FD-02-ével azonos.
  - Modell → tálca: `ModelPlacement.from_mesh`, csak eltolás.
  - Rétegközép → gyöngytető: z_közép + h/2 a szeletelő saját réteg-táblájából.
  - Fúvókacsúcs: TCP_TOP = gyöngytető + 0,05 mm, a PATH-BRIDGE `LOCAL_TIP_TO_BEAD_TOP_V1` szabályával.
- **Leképezés:** `evolve_layer_travel.ContourMapper` a config-v1.2 `Motion5DEngine`-en; profil-IK, határok, független FK-visszaellenőrzés.
- **Eredmény:** 9 295 / 9 295 pont leképezve.
  - Max. pozícióhiba 2,3e-14 mm, orientációhiba 0°.
  - X = 210 + x pontosan; Y ≤ 2,8e-14 mm eltéréssel; Z1 = Z2 = Z3 = 20 + csúcs-z (≤ 7,1e-15 mm).
  - Gépi tartomány: X, Y ∈ [200,2; 219,8] mm, Z ∈ [20,25; 20,45] mm.
  - A 0. réteg Z = 20,25, az 1. rétegé 20,45. Az 1. réteghez tartozó pontokon a ferde rétegváltó üresjárat miatt 109 különböző Z-állapot van.
  - Aktuátortartalék: 13,25 mm a 7 mm-es alsó határig, 279,55 mm a felsőig.
  - Az asztal nem dől (szerszámdőlés a réteghez képest 0°).
- **Követési korlát (FOLLOW):** a `deposition_path._fixed_pose_contour` mind az 58 extrudáló szegmensre `BOUNDED` (`FIXED_BED_POSE_AFFINE_BOUND_V1`).
  - Max. pozíciókorlát 3,1e-12 mm, orientációkorlát 8,1e-13°.
  - A gépállapotok bitre megegyeznek a leképezéssel.

## 6. Folytonos gépmozgás (02.7.6B)

- **Módszer:** változatlan `evolve_path.evaluate_segment` (a PATH-BRIDGE `_check_motion` hívása), `JOINT_LINEAR_5D` szabály. A geometria a két változatban közös, ezért egyszer fut, három párhuzamos szeletben.
- **Eredmény:** 9 180 / 9 180 `NO_DETECTED_VIOLATION`, mind a négy tanúsítvánnyal (`GEOMETRY_OK`, `ACTUATOR_OK`, `MECHANICS_OK`, `INTERPOLATION_CHECKED`).
- **Legkisebb tanúsított távolság-alsókorlát:**
  - 5,2188 mm (üresjárat);
  - kitöltésnél 5,2191 mm;
  - az 1. réteg kerületén 5,4187 mm.
- **Hatókör:** csak a modellezett gépi testek. Hiányzó geometria, ezért nem ellenőrzött:
  - `frame_posts`;
  - `z_carriage_1..3`;
  - `telescope_1..3`.

  Kizárt párok:
  - `build_plate`–`nozzle` (tervezett érintkezés);
  - a gerenda és a fej két szerkezeti kapcsolata.

## 7. Alátámasztás: mit jelent és mit nem

- **0. réteg:** a tálca felső lapja `FlatSupport` (`deposition_path.build_plate_support`, z = 0, ±200 mm). Minden mozgás `FULL_FOOTPRINT`.
- **1. réteg:** `PriorBeadSupport`, kizárólag a 0. réteg ugyanebben a láncban **elfogadott** 3 812 gyöngyének felső lapjaiból (z = 0,2 mm).
  - Lapszélesség: rect 0,4 mm, m06 0,2 mm.
  - Faces-sha: rect `e322f52c…`, m06 `923e27bc…`.
  - Függő, elutasított vagy nem eldöntött anyag soha nem támaszt.
- **Szabály:** `FULL_BOTTOM_FACE_COVER_V1`, a TASK-MATH-19 döntése.
  - Az alsó lapot teljes egészében le kell fedniük a támasztó lapoknak (1e-9 mm margó).
  - A részleges fedést ellenőrzött tanúpont bizonyítja.
  - Nincs hídképzés, nincs „legnagyobb alá nem támasztott fesztáv”, nincs oldalsó (lekerekített palást) támasz.
- **Csúcskorlát:** a felfújt lap ellenőrzése mindkét változatban minden elfogadott mozgáson sikeres volt. `SUPPORT_UNDER_TIP_BOUND_UNPROVEN` nem fordult elő: a korlát ~3e-12 mm, ami jóval a 1e-9 mm-es margó alatt van.
- **Eltérés a `FlatSupport` szemantikájától:** a tálcás ág a fúvókakörnyezet többletét is megköveteli a lábnyom körül. A korábbi-gyöngy szabály csak az alsó lapot és a csúcskorlátot nézi, ahogy az M19 is. Ezt a különbséget szándékosan nem találtuk ki újra; a 15. szakasz nyitott pontként sorolja fel.

**Lefedettség az 1. réteg kitöltésén** (`tables_d/fd03_covered_fraction.png`):

| | rect | m06 |
|---|---|---|
| Teljes fedés | 261 / 760 | 0 / 760 |
| Medián | 0,9585 | 0,429 |
| Min. / max. | 0,220 / 1,0 | 0,018 / 0,809 |
| Tipikus elutasított eset | egy 10,3 µm-es rés keresztezése (≈ 1 − 0,0103 / 0,247) | lapos tetők 0,2 mm, rések 0,21 mm |

**Kontroll-összevetés az m06 futáson belül:** a régi `RECTANGULAR_BEAD_V1` diagnosztika téglalap lapokkal pontosan a rect eredményt adja: 261 teljes / 499 részleges. A különbség tehát kizárólag a keresztmetszet lapszélességéből jön, nem a lánc többi részéből.

Ábra: `tables_d/fd03_support_layer1.png` (áttekintés és 1,6 × 1,6 mm-es nagyítás mindkét változatra).

## 8. Extrudálás konzisztenciája

- **Ellenőrzés:** extrudáló mozgásonként a pálya ΔE-je (az exportált kumulatív E különbsége) és a folyamatmodell ΔE-je.
  - Tűrés: tol = (|∂A/∂h|·δ·L + A·δ)/A_fil + 8·ulp(E), δ = 1e-9 mm (a folyamatmodell saját numerikus margója).
  - ∂A/∂h = w a téglalapnál, w − 2h + πh/2 a lekerekítettnél.
  - Az ellenőrzés modell-egyezést is megkövetel.
- **Eredmény:**
  - rect: 4 389 / 4 389 konzisztens. Max. \|ΔE\| eltérés 5,97e-15 mm (rel. 7,3e-13), tűrés 6,7e-11…7,5e-11 mm.
  - m06: 4 128 / 4 128 konzisztens. Max. 3,18e-15 mm (rel. 4,3e-13), tűrés 5,6e-11…6,2e-11 mm.
  - Pontosan nulla eltérés egyik változatban sincs: a kumulatív E különbsége más kerekítési sorrend. Az arány |ΔE|/tűrés legfeljebb ~1e-4.
- **A nem becsült mozgások:** az alátámasztás miatt elutasított 499 (rect) és 760 (m06) mozgásnál a folyamatmodell nem ad térfogatot. Ezeken az E-tengely nincs kiértékelve; a verdiktet nem az E adja.
- **Üresjárat:** a gépi E a legutóbbi értéken marad (`travel_e_held = true`).
- **Összegek:**

  | | rect | m06 |
  |---|---|---|
  | Pálya-E a 0–1. réteg végén | 40,2315 mm | 35,9146 mm |
  | Elfogadott mozgásokra lekötött E | 36,1259 mm | 30,3326 mm |

- **Régi szemantika (diagnosztika):** a `RECTANGULAR_BEAD_V1` / pálya ΔE arány
  - rect: 1 ± 7e-13;
  - m06: 1,1201983070 (max. 8,9e-4 mm mozgásonként).

  Ábra: `tables_d/fd03_extrusion.png`.

## 9. Ütközés és hatókör

- **Munkadarab:** `deposition_geometry.WorkpieceModel.check_segment`, `RECTANGULAR_PRIOR_BEADS_V2_NOZZLE_ABOVE_TIP` és `NOZZLE_ABOVE_TIP_CLIP_V1` modellel.
  - A fúvókacsúcs, a fúvóka (a csúcsnál levágva), a fűtőblokk és a fejburkolat söprését vizsgálja **minden** korábbi tervezett gyöngy ellen, elfogadott vagy sem. Ez konzervatív bővített halmaz, hiszen a terv kinyomtatja őket.
  - A gyöngy w × h téglatest, ami az M06 stadion burka. Az m06 változatra tehát szintén konzervatív.
- **Eredmény mindkét változatban:**
  - 1 `NO_PRIOR_MATERIAL` (a legelső mozgás);
  - 9 071 `STATIONARY_PLATE_SWEEP_DISJOINT`;
  - 108 `TRANSLATING_PLATE_SWEEP_DISJOINT` (rétegváltás);
  - nincs ütközés és nincs nem eldöntött eset.
- **Gépi ütközés:** a 6. szakasz szerint, a modellezett testekre.
- **Nem modellezett:**
  - a gyöngy valódi alakja (terülés, összeolvadás);
  - hőtágulás;
  - a hiányzó gépi testek (6. szakasz).

## 10. Elfogadott, elutasított, nem eldöntött – rétegenként és típusonként

| Változat | Réteg | Típus | ACCEPTED | REJECTED | UNRESOLVED | Ok |
|---|---|---|---|---|---|---|
| rect | 0. | kerület | 316 | 0 | 0 | – |
| rect | 0. | kitöltés | 3 496 | 0 | 0 | – |
| rect | 0. | üresjárat | 3 423 | 0 | 0 | – |
| rect | 1. | kerület | 316 | 0 | 0 | – |
| rect | 1. | kitöltés | 261 | 499 | 0 | `SUPPORT_PARTIAL_SUPPORT` |
| rect | 1. | üresjárat | 869 | 0 | 0 | – |
| m06 | 0. | kerület | 316 | 0 | 0 | – |
| m06 | 0. | kitöltés | 3 496 | 0 | 0 | – |
| m06 | 0. | üresjárat | 3 423 | 0 | 0 | – |
| m06 | 1. | kerület | 316 | 0 | 0 | – |
| m06 | 1. | kitöltés | 0 | 760 | 0 | `SUPPORT_PARTIAL_SUPPORT` |
| m06 | 1. | üresjárat | 869 | 0 | 0 | – |

- **Keresztábra (rect → m06):** 261 kitöltő mozgás rect-ben elfogadott, m06-ban elutasított; a többi mozgás verdiktje azonos.
- **Időrend:**
  - Az első nem elfogadott mozgás mindkét változatban a 7736-os, az 1. réteg első kitöltő mozgása.
  - Az ezt követő mozgások verdiktje egyedi érvényű. A munkadarab-halmaz minden tervezett gyöngyöt tartalmaz, a támasztó halmaz csak az elfogadottakat; a `moves_chain.csv.gz` `after_first_non_accepted` oszlopa jelöli őket.
  - Egy valódi gyártási terv csak a 7 736 mozgásos előtagot tekinthetné egybefüggően igazoltnak.
- **Táblák és ábrák:**
  - `tables_d/verdict_summary.csv`;
  - `tables_d/moves_verdicts_L0_L1.csv.gz` (mozgásonként mindkét változat);
  - `tables_d/points_machine_L0_L1.csv.gz` (pontonként tálca-, gyöngytető-, TCP_TOP- és gépi koordináták, valamint mindkét E);
  - `tables_d/fd03_verdicts.png`;
  - `tables_d/fd03_machine_trace.png`.

## 11. Az M19 újrahasznosításának vizsgálata

- **Mit használtunk újra:** az M19 `FULL_BOTTOM_FACE_COVER_V1` döntési eljárását, a saját segédfüggvényeivel (`_subtract`, `_width`, `_area`, `_outside_all`), lusta importtal.
  - Hat esetben a `PriorBeadSupport` döntése egyezik az M19 `_History` döntésével (új teszt).
  - Az M19 modul bájtra változatlan.
- **Mit nem kötöttünk be, és miért:**
  - A `deposition_path.evaluate_deposition_path` (PATH-BRIDGE) `GeometryContext`-je csak `FlatSupport`-ot fogad, a `_scope_estimates` pedig előre számolt.
  - A korábbi-gyöngy alátámasztás bekötése a PATH-BRIDGE útvonalba a `deposition_path` módosítását igényelné. Ez megváltoztatná az EVOLVE-03, a M17 és a PATH-POST bemeneti szerződését, ami nem minimális változtatás.
  - A demó ezért a láncot saját szondában (`probes/chain.py`) építi fel, kizárólag nyilvános és meglévő függvényekből.
- **Belső függőség:** a `PriorBeadSupport.cover` az M19 privát (`_`-os) segédfüggvényeit hívja. Ha az M19 ezeket átnevezi, az új teszt jelez.

## 12. Számítási költség

Faliórás idők (`RUN/cost.csv`), a felváltott futások nélkül. A terhelés (loadavg) 3–8 között volt, így az idők tájékoztató jellegűek.

| Futás | Idő | Belső bontás |
|---|---|---|
| `toolpath` (két változat) | 9,4 s | generálás 2,5 + 2,1 s |
| `map` | 51,0 s | IK 43,6 s / 9 295 pont ≈ 4,7 ms/pont |
| `motion_c0..c2` (párhuzamosan) | 3 × ~194 s | 571,5 s értékelés / 9 180 mozgás = 62,2 ms/mozgás |
| `chain_rect` | 63,7 s | követés 17,0; munkadarab 23,8 (0.) + 6,7 (1.); támasz építése 0,71; folyamat 0,34 (0.) + 4,17 (1.); régi diagnosztika 0,22 + 4,03 |
| `chain_m06` | 61,1 s | ugyanaz, folyamat az 1. rétegen 2,19 s |
| `tables_d` | 13,7 s | táblák 4,6; ábrák 5,3 |
| `golden_pre_c` / `golden_post` | 2,5 / 3,9 s | – |
| célzott tesztek előtte / utána | 91,9 / 91,9 s | – |
| új tesztmodul | 1,3 s | – |

- **Összesen:** a demó számítása kb. 789 s, a tesztekkel kb. 973 s futásidő-összeg. Az előzetes és az utólagos állapotkép között 31 perc telt el, a szkriptírással együtt; a mozgásellenőrzés három szelete párhuzamosan futott.
- **A fő költség a folytonos gépmozgás-ellenőrzés:** a demószámítás ~74 %-a (582 / 789 s).
- **A korábbi-gyöngy alátámasztás olcsó:**
  - a 3 812 lapos támasz felépítése 0,7 s;
  - az 1. réteg folyamat- és alátámasztás-döntése mozgásonként 3,9 ms (rect) és 2,0 ms (m06).

## 13. Tesztek (csak célzott)

- **Futtató:** `scripts/run_tests.py --select …`, előtte (`RUN/tests_pre`) és utána (`RUN/tests_post`).
- **Kiválasztás:**
  - `test_path_bridge_01b`;
  - `test_nonplanar_deposition`;
  - `test_nonplanar_motion`;
  - `test_nonplanar_profile_context`;
  - `test_model_identity`;
  - `test_global_route`;
  - `test_extrusion_math`;
  - a `learning` alól: `test_evolve_deposition`, `test_path_post`.
- **Eredmény:**

  | Suite | Előtte | Utána |
  |---|---|---|
  | pipeline | `SUBSET_COMPLETED`, 7 csomagoló, 131 egyedi gyermekteszt, 0 kihagyás, mind OK | ugyanez |
  | learning | `SUBSET_COMPLETED`, 24 teszt, mind OK | ugyanez |

  A gyermek-azonosítók hash-e (`expected_ids_sha256`) és a learning-azonosítók előtte és utána azonosak.
- **Új modul:** `core.slicing.test_deposition_support`, 11 / 11 OK, 0 kihagyás (`RUN/unit`, izolált, aktív forrás).
- **Teljes regresszió nem futott, ezért nem PASS.**
  - A `core/slicing` tesztjei csak a befagyasztott azonosítójú tükör-csomagolón (`tests/test_path_bridge_01b.py`) keresztül futnak.
  - Új tesztmetódus a meglévő fájlokban eltörné a csomagolót, ezért az új tesztek külön fájlba kerültek.
  - Ez a fájl egyelőre egyik regisztrált suite-nak sem része (15. szakasz).

## 14. Futások és pontos parancsok (a repó gyökeréből)

Felváltott futások (`runs.csv` → `superseded_by`):
- `golden_pre`: a kimeneti könyvtár nem lett átadva, kilépés 1;
- `golden_pre_b`: relatív út az ideiglenes munkakönyvtárhoz képest, kilépés 1;
- `tables`, `tables_b`, `tables_c`: azonos táblák, csak az előnézetek elrendezése volt hibás. A `tables_b` javítása elgépelt parancs miatt nem futott le.

Minden más futás kilépési kódja 0.

```sh
RUN=headless_results/functional_demo_03/run_20261205T2053Z_two_layer
.venv-dev/bin/python -I -B $RUN/probes/state.py pre  $RUN/preflight/state_pre.json
# tesztek előtte / utána (env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0)
.venv-dev/bin/python -I -B scripts/run_tests.py --select tests/test_path_bridge_01b.py \
  --select tests/test_nonplanar_deposition.py --select tests/test_nonplanar_motion.py \
  --select tests/test_nonplanar_profile_context.py --select tests/test_model_identity.py \
  --select tests/test_global_route.py --select tests/test_extrusion_math.py \
  --select versions/v2.0.12/source/core/learning/test_evolve_deposition.py \
  --select versions/v2.0.12/source/core/learning/test_path_post.py --out $RUN/tests_pre   # ill. tests_post
$RUN/probes/run.sh script golden_pre_c $RUN/probes/golden_process.py $RUN/golden_pre_c
# --- forrásmódosítás: deposition_process.py + test_deposition_support.py ---
$RUN/probes/run.sh script golden_post $RUN/probes/golden_process.py $RUN/golden_post
$RUN/probes/run.sh script toolpath $RUN/probes/toolpath.py $RUN/toolpath
$RUN/probes/run.sh script map $RUN/probes/map_points.py $RUN/map toolpath
$RUN/probes/run.sh script motion_c0 $RUN/probes/motion.py $RUN/motion_c0 toolpath map 0 3   # c1, c2 ugyanígy
$RUN/probes/run.sh script chain_rect $RUN/probes/chain.py $RUN/chain_rect toolpath map rect motion_c0,motion_c1,motion_c2
$RUN/probes/run.sh script chain_m06  $RUN/probes/chain.py $RUN/chain_m06  toolpath map m06  motion_c0,motion_c1,motion_c2
$RUN/probes/run.sh script unit $RUN/probes/run_unit.py $RUN/unit core.slicing.test_deposition_support
$RUN/probes/run.sh script tables_d $RUN/probes/tables.py $RUN/tables_d toolpath map chain_rect chain_m06
.venv-dev/bin/python -I -B $RUN/probes/state.py post $RUN/preflight/state_post.json
.venv-dev/bin/python -I -B $RUN/probes/finalize.py
```

## 15. Korlátok, kockázatok, nyitott döntések

1. **Hídképzés / alátámasztási szabály (felhasználói döntés).** A jelenlegi `FULL_BOTTOM_FACE_COVER_V1` mellett:
   - a 97,5 %-os első réteg 10,3 µm-es rései a téglalap modellben az 1. réteg kitöltésének kétharmadát elutasítják;
   - az M06 lekerekített modellben merőleges kitöltés soha nem fogadható el (0,2 mm-es lapos tető kontra ~0,25 mm-es mozgáshossz).

   Lehetséges irányok, egyik sincs megvalósítva:
   - bizonyított „legnagyobb alá nem támasztott fesztáv” szabály;
   - a lekerekített palást mint támasz;
   - 100 %-os első réteg vagy rövidebb lépés.

   Mindegyik modellezési döntés, nem hibajavítás.
2. **M19/M20 következetlenség, amit eddig a validáció kizárt.** Az M19/M20 lánc a `ProcessParams`-t identitásként tárolja, de az E-t a saját `DepositionPolicy.cross_section_model`-jéből számolja. Mivel a `ProcessParams` most elfogad M06 neveket, elvben összeállítható:
   - eltérő `ProcessParams.cross_section_model` (pl. `ROUNDED_RECTANGULAR_V1`);
   - és `DepositionPolicy.cross_section_model` (`RECTANGULAR_V1`).

   Ezt eddig a validáció elutasította. Az M20 saját őre (`UNSUPPORTED_CROSS_SECTION`) csak a policy modelljét nézi. Javaslat: egy őr, ami a két mezőt egyezésre kényszeríti. Nem tettük meg, mert az M19/M20 módosítása nem volt szükséges ehhez a demóhoz.
3. **Azonossági hash-ek.** A `deposition_path._algorithm_hashes` a `deposition_process.py` fájl-hashét is tartalmazza, így a `deposition_algorithm_sha256` megváltozott. Következmények:
   - a módosítás előtt készült PATH-BRIDGE-tervek, EVOLVE-03-, M17- és PATH-POST-identitások most elavultnak minősülnek;
   - zárt hiba, nem csendes újrahasználat (`deposition_path.py:710`, `evolve_deposition.py:267`);
   - a korábbi bizonyítékfájlok változatlanok, csak rögzítik a régi hash-t.
4. **Az új tesztfájl regisztrálása** (a tesztazonosító-nyilvántartásba vagy egy csomagolóba) felhasználói döntés. Addig a fájl csak közvetlenül futtatható.
5. **A fúvókakörnyezet többlete** a korábbi-gyöngy szabályban nincs benne (7. szakasz).
6. **Modellszint:**
   - a gyöngy alakja idealizált;
   - nincs időtörvény;
   - a gépi hatókör hiányos (6. szakasz).

   Fizikai minősítés `NOT_QUALIFIED`, gyártásra `NOT_READY`.
7. **Nem történt:** teljes regresszió (nem PASS), G-code, gépmozgatás, commit. Minden változás nem commitolt munkafa-állapot.

## 16. Kimenetek (`RUN/`)

- **`preflight/`:** `state_pre.json`, `state_post.json`.
- **`source_change/`:** `deposition_process.diff`, `record.json`, `test_deposition_support.py.snapshot`.
- **`golden_pre_c/`, `golden_post/`:** az alapértelmezett és a „szándékosan változó” arany-rekord.
- **`toolpath/`:** a két változat CSV.gz / npz fájljai és `toolpath.json`.
- **`map/`:** `points.npz`, `mapping.json`.
- **`motion_c0..c2/`:** `moves_motion.csv.gz`, `motion.json`.
- **`chain_rect/`, `chain_m06/`:** `moves_chain.csv.gz` (40 oszlop), `chain.json`, `support_layer1.json`, `faces_layer1.npz`.
- **`tables_d/`:** a 10. szakasz táblái és 5 előnézet (`fd03_verdicts.png`, `fd03_support_layer1.png`, `fd03_covered_fraction.png`, `fd03_extrusion.png`, `fd03_machine_trace.png`).
- **`tests_pre/`, `tests_post/`, `unit/`:** a tesztek bizonyítékai.
- **Összesítők:** `runs.csv`, `cost.csv`, `summary.json`, `checksums.sha256`.
- **`probes/`:** a demó szkriptjei és a meghajtó.
