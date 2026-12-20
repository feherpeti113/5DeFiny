# TASK-MATH-16 · Geometriai és ütközési kernelek

**Állapot:**

- `VERIFIED`, élő integrációval (G0–G3, 2026-11-29).
- **Fejlesztés:** a lerakott anyag broad phase-e lett gyorsabb, változatlan
  eredménnyel.
- **Az M09 elhalasztott G3-ja** motor-oldalon friss bizonyítékkal lezárult.
- Nincs commit és tag, nem `VERSIONED`. A fizikai állapot `NOT_QUALIFIED`.

**Eredmény röviden:**

- **Egyetlen, korlátozott, bizonyított fejlesztés:** `MATERIAL_CANDIDATE_INDEX_V1` a
  [collision.py](../../versions/v2.0.12/source/core/machine/collision.py)-ban.
  - **A probléma:** a `CollisionWorld._material_index` minden pózmintánál, cellánként
    Pythonban építi újra a lerakott anyag térbeli hash-ét. Ez profilozva a kiértékelő
    futásidejének 55%-a.
  - **Mennyi cellát ad vissza valójában a lekérdezés:** a jóváhagyott `config-v1.2`
    profilon átlagosan 0-t a pózonként felépített 129–382-ből; legacy profilon 345-ből
    62-t.
  - **Az új index működése:**
    - Vektorizált jelöltszűrést végez, bizonyított kerekítési korláttal kiszélesített
      AABB-kkel.
    - A jelöltekre a **változatlan referenciakódot** futtatja (cella és bucket-teszt).
    - Ugyanazokat a cellákat, ugyanazokkal az értékekkel és sorrendben adja vissza, mint
      a referencia.
  - **Alapértelmezés:** az új index az élő alapértelmezés. A referencia
    (`SPATIAL_HASH_V0`) elérhető marad.
  - **Változatlan:** a `world_fingerprint` és a kiértékelő cache-kulcsai.
- **Bizonyíték:**
  - 7 új célzott teszt;
  - a kiértékelő mindkét profilon bitre azonos eredményt ad;
  - 1,2–2× gyorsulás;
  - a tanúsított mozgáskorlátok forrásai bitre változatlanok.
- **Nagy motor-regresszió** (egyszer, a végleges forráson):

  | Készlet | Tesztek | Eredmény | Idő |
  |---|---:|---|---:|
  | pipeline | 174 | OK | 190,4 s |
  | machine | 325 | OK | 583,6 s |
  | learning | 133 | OK | 68,0 s |

  Összesen 0 kihagyás, 0 hiba, 852 s, kilépési kód 0.
  - Mind a 17 MATH-tesztfájl burkolója lefutott (M01–M16 és M11B); mögöttük 260
    tesztmetódus van.
  - GUI/render: `NOT_RUN`, indoklással (lásd G3).

## GATE-0 · Rögzítés és audit

### Kiinduló állapot

- **VERSION:** `2.0.12`.
- **HEAD:** `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e` (`math-01-08`), ág `evolve-03`.
- **Munkafa:** az M09–M15 és az M11B munka commitolatlanul érintetlen. Nincs reset,
  stash vagy staging.
- **Aktív profil:** `legacy`, mert a `FIVEAXIS_MACHINE_PROFILE` nincs beállítva.
- **Valós import:** `versions/v2.0.12/source/core/machine/collision.py`.
- **Rögzítve:**
  - [state_pre.txt](../../headless_results/task_math_16/state_pre.txt): git állapot,
    profil, `world_fingerprint` (legacy `6d8f4e74…`, `config-v1.2` `66edf433…`);
  - [manifest_pre.txt](../../headless_results/task_math_16/manifest_pre.txt): 216
    forrás-, teszt-, szkript- és config-hash.

### `config-v1.2` és Z-datum

- **Hash:** `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668`
  (változatlan).
- **Számszerű ellenőrzés:**
  - csukló-határ +7 mm;
  - Z = 7 mm-nél a vízszintes lemezfelső világ-Z-je −13,000 mm, Z = 20 mm-nél 0;
  - a normális menti eltolás 20°-nál 19,99999999999999 mm.
- **Állapot:** **numerikusan konzisztens**, nem fizikai datum-validáció. A config
  `world_frame` értéke `UNKNOWN_UNVERIFIED`.
- **Ismeretlen marad:** a fizikai geometria hiányai, az asztal XY/yaw-ja dőléskor és a
  teleszkóphatárok.

### Kernel-leltár

| Kernel (forráshely) | Szerep | Audit-megállapítás |
|---|---|---|
| `collision.Aabb` (:41), `MaterialSpatialIndex` (:148) | anyag broad phase (hash) | Helyes, de a `_material_index` (:346) **pózonként és mintánként újraépíti**. Ez a fő szűk keresztmetszet. |
| `collision._triangle_intersects_aabb` (:428) | SAT, ±1e-9 | Egzakt narrow phase, nem változik |
| `collision._mesh_contact_volume` (:492) | jövőbeli STL, minden háromszög | Nincs broad phase, de csak a GUI hívja, diagnosztikai célra. Nem választottam. |
| `collision.check_motion` (:644) | mintavételezett mozgás | **Nem tanúsított**, nem változik |
| `machine_geometry.triangles_intersect` / `triangle_distances` (:525/:602), `_pair_distance` (:914) | regiszter: háromszög-AABB broad phase + egzakt távolság | Már jól szűr. Nem változik. |
| `boundary_search.box_distance` (:211) és `motion_transition.box_distance_fast` / `_overlap_fast` (:217/:231) | OBB-távolság | Duplikáció (gyors változat). A tanúsítványok használják, ezért nem változik. |
| `motion_bound` `GEOM_BOUND_V2` (:71), `motion_5d_bound` `GEOM_BOUND_5D` | tanúsított intervallumkorlátok | Érintetlen; a hash egyezik |
| `deposition_geometry` (:31/:171) | `MaterialSpatialIndex`-et használ | Érintetlen; a referencia-osztály változatlan |
| `path_point_evaluator.material_influence_radius` (:316) | anyag-előszűrés sugara | Változatlanul érvényes, mert a lekérdezés eredménye azonos |

**Profilozás** (kiértékelő, `config-v1.2`, 20×20×2 mm-es doboz, 2566 pont, `check_motion`):

- Az összidő 247,6 s, ebből a `_material_index` 135 s.
- 1,37 millió `add_cell`-hívás volt: 4348 póz × ~315 cella.

**Visszaadott cellák aránya** (60 mm-es doboz, 40 szegmens):

- `config-v1.2`: 129, illetve 382 indexelt cellából átlagosan 0. A fejdoboz alja 10 mm-rel
  a csúcs fölött van, a lekérdezés csak egy cellával bővít.
- legacy: 345-ből 62.

**Kiválasztás:** ez az egy fejlesztés, mert mért és bizonyítható. Nem választottam:

- a `_mesh_contact_volume`-ot, mert csak a GUI hívja;
- az ismételt `solve_radial_pose`-t (~11 megoldás mintánként, ugyanarra a pózra; most
  ez a legnagyobb maradék költség). Ehhez a kinematikát kellene módosítani, ez jövőbeli
  jelölt.
- az OBB-duplikációt, mert tanúsítványokat érintene.

Küszöbök, kontakt-szemantika, kizárt párok, interpolációs törvény, gépi határok és
tűrések nem változtak.

## GATE-1 · Implementáció: `MATERIAL_CANDIDATE_INDEX_V1`

**Szerződés:**

- `MaterialCandidateIndex.query(volume)` ugyanazokat a `MaterialCell`-objektumokat adja,
  ugyanazokkal az értékekkel, címkékkel és sorrendben (index szerint növekvő), mint egy
  azonos cellákból épített `MaterialSpatialIndex.query(volume)`.
- **Tartomány és egységek:**
  - a mozgások lemez-lokális koordinátái mm-ben;
  - a világkeret a `BuildPlateTransform`-é;
  - a bucket mérete `spatial_cell_mm`.

**Bizonyítás (vázlat, a docstringben teljes):**

1. **Bucket-ekvivalencia.**
   - A referencia egy cellát akkor ad vissza, ha valamelyik bucketje közös a
     `volume.expanded(cs)` bucketjeivel.
   - Egész intervallumoknál ez pontosan akkor teljesül, ha minden tengelyen
     `lo_c ≤ hi_q` és `hi_c ≥ lo_q`.
   - Az új index ugyanezt a tesztet a **referencia-kifejezésekkel** számolt cellán futtatja
     (`np.floor(min/cs).astype(int)`).
2. **Teljes jelöltkészlet.**
   - A jelöltszűréshez a cellák világ-AABB-jét egyszerre számolom: egy halmozott
     `(N,2,3) @ Bᵀ` szorzás.
   - Minden határt kiszélesítek: `δ = 2⁻⁴⁶·(|r| + |l|·|B|ᵀ) + 2⁻¹⁰⁰⁰`.
   - Az `r + l·Bᵀ` bármely kiértékelési sorrendje (FMA-val vagy anélkül) legfeljebb
     `γ₄·(|r| + |l|·|B|ᵀ)`-ra van a pontos értéktől, ahol `γ₄ ≈ 4·2⁻⁵³`. A halmozott és a
     cellánkénti eredmény különbsége tehát legfeljebb `2γ₄·skála`, ami tizenhatszor kisebb,
     mint δ.
   - Az IEEE-kivonás, az osztás és a floor monoton, ezért a kiszélesített jelölt-tartomány
     tartalmazza a pontos cella tartományát. Minden cella, amelyet a referencia visszaad,
     jelölt.
   - Ez **platformfüggetlen**: nem feltételezi, hogy a halmozott és a cellánkénti szorzás
     bitre egyezik. Ez a platformon egyébként sem igaz: a kötegelt 2D matmul 46 020-ból
     845 párban ulp-szinten eltér.
3. **Pontos jelöltek.**
   - Minden jelölt celláját a változatlan referencia számolja ki
     (`transform.local_to_world` a mozgásra, `Aabb.from_points`, padding), és az
     eredményt eltárolja.
   - A végső döntést a pontos bucket-teszt hozza.

**Feltevések:**

- IEEE binary64, kerekítés a legközelebbire.
- A koordináta/`cs` hányados az egész tartományon belül van (|x/cs| < 2⁶³), ugyanúgy,
  mint a referenciánál.

**Hibakezelés:**

- **Nem véges geometria:** a referencia `ValueError`-ja jön, ugyanazzal az üzenettel. A
  hibát az első nem véges cella referencia-számítása váltja ki.
- **Szabálytalan alakú pontsor:** azonnal pontos számítás, a referencia hibáival.
- **Ismeretlen kernelnév:** `ValueError`.

**Kiválasztás és fingerprint:**

- `CollisionWorld.material_index_kernel` **osztályattribútum, nem dataclass-mező**. Így
  a `world_fingerprint` és a kiértékelő cache-kulcsai bitre változatlanok; mindkét
  profilra ellenőrizve.
- Alapértéke `MATERIAL_INDEX_CANDIDATE`.
- A referencia példányon vagy osztályon `MATERIAL_INDEX_REFERENCE`-re állítható.
- A cache-kulcs tartalmazza a kernelnevet.
- Az inkrementális cache (GUI: azonos transzformáció, növekvő szegmenslista) változatlan
  logikával működik.

**Tényleges hívók:**

- `CollisionWorld.check_pose` / `check_motion` → `path_point_evaluator._check_collisions`;
- `meshpoint_limits`;
- `workspace_map`;
- a GUI `main_window` (az eredmény azonos, a GUI kódja nem változott).

A `deposition_geometry` továbbra is a referencia `MaterialSpatialIndex`-et használja.

**Pillanatnyi kontra folytonos:**

- A kernel csak a pózonkénti (pillanatnyi) anyag-ütközés broad phase-e.
- A `check_motion` mintavételezett és nem tanúsított, ahogy eddig.
- A `JOINT_LINEAR_5D` és a `POSE_LINEAR_5D` külön törvény maradt.
- A `GEOM_BOUND_V2` és a `motion_5d_bound` tanúsítványai és forrásai érintetlenek (hash
  egyezik): `motion_bound.py` `a786321d…`, `motion_5d_bound.py` `ab096f66…`,
  `motion_5d.py` `ad97992c…`, `motion_transition.py` `d2b8e151…`.

**Az M12–M15 tényleges fogyasztói:** importot keresve egyetlen élő motormodul sem
importálja őket. Az egyetlen import az M15 → M14 diagnosztika, ami kernelen belüli.
Állapotuk:

- M12 heurisztika, nem korlát.
- M13 csak pozíciós húrtűrés. A körív libm-feltevése és a `CALLER_ASSERTED` →
  `CONDITIONAL` biztonsági célra feltételes marad.
- M14 pontbeli derivált.
- M15 = a joint-lineáris gradiens.

Csak azért, hogy integráltnak lehessen jelölni, egyiket sem kötöttem be.

**Változatlan:**

- M11B `GEOMETRY_PRESERVING_V1` alapértelmezés, explicit legacy;
- M10 `BOUNDARY_V0` alapértelmezés, opt-in inset;
- M06 egzakt extrudálás, travel E, M07 varrat, M08/M09 szerződések;
- profil, kinematika, GUI/render.

A depozíciónál nincs általános állítás a fizikai bead-térfogatról vagy a támaszról.

## GATE-2 · Független, célzott ellenőrzés

[test_material_candidate_index.py](../../tests/test_material_candidate_index.py), 7 teszt:

| Teszt | Mit ellenőriz |
|---|---|
| `test_query_identical_on_random_and_adversarial_sets` | Két profil, 3 póz (0° / 7° / 19°), cellaméret 4 és 1 mm. Fixture-ök: véletlen, bucket-határra igazított, nagy/eltolt koordináták (1e5 mm), nulla hosszú mozgások. Lekérdezések: cella-, többcellás és nulla méretű dobozok. Több mint 400 lekérdezés; a referencia és az új index celláinak bájtjai, címkéi és sorrendje azonos. |
| `test_single_points_support_and_irregular` | Pontcellák és támaszpontok a nem cache-elt úton |
| `test_check_pose_contacts_touching_and_clearance` | Szabad, érintő (lapérintés → ütközés), 1e-9 mm-rel alatta, átható, közel párhuzamos, véletlen: azonos kontaktusok, `minimum_distance_mm` és állapot |
| `test_check_motion_interior_collision_and_reverse` | Belső ütközés szabad végpontokkal, előre és visszafelé: azonos eredmény, és mindkét kernel jelzi |
| `test_incremental_cache_and_profiles` | GUI-szerű növekvő szegmenslista azonos transzformációval, két profil; a `world_fingerprint` megegyezik a változtatás előttivel |
| `test_nonfinite_and_unknown_kernel` | Azonos `ValueError`-üzenet; ismeretlen kernel → hiba |
| `test_evaluator_path_identical` | `PathPointEvaluator` póz és mozgás mindkét profilon: státusz, távolság, minták, ütközés-fajták, cache-kulcs azonos |

**Kiértékelő, teljes pálya** ([evidence.json](../../headless_results/task_math_16/evidence.json)):

- Fixture: 60×60×2 mm-es doboz, az első 15 szegmens, 530 pont, `check_motion`.
- A mezőnkénti eredmény mindkét profilon **azonos**.

| Profil | Referencia (s) | Új index (s) | Indexelt cella | Pontosan felépített cella |
|---|---:|---:|---:|---:|
| legacy | 17,2 | 14,4 | 77 633 | 25 917 |
| `config-v1.2` | 24,7 | 15,7 | 99 951 | 0 |

- Egy korábbi, hosszabb mérésen (40 szegmens, 1305 pont, szintén azonos eredmény):
  legacy 65,6 → 51,2 s, `config-v1.2` 80,4 → 41,2 s.
- Az időmérés tájékoztató jellegű: egy-egy futás, háttérterheléssel.

**Osztályozási eltérés:** nincs. Egyetlen vizsgált esetben sem változott a besorolás,
így biztonsági visszalépés sincs.

**A tanúsítványok feltételei:**

- A `GEOM_BOUND_V2` és a `motion_5d_bound` érintetlen; feltevéseik a korábbiak.
- Az új index bizonyítása az IEEE binary64 feltevésén áll.
- Az ismeretlen vagy érvénytelen bemenet a referencia hibájával áll le.

## GATE-3 · Nagy motor-regresszió

**Parancs (egyszer, a végleges forráson, 2026-11-29 14:50:45 → 15:04:58 UTC):**

```sh
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning
```

**Eredmények:**

| Készlet | Tesztek | Eredmény | Idő |
|---|---:|---|---:|
| pipeline | 174 | OK | 190,4 s |
| machine | 325 | OK | 583,6 s |
| learning | 133 | OK | 68,0 s |

- Összesen 632 teszt, **0 kihagyás, 0 hiba**, kilépési kód 0, valós idő 852,4 s.
- A teljes napló: [regression.log](../../headless_results/task_math_16/regression.log)
  (sha256 `a6a1a50e…`).
- Az összesítő: [regression_summary.json](../../headless_results/task_math_16/regression_summary.json),
  a `task_math_16.py coverage` parancs állítja elő.

**MATH-lefedettség a pipeline discovery-ben.** Minden fájl egy burkolóteszttel fut, friss
interpreterben, a teljes fájl tesztjeivel. A burkolók mögötti tesztek számát AST-alapon,
újrafuttatás nélkül számoltam meg.

| Feladat | Tesztfájl | Tesztek a burkoló mögött | Napló |
|---|---|---:|---|
| M01 | `test_planar_layer_height.py` | 14 | ok |
| M02 | `test_planar_contour_topology.py` | 28 | ok |
| M03 | `test_model_identity.py` | 29 | ok |
| M04 | `test_slice_cache_identity.py` | 18 | ok |
| M05 | `test_planar_infill.py` | 22 | ok |
| M06 | `test_extrusion_math.py` | 14 | ok |
| M07 | `test_seam_selection.py` | 14 | ok |
| M08 | `test_triangle_index.py` | 14 | ok |
| M09 | `test_point_grid.py`: szubnormális `r²` javítás, explicit legacy/`exhaustive` visszaesés, diszpécser-küszöb | 16 | ok |
| M10 | `test_perimeter_offset.py` | 16 | ok |
| M11 | `test_layer_alignment.py` | 16 | ok |
| M11B | `test_geometry_preserving_alignment.py`: új alapértelmezés, explicit legacy | 10 | ok |
| M12 | `test_adaptive_integration.py` | 12 | ok |
| M13 | `test_path_subdivision.py` | 12 | ok |
| M14 | `test_kinematic_jacobian.py` | 9 | ok |
| M15 | `test_orientation_interpolation.py` | 9 | ok |
| M16 | `test_material_candidate_index.py` | 7 | ok |

- A `core/slicing` deposition-tesztek a `tests/test_path_bridge_01b.py`-on át futnak; ez
  a pipeline része.
- A pipeline tesztszáma 174 = a MATH-08 utáni 165 + 9 új burkoló (M09–M16, M11B). A
  machine (325) és a learning (133) azonos a MATH-08 utáni számmal.
- Duplikált futás nem volt: a 7 új tesztet egyszer, közvetlenül futtattam a végleges
  forráson (7 OK, kilépési kód 0), a regresszióban pedig a burkolójuk futott.
- A korábbi tesztfixture-ök nem változtak.

**`NOT_RUN`, indoklással (nem PASS):**

- **`gui` (84 teszt).**
  - A GUI-kód nem változott.
  - A GUI a `check_pose`-on át az új indexet használja, de az eredmény bizonyítottan
    azonos.
  - Az egyetlen ütközési GUI-teszt (`test_machine_profile_gui`) a `world_fingerprint`-et
    ellenőrzi; ennek egyezését az új teszt mindkét profilon igazolja.
- **`render` (6 teszt):** érintetlen.
- **A régi M09-benchmark és a historikus ütközéstérképek:** nem futottak újra.

**Az M09 lezárása:**

- A friss futás a mostani forráson lefedi az M09 G3-ban függőben hagyott motor-oldali
  szerződéseket:
  - az M01–08 célzott fájlok;
  - a pipeline, machine és learning csomag;
  - az M09 szubnormális javítása;
  - a legacy/`exhaustive` visszaesés;
  - az M11B alapértelmezés.
- Az M09 állapota: `PARTIAL` → `VERIFIED` (motor).
- Az eredeti G3-tervben szereplő gui/render csomag `NOT_RUN` maradt. Ezeket utólag nem
  jelölöm PASS-nak.

**Manifestek:**

- [manifest_pre.txt](../../headless_results/task_math_16/manifest_pre.txt) →
  [manifest_post.txt](../../headless_results/task_math_16/manifest_post.txt) (a
  regresszió előtt). Pontosan 3 fájl változott:
  - `core/machine/collision.py`: `e8c7c27e…` → `dcb5c3df…`;
  - `tests/test_material_candidate_index.py` (új);
  - `scripts/task_math_16.py` (a váz lecserélve).
- [manifest_final.txt](../../headless_results/task_math_16/manifest_final.txt): a
  regresszió után csak a `scripts/task_math_16.py` változott (a `coverage` parancs
  miatt), és ez nem tesztelt forrás.
- `git diff --check`: kilépési kód 0. Az új fájlokban nincs sorvégi szóköz.

**Hash-ek (sha256):**

| Fájl | sha256 |
|---|---|
| `core/machine/collision.py` | `dcb5c3df2965e0af66c271ca863982f1db39fec9f878420c795bc7e9cbad530c` |
| `tests/test_material_candidate_index.py` | `8a08a72db32d9a3be62c36739f95d8f1905914037722951f9b6d0a00cfd9fd3e` |
| `scripts/task_math_16.py` | `4aa4cccbd1575f2b9e6d184954917425abd61989f4d1d1efe9e7cf4747c6e93e` |
| `headless_results/task_math_16/evidence.json` | `e32ac8695cd7049d8e216cfff126428ae68d15a1960144bf63ba05fb8f5e6784` |
| `headless_results/task_math_16/regression.log` | `a6a1a50e95f81ffaac0db3d66452fb0b3726d80535c4bfad1af5434c0bfcebdf` |
| `headless_results/task_math_16/regression_summary.json` | `4e98ed7dcc1c5e4e46f7cb6cccc7ab53e6e50d2597d61560c99db800628ce6f0` |

## Későbbi checkpointra szánt fájlok (M09–M16 + M11B)

Ezek a fájlok csak egy külön verziózási utasításra kerülnek majd be.

- **Forrás:**
  - `versions/v2.0.12/source/core/slicer.py`
  - `core/slicing/point_grid.py`
  - `core/slicing/perimeter_offset.py`
  - `core/slicing/adaptive_integration.py`
  - `core/slicing/path_subdivision.py`
  - `core/machine/kinematic_jacobian.py`
  - `core/machine/orientation_interpolation.py`
  - `core/machine/collision.py`
- **Tesztek:**
  - `tests/test_point_grid.py`
  - `tests/test_perimeter_offset.py`
  - `tests/test_layer_alignment.py`
  - `tests/test_geometry_preserving_alignment.py`
  - `tests/test_adaptive_integration.py`
  - `tests/test_path_subdivision.py`
  - `tests/test_kinematic_jacobian.py`
  - `tests/test_orientation_interpolation.py`
  - `tests/test_material_candidate_index.py`
- **Szkriptek:** `scripts/task_math_09.py` … `task_math_16.py` és `scripts/task_math_11b.py`.
- **Riportok:**
  - `docs/reports/TASK-MATH-09_REPORT.md` … `TASK-MATH-16_REPORT.md`
  - `docs/reports/TASK-MATH-11B_REPORT.md`
  - `docs/reports/logics/check.md`, `docs/reports/logics/check1.md`
- **Bizonyítékok:** `headless_results/task_math_09/`, `task_math_10/`, `task_math_11/`,
  `task_math_11b/` és `task_math_12/` … `task_math_16/`.
- **Kizárva, felhasználói vagy feladatleíró fájlok, nem nyúltam hozzájuk:**
  - `.vscode/settings.json`, `demo/`
  - `TASK-MATH-*_Codex.md`
  - `fiveaxis-p1-populacio1.json`, `fiveaxis-retegek1_30D.json`
  - `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210746/`, `…/20261126-210753/`

## Korlátok és nyitott pontok

1. **Fizikai állapot `NOT_QUALIFIED`.**
   - A fejdoboz, a lemez és a váz geometriája közelítő vagy hiányos.
   - Az asztal XY/yaw-ja dőléskor és a teleszkóphatárok ismeretlenek.
   - A config világkerete `UNKNOWN_UNVERIFIED`.
2. **A `check_motion` mintavételezett, nem tanúsított.** Folytonos garanciát csak a
   `GEOM_BOUND_V2` / `motion_5d_bound` ad a saját tartományán.
3. **Az új index bizonyítása IEEE binary64-et feltételez.** A pontos döntést mindig a
   változatlan referenciakód hozza; a δ-korlát csak a jelöltszűrést védi.
4. **Maradék szűk keresztmetszet:** az ismételt `solve_radial_pose` (~11 hívás
   mintánként, ugyanarra a pózra). Jövőbeli jelölt (pl. FK-memoizálás), külön feladatban.
5. **Az M12–M15 élő bekötése `PLANNED`.** Az M13 feltételei (körív libm,
   `CONDITIONAL`) egy esetleges biztonsági felhasználás előtt megoldandók.
6. **A gui/render csomag `NOT_RUN`.** Csak tényleges GUI/render-változásnál vagy külön
   utasításra fut.

## Gráfállapot

- `M16`: `VERIFIED`, élő integráció (`MATERIAL_CANDIDATE_INDEX_V1` alapértelmezés,
  referencia elérhető), nem `VERSIONED`.
- `M09`: `VERIFIED` (motor-G3 lezárva), GUI/render `NOT_RUN`.
- `M08` teljesítmény `PARTIAL`.
- `M07` EVOLVE/VIS `PARTIAL` (`SEAM-SYNC-01` `PLANNED`).
- `M10` opt-in.
- `M11B` alapértelmezés.
- `M12`–`M15` önálló kernel, bekötés `PLANNED`.
- Fizikai állapot `NOT_QUALIFIED`.
- Frissítve: [check.md](logics/check.md), [check1.md](logics/check1.md).
- Nincs commit, tag, merge, push, G-kód, fizikai mozgás, GUI- vagy profilváltozás,
  függőség-telepítés. Az `M17` nem indult el.
