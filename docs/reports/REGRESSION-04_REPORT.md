# REGRESSION-04 – riport

**Dátum:** 2026-12-02 · **Ág:** `evolve-03` · **HEAD:** `a964bdf` (tag `math-01-16`) · **Python:** `.venv-dev` 3.9.6, nincs telepítés
**Feladat:** [REGRESSION-04.md](../../REGRESSION-04.md). A SOURCE-VALIDATION utáni kódállapot minősítése a CHECKPOINT-04-hez; csak ellenőrzés történt.
**Bizonyítékok:** [`headless_results/regression_04/`](../../headless_results/regression_04/). Ellenőrzőösszeg-lista: `checksums.sha256`. Összesítés: [`summary.json`](../../headless_results/regression_04/summary.json); ebben minden állapot a bizonyítékfájlokból számolt, egyik sincs kézzel beírva.

Nem történt:
- javítás vagy forrásmódosítás;
- törlés, stage, commit vagy tag;
- GUI-fejlesztés vagy GUI-újrafuttatás;
- G-code vagy gépmozgás;
- SUPPORTFREE-implementáció;
- döntés jóváhagyása.

Az utasításfájlok a helyükön maradtak.

## Eredmény

| Tétel | Állapot | Lényeg |
|---|---|---|
| **REGRESSION-04 (integrált regresszió)** | **PASS** | Egyetlen futás: pipeline, machine, learning, render, harness. Az eredmény 720 felső szintű teszt (ebből 32 wrapper) és 460 gyerekteszt, vagyis **1148 egyedi teszt**. Nincs kihagyás, hiba vagy error, a kilépési kód 0. |
| R0 – alapállapot (előtte és utána) | PASS | HEAD, ág, üres index, profilváltozó nincs beállítva. A manifest `97399d55…` fájlonként azonos a SOURCE-VALIDATION utáni állapottal. A regiszter `a9c1d251…`. Megmagyarázatlan drift nincs. |
| R1 – csomagok és regiszter | PASS | A discovery minden csomagban multihalmazként egyezik a regiszterrel, a futtatott ID-k pedig a discoveryvel. Számok: 154 / 325 / 133 / 6 / 102. |
| R2 – gyerektesztek | PASS | 32 hatókör, 460 ID, mind a regiszter szerint; ebből a PATH-BRIDGE 42 ID. Minden gyerek `-E -B` alatt fut, a `core` a v2.0.12-ből töltődik, a profil szanitizált. |
| R3 – eredet, történeti tesztek | PASS (elszámolva) | Aktív csomagban nincs idegen `versions/` gyökér. Pipeline: 7 fájl (73 teszt) a v2.0.11-hez kötődik. Learning: 6 teszt futásidőben v2.0.11-es kódot használ. Mindkettő a regiszterben deklarált történeti rész. |
| R4 – GUI 86/86 | **újrahasznosítva** | A bemenetei nem változtak, ezért nem futtattam újra (4. fejezet). |
| R5 – checkpoint-konzisztencia | 16/18 aktuális OK; 2 történeti kötés **FAIL** | A két FAIL a motor-hash történeti kötése (A4/F2-B). **Nem számít átmenőnek** (5. fejezet). |
| R6 – változatlanság | PASS | A teljes fa stat-pillanatképe (venv és tanuló-DB is) a futás és a próbák előtt és után azonos. Az identitás bájtra azonos. |
| CHECKPOINT-04 | **NOT_READY** | Hiányzik: döntések (A1–A3, D2–D5, N1–N3), új stage-manifest és seal, lezárás, visszaállítási minősítés. |
| Gyártási készültség | **NOT_READY** | Nincs G-code- vagy exportút. Az M20 `SIMULTANEOUS_DEPOSITION` és `TIME_LAW` UNRESOLVED, a fizikai képességek igazolatlanok. A regresszió PASS-a ezekről nem mond semmit. |

## 1. Alapállapot (R0)

| Ellenőrzés | Érték | Forrás |
|---|---|---|
| HEAD / ág / index / stash | `a964bdf53374491d0c3baadadefc3285d404700e` / `evolve-03` / üres / 0 | `state_{pre,post}.json`, `g0_{pre,post}.json` |
| Profil | A `FIVEAXIS_MACHINE_PROFILE` nincs beállítva, ezért a `config-v1.2` (default) érvényes | `identity_{pre,post}.json` (bájtra azonosak) |
| Identitás | Motor `b1d8b3901ba8…`. A `config-v1.2` értékei: `mcfg-5fd2239aed36b1a4`, gép `c69fab729cff2435e904`, világ `66edf433018d5d1aa76e`, regiszter `geo-411b05127389ebe51fac`, config `2247aacd…c668` | `identity_post.json` |
| Kódmanifest | `97399d5542165b902f9467c6bef14587a0ceadb786b573a720983ade483c6009`, 259 fájl. A SOURCE-VALIDATION módszerével számoltam, és fájlonként azonos a SV `manifest259_post.json`-nal. | `g0_post.json`, `manifest_{pre,post}.json` |
| Tesztregiszter | `a9c1d251b801461ccf22d5dfe27c90d1e75ae2f1618c167d1dbcc84c64c70431` | `g0_post.json`, `verify_run.json` |
| Drift a SOURCE-VALIDATION óta | A porcelain szerint csak a SV saját kimenetei és a `REGRESSION-04.md` jelentek meg; megmagyarázatlan nincs. A fa-diff a SV végső pillanatképéhez képest: +`REGRESSION-04.md`, +`SOURCE-VALIDATION_REPORT.md`. | `g0_pre.json`, `g0_post.json` |
| SV bizonyítékok | A `checksums.sha256` mind a 215 sora egyezik | `g0_*.json` |
| Tanuló-DB | A stat (méret, mtime, ctime, inode) a futás előtt, után és a SV-hez képest is azonos | `state_{pre,post}.json` |
| Követett törlések | Ugyanaz a 7 fájl, egyiket sem állítottam vissza | `manifest_issues.json` |

## 2. Integrált regresszió (R1, R2)

```
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py \
  --suite pipeline --suite machine --suite learning --suite render --suite harness \
  --suite-timeout 3600 --out headless_results/regression_04/run
```

A futás 2026-12-02 17:56:18 és 18:14:23 (UTC) között zajlott, a kilépési kód 0.
- A futtató sha-ja `86885112…`, a child_protocol sha-ja `2971ae5d…`; mindkettő azonos a GUI-futáséval.
- Nem volt `--select` és nem volt újrapróbálás.
- A környezetből a `PYTHON*` és a profilváltozó eltávolítva (nem is volt beállítva). Beállítva: `QT_QPA_PLATFORM`, `QT_API`, ideiglenes `MPLCONFIGDIR`, `FIVEAXIS_CHILD_RECORD_DIR`.

| Csomag | Állapot | Felső szint | Wrapper / plain | Gyerek | Egyedi | Kihagyás / hiba / error | Exit | Idő | Kontextus | `core` (betöltéskor → a futás után) |
|---|---|---|---|---|---|---|---|---|---|---|
| pipeline | COMPLETED | 154 | 32 / 122 | 460 | 582 | 0 / 0 / 0 | 0 | 319 s | MIXED_ACTIVE_AND_HISTORICAL | v2.0.11 → v2.0.11 (3. fejezet) |
| machine | COMPLETED | 325 | 0 / 325 | 0 | 325 | 0 / 0 / 0 | 0 | 603 s | ACTIVE | gyökér `core/__init__.py` (átirányító) → ugyanaz; 62 → 63 modul a v2.0.12-ből |
| learning | COMPLETED | 133 | 0 / 133 | 0 | 133 | 0 / 0 / 0 | 0 | 66 s | ACTIVE_WITH_HISTORICAL_PARTS | átirányító → átirányító; a futás után +9 v2.0.11 modul, +1 script |
| render | COMPLETED | 6 | 0 / 6 | 0 | 6 | 0 / 0 / 0 | 0 | 2 s | ACTIVE | v2.0.12 → v2.0.12 |
| harness | COMPLETED | 102 | 0 / 102 | 0 | 102 | 0 / 0 / 0 | 0 | 79 s | TEST_INFRASTRUCTURE | nincs `core` |
| **Összesen** | | **720** | **32 / 688** | **460** | **1148** | **0 / 0 / 0** | **0** | | | |

A GUI csomag (86) nincs ebben a futásban. A bizonyítéka újrahasznosított (4. fejezet). Vele együtt a lefedettség 806 felső szintű és 1234 egyedi teszt.

**Független újraszámolás** ([`verify_run.json`](../../headless_results/regression_04/verify_run.json), `probes/verify_run.py`). A rekordokból újraszámolt összegek egyeznek a futtatóéval (720 / 32 / 460 / 1148, 0 kihagyás). A számolás dupla számlálás nélküli: a wrapper egy felső szintű teszt, a gyerekei egyszer számítanak.
- Csomagonként:
  - discovery = regiszter (multihalmaz);
  - a futtatott ID-k = discovery;
  - nincs duplikált ID;
  - minden kimenet `success`;
  - loader-hiba nincs;
  - `ignore_environment = dont_write_bytecode = 1`;
  - a profilváltozó induláskor `None`.
- **Gyerekek (32/32 OK):**
  - pontosan egy ítélet hatókörönként, `ok: true`, üres `problems`;
  - argv `-E -B`;
  - profil `sanitized`;
  - a rekord ID-i = regiszter ID-i;
  - `tests_run` = ID-szám;
  - `core_file = versions/v2.0.12/source/core/__init__.py`;
  - idegen `versions/` modul nincs;
  - a profilváltozó induláskor, importkor és a végén is `None`;
  - a wrapper ID felfedezett és `success`.
  - A 13 gyerek, amely betölti a `machine_profiles`-t, `default_profile = config-v1.2`-t rögzít. A többi 19 `None`-t, mert ott a modul nincs betöltve.
- **PATH-BRIDGE-01B:** 42/42 gyerek-ID a regiszter szerint, mind `success`, a v2.0.12 `core`-ral. A futtató számolja őket, naplós elszámolás nem kell.
- **Ellenőrzési megjegyzés:** a próba első változata ([`verify_run_v1_strict.json`](../../headless_results/regression_04/verify_run_v1_strict.json)) 20 problémát jelzett. Két feltétele szigorúbb volt a rögzített szerződésnél:
  1. mindig `default_profile = config-v1.2`-t várt, holott a child_protocol ezt csak a `machine_profiles` betöltésekor rögzíti (`sys.modules`-ból);
  2. aktív csomagnál a v2.0.12 `core/__init__.py`-t várta. A machine csomagban viszont a `core` csomagobjektum a gyökérbeli kompatibilitási réteg, amely a v2.0.12 core-könyvtárat teszi a `__path__` elejére. Ugyanez látszik a SV discovery-rekordjában is.

  A V2 (`probes/verify_run.py`) a pontos tulajdonságot ellenőrzi:
  1. `config-v1.2`, ha a modul betöltött, különben `None`;
  2. a gyökér `core` pontosan 1 modult ad, bájtra egyezik a manifesttel, és idegen `versions/` gyökér nincs.

  Ezzel a V2 PASS. Tesztet nem futtattam újra, csak a próba feltételét pontosítottam. Mindkét kimenet megmaradt.

## 3. Eredet és a történeti tesztek elszámolása (R3)

A fájlonkénti kötést a [`historical.json`](../../headless_results/regression_04/historical.json) rögzíti (`probes/historical.py`):
- minden pipeline- és learning-tesztfájlt külön, friss `-E -B` processzben fedeztem fel;
- ehhez a futtató saját `suite_child('discover', …, <fájl>)` útját használtam;
- tesztet ez nem futtat.

Mind az 55 discovery tiszta volt.

**Pipeline (154 = 32 + 28 + 21 + 73):**

| Csoport | Felső szint | Eredet |
|---|---|---|
| 32 child-protocol wrapper | 32 (+460 gyerek) | A gyerekek a v2.0.12-ből futnak, rekorddal igazolva (2. fejezet) |
| `test_headless_profiles` (8), `test_profile_regressions` (20) | 28 | Alprocesszes tesztek `-E -B`-vel és eredet-assertekkel (SOURCE-VALIDATION) |
| `test_active_source_export` (2), `test_closing_audit` (2), `test_export_source` (3), `test_requalify_export` (6), `test_task_02_07_06b_0` (8) | 21 | Fájl- és exportszintű ellenőrzések; a suite processzben nem töltenek aktív `core`-t |
| **Történeti, betöltéskor v2.0.11:** `test_beam_plate_study` (10), `test_head_position_validation` (8), `test_logcode` (11), `test_motion_transition_study` (10), `test_reference_layer_sequence` (19), `test_reference_plane_slicing` (9), `test_requalify_study` (6) | **73** | Pontosan a regiszter-megjegyzés szerinti 7 fájl. Átmentek, de **nem aktívforrás-bizonyítékok**. Az aktív megfelelőjük részben a `*_active` wrapper. |

A pipeline suite processzének `core`-ja ezért a v2.0.11. A futás után sincs benne v2.0.12-es modul (gyökerek: `tests` 47, `versions/v2.0.11/source` 28, `scripts` 1, `<root files>` 1). Az aktív kódot itt kizárólag a gyerek- és alprocesszek futtatják, ellenőrzött eredettel.

**Learning (133 = 127 aktív + 6 futásidőben történeti):**
- A 6 teszt: `test_kin02.PipelineStoreTests` (5) és `test_fix01.CubeDivergenceTests.test_ablation_attributes_each_change`.
- Ezek a `scripts/kin02_kinematic_reference.py`-on (`LEARNING = versions/v2.0.11/source/core/learning`) és a `scripts/evolve01_fix01_cube_ablation.py`-on (`MACHINE_REL` v2.0.11, referencia-commit `34d84e5`) keresztül 9 v2.0.11-es modult és 1 scriptet töltenek.
- Betöltéskor a learning csomag kizárólag v2.0.12-es (a gyökér-átirányítóval).
- A regiszter ezt deklarálja (`ACTIVE_WITH_HISTORICAL_PARTS`).

**Aktív csomagok:**
- A **machine** (325) és a **render** (6) betöltéskor és a futás után sem tölt más `versions/` gyökeret.
- A machine `core` csomagobjektuma a gyökér `core/__init__.py` átirányító. Ez 1 modul, a manifestben bájtra egyezik; az összes `core.*` almodul a v2.0.12-ből jön.

## 4. GUI 86/86 – újrahasznosított bizonyíték (R4)

A SOURCE-VALIDATION `runs/gui` futása (16:11:49–16:13:30 UTC, 86/86, 0 kihagyás, `core` v2.0.12) **köti** a mostani állapotot. Ezért nem futtattam újra ([`gui_binding.json`](../../headless_results/regression_04/gui_binding.json)):
- A futtató, a regiszter és a child_protocol sha-ja azonos a GUI-futás rögzítésével.
- A 259 fájlos manifest (benne a teljes `core/ui` és a `fiveaxis_headless.py`) fájlonként azonos a SV utáni manifesttel. A legújabb manifestfájl (`scripts/test_id_registry.json`, 16:06:48 UTC) a GUI-futás indulása előtti.
- A venv változatlan a SV végső fa-pillanatképe óta. Az interpreter ugyanaz a 3.9.6, és a profil alapértelmezett.
- A megőrzött GUI-futásfájlok a saját rögzített sha-juk szerint épek.

Bemeneti eltérés nincs, ezért nincs mit jelenteni.

## 5. Checkpoint-konzisztencia: aktuális bizonyíték és történeti kötések (R5)

Minden meglévő ellenőrző a `headless_results/regression_04/consistency/` alá írt:
- a próbák `probes/script_origin.py` alatt futottak (`-I -B`, írás-bezárás);
- a `claims.py` `probes/run_cmd.py` alatt futott, `OUT` felülírással.

Egyik sem írt máshová: a blokkolt írások listája üres.

| Ellenőrző | Eredmény | Besorolás |
|---|---|---|
| `checkpoint_04/probes/engine_hash.py` | A jelenlegi fa `b1d8b390…`. Ugyanez a fa a HEAD `motion_5d.py`-jával `36a68016…`. A diff ugyanaz, három helyen: `Motion5DEngine.__init__`, `engine_for`, és az `engine_for` hívása, mindhárom az alapértelmezett profil feloldása. | **Aktuális:** azonos a CHECKPOINT-04 mérésével |
| `checkpoint_04/probes/consistency.py` | **16/18 OK.** Minden ellenőrzés ítélete azonos a CHECKPOINT-04-ével. | A 16 OK aktuális bizonyíték: profilidentitások, Motion5D-kapu, M18/M19/M20 profilkötés, M19 tórusz bitre, kiértékelő-cache, tanuló-DB configok, fogyasztók. |
| – FAIL: „engine_sha256 equals HEAD and the stored evidence” | Jelenlegi `b1d8…`; a HEAD és mind az öt tárolt bizonyíték (EVOLVE-03 BEST_PATH, M20 evidence, PATH-POST-01 FRESH_VERIFY, STABILIZE-01 contracts, EVOLVE-02B T1 checkpoint) `36a6…` | **Történeti kötés (A4 / F2-B). Nem átmenő.** |
| – FAIL: „stored EVOLVE-02B checkpoint engine identity = current engine” | Csak az `engine_sha256` mező tér el | **Történeti kötés.** Az eltérést az `Optimizer.compatible` biztonságosan elutasítja, nem használja újra tévesen. **Nem átmenő.** |
| `checkpoint_04/probes/claims.py` (EXFIX-01-állítások) | **6/7 OK.** FAIL: „17 EXFIX-01 files equal manifest_final” | **Történeti kötés.** A 7 eltérő fájl mind egy rögzített későbbi változásnak tulajdonítható, és bájtra azonos a SV utáni manifesttel: `fiveaxis_headless.py`, `sphere_fast_calibration.py`, `reference_plane_preview.py` → A1; `test_profile_consistency.py` → A1 és FIX-R2 F1; `test_nonplanar_profile_context.py` → FIX-R2 F1; `test_headless_profiles.py`, `test_profile_regressions.py` → SOURCE-VALIDATION. A CHECKPOINT-04 idején 7/7 volt, mert az a mérés a 22:44-es változások előtt készült. |
| `scripts/check_core.py plan` (EVOLVE-03 és PATH-POST-01 `CHECK_CORE_EVIDENCE`) | Mindkettő `FULL`: `ENVIRONMENT_CHANGED`, `INFRASTRUCTURE_CHANGED` (29 változott, 76 új fájl) | A régi bizonyíték nem használható újra; teljes regresszió kell. **Ez a futás azt adta meg.** |
| M18–M20 `BOUND_EVIDENCE` (AST-ből olvasva) | M18: 7/12, M19: 9/17, M20: 6/17 egyezik. A FIX-R2 idején 9/12, 12/17, 10/17 volt. | **Történeti kötés.** Minden elavult sor magyarázott ([`bindings.json`](../../headless_results/regression_04/bindings.json)): a CHECKPOINT-04-kor már elavult (`path_point_evaluator`, `nonplanar_*`); A1 (`task_math_17–19`, `global_route.py`); VERIFY-TEST-HARDEN-01 wrapper-migráció (`test_evaluator_hygiene`, `test_global_route`, `test_nonplanar_layers`, `test_nonplanar_deposition`; a migration.json `sha256_after` = mostani). |
| SOURCE-VALIDATION kaszkád | Mind a 109 rögzítés a SV-ben leírt állapotban: 90-et a SV fordított meg, 19 már előtte is elavult volt. A szerkesztett fájlok hash-e azóta változatlan. | **Történeti kötés (N1).** Élő újraellenőrző fogyasztók: EVOLVE-02A/02B/03, PATH-BRIDGE-01B/01C, PATH-POST-01, valamint az ARCH-CLEAN, SUPPORTFREE-00, HARDEN-01 és TEST-MIGRATE pillanatképei. |

Nem alkalmazható ellenőrzők:
- `scripts/verify_checkpoint_stage.py`: stage-elt indexet, manifestet és seal-t igényel. Stage tilos; a tesztjei a harness 102/102 részei.
- `checkpoint_04/probes/verify_staged.py` és `inventory.py`: stage-et igényelnek, illetve a történeti `checkpoint_04/` alá írnak.
- `checkpoint_04/probes/regression.py`: a régi, szövegelemző teljes futás (benne a GUI is), amely `checkpoint_04/`-be ír. A `run_tests.py` run-manifestje kiváltja.

A történeti kampánykapuk BLOCKED vagy elavult állapotban maradnak: EVOLVE-02A/02B/03, PATH-BRIDGE-01B/01C, PATH-POST-01, CHECK-CORE-01. Az M20 `SIMULTANEOUS_DEPOSITION` és `TIME_LAW` UNRESOLVED. **Egyik sem számít átmenőnek.**

## 6. Változatlanság (R6)

| Ellenőrzés | Eredmény |
|---|---|
| Teljes fa stat (méret, `mtime_ns`; 22 979 fájl, benne a `.venv-dev`, a `learning_db/`, minden `headless_results/` és a `.git` index és refs) | A futás előtt, után és az összes próba után azonos (added, removed, changed üres) |
| Porcelain-bejegyzések (útvonal, állapot, sha256) | `state_pre` = `state_post` (54 M, 7 D, 1560 ??) |
| Forrás (259 fájl), regiszter, SV bizonyíték | Azonos (lásd 1. fejezet) |
| Identitás | `identity_pre.json` = `identity_post.json`, bájtra |
| Tanuló-DB | A stat azonos; a futás nem írt bele |

## 7. Nyitott checkpoint-döntések (egyiket sem hoztam meg)

| # | Kérdés | A REGRESSION-04 hozzájárulása | Állapot |
|---|---|---|---|
| A1 | Bekerülhetnek-e a 22:44–22:49-es változások (11 `.py` + EXFIX-01 riport)? | Mind a 11 fájl a 97399d55 manifestben van, és a teljes regresszió PASS rajtuk. Az EXFIX-01-állítás eltérése ezeknek tulajdonítható (5. fejezet). | PENDING |
| A2 | Regiszter: 13 PENDING bejegyzés (1–10. és 12–14.) és a #11 diffje | A regiszter változatlan (`a9c1d251`). Mind az 5 futtatott csomag discoveryje egyezik vele, a 460 gyerek-ID is. | PENDING |
| A3 | A 7 követett törlés | 2 áthelyezésként rögzíthető: `ARCHITECTURAL_INVARIANTS.md` → `docs/` (blob `315ecb63`) és `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` → `docs/instructions/` (blob `6fb6ad2e`); a git blob azonos. 5 törlésként: `CHECK-ARCH-01_Codex.md`, `TASK-CHECKPOINT-01/02_Codex.md`, `TASK-MATH-07/08_Codex.md`. | PENDING |
| D2 | Szándékos volt a 21 eltűnt utasításfájl? | Változatlan | PENDING |
| D3 | A H01–H04 kizárása (7 generált fájl) | Változatlan (javaslat: kizárni) | PENDING |
| D4 | A SUPPORTFREE-00 audit felvétele | Változatlan | PENDING |
| D5 | Ideiglenes mentés a commit előtt | Változatlan: erősen ajánlott, a munka csak a munkafában van | PENDING |
| N1 | A 90 megfordult történeti hash-rögzítés elfogadása | Mind magyarázott, a SV óta változatlan (5. fejezet) | PENDING |
| N2 | `evolve_03.py`: a törölt követett fájl „nem tiszta” | Változatlan | PENDING |
| N3 | A checkpoint kötése a `97399d55…` manifesthez | A REGRESSION-04 ehhez kötődik, a minősítés erre vonatkozik | PENDING (döntés a tiéd) |

## 8. Maradék történeti utasításfüggőségek

Statikus, AST-alapú vizsgálat: [`instr_deps.json`](../../headless_results/regression_04/instr_deps.json), `probes/instr_deps.py`. Aktív termékkód vagy aktív teszt egyetlen hiányzó utasításfájlt sem olvas.

| Hely | Függőség | Hatás |
|---|---|---|
| `scripts/evolve_03.py`, `scripts/path_bridge_01c.py` | Az `EVOLVE-03_v2.0.12_PATH-BRIDGE-01B_UTAN_Codex.md` és a `PATH-BRIDGE-01C_NUMERIKUS_MAGASSAG_Codex.md` sosem volt a repóban | A gate0 `instructions_complete = False`, és a történeti kapu BLOCKED marad (01C-nél korai `return 2`). Összeomlás nincs (SV). |
| `scripts/task_math_18/19/20.py` `state()` | `TASK-MATH-17…20_Codex.md` nincs meg | Csak leíró: „absent” sor a state-ben |
| `scripts/task_02_07_06a_1_closing_audit.py:319` | A gyökér `TASK-02_07_06A_1_CLOSING_AUDIT.md`-t olvassa, ami ma csak a `docs/reports/` alatt van | A történeti script fő útja újrafuttatáskor `FileNotFoundError`-t adna. A `test_closing_audit` csak a lezárási listát ellenőrzi, és átment. |
| `headless_results/*/probes/*.py` (12 történeti próba) | Törölt vagy soha be nem került utasításfájlokra hivatkoznak (pl. `TASK-MATH-17…20_Codex.md`, `TASK-STABILIZE-01_Codex.md`, `TEST-MIGRATE-01-FIX-01.md`, `TASK-CHECKPOINT-04_Codex.md`) | Időponthoz kötött bizonyíték; nincs élő fogyasztója |
| A 259 fájlos manifestmódszer | Név szerint felsorolja a gyökér `SUPPORTFREE-00.md` utasításfájlt (nem követett) | Ha az utasításfájlokat kizárjuk vagy töröljük, a módszer (és vele a `97399d55` érték) frissítendő. Ezért maradt minden utasításfájl a helyén. |
| `machine_geometry.py:408` `'MECHANICAL_VALIDATION.md'` | Forráscímke (`GeometrySource.version`), nem fájlolvasás | Nincs futásidejű hatás |

## 9. Manifest- és kizárási kérdések

A forrás: [`manifest_issues.json`](../../headless_results/regression_04/manifest_issues.json).

1. **A történeti stage-lista elavult.** A `checkpoint_04/stage_paths.txt` 291 útvonalat tartalmaz, a jelenlegi porcelain viszont 1621-et. 1330 jelenlegi útvonal hiányzik belőle, többek között:
   - a HARDEN-01, SV, TEST-MIGRATE, ARCH-CLEAN, FIX-R2 és SUPPORTFREE bizonyítékai;
   - 11 riport;
   - 3 harness-fájl;
   - az új `docs/` fájlok.

   A CHECKPOINT-04-hez új manifestet és seal-t kell készíteni (`verify_checkpoint_stage.py` séma). A régi lista nem használható.
2. **Utasításfájlok a gyökérben:**
   - 4 nem követett: `CHECKPOINT-04-PREFLIGHT.md`, `REGRESSION-04.md`, `SOURCE-VALIDATION.md`, `SUPPORTFREE-00.md`;
   - 7 követett törlés (A3).

   A „nem kerül be” szabály szerinti kizárásuk előtt a manifestmódszert frissíteni kell (8. fejezet).
3. **A V1 stage-verifier a törléseket és az átnevezéseket elutasítja.** Az A3 (2 áthelyezés + 5 törlés) a jelenlegi `verify_checkpoint_stage.py` V1 sémával nem modellezhető, ezért a checkpoint előtt döntés kell a kezelésükről.
4. **Generált kimenetek:**
   - H01–H04 (7 fájl), D3;
   - `source_validation/runs/negctl/` (a meghajtó önellenőrzése).

## 10. Legkisebb szükséges javítás

A regresszióhoz nem kell javítás: nincs hiba, error, kihagyás vagy megmagyarázatlan drift. A checkpoint előtt, külön feladatban, a te döntéseid után:
1. A1–A3, D2–D5, N1–N3 eldöntése.
2. Az utasításfájlok kezelése: kizárás vagy áthelyezés, a 259 fájlos manifestmódszer frissítése (`SUPPORTFREE-00.md`), majd új manifest-digest.
3. Új stage-manifest és seal a teljes jóváhagyott halmazra, a törlések és áthelyezések V1-en kívüli kezelésével.
4. Lezárás és visszaállítási minősítés.

## 11. Bizonyítékok (`headless_results/regression_04/`)

| Fájl / mappa | Tartalom |
|---|---|
| `state_{pre,post}.json`, `g0_{pre,post}.json`, `manifest_{pre,post}.json`, `identity_{pre,post}.json` | alapállapot, manifest, identitás |
| `tree_{pre_run,post_run,post_probes}.json` | teljes fa stat-pillanatképei |
| `run/` | futtatói kimenet: `run_manifest.json`; csomagonként discovery, execution és napló; 32 gyerekrekord, ítélet és napló |
| `logs/regression_console.log`, `logs/run_start.txt` | konzolnapló, kezdési és befejezési idő |
| `verify_run.json` (V2), `verify_run_v1_strict.json` | független futásellenőrzés |
| `historical.json`, `historical/` | fájlonkénti kötés, egyfájlos discovery-rekordok |
| `gui_binding.json` | a GUI 86/86 kötése |
| `consistency/` | `engine_hash`, `consistency`, `claims` (átirányított `OUT`), `check_core_*` tervek, eredetrekordok |
| `bindings.json` | aktuális és történeti kötések szétválasztása |
| `instr_deps.json`, `manifest_issues.json` | utasításfüggőségek, manifest- és kizárási kérdések |
| `summary.json`, `checksums.sha256` | számolt ítéletek, ellenőrzőösszegek |
| `probes/` | minden használt szkript |
