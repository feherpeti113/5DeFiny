# CHECKPOINT-04-PREFLIGHT – a munkafa alapállapot-minősítése

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `a964bdf53374491d0c3baadadefc3285d404700e` (tag `math-01-16`) + nem commitolt munkafa · 2026-12-02
**Mód:** csak olvasás és minősítés. Nem változott forrás, teszt, konfiguráció vagy regiszter. Nem volt stage, commit, tag, restore, reset vagy stash. Nem készült G-code, nem volt gépmozgás, és nem futott GUI- vagy render-teszt.
**Feladat:** [CHECKPOINT-04-PREFLIGHT.md](../../CHECKPOINT-04-PREFLIGHT.md)
**Bizonyítékok:** [`headless_results/checkpoint_04_preflight/`](../../headless_results/checkpoint_04_preflight/); hash-lista: [`manifest.txt`](../../headless_results/checkpoint_04_preflight/manifest.txt)
**Javasolt checkpoint-manifest:** [CHECKPOINT-04-PREFLIGHT_MANIFEST.csv](CHECKPOINT-04-PREFLIGHT_MANIFEST.csv) (1417 sor, csak javaslat)

## Eredmény

| Értékelés | Állapot | Indok |
|---|---|---|
| **Preflight** | **PASS** (G0–G3) | Az alapállapot és az eredet azonosítva. Minden eltérés vagy megmagyarázott, vagy kifejezetten `UNRESOLVED` (2. fejezet). Minden korábbi kapu kapott bizonyítékot, forrásazonosságot és állapotot. Minden jelölt besorolva. A következő lépés egyértelmű. |
| **CHECKPOINT-04** | **NOT_READY** | Hiányzik a SOURCE-VALIDATION és a REGRESSION-04. Négy jóváhagyás függőben (köztük egy új törlési döntés), a lezárás és a restore-minősítés még nem kezdődött el (3.2). |
| **SUPPORTFREE-01** | **nem indítható** | Az előfeltétele (SUPPORTFREE-00 riport, 10. fejezet) a CHECKPOINT-04 lezárása, vagy a kifejezett jóváhagyásod, hogy a nem követett M18/M19 modulokra épülhet. Egyik sem teljesült. |

| Kapu | Eredmény | Röviden |
|---|---|---|
| G0 – alapállapot és eredet | **PASS** | A kódállapot bájtra azonos a SUPPORTFREE-00 és a TEST-MIGRATE-01-FIX-01 záróállapotával. Profil- és motorazonosság frissen mérve, egyezik. Új, eddig nem rögzített eltérés: 7 törölt követett fájl és 21 eltűnt utasításfájl. Az időablak bizonyított, a szerző `UNRESOLVED`. |
| G1 – korábbi kapuk | **PASS** | Teljesen csak két korábbi bizonyíték kötődik a mostani kódhoz: a TEST-MIGRATE-01-FIX-01 és a SUPPORTFREE-00 célzott futása. A HARDEN-01 és a TEST-MIGRATE-01 futásai fájlonként kötődnek. Mindkét régi teljes regresszió (STABILIZE-01, CHECKPOINT-04) elavult. SOURCE-VALIDATION és REGRESSION-04 nincs. |
| G2 – jelöltek besorolva | **PASS** | 1322 felvehető, 67 kizárandó, 7 törlés döntésre vár, 21 eltűnt fájl. A nem követett forrás, a törlések és a migrációs leletek külön listában (4–5. fejezet). |
| G3 – következő lépés | **PASS** | **SOURCE-VALIDATION**, a lefedetlen maradékra szűkítve (6. fejezet). |

## 1. G0 – aktív alapállapot

### 1.1 Git, környezet, identitás

Friss mérés: [`state_pre.json`](../../headless_results/checkpoint_04_preflight/state_pre.json) és [`identity.json`](../../headless_results/checkpoint_04_preflight/identity.json). Az utóbbi friss `-E -B` gyerekben futott, `versions/v2.0.12/source` munkakönyvtárral, profilváltozó nélkül.

| Tétel | Érték | Összevetés |
|---|---|---|
| HEAD / ág / tag | `a964bdf…` / `evolve-03` / `math-01-16` | változatlan a CHECKPOINT-04 óta |
| Index, unmerged, stash | üres, nincs, 0 | – |
| Munkafa (saját kimenetek nélkül) | 48 M, 7 D, 1338 ?? | a 7 D új (2. fejezet) |
| Aktív forrás | `versions/v2.0.12/source/core/__init__.py`. A v2.0.12-n kívül nem töltődött be first-party modul. | = SUPPORTFREE-00 |
| Profil | `DEFAULT_PROFILE = config-v1.2`; változó nélkül a feloldás `('config-v1.2', 'default')` | = EXFIX-01 / FIX-R2 |
| config-v1.2 azonosság | `mcfg-5fd2239aed36b1a4`, gép `c69fab729cff2435e904`, világ `66edf433018d5d1aa76e`, regiszter `geo-411b05127389ebe51fac`, config SHA `2247aacd…c668` | = FIX-R2 G0 |
| legacy azonosság | `mcfg-84617f3afca13389`, gép `15270318703e483673b9`, világ `6d8f4e74d4bd442fc3f5` | = FIX-R2 G0 |
| Motor | `engine_sha256 = b1d8b3901ba8c22b636b00f33166f1fc0c79712430470d586c3a4744fddbd71a` | = FIX-R2 G0; a megtartás döntése (F2/B) érvényes |
| Tanulási adatbázis | stat azonos a TEST-MIGRATE-01-FIX-01 záróállapotával (méret, mtime, ctime, inode) | csak `stat()`; a fájlt nem nyitottam meg |
| Másik munkafa | `FiveAxis-Slicer.worktrees/szeletelo-app-fejlesztes` a `fa517ef`-en | nem aktív, nem érinti a checkpointot |
| `main` | `fa517ef`; az `evolve-03` három checkpoint-commitja nincs benne | a `main`-be olvasztás külön döntés |

### 1.2 Forrásmanifest és eltérések ([`delta.json`](../../headless_results/checkpoint_04_preflight/delta.json), [`binding.json`](../../headless_results/checkpoint_04_preflight/binding.json))

- **SUPPORTFREE-00 módszerrel:** 259 fájl, digest `8c08a700d311…`, **egyezik** a SUPPORTFREE-00 előtti és utáni pillanatképével. A fa a v2.0.12-t, a `scripts/`, a `tests/` és a gyökér `core/` könyvtárat, valamint a gyökér belépési fájljait tartalmazza. Változott és új fájl nincs.
- **Kódállapot a TEST-MIGRATE-01-FIX-01 zárásához képest:** 248 kódfájlból 248 azonos (`.py`, `.json`, `VERSION`). A kód tehát 2026-12-01 16:18 óta nem változott.
- **Porcelain a SUPPORTFREE-00 után:** 1391 → 1393 sor. Az egyik új sor a SUPPORTFREE-00 `snapshot_post.json` fájlja (a saját számlálása után íródott), a másik ez a feladatleírás. A `SUPPORTFREE-00_REPORT.md` 12:51-es formai javítása saját kimenet. Más változás nincs.

**Minden eltérés a TEST-MIGRATE-01-FIX-01 záróállapota (2026-12-01 16:18) óta:**

| Csoport | Útvonal | Idő | Magyarázat | Állapot |
|---|---:|---|---|---|
| TEST-MIGRATE-01-FIX-01 saját kimenete | 68 + riport | 12-01 16:13–16:20 | A záró pillanatkép után íródott; a saját manifestje pecsételi | MEGMAGYARÁZVA |
| SUPPORTFREE-00 | 78 + 2 riport + feladatfájl | 12-02 12:31–12:51 | Csak olvasó audit | MEGMAGYARÁZVA |
| Ez a feladatfájl | 1 | 12-02 13:02 | `CHECKPOINT-04-PREFLIGHT.md` | MEGMAGYARÁZVA |
| `headless_results/H01…H04` | 7 | 12-02 09:24–09:25 | Headless futások: `config-v1.2`, backend 2.0.12, mód `generate_5d_machine_states` (H04: `modellsphere.stl`) és `calibration_cube` (H03). A futtató és a szerző nincs rögzítve; feladatriport nem hivatkozik rájuk. | MEGMAGYARÁZVA (generált kimenet), a szerző UNRESOLVED |
| `.vscode/settings.json` | 1 | 12-02 10:46 | Szerkesztőbeállítás | MEGMAGYARÁZVA (kizárt) |
| **7 törölt követett fájl** | 7 | 12-01 16:18 és 12-02 12:37 között | 2.1 | **UNRESOLVED (szerző, szándék)** |
| **21 eltűnt, nem követett utasításfájl** | 21 | ugyanebben az ablakban | 2.2 | **UNRESOLVED (szerző, szándék)** |

## 2. Törölt és eltűnt fájlok

Semmit nem állítottam vissza: a feladat tiltja. A tartalmakat csak a gitből és a korábbi bizonyítékokból azonosítottam.

### 2.1 Hét törölt, követett fájl (döntésre vár)

| Fájl | Commit | Méret | Élő hivatkozás | Hatás |
|---|---|---:|---|---|
| `ARCHITECTURAL_INVARIANTS.md` | `be68b55` (CHECKPOINT-01) | 3175 B | [check.md](logics/check.md) 202. sor (link), CHECK-ARCH-01, CHECKPOINT-01, ARCH-CLEAN-02, EXMATH-00 | **Architektúra-dokumentum, nem utasítás.** A `check.md` hivatkozása törött. |
| `CHECK-ARCH-01_Codex.md` | `be68b55` | 1301 B | CHECKPOINT-01/02 riport | csak történeti hivatkozás |
| `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` | `fa517ef` | 19 892 B | [docs/README.md](../README.md) 60. sor; `scripts/path_bridge_01b.py:48` | A `path_bridge_01b.py gate0` beolvassa, tehát újrafuttatáskor `FileNotFoundError`. Teszt nem hívja. |
| `TASK-CHECKPOINT-01_Codex.md` | `be68b55` | 3042 B | CHECKPOINT-01/02 riport | csak történeti |
| `TASK-CHECKPOINT-02_Codex.md` | `866fd3f` | 1490 B | CHECKPOINT-02/03 riport | csak történeti |
| `TASK-MATH-07_Codex.md` | `866fd3f` | 2631 B | CHECKPOINT-02 riport | csak történeti |
| `TASK-MATH-08_Codex.md` | `866fd3f` | 4040 B | CHECKPOINT-02 riport | csak történeti |

- **Időablak:** a TEST-MIGRATE-01-FIX-01 záróállapotában még tiszták voltak; a SUPPORTFREE-00 G0-ján (12-02 12:37) már törölve. A SUPPORTFREE-00 ezt csak állapotként rögzítette, nem magyarázta.
- **Visszanyerhetőség:** mind a hét tartalma a HEAD-ben van; a blob-azonosítók a manifest `note` oszlopában.
- **Tesztre gyakorolt hatás:** nincs. Egyetlen teszt sem olvassa ezeket a fájlokat; ezt a `tests/`, a `tests/harness/` és az aktív `test_*.py` fájlokon ellenőriztem.

### 2.2 Huszonegy eltűnt, nem követett utasításfájl (nem javaslat, csak elszámolás)

`TASK-ARCH-CLEAN-02_Codex.md`, `TASK-CHECKPOINT-03_Codex.md`, `TASK-CHECKPOINT-04-FIX-R2_Codex.md`, `TASK-MATH-09…20_Codex.md` (13 fájl, köztük a `TASK-MATH-12_Codex_after_M11B.md`), `TASK-SOURCE-FIX-01_Codex.md`, `TASK-STABILIZE-01_Codex.md`, `TASK-VERIFY-TEST-HARDEN-01_Codex.md`, `TEST-MIGRATE-01.md`, `TEST-MIGRATE-01-FIX-01.md`.

- **Gitből nem nyerhetők vissza.** Hash-ük és méretük a [`test_migrate_01_fix_01/state_final.json`](../../headless_results/test_migrate_01_fix_01/state_final.json) fájlban van, és a manifest `GONE_UNTRACKED` soraiban.
- **Döntések forrásfájlja tűnt el:**
  - a regiszter `resolved_decisions[0].decided_by` mezője a `TEST-MIGRATE-01-FIX-01.md`-re hivatkozik;
  - a motorazonosság megtartásának (F2/B) forrása a `TASK-CHECKPOINT-04-FIX-R2_Codex.md` volt;
  - a HARDEN-01 és a FIX-01 rögzítette a `TASK-VERIFY-TEST-HARDEN-01_Codex.md`-t.

  Maguk a döntések a riportokban és a memóriajegyzetekben megmaradtak, így érvényesek; a forrásszövegük viszont a repóból hiányzik.
- **Megismételhetetlen történeti parancsok:**
  - a `scripts/task_math_18/19/20.py state` a `TASK-MATH-17…20_Codex.md`-t olvassa;
  - a CHECKPOINT-03 kizárási manifestje ezekre a fájlokra hash-ellenőrzést tesz.

  Teszt nem érintett.
- **Kockázat:** a munkafában 4 nem követett aktív forrásmodul és 14 nem követett teszt- és infrastruktúrafájl van (5. fejezet). Ezeket csak a munkafa őrzi, és ugyanebben az ablakban 21 nem követett fájl már eltűnt. Távoli tároló nincs.

## 3. G1 – a korábbi kapuk és bizonyítékok

### 3.1 Kötődés a mostani kódhoz ([`binding.json`](../../headless_results/checkpoint_04_preflight/binding.json))

248 kódfájl hash-ét vetettem össze az egyes futások rögzített állapotával. Ahol csak a porcelain volt rögzítve, a tiszta fájlokat a HEAD blobjával számoltam; a HEAD minden referenciánál ugyanaz volt.

| Bizonyíték | Kötődik? | Azóta változott kódfájl | Következmény |
|---|---|---:|---|
| STABILIZE-01 teljes regresszió (11-30) | **nem** | 47 | Történeti |
| CHECKPOINT-04 GATE-1 teljes regresszió (11-30 17:19) | **nem** | 40 | Történeti. Ráadásul FAIL (730/732), és a pipeline 30 + 2 tesztje a régi gyökér-`core`-t mérte (TEST-MIGRATE-01 G0) |
| CHECKPOINT-04-FIX-R2 záró (12-01) | **nem** | 30 | Az F1-futás érvényét a későbbi wrapper-futások váltják ki |
| VERIFY-TEST-HARDEN-01 záró (12-01) | fájlonként | 7 (futtató, regiszter, runner-teszt, 4 migrált teszt) | A 25 wrapper és a forrás azóta változatlan, így a 25/25 wrapper és a 359 gyerekteszt eredménye fájlonként érvényes. A futtató változását a FIX-01 friss harness-futása fedi. |
| TEST-MIGRATE-01 záró (12-01) | fájlonként | 2 (regiszter, VIS-03 aktív) | A 4 migrált wrapper és a VIS-01 aktív másolat futása érvényes |
| TEST-MIGRATE-01-FIX-01 záró (12-01) | **igen** | 0 | Harness 102/102; `--select` 2 fájl, 47 gyerekteszt; discover-only mind a 6 csomagra = regiszter |
| SUPPORTFREE-00 célzott futás (12-02) | **igen** | 0 | 26 fájl, 406 egyedi teszt, 0 kihagyás, `SUBSET_COMPLETED`. Futtató `86885112…`, regiszter `85ce8405…` és segéd `2971ae5d…`, mind = mostani. **Részhalmaz, nem teljes regresszió.** |

**Aktív forrás eredete (SUPPORTFREE-00 futás):**
- 19 gyerekverdikt, mind `ok`, a 278 várt ID-vel.
- A `core` mindegyikben `versions/v2.0.12/source/core/__init__.py`.
- A v2.0.12-n kívül csak az engedett `fiveaxis_headless.py` és a `tests/` fájljai töltődtek be.

### 3.2 A CHECKPOINT-04 kapui és utókövetései

A CHECKPOINT-04 eredeti feladatfájlja nincs a repóban, és egyik korábbi pillanatképben sem szerepelt. A kapukat ezért a [CHECKPOINT-04 riportból](TASK-CHECKPOINT-04_REPORT.md), a [FIX-R2 riport](TASK-CHECKPOINT-04-FIX-R2_REPORT.md) 6. fejezetéből és ebből a feladatból vettem.

| # | Kapu | Bizonyíték | Forrásazonosság | Állapot |
|---|---|---|---|---|
| C0 | Állapotleltár (GATE-0) | CHECKPOINT-04 `inventory_post_regression.json` | elavult | Kiváltja ez a preflight (G0 PASS) |
| C1 | Teljes regresszió (GATE-1) | `checkpoint_04/regression_summary.json` | elavult (40 fájl) | **FAIL, elavult**; nem PASS |
| C2 | Konzisztencia (GATE-2) | `checkpoint_04/consistency.json`, 16/18 | elavult | **PARTIAL.** A két FAIL oka az `engine_sha256`; ezt az F2/B döntés rendezte (új identitás, a régi bizonyíték történeti). Az identitás-tételek most frissen igazolva (1.1). A teljes `consistency.py` a mostani fán nem futott. |
| C3 | Jelöltlista (GATE-3) | `checkpoint_04/commit_candidates.txt` (268) | elavult | Kiváltja a mostani manifest-javaslat (5. fejezet) |
| F1 | Tesztimport-izoláció | FIX-R2 G1; a mostani wrapperek friss futása a SUPPORTFREE-00-ban | kötődik | **PASS** |
| V1 | VERIFY-FIX-01 staging-ellenőrző | HARDEN-01; harness 102/102 (FIX-01) | kötődik | **PASS** |
| V2 | TEST-HARDEN-01 wrapperek és futtató | HARDEN-01 G3 (25/25, 359); FIX-01 harness | fájlonként kötődik | **PASS** |
| V3 | TEST-MIGRATE-01 (+FIX-01) | TM01 és FIX-01 riport | kötődik | **PASS** |
| **S** | **SOURCE-VALIDATION:** a 11 változott `.py` célzott validálása, a GUI-val együtt | nincs riport és feladat | – | **MISSING** (részleges lefedés: 3.3) |
| **R** | **REGRESSION-04:** integrált, nem GUI regresszió a mostani fán | nincs | – | **MISSING** |
| A1 | A 22:44–22:49-es változások jóváhagyása (11 `.py` + EXFIX-01 riport) | FIX-R2 G0.8 | – | **PENDING** |
| A2 | 10 `reviewed: PENDING` regiszter-bejegyzés és a FIX-01 diffjének átnézése | regiszter `changes` 1–11 | – | **PENDING** |
| A3 | A 7 törlés sorsa (új) | 2.1 | – | **DECISION_REQUIRED** |
| A4 | Az F2 motorazonosság és a VIS-03 `sequence_id` | FIX-R2, FIX-01 | – | **RESOLVED** |
| K1 | Lezárás: újraleltár, stage-manifest és pecsét, `verify_checkpoint_stage.py`, commit, tag | – | – | **NOT_STARTED** |
| K2 | Restore-minősítés: a tagből tiszta helyre kibontott fa egyezése és futtathatósága | – | – | **NOT_STARTED** |

### 3.3 A SOURCE-VALIDATION mostani lefedettsége (a FIX-R2 4.5 hatásmátrixa szerint)

| Változott fájl | Érintett ellenőrzés | Érvényes, kötődő bizonyíték | Hiányzik |
|---|---|---|---|
| `fiveaxis_headless.py` | `test_profile_consistency`, `test_headless_profiles`, `test_profile_regressions`, GUI 7, headless belépés | `test_profile_consistency` (SUPPORTFREE-00, HARDEN-01); headless füstteszt (SUPPORTFREE-00) | `test_headless_profiles` (8), `test_profile_regressions` (20), GUI |
| `sphere_fast_calibration.py` | `test_headless_profiles`, `test_profile_regressions`, GUI 7 | – | mind |
| `scripts/task_math_17…20.py` (4) | Teszt nem futtatja; a `real`, `evidence` és `audit` parancsok | – | Parancsfuttatás. **Figyelem:** a `OUT` útvonal rögzített, a történeti `headless_results/task_math_1x` mappába ír. Csak átirányított kimenettel futtatható. |
| `tests/test_profile_consistency.py` | önmaga | SUPPORTFREE-00 (16), HARDEN-01 | – |
| `core/learning/global_route.py` | `test_global_route` | SUPPORTFREE-00, HARDEN-01 | – |
| `core/slicing/reference_layer_sequence.py` | 7 pipeline, 3 learning, 7 GUI | 6 pipeline és 3 learning (SUPPORTFREE-00); `test_slice_cache_identity` (HARDEN-01, a változás után futott) | GUI 7 |
| `core/ui/reference_plane_preview.py` | GUI 7 | – | GUI 7 |
| `core/ui/test_main_window_layer_sequence.py` | önmaga (GUI) | – | GUI |

**Csomagszintű lefedettség, kötődő bizonyítékkal** (a regiszter moduljai szerint):

| Csomag | Kötődő eredménnyel lefedett modul | Lefedetlen |
|---|---|---|
| pipeline | 32 / 46 | 10 történeti modul, valamint `test_headless_profiles`, `test_profile_regressions`, `test_active_source_export`, `test_export_source` |
| machine | 3 / 23 | 20 modul (239 teszt) |
| learning | 3 / 9 | 6 modul (94 teszt) |
| render | 0 / 1 | 6 teszt |
| gui | 0 / 7 | 86 teszt |
| harness | 3 / 3 (FIX-01, 102/102) | – |

A CHECKPOINT-04 2026-11-30-i machine (325), learning (133) és render (6) eredményeit a statikus fordított függőségi gráf szerint egyetlen azóta változott fájl sem érinti. Csak alátámasztó adatnak számítanak, nem mostani csomageredménynek: azóta változott a futtató (profil-környezet, ID-regiszter), és azok a futások nem ellenőriztek ID-ket.

## 4. Migrációs és futtatói leletek (azonosítás a riportokból, a mostani hash-ekkel)

**A 10 függő regiszter-bejegyzés** (`scripts/test_id_registry.json`, `85ce8405…`, `changes` 1–10, mind `reviewed: PENDING`):

1. HARDEN-01: `suite:harness` add, 99 ID.
2. TEST-MIGRATE-01: `suite:pipeline` remove, 32 ID.
3. TEST-MIGRATE-01: `suite:pipeline` add, 6 wrapper.
4. `child:test_csv_pipeline` add, 15 ID.
5. `child:test_path_topology` add, 5 ID.
6. `child:test_reference_layer_sequence_active` add, 17 ID.
7. `child:test_reference_plane_slicing_active` add, 9 ID.
8. `child:test_runtime_log` add, 2 ID.
9. `child:test_stl_import_regression` add, 10 ID.
10. `suite:harness` add, 3 ID.

A 11. bejegyzés (FIX-01, 1 ID) `AUTHORIZED`, de a diffjét még át kell nézned. A `pending_decisions` üres.

**A 11 forrásvalidálandó fájl:**
- `fiveaxis_headless.py`, `sphere_fast_calibration.py`;
- `scripts/task_math_17.py`, `…18.py`, `…19.py`, `…20.py`;
- `tests/test_profile_consistency.py`;
- `core/learning/global_route.py`, `core/slicing/reference_layer_sequence.py`, `core/ui/reference_plane_preview.py`, `core/ui/test_main_window_layer_sequence.py`;
- plusz a nem validálandó `docs/reports/EXFIX-01_REPORT.md`, amelyet csak jóvá kell hagyni.

A mostani hash-ek a FIX-R2 G0-ban rögzítettek; az egyetlen kivétel a `test_profile_consistency`, amelyet azóta az F1 és a HARDEN-01 szándékosan módosított. A hash-történet a manifest `hash_history` oszlopában van.

**A 3 megerősítendő gyerekfuttató** (változatlanok, a lelet nyitott):

| Fájl | Hiány |
|---|---|
| `tests/test_path_bridge_01b.py` | Saját `-c` gyerek, `-E`/`-B` nélkül. Nem ellenőriz ID-t, nem látja a kihagyást, csak a `core` eredetét nézi. 42 gyerekteszt (11 + 21 + 10), a regiszterben nincs. |
| `tests/test_headless_profiles.py` | Subprocess-gyerekek `-E` nélkül |
| `tests/test_profile_regressions.py` | `clean_env()`, de `-E` nélkül |

**A PATH-BRIDGE gyerektesztjeinek elszámolása:** a SUPPORTFREE-00 futásában naplóból, kézzel ellenőriztem. Mind a 42 OK a v2.0.12-n, kihagyás nincs, a futtató összesítője nem számolja őket. A REGRESSION-04-ben ugyanígy kell elszámolni, vagy előtte megerősíteni a futtatót (D6 döntés).

## 5. G2 – a checkpoint-jelöltek besorolása ([manifest](CHECKPOINT-04-PREFLIGHT_MANIFEST.csv), [`manifest_summary.json`](../../headless_results/checkpoint_04_preflight/manifest_summary.json))

**Oszlopok:**
- `path`, `git_status`, `sha256`, `bytes`, `category`;
- `origin`: a CHECKPOINT-04 hash-igazolt eredete, kiegészítve a későbbi pillanatképek hash-idővonalával;
- `hash_history`, `proposal`, `gates_before_commit`, `approvals_before_commit`, `note`.

| Kategória | Javaslat | Sor |
|---|---|---:|
| Aktív forrás (`versions/v2.0.12/source`) | INCLUDE | 11 |
| Belépési pont (`fiveaxis_headless.py`, `sphere_fast_calibration.py`) | INCLUDE | 2 |
| Teszt | INCLUDE | 37 |
| Tesztinfrastruktúra (futtató, regiszter, `child_protocol`, staging-ellenőrző, harness) | INCLUDE | 7 |
| Feladatszkript (`task_math_16b…20`) | INCLUDE | 5 |
| Riport és dokumentum | INCLUDE | 27 |
| Feladatbizonyíték (`headless_results/<feladat>/`) | INCLUDE | 1230 |
| A preflight saját kimenete | INCLUDE (külön pecséttel) | 3 |
| Generált kimenet (GUI-exportok 32, H01–H04 7) | EXCLUDE | 39 |
| Felhasználói fájl (`demo/` 23, két `fiveaxis-*.json`) | EXCLUDE | 25 |
| Utasításfájl (`SUPPORTFREE-00.md`, `CHECKPOINT-04-PREFLIGHT.md`) | EXCLUDE | 2 |
| Szerkesztőbeállítás | EXCLUDE | 1 |
| **Törölt követett fájl** | **DECISION_REQUIRED** | **7** |
| Eltűnt, nem követett fájl | NONE (elszámolás) | 21 |

- **Méret:** a felvehető fájlok együtt 32,9 MB, a legnagyobb 2,5 MB (`arch_clean_02/refresh/static_scan.json`). 5 MB fölött nincs. A CHECKPOINT-04 idején 7,2 MB volt; a növekedést az ARCH-CLEAN, a HARDEN és a TEST-MIGRATE bizonyítékai adják.
- **Ismeretlen eredetű vagy besorolatlan útvonal:** 0.
- **Külön listák:**
  - **Nem követett aktív forrás** (csak a munkafában él):
    - `core/learning/global_route.py`;
    - `core/slicing/nonplanar_layers.py`, `nonplanar_deposition.py`, `nonplanar_motion.py`.
  - **Nem követett teszt és infrastruktúra:**
    - 10 teszt: `test_evaluator_cache_identity`, `test_evaluator_hygiene`, `test_global_route`, `test_nonplanar_layers`, `test_nonplanar_deposition`, `test_nonplanar_motion`, `test_nonplanar_profile_context`, `test_profile_consistency`, valamint a két `*_active` másolat;
    - 4 infrastruktúrafájl: `tests/child_protocol.py` és a 3 `tests/harness/` fájl;
    - ezen felül a `scripts/test_id_registry.json`, a `scripts/verify_checkpoint_stage.py` és a `scripts/task_math_16b.py`.
  - **Feltételes felvétel:**
    - `exfix_01/stl_runs/20261130-224322-412335/` (17): repón kívüli futtató készítette, a FIX-R2 bájtra reprodukálta;
    - a SUPPORTFREE-00 80 fájlja: csak olvasó audit a checkpoint hatókörén kívül, felvehető vagy későbbre hagyható.
  - **Kapukhoz kötött jelöltek:**
    - 13 útvonal SOURCE-VALIDATION-t igényel (a 11 + `main_window.py` + `test_machine_profile_gui.py`, a GUI miatt);
    - minden kód- és tesztútvonal REGRESSION-04-et;
    - 12 útvonal az A1, 11 útvonal az A2 jóváhagyást.

## 6. G3 – a következő lépés: **SOURCE-VALIDATION**

**Miért ez:**
- Az összes többi kapu ettől függ. A REGRESSION-04 csak a forrás célzott igazolása után ad értelmezhető eredményt (FIX-R2 6. fejezet, TEST-MIGRATE-01 10. fejezet).
- A lezárás a regressziótól függ.
- A SUPPORTFREE-01 a lezárástól függ.

**Hatókör:** csak a 3.3 lefedetlen maradéka. A már kötődő eredményeket nem kell újrafuttatni.

1. `run_tests.py --suite gui`, offscreen: mind a 7 modul, 86 teszt. A három változott GUI-forrás miatt az egész GUI-csomag érintett.
2. `run_tests.py --select tests/test_headless_profiles.py --select tests/test_profile_regressions.py`.
3. Az M17 `real`, az M18 `evidence`, az M19 `evidence` és az M20 `audit`/`evidence` parancs alapprofillal, **átirányított kimenettel**. A szkriptek nem módosíthatók, a történeti mappák nem írhatók felül: a modult importálva, az `OUT`-ot ideiglenes mappára állítva kell futtatni. Az M18 új „profil feletti dőlés” elutasítási fixture-jét külön ellenőrizni kell.

**Elfogadás:**
- minden futás exit 0, kihagyás nincs;
- a gyerekrekordok szerint csak v2.0.12-es first-party modul töltődik;
- a profil az alapértelmezett;
- a bizonyíték a `8c08a700…` manifesthez kötődik, és a fa a futások előtt és után azonos;
- forrás, teszt és regiszter nem változik.

**Utána, sorrendben:**
1. REGRESSION-04: integrált nem GUI regresszió (pipeline, machine, learning, render, harness), egyetlen futás, a PATH-BRIDGE 42 gyerektesztjének naplós elszámolásával.
2. Döntések: A1–A3, D1–D6.
3. CHECKPOINT-04 lezárás. A manifest ebből a javaslatból, újragenerálva; utána `verify_checkpoint_stage.py --seal-sha256`, commit, és tag (javaslat: `math-01-20`).
4. Restore-minősítés: a tag tiszta kibontása, a fa egyezése a manifesttel, discover-only = regiszter, identitásmérés.
5. SUPPORTFREE-01.

## 7. Döntések, amelyek tőled kellenek (egyiket sem hoztam meg)

| # | Kérdés | Javaslatom |
|---|---|---|
| A1 | Bekerülhetnek-e a 22:44–22:49-es változások (11 `.py` + EXFIX-01 riport) a checkpointba? | A SOURCE-VALIDATION után dönts; a diffek: `checkpoint_04_fix_r2/diffs/` |
| A2 | Átnézted-e a 10 `PENDING` regiszter-bejegyzést és a FIX-01 diffjét? | A commit előtt |
| A3 / D1 | A 7 törölt követett fájl | Az `ARCHITECTURAL_INVARIANTS.md` élő architektúra-dokumentum: állítsd vissza, vagy helyezd át a `docs/` alá, és javíttasd a linket. A 6 utasításfájl törlése rögzíthető, összhangban a „utasításfájl nem kerül be” szabállyal; ekkor a `docs/README.md` linkje és a `path_bridge_01b.py gate0` követő javítást kap. |
| D2 | A 21 eltűnt utasításfájl szándékos volt? Van róluk másolat a repón kívül? | Ha van, a repón kívül maradhat. A hash-ek a bizonyítékokban vannak. |
| D3 | A H01–H04 futások kizárása | Kizárni (generált kimenet, rögzítetlen futtató) |
| D4 | A SUPPORTFREE-00 audit felvétele most vagy később | Most: csak dokumentáció, kódot nem érint |
| D5 | Ideiglenes mentés a commit előtt | A nem követett forrásról és tesztekről a repón kívüli másolat ajánlott (2.2, kockázat). Én nem készítettem. |
| D6 | A 3 gyerekfuttató megerősítése a REGRESSION-04 előtt, vagy naplós elszámolás és megerősítés a HIST-ISOLATE-01-ben | Naplós elszámolás a REGRESSION-04-ben (ahogy a SUPPORTFREE-00-ban), megerősítés a HIST-ISOLATE-01-ben |

## 8. Parancsok és futások

| Parancs | Kilépés | Eredmény |
|---|---:|---|
| `python3 -I -B headless_results/checkpoint_04_preflight/probes/state.py pre` | 0 | `state_pre.json`: 48 M, 7 D, 1338 ?? |
| `python3 -I -B …/probes/delta.py` | 0 | `delta.json`: 259-es manifest egyezik; 165 új, 21 eltűnt, 1 változott útvonal a FIX-01 óta |
| `cd versions/v2.0.12/source && env -u FIVEAXIS_MACHINE_PROFILE ../../../.venv-dev/bin/python -E -B …/probes/identity.py` | 0 | `identity.json` (az első futás szűrője a `.venv-dev` numpy-t is listázta; javítva, újrafuttatva) |
| `python3 -I -B …/probes/binding.py` | 0 | `binding.json` |
| `python3 -I -B …/probes/manifest.py` | 0 | `CHECKPOINT-04-PREFLIGHT_MANIFEST.csv`, `manifest_summary.json` |
| `python3 -I -B …/probes/state.py post` és `…/probes/finalize.py` | 0 | `state_post.json`, `final_check.json`, `manifest.txt` |

**Nem futott:**
- egyetlen teszt sem (a feladat nem kérte, a meglévő érvényes bizonyítékot újrahasznosítottam);
- teljes regresszió;
- GUI- és render-teszt;
- `consistency.py`;
- M17–M20 szkriptparancs;
- G-code, gépmozgás.

**Mellékhatások:** csak a saját mappa és a két riportfájl jött létre. A [`final_check.json`](../../headless_results/checkpoint_04_preflight/final_check.json) szerint:
- a pre és a post állapot azonos;
- a 259-es manifest azonos;
- a HEAD és az index változatlan;
- bájtkód nem keletkezett.

## 9. Tények és javaslatok

**Tények (mérve):**
- 1.1, 1.2: identitás és eltérések;
- 2. fejezet: a törlések és az eltűnt fájlok;
- 3.1, 3.3: kötődés és lefedettség;
- 4. fejezet: regiszter és futtatók;
- 5. fejezet: besorolás.

**Javaslatok (döntésre várnak):**
- az 5. fejezet `INCLUDE`/`EXCLUDE` oszlopa;
- a 6. fejezet sorrendje;
- a 7. fejezet javaslatai.

**Ismeretlen:**
- a törlések és a H01–H04 futások szerzője;
- a CHECKPOINT-04 eredeti feladatfájlja.
