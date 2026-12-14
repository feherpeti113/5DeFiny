# TEST-MIGRATE-01 – aktív tesztek migrálása a kanonikus forrásra

**Bázis:** v2.0.12 · `evolve-03` · HEAD `a964bdf53374491d0c3baadadefc3285d404700e` · 2026-12-01
**Bizonyítékok:** [`headless_results/test_migrate_01/`](../../headless_results/test_migrate_01/), a [`manifest.txt`](../../headless_results/test_migrate_01/manifest.txt) szerint.

## Végeredmény: **BLOCKED**

Egyetlen aktív migrációs eset maradt nyitva, és ehhez a te döntésed kell (6. szakasz). Minden más migrálva van és igazolva.

| Kapu | Eredmény | Röviden |
|---|---|---|
| G0 – baseline és leltár | **PASS** | 92 tesztfájl. Minden pipeline-fájl kötése a valódi csomagfolyamatban és önmagában is mérve. |
| G1 – minden aktív teszt a kanonikus forráson, nincs nyitott eset | **BLOCKED** | 6 ACTIVE_MIGRATE fájl migrálva. Egy metódus BLOCKED: a VIS-03 `test_identifiers_are_deterministic` szerződésütközése, döntés kell. |
| G2 – nincs nem szándékolt történeti import; futásidejű származás rögzítve | **PASS** | Migráció után a vegyes pipeline-ban csak a 6 szándékosan történeti fájl kötődik a v2.0.11-hez. A 6 migrált fájl gyerekeiben kizárólag v2.0.12-es modul fut. |
| G3 – a tesztek szerződése megmaradt, a célzott ellenőrzés zöld | **PASS** | Minden átvett osztály, segédfüggvény és metódus bájtra azonos. 58 + 102 friss teszt sikeres, 0 kihagyás. Új elfedés nincs; a két ki nem vett metódus dokumentált. |
| G4 – termékkód és történeti fájlok megőrizve, hatókör betartva | **PASS** | 9 útvonal változott, mind tesztkód vagy tesztinfrastruktúra. A 11 + 1 eltérő fájl, a v2.0.11 fa, a gyökér `core` és a történeti tesztek változatlanok. |

**Legkisebb következő lépés:** döntened kell a VIS-03 `sequence_id` elvárásáról (6. szakasz, a vagy b). Utána egy kis kiegészítő lépés jön: a teszt felvétele az aktív másolatba vagy történetiként lezárva, regiszterbejegyzés, majd `run_tests.py --select tests/test_reference_layer_sequence_active.py`.

## 1. Baseline és záró állapot ([`g0_pin.json`](../../headless_results/test_migrate_01/g0_pin.json), [`state_pre.json`](../../headless_results/test_migrate_01/state_pre.json), [`compare_pre_final.json`](../../headless_results/test_migrate_01/compare_pre_final.json))

| | Kezdetben | A végén |
|---|---|---|
| HEAD / ág | `a964bdf…` / `evolve-03` | változatlan |
| Index | üres | üres (nem volt stage) |
| Módosított követett / követetlen útvonal (a saját mappa és a riport nélkül) | 44 / 1007 | 48 / 1009 |
| Tanulási adatbázis, WAL, SHM stat (méret, mtime, ctime, inode) | – | azonos |

- **Kanonikus gyökerek:**
  - forrás: `versions/v2.0.12/source` (a `VERSION` szerint);
  - tesztek: `tests/` (pipeline), `tests/harness/`, valamint a `versions/v2.0.12/source/core/{machine,learning,ui}` csomagok.
- **Eltérés a HARDEN-01 óta:** csak maga a `TEST-MIGRATE-01.md` új. A HARDEN-01 manifestje 273/273 egyezik.
- **A 11 módosított fájl és az EXFIX-01 riport** megmaradt.
  - A 10 forrás- és szkriptfájl, a GUI-teszt és a riport bájtra azonos a FIX-R2 záró állapotával.
  - A `tests/test_profile_consistency.py` a HARDEN-01 wrapper-migrációja óta tér el. Ebben a feladatban nem változott.

## 2. Leltár és besorolás ([`inventory_pre.json`](../../headless_results/test_migrate_01/inventory_pre.json), [`classification.json`](../../headless_results/test_migrate_01/classification.json), [`.csv`](../../headless_results/test_migrate_01/classification.csv))

**Módszer:**
- **Csomagonkénti mérés:** csomagonként egy friss `-E -B` folyamat ugyanúgy töltött be, mint a `scripts/run_tests.py`. A szonda minden tesztmodul minden first-party hivatkozását (modul, függvény, osztály) a definiáló fájlhoz kötötte.
- **Önálló mérés:** minden pipeline-fájl külön, friss folyamatban is betöltődött.
- **Sorrendfüggőség:** ha a kettő eltér, a fájl sorrendfüggő.
- **Statikus adatok:** tesztidejű importok, `v2.0.11`-említések, `sys.path`-módosítás, subprocess és kihagyási konstrukciók.

### 2.1 A G0 lelete: négy „aktív” teszt a valódi pipeline-ban a régi kódot tesztelte

A pipeline-felfedezés ábécérendben halad, így a `test_beam_plate_study` a `test_csv_pipeline` előtt töltődik be. Ez a v2.0.11 `core` csomagot tölti be; a v2.0.11 a saját `core.__path__`-jához a gyökér `core/` könyvtárat fűzi. Ezért később a `from core.path import …` és a `from core.slicer import …` már a **gyökérben lévő régi másolatokat** adja vissza.

| Fájl | Teszt | Kötés a pipeline-ban | Kötés önmagában | A régi másolat és a v2.0.12 eltérése |
|---|---:|---|---|---|
| `test_csv_pipeline` | 15 | gyökér `core/path.py`, `core/slicer.py` | v2.0.12 | `slicer.py`: 744 diff-sor; `path.py`: 8 |
| `test_path_topology` | 5 | gyökér `core/path.py`, `core/slicer.py` | v2.0.12 | ugyanaz |
| `test_stl_import_regression` | 10 | gyökér `core/mesh_io.py`, `core/slicer.py` | v2.0.12 | `slicer.py`: 744; `mesh_io.py`: azonos |
| `test_runtime_log` | 2 | gyökér `core/runtime_log.py` | v2.0.12 | azonos |

A korábbi „pipeline 182 OK” eredmények (CHECKPOINT-04) ezért ennél a 30 + 2 tesztnél a régi szeletelőre vonatkoztak, nem az aktívra. Ez sorrendfüggő hiba; a besorolásuk ACTIVE_MIGRATE.

### 2.2 Besorolás (a migráció után)

| Kategória | Fájl | Tartalom |
|---|---:|---|
| ACTIVE_VALID | 82 | A 25 korábbi protokoll-wrapper. A 4 migrált fájl és a 2 új aktív VIS-másolat. A harness 3 fájlja. A machine, learning, render és GUI csomag összes fájlja. Az `export_source` két tesztje. A subprocess-alapú `test_headless_profiles`, `test_profile_regressions` és `test_path_bridge_01b`. A csomagon kívüli 3 deposition-modul (`core/slicing/test_deposition_*.py`), amelyet a `test_path_bridge_01b` gyerekben az aktív forráson futtat. |
| HISTORICAL | 10 | Az ARCH-CLEAN-02 lezárt 8 fájlja (`beam_plate_study`, `head_position_validation`, `motion_transition_study`, `logcode`, `requalify_study`, `requalify_export`, `closing_audit`, `task_02_07_06b_0`), valamint a VIS-01/03 **érintetlen eredetije** a v2.0.11-en. |
| HISTORICAL rész vegyes fájlban | 3 | `test_kin02.PipelineStoreTests` (KIN-02 visszajátszás), `test_fix01.CubeDivergenceTests.test_ablation_attributes_each_change`, a VIS-03 hash-őre (`test_reference_plane_slicing_module_unchanged`) |
| BLOCKED | 1 metódus | `test_reference_layer_sequence.PlacementTest.test_identifiers_are_deterministic` az aktív forráson (6. szakasz) |
| DUPLICATE_CANDIDATE | 0 | Mechanikus keresés az aktív fájlokban (normalizált AST-törzs-hash, a wrapper-metódusok nélkül): nincs találat. A VIS aktív másolata és történeti eredetije szándékos pár, különböző forráson. |
| ACTIVE_MIGRATE (G0-ban) | 6 | Mind migrálva (3. szakasz). |

**Megjegyzések, amelyek nem migrációs esetek:**
- **Gyökér `core` átirányító:** a machine és learning csomag a gyökér `core/__init__.py`-n át éri el a v2.0.12-t. Ez a ROOT-SHIM-RETIRE-01 feladata.
- **`software_version='2.0.11'`** a `test_fast_cube`, `test_fix01` és `test_learning_db` fixture-jeiben: ez adatcímke, nem import.
- **Futtató-hiányosság:** a `test_path_bridge_01b` saját gyerekfuttatója nem használ `-E -B`-t, és nem ellenőriz pontos azonosítót, kihagyást vagy tranzitív származást. A `test_headless_profiles` és a `test_profile_regressions` gyerekei `-E` nélkül futnak. A forráskötésük aktív; a megerősítésük külön feladat.

## 3. Migrációs térkép ([`migration_map.json`](../../headless_results/test_migrate_01/migration_map.json), diffek: [`diffs/`](../../headless_results/test_migrate_01/diffs/), előtte-másolatok: [`pre_edit/`](../../headless_results/test_migrate_01/pre_edit/))

A migráció szkriptes ([`probes/migrate.py`](../../headless_results/test_migrate_01/probes/migrate.py)) és ellenőrzött: minden meglévő osztály, segédfüggvény és tesztmetódus **bájtra azonos** az eredetivel. Állítás, elvárt érték, tűrés és teszttörzs nem változott.

**1. A 4 sorrendfüggő fájl gyerekprotokollra került** (`tests/test_csv_pipeline.py`, `test_path_topology.py`, `test_runtime_log.py`, `test_stl_import_regression.py`).
- A modulszintű `from core…` importok változatlanul a `if __name__ == '__main__':` gyerekágba kerültek, a `sys.path.insert(0, SOURCE)` után.
- Minden fájl a HARDEN-01 protokolljának wrapperét kapta (`Active…Tests`, 600 s).
- **A gyerekazonosítók megegyeznek a korábbi felső szintű azonosítókkal** (32): áthelyezés, nem átnevezés.

**2. A VIS-01/03 aktív másolatai.**
- Új fájlok: `tests/test_reference_plane_slicing_active.py` (9 teszt) és `tests/test_reference_layer_sequence_active.py` (17 teszt).
- Csak a v2.0.11-es, fájlútvonalas betöltő cserélődött a gyerekágban az aktív csomag importjára. Az aktív modulok a `core.mesh_identity`-t importálják, ezért friss gyerekben, a protokollon futnak.
- **Az eredetik érintetlenek**, a v2.0.11-en futnak tovább (történeti, a HIST-ISOLATE-01-hez).
- **Nem került át** (dokumentálva a fájlban, a regiszterben és itt):
  - `test_reference_plane_slicing_module_unchanged`: **HISTORICAL**. A v2.0.11 fájl hash-őre, az eredetiben marad. Az ARCH-CLEAN-02 és a FIX-R2 már így döntött.
  - `test_identifiers_are_deterministic`: **BLOCKED** (6. szakasz).

**3. Regiszter** (`scripts/test_id_registry.json`, [`registry_changes.json`](../../headless_results/test_migrate_01/registry_changes.json)). Mind explicit, visszajátszható változás, `reviewed: PENDING` jelöléssel:
- a pipeline-ból eltávolítva a 32 áthelyezett azonosító, mozgatási célponttal;
- 6 új wrapper-azonosító;
- 6 új gyerek-hatókör; a VIS-másolatoknál `maps_from` leképezés az eredeti azonosítókra;
- 3 új harness-azonosító;
- egy új `pending_decisions` bejegyzés.

| Hatókör | Előtte | Utána |
|---|---:|---|
| Pipeline felső szint | 182 | 156 (31 wrapper) |
| Gyerekazonosító | 359 | 417 (+32 áthelyezett, +26 VIS) |
| Harness | 99 | 102 |

**4. Futtató** (`scripts/run_tests.py`):
- **Új `--select <tesztfájl>` opció:** csak a kijelölt fájlokat futtatja, a regiszter rájuk eső részével összevetve.
- **Új állapot:** a SUBSET_COMPLETED nem csomageredmény.
- **Változatlan:** minden korábbi viselkedés és opció.
- **Új tesztek:** 3 darab a `tests/harness/test_run_tests_runner.py`-ban. A `tests/child_protocol.py` és a staging-ellenőrző nem változott.

## 4. Származás – importok ([`inventory_post.json`](../../headless_results/test_migrate_01/inventory_post.json), gyerekrekordok: [`runner/migrated/suites/pipeline/children/`](../../headless_results/test_migrate_01/runner/migrated/suites/pipeline/children/))

- **A vegyes pipeline-folyamat a migráció után:** sorrendfüggő fájl nincs. A v2.0.11-hez csak a `beam_plate_study`, `logcode`, `motion_transition_study`, `requalify_study` és a két VIS-eredeti kötődik, mind HISTORICAL. A régi gyökérbeli `core` másolatokhoz egyetlen aktív fájl sem kötődik. A 6 migrált fájl szülője nem tölt `core`-t.
- **A 6 migrált gyerek futásidejű, tranzitív first-party moduljai:** kizárólag `versions/v2.0.12/source/…`, a saját tesztfájl és a `tests/child_protocol.py`. A `core` mindegyikben a `versions/v2.0.12/source/core/__init__.py`.

  | Gyerek | Betöltött v2.0.12 modul |
  |---|---:|
  | `test_csv_pipeline` | 13 (`slicer`, `path`, `mesh_identity`, `slicing/*`) |
  | `test_path_topology` | 13 |
  | `test_stl_import_regression` | 14 (+ `mesh_io`) |
  | `test_runtime_log` | 2 (`core`, `runtime_log`) |
  | VIS-01 aktív | 4 |
  | VIS-03 aktív | 5 |

- **A gyerekek környezete:** profilváltozó egyikben sem volt, a `-E -B` érvényben volt, a munkakönyvtárba egyik sem írt.

## 5. Teszteredmények

### 5.1 Friss futások ebben a feladatban

| Parancs (a repó gyökeréből) | Kilépés | Idő | Eredmény |
|---|---:|---:|---|
| szintaxisellenőrzés (`ast.parse`): 95 teszt- és infrastruktúra-fájl ([`logs/syntax_check.log`](../../headless_results/test_migrate_01/logs/syntax_check.log)) | 0 | – | 0 hiba; `git diff --check` tiszta; új sor nem hosszabb 100 karakternél |
| `.venv-dev/bin/python scripts/run_tests.py --discover-only --out …/runner/discover_all` | 0 | 19 s | Mind a 6 csomag DISCOVERED = regiszter: 156 / 325 / 133 / 6 / 86 / 102, 0 betöltési hiba. Nem teszteredmény. |
| `.venv-dev/bin/python scripts/run_tests.py --select` a 6 migrált fájlra `--out …/runner/migrated` | 0 | 19 s | **SUBSET_COMPLETED: 6 wrapper, 58 gyerekteszt**, mind `success`, 0 kihagyás. Az azonosítók egyeznek a regiszterrel és a migráció előttiekkel. |
| `.venv-dev/bin/python scripts/run_tests.py --suite harness --out …/runner/harness` | 0 | 108 s | **COMPLETED 102/102**, 0 kihagyás (az érintett infrastruktúra: futtató és regiszter) |
| `python3 -B …/probes/blocked_evidence.py` (jelölt bizonyítékfutás, nem csomagteszt) | 0 | – | 6. szakasz |
| `python3 -B …/probes/final_check.py` | 0 | – | A szerződések, az azonosítók és a változatlanság ellenőrzése: 0 probléma |

A 58 gyerekteszt fájlonként: `csv_pipeline` 15, `path_topology` 5, `runtime_log` 2, `stl_import_regression` 10, VIS-01 aktív 9, VIS-03 aktív 17.

**A korábban a régi szeletelőn futó 30 teszt az aktív v2.0.12-es szeletelőn is zöld; forráshibát nem találtam.** SOURCE-VALIDATION tétel nincs.

### 5.2 Korábbi eredmények (ebben a feladatban nem futottak újra)

- A HARDEN-01 25 wrapperének **359 matematikai gyerektesztje** nem futott újra. A fájljaik, a segéd és a forrás nem változtak; a regiszterben a bejegyzéseik változatlanok.
- A HARDEN-01 **99 infrastruktúra-tesztje** viszont **frissen újrafutott** a 102-es harness-futás részeként, mert a futtató változott.

### 5.3 Darabszámok (a regiszter szerint)

| | Darab |
|---|---:|
| Pipeline: felső szintű | 156 (31 wrapper + 125 sima) |
| Pipeline: gyerekteszt | 417 |
| Pipeline: egyedi | 542 (előtte 516; +26 a VIS aktív másolatai, a 32 áthelyezett most gyerekként számít) |

## 6. Nyitott eset, döntést igényel (BLOCKED) ([`blocked_evidence.json`](../../headless_results/test_migrate_01/blocked_evidence.json))

**A teszt:** `test_reference_layer_sequence.PlacementTest.test_identifiers_are_deterministic` (VIS-03).

**Mérés (jelölt futás, semmit nem dönt el):**

| Állítás | v2.0.11 (az eredeti, változatlanul) | v2.0.12 (a metódus szó szerint, aktív modulokkal) |
|---|---|---|
| azonos bemenet → azonos `layer_id`-k | igaz | igaz |
| `layer_id` = `{sequence_id}-L0003` | igaz | igaz |
| `len({a, c, d}) == 3`, ahol `d` **csak a címkében** tér el | igaz | **hamis**: `a == d` (`seq-d3b2fae0…`) |
| `a == b` | igaz | igaz |
| `previous_layer_id` lánc; az első `None` | igaz | igaz |

**Ok:** az aktív `sequence_id` a MATH-03 szerződése szerint címkefüggetlen tartalmi azonosító. Ezt az aktív `test_model_identity.SequenceIdentityTests` kifejezetten állítja. A VIS-03 teszt a régebbi, címkefüggő viselkedést várja.

Ez **nem forráshiba, hanem két szerződés ütközése**. Az állítást nem írtam át, és a tesztet nem tettem kihagyott vagy várt bukású tesztté.

**Lehetőségek:**
- **(a) Javasolt:** az aktív másolatba bekerül a teszt úgy, hogy a `d` résznél a MATH-03 elvárását állítja (`a.sequence_id == d.sequence_id`). A másik öt állítás változatlan marad, a régi elvárás a történeti eredetiben marad.
- **(b)** A teszt csak történeti. Az aktív lefedettséget a `test_model_identity` adja; így viszont az aktív oldalon elvész a `layer_id` formátum és a lánc öt állítása.

## 7. Nem vizsgált terület

**NOT_RUN:**
- a teljes regresszió;
- a GUI- és render-tesztek;
- a machine és learning csomag végrehajtása;
- a pipeline 125 sima felső szintű tesztje, köztük a 8 történeti lezárt fájl és a két VIS-eredeti; ezek kódja nem változott;
- a KIN-02 és FIX-01 visszajátszása;
- a 359 matematikai gyerekteszt;
- a 11 módosított forrásfájl célzott validálása.

**A szülőfolyamat változása:** a 4 migrált fájl már nem tölti elő a régi gyökérbeli modulokat (`core.path`, `core.slicer`, `core.mesh_io`, `core.runtime_log`).
- Statikus ellenőrzés: egyetlen más pipeline-teszt vagy szkript sem olvassa ezeket közvetlenül a `sys.modules`-ból. Csak a két VIS-eredeti regisztrálja a saját, külön nevű csomagját.
- A történeti tesztek ezeket szükség esetén maguk importálják.
- Futásidejű ellenőrzés (a történeti pipeline-tesztek futtatása): NOT_RUN.

## 8. Történeti jelöltek a HIST-ISOLATE-01-hez

- **A 8 lezárt fájl:** `test_beam_plate_study`, `test_head_position_validation`, `test_motion_transition_study`, `test_logcode`, `test_requalify_study`, `test_requalify_export`, `test_closing_audit`, `test_task_02_07_06b_0`.
- **A VIS-01/03 eredetije**, köztük a hash-őr és a címkefüggő azonosító-teszt.
- **Kiemelendő részek:**
  - `test_kin02.PipelineStoreTests`;
  - `test_fix01.CubeDivergenceTests.test_ablation_attributes_each_change`.
- **A pipeline címkéje:** továbbra is `MIXED_ACTIVE_AND_HISTORICAL`. A HIST-ISOLATE-01 után válhat tisztán aktívvá.

## 9. Megváltozott fájlok (pontosan 9; [`source` diffek](../../headless_results/test_migrate_01/diffs/))

| Fájl | Változás |
|---|---|
| `tests/test_csv_pipeline.py`, `test_path_topology.py`, `test_runtime_log.py`, `test_stl_import_regression.py` | Gyerekprotokollra migrálva. Az importok a gyerekágba kerültek, wrapper került hozzájuk; minden más bájtra azonos. |
| `tests/test_reference_plane_slicing_active.py`, `tests/test_reference_layer_sequence_active.py` | Új aktív másolatok |
| `scripts/run_tests.py` | `--select` és SUBSET_COMPLETED |
| `scripts/test_id_registry.json` | 10 explicit változás és `pending_decisions` |
| `tests/harness/test_run_tests_runner.py` | 3 új `--select`-teszt |

**Nem változott:**
- termékkód;
- a 11 + 1 eltérő fájl;
- a v2.0.11 fa és a gyökér `core` átirányító;
- a történeti tesztek, a KIN-02 és a FIX-01;
- a `tests/child_protocol.py` és a staging-ellenőrző;
- a korábbi riportok és bizonyítékok.

Nem volt archívummozgatás vagy -törlés, nem vezettem ki a gyökér `core` átirányítót, és nem volt stage, commit vagy tag.

## 10. Döntéseid

1. **VIS-03 `sequence_id`:** az a) vagy a b) lehetőség (6. szakasz). Ez oldja fel a BLOCKED állapotot.
2. **Regiszter:** a `reviewed: PENDING` változásbejegyzések áttekintése (TEST-MIGRATE-01 és HARDEN-01).
3. **Továbbra is függőben:**
   - a 22:44–22:49-es változások jóváhagyása;
   - a sorrend: a célzott forrásvalidálás és az integrált regresszió, majd a CHECKPOINT-04 lezárása, utána a HIST-ISOLATE-01.

**Megerősítendő gyerekfuttatók (javaslat):**
- a `test_path_bridge_01b` saját gyerekfuttatója;
- a `test_headless_profiles` és a `test_profile_regressions` `-E` nélküli gyerekei.

Ezek forráskötése rendben van. A megerősítés külön feladat lenne.
