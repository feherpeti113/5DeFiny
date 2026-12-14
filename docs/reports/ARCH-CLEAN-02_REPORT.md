# ARCH-CLEAN-02 – Archívumok megőrzési és migrációs terve

| | |
|---|---|
| Alapállapot | v2.0.12, ág `evolve-03`, HEAD `a964bdf` (tag: `math-01-16`). A munkafa nincs commitolva, és az ARCH-CLEAN-01 óta változott (2.3). |
| Mód | READ_ONLY_CLASSIFICATION. Nem töröltem, nem helyeztem át, nem írtam át és nem stage-eltem semmit; az adatbázis nem változott. |
| Hivatkozások | ARCH-CLEAN-01, CHECKPOINT-04, STABILIZE-01, SOURCE-FIX-01, EXFIX-01 |
| Bizonyítékok | [`headless_results/arch_clean_02/`](../../headless_results/arch_clean_02/) |
| Eredmény | **G0 PASS · G1 KÉSZ · G2 KÉSZ · G3 KÉSZ.** A besorolás teljes, egyetlen fájl sem UNRESOLVED. Egyik javasolt feladatot sem kezdtem el. |

## 1. Eredmény röviden

- **Hatókör:** 494 fájl a `versions/`, a gyökér `core/`, a `scripts/`, a `tests/` és a `workspace_map/` alatt, plusz 12 gyökérszintű eszköz és adatfájl. Mindegyik pontosan egy besorolást kapott: [`disposition.csv`](../../headless_results/arch_clean_02/disposition.csv). A soronkénti mezők: méret, SHA-256, fogyasztók, bizonyítékosztályok, lezárt-szerep, stratégia, indok, blokkoló feladat, szükséges ellenőrzés.

| Besorolás | Fájl | ebből `.py` | Bájt | Git blob (pack) |
|---|---:|---:|---:|---:|
| KEEP_ACTIVE | 158 | 138 | 2 454 193 | 658 607 |
| KEEP_OPT_IN | 51 | 51 | 1 199 179 | 292 012 |
| KEEP_COMPATIBILITY | 7 | 7 | 57 311 | 3 039 |
| KEEP_HISTORICAL_CLOSURE | 146 | 139 | 3 283 400 | 910 737 |
| MIGRATE_ACTIVE_TEST | 4 | 4 | 48 855 | 15 013 |
| MIGRATE_ACTIVE_TOOL | 0 | 0 | 0 | 0 |
| ARCHIVE_CANDIDATE | 124 | 98 | 31 147 965 | 4 052 083 |
| REVIEW_FEATURE | 4 | 4 | 69 125 | 19 176 |
| UNRESOLVED | 0 | 0 | 0 | 0 |
| **Összesen** | **494** | **441** | **38 260 028** | |

**Legfontosabb megállapítások:**
1. **A v2.0.11 egésze megőrzendő (106 fájl).**
   - 37 modult a tesztcsomagok futtatnak, 20-at csak szkriptek, 46-ot útvonalon olvasnak (másolás, listázás, hash-elés).
   - A maradék 3 dokumentumot csak a teljes fára számolt hash köti.
   - A PATH-BRIDGE-01B/01C a teljes fát hash-eli, ezért a legkisebb *ellenőrizhető* történeti lezárt a teljes fa.
2. **A v2.0.6–v2.0.10 119 fájlja visszafordítható áthelyezésre jelölt (ARCHIVE_CANDIDATE).**
   - Élő fogyasztójuk nincs: minden hivatkozás a saját verzión belül marad.
   - Már ma sem futtathatók teljesen a munkafából: a GUI-juk importja a 49927e7 commitban törölt `core/optimization.py` miatt elhasal, a headless `--project` örökölt útja pedig csak a v2.0.10-nél működik.
   - Ennek a v2.0.10-es útnak a 6 fájlja KEEP_COMPATIBILITY.
3. **4 aktív teszt migrálandó.**
   - A két VIS egységteszt a v2.0.11 példányt teszteli. Árnyékfuttatással az aktív modulon: VIS-01 9/9 ok, VIS-03 17/19 ok, a 2 eltérés oka igazolt.
   - A `test_kin02` és a `test_fix01` történeti visszajátszó része leválasztandó.
4. **A gyökér `core/__init__.py` kompatibilitási okból marad:** 19 aktív teszt futás közben ezen keresztül importál. A másik 4 gyökér-`core` modul a régi fák futási és export-lezártjához tartozik.
5. **Méretek:** a munkafa legfeljebb kb. 31,1 MB-tal csökkenthető (ebből 22,3 MB a `workspace_map` generált kimenete). A git-történet ettől nem csökken (pack: 539,66 MiB), a tömörített archívum méretét nem mértem, mert archívum nem készült.

## 2. G0 – rögzítés és egyeztetés

### 2.1 Állapot és azonosságok ([`g0_pin.json`](../../headless_results/arch_clean_02/g0_pin.json))

- **Git:** HEAD `a964bdf…`, ág `evolve-03`, a HEAD-en `math-01-16` tag; stage-elt fájl nincs.
- **Verzió:** `VERSION` = `2.0.12`.
- **Profilazonosságok** (friss interpreterben számolva):

| Profil | `profile_config_id` | gép | világ | config SHA-256 |
|---|---|---|---|---|
| config-v1.2 (alapértelmezett, választás oka: `default`) | `mcfg-5fd2239aed36b1a4` | `c69fab729cff2435e904` | `66edf433018d5d1aa76e` | `2247aacd…c668` |
| legacy | `mcfg-84617f3afca13389` | `15270318703e483673b9` | `6d8f4e74d4bd442fc3f5` | – |

- **Tanulási adatbázis:** stat szerint azonos az ARCH-CLEAN-01 állapotával (21 282 021 376 B + WAL + SHM).
- **Elolvasott repóutasítások:** `ARCHITECTURAL_INVARIANTS.md`, `DEVELOPMENT.md`, `README.md`, `versions/README.md`, `docs/ARCHITECTURE.md`, `scripts/README.md`. Ezekből két releváns pont:
  - a `DEVELOPMENT.md` importellenőrzése név szerint importálja a `klipper.py`-t;
  - a `README.md` szerint a régi síkszeletelés és pályakövetés szándékosan került ki, és a v2.0.11-ben, valamint a git-történetben érhető el.

### 2.2 Az ARCH-CLEAN-01 bizonyítékai

- Mind a 182 rögzített hash egyezik.
- A térkép adatai (gráf, elérhetőség, blokkolók, dinamikus helyek, azonossági mátrix, szimbólumleltár, egyeztetés) érvényesen újrahasznosíthatók. Az ARCH-CLEAN-01 mappába nem írtam: a frissítés a `refresh/` almappába került.

### 2.3 Változás az ARCH-CLEAN-01 óta

A munkafában 22:33 és 22:48 között módosítások történtek; a szerző nincs rögzítve. Ezeket változatlanul megőriztem.
- **11 Python-fájl változott:** `fiveaxis_headless.py`, `sphere_fast_calibration.py`, `scripts/task_math_17–20.py`, `tests/test_profile_consistency.py`, az aktív `global_route.py`, `reference_layer_sequence.py` és `reference_plane_preview.py`, valamint a `test_main_window_layer_sequence.py`. A tartalom szerint ez a profilazonosság továbbvezetése a GUI-exportokba és a rétegmetrikákba.
- **Új nem-Python fájlok:** 34 bizonyíték- és naplófájl (`headless_results/exfix_01/stl_runs/…`, `task_02_07_06b_vis_03/gui_exports/…`, `logs/slicer_runtime_0111.log`) és a `TASK-ARCH-CLEAN-02_Codex.md`.

A frissítést az ARCH-CLEAN-01 próbáival végeztem, változatlan kóddal, átirányított kimenettel ([`refresh/refresh_diff.json`](../../headless_results/arch_clean_02/refresh/refresh_diff.json)):
- **Statikusan** 6 fájl importjai változtak, mind az aktív és a szkriptzónán belül:
  - a `fiveaxis_headless` a `kinematics` modult importálja;
  - a `task_math_18` a `machine_profiles`-t;
  - a `test_profile_consistency` az `evolve_path`-ot.
- **Futás közben:** 23 fogyasztót újra nyomkövettem; a betöltött fájlok halmaza egyiknél sem változott, és írás nem volt.
- **Elérhetőségi osztály:** a teljes térkép újraszámolása után 0 változás. Az archív függőségi kép tehát aktuális.

### 2.4 Bizonyítékosztályok (külön kezelve, sosem összevonva)

| Osztály | Jelentés |
|---|---|
| `RUNTIME_OBSERVED` | importáláskori nyomkövetés futtatta vagy megnyitotta |
| `STATIC_MODULE` / `STATIC_LAZY` | feloldott import modulszinten / függvényen belül |
| `DYNAMIC_LOAD` | `spec_from_file_location`, `import_module`, subprocess, QProcess |
| `PATH_HASH_READ` | élő fájl útvonalként hivatkozik rá vagy egy szülőmappájára (másolás, hash, lista, betöltés, `git show`) |
| `HISTORICAL_REPRO` | valamelyik fogyasztója a v2.0.11-hez kötött történeti reprodukció |
| `TEXT_MENTION` | pontos útvonala szerepel a dokumentációban vagy egy bizonyítékban |
| `HASH_RECORD` | pontos SHA-256-ja szerepel a dokumentációban vagy egy bizonyítékban (változtathatatlan rekord) |
| `UNRESOLVED_DOMAIN` | egy feloldatlan dinamikus hely lehetséges céltartományába esik |

**Javítás az ARCH-CLEAN-01 jelentéshez** (az eredeti jelentést nem írtam át): az 5.2 pont szerint a `test_kin02` a v2.0.11 `kinematic_reference`-et hívja. Valójában az egységtesztjei az **aktív** modult használják ([test_kin02.py:12-19](../../versions/v2.0.12/source/core/learning/test_kin02.py#L12-L19)); a v2.0.11 példányt csak a visszajátszó osztály tölti be, a szkripten keresztül.

## 3. G1 – fájlszintű besorolás

### 3.1 Zónánként

| Zóna (fájl) | Besorolás |
|---|---|
| Aktív v2.0.12 (137) | KEEP_ACTIVE 104 · KEEP_OPT_IN 27 · MIGRATE_ACTIVE_TEST 2 · REVIEW_FEATURE 4 |
| v2.0.11 (106) | KEEP_HISTORICAL_CLOSURE 106 |
| v2.0.10 (36) | ARCHIVE_CANDIDATE 30 · KEEP_COMPATIBILITY 6 |
| v2.0.9 (24) · v2.0.8 (24) · v2.0.7 (21) · v2.0.6 (20) | ARCHIVE_CANDIDATE mind |
| Gyökér `core/` (5) | KEEP_COMPATIBILITY 1 · KEEP_HISTORICAL_CLOSURE 4 |
| `scripts/` (54) | KEEP_ACTIVE 3 · KEEP_HISTORICAL_CLOSURE 28 · KEEP_OPT_IN 23 |
| `tests/` (48) | KEEP_ACTIVE 38 · KEEP_HISTORICAL_CLOSURE 8 · MIGRATE_ACTIVE_TEST 2 |
| `workspace_map/` (6) | KEEP_OPT_IN 1 (eszköz) · ARCHIVE_CANDIDATE 5 (generált kimenet) |
| Gyökéreszközök és -adatok (12) + `versions/README.md` | KEEP_ACTIVE |

### 3.2 Aktív v2.0.12

- **KEEP_ACTIVE:** a termék által elért modulok, a csomagstruktúra, a tesztcsomagok tesztjei, a konfiguráció és a kiadási dokumentumok. Védett elemek:
  - `klipper.py`: a `test_klipper_config` hash-eli;
  - `source/main.py`: az önálló export belépési pontja;
  - aktív `export_source.py`;
  - `config/*.json`.
- **KEEP_OPT_IN (27):** a 26 ellenőrzött, csak tesztek és szkriptek által elért kernel (Motion5D és korlátai, `motion_bound`/`transition`, `boundary`/`coverage`/`densify`/`head_position`/`simplified_map`, `kinematic_jacobian`, `orientation_interpolation`, MATH-12–20, EVOLVE, `path_post`, `deposition_*`, `global_route`, `kinematic_reference`), valamint a `workspace_map.py` eszközkernel.
  - A feladat 27-es száma az aktív `export_source.py`-t is tartalmazza; azt eszközként KEEP_ACTIVE-ba soroltam.
- **REVIEW_FEATURE (4):**
  - `toolpath_follower.py`: semmi nem hivatkozik rá;
  - a v2.0.12 `logcode` csomag 3 fájlja: bájtra azonos a v2.0.11-es példánnyal; a tesztek azt a példányt használják; a LOG-CODE-01 bevezetése nyitott felhasználói döntés.
  - Automatikus törlés egyiknél sincs.

### 3.3 v2.0.11 (106 fájl, KEEP_HISTORICAL_CLOSURE)

| Lezárt-szerep | Fájl | Bizonyíték |
|---|---:|---|
| EXECUTED_BY_SUITE | 37 | futás közben és statikusan a 12 tesztfájlon keresztül |
| EXECUTED_BY_SCRIPT | 20 | 28 reprodukciós szkript (teljes `ui` csomag, `evolve_*`, `motion_5d*`, `klipper_config`/`sync` …) |
| PATH_READ | 46 | közvetlen vagy almappán át történő olvasás (`copytree` a `machine`-re, a lezárt listái, a záró audit gyerek-`unittest`-je) |
| TREE_HASH_ONLY | 3 | `README.md`, `MECHANICAL_VALIDATION.md`, `FA-08-…md`: csak a teljes fára számolt hash köti |

- **Hash-rekord:** mind a 106 fájl SHA-256-ja szerepel meglévő bizonyítékban.
- **Konfiguráció:** a v2.0.11 és a v2.0.12 konfigurációs JSON-jai bájtra azonosak (`2247aacd…`, `f086c3e7…`).
- **Azonosság:** 78 fájl bájtra azonos az aktív megfelelőjével. Ez a redundancia nem csökkenthető, amíg a fa-hash rekordok a munkafa ellen ellenőrződnek.

**Lezárt-azonosság** ([`g1_checks.json`](../../headless_results/arch_clean_02/g1_checks.json), `closure_identity`): a tesztek által elért 37 modult egyenként importáltam a v2.0.11 és az aktív kontextusban, és fájlonként hasonlítottam a végrehajtott lezártat.
- **5 azonos a csomag-`__init__` kivételével:** `core`, `core.slicing`, `core.logcode`, `logcode.codebook`, `logcode.blockstore`.
- **32 eltér.** Minden `machine`- és `learning`-modul a `core.machine` csomag `__init__`-jén át behúzza a `collision.py`-t (MATH-16B) és a `path_point_evaluator.py`-t (MATH-16B + SOURCE-FIX-01), több modul a `machine_profiles.py`-t is (EXFIX-01). A két `slicing`-modul tartalma is eltér, és az aktív a `mesh_identity`-t is betölti.
- **Következmény:** egy modul bájtazonossága (például a `kinematic_reference.py`) nem bizonyít viselkedési egyezést. Ezért egyetlen történeti tesztet sem javaslok csendben átkötni.

### 3.4 A 12 függő teszt

| Teszt | Csomag | Besorolás | Indok |
|---|---|---|---|
| `test_reference_plane_slicing` | pipeline | MIGRATE_ACTIVE_TEST | Aktív termékmodul v2.0.11 másolatát teszteli. Árnyékfuttatás az aktívon (csak a betöltő sor és egy aktív `sys.path` változik): **9/9 ok**. |
| `test_reference_layer_sequence` | pipeline | MIGRATE_ACTIVE_TEST | Árnyékfuttatás: **17/19 ok**. 1. eltérés: `test_reference_plane_slicing_module_unchanged` a VIS-01 hash-t rögzíti, ez történeti őr, marad a v2.0.11-en. 2. eltérés: `test_identifiers_are_deterministic` – az aktív `sequence_id` a háló tartalmából képződik ([reference_layer_sequence.py:701](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py#L701)), nem a címkéből; az elvárásról dönteni kell. |
| `test_kin02` | learning | MIGRATE_ACTIVE_TEST | Az egységtesztek már aktívak. A visszajátszó osztály (v2.0.11 `kinematic_reference`, v2.0.11 `copytree`, `git show 34d84e5`, ideiglenes DB) leválasztandó. |
| `test_fix01` | learning | MIGRATE_ACTIVE_TEST | 9 aktív teszt + `test_ablation_attributes_each_change` (történeti visszajátszás) – leválasztandó. |
| `test_beam_plate_study` | pipeline | KEEP_HISTORICAL_CLOSURE | A 02.7.1 tanulmány a v2.0.11 könyvtárral; ujjlenyomatra kötött eredmények. |
| `test_head_position_validation` | pipeline | KEEP_HISTORICAL_CLOSURE | A 02.7.5 validáló szkript segédfüggvényei; a szkript importja v2.0.11-et húz be. |
| `test_motion_transition_study` | pipeline | KEEP_HISTORICAL_CLOSURE | A 02.7.6A tanulmány; a régi NE/SW zsebeket reprodukálja. |
| `test_logcode` | pipeline | KEEP_HISTORICAL_CLOSURE | LOG-CODE-01 a v2.0.11 kodekkel és motorkonstansokkal, valamint a `task_02_07_05_final/…/validation.sqlite` történeti adattal. |
| `test_requalify_study` | pipeline | KEEP_HISTORICAL_CLOSURE | 6A.1 újraminősítés; a régi eredményeket csak olvasásra nyitja meg. |
| `test_requalify_export` | pipeline | KEEP_HISTORICAL_CLOSURE | 6A.1 export: SHA-eltérés miatti újraépítés, manifest. |
| `test_closing_audit` | pipeline | KEEP_HISTORICAL_CLOSURE | A bizonyítási lezárt teljességét őrzi (a v2.0.11 fájlok létezését is). |
| `test_task_02_07_06b_0` | pipeline | KEEP_HISTORICAL_CLOSURE | Hash-őr: a v2.0.11 profil-JSON, a leképezett modulok és a GEOM_BOUND_V2 forrás változatlansága. |

### 3.5 Kifejezetten kért elemek

- **`reference_layer_sequence` / `reference_plane_slicing`:**
  - a v2.0.11 példány KEEP_HISTORICAL_CLOSURE (VIS-01/03 szkriptek, EVOLVE-02B, fa-hash);
  - az aktív példány KEEP_ACTIVE;
  - a tesztek MIGRATE (3.4).
- **kin02:** a `scripts/kin02_kinematic_reference.py` KEEP_HISTORICAL_CLOSURE (modulszinten tölti be a v2.0.11 `kinematic_reference`-et, és a `store` a v2.0.11 adatbázis-modulokat). Az aktív `kinematic_reference.py` KEEP_OPT_IN, a teszt MIGRATE.
- **logcode:** a v2.0.11 példány történeti (a `log_code_01` és a `test_logcode` köti); az aktív példány REVIEW_FEATURE.
- **FIX01:**
  - a `scripts/evolve01_fix01_cube_ablation.py` KEEP_HISTORICAL_CLOSURE: `copytree` a v2.0.11 `machine`-re, majd `git show 34d84e5` blobok rá;
  - a `test_fix01` MIGRATE.
- **Történeti ütközéstérkép- és bizonyítószkriptek** (`task_02_07_01…06b`, `06a_1_*`, `06b_0`, `vis_01–03`): KEEP_HISTORICAL_CLOSURE. Adat- és hash-őreik:
  - a `test_task_02_07_06b_0` profil-, modul- és GEOM_BOUND_V2-hash-e;
  - a `test_closing_audit` lezártlistája;
  - a `test_requalify_export` manifestje;
  - a v2.0.11 konfig-JSON;
  - a `headless_results/task_02_07_*` bizonyítékok.

  Mind rögzített történeti bemenet.

### 3.6 Gyökér `core/` – egyenként

| Fájl | Besorolás | Indok |
|---|---|---|
| `__init__.py` | KEEP_COMPATIBILITY | 5 pipeline-teszt és 14 forráson belüli machine/learning-teszt futás közben ezen át importál; a `run_tests.py` (`cwd` = gyökér) és a `check_core.py` is erre épít. Csak tesztelt aktív-indítás után vezethető ki. |
| `mesh_io.py` | KEEP_HISTORICAL_CLOSURE | A v2.0.6–v2.0.11 fák a `core.__path__`-ukhoz fűzik; bájtra azonos az aktívval. |
| `path.py` | KEEP_HISTORICAL_CLOSURE | Ugyanígy; eltér az aktívtól. |
| `slicer.py` | KEEP_HISTORICAL_CLOSURE | Ugyanígy; eltér az aktívtól (`_connect_segments` csak itt van). |
| `runtime_log.py` | KEEP_HISTORICAL_CLOSURE | Kódból nem importálják, de a v2.0.7–v2.0.11 exportálói a közös listájukról beolvassák (`Path('core/runtime_log.py')`); bájtra azonos az aktívval. |

A headless `--project` örökölt ága a `fiveaxis_headless.py`-ban marad, amíg külön kompatibilitási döntés nem születik (4.5, ARCH-COMPAT-01).

### 3.7 v2.0.6–v2.0.10 (104 `.py` + 21 egyéb fájl)

**Besorolás:** 98 `.py` és 21 egyéb fájl ARCHIVE_CANDIDATE; 6 `.py` KEEP_COMPATIBILITY.

**Mért tények** ([`g1_checks.json`](../../headless_results/arch_clean_02/g1_checks.json), `archive_smoke`):

| Verzió | Gépimport | `collision` | GUI-import | Headless legacy |
|---|---|---|---|---|
| v2.0.6, v2.0.7 | ok | nincs modul | **hiba** (`core.optimization`) | **hiba** (`actuator_limits`) |
| v2.0.8, v2.0.9 | ok | ok | **hiba** | **hiba** |
| v2.0.10 | ok | ok | **hiba** | ok (explicit legacy) |
| v2.0.11 | ok | ok | ok | ok (saját szabálya szerint alapból legacy) |

- **Visszaállíthatóság:** a git minden fájlt követ, és mindegyik azonos a `v2.0.12` taggel. Kivétel a gitignore-olt `versions/v2.0.10/MECHANICAL_RECHECK.zip`: a két tagja bájtra azonos a követett CSV/MD-vel, de maga a konténer gitből nem állítható vissza.
- **GUI:** a v2.0.6–v2.0.10 GUI-ja csak a `baseline-v2.0.10:core/optimization.py` helyreállításával indul.
- **Élő fogyasztó:** egyiknek sincs (0 külső fogyasztó; az élek a saját verzión belül maradnak).
- **Hash-rekord:** 123 jelölt SHA-256-ja szerepel meglévő bizonyítékban (STABILIZE-01 és SOURCE-FIX-01 `inventory_*`, ARCH-CLEAN-01, CHECK_CORE_EVIDENCE, EVOLVE-02B PREFLIGHT). 43-nál a tartalom más fájllal is azonos, ott a hozzárendelés nem egyértelmű.
- **Következmény:** az áthelyezés csak úgy fogadható el, hogy ezek a rekordok git-tagből vagy csomagmanifestből továbbra is ellenőrizhetők maradnak.
- **Elrendezési feltétel:** a régi `core/__init__.py`-k `parents[4] / 'core'` útvonalon keresik a közös modulokat. Áthelyezéskor tehát vagy a `versions/vX` mélységnek és a mellette lévő `core/` mappának kell megmaradnia, vagy a csomagnak saját `core/` pillanatképet kell tartalmaznia.

### 3.8 Szkriptek és tesztek

- **`scripts/`:**
  - KEEP_ACTIVE: `run_tests.py`, `check_core.py`, `README.md`;
  - KEEP_HISTORICAL_CLOSURE: a v2.0.11-hez kötött 28 reprodukciós szkript, köztük a `path_bridge_01b/01c`, a `path_post_01` és az `evolve_03`, amelyek az aktívat is futtatják, a v2.0.11 fát pedig hash-elik;
  - KEEP_OPT_IN: 23 aktívra kötött igény szerinti eszköz (`task_math_*`, `fast_cube01_verify`, `log_diagnostics`, `path_bridge_01b_benchmark/workpiece_cases`).
- **MIGRATE_ACTIVE_TOOL = 0:** egyetlen aktív eszköz sem függ archívumtól. Az egyetlen csatolás az, hogy a `run_tests.py` és a `check_core.py` a gyökér shimre épít; ezt a shim kivezetése rendezi.
- **`tests/`:** KEEP_ACTIVE: 34 aktív teszt, a `profile_result_verifier.py` segédmodul és a 3 fixture (mind használt). A `test_export_source` v2.0.10-es útvonala kitalált ideiglenes fájl; tévesen pozitív találatként kizártam.

## 4. G2 – GUI és reprodukálhatóság

### 4.1 GUI-funkciók (viselkedés és szerződés szerint, nem név szerint)

| Funkció | Hol | Régi szerződés | Aktív állapot | Besorolás |
|---|---|---|---|---|
| `OptimizationDialog` / `Worker` | v2.0.6–v2.0.10 | A `core.optimization.optimize_mesh` magvas, generációs keresése síkszeletelő-beállításokra, geometriai heurisztikus pontszámmal (a forrás szerint nem szilárdság, idő vagy biztonság). | A `core/optimization.py` a 49927e7 commitban törlődött (importhiba igazolva); a hangolt síkszeletelő a v2.0.12-ben kikerült. Az EVOLVE-02A/02B/03 a travelt és a varratot optimalizálja, nem a szeletelő-beállításokat. | **OBSOLETE.** Új MATH-kernelekre épülő paraméterkereső GUI új funkció lenne, nem visszaállítás. |
| CSV-visszajátszás, STL-síkpálya-követés, vizuális lerakás-előnézet | v2.0.6–v2.0.11 `MainWindow` | Pálya-CSV lejátszása képkockánként, régi szeletelő pályáinak követése | A v2.0.12-ben felhasználói döntéssel kikerült (README). Az élő esetekre van utód: kalibrációs kocka pályakövetése (`path_follower`, futás közben betölti a GUI), referenciasík- és rétegsorozat-előnézet, headless napló-visszajátszás, opt-in sík-MATH-kernelek. | **ALREADY_REPLACED** (élő esetek) / **OBSOLETE** (CSV-lejátszás); futtatható referencia a v2.0.11. |
| `_diagnose_unreachable_collision` | v2.0.8–v2.0.11 | Miért elérhetetlen egy követési cél | A pályapont-kiértékelő mintánkénti `status` / `kinematic_status` / `collision_status` mezői | **ALREADY_REPLACED** |
| `MachineViewer` pályamintavétel (`_sample_polylines`, `preview_point_limit` …) | v2.0.6–v2.0.10 | Pálya- és háromszögelőnézet adaptív ritkítása | Az aktív gépnézetben nincs pályalejátszás; a hálóelőnézetet rögzített `PREVIEW_TRIANGLE_LIMIT = 100` korlátozza ([viewport.py:19](../../versions/v2.0.12/source/core/ui/viewport.py#L19)) | **OBSOLETE** (pálya) / **ALREADY_REPLACED** (háromszögkeret) |
| `MachineViewer` teljesítménytelemetria (p95 képidő, kihagyott képkocka, `change_profiling`) | v2.0.6–v2.0.10 | GUI-profilozás | v2.0.11 / v2.0.12 megfelelő nincs; igény nincs dokumentálva | **USEFUL_CANDIDATE** (alacsony prioritás, gitből előhozható) |

A funkciók fájljai a fájlszintű besorolást követik: v2.0.6–v2.0.10 ARCHIVE_CANDIDATE, v2.0.11 KEEP_HISTORICAL_CLOSURE. A GUI-hoz nem nyúltam.

### 4.2 Méretek

- **Munkafa-csökkenés felső határa:** 31 147 965 B (124 ARCHIVE_CANDIDATE fájl, ebből 98 `.py` 1 028 186 B-tal).
  - `workspace_map` generált kimenete: 22 324 297 B;
  - v2.0.10 maradéka: 8 056 625 B, benne a zip (1 047 382 B);
  - v2.0.6–v2.0.9: 767 043 B.
- **Történeti lezárt:** csak egy későbbi elkülönítés után mozdítható; további 3 283 400 B.
- **Git-történet:** 0 csökkenés (pack 539,66 MiB). A jelöltek HEAD-blobjai a packban kb. 4,05 MB (delta-függő közelítés).
- **Tömörített archívum:** NEM MÉRVE (nem készült).
- **Arányok** (a hatókörön kívüli, érintetlen mappák): `learning_db` 21,4 GB, `logs` 2,4 GB, `headless_results` 1,88 GB, `demo` 16 MB, `diagnostics` 3,9 MB. A régi verziók tehát a munkafa töredékét adják.

### 4.3 Visszafordítható történeti csomag (terv, nem készült el)

Részletesen: [`migration_plan.md` 5. pont](../../headless_results/arch_clean_02/migration_plan.md).
- **Elrendezés:** útvonalmegtartó, a repó gyökerét utánozza (`core/` pillanatkép + `versions/vX/**`).
- **Manifestek:**
  - `MANIFEST.json`: útvonal, méret, SHA-256, git blob, tag;
  - `DEPENDENCIES.json`: belépési pontonként a fájlok, konfigurációk, adatok és a külső `34d84e5` / `baseline-v2.0.10` objektumok;
  - `HASH_RECORDS.json`: csak hivatkozás a meglévő, változatlan rekordokra.
- **Tárolás:** elsődlegesen git-tag; a zip-konténer külön kezelendő.
- **Visszaállító futtatás:** ideiglenes `git worktree`-ben, `python -I -B`-vel, az adatbázis csak másolatban, a fő munkafa érintetlen marad.

### 4.4 Szöveges említés, olvasás és hash-ellenőrzés

- **Szöveges említés:** az ARCH-CLEAN-01 91 bizonyítékfájlja említi a v2.0.11-et. Ezeket nem módosítom; az említés önmagában nem függőség.
- **Tényleges olvasás élő kódból:**
  - mind a 106 v2.0.11 fájl (közvetlenül vagy a fa-hashen át);
  - a 4 gyökér-`core` modul;
  - a v2.0.6–v2.0.10-ből csak a saját verzión belül.
- **Hash-ellenőrzés futó kódban:**
  - PATH-BRIDGE-01B: `v2_0_11_tree_sha256` és v2.0.12 ↔ v2.0.11 bájtazonosság;
  - PATH-BRIDGE-01C: raw tree;
  - PATH-POST-01 / EVOLVE-03: git-tisztaság;
  - `test_task_02_07_06b_0`: modul- és profil-hash.
- **Tárolt rekord:** a hatókör 494 fájljából 482 SHA-256-ja szerepel valamilyen bizonyítékban.

### 4.5 Feloldatlan dinamikus helyek és többértelmű relatív útvonalak

**100 feloldatlan hely:** 61 élő, 39 a bizonyítékok másolataiban.

| Céltartomány | Darab | Hatás a tervre |
|---|---:|---|
| `CHILD_OF_BOUND_SOURCE` | 41 | A gyerekfolyamat a szkript saját kötött forrását használja (v2.0.11 vagy aktív) – megtartott. |
| `BOUND_SYS_PATH` | 16 | Ugyanígy. |
| `COMPUTED_NAME` | 14 | Számított név a szkript vagy a modul saját csomagjában – megtartott. |
| `SIBLING_FALLBACK` | 13 | `kinematics`/`collision` tartalék: azonos mappa – nincs hatás. |
| `ALIAS_PACKAGE` | 6 | Álnevű `slicing` csomag: futásidőben igazolt cél. |
| `COMPUTED_SCRIPT_NAME` | 3 | `scripts/{name}.py` – megtartott. |
| `USER_SUPPLIED_PROJECT` | 2 | `fiveaxis_headless --project`: **elérheti a v2.0.6–v2.0.10-et.** |
| `USER_SUPPLIED_SOURCE_ARG` | 5 | `task_math_07/08/11/11b/16b` forrásparamétere: **elérheti a régi verziókat.** |

- **Hatás:** mind a 7 felhasználói útvonalú hely elérheti a v2.0.6–v2.0.10 fákat. Ez blokkolja a **törlést**; az áthelyezés csak az ARCH-COMPAT-01 döntés és az új útvonal dokumentálása után jöhet.
- **224 többértelmű relatív `core/…` szöveg** (37 fájlban; zónánként: `scripts` 136, régi archív exportálók 41, bizonyítékmásolatok 36, aktív 7, tesztek 4). A régi exportálók szövegei a gyökér-`core`-ra mutatnak (ezért KEEP_HISTORICAL_CLOSURE a négy modul), a többi az aktív vagy a v2.0.11 forrásra. Egyik sem mutathat a v2.0.6–v2.0.10 fákra.

### 4.6 Ellenőrzési mátrix

V1 friss interpreter · V2 csak aktív importok (audit hook) · V3 történeti visszajátszás rögzített bemenettel · V4 vegyes discovery-sorrend (E1/E2) · V5 védett azonosságok · V6 export-, headless- és GUI-smoke · V7 pontos manifest + visszaállítás · V8 mellékhatás. A feladatonkénti kötelező ellenőrzéseket a [`verification_matrix.md`](../../headless_results/arch_clean_02/verification_matrix.md) sorolja fel.

## 5. G3 – sorrend (egyik feladat sem indult el)

1. **CHECKPOINT-04-FIX:**
   - F1 tesztizoláció;
   - F2: a feladatleírás szerint az új motorazonosság marad (`engine_sha256 = b1d8b390…`), a régi bizonyíték történeti lesz;
   - újraleltár (a 2.3 változásai miatt);
   - a staging-ellenőrző javítása: a saját kimenetek hash-e nincs ellenőrizve, és a manifest elavult;
   - a tesztfuttató kapuszemantikája (TEST-HARDEN-01): darabszám- és kihagyáskapu;
   - TEST-STALE-01;
   - ellenőrzött, visszaállítható checkpoint (commit + tag + `git worktree` visszaállítási próba).
2. **ARCH-CLEAN-03A – aktív tesztmigráció** (4 fájl, 3.4).
3. **HIST-ISOLATE-01 – külön `historical` tesztcsoport:** 8 teszt, a kiemelt visszajátszások és 28 szkript, rögzített bemenettel.
4. **ROOT-SHIM-RETIRE-01:** explicit aktív-indítás a 19 tesztnél és a futtatónál, V2-audit, utána a shim kivezetése.
5. **ARCH-COMPAT-01:** felhasználói döntés a headless `--project` örökölt ágáról. Lehetőségek: (a) marad a v2.0.10-zel; (b) csak v2.0.11; (c) megszűnik.
6. **HIST-PACKAGE-01:** manifestek és visszaállítási próba.
7. **ARCHIVE-RELOCATE-01:** 6.1 a `workspace_map` kimenetei → 6.2 v2.0.6–v2.0.9 → 6.3 v2.0.10 (az 5. után) → 6.4 v2.0.11 és gyökér-`core` (a 3. után, és ha eldőlt a fa-hash ellenőrzés tag-alapúra cserélése). Lépésenként V1/V2/V4–V8.

Teljes regressziót most nem futtattam, mert ez csak olvasó osztályozás. A futtatott tesztek kizárólag a két VIS-teszt eredeti futása (9 és 19 teszt, mindkettő ok) és a scratch mappában lévő árnyékmásolataik voltak.

## 6. Ismeretlenek, korlátok, változott állapot

- A 2.3 változásainak szerzője nincs rögzítve; a változásokat megőriztem.
- Függvényszintű végrehajtási lefedettséget nem mértem; a statikus lezárt felső becslés.
- A `test_kin02`/`test_fix01` visszajátszó részeit és a történeti szkripteket nem futtattam (kampányszerűek; a V3 később esedékes).
- A v2.0.6–v2.0.9 örökölt headless-hibájának (`actuator_limits`) keletkezését a történetben nem követtem vissza.
- Azonos tartalmú fájloknál a hash-rekord hozzárendelése nem egyértelmű.
- 7 élő dinamikus hely felhasználói útvonalat fogad; ezek tartománya nem korlátos.
- A hash-keresés a 64 MiB feletti szövegfájlokat kihagyta (ugyanazt az 5 fájlt, mint az ARCH-CLEAN-01).

## 7. Mellékhatás-ellenőrzés

- **Nyomkövetés:** a frissítés 23 nyomkövetése és a G1-próbák `-B -E` kapcsolóval futottak; first-party írás 0.
- **Árnyékmásolatok:** csak a session scratch mappájában készültek (`…/scratchpad/arch_clean_02_shadow/`).
- **Állapotösszevetés** (`state_pre_g1` → `state_pre_report`, illetve a záró összevetés a jelentés után):
  - nincs új vagy törölt fájl a saját mappán kívül;
  - HEAD és index változatlan;
  - a tanulási adatbázis stat szerint azonos.
  - Csak a Finder által írt `.DS_Store` fájlok változtak.
- **Saját kimenetek:** a `headless_results/arch_clean_02/` mappa és ez a jelentés. Ezek új, nem követett fájlok; a CHECKPOINT-04 újraleltárában szerepelniük kell.

## 8. Kimenetek

| Fájl | Tartalom |
|---|---|
| [`disposition.csv`](../../headless_results/arch_clean_02/disposition.csv) | 494 sor, fájlonként egy besorolás az összes kért mezővel |
| [`retention_closure.json`](../../headless_results/arch_clean_02/retention_closure.json) | Kompatibilitási, történeti és aktív lezárt; GUI-funkciók; feloldatlan helyek céltartománnyal; többértelmű útvonalak |
| [`migration_plan.md`](../../headless_results/arch_clean_02/migration_plan.md) | Sorrendbe rendezett, korlátos feladatok, csomagterv, méretek |
| [`verification_matrix.md`](../../headless_results/arch_clean_02/verification_matrix.md) | V1–V8 és a feladat × ellenőrzés mátrix |
| [`summary.json`](../../headless_results/arch_clean_02/summary.json) | Gépi összesítő (G0–G3, ismeretlenek, javítás) |
| [`manifest.txt`](../../headless_results/arch_clean_02/manifest.txt) | A kimenetek és a jelentés SHA-256 jegyzéke |
| `g0_pin.json`, `refresh/`, `g1_checks.json`, `compat_trace.json`, `state_*.json`, `probes/`, `logs/` | Nyers bizonyítékok és a próbák |
