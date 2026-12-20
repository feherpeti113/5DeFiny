# SOURCE-VALIDATION – riport

**Dátum:** 2026-12-02 · **Ág:** `evolve-03` · **HEAD:** `a964bdf` (tag `math-01-16`) · **Python:** `.venv-dev` 3.9.6, nincs telepítés
**Feladat:** [SOURCE-VALIDATION.md](../../SOURCE-VALIDATION.md), kiterjesztett hatókörrel. A kiterjesztés:
- az ideiglenes utasításfájlokra épülő futásidejű függőségek megszüntetése;
- az architekturális dokumentáció megőrzése;
- a tesztregiszter átnézése;
- a három gyerekfuttató megerősítése;
- az érintett függvények validálása.

**Bizonyítékok:** [`headless_results/source_validation/`](../../headless_results/source_validation/) (ellenőrzőösszeg-lista: `checksums.sha256`).

Nem történt:
- teljes regresszió vagy render-csomag futtatása;
- commit, stage, tag, restore, reset vagy stash;
- törlés;
- G-code vagy gépmozgás;
- SUPPORTFREE-implementáció;
- döntés jóváhagyása.

## Eredmény

| Tétel | Állapot | Lényeg |
|---|---|---|
| **S kapu (SOURCE-VALIDATION)** | **PASS** | A preflight 3.3 minden lefedetlen tétele friss, kötődő bizonyítékot kapott. Nincs váratlan hiba, error vagy kihagyás. A `core` mindenhol a v2.0.12-ből töltődik. |
| G0 – alapállapot | PASS | HEAD, ág és üres index rendben; a profilváltozó nincs beállítva; a 259-es manifest `8c08a700…`. A preflight óta csak a preflight saját kimenetei és a `SOURCE-VALIDATION.md` jelent meg. |
| G1 – célzott futások | PASS | Lefutott a GUI 86/86, a harness 102/102 és a három futtatófájl (előtte 31, utána 70 egyedi teszt). Lefutott az M17–M20 öt parancsa, mind a kimeneti mappába zárva. A discover-only mind a hat csomagban egyezik a regiszterrel. |
| G2 – értékelés | PASS | Fájlonkénti bizonyíték: [`evidence_matrix.csv`](../../headless_results/source_validation/evidence_matrix.csv) (23 sor). |
| Matematikai viselkedés | **változatlan** | Az M17–M20 kimenetei a szerkesztés előtt és után azonosak. Csak az időmérések térnek el, a többi mező egyezik ([`pre_post_compare.json`](../../headless_results/source_validation/runs/pre_post_compare.json)). |
| REGRESSION-04 | **indítható** | A feltételeket a 9. fejezet sorolja fel. Az új kódmanifest `97399d55…`, ehhez kell kötni. |
| CHECKPOINT-04 | NOT_READY | REGRESSION-04, A1–A3 és a lezárás hiányzik. |

## 1. G0 – az alapállapot rögzítése

| Ellenőrzés | Érték | Forrás |
|---|---|---|
| HEAD / ág / index | `a964bdf5…` / `evolve-03` / üres, stash 0 | `state_pre.json`, `g0_pre.json` |
| Profil | `FIVEAXIS_MACHINE_PROFILE` nincs beállítva → `config-v1.2` (default) | `identity_pre.json` |
| Identitás | engine `b1d8b390…`; `mcfg-5fd2239aed36b1a4`, gép `c69fab729cff2435e904`, világ `66edf433018d5d1aa76e`, regiszter `geo-411b05127389ebe51fac`, config `2247aacd…c668`; legacy `mcfg-84617f3afca13389` | `identity_pre.json` = `identity_post.json` (bájtra azonos) |
| 259-es manifest | `8c08a700d311…`, azonos a preflighttal és a SUPPORTFREE-00-val | `g0_pre.json` |
| Drift a preflight óta | +17 saját preflight-kimenet, +`SOURCE-VALIDATION.md`; törölt vagy változott fájl nincs | `g0_pre.json` |
| Tanuló-DB | stat (méret, mtime, inode) azonos a preflighttal, előtte és utána is | `g0_pre.json`, `g0_post.json` |
| Követett törlések | ugyanaz a 7 fájl (nem állítottam vissza) | `g0_*.json` |

## 2. Változtatások

Minden szerkesztett fájlról a szerkesztés előtt ellenőrzött másolat készült, hash-e egyezik a G0 állapottal: [`pre_edit/`](../../headless_results/source_validation/pre_edit/), [`pre_edit_manifest.json`](../../headless_results/source_validation/pre_edit_manifest.json). Az [AST-diff](../../headless_results/source_validation/ast_diff.json) szerint fájlonként csak az alább felsorolt legfelső szintű egységek változtak.

### 2.1 Futásidejű függőség az ideiglenes utasításfájlokon

| Fájl | Változott egység | Előtte (friss futás) | Utána |
|---|---|---|---|
| `scripts/path_bridge_01b.py` | `INSTR` (+`INSTR_NAME`), `cmd_gate0` | gate0: `FileNotFoundError` (gyökérbeli `PATH-BRIDGE-01B_TELJES…`) | Előbb a `docs/instructions/`, utána a gyökér. Hiányzó fájl: `instructions_complete = False`, `sha256`/`last_line` = `null`. gate0 → BLOCKED, return 2. |
| `scripts/evolve_03.py` | `INSTR`, `cmd_gate0` | gate0: `FileNotFoundError` a törölt `ARCHITECTURAL_INVARIANTS.md`-n (lásd lent) | Lefut; `instructions_complete = False`; BLOCKED_DEPENDENCY_PATH_BRIDGE_01B, return 2 |
| `scripts/path_bridge_01c.py` | `INSTR`, `cmd_gate0` | return 2 a korai kilépésnél: a `deposition_path.py` eltér a 01B-rekordtól, az utasítás-ág így elérhetetlen | Változatlanul return 2. Az utasítás-ág tűrő, és a [feloldási teszt](../../headless_results/source_validation/instr_resolution.json) igazolja. |
| `scripts/evolve_02a.py` (v2.0.11-es kampány) | `cmd_preflight` (+`INSTR`, `INSTR_NAME`) | preflight: `FileNotFoundError` (gyökérbeli `EVOLVE-02A_TELJES…`); ugyanez érintette a `gate1`-et és a `verify`-t | OK (return 0, minden check igaz). Hiányzó utasítással BLOCKED, és csak az `instructions_complete` hamis. |
| `scripts/task_math_18/19/20.py` | `state` | `FileNotFoundError` (`TASK-MATH-17_Codex.md`) | Lefut; a hiányzó fájl sora: `TASK-MATH-1x_Codex.md absent` |

**Az `evolve_03.py` külön hibája.** A `tracked_worktree_clean` ellenőrzés minden követett porcelain-sort hash-elt, a törölt (` D`) fájlokat is, ezért bármely követett törlésnél összeomlott. Itt a 7 törlés váltotta ki. A javítás után a törölt fájl tartalma `None`. Ez soha nem egyezik a láncrekorddal, így a fát nem tisztának tekinti: zárt hibakezelés, összeomlás nélkül.

**Keresési sorrend** (mind a 4 kampányszkript): `docs/instructions/<név>`, utána `<gyökér>/<név>`. A szkriptek saját kifejezését négy elrendezésen értékeltem ki, mindegyik a vártat adta ([`instr_resolution.json`](../../headless_results/source_validation/instr_resolution.json)):

| Elrendezés | Eredmény |
|---|---|
| csak docs | a docs-beli fájl |
| csak gyökér | a gyökérbeli fájl |
| mindkettő | a docs-beli fájl |
| egyik sem | nem létező útvonal (02A: `None`); rögzíti, nem olvassa |

Nem módosítottam (csak jelzés):
- a `task_02_07_06a_1*` szkriptek a gyökérbe olvasnak riportokat, pedig azok a `docs/reports/` alá kerültek;
- a `headless_results/` alatti történeti probe-ok törölt fájlokra hivatkoznak (bizonyítékok, nem szerkeszthetők).

### 2.2 Architekturális dokumentáció megőrzése

| Új fájl | Forrás | Ellenőrzés |
|---|---|---|
| `docs/ARCHITECTURAL_INVARIANTS.md` | HEAD-blob `315ecb63f8` | `git hash-object` azonos, 3175 B |
| `docs/instructions/PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` | HEAD-blob `6fb6ad2ed7` | `git hash-object` azonos, 19 892 B, utolsó sor `END PATH-BRIDGE-01B`; a gate0 innen olvassa |

A két fájlt `git cat-file blob` állította elő, `git restore` nélkül. A két gyökérbeli `D` így commitkor áthelyezésként rögzíthető (A3). A hivatkozásokat javítottam:
- `docs/reports/logics/check.md` 202. sor: `../../ARCHITECTURAL_INVARIANTS.md`;
- `docs/README.md`: új sor a dokumentumtáblában; az utasításszakasz a PATH-BRIDGE-01B-re a `docs/instructions/` alá mutat; az EVOLVE-03 és a PATH-BRIDGE-01C utasítás soha nem volt a repóban, ezt kiírja; a keresési sorrend és a hiány kezelése le van írva.

[Linkellenőrzés](../../headless_results/source_validation/link_check.json):

| Fájl | Relatív link | Törött előtte | Törött utána |
|---|---|---|---|
| `docs/README.md` | 42 | 3 | 0 |
| `check.md` | 65 | 1 | 0 |

A történeti riportokban csak szöveges említés van, ezeket nem érintettem.

### 2.3 A három gyerekfuttató megerősítése

| Fájl | Előtte (preflight 4. fejezet) | Utána |
|---|---|---|
| `tests/test_path_bridge_01b.py` | Saját `-c` gyerek `-E`/`-B` nélkül. Csak exitkódot nézett, ID-t és kihagyást nem. A 42 teszt nem volt regiszterben. | Gyerekprotokoll (`tests/child_protocol.py`). A négy tükörosztály örökli a forrás tesztosztályait, név szerint: `DepositionProcessTests`, `PriorBeads`, `DepositionPathTests`, `HeightNumericEqualityTests`. A szülő regiszter szerinti ID-t, testenként egy `success`-t, kihagyásmentességet, első féltől származó eredetet és szanitizált profilt ellenőriz. A gyerek zártan hibázik, ha egy forrásmodulban több vagy kevesebb a TestCase, vagy modulszintű fixture van benne. |
| `tests/test_headless_profiles.py` | Subprocess-gyerekek `-E` nélkül | `run_script` és a GUI-ujjlenyomat: `-E -B`. A snippet ellenőrzi, hogy a `core`, `machine_profiles` és `path_point_evaluator` a v2.0.12-ből jön. A profilváltozót eltávolítja, timeout 600 s. |
| `tests/test_profile_regressions.py` | `clean_env()`, de `-E` nélkül | A `run`, a `python_in_source`, a `verify` és a manipulált CSV-s verifier hívás: `-E -B`. Az utóbbi új timeoutot kapott (900 s). Új `origin_guarded()`: előtag a `core` eredetére, utótag arra, hogy minden betöltött `core.*` modul a v2.0.12-ből jön. |

A két profilfuttató teszt-ID-i nem változtak (8, illetve 20).

**Negatív kontrollok:**
- [`pb_negctl.json`](../../headless_results/source_validation/pb_negctl.json), 6/6 a vártat adta:
  - hiányzó tükrözött osztály → `ChildProtocolError`;
  - hiányzó regiszter-ID → elutasítás;
  - fölös regiszter-ID → elutasítás;
  - rossz forrásgyökér → elutasítás;
  - ambiens `legacy` profil → szanitizálva, 42/42;
  - pozitív kontroll a memóriában.
- Az eredetőr kontrolljai mind sikeresek:
  - `core` a gyökér-shimből (cwd = ROOT) → `AssertionError`;
  - idegen `core.*` modul → `AssertionError`;
  - pozitív eset → 0.

### 2.4 Tesztregiszter

Az `85ce8405…` → `a9c1d251…` változás tisztán additív ([`registry_diff.json`](../../headless_results/source_validation/registry_diff.json)):
- `suite:pipeline`: −3 régi modulszintű ID, +1 wrapper; 156 → 154;
- új gyerek-hatókör: `tests/test_path_bridge_01b.py`, 42 ID, baseline = üres digest; az összes gyerek: 32 hatókör, 460 ID (eddig 31 és 418);
- új `changes` 12–14, mind `reviewed: PENDING: written by SOURCE-VALIDATION`;
- a meglévő bejegyzések és az 1–11. változás bájtra azonos;
- a `load_registry` minden hatókört visszajátszik a befagyasztott baseline-ra.

**Az átnézés** ([`registry_review.json`](../../headless_results/source_validation/registry_review.json)) a 14 bejegyzést friss discoveryvel és a megőrzött gyerekrekordokkal vetette össze. Mind **CONSISTENT**:
- #2 32 eltávolított ID-je: 15 + 5 + 2 + 10 a négy cél-hatókörben;
- #12 0/3 azonos ID-t mutat. Ez szándékos: a régi, modulonkénti ID-k a `maps_from` szerint osztályokra képződnek le.

Az átnézés nem jóváhagyás. PENDING maradt az 1–10. és a 12–14.; a #11 AUTHORIZED.

## 3. Célzott tesztek és parancsok (G1)

### 3.1 Tesztfuttatások (`scripts/run_tests.py`, alapprofil, ambiens változó eltávolítva)

| Futás | Állapot | Tesztek | Kihagyás | Exit | Eredet |
|---|---|---|---|---|---|
| `pre_runners`: `--select` a 3 futtatóra, **szerkesztés előtt** | SUBSET_COMPLETED | 31 (3 + 8 + 20); naplóból 42 gyerek OK | 0 | 0 | szülő: csak `tests` |
| `post_runners`: ugyanez, **szerkesztés után** | SUBSET_COMPLETED | 29 felső szintű (1 wrapper + 28 sima) + **42 gyerek = 70** | 0 | 0 | gyerek: `-E -B`, `core` = v2.0.12, csak aktív forrás és `tests` |
| `gui`, offscreen | **COMPLETED** | **86 / 86** (7 modul) | 0 | 0 | `core` = v2.0.12; 49 aktív modul + `fiveaxis_headless.py` (dokumentált gyökér-belépési pont, a `test_headless_panel` importálja) |
| `harness` (a regiszter változott) | **COMPLETED** | **102 / 102** | 0 | 0 | tesztinfrastruktúra |
| `discover_all` | DISCOVERED | pipeline 154, machine 325, learning 133, render 6, gui 86, harness 102: mind = regiszter | – | 0 | nem eredmény |

A 28 sima ID azonos a szerkesztés előttivel. A pipeline ID-különbség pontosan a regiszterváltozás: −3, +1.

### 3.2 M17–M20 parancsok átirányított kimenettel

A futtatás a következőképp történt (`probes/run_cmd.py`):
- friss `-I -B` interpreter, üres ideiglenes cwd;
- a profilváltozó eltávolítva, `GIT_OPTIONAL_LOCKS=0`;
- a modul fájlból importálva, a CLI nem fut;
- a modul `OUT` globálisa a processzen belül átállítva az új mappára;
- a szkripteken nem változtattam.

Bezárás két rétegben:
1. Egy `sys.addaudithook` a kimeneti mappán és a temp könyvtáron kívül minden írást `PermissionError`-ral tilt. Negatív kontroll: a tiltott írás blokkolva, exit 4, a történeti `task_math_17` érintetlen.
2. Teljes fa-pillanatkép (méret + mtime, `.git/index` is) minden köteg előtt és után: **nincs eltérés**.

Az M17 `FOUR` STL csak olvasott történeti bemenet.

| Parancs | Előtte | Utána | Előtte = utána | A történeti bizonyítékhoz képest |
|---|---|---|---|---|
| M17 `real` | OK, 47 s | OK, 56 s | **azonos** | Az útvonal-eredmények azonosak: két torony 60 → 40, tórusz 4,2899 → 4,0613, négy torony 178,64 → 120, FEASIBLE. Eltér: időmérések, `task_sha256`/`record_sha256` (gépidentitás és motor, A1), `global_route.py` hash (A1-fájl), új `machine_identity`. |
| M18 `evidence` | OK | OK | **azonos** | Eltér: időmérések, modul-hash, új `machine_identity` (EXFIX-01). **Profil feletti dőlés fixture:** a mező 35° = a profil `bed.max_tilt` (30°) + 5°. Az eredmény `TILT_ABOVE_LIMIT`, `UNRESOLVED`, `max_tilt_deg = 30`, vagyis **elutasítva**. A történeti fixture rögzített 45° volt, ugyanezzel az eredménnyel. A 7 elutasítási eset mind UNRESOLVED. |
| M19 `evidence` | OK | OK | **azonos** | csak `machine_identity`, modul-hash és időmérés |
| M20 `audit` | OK | OK | **azonos** | `all_reused_unchanged_or_bound = False`: 5 újrahasznosított modul változott a HEAD-hez vagy a kötéshez képest (`machine_profiles`, `motion_5d`, `path_point_evaluator`, `nonplanar_layers`, `nonplanar_deposition`). **Várt:** a történeti BOUND_EVIDENCE elavult, a változás felismerése helyes. `engine_api_check = OK`. |
| M20 `evidence` | OK | OK | **azonos** | `engine_sha256` 36a6 → b1d8 (F2/B: új identitás). **Várt UNRESOLVED marad:** `SIMULTANEOUS_DEPOSITION`, `TIME_LAW_UNRESOLVED`, a munkadarab a lapforgatás alatt, `KNOT_CROSSING_UNRESOLVED`. |
| M18/M19/M20 `state` | `FileNotFoundError` | OK, „absent” | – | – |

### 3.3 Kampánykapuk, utasítással és anélkül (processzen belüli `SV_SET` felülírással, repófájl létrehozása vagy törlése nélkül)

| Futás | Eredmény | Blokkoló ellenőrzések |
|---|---|---|
| `pb01b_gate0` (utasítás a `docs/instructions/`-ben) | BLOCKED, return 2; `instructions_complete` igaz | `head_is_tag`, `tracked_worktree_clean`, `engine_sha256_equals_6b_record`, `evolve_02b_and_6b_modules_identical_in_v2_0_12` (mind korábbi eredetű) |
| `pb01b_gate0_absent` | BLOCKED, return 2 | + `instructions_complete` |
| `ev03_gate0` (az utasítás soha nem volt a repóban) | BLOCKED_DEPENDENCY_PATH_BRIDGE_01B, return 2 | `instructions_complete`, `head_is_path_bridge_01b_tag`, `tracked_worktree_clean`, `path_bridge_sources_unchanged`, `reused_algorithms_unchanged`, `reference_results_unchanged` |
| `ev03_gate0_present_other` (jelen lévő, de más utasítás) | ugyanaz; az utasítás hash-e és sorai rögzítve | ugyanaz |
| `pb01c_gate0` | return 2 (korai kilépés, változatlan) | – |
| `ev02a_preflight` / `_absent` | OK, return 0 / BLOCKED, return 2 | – / `instructions_complete` |

### 3.4 A futtatók által indított szkriptek eredete (`probes/script_origin.py`, `-I -B`, írás-bezárással)

Futtatások: `fiveaxis_headless` kalibráció, generálás v1.2-vel és legacyvel, `sphere_fast_calibration` (50 pont), `profile_result_verifier`. Mind exit 0, a `core` mindenhol a v2.0.12-ből jön. Más gyökérmodul nincs, kivéve a gömbszkriptben a dokumentált `fiveaxis_headless.py`-t. Blokkolt írás nem volt. A verifier 0 hibát talált.

## 4. G2 – értékelés

- **Váratlan hiba, error vagy kihagyás:** nincs. A várt negatívumok:
  - a kampánykapuk BLOCKED állapota (HEAD ≠ tag, piszkos fa, motorváltás);
  - az M20 audit elavult kötése;
  - az M18 elutasítási fixture-jei;
  - a szimultán lerakás és az időtörvény UNRESOLVED állapota.
- **Eredet:**
  - aktív kódnál a `core` és a `core.*` csak a `versions/v2.0.12/source`-ból jön;
  - engedett még a `fiveaxis_headless.py` (gyökér-belépési pont) és a tesztinfrastruktúra;
  - kivétel az `evolve_02a.py`: ez szándékosan v2.0.11-es történeti kampány, nem része az S kapunak.
- **Fájlonkénti bizonyíték:** [`evidence_matrix.csv`](../../headless_results/source_validation/evidence_matrix.csv). Tartalma: a 13 szerkesztett és 2 új fájl, valamint a preflight 3.3-as listája. Ez utóbbi 8 sor, mert a `task_math_18–20` a szerkesztettek között szerepel.
- **Kötés:**
  - a szerkesztés előtti futások (`pre_runners`, `pre/*`) a `8c08a700…` manifesthez kötődnek;
  - a szerkesztés utániak az új `97399d55…`-hez (259 fájl, pontosan a 11 szerkesztett kódfájl különbözik);
  - a GUI-csomag egyik bemenete sem változott.
- **Ítélet: S = PASS.**

## 5. A történeti hash-rögzítésekre gyakorolt hatás

A bizonyítékfájlokhoz nem nyúltam. A [`cascade.json`](../../headless_results/source_validation/cascade.json) minden olyan történeti JSON-rögzítést összevet, amely egy szerkesztett fájlt hash-sel köt:
- 109 rögzítés van;
- 19 már a szerkesztés előtt elavult volt;
- **90 az én szerkesztéseim miatt fordult** egyezőről eltérőre.

Két csoportjuk van:
1. **Pillanatkép, nincs élő fogyasztója:**
   - `arch_clean_01/02` gráf és scan;
   - `supportfree_00/snapshot_pre`;
   - a `task_verify_test_harden_01`, `test_migrate_01` és `…_fix_01` állapotfájljai.

   Ezek időponthoz kötött leírások, nem igényelnek teendőt.
2. **Élő újraellenőrzés olvassa:**
   - az EVOLVE-03 gate0 `path_bridge_sources_unchanged` (01B VERIFY: `path_bridge_01b.py`, `test_path_bridge_01b.py`);
   - az EVOLVE-02B `evolve_02a_sources_unchanged`;
   - az EVOLVE-02A `verify` és `source_snapshot`;
   - a PATH-POST-01 védett fájljai (`evolve_03.py`, `path_bridge_01c.py`);
   - a 01C VERIFY lánc;
   - a CHECK-CORE-01 bizonyíték-újrahasznosítás.

   Ezek a kapuk már a szerkesztés előtt BLOCKED vagy elavult állapotban voltak (motorváltás, HEAD ≠ tag, piszkos fa). Mostantól a szerkesztett fájlokat is változottnak jelzik. Ez helyes változásfelismerés, de **jóváhagyandó** (N1).

## 6. Biztonságosan törölhető jelöltek (csak javaslat, semmit nem töröltem)

| Jelölt | Miért biztonságos | Feltétel |
|---|---|---|
| Gyökér `ARCHITECTURAL_INVARIANTS.md`, `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` (követett, ` D`) | Bájtra azonos másolat van a `docs/` alatt, és már nincs rájuk futásidejű vagy link-hivatkozás | A3: commitkor áthelyezésként rögzíteni |
| `CHECK-ARCH-01_Codex.md`, `TASK-CHECKPOINT-01/02_Codex.md`, `TASK-MATH-07/08_Codex.md` (követett, ` D`) | A tartalmuk a git-történetben van; csak történeti riportok említik szövegesen; futásidejű hivatkozás nincs | A3 |
| Gyökér `SUPPORTFREE-00.md`, `CHECKPOINT-04-PREFLIGHT.md`, `SOURCE-VALIDATION.md` (nem követett) | Utasításfájlok, és a feladatuk lezárult. Megjegyzés: a 259-es manifestmódszer név szerint felsorolja a `SUPPORTFREE-00.md`-t. | A „nem kerül be” szabály szerint kizárni; a manifestmódszer előbb frissítendő |
| H01–H04 headless kimenetek (2026-12-02 09:24) | Generált kimenet, rögzítetlen futtatóval | D3 |
| `headless_results/source_validation/runs/negctl/` | Csak a meghajtó önellenőrzése | A riport lezárása után |

## 7. Nyitott döntések (egyiket sem hoztam meg)

| # | Kérdés | Állapot és javaslat |
|---|---|---|
| A1 | A 22:44–22:49-es változások (11 `.py` + EXFIX-01 riport) bekerülhetnek-e? | Az S kapu PASS: a 11 fájl friss, kötődő bizonyítékot kapott (mátrix). A jóváhagyás a tiéd. |
| A2 | Regiszter: **13 PENDING** bejegyzés (1–10. és az új 12–14.) és a #11 (FIX-01) diffje | Mind CONSISTENT (2.4); az átnézésük a tiéd |
| A3 / D1 | A 7 követett törlés | A dokumentáció megmaradt (`docs/`). Javaslat: commitkor 2 áthelyezésként és 5 törlésként rögzíteni. |
| D2 | Szándékos volt a 21 eltűnt utasításfájl? Van másolat? | Változatlan. A `state` parancsok mostantól „absent” jelzést adnak. |
| D3 | A H01–H04 kizárása | Változatlan (javaslat: kizárni) |
| D4 | A SUPPORTFREE-00 audit felvétele | Változatlan |
| D5 | Ideiglenes mentés a commit előtt | Változatlan: erősen ajánlott. A nem követett, aktív forrás és tesztek, valamint a mostani szerkesztések csak a munkafában vannak. |
| D6 | A 3 gyerekfuttató megerősítése | **Megtörtént** a kérésed szerint (2.3). A REGRESSION-04-ben a PATH-BRIDGE 42 gyerektesztjét már a futtató számolja, naplós elszámolás nem kell. Átnézendő az A2 része a #12–14-gyel. |
| N1 (új) | A történeti kapuk élő hash-ellenőrzései a szerkesztett fájlokat változottnak jelzik (5. fejezet) | Elfogadás várt mellékhatásként |
| N2 (új) | `evolve_03.py`: a törölt követett fájl összeomlás helyett „nem tiszta” | Viselkedésváltozás egy történeti kapuban; jóváhagyandó |
| N3 (új) | Új kódmanifest: `97399d5542165b902f9467c6bef14587a0ceadb786b573a720983ade483c6009` | A REGRESSION-04-et és a checkpointot ehhez kell kötni |

## 8. Parancsok

```
# G0 és identitás
python3 -I -B headless_results/source_validation/probes/state.py {pre|post}
.venv-dev/bin/python -I -B headless_results/source_validation/probes/g0.py {pre|post}
cd versions/v2.0.12/source && env -u FIVEAXIS_MACHINE_PROFILE ../../../.venv-dev/bin/python -E -B \
    ../../../headless_results/source_validation/probes/identity.py
# Tesztek
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py --out headless_results/source_validation/runs/{pre_runners|post_runners} \
    --suite-timeout 2400 --select tests/test_path_bridge_01b.py --select tests/test_headless_profiles.py --select tests/test_profile_regressions.py
env -u FIVEAXIS_MACHINE_PROFILE QT_QPA_PLATFORM=offscreen .venv-dev/bin/python -B scripts/run_tests.py --out headless_results/source_validation/runs/gui --suite gui --suite-timeout 3600
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py --out headless_results/source_validation/runs/harness --suite harness
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py --out headless_results/source_validation/runs/discover_all --discover-only
# Parancsok átirányított OUT-tal (név:szkript:függvény[:arg]); SV_OUT_ATTR / SV_SET a processzen belüli felülíráshoz
headless_results/source_validation/probes/run_batch.sh {pre|post} m17_real:scripts/task_math_17.py:real m18_evidence:scripts/task_math_18.py:evidence …
# Elemzők
probes/{compare,pre_post,ast_diff,instr_resolution,cascade,registry_review,pb_negctl,matrix,tree}.py
```

## 9. Indítható-e a REGRESSION-04?

**Igen**, a következőkkel:
- a kötés az új `97399d55…` manifestre és az `a9c1d251…` regiszterre kerüljön;
- integrált, nem GUI futás legyen (pipeline, machine, learning, render, harness), egyetlen menetben;
- a PATH-BRIDGE 42 tesztjét a futtató gyerekként számolja (`post_runners`-ben igazolva);
- a GUI-t nem kell megismételni, mert a bemenetei nem változtak; a harness megismételhető.

Az A1–A3 és az N1–N3 döntés a REGRESSION-04 után, de a lezárás előtt kell.

## 10. Bizonyítékok (`headless_results/source_validation/`)

| Fájl / mappa | Tartalom |
|---|---|
| `state_{pre,post}.json`, `g0_{pre,post}.json`, `manifest259_{pre,post}.json`, `identity_{pre,post}.json` | alapállapot, manifestek, identitás |
| `pre_edit/`, `pre_edit_manifest.json`, `ast_diff.json`, `registry_diff.json` | szerkesztés előtti másolatok és diffek |
| `runs/pre_runners`, `runs/post_runners`, `runs/gui`, `runs/harness`, `runs/discover_all` | futtatói kimenetek (`run_manifest.json`, naplók, gyerekrekord és ítélet) |
| `runs/pre/*`, `runs/post/*` | parancsok átirányított kimenete és `_driver_record.json` (modulok, írások, subprocessek) |
| `runs/pre/compare.json`, `runs/pre_post_compare.json` | összevetés a történeti bizonyítékkal, illetve előtte és utána |
| `runs/origin/*` | a szkriptgyerekek eredete |
| `tree_*.json` | fa-pillanatképek (bezárás) |
| `instr_resolution.json`, `pb_negctl.json`, `link_check.json`, `cascade.json`, `registry_review.json` | ellenőrzések |
| `evidence_matrix.{csv,json}`, `checksums.sha256` | mátrix és ellenőrzőösszegek |
| `logs/` | konzolnaplók |
| `probes/` | minden használt szkript |
