# TASK-VERIFY-TEST-HARDEN-01 – megbízható checkpoint-ellenőrző és közös gyerekprotokoll

**Bázis:** v2.0.12 · `evolve-03` · HEAD `a964bdf53374491d0c3baadadefc3285d404700e` (tag `math-01-16`) · 2026-12-01
**Mód:** SCOPED_TEST_INFRASTRUCTURE_FIX
**Bizonyítékok:** [`headless_results/task_verify_test_harden_01/`](../../headless_results/task_verify_test_harden_01/), a [`manifest.txt`](../../headless_results/task_verify_test_harden_01/manifest.txt) szerint.

| Kapu | Eredmény | Röviden |
|---|---|---|
| G0 – rögzítés és leltár | **PASS** | Nincs új eltérés a FIX-R2 óta, csak maga a feladatleírás új. A 25 wrapper, 6 egyéb subprocess-hívó és a futtató újraszámolva. Független baseline: 732 felső szintű és 359 gyerekazonosító. |
| G1 – VERIFY-FIX-01 | **PASS** | Új ellenőrző: `scripts/verify_checkpoint_stage.py`. 42 eldobható repós teszt. A régi segéd 3 hamis PASS-a reprodukálva, az új mindet elutasítja. |
| G2 – TEST-HARDEN-01 | **PASS** | Közös segéd: `tests/child_protocol.py`. Befagyasztott regiszter: `scripts/test_id_registry.json`. A 25 wrapper migrálva, egyik sem BLOCKED. A `scripts/run_tests.py` megkeményítve. |
| G3 – célzott elfogadás | **PASS** (a hatókörre) | 25/25 wrapper, 359 gyerekteszt, az azonosítók egyeznek a G0 baseline-nal, 0 kihagyás. Az F1 mindkét sorrendje rendben; harness 99/99; felfedezés-only 6/6 csomag. |

**A checkpoint nem kész (NOT_READY).** Ehhez kell még a TEST-MIGRATE-01, a 11 változott forrásfájl célzott validálása (a GUI-val együtt), egy integrált teljes regresszió és a jóváhagyásod. Teljes regresszió nem futott (NOT_RUN). Fizikai biztonságról nincs állítás: NOT_QUALIFIED, változatlanul. Nem volt stage, commit, tag vagy törlés.

## 1. G0 – rögzítés és leltár

### 1.1 Állapot ([`g0_pin.json`](../../headless_results/task_verify_test_harden_01/g0_pin.json), [`state_pre.json`](../../headless_results/task_verify_test_harden_01/state_pre.json))

- **Git:**
  - HEAD `a964bdf…`, ág `evolve-03`, tag `math-01-16`.
  - Az index üres, nincs ütköző bejegyzés.
  - 26 módosított követett fájl és 726 követetlen útvonal.
- **Aktív gyökér:** a `VERSION` 2.0.12, így az aktív gyökér `versions/v2.0.12/source`. Friss gyerekben a `core` innen töltődik. A v2.0.11-re nincs visszaesés.
- **Környezet:**
  - `.venv-dev`: CPython 3.9.6; numpy 1.26.4, trimesh 4.6.13, shiboken6 6.7.3.
  - A környezetben nincs `FIVEAXIS_*` és `PYTHON*` változó.
- **Profilok:**
  - Az alapértelmezett profil `config-v1.2` (`mcfg` gép `c69fab729cff2435e904`, világ `66edf433018d5d1aa76e`, config `2247aacd…c668`).
  - A `legacy` profil: gép `15270318703e483673b9`, világ `6d8f4e74d4bd442fc3f5`.
  - A motorhash `b1d8b3901ba8c22b…`, a FIX-R2 döntése szerint.
- **Eltérés a FIX-R2 óta:**
  - Változott vagy eltűnt fájl nincs; egyetlen új fájl a `TASK-VERIFY-TEST-HARDEN-01_Codex.md`.
  - A FIX-R2 manifestje 112/112 egyezik, ezért a hatásmátrixa és a negatív kontrolljai újrahasznosíthatók.

**A 22:44–22:49-es változások ([`g0_drift_22_44.json`](../../headless_results/task_verify_test_harden_01/g0_drift_22_44.json))**

Ez 11 `.py` fájl és a `docs/reports/EXFIX-01_REPORT.md`. Mind a 12 bájtra azonos a FIX-R2 záró állapotával. Külön rögzítettem őket; a tartalmuk elfogadása továbbra is a célzott validálástól és a jóváhagyásodtól függ. Ez a feladat nem hagyja jóvá őket commitra.

- **Javított szondahiba:** a `g0_pin.json` `drift_22_44.unchanged_since_fix_r2` mezője rossz referenciához hasonlított: a git HEAD blobjához, nem a FIX-R2 munkafájához. Az összevetést a G0-kori `state_pre.json` alapján újraszámoltam. A `g0_pin.json` változatlan maradt, a mezőjét ez a fájl váltja ki.

### 1.2 Wrapperek, subprocess-hívók és a futtató ([`wrapper_inventory.json`](../../headless_results/task_verify_test_harden_01/wrapper_inventory.json), [`.csv`](../../headless_results/task_verify_test_harden_01/wrapper_inventory.csv))

**Újraszámolás AST-alapon:** 87 tesztfájl, ebből 25 önmagát újraindító wrapper, mind a `tests/` alatt. A FIX-R2 23 + 2-es száma megerősítve. Hat egyéb subprocess-hívó van:
- `test_headless_profiles`, `test_path_bridge_01b`, `test_profile_regressions` (pipeline);
- `test_fast_cube` (learning), `test_motion_5d` (machine), `test_machine_profile_gui` (GUI).

Ezek csak auditot kaptak, nem változtak. Három aktív tesztfájl egyik csomagban sincs benne (`core/slicing/test_deposition_*.py`); ezt csak rögzítem.

**A 25 wrapper a migráció előtt:**
- mind aktív forrású (`cwd=SOURCE`, `-E -B`);
- egyik sem tiltotta a profilváltozót, nem ellenőrizte az importgyökereket, és nem írt gépi rekordot;
- 19 csak a kilépési kódot nézte, 4 a futásszámot is (ebből egy a kihagyást is), 2 az F1-mintát követte.

| Wrapper | Gyerekosztály | Gyerekteszt | Időkorlát (s) | Régi őr | Explicit extra first-party fájl |
|---|---:|---:|---:|---|---|
| `test_adaptive_integration` | 2 | 12 | 600 | csak kilépési kód | – |
| `test_evaluator_cache_identity` | 5 | 13 | 900 | szám + kihagyás | – |
| `test_evaluator_hygiene` | 3 | 8 | 900 | csak kilépési kód | – |
| `test_extrusion_math` | 2 | 14 | 600 | csak kilépési kód | – |
| `test_geometry_preserving_alignment` | 2 | 10 | 900 | csak kilépési kód | `tests/test_layer_alignment.py`, `tests/test_perimeter_offset.py` |
| `test_global_route` | 2 | 9 | 900 | csak kilépési kód | – |
| `test_kinematic_jacobian` | 3 | 9 | 600 | csak kilépési kód | – |
| `test_layer_alignment` | 2 | 16 | 900 | csak kilépési kód | `tests/test_perimeter_offset.py` |
| `test_material_candidate_index` | 2 | 7 | 900 | csak kilépési kód | – |
| `test_model_identity` | 2 | 29 | 120 | csak kilépési kód | – |
| `test_nonplanar_deposition` | 6 | 21 | 900 | szám | – |
| `test_nonplanar_layers` | 7 | 16 | 900 | szám | – |
| `test_nonplanar_motion` | 5 | 13 | 1200 | szám | – |
| `test_nonplanar_profile_context` | 1 | 3 | 600 | F1 | – |
| `test_orientation_interpolation` | 3 | 9 | 600 | csak kilépési kód | – |
| `test_path_subdivision` | 3 | 12 | 600 | csak kilépési kód | – |
| `test_perimeter_offset` | 2 | 16 | 900 | csak kilépési kód | – |
| `test_planar_contour_topology` | 2 | 28 | 60 | csak kilépési kód | – |
| `test_planar_infill` | 1 | 22 | 600 | csak kilépési kód | – |
| `test_planar_layer_height` | 1 | 14 | 60 | csak kilépési kód | – |
| `test_point_grid` | 2 | 16 | 900 | csak kilépési kód | – |
| `test_profile_consistency` | 6 | 16 | 600 | F1 | `fiveaxis_headless.py` |
| `test_seam_selection` | 2 | 14 | 600 | csak kilépési kód | – |
| `test_slice_cache_identity` | 1 | 18 | 300 | csak kilépési kód | – |
| `test_triangle_index` | 2 | 14 | 900 | csak kilépési kód | – |
| **Összesen** | | **359** | | | |

**Fixture-függések (csak olvasás):**
- `tests/fixtures/automatic_follow_cube.stl`;
- a `headless_results/task_02_07_06b_vis_01/models/` tóruszai és tornyai;
- `definy test snakes.stl`;
- `headless_results/task_math_19/evidence.json`;
- az EVOLVE-02A/02B és a PATH-BRIDGE tárolt állapotai.

Gyereken belüli unokafolyamatot két wrapper indít: `test_model_identity` és `test_slice_cache_identity` (`PYTHONHASHSEED`-próba).

**A futtató a változtatás előtt:**
- a teljes `os.environ`-t továbbadta, a profilváltozóval együtt;
- nem volt elvárt azonosító- vagy darabszámlistája;
- a kihagyást sikernek vette, és a naplót nem őrizte meg.

### 1.3 Független baseline-azonosítók ([`baseline/`](../../headless_results/task_verify_test_harden_01/baseline/))

Minden azonosító a módosítás előtti fájlokból jön, háromféle független módon:

1. **Felfedezés csomagonként** a futtató saját módján, csak betöltéssel. Eredmény: pipeline 182, machine 325, learning 133, render 6, GUI 86. Mind 0 betöltési hibával, ez összesen 732.
2. **Gyerekazonosítók futásidejű betöltőből.** Minden wrapperfájl `__main__`-ként, friss `-E -B` gyerekben futott, üres munkakönyvtárban, a záró futtatóutasítás nélkül. A gyereksort a fájl saját `load_tests`-e, illetve F1-nél a `child_cases()` építette; teszt nem futott. Eredmény: 359 azonosító, `core` mindenhol a v2.0.12-ből.
3. **Statikus AST-kinyerés.** Mind a 25 fájlon egyezik a 2. ponttal. Az F1 két fájlja a FIX-R2 futásidejű azonosítóival is egyezik (16 és 3).

**A pipeline betöltéskori kötése** ([`baseline/file_bindings.json`](../../headless_results/task_verify_test_harden_01/baseline/file_bindings.json)) fájlonként friss folyamatban mérve:
- 7 történeti fájl (v2.0.11): `beam_plate_study`, `head_position_validation`, `logcode`, `motion_transition_study`, `reference_layer_sequence`, `reference_plane_slicing`, `requalify_study`;
- 4 aktív fájl (v2.0.12): `csv_pipeline`, `path_topology`, `runtime_log`, `stl_import_regression`;
- 33 fájl betöltéskor nem tölt `core`-t (a 25 wrapper és 8 másik).

A pipeline tehát vegyes; a regiszter így is címkézi. A történeti teszteket nem irányítottam át.

### 1.4 Meglévő hibák, külön rögzítve

Ezek a FIX-R2 és az ARCH-CLEAN-02 bizonyítékaiból jönnek; ebben a feladatban egyiket sem javítottam.

| Hiba | Állapot |
|---|---|
| CHECKPOINT-04 E1/E2 betöltési hiba | Az F1 javította; ebben a feladatban is 0 betöltési hiba. |
| VIS-01 forráshash-őr és VIS-03 címkefüggő `sequence_id` az aktív forráson | Csak árnyékfutásban hibás; a pipeline-ban a v2.0.11-en futnak. Az elvárás nem változott (TEST-MIGRATE-01). |
| Az M18–M20 `BOUND_EVIDENCE` történeti hash-kötései (9/12, 12/17, 10/17) | Változatlanok, nem pecsételtem újra. |
| A 25 wrapper állapota a 22:44-es forrásváltozás óta | Nem volt mérve; a G3 futás tisztázta: mind zöld (3.1). |

### 1.5 Adatbázis

- **Az új tesztsegédek nem érik el az élő adatbázist.** Statikus keresés (`sqlite`, `learning_db`, `LearningDatabase`, `FIVEAXIS_LEARNING_DB`) a segédben, az ellenőrzőben, a futtatóban és a harness-tesztekben: egyetlen találat sincs. Az egyetlen előfordulás a regiszterben a `test_learning_db.*` tesztazonosítók neve, ami adat.
- **Minden új teszt ideiglenes fixture-öket használ**, és a gyerek `TMPDIR`-je is ideiglenes.
- **A 21 GB-os adatbázis, a `-wal` és a `-shm` stat-ja** (méret, mtime, **ctime**, inode) az elején és a végén azonos ([`db_isolation.json`](../../headless_results/task_verify_test_harden_01/db_isolation.json)).
- **Korlát:** a stat nem tartalmi bizonyíték. A változatlan ctime kizárja a fájlrendszer-API-n át történt írást, de a nyers eszközszintű írást vagy az óra átállítását nem. Hash-t szándékosan nem számoltam.

## 2. G1 – VERIFY-FIX-01: megbízható checkpoint-ellenőrző

### 2.1 A régi segéd tényleges hibái ([`g1/original_vs_new.json`](../../headless_results/task_verify_test_harden_01/g1/original_vs_new.json), naplók: [`g1/logs/`](../../headless_results/task_verify_test_harden_01/g1/logs/))

A régi segédet (`headless_results/checkpoint_04/probes/verify_staged.py`, SHA-256 `0030806d…868d`, változatlan) bájtra azonos másolatként futtattam eldobható repóban. Az új ellenőrző ugyanazokon az állapotokon futott.

| Állapot | Régi kilépés | Új kilépés |
|---|---:|---:|
| Pontos index (alapeset) | 0 | 0 |
| **Hamis PASS 1:** módosított saját kimenet | **0** | 1 MISMATCH |
| **Hamis PASS 2:** kihagyott saját kimenet | **0** | 1 MISMATCH |
| **Hamis PASS 3:** sikertelen `git show` egy üres jelöltnél (hiányzó blob objektum) | **0** | 3 GIT_ERROR |
| Hamis FAIL: ékezetes fájlnév (idézett `--name-only` kimenet) | 1 | 0 |

### 2.2 Az új ellenőrző (`scripts/verify_checkpoint_stage.py`)

**Csak olvas:** nem stage-el, és nem ír sem az indexbe, sem az objektumtárba. Python 3.9-cel és a standard könyvtárral fut.

**Manifest `FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V1`:**
- pontos kulcskészlet: `checkpoint`, `head`, `manifest_path`, `seal_path`, `entries`, `own_outputs`;
- bejegyzésenként: `path`, `operation` (`add` vagy `modify`), `sha256`, `mode` (`100644` vagy `100755`), és opcionálisan `baseline_blob`;
- minden saját kimenet hash-sel szerepel, a stage-útvonallistát is beleértve.

**Elutasítja:**
- a duplikált kulcsot, a NaN-t, a duplikált útvonalat és a kis-nagybetűs ütközést;
- a hibás digestet, az ismeretlen műveletet vagy módot;
- a bejárást (`..`, `.`, üres szegmens), az abszolút útvonalat, a `.git` szegmenst, a backslasht és a nem NFC útvonalat.

**Jóváhagyási lánc, körkörös önhash nélkül:**
1. A manifest sem a saját bájtjait, sem a pecsétet nem tartalmazza.
2. A pecsét (`…_SEAL_V1`) a manifest SHA-256-ját, útvonalát és a HEAD-et köti.
3. A pecsét SHA-256-ja **külső rögzítés**: a jóváhagyott checkpoint-tervben szerepel, **a stage előtt** kell megszerezni, és `--seal-sha256` paraméterként kell megadni. Enélkül semmi nem megy át.
4. A manifest és a pecsét maga is a várt indexváltozás része: mindkettőnek a staged bájtjai is egyeznek az ellenőrzött bájtokkal.

**Ellenőrzések:**
- Csak NUL-elválasztott plumbinggal dolgozik: `ls-files -z --stage`, `ls-tree -r -z`, `diff-index -z --ita-invisible-in-index`, `ls-files -z -v`, `check-attr -z`, `cat-file blob`.
- **Minden git-hívás kilépési kódját nézi.** Az üres blob érvényes tartalom, nem sikertelen olvasás.
- Ellenőrzi:
  - a HEAD pontos egyezését, valamint a várt és a tényleges indexváltozás pontos halmazegyenlőségét;
  - a staged blobok SHA-256-ját és Git-módját;
  - a munkafa és az index bájtjainak és végrehajtási bitjének egyezését.
- **Nem támogatott, ezért elutasítja** (zárva hibázik):
  - törlés, átnevezés (törlés + hozzáadásként látszik), symlink, submodule, típusváltás;
  - unmerged bejegyzés, intent-to-add, skip-worktree vagy assume-unchanged jelző;
  - tartalomszűrő és normalizálás (`filter`, `text`, `eol`, `crlf`, `ident`, `working-tree-encoding`, `core.autocrlf`), kikapcsolt `core.fileMode`;
  - a `GIT_DIR`/`GIT_INDEX_FILE`/`GIT_WORK_TREE`-féle átirányítás.
- **Kilépési kódok:** 0 PASS, 1 MISMATCH, 2 INVALID_INPUT, 3 GIT_ERROR. Nincs újrapróbálkozás.
- A JSON-ítélet a futtatott git-parancsokat és azok kilépési kódjait is tartalmazza.

**Sémavázlat** ([`g1/schema_example/`](../../headless_results/task_verify_test_harden_01/g1/schema_example/)): eldobható fixture-ből készült példa (manifest, pecsét, jóváhagyási digest). **Ez nem checkpoint-lista**; a valódi listát a CHECKPOINT-04 lezárásakor kell újragenerálni.

### 2.3 Tesztek (`tests/harness/test_checkpoint_stage_verifier.py`, 42 teszt)

Minden eset saját ideiglenes repóban fut, rendszer- és globális git-konfiguráció nélkül, rögzített szerzővel. Az ellenőrző subprocessként fut, és a teszt a **pontos kilépési kódot** és az okot is ellenőrzi.

**Pozitív esetek:**
- pontos index;
- üres jelölt és üres saját kimenet;
- szokatlan fájlnevek: szóköz, ő/é, tabulátor, újsor.

**Negatív esetek:**
- **Saját kimenetek és útvonalak:** kihagyott vagy módosított saját kimenet, módosított stage-lista, többletútvonal, hiányzó útvonal, elavult manifest.
- **Manifest és pecsét:** a pecsételés után módosított manifest, módosított pecsét, újrapecsételés új jóváhagyás nélkül, eltérő staged manifest, hibás vagy hiányzó digest.
- **Séma:** duplikált bejegyzés, kis-nagybetűs ütközés, 9 sémahiba, 8 útvonalhiba, hibás JSON, hiányzó argumentum.
- **Git és környezet:** rossz HEAD, hamis git (128), sérült objektumtár (üres blob), `GIT_INDEX_FILE`, nem a repó gyökere.
- **Index és munkafa:** staged és munkafa-módeltérés, a stage után módosított munkafa, symlink és többlet-symlink, törlés, átnevezés, konfliktus, intent-to-add, submodule, skip-worktree, szűrő és `autocrlf`.
- **A régi segéd 5 esete** (2.1), hash-sel rögzített másolattal. Ha a régi segéd hiányzik, a teszt bukik, nem hagyja ki magát.

## 3. G2 – TEST-HARDEN-01: közös gyerekprotokoll és futtató

### 3.1 Közös segéd (`tests/child_protocol.py`)

Csak tesztinfrastruktúra: standard könyvtár, és soha nem importál termékkódot.

**A wrapper-szülő (`verify_child`):**
- `sys.executable -E -B <abszolút szkript> --child-record <út>` alakban indítja a gyereket, üres ideiglenes munkakönyvtárban;
- a gyerek környezetét szabályozza: a `PYTHON*`, a környezeti `FIVEAXIS_MACHINE_PROFILE` és a protokoll saját változói kikerülnek, a `TMPDIR` elszigetelt;
- a profilt csak akkor állítja be, ha a regiszter explicit profilt ír elő.

A szülő akkor fogad el, ha a gyerekrekord igazolja, hogy:
- a kilépési kód 0, a szerződés és a mezőtípusok szigorúan érvényesek;
- az azonosítók **multihalmaza** pontosan a regiszteré, és minden teszt pontosan egy `success`;
- nincs kihagyás, bukás, hiba, várt bukás, váratlan siker, subtest-bukás vagy subtest-hiba;
- a gyereksor nem üres, és a `-E -B` érvényben volt;
- a `core` a regiszter forrásgyökeréből jött, és minden first-party modul (a tranzitívakat is beleértve) onnan vagy fájlszinten engedett útvonalról;
- a profilkörnyezet a regiszter szerinti;
- a munkakönyvtárba csak az explicit engedélylistán szereplő fájl került;
- nem volt időtúllépés.

**Felfedezésben:**
- a `load_tests` csak a wrappert adja vissza, gyerekmódban pedig a `CHILD_CASES`-t;
- mindkét módban ellenőrzi, hogy a modul minden `TestCase`-e vagy gyerek-eset, vagy maga a wrapper. A kimaradó osztályt betöltési hibaként jelzi.

**Egyéb védelmek:**
- Rekurzió ellen: a gyerekben a `FIVEAXIS_CHILD_PROTOCOL_DEPTH` be van állítva, és a `verify_child` ott azonnal hibázik.
- Nincs `sys.modules`-törlés, és a felfedezés szülőfolyamatában nincs `sys.path`-módosítás.

**Közvetlen futtatás:** a `python tests/test_x.py [unittest-opciók]` változatlanul a gyereksort futtatja a folyamaton belül. Az F1 `--child-record` felülete is megmaradt.

**Megőrzés:** ha a szülő környezetében be van állítva a `FIVEAXIS_CHILD_RECORD_DIR`, a gyerekrekord, a nyers gyereknapló és a szülő ítélete oda másolódik. Ezt a változót a gyerek nem kapja meg.

**Gyerekrekord (`FIVEAXIS_CHILD_RECORD_V1`), pontos mezőkészlet:**
- szkript, `CHILD_CASES`, `tests_run`;
- tesztenként: azonosító, kimenetelek, sikeres subtestek, idő;
- diagnosztika (traceback vagy kihagyási ok);
- first-party modulok, `core_file`, `sys.path` eleje;
- profil: import- és indítási érték, valamint az alapértelmezett profil, ha már betöltődött;
- Python: futtatható, verzió, `-E`/`-B` jelzők; munkakönyvtár, futásidő, `was_successful`.

**Azonosítók:** a `__main__.` előtag a fájlnévre cserélődik, így a gyerek- és a felfedezési azonosítók azonosak. Ez valódi ütközést nem takar el: a multihalmaz-összevetés a duplikátumot és a más modulból származó azonosítót is külön látja.

### 3.2 Befagyasztott regiszter (`scripts/test_id_registry.json`)

- **Forrás:** a 6 csomag és a 25 wrapper azonosítói a G0 baseline-ból **másolva**, nem a migrált kódból újraszámolva ([`probes/g2_build_registry.py`](../../headless_results/task_verify_test_harden_01/probes/g2_build_registry.py)).
- **Hatókörönként** benne van a baseline-digest is.
- **Változáskezelés:** hozzáadás, eltávolítás és átnevezés csak explicit `changes` bejegyzéssel lehetséges. A betöltő visszajátssza ezeket a baseline-digestre, így a szerkesztés jóváhagyott változás nélkül nem megy át, a régi azonosítók pedig leképezve megmaradnak.
- **Egyetlen változás:** a `harness` csomag 99 azonosítója `add` bejegyzésként került be, `reviewed: PENDING…` jelöléssel. A **te áttekintésed még hiányzik**.
- **Wrapperenkénti mezők:**
  - forrásgyökér és -szabály (`active`: a `VERSION`-ből számolt gyökérnek kell lennie);
  - profilszabály (`sanitized`, illetve explicit érték);
  - fájlszintű `extra_first_party` lista (1.2);
  - munkakönyvtár-engedélylista (mindenhol üres);
  - wrapper-azonosító.
- **Csomagcímkék:**
  - pipeline: `MIXED_ACTIVE_AND_HISTORICAL`, nem kizárólag aktív;
  - learning: `ACTIVE_WITH_HISTORICAL_PARTS` (KIN-02 és FIX-01 történeti részek);
  - machine, render, GUI: `ACTIVE`;
  - harness: `TEST_INFRASTRUCTURE`.

### 3.3 A 25 wrapper migrálása ([`migration.json`](../../headless_results/task_verify_test_harden_01/migration.json), diffek: [`diffs/`](../../headless_results/task_verify_test_harden_01/diffs/), előtte-másolatok: [`pre_edit/`](../../headless_results/task_verify_test_harden_01/pre_edit/))

A szkriptes migráció ([`probes/g2_migrate.py`](../../headless_results/task_verify_test_harden_01/probes/g2_migrate.py)) csak a wrapper-vízvezetéket érinti:
- **a wrapper-metódus törzse:** egyetlen `cp.verify_child(self, __file__, timeout=<a régi érték>)` hívás, a docstring és a magyarázó kommentek megmaradtak;
- **`load_tests`:** `cp.load_tests(...)` hívás, ugyanazokkal a gyerekosztályokkal, ott is explicit `CHILD_CASES`-sel, ahol eddig implicit volt;
- **a záró futtató:** `cp.main(...)`;
- **F1:** a saját izolációs szakasz kikerült;
- **importok:** a feleslegessé vált `subprocess`, `re`, `os`, `json` és `tempfile` import kikerült, az `import child_protocol as cp` bekerült.

A szkript ellenőrizte, hogy minden más felső szintű osztály, függvény és a védett importblokk **bájtra azonos**. A tesztosztályok, a teszttörzsek és a matematikai állítások nem változtak. A wrapper-metódusok neve sem változott, így a pipeline 182 felső szintű azonosítója is azonos.

- **BLOCKED wrapper nincs.**
- **Az első migrációs futásnak két hibája volt:**
  - egy wrapper-metódus elején a magyarázó kommentet is törölte;
  - a `cp` importot a third-party importok elé tette.

  A hash-ellenőrzött előtte-másolatokból visszaállítottam a fájlokat, javítottam a szkriptet, és újrafuttattam. A diffek a végső állapotot mutatják.
- **A régi wrapper-állítások lefedése:**

  | Régi állítás | Új ellenőrzés |
  |---|---|
  | `returncode == 0` | a kilépési kód ellenőrzése |
  | `Ran N` = a betöltő száma | a pontos azonosító-multihalmaz (erősebb: a törlést és a pótlást is észreveszi) |
  | a „skipped” szövegre keresés | a tesztenkénti `['success']` követelmény |
  | F1 `HISTORICAL_MINIMUM` alsó korlát | a regiszter pontos listája |

### 3.4 A futtató megkeményítése (`scripts/run_tests.py`)

**Megmaradt:**
- a `--suite` opció és a csomagok;
- a `QT_QPA_PLATFORM=offscreen`, a `QT_API=pyside6` és az ideiglenes `MPLCONFIGDIR`;
- az állapotnevek (COMPLETED, FAILED, BLOCKED) és a kilépési kódok (0, 1, 2).

**Új:**
- **Két független folyamat csomagonként**, mindkettő `-E -B`, a gyökérből, és a `sys.path[0]` értéke ugyanaz, mint a `-m unittest` esetén:
  1. felfedezési rekord (csak betöltés);
  2. végrehajtási rekord (újra felfedez és futtat).
- **A FAILED feltételei:**
  - a regiszter csomaghalmaza eltér, vagy a regiszter hibás, illetve nem játszható vissza;
  - hiányzó, üres vagy váratlan csomag;
  - eltérés a regiszter és a felfedezés között (hiányzó, többlet- vagy duplikált azonosító);
  - betöltési hiba, ami sosem számít tesztnek;
  - eltérés a végrehajtott és a felfedezett azonosítók között;
  - nem `success` kimenetel, a regiszterben megindokolt kihagyás kivételével;
  - nem nulla kilépés vagy időtúllépés (`--suite-timeout`, alapértelmezés 3600 s);
  - olyan wrapper, amelyiknek nincs pontosan egy sikeres gyerekítélete, vagy nem regisztrált wrapper ítélete;
  - `ACTIVE` csomagban más `versions/` gyökér betöltése.
- **Számlálás:** a felső szintű teszt, a wrapper, a gyerekteszt és az egyedi teszt külön szám (egyedi = felső szintű − wrapper + gyerek), nincs dupla számolás.
- **Profil:** alapból a `PYTHON*` és a környezeti profilváltozó kikerül, így a `config-v1.2` érvényes (EXFIX-01). A `--machine-profile NÉV` explicit és naplózott. A wrapper-gyerekek ilyenkor is a regiszter profilszabályát követik.
- **`--discover-only`:** állapota DISCOVERED, és a kiírás szerint „nothing ran”. Ez nem teszteredmény, és nem regressziós PASS.
- **Bizonyíték az `--out` mappában** (alapértelmezés: új mappa a rendszer ideiglenes könyvtárában):
  - nyers naplók, felfedezési és végrehajtási rekordok, gyerekrekordok, naplók és ítéletek;
  - `run_manifest.json`: állapotok, számok, idők, profil- és forrásazonosság, minden megőrzött fájl SHA-256-ja.
- **A `harness` csomag** új, explicit bejegyzés a `tests/harness` alatt. A pipeline-felfedezés nem megy bele, mert nincs `__init__.py`.

### 3.5 Negatív kontrollok és harness-tesztek

**`tests/harness/test_child_protocol.py` (42 teszt):** valódi gyerek fixture-fában, a segéd bájtazonos másolatával. Ahol a hibát valódi gyerekkel nem lehet előidézni, ott a gyerek kézzel készített rekordot ír.

- **A FIX-R2 mind a 21 kontrollja** név szerint leképezve (`F1_CONTROLS`, teljességét teszt ellenőrzi):
  - pozitív eset, üres gyereksor, rossz forrás, gyökér `core` átirányító, hiányzó `core`;
  - kihagyás, bukás, hiba, subtest-bukás, várt bukás, váratlan siker;
  - rossz vagy többletazonosító, nem nulla kilépés érvényes rekorddal;
  - hiányzó, hibás vagy idegen rekord, importhiba futás előtt;
  - időtúllépés, profil-szivárgás, írás a munkakönyvtárba.
- **Új esetek:**
  - azonosító-csere azonos darabszám mellett, duplikált azonosító;
  - hibás mezőtípusok (7 eset), `-E -B` hiánya, `setUpClass`-hiba a teszteken kívül;
  - kimaradó `TestCase`, kevert tranzitív modul (aktív `core` → történeti modul);
  - nem regisztrált wrapper vagy fájl, a `VERSION`-től eltérő aktív gyökér, rekurzió;
  - explicit profil, amely nem érvényes a gyerekben.
- **Pozitív esetek:**
  - több teszt és osztály, subtestekkel;
  - explicit `legacy` profil úgy, hogy a környezetben `config-v1.2` áll;
  - a környezeti profil kiszűrése;
  - explicit történeti gyökér;
  - engedélyezett munkakönyvtár-fájl, miközben a rekord a munkakönyvtáron kívül íródik;
  - megőrzött rekordok, közvetlen szkriptfelület, `core` nélküli felfedezési szülő.
- **Regiszter:** befagyasztott betöltés; jóváhagyás nélküli szerkesztés; jóváhagyott átnevezés és hozzáadás; hiányzó jóváhagyás vagy leképezés; duplikált kulcs.

**`tests/harness/test_run_tests_runner.py` (15 teszt):** a futtató és a segéd bájtazonos másolata fixture-fában. Lefedi:
- a COMPLETED-számlálást;
- a bukást, a megindokolatlan és az indokolt kihagyást;
- a betöltési hibát (nem számít tesztnek), a regiszter hiányzó és többletazonosítóját, az üres csomagot;
- a regiszter csomaghalmazát és integritását;
- a BLOCKED (2) esetet `-S` mellett;
- a profil alapértelmezett és explicit naplózását;
- a bukó gyereket, a DISCOVERED állapotot, az időtúllépést;
- az `ACTIVE` csomag idegen gyökerét és a nem üres `--out` mappát.

**A FIX-R2 42 eredeti kontrolljának bizonyítéka érintetlen;** nem futtattam újra és nem írtam felül.

### 3.6 A 6 egyéb subprocess-hívó

Ezek csak auditot kaptak, a fájlok nem változtak.

| Fájl | Mit indít | Megjegyzés |
|---|---|---|
| `tests/test_headless_profiles.py` | headless szkriptek, `-c` profilpróba | saját környezet, `ROOT` munkakönyvtár |
| `tests/test_path_bridge_01b.py` | `-c` gyerek, `cwd=SOURCE`, 900 s | nincs rekord |
| `tests/test_profile_regressions.py` | headless, verifier, `-c`; `clean_env()` | a `generate` hívásnak nincs időkorlátja |
| `core/learning/test_fast_cube.py` | `-c` job, 600 s | – |
| `core/machine/test_motion_5d.py` | `-c`, saját `TMPDIR`, 120 s | – |
| `core/ui/test_machine_profile_gui.py` | `fiveaxis_headless.py --generate 1` | `check=True` |

A teszteken belüli hívásokat a protokoll nem helyettesíti; a migrációjuk nem része ennek a feladatnak.

## 4. G3 – célzott elfogadás

### 4.1 Parancsok, kilépési kódok, időtartamok

| Parancs (a repó gyökeréből) | Kilépés | Idő |
|---|---:|---:|
| `python3 -B …/probes/g0_pin.py pin` | 0 | – |
| `python3 -B …/probes/g0_inventory.py` (a második futás; az elsőnél két szondahibát javítottam: a statikus kinyerőt és a kötési címkét) | 0 | 128 s |
| `python3 -B …/probes/g0_pin.py drift_fix` | 0 | – |
| `.venv-dev/bin/python -E -B …/probes/g1_evidence.py` | 0 | – |
| `python3 -B …/probes/g2_migrate.py save`, illetve `restore` és `migrate` (a második migrálás a végső) | 0 | – |
| `python3 -B …/probes/g2_build_registry.py --harness-ids …` | 0 | – |
| `python3 -B …/probes/g3_wrappers.py run`, majd `analyse` | 0, 0 | 157 s |
| `python3 -B …/probes/g3_order.py` (két, szándékosan külön futás) | 0 | 14 s |
| `.venv-dev/bin/python scripts/run_tests.py --suite harness --out …/runner/harness` | 0 | 77 s |
| `.venv-dev/bin/python scripts/run_tests.py --discover-only --out …/runner/discover_all` | 0 | 17 s |
| `python3 -B …/probes/g0_pin.py snapshot final`, majd `compare pre final` | 1 (várt: pontosan a 32 szándékolt útvonal) | – |
| `python3 -B …/probes/finalize.py ids`, `db`, `sources` | 0 | – |

A fejlesztés közben a harness-tesztfájlokat közvetlenül is futtattam (verifier 3×, protokoll 2×, futtató 2×). Ezek nem bizonyítékok; az elfogadási bizonyíték a futtatón keresztüli `harness` futás.

### 4.2 A 25 wrapper egyszer, a normál szülőkapun át ([`g3/wrappers/summary.json`](../../headless_results/task_verify_test_harden_01/g3/wrappers/summary.json))

**Módszer:**
- Egyetlen felfedezési szülőfolyamat futott (`-E -B`, a gyökérből, `sys.path[0]` mint a `-m unittest`-nél, profilváltozó nélkül).
- Mind a 25 fájl ugyanúgy töltődött be, mint a pipeline-felfedezésben, és minden wrapper **egyszer** futott.
- A gyerekek rekordja, nyers naplója és a szülő ítélete a [`g3/wrappers/children/`](../../headless_results/task_verify_test_harden_01/g3/wrappers/children/) alatt van.

**Eredmény:**
- **25/25 wrapper** sikeres, **359 egyedi gyerekteszt**, mind pontosan egy `success`.
- **0 kihagyás**, 0 betöltési hiba.
- A gyerekidők összege 154,3 s; a leghosszabb a `test_triangle_index` (20,8 s), a 60 s-os korlátú kettőé 2,2 s.
- **Az azonosítók** mind a 25 fájlon multihalmazként egyeznek a **G0 független baseline-nal** és a regiszterrel ([`final_ids.json`](../../headless_results/task_verify_test_harden_01/final_ids.json)).
- **A `core`** mindenhol a `versions/v2.0.12/source/core/__init__.py`. A first-party modulok csak az aktív gyökérből jöttek, valamint:
  - a tesztfájlból és a segédből;
  - a `test_profile_consistency`-nél a `fiveaxis_headless.py`-ból;
  - a két illesztési tesztnél a regiszterben felsorolt tesztmodulokból.
- **Profil:** minden gyerekben `env_at_import` és `env_at_start` is `None`. Ahol betöltődött, az alapértelmezett profil `config-v1.2`.
- **Folyamat:** a `-E -B` minden gyerekben érvényes volt, egyik gyerek sem írt a munkakönyvtárba.
- **A szülőben nincs `core`.** A numpy betöltődik, mert két tesztfájl (`test_layer_alignment`, `test_planar_layer_height`) modulszinten importálja; ez korábbi állapot, nem termékkód.
- **A 22:44-es forrásváltozás után ezek a wrapperek most futottak először, és nem találtak forráshibát.** Állítást nem módosítottam.

### 4.3 A két F1 felfedezési sorrend ([`g3/order/order.json`](../../headless_results/task_verify_test_harden_01/g3/order/order.json))

| Sorrend | Betöltve | Betöltési hiba | `core` a szülőben | Történeti teszt kötése | F1 modulok `core`-kötése | F1 wrapperek / gyerekek |
|---|---:|---:|---|---|---|---|
| HIST_FIRST (`beam_plate_study`, majd F1) | 12 | 0 | v2.0.11 | v2.0.11 | nincs | 2/2 OK; 16 + 3 |
| ACTIVE_FIRST (F1, majd `beam_plate_study`) | 12 | 0 | v2.0.11 | v2.0.11 | nincs | 2/2 OK; 16 + 3 |

Ez a két futás **szándékosan külön** történt, ezért az F1 gyerekei rendezésenként még egyszer lefutottak (2 × 19 teszt).

### 4.4 Felfedezés-only minden csomagra és a harness a futtatón át ([`runner/`](../../headless_results/task_verify_test_harden_01/runner/))

**`--discover-only`:**

| Csomag | Felfedezve | Állapot | Címke | `core` betöltéskor |
|---|---:|---|---|---|
| pipeline | 182 | DISCOVERED (= regiszter) | MIXED_ACTIVE_AND_HISTORICAL | v2.0.11 |
| machine | 325 | DISCOVERED | ACTIVE | gyökér `core` átirányító → v2.0.12 modulok |
| learning | 133 | DISCOVERED | ACTIVE_WITH_HISTORICAL_PARTS | gyökér `core` átirányító → v2.0.12 modulok |
| render | 6 | DISCOVERED | ACTIVE | v2.0.12 |
| gui | 86 | DISCOVERED | ACTIVE | v2.0.12 |
| harness | 99 | DISCOVERED | TEST_INFRASTRUCTURE | – |

Ez nem teszteredmény.

**`--suite harness`:** **COMPLETED**, 99 felső szintű teszt, 0 wrapper, 0 kihagyás, kilépés 0. A 99 teszt: ellenőrző 42, protokoll 42, futtató 15.

**Darabszámok, külön kezelve:**

| | Darab |
|---|---:|
| Pipeline: felső szintű | 182 (25 wrapper + 157 sima) |
| Pipeline: gyerekteszt | 359 |
| Pipeline: egyedi (felső szintű − wrapper + gyerek) | 516 |
| Mind a 6 csomag felső szintje | 831 (a 732-es baseline + a 99 harness) |
| Mind a 6 csomag egyedi tesztje | 1165 |

**Ebben a feladatban ténylegesen futott:**
- a 359 gyerekteszt és a 25 wrapper egyszer;
- az F1 2 × 19 tesztje (szándékos sorrendpróba);
- a 99 harness-teszt.

A többi (a pipeline 157 sima tesztje, valamint a machine, learning, render és GUI csomag) **NOT_RUN**.

### 4.5 Megőrzés, mellékhatások, pontos diff ([`compare_pre_final.json`](../../headless_results/task_verify_test_harden_01/compare_pre_final.json), [`source_manifest.json`](../../headless_results/task_verify_test_harden_01/source_manifest.json))

**A pre → final összevetés szerint pontosan 32 útvonal változott.** A saját mappa és a riport nincs benne.

- **Módosítva (26):**
  - a 25 wrapper a `tests/` alatt (17 korábban tiszta követett fájl és 8 korábban már változott vagy követetlen);
  - a `scripts/run_tests.py`.
- **Új (6):**
  - `tests/child_protocol.py`;
  - `tests/harness/test_checkpoint_stage_verifier.py`, `test_child_protocol.py`, `test_run_tests_runner.py`;
  - `scripts/verify_checkpoint_stage.py`, `scripts/test_id_registry.json`.

**Változatlan maradt:**
- termékforrás, profil, konfiguráció és algoritmus;
- a 22:44-es 12 fájl;
- a GUI-viselkedés;
- a történeti tesztek, a korábbi riportok és a lezárt bizonyítékok: `checkpoint_04/` (a régi segéddel együtt), `checkpoint_04_fix_r2/` és a többi;
- a `DEVELOPMENT.md`.

**Git és formai ellenőrzés:**
- A HEAD változatlan, az index üres (0 staged).
- A `git diff --check` tiszta.
- Új 100 karakternél hosszabb sor nincs; a 11 meglévő hosszú sor korábbi.

**Megtartva az archív és történeti anyag:** a 106 v2.0.11 fájl, a gyökér `core` átirányító, a v2.0.10 kompatibilitási fájlok és a 124 archívumjelölt. Nem volt mozgatás, tömörítés, törlés, GC vagy történetátírás.

**Adatbázis:** a stat azonos (1.5).

**`sequence_id`:** a tesztjei és a VIS-01/03 állítások nem változtak.
- Javaslat a TEST-MIGRATE-01-hez: az aktív elvárás a MATH-03/04 tartalmi azonosságát kövesse, vagyis legyen címkefüggetlen és reprezentációérzékeny.
- A régi VIS-állítás történeti kontextusban maradjon.

## 5. NOT_RUN és nyitott kockázatok

**NOT_RUN:**
- a teljes regresszió (a pipeline 157 sima tesztje; a machine 325, a learning 133, a render 6 és a GUI 86 tesztje);
- a 11 változott forrásfájl célzott validálása, a GUI-val együtt;
- a TEST-MIGRATE-01 (VIS-01/03, KIN-02, FIX-01);
- az ellenőrző futtatása a valódi repón, mert a stage tilos volt.

**Nyitott kockázatok:**
1. **A regiszter `harness` bejegyzése** `reviewed: PENDING`, a te áttekintésedre vár.
2. **A `DEVELOPMENT.md` futtató-leírása elavult** (új opciók, a regiszter, a `harness` csomag). Korábbi dokumentum, nem módosítottam.
3. **Az `ACTIVE` csomagok ellenőrzése új szigorítás.** Csak a felfedezéskori gyökereket mértem. Ha a machine vagy a GUI végrehajtás közben történeti kódot tölt, az integrált regresszió FAILED lesz; ez címkézési kérdés, nem hamis siker.
4. **Időtúllépésnél a segéd csak a gyereket állítja le**, az unokafolyamatokat nem (`test_model_identity`, `test_slice_cache_identity`; ezeknek saját 30/60 s korlátjuk van).
5. **A GUI `MainWindow`** a `FIVEAXIS_LEARNING_DB` nélkül az alapértelmezett tanulási adatbázis útvonalát kapja. A GUI-tesztek ebben a feladatban nem futottak; a következő regresszió előtt ezt célszerű megnézni.
6. **A segéd feltételezi, hogy a `tests/` könyvtár a `sys.path`-on van.** Felfedezésben és szkriptfuttatáskor ez teljesül; más betöltési módnál (például csomagként importálva) nem garantált.
7. **A tesztelés csak Python 3.9.6-tal, Intel macOS-en és git 2.37.1-gyel** történt.
8. **Az adatbázis tartalmi épsége nem bizonyított**, csak a stat (a ctime-mal együtt) egyezik.

## 6. Döntések és következő lépések (egyik sincs elkezdve)

1. **A te döntéseid:**
   - a regiszter `harness` bejegyzésének áttekintése;
   - a 22:44–22:49-es változások jóváhagyása (továbbra is függőben);
   - a VIS-03 `sequence_id` elvárása;
   - az M18–M20 kötések: történetiként maradnak.
2. **TEST-MIGRATE-01:** a VIS-01/03, a KIN-02 és a FIX-01 aktív része erre a protokollra kerül, a történeti rész külön csoportba, explicit `historical` forrásszabállyal.
3. **Célzott validálás a 11 fájlra a GUI-val**, majd egy integrált teljes regresszió a megkeményített futtatóval: `.venv-dev/bin/python scripts/run_tests.py --out <mappa>`.
4. **CHECKPOINT-04 lezárás:**
   - friss leltár és jelöltlista;
   - manifest és pecsét az új séma szerint, a pecsét digestje a jóváhagyott tervben a stage előtt;
   - `scripts/verify_checkpoint_stage.py`;
   - commit és tag a jóváhagyásod után.

## 7. Kimenetek

Mind a [`headless_results/task_verify_test_harden_01/`](../../headless_results/task_verify_test_harden_01/) alatt vannak; a [`manifest.txt`](../../headless_results/task_verify_test_harden_01/manifest.txt) a SHA-256-ot, a méretet és az útvonalat tartalmazza, önmagát nem.

- **G0:**
  - `g0_pin.json`, `g0_drift_22_44.json`, `state_pre.json`, `state_final.json`, `compare_pre_final.json`;
  - `wrapper_inventory.json/.csv`;
  - `baseline/` (független baseline-azonosítók és kötések);
  - `logs/g0_inventory_*.log`.
- **G1:** `g1/original_vs_new.json`, `g1/logs/`, `g1/schema_example/`.
- **G2:**
  - `pre_edit/` (a 25 wrapper és a `run_tests.py` hash-ellenőrzött másolata);
  - `diffs/`, `migration.json`, `harness_discovery_for_registry.json`.
- **G3:**
  - `g3/wrappers/` (szülőnapló, gyerekrekordok, naplók, ítéletek, összegzés);
  - `g3/order/`;
  - `runner/harness/` és `runner/discover_all/` (futási manifestek, csomagrekordok, naplók);
  - `final_ids.json`, `db_isolation.json`, `source_manifest.json`;
  - `logs/runner_*_console.log`.
- **Összegzés és szondák:** `summary.json`, `probes/` (az összes szonda).
