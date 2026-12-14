# TASK-STABILIZE-01 · A MATH-01–20 rendszer frissítése és független ellenőrzése

**Állapot (2026-11-30):**

- G0–G3 kész. Megállt a G3 után.
- A friss motor-regresszió egyszer futott, a fagyasztott forráson: pipeline 179 / machine 325 /
  learning 133 OK, 0 kihagyás, kilépési kód 0, 1144 s.
- Forrásmódosítás: **0**. Az új fájlok bizonyítékok és dokumentáció. Nincs teszt-, futtató-,
  profil- vagy függőségváltozás, és nincs stage, commit vagy tag.
- **Egyetlen állapot sem emelkedett.** A szűkített `VERIFIED`, `PARTIAL`, `PLANNED` és
  `NOT_RUN` jelölések változatlanok. Az M07/M08 `VERSIONED` jelölése a tag tartalmából
  igazolva került a check1.md mátrixába.
- A fizikai állapot `NOT_QUALIFIED`, a vezérlő-végrehajtás `NOT_ESTABLISHED`. Nincs G-kód, gépmozgás vagy GUI-fejlesztés.
- A CHECKPOINT-04 staging-javaslata elkészült ([staging_paths.txt](../../headless_results/task_stabilize_01/staging_paths.txt)). Végrehajtása felhasználói jóváhagyásra vár.

| Kapu | Eredmény | Röviden |
|---|---|---|
| G0 · pillanatkép és audit | KÉSZ, megállapításokkal | identitás, környezet, import, szerződések, config-v1.2 rendben; 3 nem használt modul, elavult tesztforrás |
| G1 · tesztrendszer | KÉSZ, 2 megerősített tesztrendszer-hiánnyal | a 22 burkolóból 19 csak kilépési kódot néz, kihagyást egyik sem; 28 teszt a v2.0.11-et teszteli; forráshibát nem találtam |
| G2 · regresszió és smoke | KÉSZ | 637/637 OK; 22 gyermek 327/327, 0 kihagyás; 25/25 próba; 6/6 smoke (52/52 ellenőrzés) |
| G3 · állapot, blokkolók, checkpoint | KÉSZ | gráfok frissítve, prioritási lista, CHECKPOINT-04 javaslat (`READY_FOR_APPROVAL`) |

Bizonyítékok: [headless_results/task_stabilize_01/](../../headless_results/task_stabilize_01/).
A próbaszkriptek a `probes/` alkönyvtárban vannak (nem a `scripts/`-ben), így a
forrás- és tesztmanifest változatlan maradt.

## G0 · Pillanatkép és audit

### Identitás ([state_pre.txt](../../headless_results/task_stabilize_01/state_pre.txt))

- **VERSION, ág, HEAD:** `2.0.12`, `evolve-03`, `a964bdf53374491d0c3baadadefc3285d404700e`.
  - Ez egyezik a feladat BASE értékével és a `math-01-16` annotált tag céljával (tag-objektum
    `2eb9d1e467a5…`).
  - `math-01-06` (`c5edfaa3…`) → `be68b55` és `math-01-08` (`d48f2723…`) → `866fd3f`; mindkettő
    a HEAD őse.
- **CHECKPOINT-04:** nem készült el. Nincs `TASK-CHECKPOINT-04_Codex.md`, és nincs
  `math-01-16`-nál újabb tag. A BASE tehát `a964bdf` + a nem commitolt M16B/M17–M20.
- **Távoli tároló:** nincs. Egy másik worktree van (`agents/szeletelo-app-fejlesztes` → `fa517ef`); ezt nem érintettem.
- **Munkafa:** 12 követett fájl módosult, 100 nem követett. A stage üres.
- **Kizárások:** a CHECKPOINT-03 52 kizárása 52/52 hash-egyezés. Később 5 utasításfájl
  keletkezett (`TASK-MATH-17…20_Codex.md`, `TASK-STABILIZE-01_Codex.md`); ezek is kizárva maradnak.
- **config-v1.2:** `2247aacd…c668` egyezik.
  - A `motion_5d.geometry_baseline` kapu minden pontja `True`: profil, hash, ujjlenyomat,
    gerenda, `world_z_down`, aktuátor `[7, 300]`, max. dőlés 30°, munkatér.
  - Gépi ujjlenyomat `c69fab729cff2435e904`, világ-ujjlenyomat `66edf433018d5d1aa76e`, egyezik a rögzítettekkel.
- **Védett mozgáskorlát-források:** a `motion_5d.py`, `motion_5d_bound.py`, `motion_bound.py`,
  `motion_transition.py` a HEAD-del azonos.

### Hash-keret ([manifest_pre.txt](../../headless_results/task_stabilize_01/manifest_pre.txt))

- **Hatókör:** a `scripts/*.py`, `tests/*.py`, az aktív forrás `*.py` és a config `*.json` (227
  fájl), plus a futtató bemenetei: `VERSION`, két `requirements.txt`, a lock és a `run_tests.py`.
  Összesen 231 sor.
- **Összevetés az M20 `manifest_final`-lal:** 0 hozzáadott, 0 törölt, 0 módosult. A fagyasztott
  forrás tehát azonos azzal, amin az M20 végső regressziója futott.
- **Teljes leltár ([inventory_pre.txt](../../headless_results/task_stabilize_01/inventory_pre.txt)):**
  4223 követett vagy nem követett, nem ignorált fájl SHA-256 értéke. Csak a saját bizonyíték-könyvtár maradt ki.
- **A futások után:** a forrásmanifest a regresszió után és a végén is bájtra azonos (231/231).
  A teljes leltárban csak a `check.md` és a `check1.md` változott, szándékos dokumentációs
  frissítésként. Minden történeti bizonyíték bájtra azonos.

### Környezet és függőségek (csak olvasás, nincs telepítés)

| Tétel | Érték |
|---|---|
| Gép | macOS 12.7.6, x86_64, Intel i5-6267U (4 szál), 8 GB RAM |
| Python | 3.9.6 (Apple CLT), `.venv-dev` |
| Csomagok | numpy 1.26.4, trimesh 4.6.13, matplotlib 3.8.4, PySide6 6.7.3, pyqtgraph 0.13.7, PyOpenGL 3.1.10 (egyezik a lockkal) |
| `pip check` | kilépés 0, „No broken requirements found.” |
| Nincs telepítve | scipy, shapely, networkx, rtree. Egyiket sem importálja semmi (statikus audit), tehát nem blokkoló. |
| Terhelés | indításkor 1 perces átlag 9,97 (VS Code indulás), swap 2,3 GB használt; a regresszió végén 3,53 és 1,68 GB |

**Környezeti blokkoló nincs.** A memórianyomás és a háttérterhelés csak az időméréseket teszi összevethetetlenné (lásd G2).

### Statikus egészség ([static_audit.json](../../headless_results/task_stabilize_01/static_audit.json))

- **Szintaxis és fordítás:** 234 `.py` fájl, AST + memóriabeli `compile()`, `.pyc`-írás nélkül.
  0 szintaktikai és 0 fordítási hiba.
- **Feloldatlan hivatkozás:** 0. Minden `core.*` import és minden `from core.x import név`
  szimbólum létezik az aktív fában.
- **Külső csomagok:** a felső szintű nevek közül 0 hiányzik. Az 57 „ismeretlen” név a
  szándékos testvérmodul-tartalék (`from . import x` / `import x`), illetve szkript-könyvtárbeli import.
- **Importhelyek:** 34 modult importáltam friss `-E -B` folyamatban; mind az aktív
  `versions/v2.0.12/source/core` fából töltődik.
- **Gyökérszintű `core/` kompatibilitási réteg:** az aktív fát teszi előre. Mind a 4 árnyékolt modul létezik az aktív fában, így régi másolatra nem eshet vissza.

### Szerződésleltár (tényleges importgráf, nem riportcímke)

A teljes táblázat: [dependency_blockers.md](../../headless_results/task_stabilize_01/dependency_blockers.md).

| Bekötés | Feladatok |
|---|---|
| Élő alapértelmezés | M01, M02, M03, M04, M05, M06 (`RECTANGULAR_V1`), M07 (planáris), M08, M09, M11B, M16, M16B |
| Opt-in hívó | M10 (`HALF_WIDTH_INSET_V1`), M11 (explicit legacy), M13 (az M18 sima profilja), M15 és M14 (M18–M20, diagnosztika), M18 → M19 → M20 |
| Önálló, nincs hívó | M12, M17, M20 |
| Hiányzó bekötés (`PLANNED`) | M12–M15 és M17–M20 élő (alapértelmezett) bekötése |

- **LOC:** aktív forrás (teszt nélkül) 34 362, az aktív fában lévő tesztek 9 763.
- **Nem használt kód (jelölt, nem törölve):** a `machine/klipper.py` (42), a `machine/toolpath_follower.py` (194) és a `machine/workspace_map.py` (63) sehonnan nincs importálva.
- **Duplikáció (ismert):** három varratforrás (`SEAM-SYNC-01`) és két extrudálási szerződés (`EXTRUSION-SYNC-01`).

### Interfész-audit (konvenciók egyeztetése; geometria nem változott)

Forrás: [contracts.json](../../headless_results/task_stabilize_01/contracts.json). 25 próba, 0 hiba.

| Interfész | Független elvárás | Eredmény |
|---|---|---|
| q egységei, Z előjele | `q = (X, Y, Z1, Z2, Z3)` mm, Z lefelé pozitív | `geometry_baseline.world_z_down = True` |
| +7 / −13 / 20 adatpont | vízszintes lemeznél `csúcs_z − lemezfelső_z = Z − 20` | Z = 7 → −13,000 (a lemez 13 mm-rel a csúcs fölött; nem nyomtatási póz), Z = 20 → 3,6e-15, Z = 40 → 20,000 |
| M01 rétegsáv ≠ középvonal-távolság | `_planar_layers(0, 1,1, 0,25)` | közepek 0,125…1,05; vastagság 4 × 0,25 + 0,1; az utolsó középtávolság 0,175 ≠ 0,25 |
| M06 keresztmetszet | `w·h`, illetve `(w−h)h + πh²/4`; `h = w`-nél korong | egzakt; `h > w`, NaN és ismeretlen modell elutasítva; alapértelmezés `RECTANGULAR_V1` |
| M10 inset | `w/2`, miter ≤ 2d | gyermektesztek 16/16; a smoke alapértelmezett `BOUNDARY_V0` kerülete egzakt 80 mm/réteg |
| M11B | nincs deformáció | a smoke-ban a z eltérése a rétegközéptől 0,0; az M11B gyermektesztjei 10/10 |
| M12 | becslés, nem korlát | `ERROR_SEMANTICS = HEURISTIC_ESTIMATE_NOT_A_BOUND` |
| M13 | hívói korlát csak `CONDITIONAL`; körív libm-feltevéssel | `CALLER_ASSERTED`, `LIBM_COS_SIN_ABS_ERROR_LE_2^-52`, `IDEALISED_NOT_QUALIFIED` |
| M14 | derivált, nem intervallum-bizonyítás | a négy tanúsítványmodul egyike sem importálja |
| M15 | lejtés-lineáris = `JOINT_LINEAR` | friss szimultán utazás: eltérés 5,55e-17; a TCP 4,21 mm-re tér el a húrtól |
| M16/M16B | `private_copy` megtartja a kernelt; a nyers `replace()` nem; véges állapot | igazolva. Nincs más nyers `replace(self.world)`. A kiértékelő `private_copy()`-t használ. |
| M17 | korlátos cél; hézag-kompromisszum | változatlan: a két toronynál a tanúsított hézag 1,50 → 0,25 mm (felhasználói döntés, nyitott) |
| M18 | kötelező csomók | tórusz: 96 csomópont, 41/41 `VALID`, 24 nemsík |
| M19 | támasz, időrend, 2,5D | a gyermektesztek 21/21; a 2,5D régió korlát marad (nem STL-szilárdtest) |
| M20 | tanúsítványok, aktuális/korábbi anyag, elutasítás terjedése, E = 0 utazás | lásd G2 smoke; minden ellenőrzés OK |

#### TIP_PLANE_SEPARATION_V1 feltételezései (P2)

- **A fej és a híd z-tartománya q-tól független.** Öt q-val ellenőrizve a változás 0,0. Értékek: fúvóka ±2, fűtőblokk/burkolat 10–80, híd 50–70.
- **Keret-előjel:** egy szál, amelynek teteje 0,05 mm-rel a TCP alatt van, `SEPARATED`, `−0,050`. Egy szál a csúcs fölött `NOT_PROVEN` (+0,150).
- **Mozgó lemez:**
  - forgó lemez: `NOT_APPLICABLE` / `PLATE_ROTATES`;
  - eltolódó lemez: a magasság affin `u`-ban (eltérés 3,6e-15), tehát a végpontok elegendők.
- **Hatókör:**
  - lefedett: `nozzle`, `heater_block`, `head_cover`, `corexy_beam`;
  - kizárt: `machine_frame`;
  - geometria nélkül, ezért ellenőrizetlen: `frame_posts`, `z_carriage_1…3`, `telescope_1…3`.
  - A tanúsítványt nem terjesztettem ki hiányzó párra.

#### Profil- és fizikai hiányok

- **Csonka config:** a config-v1.2 `input_completeness` értéke `TRUNCATED`; a `collision_policy` hiányzik.
- **Időtörvény:** a profilban nincs sebesség- vagy gyorsuláskorlát, ezért `TIME_LAW_UNRESOLVED`.
  Sebességet vagy hézagot nem találtam ki.
- **Nyitott feladatok:** `PATH-REVALIDATE-01` és `EXTRUSION-SYNC-01` `PLANNED` marad; friss bizonyíték nem oldja fel őket.

## G1 · Tesztrendszer és független helyesség

### Tényleges futtató és felderítés

- A `scripts/run_tests.py` csoportonként egy `-E -m unittest discover` folyamatot indít. Az
  állapota csak a kilépési kódon alapul („COMPLETED (see unittest counts and skips above)”); a darabszámot és a kihagyást nem elemzi.
- **pipeline:** `tests/test*.py`.
- **machine / learning:** az aktív `core/machine` és `core/learning` könyvtár.
- **`core/slicing/test_deposition_*.py`:** csak a PATH-BRIDGE-01B gyermekfuttatóján át fut. A futtató `testsRun > 0`-t követel, és a kimenetet a naplóba írja; most 11 + 21 + 10 = 42 teszt.
- **gui / render:** 8 fájl, 90 statikus tesztmetódus. `NOT_RUN`.

### Burkolók

| Burkolótípus | Darab | Mit lát |
|---|---:|---|
| csak kilépési kód (M01–M17, M11B, M16B) | 19 | Python 3.9-ben a 0 tesztes gyermek is 0-val lép ki; a kihagyott gyermek láthatatlan |
| darabszám-ellenőrzött (M18, M19, M20) | 3 | pontos, nem nulla darabszám; a kihagyást nem |
| PATH-BRIDGE gyermekfuttató | 1 | `testsRun > 0`, kimenet a naplóban (a kihagyás látható) |

**Egyeztetés az M20 riporttal:**

- Az M20 riport ezt írja: „A burkoló ellenőrzi, hogy a gyermekfolyamatban futott tesztek
  száma pontosan a várt, nem nulla érték.” A kód szerint ez **csak 3 burkolóra igaz**, a
  többi 19-re nem.
- Az ott közölt gyermek-számok statikus AST-számlálásból származtak.
- A friss, egyszeri közvetlen gyermekfutás most **megfigyelten** igazolja őket:
  [children_summary.json](../../headless_results/task_stabilize_01/children_summary.json),
  nyers naplók a `logs/children/` alatt.
- A 22 gyermek mind kilépési kód 0, összesen 327 teszt, 0 kihagyás, 0 hiba; mind a 22 megfigyelt szám egyezik a statikussal.
- Részletek: [test_contract_matrix.md](../../headless_results/task_stabilize_01/test_contract_matrix.md).

### Elavult, tautologikus, duplikált és hiányzó tesztek

- **Elavult (megerősítve):**
  - A `tests/test_reference_layer_sequence.py` (19 teszt) és a
    `tests/test_reference_plane_slicing.py` (9 teszt) a **v2.0.11** `core/slicing` másolatot
    tölti be fájlútvonalról. Az aktív v2.0.12 `reference_layer_sequence.py` (350 sor `diff`) és
    `reference_plane_slicing.py` (91 sor) eltér.
  - Az aktív modulokat más tesztek közvetetten fedik (M03/M04/M18/M20 gyermekek, smoke).
  - A `tests/test_headless_profiles.py` GUI-ujjlenyomat-összevetése szintén a v2.0.11 forrással
    számol. Az aktív ujjlenyomatot a P1 próba ellenőrizte.
- **Tautologikus:** AST-heurisztikával 0 olyan tesztmetódus van, amelyben nincs állítás.
- **Duplikált törzs:** csak a burkolók azonos sablonja; ez várható.
- **Kihagyásra képes tesztek:** 12 fájlban van `skipUnless` / `skipTest` (pl. az M17
  `LiveTwoTowersTest`, logcode, 02.7.6B.0, Klipper-config). Ebben a futásban egyik sem hagyott ki tesztet.
- **Higiénia:** 7 `ResourceWarning` (le nem zárt CSV) a `test_headless_profiles.py` és a
  `test_profile_regressions.py` fájlban. Ez korábbi, nem új.

### A kifejezetten kért ellenőrzések leképezése

| Ellenőrzés | Meglévő teszt | Friss független bizonyíték (STABILIZE-01) |
|---|---|---|
| Érvénytelen / nem véges állapot elutasítása | `test_each_axis_nan_and_infinities_rejected_before_any_decision`, `test_evaluator_never_safe_on_nonfinite_head`, `test_nonfinite_state_is_rejected`, M12–M15 fail-closed tesztek | smoke: `INVALID_SEGMENT`; P4: NaN magasság elutasítva |
| Cache-invalidálás és kernelválasztás | `test_failed_append_discards_cache_and_corrected_retry_rebuilds`, `test_private_copy_keeps_explicit_kernel_and_fingerprint`, M16 egyezés | P6 (`private_copy` / `replace`) |
| Elutasítás nem lesz lekötött anyag | `test_unreachable_target_blocks_dependent_bead`, M19 `HistoryTest` | smoke: a lekötött azonosítók = az elfogadott szakaszok minden esetben; az E csak elfogadott szakaszból; nem-szakasz ΔE = 0 |
| Kötelező támasz-előd nem tűnhet el | `test_wrong_order_and_no_future_support`, `test_contact_is_not_certified_and_head_collision_is_proven` | smoke: M19 `ACCEPTED` → M20 `REJECTED` (`ACTUATOR_LIMIT`, Z1 = −22,5 mm) → a ráépülő `BLOCKED_BY_PREDECESSOR`, a hiányzó támasz megnevezve |
| Elavult tanúsítvány elutasítása | `test_stale_identity_and_certificate_mismatch` | smoke: **más szakaszra szóló tanúsítvány** (`q1` + 50 mm, újrahash-elve) → `CERTIFICATE_MISMATCH`; hash nélküli szerkesztés → `STALE_BRIDGE_PLAN`; elavult M19 → `STALE_M19_MODEL` |
| Belső ütközés érvényes végpontok mellett | `test_hidden_interior_violation`, `test_interior_violation_between_feasible_endpoints` | smoke: végpontok NDV, mozgás `CLEARANCE_VIOLATION`, `u = 0,4648`, `build_plate|head_cover` |
| Nincs csendes interpoláció-váltás | `test_pose_rule_kept_separate`, `CERTIFICATE_MISMATCH` teszt | smoke: `POSE_LINEAR_5D` a rekordban → `CERTIFICATE_MISMATCH` |
| Nincs csendes hézag-lazítás | nulla-clearance teszt | smoke: clearance 0 → `UNRESOLVED` (`clearance`, `workpiece`) |

**Modellelfogadás ≠ fizikai biztonság:**

- Az M20 terv `SAFE`/`PRINTABLE` címkét nem ad (smoke-ellenőrzés), a végrehajthatósága
  `NOT_ESTABLISHED`.
- A régebbi TASK-04 kiértékelő `SAFE` státusza modellszintű címke. Kifejezetten hiányzónak
  deklarált geometria mellett is megjelenik (P7). Fizikai állítást nem jelent.

### Forráshiba

**Nem találtam.** Nincs minimális reprodukcióra szoruló új forráshiba. Az eltérések
tesztrendszer- vagy dokumentációs szintűek, illetve ismert korlátok (G3 prioritási lista).

## G2 · Friss regresszió és korlátos rendszer-smoke

### Motor-regresszió (egyszer, a fagyasztott forráson)

- **Parancs (ellenőrizve, szó szerint):**
  `.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning`.
  Egyetlen burok volt körülötte: `/usr/bin/time -l` és időbélyegek
  ([run_regression.sh](../../headless_results/task_stabilize_01/probes/run_regression.sh)).
- **Futás:** 2026-11-30 08:13:49Z → 08:32:54Z, kilépési kód 0, 1144 s valós idő (1057 s user, 33 s sys).
- **Forrás:** a futás előtti manifest (`2ccdbd80…`) bájtra egyezik a futás utánival.

| Csomag | Futott | Eredmény | Idő |
|---|---:|---|---:|
| pipeline | 179 | OK | 310,7 s |
| machine | 325 | OK | 742,1 s |
| learning | 133 | OK | 79,4 s |
| **összesen** | **637** | **0 kihagyás, 0 hiba** | 1144 s |

- **Darabszámok:** egyeznek a történeti 179 + 325 + 133 = 637 értékkel. A 22 MATH-burkoló
  része a 179-nek, nem adódik hozzá; mind `ok`.
- **Figyelmeztetések:** 7 `ResourceWarning` (korábbi). Csúcs-RSS: a legnagyobb leszármazott
  folyamaté 2,99 GB (`time -l`, `ru_maxrss`).
- **Összevethetőség:** a korábbi futások ideje M16: 852 s, M18: 1718 s, M20: 879 s.
  Ez a futás nem összevethető velük:
  - indításkor erős háttérterhelés volt (1 perces átlag ~10);
  - 2,3 GB swap volt használatban;
  - a futás közben könnyű, csak olvasó statikus audit (három futás, összesen kb. 30 s CPU) és fájlolvasás ment.
  - Teljesítmény-következtetést ebből nem vonok le.
- **Gyermekek ([children_summary.json](../../headless_results/task_stabilize_01/children_summary.json)):**
  - Mivel a burkoló sikeres futásnál eldobja a gyermek kimenetét, a 22 MATH-gyermek egyszer
    közvetlenül is lefutott, a burkolóval azonos módon (`cwd` = aktív forrás, `-E -B fájl -v`).
  - Eredmény: 327 teszt, 0 kihagyás, mind kilépés 0.
  - Ez nem második regresszió, csak a hiányzó megfigyelés pótlása.

### Profil-audit ([profile_usage.txt](../../headless_results/task_stabilize_01/profile_usage.txt))

- **Alapértelmezések:**
  - `load_active_profile()` → `legacy`;
  - `motion_5d.engine_for()` → `config-v1.2`.
- **Statikus szövegszkennelés a 76 tesztfájlon:**
  - 15 csak v1.2-re hivatkozik, 13 mindkét profilra, 2 csak legacyre;
  - 46-ban nincs profilhivatkozás: géptől független, vagy alapértelmezett, legacy jellegű `MachineSimulator`-geometria.
- **A friss regresszió tehát nem teljes config-v1.2 regresszió.**
- **A regresszióban megfigyelt v1.2-esetek:** `test_profile_regressions`, `test_profile_activation`,
  `test_boundary_search`, `test_collision_clearance`, `test_motion_5d` / `_bound` / `_transition`,
  a két profilos M14/M15/M16/M16B tesztek, M20, `test_deposition_path` és az EVOLVE-útvonal.
- **Kiegészítő v1.2-részhalmaz (P1/P2, nem ismételt):**
  - config-hash, `geometry_baseline` kapu, ujjlenyomatok;
  - szintes adatpont a valós FK-n át, aktuátor-adatpont, szintes NDV-póz (aktuátor-margó 13 / 280 mm);
  - TIP_PLANE keret és invariancia.
  - Mind OK.
- **Hiányzó v1.2-lefedettség:**
  - a gui/render csomag (`NOT_RUN`);
  - a hiányzó gépgeometria párjai;
  - forgó lemez + anyag folytonos korlátja;
  - időtörvény.

### Headless smoke-mátrix (meglévő belépési pontok, saját könyvtárba írva)

[smoke.py](../../headless_results/task_stabilize_01/probes/smoke.py). Az M18–M20 eseteknél ugyanazok a fixture-ök, mint az M18/M20 bizonyítékában. Minden eset külön folyamat, egymás után, a regresszió után.

| Eset | Ellenőrzés | Lényeg | Valós idő | Csúcs-RSS |
|---|---:|---|---:|---:|
| Planáris doboz 20×20×5 (alapértelmezések) | 9/9 | 20 réteg; z = rétegközép (0,0 eltérés); `ΔE·A_fil = w·h·L` (≤ 1,5e-13 mm³); zárt kerület 80 mm/réteg; 256 utazás E = 0; folytonos pálya; `GEOMETRY_PRESERVING_V1` | 2,56 s | 53,1 MB |
| Tórusz M18 (gerinc-mező, 1,0 mm) | 4/4 | 41/41 `VALID`, 24 nemsík, 96 csomópont; STL bájtra azonos | 2,53 s | 38,7 MB |
| M20 vízszintes 2 rétegű terv | 9/9 | `MODEL_AND_MACHINE_ACCEPTED`; adatpont 3,6e-15 mm; E = 1,3304054018457212 (analitikusan …214); 7 tanúsítvány újraellenőrizve; az összefoglaló = a történeti | 2,76 s | 47,8 MB |
| M20 szimultán E = 0 utazás (gerinc) | 11/11 | NDV, 4 tanúsítvány; mind az 5 tengely mozog; M15-törvény 5,6e-17; TCP-húr 4,21 mm; anyag nélkül `ACCEPTED`, anyaggal `UNRESOLVED` / `ROTATING_PLATE_NO_CONTINUOUS_BOUND`; jobb szál `BLOCKED_BY_TRAVEL`, kereszt `BLOCKED_BY_MODEL`, csomó blokkolva; szimultán lerakás `UNRESOLVED` | 3,17 s | 46,5 MB |
| M20 negatív esetek | 10/10 | belső sértés; nem véges; elérhetetlen előd → függő blokkolva; törvényváltás, más szakaszra szóló tanúsítvány, hash nélküli szerkesztés, elavult M19 elutasítva; 0 clearance `UNRESOLVED` | 4,58 s | 47,2 MB |
| Tórusz M19 → M20 (0–3. réteg) | 9/9 | M19 tartalom-hash `bb625188…` bitazonos; 218 szál: 12 elfogadott / 206 modell-blokkolt; 32 csomó-átmenet blokkolva; `PARTIAL` (nem kierőltetett); E = 2,029647231952475; 15 tanúsítvány újraellenőrizve | 8,47 s | 51,9 MB |

**Összevethetőség:** csak a tórusz-híd fázis hatóköre azonos a történetivel.

- Az M20 híd most 2,511 s, korábban 2,508 s.
- Az M18+M19 fázisom a gépmotor felépítését is tartalmazza (5,16 s a korábbi 3,09 s-mal
  szemben), ezért nem összevethető.
- A csúcs-RSS 51,9 MB a korábbi 55,8 MB-tal szemben; a hatókör hasonló, de nem azonos.

Hosszú benchmark, teljes ütközési térkép vagy evolúciós kampány nem futott.

### Teljesítmény: mért és feltételezett külön

- **Mért:**
  - a machine csomag a regresszió 65%-a (742 s);
  - a leglassabb MATH-gyermekek: M08 25,2 s, M17 19,6 s, M11 18,9 s, M09 15,9 s, M05 13,6 s;
  - a smoke-esetek 2,5–8,5 s, ≤ 53 MB.
- **Feltételezés, nem mérve:**
  - az F8 (`solve_radial_pose` memoizálása) várható haszna;
  - az M18-kori kétszeres machine-lassulás oka;
  - egyikről sincs mérésen alapuló állítás.

### GUI és render

- `NOT_RUN`, a matematikai hatókör szerint. Nem PASS.
- **Konkrét közvetett hatás:**
  - a GUI `core/ui/main_window.py` importálja a `path_point_evaluator`-t;
  - a `test_machine_profile_gui.py` is használja;
  - az M16B ezt a modult módosította (`private_copy`, a nem véges fej elutasítása).
- **Javasolt célzott ellenőrzés (nem futtattam):**
  `.venv-dev/bin/python scripts/run_tests.py --suite gui --suite render`, legalább a
  `test_machine_profile_gui.py` és a `test_main_window_*` fájlok.

## G3 · Állapot, blokkoló-gráf, checkpoint-készenlét

### Dokumentációs változások (csak metaadat)

- **`docs/reports/logics/check.md`:**
  - munkapont (STABILIZE-01 sor, következő: CHECKPOINT-04 jóváhagyással);
  - új „TASK-STABILIZE-01 rögzítések” fejezet tömör állapotmátrixszal és megállapításokkal;
  - naplósor.
- **`docs/reports/logics/check1.md`:**
  - munkapont;
  - az M07/M08 mátrixsorában a `VERSIONED` (`math-01-08` → `866fd3f`). Igazolás: a
    `seam_selection.py`, a `triangle_index.py`, a két riport és a két teszt megvan a tagben, és
    azonos a HEAD-del. A `PARTIAL` marad.
  - naplósor;
  - megjegyzés: az M10–M15 „teljes regresszió elhalasztva” szövegek történetiek. Átírás
    nélkül hagytam őket (F6), és a friss futás lefedi őket.
- **Történeti riportok és bizonyítékok:** nem változtak (a leltár szerint bájtra azonosak).

### Megállapítások prioritás szerint

| # | Terület | Típus | Megállapítás | Hatás | Javasolt, szűk javítás (nem indítva) |
|---|---|---|---|---|---|
| 1 | Helyesség / tesztrendszer | megerősített hiány | 19/22 MATH-burkoló csak kilépési kódot néz; a gyermek-kihagyást egyik burkoló sem látja; Python 3.9-ben a 0 tesztes gyermek is zöld | egy kiürült vagy kihagyott gyermek csendben zöld maradhat; ma nem fordult elő (327/327, 0 kihagyás) | `TEST-HARDEN-01`: közös segéd a burkolókba (`Ran == várt > 0` és „skipped” tilalom). Teszt-módosítás, külön engedély kell. |
| 2 | Helyesség / tesztrendszer | megerősített hiány | 28 pipeline-teszt a v2.0.11 `reference_*` modulokat teszteli az aktív helyett | az aktív M04/VIS-03 kód közvetlen tesztje kisebb a látszólagosnál | `TEST-STALE-01`: az aktív verzióra irányítás vagy aktív iker |
| 3 | Biztonság (modell) | ismert korlát | `TIP_PLANE_SEPARATION_V1` csak fej/híd ↔ anyag, álló vagy eltolódó lemez; a `machine_frame` kizárva; 7 komponens geometria nélkül | forgó lemez + anyag `UNRESOLVED`; anyag ↔ váz/kocsi/teleszkóp nincs kiértékelve | fizikai geometria és folytonos forgólemez-korlát (`PLANNED`) |
| 4 | Biztonság (adat) | korlát | config-v1.2 `TRUNCATED`, `collision_policy` hiányzik, nincs időtörvény | `A6`/`H` `BLOCKED`, `TIME_LAW_UNRESOLVED` | felhasználói adat szükséges; nem találok ki értéket |
| 5 | Helyesség (cache) | gyanú → korlát, korábbi (TASK-04) | a kiértékelő cache-kulcsa 1e-6 mm-re kerekíti a helyet: a < 5e-7 mm-re lévő kérések ugyanazt az eredményt kapják (P7) | határhelyzetben egy szomszédos pont verdiktje; az M01–M20 szerződést nem érinti | `EVAL-CACHE-01`: dokumentálás, vagy egzakt float-bit kulcs (mint az M04 V2) |
| 6 | Integráció | jövőbeli funkció | M12, M17, M20 hívó nélkül; M13–M15 és M18–M19 csak opt-in | élő szeletelő változatlan | élő bekötés, M17 hézagdöntés után |
| 7 | Integráció | nyitott döntés | M17: két toronynál a tanúsított hézag 1,50 → 0,25 mm | a rövidebb út kisebb hézaggal jár | felhasználói döntés (Pareto vagy küszöb); nincs kitalált érték |
| 8 | Integráció | korlát | `EXTRUSION-SYNC-01`, `PATH-REVALIDATE-01`, `SEAM-SYNC-01` `PLANNED` | AI-03/AI-04 nincs egyesítve | sorrend: XS → PR |
| 9 | GUI | `NOT_RUN` | az M16B a GUI kiértékelőjét is érinti | ismeretlen | `GUI-CHECK-01`: célzott gui/render futás |
| 10 | Karbantartás | jelölt | a `klipper.py`, `toolpath_follower.py` és `workspace_map.py` nincs használva (299 LOC); 25 szkript `v2.0.11`-re mutat; gyökérszintű `core/` réteg | zaj, félrevezető importfüst | leltár-döntés; nincs törlés |
| 11 | Tesztrendszer / higiénia | korlát | 7 `ResourceWarning` (le nem zárt CSV) | nincs hatás az eredményre | kis tesztjavítás, engedéllyel |
| 12 | Teljesítmény | mért | a machine csomag 742 s; a gyermekek csúcsa 25 s | regresszió-idő | előbb profilozás; az F8 csak feltételezés |

**Legkisebb következő feladatok és függőségük (egyik sincs elindítva):**

1. `TASK-CHECKPOINT-04`: a javasolt útvonalak verziózása, jóváhagyással. Nincs blokkoló.
2. `TEST-HARDEN-01` (1. sor) és `TEST-STALE-01` (2. sor): teszt-módosítások, engedéllyel. Egymástól függetlenek.
3. `GUI-CHECK-01`: célzott gui/render futás az M16B miatt.
4. `EVAL-CACHE-01` (választható).
5. Az M17 hézagdöntése után az élő bekötés; majd `EXTRUSION-SYNC-01` → `PATH-REVALIDATE-01`.
6. Az M20B (szimultán lerakás), a forgólemez-korlát és az időtörvény külön utasítást igényel. **Nem indítottam el.**

### Teljesség-mutatók (tényleges számok, nincs kitalált százalék)

- **Modulok:** a 22 MATH-szerződés 20 aktív modulban él (a táblázat a
  [dependency_blockers.md](../../headless_results/task_stabilize_01/dependency_blockers.md)-ben).
- **Bekötés:** 12 élő alapértelmezés, 7 opt-in, 3 hívó nélküli.
- **Tesztek:** 637 felső szintű, ebből a pipeline 179-ben 327 MATH-gyermek és 42 PATH-BRIDGE-gyermek fut.
  Statikus leltár: pipeline-fájlok 503, machine 325, learning 133, gui/render 90 metódus.

### CHECKPOINT-04: G0–G1-egyenértékű pillanatkép-audit és staging-javaslat

- **Pillanatkép:**
  - BASE `a964bdf` (`math-01-16`) + 120 jelölt útvonal: 12 módosult és 108 új;
  - a forrásmanifest azonos az M20 `manifest_final`-lal;
  - **friss** bizonyíték: regresszió, gyermekek, próbák, smoke;
  - újrafelhasznált bizonyíték: az M16B–M20 riportok és `headless_results` (hash-sel rögzítve, változatlan).
- **Javasolt útvonalak:** [staging_paths.txt](../../headless_results/task_stabilize_01/staging_paths.txt)
  (hash-ek: [staging_manifest.txt](../../headless_results/task_stabilize_01/staging_manifest.txt)):

  | Csoport | Útvonal |
  |---|---|
  | Forrás (M) | `versions/v2.0.12/source/core/machine/collision.py`, `…/path_point_evaluator.py` |
  | Forrás (új) | `…/core/learning/global_route.py`, `…/core/slicing/nonplanar_layers.py`, `…/nonplanar_deposition.py`, `…/nonplanar_motion.py` |
  | Teszt (új) | `tests/test_evaluator_hygiene.py`, `test_global_route.py`, `test_nonplanar_layers.py`, `test_nonplanar_deposition.py`, `test_nonplanar_motion.py` |
  | Szkript | `scripts/task_math_16b.py` (új), `scripts/task_math_17…20.py` (M) |
  | Riport | `docs/reports/TASK-MATH-16B_REPORT.md` (új), `TASK-MATH-17…20_REPORT.md` (M), `docs/reports/TASK-STABILIZE-01_REPORT.md` (új) |
  | Gráf | `docs/reports/logics/check.md`, `check1.md` (M) |
  | Bizonyíték | `headless_results/task_math_16b/`, `task_math_17/` (`models/demo_four_towers.stl`-lel), `task_math_18/`, `task_math_19/`, `task_math_20/`, `task_stabilize_01/` |

- **Kizárások ([exclusions_manifest.txt](../../headless_results/task_stabilize_01/exclusions_manifest.txt), 57 tétel):**
  - a CHECKPOINT-03 52 tétele: 52/52 hash-egyezés; köztük az összes korábbi `_Codex.md`, a
    `.vscode/`, a `demo/`, a két felhasználói JSON és a két VIS-03 GUI-export;
  - plusz a `TASK-MATH-17…20_Codex.md` és a `TASK-STABILIZE-01_Codex.md`.
  - Átfedés a jelöltekkel: 0. Besorolatlan nem követett fájl: 0.
- **Önhivatkozás nélkül:**
  - a `staging_manifest.txt` nem hasheli önmagát és ezt a riportot (ez a riport idézi a manifest hash-ét);
  - az `inventory_final.txt` a saját könyvtárat és ezt a riportot hagyja ki.
- **Verdikt:** `READY_FOR_APPROVAL`.
  - A friss regresszió és a gyermekek zöldek; forrásmódosítás nincs; a kizárások épek.
  - Az 1–2. tesztrendszer-hiány dokumentált, és nem akadálya a verziózásnak, mert nem
    hamis PASS-t jelentenek: a megfigyelt gyermekfutás pótolta a hiányzó adatot.
  - A staging, a commit és a tag végrehajtása **nem** történt meg; ehhez jóváhagyás kell.

## Parancsok

```bash
# G0 (csak olvasás)
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/inventory.py manifest pre
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/inventory.py inventory pre
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/inventory.py state
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/static_audit.py
# G2 regresszió (egyszer; a burok csak /usr/bin/time -l + időbélyeg)
headless_results/task_stabilize_01/probes/run_regression.sh
#   = .venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/inventory.py manifest post_regression
# G1/G2 megfigyelt gyermekek (egyszer), próbák, smoke (egymás után)
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/run_children.py
/usr/bin/time -l .venv-dev/bin/python -B headless_results/task_stabilize_01/probes/contracts.py
for c in planar_box torus_m18 m20_horizontal m20_simultaneous m20_negative torus_m19_m20; do
  /usr/bin/time -l .venv-dev/bin/python -B headless_results/task_stabilize_01/probes/smoke.py $c; done
# G3
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/matrix.py
.venv-dev/bin/python -B headless_results/task_stabilize_01/probes/finalize.py
```

**Próbahiba (megőrizve):** a `contracts.py` első futása a saját fixture-ömön állt meg. A
`BeadSegment` a 0 rétegazonosítót hiányzónak veszi; az M19/M20 `"L0"`-t ad át, így ez nem
forráshiba. A javított fixture-rel egyszer futott újra. Az első napló:
`logs/contracts_attempt1_probe_error.log`. Zöldre hajtó ismétlés nem volt: minden más futás egyszer ment le.

## Forrásmódosítás és nem futtatott elemek

- **Forrás, teszt, futtató, profil:** 0 módosítás (a manifest pre = a regresszió utáni = final, 231/231).
- **`NOT_RUN` (nem PASS):**
  - gui/render csomag;
  - régi hosszú benchmarkok és térképek;
  - teljes config-v1.2 regresszió (ilyen csomag nincs);
  - fizikai vagy vezérlő-ellenőrzés.
- **`BLOCKED`:** nincs. Minden szükséges ellenőrzés lefutott.

## Hash-ek (SHA-256)

A riport saját hash-e nincs itt (önhivatkozás). A `finalize.py` kimenetét nem írtam a
hash-elt könyvtárba, hogy íródó fájl ne kerüljön a manifestbe. A `staging_manifest.txt`
118 hash-elt sora a végső ellenőrzéskor 118/118 egyezett a lemezzel.

| Fájl (`headless_results/task_stabilize_01/`, ha nincs más jelölve) | SHA-256 |
|---|---|
| `state_pre.txt` | `c1d783a4ab6ce9daed280aa8a3bda1f74ecea2a0ad11461009ff51841e4d937d` |
| `manifest_pre.txt` = `manifest_post_regression.txt` = `manifest_final.txt` | `2ccdbd80dd48a16d20d252eee87595ec12c3a26ce4d2712fbf88ea0a1af5968b` |
| `inventory_pre.txt` | `421c5cc2bb40b0024d33e6796f0c2164362226f783c290fb82e56e107b7156b5` |
| `inventory_final.txt` | `35b402c230c97eff4d4ddce2d54bf2bb160d18364e3e1ffaa5e6e1c4ac0a6d1f` |
| `static_audit.json` | `517b1ff95e4b367975108ce142223e44e8d243866fc55052d4f9be23bc48c53e` |
| `logs/regression.log` | `9bea63badb9d548aafa8b0f3aae666499deb16e86ccb8858c74b7a31a77b7e37` |
| `logs/regression_timing.txt` | `f78dad75d715d467693a4881dd27e18dfe1123d99147436ac951fa168d56b435` |
| `regression_summary.json` | `1e5ce80f369391851a3fb5f84c06ce7a67141a49260a88a1f2e47186c8d6e93d` |
| `children_summary.json` | `45d83a0cbf33a4bb61f97e585ff493631b4f08fb00047751953ba446974108d4` |
| `contracts.json` | `25a96b8b5851016d31f0919bf4d7625ca450f49f7d718b3e9fa61ca2ba562600` |
| `smoke_planar_box.json` | `19bd1d876e8cb6f6532490aac89e9d62f10e6683053495c20be8bf4c6c6a5cda` |
| `smoke_torus_m18.json` | `ab9f9357bd675c5b8a65b7e82ead01f50710ace1d986b3e06034dcc1dabb6529` |
| `smoke_m20_horizontal.json` | `989d7fe593f29f4afa8eeae5d878536bc0494f2047d54cf355716bdba54360a3` |
| `smoke_m20_simultaneous.json` | `8fa4ed1c219122e83ebc21ec9a16c5229b2551e3d66f9d175d522b51cc08a643` |
| `smoke_m20_negative.json` | `3e8f4ca5ad838a4574ca3e873084d9bcc6afc22eac6bcd331e78349aa47185ef` |
| `smoke_torus_m19_m20.json` | `1528d6cbb0adf0a9a6506e2b97a0ad00d8c7482c330249a8c05180bd965e66d8` |
| `test_contract_matrix.md` | `74de0bcdd5980bb73e72e9fac4ce39097a2cf168d53080f6458b267775ac09dd` |
| `dependency_blockers.md` | `04a36fd65b62c350a6f982229e3b3f72fd7a82a283df5bb9d44fb7e84362b585` |
| `profile_usage.txt` | `c26ad6cc2b05d4d030d162266333a1dc2711aa764587961555b7155d5727c400` |
| `staging_paths.txt` | `e8b04f48be695901243a3da843c2804eea6ba66e0f9e0ea9e4d631db77a228fd` |
| `staging_manifest.txt` | `0ea0cbb4ddcd829775eb44c293a41e80922c9b0a1c0db203998bc5e3ca55334e` |
| `exclusions_manifest.txt` | `ad0ebd034ddaf730b8218a13ecff506da6d3c5c218d1f7f172a2564c5bd20e50` |
| `docs/reports/logics/check.md` | `eca7bcbe73bc353ac9d7f6b1de8db0ea4e60eeb743fb951514223246edb413ec` |
| `docs/reports/logics/check1.md` | `bc89d7cd51dad8838c70bc2629c796aaeec4817193c434e9e05cea50281c4273` |

`git diff --check`: kilépés 0. Stage-elt útvonal: 0.
