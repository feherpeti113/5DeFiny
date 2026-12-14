# ARCH-CLEAN-01 – Függőségi térkép

| | |
|---|---|
| Alapállapot | v2.0.12 (`VERSION`), ág `evolve-03`, HEAD `a964bdf`. A munkafa a CHECKPOINT-04-ben leltározott, még nem commitolt állapot. |
| Mód | Csak olvasás: semmilyen forrás, teszt, konfiguráció vagy adatbázis nem változott. |
| Dátum | 2026-11-30 |
| Bizonyítékok | [`headless_results/arch_clean_01/`](../../headless_results/arch_clean_01/) |
| Eredmény | **ELKÉSZÜLT.** A térkép teljes; a korlátokat a 9. pont sorolja fel. |

## 1. Eredmény röviden

1. **A termék futásidőben kizárólag a v2.0.12 forrást használja.** A termék itt a GUI, a headless futtató és a gömbkalibráció. Archív verzióból és a gyökér `core`-ból egyetlen fájlt sem tölt be, futás közben és a lusta (függvényen belüli) importokon át sem.
   - A GUI indításkor 41 aktív modult tölt be. Adatfájlként csak a `versions/v2.0.12/config/fiveaxis_machine_geometry_v1_2.json`-t nyitja meg; a `sphere_fast_calibration.py`-t a képességvizsgálathoz szövegként beolvassa.
   - További 12 modult csak felhasználói művelet tölt be: a fast-cube rögzítést (`learning`), a Klipper-konfig beolvasását és az STL-importot.
   - A GUI két gyökérszintű eszközt indít külön folyamatként (QProcess): a `fiveaxis_headless.py`-t és a `sphere_fast_calibration.py`-t.
2. **A v2.0.6–v2.0.10 verziókra élő kód nem hivatkozik.** Ezekre csak a saját belső importjaik mutatnak, és a dokumentációs, illetve leltár-szövegek említik őket.
   - Egyetlen olyan GUI-elem van, amely csak itt létezik: az `optimization_dialog.py` (`OptimizationDialog`, `OptimizationWorker`).
3. **A v2.0.11 ma is tényleges függősége a tesztcsomagoknak.**
   - 10 pipeline-tesztfájl és 2 learning-teszt használja; a pipeline-tesztek többsége szkripteken keresztül.
   - Ezek együtt 37 v2.0.11-es modult érnek el, és megnyitják a v2.0.11-es konfig-JSON-t.
   - A tesztcsomagok összesen 38 archív fájlt érnek el (a 37 v2.0.11-es modul és a gyökér `core/__init__.py`). Ebből 31 bájtra azonos az aktív megfelelőjével, 7 eltér (5.4).
   - A bizonyítékok közül 91 szöveges fájl és több tárolt hash-kötés hivatkozik a v2.0.11 fára (8. pont).
4. **A gyökér `core` csomagból csak az `__init__.py` élő függőség.** Ez az átirányító, amely az aktív `core`-t teszi előre. A pipeline-tesztek egy része és a forráson belüli machine- és learning-tesztcsomag futás közben ténylegesen ezen keresztül importál.
   - A `mesh_io`, `path` és `slicer` csak a v2.0.11-en keresztül, szkriptekből érhető el.
   - A `runtime_log`-ra semmi nem hivatkozik.
5. **Az aktív forrásban is vannak termékoldalról nem használt részek:**
   - a `machine/toolpath_follower.py`-ra semmi nem hivatkozik;
   - a v2.0.12-es `logcode` csomagra nincs fogyasztó: a tesztek a vele bájtra azonos v2.0.11-es példányt használják;
   - a `klipper.py`-t csak egy teszt hash-eli;
   - a `workspace_map.py`-t csak a `workspace_map/run_map.py` eszköz használja.

   Fontos megkülönböztetés: a 27 nem tesztmodul, amelyet csak tesztek vagy szkriptek érnek el, az ellenőrzött opt-in matematikai kernelekhez tartozik (Motion5D, MATH-12–20 stb.). Ezek nem „régi motorok”.
6. **Dinamikus hivatkozásból összesen 325 hely van.** Minden futásidőben betöltött first-party fájlra van statikus vagy ismert dinamikus magyarázat; rejtett betöltés nem maradt (7. pont).

## 2. Módszer

A térkép négy egymástól független forrásból áll össze. A forrásfájlok egyike sem változott.

| Lépés | Eszköz | Mit ad |
|---|---|---|
| Statikus elemzés | [`probes/static_scan.py`](../../headless_results/arch_clean_01/probes/static_scan.py) | Az összes first-party `.py` fájl (542, virtuális környezetek nélkül) AST-elemzése. Kigyűjti az importokat (modulszintű, lusta, opcionális, main-guard alatti), a dinamikus betöltéseket és a verziókönyvtárra mutató útvonalakat. Az útvonalakat egy kis konstans-kiértékelő oldja fel. |
| Futásidejű nyomkövetés | [`probes/trace.py`](../../headless_results/arch_clean_01/probes/trace.py) | Fogyasztónként külön `python -B -E` folyamat, audit hookkal. A hook rögzíti, milyen kód fut (`exec`), milyen fájlt nyit meg a folyamat (`open`), és a `core` csomag tényleges kötését. Összesen 148 futás: a `tests/` 45 fájlja (44 teszt + 1 segédmodul), 43 forráson belüli teszt, 53 szkript, 5 eszköz és 2 mély belépési pont. |
| Szöveges hivatkozások | [`probes/refscan.py`](../../headless_results/arch_clean_01/probes/refscan.py) | Minden nem `.py` szövegfájl (legfeljebb 64 MiB) átnézése `versions/vX.Y.Z` és gyökér-`core` útvonalakra; 354 fájlban van találat. Mellette verziók közötti azonossági mátrix SHA-256 alapján. |
| Összefésülés | [`probes/depmap.py`](../../headless_results/arch_clean_01/probes/depmap.py), [`probes/summarize.py`](../../headless_results/arch_clean_01/probes/summarize.py) | Típusos élek (6859 db), elérhetőség a gyökerektől, statikus és futásidejű egyeztetés, archív-blokkolók, GUI- és szimbólumleltár. |

A két mély belépési pont többet csinál a puszta importnál:
- **`ENTRY:gui`**: a valódi `MainWindow`-t építi fel offscreen módban, ugyanúgy, mint a `main.py`, csak ideiglenes naplómappával.
- **`ENTRY:headless`**: az alapértelmezett `ProfileBackend`-et építi fel, és létrehoz egy gépet.

A `core/slicing` tesztjei csak a `tests/test_path_bridge_01b.py` gyerekfolyamatában futnak, ezért abban a környezetben lettek nyomkövetve (aktív forrás áll elöl a `sys.path`-on). A `workspace_map/run_map.py`-t nem futtattam: nincs main guard, és importáláskor elindítaná a teljes térképezést. Ezt a fájlt csak statikusan elemeztem.

**Elérhetőségi osztályok.** Egy fájl attól elérhető, hogy egy gyökérből import, dinamikus betöltés, gyerekfolyamat vagy QProcess vezet hozzá, közvetlenül vagy láncon át.

| Osztály | Jelentés |
|---|---|
| `PRODUCT_OBSERVED` | A GUI vagy a headless belépési pont futás közben betöltötte. |
| `PRODUCT_POTENTIAL` | A termék elérheti lusta importon vagy folyamatindításon át (felhasználói műveletre). |
| `TEST_SUITES_ONLY` | Csak a `scripts/run_tests.py` öt tesztcsomagja éri el (a szkriptek is elérhetik). |
| `SCRIPTS_ONLY` | Csak `scripts/*.py` (feladat- és reprodukciós szkriptek) éri el. |
| `TOOLS_ONLY` | Csak exportáló vagy egyéb eszköz éri el. |
| `PATH_REF_ONLY` | Senki nem importálja; egy élő fájl csak útvonalként hivatkozik rá (hash-eli, listázza, beolvassa). |
| `ARCHIVE_INTERNAL_ONLY` / `INTERNAL_ONLY` | Csak a saját zónájából hivatkoznak rá. |
| `UNREFERENCED` | Semmi nem hivatkozik rá. |

## 3. Belépési pontok futás közben

| Belépési pont | Betöltött first-party `.py` | Archív / gyökér `core` | Megnyitott adatfájl | Indított folyamat |
|---|---:|---:|---|---|
| GUI (`main.py` → `MainWindow`) | 41, mind v2.0.12 | 0 | config-v1.2 JSON, `sphere_fast_calibration.py` (képességvizsgálathoz olvassa) | QProcess: `fiveaxis_headless.py` ([headless_panel.py:186](../../versions/v2.0.12/source/core/ui/headless_panel.py#L186)) és `sphere_fast_calibration.py` ([main_window.py:836](../../versions/v2.0.12/source/core/ui/main_window.py#L836)), csak gombnyomásra |
| Headless (`fiveaxis_headless.py` + `sphere_fast_calibration.py`) | 14 v2.0.12 + a 2 gyökéreszköz | 0 | `VERSION`, config-v1.2 JSON | – |

A `core` csomag kötése mindkét belépési pontnál `versions/v2.0.12/source/core`. Íráshoz egyik futás sem nyitott meg fájlt.

## 4. Zónák összesítése

Az elérhetőségi osztályok eloszlása (modul / tesztfájl). Teljes táblázat: [`module_reachability.csv`](../../headless_results/arch_clean_01/module_reachability.csv).

| Zóna | `.py` | Osztályok |
|---|---:|---|
| Aktív v2.0.12 | 130 | PRODUCT_OBSERVED 41 · PRODUCT_POTENTIAL 12 · TEST_SUITES_ONLY 27 modul + 43 teszt · INTERNAL_ONLY 2 · PATH_REF_ONLY 1 · TOOLS_ONLY 1 · UNREFERENCED 3 |
| v2.0.11 | 99 | TEST_SUITES_ONLY 37 · SCRIPTS_ONLY 20 · PATH_REF_ONLY 1 modul + 9 teszt · UNREFERENCED 4 modul + 28 teszt |
| v2.0.10 | 27 | ARCHIVE_INTERNAL_ONLY 17 · UNREFERENCED 4 modul + 6 teszt |
| v2.0.9 | 21 | ARCHIVE_INTERNAL_ONLY 13 · UNREFERENCED 3 + 5 teszt |
| v2.0.8 | 21 | ARCHIVE_INTERNAL_ONLY 13 · UNREFERENCED 3 + 5 teszt |
| v2.0.7 | 18 | ARCHIVE_INTERNAL_ONLY 11 · UNREFERENCED 3 + 4 teszt |
| v2.0.6 | 17 | ARCHIVE_INTERNAL_ONLY 11 · UNREFERENCED 2 + 4 teszt |
| Gyökér `core/` | 5 | `__init__.py`: TEST_SUITES_ONLY · `mesh_io`, `path`, `slicer`: SCRIPTS_ONLY (a v2.0.11-en át) · `runtime_log`: UNREFERENCED |
| Gyökéreszközök | 4 | `main.py`, `fiveaxis_headless.py`, `sphere_fast_calibration.py`: PRODUCT_OBSERVED · `export_source.py`: TEST_SUITES_ONLY |
| `scripts/` | 53 | SCRIPTS_ONLY 41 · TEST_SUITES_ONLY 12 (ezeket tesztek töltik be) |
| `tests/` | 45 | mind TEST_SUITES_ONLY |
| `workspace_map/` | 1 | TOOLS_ONLY |
| Bizonyítékok `.py` | 101 | 95 korábbi másolat vagy próba + 6 saját próba; nem részei az élő gráfnak |

## 5. Archívumok

### 5.1 v2.0.6–v2.0.10

- Élő kód (termék, tesztcsomag, szkript, eszköz) egyik fájljukat sem importálja vagy olvassa.
- Csak egymásra hivatkoznak, és a `core/__init__.py`-juk a gyökér `core`-t fűzi a csomag útvonalához.
- Szöveges említések:
  - a STABILIZE-01 és SOURCE-FIX-01 leltárai (4 fájl: `inventory_pre/final.txt`);
  - a `docs/ARCHITECTURE.md`, a `docs/INTEGRATION_NOTES.md` és a gyökér `README.md`;
  - a `tests/test_export_source.py` egy ideiglenes mappába írt, kitalált fájlnevet használ (`versions/v2.0.10/MECHANICAL_RECHECK.zip`). Ez nem függőség.
- Egyetlen modulútvonaluk hiányzik az aktív verzióból: az `ui/optimization_dialog.py` (generációs optimalizálás párbeszédablaka).
- Az aktív verzióból hiányzó metódusok fő csoportjai:
  - `MainWindow` CSV-visszajátszás és pályakövetés;
  - `MachineViewer` teljesítménymérés és előnézeti mintavétel.

  Részletesen: [`symbol_inventory.json`](../../headless_results/arch_clean_01/symbol_inventory.json), [`gui_inventory.json`](../../headless_results/arch_clean_01/gui_inventory.json).

### 5.2 v2.0.11 – tesztcsomag-függőségek

Az első oszlop a tesztfájl, a második az a fájl, amely ténylegesen a v2.0.11-re köt. A darabszám statikus lezárt, a lusta ágakat is beleszámolva (felső becslés); a „futáskor” oszlop azt mutatja, mit látott a nyomkövetés importáláskor.

| Csomag / tesztfájl | Kötő fájl és mechanizmus | v2.0.11 fájl | Futáskor betöltve |
|---|---|---:|---:|
| pipeline [`test_beam_plate_study.py`](../../tests/test_beam_plate_study.py) | `scripts/task_02_07_01_beam_plate_study.py`: `SOURCE = versions/v2.0.11/source`, `sys.path` | 14 | 14 |
| pipeline [`test_head_position_validation.py`](../../tests/test_head_position_validation.py) | `task_02_07_05_validate.py` → `task_02_07_05_head_position.py` (`SOURCE` = v2.0.11) | 19 | 19 |
| pipeline [`test_motion_transition_study.py`](../../tests/test_motion_transition_study.py) | `task_02_07_06a_transitions.py` (`SOURCE` = v2.0.11) | 20 | 20 |
| pipeline [`test_logcode.py`](../../tests/test_logcode.py) | `scripts/log_code_01.py` (`SOURCE` = v2.0.11; a teszt `lc.SOURCE`-ot tesz a `sys.path` elejére) | 24 | 24 |
| pipeline [`test_requalify_study.py`](../../tests/test_requalify_study.py) | `task_02_07_06a_1_requalify.py`, számított névvel tölt be: `scripts/{name}.py` → `log_code_01`, `transitions` | 24 | 24 |
| pipeline [`test_requalify_export.py`](../../tests/test_requalify_export.py) | `task_02_07_06a_1_export.py` (`PROOF_SOURCES` lista, lusta `sys.path`) | 24 | – |
| pipeline [`test_closing_audit.py`](../../tests/test_closing_audit.py) | `task_02_07_06a_1_closing_audit.py` + export; a teszt v2.0.11-es útvonallistát ellenőriz | 24 | – |
| pipeline [`test_task_02_07_06b_0.py`](../../tests/test_task_02_07_06b_0.py) | `task_02_07_06b_0_baseline.py` (`SOURCE`, `PROFILE_JSON` = v2.0.11) | 24 | – |
| pipeline [`test_reference_layer_sequence.py`](../../tests/test_reference_layer_sequence.py) | Közvetlen `spec_from_file_location`: a v2.0.11 `slicing` csomagot álnéven tölti be | 3 | 3 |
| pipeline [`test_reference_plane_slicing.py`](../../tests/test_reference_plane_slicing.py) | Közvetlen betöltés: v2.0.11 `reference_plane_slicing.py` | 1 | 1 |
| learning [`test_kin02.py`](../../versions/v2.0.12/source/core/learning/test_kin02.py) | `scripts/kin02_kinematic_reference.py` modulszinten betölti a **v2.0.11** `learning/kinematic_reference.py`-t; a teszt ezt a példányt hívja | 20 | 1 |
| learning [`test_fix01.py`](../../versions/v2.0.12/source/core/learning/test_fix01.py) | `scripts/evolve01_fix01_cube_ablation.py`: `shutil.copytree(versions/v2.0.11/source/core/machine)`, majd `git show` blobok rá, ha a referencia elérhető | 0 import, 4 útvonal | – |

A machine-, render- és gui-csomag egyetlen v2.0.11-es fájlt sem ér el.

**Következmény.** Ha a v2.0.11 ma eltűnne, legalább 12 tesztfájl hibára futna, egyesek már importáláskor. A `test_reference_*` és a `test_kin02` ráadásul a v2.0.11-es példányt teszteli, nem az aktívat. Ezt a STABILIZE-01 már részben jelezte.

### 5.3 v2.0.11 – egyéb hivatkozások

- **SCRIPTS_ONLY (20 modul):** a v2.0.11 teljes `ui` csomagja, az `evolve_*`, a `motion_5d*`, a `calibration`, a `klipper_config`/`klipper_profile_sync` és a `path_follower`. Ezeket a 02.07.x, VIS-01–03, 6B, EVOLVE-02A/02B, CONFIG-SYNC-01 és LOG-CODE-01 reprodukciós szkriptek használják. Tesztcsomag egyiket sem éri el.
- **Hash- és állapotkötés a szkriptekben** (tesztcsomag ezeket nem éri el):
  - `path_bridge_01b.py`: `v2_0_11_tree_sha256`, és bájtazonosságot ellenőriz a v2.0.12 és a v2.0.11 között;
  - `evolve_03.py`: a v2.0.11 fa nem git-követett fájljai;
  - `path_post_01.py`: `git status -- versions/v2.0.11`.
- **Tárolt bizonyítékokban:**
  - 91 szöveges bizonyítékfájl hivatkozik rá (1450 említés); ebből 15 fájl neve kötő jellegű (manifest, hash, baseline);
  - a JSON-kulcsok: `v2_0_11_modules` 56×, `v2_0_11_raw_tree` 3×, `v2_0_11_git_clean` 3×, `v2_0_11_archive_unchanged` 2×;
  - a dokumentációban 17 fájl hivatkozik rá.

### 5.4 Azonosság: a tesztek által elért archív fájlok

A 38 tesztcsomag által elért archív fájlból **31 bájtra azonos** az aktív megfelelőjével; ezeknél egy későbbi átkötés bitre azonos viselkedést adhat. **7 eltér:**

| Fájl | Mi a különbség oka |
|---|---|
| gyökér `core/__init__.py` | Szándékosan eltér: ez az átirányító, nem másolat. |
| v2.0.11 `core/__init__.py` | A v2.0.11 a gyökér `core`-t fűzi hozzá; a v2.0.12 önálló. |
| v2.0.11 `machine/collision.py` | Az aktívat a MATH-16B módosította. |
| v2.0.11 `machine/machine_profiles.py` | Az aktívat az EXFIX-01 módosította (profilválasztás). |
| v2.0.11 `machine/path_point_evaluator.py` | Az aktívat a MATH-16B és a SOURCE-FIX-01 módosította (egzakt cache-kulcs). |
| v2.0.11 `slicing/reference_layer_sequence.py` | Az aktívban más a `SliceCache` kulcsa (MATH-04). |
| v2.0.11 `slicing/reference_plane_slicing.py` | Az aktív példány a v2.0.12 óta későbbi feladatokban változott; a különbséget az ARCH-CLEAN-02 részletezi. |

Részletesen: [`blockers.json`](../../headless_results/arch_clean_01/blockers.json), mező: `suite_archive_identity`.

### 5.5 A gyökér `core/` mappa

| Fájl | Élő fogyasztó | Azonos-e a v2.0.12 megfelelőjével |
|---|---|---|
| `__init__.py` | Futás közben is igazoltan használja: a forráson belüli machine-csomag 8 tesztfájlja, a learning-csomag 6 tesztfájlja, valamint 5 pipeline-teszt (`test_csv_pipeline`, `test_nonplanar_profile_context`, `test_path_topology`, `test_runtime_log`, `test_stl_import_regression`) | nem (átirányító) |
| `mesh_io.py` | csak a v2.0.11-en át, szkriptekből | igen |
| `path.py` | csak a v2.0.11-en át, szkriptekből | nem |
| `slicer.py` | csak a v2.0.11-en át, szkriptekből; van egy függvénye (`_connect_segments`), amely az aktívban nincs meg | nem |
| `runtime_log.py` | nincs | igen |

## 6. Aktív forrás: modulok a terméken kívül

| Modul | Osztály | Megjegyzés |
|---|---|---|
| `core/machine/toolpath_follower.py` | UNREFERENCED | Bájtra azonos a v2.0.11-gyel. |
| `core/logcode/{__init__,codebook,blockstore}.py` | INTERNAL_ONLY / UNREFERENCED | Duplikátum: bájtra azonos a v2.0.11-gyel; a tesztek a v2.0.11-es példányt használják. |
| `core/machine/klipper.py` | PATH_REF_ONLY | A `test_klipper_config` hash-eli: védett fájl, nem szabad szerkeszteni. |
| `core/machine/workspace_map.py` | TOOLS_ONLY | Csak a `workspace_map/run_map.py` használja. |
| `source/main.py` | UNREFERENCED | Az önálló forrásexport belépési pontja; a repón belül semmi nem hívja. |
| 27 matematikai és kísérleti modul | TEST_SUITES_ONLY | Motion5D és korlátai, `motion_bound`/`transition`, `boundary`/`coverage`/`densify`/`head_position`/`simplified_map`, MATH-12–20 opt-in kernelek, EVOLVE optimalizálók, `path_post`, `deposition_*`, aktív `export_source.py`. Ezek ellenőrzött, de még nem integrált kernelek (PLANNED/opt-in), nem „régi motorok”. |

A termék által csak lustán elért 12 modul (PRODUCT_POTENTIAL):
- a `learning` csomag 9 modulja: a `model_jobs.py:59` fast-cube rögzítése tölti be (`FastCubeRecorder`);
- a `klipper_config` és a `klipper_profile_sync`: a `main_window.py:481` konfigbetöltése;
- a `mesh_io`.

## 7. Dinamikus hivatkozások

Összesen 325 hely:

| Fajta | Darab |
|---|---:|
| `sys.path.insert` | 151 |
| subprocess | 92 |
| `spec_from_file_location` | 61 |
| `import_module` | 12 |
| `__import__` | 4 |
| `sys.path.append` | 3 |
| `runpy.run_path` | 2 |

Statikusan 99 hely nem oldható fel (38 bizonyíték, 38 szkript, 5 aktív, 5 teszt, a többi archív). Ezeknél a célt futás közben számolt név vagy argv adja. Teljes lista: [`dynamic_references.csv`](../../headless_results/arch_clean_01/dynamic_references.csv).

**Az aktív, nem teszt kódban** (ezeket meg kell tartani, vagy tudatosan kell lecserélni):

| Hely | Mechanizmus | Cél |
|---|---|---|
| [kinematics.py:29](../../versions/v2.0.12/source/core/machine/kinematics.py#L29), [collision.py:21](../../versions/v2.0.12/source/core/machine/collision.py#L21) | Tartalék `spec_from_file_location`, ha a relatív import sikertelen (önálló gépteszt-betöltés) | Testvérfájlok: `build_plate_transform`, `radial_geometry` |
| [learning/_machine.py:20](../../versions/v2.0.12/source/core/learning/_machine.py#L20), [evolve_path.py:60](../../versions/v2.0.12/source/core/learning/evolve_path.py#L60) | Tartalékként a `core/machine` mappát teszi a `sys.path`-ra, majd csupasz importtal tölt | A `machine` modulok felső szintű néven |
| [evolve_layer_travel.py:87-93](../../versions/v2.0.12/source/core/learning/evolve_layer_travel.py#L87) | Álnevű csomag (`_evolve02b_slicing`) + `import_module` | Aktív `core/slicing` |
| [fiveaxis_headless.py:172](../../fiveaxis_headless.py#L172), [:238](../../fiveaxis_headless.py#L238) | A `--project` útvonalat a `sys.path` elejére teszi; `import_module(type(profile).__module__)` | Bármely verziómappa forrása |
| [fiveaxis_headless.py:117-133](../../fiveaxis_headless.py#L117) | `discover_project`: `VERSION`; ennek hiányában a legmagasabb `versions/v*/source` | Dinamikus verzióválasztás |
| [main.py:9](../../main.py#L9) | `VERSION` alapján az aktív forrást teszi a `sys.path` elejére | v2.0.12 |
| QProcess (3 kézi él) | `main_window` → `sphere_fast_calibration.py`; `headless_panel` → `fiveaxis_headless.py` | Gyökéreszközök |
| [machine_config.py:35](../../versions/v2.0.12/source/core/machine/machine_config.py#L35) | `CONFIG_DIR = parents[3] / 'config'` | `versions/v2.0.12/config` |

A `fiveaxis_headless.py`-ban tudatos archív-kompatibilitási ág van. Ez a „profilrendszer nélküli kiadás” ág (`mp is None`, `requested_profile`), amely a régebbi verziómappák `--project` futtatását szolgálja. Az archívumok leépítésekor ennek a sorsáról is dönteni kell.

**Futásidő és statikus elemzés egyeztetése** ([`reconciliation.json`](../../headless_results/arch_clean_01/reconciliation.json)):
- 146 import-nyomkövetésből 13-ban volt olyan betöltés, amelyet a statikus modulszintű lezárt nem magyarázott. Mind ismert dinamikus mechanizmus:
  - csomagkötés a gyökér-átirányítón keresztül (`core/__init__.py`, 12 eset);
  - számított betöltőnév (`requalify`: `scripts/{name}.py`; `kin02`: `_load(name, path)`);
  - álnevű csomag (`test_reference_layer_sequence`).
- 65 fogyasztóban fordítva: a statikus elemzés több betöltést mutat, mint amennyi importáláskor történt. Ennek oka a MATH-wrapperek gyerekfolyamat-ága és a main-guard alatti importok; ezek csak a gyerekfolyamatban vagy közvetlen futtatáskor töltődnek be.

## 8. Közvetett (nem import jellegű) hivatkozások

- **Útvonal-olvasás tesztcsomagból** (`blockers.json`, `archive_path_reads`): a `test_fix01` mappát másol (copytree), a `test_kin02` modult tölt be, a `test_closing_audit`, a `test_requalify_export` és a `test_task_02_07_06b_0` v2.0.11-es útvonal- és bizonyítéklistákat ellenőriz.
- **Hash-kötés az aktív fájlokra:**
  - a `klipper.py`-t a `test_klipper_config` hash-eli;
  - a Motion5D `engine_sha256` a `Motion5DEngine` osztály forrását hash-eli (lásd CHECKPOINT-04);
  - a CHECK-CORE-01 és a feladat-manifestek a forrásfát hash-elik.
- **Dokumentáció és bizonyítékok:**

  | Hivatkozott terület | Dokumentáció | Bizonyíték |
  |---|---|---|
  | gyökér `core` | 16 fájl | 20 fájl, ebből 8 kötő nevű |
  | v2.0.11 | 17 fájl | 91 fájl |
  | v2.0.6–v2.0.10 | 2 fájl (csak `v2.0.6`) + gyökér `README.md` | 4 leltárfájl verziónként |

- A szkriptekben és tesztekben 224 olyan relatív `core/...` szöveg van (37 fájlban), amelynek a gyökere nem dönthető el statikusan (például aktív-forrás-relatív listák). Ezeket nem kötöttem a gyökér `core`-hoz; külön lista: [`ambiguous_relative_core_paths.json`](../../headless_results/arch_clean_01/ambiguous_relative_core_paths.json).

## 9. Korlátok

1. A futásidejű nyomkövetés importálásig tart. A függvényen belüli (lusta) utakat a statikus lezárt adja, ami felső becslés: nem minden elérhető függvény hívódik meg ténylegesen. Függvényszintű végrehajtási lefedettséget nem mértem; ez az ARCH-CLEAN-02 osztályozásához kellhet.
2. A QProcess-indításokat (3 él) és a `test_path_bridge_01b` gyerekfolyamat-tesztjeit (3 él) a forrássorok elolvasása után kézzel vettem fel. Forrás: `MANUAL_EDGES` a [`depmap.py`](../../headless_results/arch_clean_01/probes/depmap.py)-ben.
3. Minden fogyasztó friss folyamatban futott. A közös pipeline-folyamat sorrendfüggő `core`-szennyezését (CHECKPOINT-04, E1/E2) nem modelleztem; ez ismert, külön javítandó.
4. A szöveges keresés kihagyta az 5 darab 64 MiB feletti fájlt (4 `logs/fastcube_*.jsonl` és 1 `simplified_nodes.csv`). A `logs/` mappában nincs verzióútvonal-találat.
5. A térkép a munkafát tükrözi (CHECKPOINT-04 állapot), nem a HEAD commitot.
6. A szimbólumleltár név szerinti összevetés (függvény, osztály, `Osztály.metódus`), szemantikai összehasonlítás nélkül.

## 10. Mellékhatás-ellenőrzés

- A [`state_pre`](../../headless_results/arch_clean_01/state_pre.json) és a [`state_post`](../../headless_results/arch_clean_01/state_post.json) állapotfelvétel azonos: 4540 fájl, méret és mtime szerint.
  - HEAD `a964bdf` változatlan; nincs stage-elt fájl; a `git status` hash-e egyezik.
  - A tanulási adatbázis (21 GB + WAL/SHM) stat szerint változatlan.
- A 148 nyomkövetés egyike sem nyitott meg first-party fájlt írásra. Mindegyik `-B` kapcsolóval futott, így `.pyc` sem keletkezett.
- Új fájlok csak a [`headless_results/arch_clean_01/`](../../headless_results/arch_clean_01/) mappában és ebben a jelentésben jöttek létre. Ezek új, nem követett fájlok; a CHECKPOINT-04 jelöltlistáját emiatt újra kell generálni (ez az F1/F2 után amúgy is esedékes).

## 11. Következmények a további lépésekre

Ezek javaslatok, egyiket sem hajtottam végre.

1. **Előfeltétel:** az ARCH-CLEAN-05 visszaállítható Git-checkpointot kér. Előbb tehát a CHECKPOINT-04-et kell lezárni (F1 tesztizoláció, F2 motorhash, zöld újrafuttatás, commit és tag).
2. **ARCH-CLEAN-02, v2.0.6–v2.0.10:** kódblokkoló nincs. Dönteni kell:
   - az `optimization_dialog` (egyedi GUI) sorsáról;
   - a `MainWindow`/`MachineViewer` régi funkcióiról: integrálás vagy elhagyás;
   - a dokumentációs és leltárhivatkozások kezeléséről.
3. **ARCH-CLEAN-02/03, v2.0.11:** a leépítéshez előbb:
   - (a) a 12 tesztfájlt az aktív forrásra kell átkötni, vagy „bizonyíték-visszajátszó” kategóriába sorolni (a 31 azonos fájlnál bitre azonos átkötés lehetséges; a 7 eltérőnél külön döntés kell);
   - (b) a `test_kin02`-t és a `test_reference_*`-ot az aktív példányra kell átállítani;
   - (c) dönteni kell a SCRIPTS_ONLY reprodukciós szkriptekről és a bizonyítékokban tárolt v2.0.11 hash-kötésekről (újrareprodukálhatóság).
4. **Gyökér `core/`:**
   - az `__init__.py` átirányító addig kell, amíg a tesztek a projektgyökérből importálnak;
   - a `mesh_io`, `path` és `slicer` sorsa a v2.0.11-hez kötött;
   - a `runtime_log.py`-ra nincs hivatkozás.
5. **Aktív forrás:**
   - `toolpath_follower.py`: nincs hivatkozás;
   - `logcode`: duplikátum;
   - `klipper.py`: védett hash, nem szerkeszthető;
   - `fiveaxis_headless.py`: archív-kompatibilitási ág.

   A 27 TEST_SUITES_ONLY matematikai modul nem eltávolítandó, hanem integrálandó vagy opt-in kernel.

## 12. Kimenetek

Minden fájl a [`headless_results/arch_clean_01/`](../../headless_results/arch_clean_01/) mappában van.

| Fájl | Tartalom |
|---|---|
| [`dependency_graph.json`](../../headless_results/arch_clean_01/dependency_graph.json) | Csomópontok (542 `.py`) és 6859 típusos él, gyökerek, elérhetőség |
| [`module_reachability.csv`](../../headless_results/arch_clean_01/module_reachability.csv) | Modulonként: zóna, osztály, elérő és megfigyelő gyökerek |
| [`archive_dependencies.csv`](../../headless_results/arch_clean_01/archive_dependencies.csv) | Minden él élő fogyasztóból archívumba vagy gyökér `core`-ba (importált nevek, attribútumhasználat) |
| [`blockers.json`](../../headless_results/arch_clean_01/blockers.json) | Gyökerenkénti archív lezárt, kötő fájlok, útvonal-olvasások, azonossági táblázat |
| [`dynamic_references.csv`](../../headless_results/arch_clean_01/dynamic_references.csv), [`active_dynamic_sites.json`](../../headless_results/arch_clean_01/active_dynamic_sites.json) | Dinamikus helyek és feloldásuk |
| [`reconciliation.json`](../../headless_results/arch_clean_01/reconciliation.json) | Futásidő és statikus elemzés egyeztetése fogyasztónként |
| [`zone_summary.json`](../../headless_results/arch_clean_01/zone_summary.json), [`summary.json`](../../headless_results/arch_clean_01/summary.json) | Zóna- és élösszesítők |
| [`refscan.json`](../../headless_results/arch_clean_01/refscan.json), [`version_identity.csv`](../../headless_results/arch_clean_01/version_identity.csv), [`version_identity.json`](../../headless_results/arch_clean_01/version_identity.json) | Szöveges hivatkozások, verzióazonossági mátrix |
| [`gui_inventory.json`](../../headless_results/arch_clean_01/gui_inventory.json), [`symbol_inventory.json`](../../headless_results/arch_clean_01/symbol_inventory.json) | GUI-osztályok és archív szimbólumok, összevetve az aktívval |
| [`static_scan.json`](../../headless_results/arch_clean_01/static_scan.json), [`trace_index.json`](../../headless_results/arch_clean_01/trace_index.json), `traces/` | Nyers adatok |
| `state_pre.json`, `state_post.json`, `compare_pre_post.json`, `logs/` | Mellékhatás-ellenőrzés, futási naplók |
| [`own_outputs_sha256.txt`](../../headless_results/arch_clean_01/own_outputs_sha256.txt) | A kimenetek SHA-256 jegyzéke |

**Reprodukálás** (a projektgyökérből; sorrendben):

```bash
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/state.py snapshot pre
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/static_scan.py
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/trace.py --workers 4
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/refscan.py
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/depmap.py
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/summarize.py
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/summarize.py symbols
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/state.py snapshot post
.venv-dev/bin/python -B headless_results/arch_clean_01/probes/state.py compare pre post
```
