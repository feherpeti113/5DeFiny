# TASK-CHECKPOINT-04 · Ellenőrzés és checkpoint-előkészítés

**Dátum** 2026. november 30.  
**Alap** v2.0.12, `evolve-03`, HEAD `a964bdf` (tag: `math-01-16`) és a nem commitolt munkafa  
**Hivatkozás** [EXMATH-00](EXMATH-00_REPORT.md), [EXFIX-01](EXFIX-01_REPORT.md)  
**Mód** `VERIFY_AND_CHECKPOINT`. Forrás, teszt, config és adatbázis nem változott; nincs stage, commit vagy tag.

## Eredmény: **PARTIAL**

| Kapu | Eredmény | Lényeg |
|---|---|---|
| GATE-0 állapotleltár | **PASS** | 326 útvonal (24 módosított követett, 302 követetlen). Mind besorolva, a besorolás a korábbi bizonyítékok hash-eivel igazolt, eltérés nincs. Az EXFIX-01 jelentés gépi állításai 7/7 rendben; két kihagyást rögzítettem. |
| GATE-1 teljes regresszió | **FAIL** | 732 tesztből 730 OK. A pipeline 2 betöltési hibát ad, ezért 18 EXFIX-01 teszt nem futott le benne. Önállóan ezek zöldek; az ok tesztizoláció, nem matematikai forráshiba. 0 kihagyás. |
| GATE-2 konzisztencia | **PARTIAL** | A próba 18 ellenőrzéséből 16 OK. A két hiba közös oka: az `engine_sha256` megváltozott, ezért a tárolt motorhoz kötött bizonyítékok és checkpointok nem tölthetők vissza. Elutasításuk biztonságos. |
| GATE-3 checkpoint-előkészítés | **PASS** | 268 jelölt és 58 kizárás a [commit_candidates.txt](../../headless_results/checkpoint_04/commit_candidates.txt) fájlban. A parancsok javaslatok, nem futottak. |

**Az EXFIX-02 még nem kezdhető meg.** Előtte két kis javítás kell, külön engedéllyel (F1, F2 az 5. pontban), majd a pipeline és a konzisztencia-próba újrafuttatása és a checkpoint commit.

## 1. GATE-0 · Állapotleltár

**Git állapot**

- HEAD: `a964bdf53374491d0c3baadadefc3285d404700e`, branch `evolve-03`, a HEAD-en tag: `math-01-16`.
- Index: üres.
- `git diff --stat HEAD`: 24 fájl, +4846 / −340 sor.
- A regresszió előtti és utáni leltár azonos: semmi nem jött létre, és semmi nem változott ([compare_pre_post_regression.json](../../headless_results/checkpoint_04/compare_pre_post_regression.json)).

**Besorolás**

Minden útvonal SHA-256-ja a [manifest.json](../../headless_results/checkpoint_04/manifest.json) fájlban és az [inventory_post_regression.json](../../headless_results/checkpoint_04/inventory_post_regression.json) fájlban van. A besorolás a STABILIZE-01 staging-manifest, a SOURCE-FIX-01 delta és az EXFIX-01 `manifest_final` hash-ein alapul, nem csak az útvonalon. Szkript: [inventory.py](../../headless_results/checkpoint_04/probes/inventory.py).

| Eredet | Fájl | Ebből forrás / teszt |
|---|---:|---|
| MATH-16B | 7 | `collision.py`, `test_evaluator_hygiene.py` |
| MATH-17 | 9 | `global_route.py` (követetlen), `test_global_route.py` |
| MATH-18 / 19 / 20 | 13 / 9 / 11 | burkolók, futtatók, jelentések, bizonyítékok |
| MATH-18/19/20 + EXFIX-01 | 3 | `nonplanar_layers.py`, `nonplanar_deposition.py`, `nonplanar_motion.py` (követetlen) |
| MATH-16B + SOURCE-FIX-01 | 1 | `path_point_evaluator.py` |
| MATH-16B–20 + STABILIZE-01 + SOURCE-FIX-01 | 2 | `docs/reports/logics/check.md`, `check1.md` |
| SOURCE-FIX-01 | 79 | `test_evaluator_cache_identity.py`, jelentés, bizonyítékok |
| STABILIZE-01 | 65 | jelentés, bizonyítékok (csak ellenőrzés volt, forrást nem módosított) |
| EXFIX-01 | 62 | `machine_profiles.py`, `motion_5d.py`, `main_window.py`, `reference_plane_preview.py`, `fiveaxis_headless.py`, `sphere_fast_calibration.py`, README, 7 tesztfájl, jelentés, bizonyítékok |
| EXMATH-00 | 7 | csak olvasó audit jelentései |
| kizárt | 58 | lásd 4. pont |

**Aktív v2.0.12 források**

- 6 követett és módosított forrásfájl: `collision`, `machine_profiles`, `motion_5d`, `path_point_evaluator`, `main_window`, `reference_plane_preview`.
- 3 követett és módosított teszt a forrásfában: `test_machine_profiles`, `test_profile_activation`, `test_machine_profile_gui`.
- 4 követetlen forrás: `global_route`, `nonplanar_layers`, `nonplanar_deposition`, `nonplanar_motion`.
- A config JSON változatlan: `2247aacd…`.

**Az EXFIX-01 jelentés állításai**

A gépi ellenőrzés eredménye: [exfix01_claims.json](../../headless_results/checkpoint_04/exfix01_claims.json).

- A 17 EXFIX-01 fájl a jelentés óta nem változott.
- A 8 őrzött fájl változatlan.
- A `pre_worktree` másolatok egyeznek a rögzített hash-ekkel.
- A célzott futás (14 futás, 248 eredmény, 0 kihagyás) és a mutációs próba bizonyítéka megvan.
- Nincs stage vagy commit.
- A jelentés mind a 46 relatív hivatkozása feloldható.
- A futásidejű állításokat (azonosítók, kapu, M19 bitre azonos) a GATE-2 újramérte: igazak.

**Két kihagyás az EXFIX-01 jelentésben**

1. **`engine_sha256` változás.** A jelentés szerint a Motion5D „kapu nem változott”. Ez igaz, de nem mondja ki, hogy a `Motion5DEngine.__init__` egysoros változása a motor forráshash-ét `36a68016…`-ről `b1d8b390…`-ra változtatta (lásd 3. pont).
2. **M20 bridge-azonosítók.** Az új M20 bridge-azonosítók eltérnek az M20 bizonyítékétól, mert a bridge identitása tartalmazza az `engine_sha256`-ot és a módosított `nonplanar_*.py` fájlok hash-ét. Ezt a jelentés szintén nem mondja ki.

## 2. GATE-1 · Teljes regresszió

**Futtatás**

- Egyszer futott, újrapróbálás nélkül: `python -B scripts/run_tests.py`, mind az öt csomag.
- Környezet: `FIVEAXIS_MACHINE_PROFILE` eltávolítva, offscreen Qt, `PYTHONDONTWRITEBYTECODE=1`.
- 17:19-kor indult, falióra-idő 1142 s.
- Napló: [regression_full.log](../../headless_results/checkpoint_04/logs/regression_full.log). Összesítő: [regression_summary.json](../../headless_results/checkpoint_04/regression_summary.json).

| Csomag | Terület | Teszt | Eredmény | unittest idő (s) |
|---|---|---:|---|---:|
| pipeline (`tests/`) | geometry/mesh, slicing/extrusion, pipeline, MATH-01–20 burkolók, headless/profil, EXFIX-01 | 182 | **FAILED (errors=2)** | 269,9 |
| machine | kinematika, ütközés, Motion5D, profilok | 325 | OK | 673,7 |
| learning | DB, EVOLVE, checkpoint, M17-függőségek | 133 | OK | 76,7 |
| render | render-geometria | 6 | OK | 0,1 |
| gui | `test_[hm]*.py`, offscreen | 86 | OK | 103,3 |
| **összesen** | | **732** | **730 OK, 2 ERROR, 0 kihagyás** | |

A csak kilépési kódot vizsgáló MATH-16B/17 burkolók gyermektesztjei külön is lefutottak, hogy a darabszám és a kihagyás látsszon: `test_evaluator_hygiene` 8 OK, `test_global_route` 9 OK, 0 kihagyás. Az M18–M20 és a SOURCE-FIX-01 burkolója maga ellenőrzi a darabszámot. Hosszú generációs kampány vagy teljes kalibráció nem indult. A tanulási adatbázis mérete és `mtime_ns` értéke változatlan.

**Hiba E1–E2: az EXFIX-01 két új pipeline-tesztje nem töltődik be a teljes discoveryben**

| | E1 | E2 |
|---|---|---|
| Teszt | `test_nonplanar_profile_context` | `test_profile_consistency` |
| Forráshely | [tests/test_nonplanar_profile_context.py:12](../../tests/test_nonplanar_profile_context.py#L12) `from core.slicing import deposition_process` | [tests/test_profile_consistency.py:38](../../tests/test_profile_consistency.py#L38) `from core.slicing import nonplanar_layers` |
| Hiba | `ImportError: cannot import name 'deposition_process' from 'core.slicing' (versions/v2.0.11/...)` | `ImportError: cannot import name 'nonplanar_layers' from 'core.slicing' (versions/v2.0.11/...)` |
| Érintett tesztek | 3 | 15 |

**Érintett függőség.** A betűrendben korábbi `test_beam_plate_study`, `test_head_position_validation`, `test_logcode` és `test_motion_transition_study` a régi v2.0.11 `core` csomagot tölti be a közös interpreter `sys.modules`-ába. Ezek történeti, v2.0.11-hez kötött vizsgálatok, a hatás modulonkénti importpróbával igazolt.

A projekt ismeri ezt a jelenséget: [tests/test_model_identity.py:400](../../tests/test_model_identity.py#L400) szerint „Several pipeline modules import the v2.0.11 core during discovery”. Ezért futtatja a többi MATH-teszt a gyermekeit friss alfolyamatban (`-E -B __file__`, cwd = aktív forrás). Az EXFIX-01 két fájlja ezt a mintát nem követi, a `sys.path` módosítás pedig már betöltött `core` mellett hatástalan.

**Reprodukció.** Teszt nem fut, csak a betöltés: [repro_pipeline_import_errors.log](../../headless_results/checkpoint_04/logs/repro_pipeline_import_errors.log).

```sh
python -B -c "import unittest; unittest.defaultTestLoader.discover('tests', pattern='test_[bp]*.py')"   # E2
python -B -c "import unittest; unittest.defaultTestLoader.discover('tests', pattern='test_[bn]*.py')"   # E1
python -B -m unittest discover -s tests -p test_profile_consistency.py   # önállóan: 15 OK
```

**Hatás.** A matematikai vagy aktív forrás nem hibás. A 18 teszt önállóan zöld; itt és az EXFIX-01 célzott futásában is lefutott. A teljes regresszióban viszont ellenőrizetlen maradt. A teszteket a feladat szerint nem módosítottam.

## 3. GATE-2 · Konzisztencia

A próba: [consistency.py](../../headless_results/checkpoint_04/probes/consistency.py). Az eredmény: [consistency.json](../../headless_results/checkpoint_04/consistency.json).

| Ellenőrzés | Eredmény |
|---|---|
| config-v1.2 SHA-256 `2247aacd…` | OK |
| config-v1.2 azonosító: `mcfg-5fd2239aed36b1a4`, gép `c69fab729cff2435e904`, világ `66edf433018d5d1aa76e` | OK |
| legacy azonosító: `mcfg-84617f3afca13389`, gép `15270318703e483673b9`, világ `6d8f4e74d4bd442fc3f5` | OK |
| alapértelmezés tiszta környezetben: `config-v1.2` | OK |
| Motion5D geometriai alapkapu az alapprofilon: minden ellenőrzés igaz | OK |
| a kapu blokkolja a módosított geometriát (hipotetikus Z max 290 egy ideiglenes configban), és elutasítja a legacy profilt | OK |
| **`engine_sha256` = HEAD és a tárolt bizonyítékok** | **FAIL** |
| M18 `sequence_id`: azonos geometria és dőléskorlát mellett profilfüggetlen, a `machine_identity` különbözik | OK |
| M19 `plan_id` / `content_sha256` azonos (az azonosító a hash-en kívül van) | OK |
| M20: csak azonos profilú M18+M19 bizonyítékot fogad el. Elutasítva: legacy, vegyes sorozat/modell, azonosító nélküli régi modell | OK |
| M19 tórusz `content_sha256` = M19 bizonyíték, bitre | OK |
| kiértékelő-cache: legacy eredmény nem találat v1.2-n; a régi kulcsnévterű JSONL 0 rekordot tölt | OK |
| Motion5D: idegen profilú szegmens → `INVALID_SEGMENT` / `PROFILE_MISMATCH` | OK |
| **tárolt EVOLVE-02B checkpoint motorazonossága = jelenlegi motor** | **FAIL** (csak az `engine_sha256` tér el) |
| tanulási DB: a `config_id` profilonként eltér, a keresés config-szűkített | OK |
| az M18/M19 azonosítókat aktív forrásban csak az M19/M20 fogyasztja, nincs más cache | OK |
| tanulási adatbázis érintetlen (méret, `mtime_ns` minden futás előtt és után) | OK |

**A két FAIL oka: `engine_sha256`**

- **Mit hash-el.** A [motion_5d.py:1239](../../versions/v2.0.12/source/core/machine/motion_5d.py#L1239) `engine_sha256()` a `Motion5DEngine` osztály teljes forrásszövegét hash-eli.
- **Mi változott.** Az EXFIX-01-ben megtartott előzetes módosítás egy sort cserélt: `mp.load_active_profile(mp.CONFIG_V1_2)` helyett `mp.load_active_profile()` ([motion_5d.py:413](../../versions/v2.0.12/source/core/machine/motion_5d.py#L413)).
- **Ellenőrzés.** Ugyanez a fa a HEAD-beli `motion_5d.py`-vel `36a68016…`-ot ad, a jelenlegi `b1d8b390…`-ot ([engine_hash.json](../../headless_results/checkpoint_04/engine_hash.json)).
- **Érintett tárolt bizonyítékok**, mind a régi `36a68016…`-ot hordozza:
  - EVOLVE-03 `BEST_PATH`,
  - M20 `evidence.json`,
  - PATH-POST-01 `FRESH_VERIFY`,
  - STABILIZE-01 `contracts.json`,
  - EVOLVE-02B checkpoint.

**Következmény**

- **Elutasítás:** ezeket a fogyasztók elutasítják. Ilyen az `Optimizer.compatible` (`IDENTITY:engine_sha256`), az EVOLVE-03 `validate` (`FOREIGN_TASK_IDENTITY`), a PATH-BRIDGE tanúsítványegyezés, a PATH-POST és az M20 `verify_bridge_plan`.
- **Biztonság:** téves újrahasználat nincs, a régi bizonyíték mégsem tölthető vissza vagy folytatható.
- **Tesztek:** a meglévő tesztek frissen számolnak, ezért nem buknak; a learning csomag 133 tesztje OK.

**M18/M19 azonosítók és profilfüggő azonosság**

Az M18 `sequence_id`-be eddig is bekerült a dőléskorlát, ezért a v1.2 (30°) és a legacy (45°) sorozat azonosítója alapból különbözik. Explicit 30°-os legacy sorozatnál az azonosító egyezik, de a `machine_identity` eltér, és az M20 ezt is elutasítja.

Más profilfüggő cache-ek:

| Cache | Kulcs | Hivatkozás |
|---|---|---|
| kiértékelő | config-ujjlenyomat | — |
| tanulási DB | `config_id` | — |
| Motion5D szegmens | profil, ujjlenyomat, config SHA | — |
| határkeresés | `search_config_id` | [boundary_search.py:332](../../versions/v2.0.12/source/core/machine/boundary_search.py#L332) |
| headless/gömb kimenet | profilonkénti mappa | — |

## 4. GATE-3 · A checkpoint előkészítése

**Jelöltek.** A [commit_candidates.txt](../../headless_results/checkpoint_04/commit_candidates.txt) tartalma (SHA-256, M/A, eredet, útvonal):

| Csoport | Fájl |
|---|---:|
| forrás (v2.0.12 + `fiveaxis_headless.py`, `sphere_fast_calibration.py`) | 12 |
| teszt | 13 |
| futtató szkript (`task_math_16b–20`) | 5 |
| jelentés és dokumentum (MATH-16B–20, STABILIZE-01, SOURCE-FIX-01, EXFIX-01, EXMATH-00, `check.md`, `check1.md`, README) | 18 |
| bizonyíték (`headless_results/task_math_16b–20`, `task_stabilize_01`, `task_source_fix_01`, `exfix_01`) | 220 |
| e feladat saját kimenetei (ez a jelentés és `headless_results/checkpoint_04/`) | külön, a [stage_paths.txt](../../headless_results/checkpoint_04/stage_paths.txt) végén |

A jelöltek mérete összesen 7,2 MB, a legnagyobb fájl 0,9 MB (`EXMATH-00_DEPENDENCIES.json`). 5 MB fölött nincs jelölt.

**Kizárva, nem törölve (58 fájl)**

- 16 `TASK-*_Codex.md` utasításfájl; a CHECKPOINT-01–03 sem rögzítette őket.
- `demo/` (23 kép).
- `.vscode/settings.json`.
- `fiveaxis-p1-populacio1.json`, `fiveaxis-retegek1_30D.json` (felhasználói fájlok).
- 16 fájl a `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210746` és `20261126-210753` mappákból (GUI-futás kimenete).

A `.gitignore` miatt sosem jelölt: `learning_db/` (21 GB adatbázis, `-wal`, `-shm`), `.venv-dev/`, `__pycache__/`, a futási `logs/` állományok.

**Javasolt parancsok, NEM futottak**

Csak az F1/F2 döntés, az újrafuttatás és a manifest újragenerálása után érdemes őket kiadni (5. pont). Az ellenőrző szkript eltérő hash-nél megáll.

```sh
cd /Users/macbookpro/Downloads/FiveAxis-Slicer
git diff --cached --name-only | wc -l                                  # 0 kell
git add --pathspec-from-file=headless_results/checkpoint_04/stage_paths.txt
.venv-dev/bin/python -B headless_results/checkpoint_04/probes/verify_staged.py   # exit 0 kell
git diff --cached --stat | tail -1
git commit -F headless_results/checkpoint_04/commit_message.txt
git tag -a math-01-20 -m "TASK-CHECKPOINT-04: MATH-16B–20 + SOURCE-FIX-01 + EXFIX-01"
git status --porcelain=v1 | grep -v '^??'                               # üres kell
```

`git add -A` nincs a parancsok között. A tag neve javaslat (`math-01-20` az eddigi `math-01-06/08/16` sorban); `checkpoint-04` is lehet. A javasolt üzenet: [commit_message.txt](../../headless_results/checkpoint_04/commit_message.txt).

## 5. Javasolt javítások a commit előtt (engedélyt igényelnek, nem végeztem el)

**F1 · tesztizoláció (E1–E2)**

A [test_profile_consistency.py](../../tests/test_profile_consistency.py) és a [test_nonplanar_profile_context.py](../../tests/test_nonplanar_profile_context.py) a többi MATH-teszt burkolómintáját kapja: a discovery egy darabszám- és kihagyás-ellenőrző burkolót lát, a gyermekek friss alfolyamatban futnak az aktív forrásból. Az állítások nem változnak. Ellenőrzés: a pipeline-csomag újrafuttatása, 0 hibával.

**F2 · `engine_sha256` (két lehetőség, döntés szükséges)**

- **A) javasolt:** a [motion_5d.py:413](../../versions/v2.0.12/source/core/machine/motion_5d.py#L413) sor visszaállítása a HEAD-beli szövegre: `mp.load_active_profile(mp.CONFIG_V1_2)`. Az `engine_for(None)` továbbra is a közös szabályt követi; ezt hívja az összes aktív forrás.
  - Profil nélküli közvetlen `Motion5DEngine()` csak két tesztben és a történeti `task_02_07_06b.py`-ban van.
  - Hatás: a hash újra `36a68016…`, így a tárolt EVOLVE-, PATH-BRIDGE-, PATH-POST- és M20-bizonyítékok kompatibilisek maradnak.
  - Ára: `Motion5DEngine()` közvetlen hívásnál nem figyeli a környezeti változót. A kapu amúgy is csak a config-v1.2-t engedi.
- **B)** Az új hash elfogadása. A motorhoz kötött bizonyítékok ekkor történetiek; ha újra kellenek, újra kell generálni őket (EVOLVE-03 elit, PATH-POST, M20).

**Utána**

1. A pipeline és a machine csomag újrafuttatása (F2/A esetén a `test_motion_5d` és a learning is), valamint a [consistency.py](../../headless_results/checkpoint_04/probes/consistency.py).
2. Az `inventory.py snapshot` → `candidates` újragenerálása.
3. A 4. pont parancsai.

## 6. Nem futott és nem igazolt

- Hosszú EVOLVE-kampány, teljes mozgástér-kalibráció, PATH-BRIDGE/EVOLVE-03 GATE-0 kampányfuttatás: nem futott (tiltás).
- Futó, valódi OpenGL-es GUI: csak offscreen tesztek futottak.
- Valódi vezérlő és `printer.cfg`: nem vizsgált.
- Fizikai állapot: `NOT_QUALIFIED`, vezérlő-végrehajtás: `NOT_ESTABLISHED`, változatlanul.
- A 18 EXFIX-01 teszt a teljes regresszión belül nem futott (E1–E2). Önállóan zöldek.

## 7. Az EXFIX-02 megkezdhetősége

**Most nem kezdhető meg.** A munkafa működik, és a matematikai forrásban nincs hiba, de a checkpoint nincs rögzítve, a regresszió nem zöld, és a motorhash-döntés nyitott.

Megkezdhető, ha:

1. az F1 és az F2 (A vagy B) engedéllyel elkészül;
2. a pipeline és a konzisztencia-próba hibátlan;
3. a checkpoint commit és tag a 4. pont szerint létrejön.
