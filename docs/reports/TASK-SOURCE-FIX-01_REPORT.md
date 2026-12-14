# TASK-SOURCE-FIX-01 · Az aktív forrás helyessége a tesztrendszer-átállás előtt

**Állapot (2026-11-30):**

- G0–G3 kész, a G3 után megálltam.
- **A fő célpont (EVAL-CACHE-01) igazoltan hibás volt, és javítottam.**
  - A TASK-04 `PathPointEvaluator` gyorsítótár-kulcsa 1e-6 mm-re kerekített.
  - Emiatt egy elérhetetlen, illetve ütköző pont a gyorsítótárból **`SAFE`** verdiktet
    kapott. Ezt valós döntési határon reprodukáltam, a legacy és a config-v1.2 profilon is.
- **Forrásváltozás:** egyetlen fájl, a `versions/v2.0.12/source/core/machine/path_point_evaluator.py`.
- **Új teszt:** `tests/test_evaluator_cache_identity.py`. Meglévő teszt, burkoló, futtató, profil és config nem változott.
- **Célzott regresszió:** 14 futás, 219 teszt OK, 0 kihagyás, 0 hiba.
- **Teljes motor-regresszió:** `NOT_RUN`. A feladat szerint a TEST-STALE-01 és a TEST-HARDEN-01 után következik.
- **Verziózás:** nincs stage, commit vagy tag. A javítás nem `VERSIONED`.
- A fizikai állapot `NOT_QUALIFIED`, a vezérlő `NOT_ESTABLISHED`.

| Kapu | Eredmény |
|---|---|
| G0 · fagyasztás és audit | KÉSZ: 3 megerősített hiba, 8 korlát vagy gyanú (lásd táblázat); elavult futásidejű import nincs |
| G1 · reprodukció és javítás | KÉSZ: a 3 megerősített hiba javítva, egy fájlban |
| G2 · célzott bizonyítás | KÉSZ: az új teszt 13/13 OK (a régi forráson 10/13 hibás); a 14 érintett futás mind OK |
| G3 · lezárás | KÉSZ: manifestek, jelölt-útvonal delta, gráf-metaadat; a következő feladatok előkészítve |

Bizonyítékok: [headless_results/task_source_fix_01/](../../headless_results/task_source_fix_01/).

## G0 · Fagyasztás és audit

### Kiinduló állapot ([state_pre.txt](../../headless_results/task_source_fix_01/state_pre.txt))

- **Identitás:** `evolve-03`, HEAD `a964bdf…` = `math-01-16`; VERSION 2.0.12; nincs távoli tároló; a stage üres.
- **Forrásmanifest:** 231 sor ([manifest_pre.txt](../../headless_results/task_source_fix_01/manifest_pre.txt)), **bájtra azonos** a STABILIZE-01 `manifest_final`-jával.
- **Teljes leltár:** 4289 fájl. A STABILIZE-01 óta csak új fájlok jelentek meg (a STABILIZE-kimenetek és a `TASK-SOURCE-FIX-01_Codex.md`); módosult vagy törölt fájl nincs.
- **STABILIZE-01 bizonyíték:**
  - a riport hash-táblájának 11 tétele egyezik;
  - a `staging_manifest` 118 sora egyezik;
  - a kizárások 57/57 rendben;
  - az új utasításfájl kizárva marad (`11caa10a…`).
  - A STABILIZE-01 120 útvonalas javaslata a javítás után **történeti**, nem érvényes manifest.
    Nem írtam át.
- **Importok:**
  - 14 aktív modul friss `-E -B` folyamatban mind a `versions/v2.0.12/source`-ból töltődik;
  - a gyökérkönyvtárból indított importok (a `core/` kompatibilitási rétegen át) is az aktív fába mutatnak.
  - **Elavult futásidejű import nincs.** A v2.0.11-re mutató tesztek és szkriptek szándékos
    történeti eszközök (TEST-STALE-01); ebben a feladatban nem nyúltam hozzájuk.

### A gyorsítótár-kulcs nyomkövetése

**A régi kulcs** (javítás előtti fájl, `48c4cbce…`):

- a `_rounded()` (86. sor, `_KEY_DECIMALS = 6`) kerekítette:
  - a helyet és a `nozzle_z`-t 6 tizedesre;
  - az egységnormálist 9 tizedesre;
  - az előző motorokat és a fejpozíciót 6 tizedesre;
- az anyag `MaterialState.digest()`: 6 tizedesre kerekített, rendezett sorok;
- a `_digest()` 20 hexa karakterre (80 bitre) vágta a kulcsot.

**Fogyasztók:**

| Fogyasztó | Mit használ | Hatás |
|---|---|---|
| `PathPointEvaluator.evaluate` | `bridge.lookup(kulcs)`, **a kinematikai eredménytől függetlenül**; találatkor csak a `metadata` frissül | hamis verdikt, és egy másik kérés `local_xyz`/`motors` adata |
| `MeshpointLimitsBridge.save_jsonl` / `load_jsonl` | perzisztens JSONL, csak `rules_version` (`TASK-04/1`) fejléccel | a régi, kerekített kulcsú fájlok betöltődtek és újrahasznosultak |
| `learning/adapters.py` → `records.sample_hash` | `engine_key = cache_key`, `'e:' + kulcs[:40]`; a `lookup_verified` erre és a configra keres | a kerekített kulcs adatbázis-szintű összevonást vagy újrahasznosítást tett lehetővé (élő hívó nincs, csak teszt) |
| `learning/importers.import_bridge_jsonl` | `rules_version` | régi fájlok történeti rekordként importálhatók (lásd korlátok) |
| GUI `main_window`, `fiveaxis_headless.py`, `machine_profiles` | csak `machine_config_fingerprint` / `world_fingerprint` | nem érintett, a globális ujjlenyomatok változatlanok |

A `MeshpointLimitsBridge.record` a rácsra írást 1e-6 mm-es illesztéssel végzi. A `results_at`
toleranciás lekérdezés. Ezek explicit közelítő rács-diagnosztikák, és csak tesztek hívják őket
(korlát, lásd lent).

### Megállapítások besorolása

| # | Megállapítás | Besorolás | Teendő |
|---|---|---|---|
| D1 | Kerekített kulcs → más kérés verdiktje és pontadata; **hamis `SAFE`** döntési határon | **CONFIRMED** | javítva |
| D2 | Nem véges `previous_state`: az Inf fej `UNREACHABLE`, a NaN motor `UNKNOWN` `KINEMATIC_OK`-kal; mindkettő NaN/Inf értékből épült kulccsal a gyorsítótárba kerül; a NaN célpont is gyorsítótárazva | **CONFIRMED** (a dokumentált állapotszabály szerint az érvénytelen bemenet `UNKNOWN`) | javítva |
| D3 | A perzisztens JSONL-nek nincs kulcs-névtere: a régi kerekített kulcsú fájl betöltődik és találatot ad | **CONFIRMED** | javítva (`cache_key_version`) |
| L1 | A tanuló-adatbázis régi rekordjai a régi, 20 hexás `engine_key`-t hordozzák; a régi duplikátum-jelölés kerekített kulcson alapult | KNOWN_LIMITATION (történeti adat) | nem írtam át; az új 64 hexás kulcs sosem egyezik velük |
| L2 | A meshpointLIMITS rácsrekord 1e-6 mm-en belül a csomópontra kerül | KNOWN_LIMITATION (közelítő rács, csak teszt fogyasztó) | dokumentálva |
| L3 | `results_at(tolerance=1e-6)` | KNOWN_LIMITATION (diagnosztika, nincs fogyasztó) | dokumentálva |
| L4 | config-v1.2: a fej Z-eltolása (`nozzle_z` ≠ 0, ~1e-9 mm felett) `COLLISION` / `connection_zone_violation` (`heater_block/corexy_beam`), nem `UNREACHABLE` | SUSPECTED besorolási kérdés (modell-szemantika) | nem változtattam; a híd Z-ben rögzített |
| L5 | A `SAFE` modellszintű: csak deklarált hiányzó komponensekkel jön létre; deklaráció nélkül mindkét profilon `UNKNOWN`. A tanuló-adatbázis lefokozza (`SAFE` → `UNKNOWN`, ha nem `PHYSICALLY_VALIDATED`). `PHYSICAL_SAFE` nem érhető el: `validated = False`, a fej `APPROXIMATE`. | KNOWN_LIMITATION (terminológia) | nincs nem biztonságos előléptetés; nem neveztem át |
| L6 | A híd-gyorsítótár a különböző érvényes kérések számával nő (kiürítés nincs) | KNOWN_LIMITATION (korábbi) | mérve: ismétlés nem növeli, érvénytelen kérés nem kerül bele |
| L7 | A világ- és gép-ujjlenyomat 80 bites; a gép `points` mezője 9 tizedesre kerekít, de a `legacy_hash` a pontokat egzakt `repr`-rel fedi | KNOWN_LIMITATION | globális identitás, szándékosan változatlan |
| L8 | Elavult v2.0.11 tesztek; csak kilépési kódot néző burkolók | ismert (STABILIZE-01) | TEST-STALE-01, TEST-HARDEN-01 |

**Nem találtam hibát** (csak olvasás és a meglévő bizonyítékok alapján):

- M16B `private_copy`, sikertelen hozzáfűzés, nem véges fej: gyermek 8/8;
- M03/M04 identitás: a `slice_cache_key` már egzakt float64;
- M18–M20 határok, tanúsítvány-kötés, interpolációs szemantika: a STABILIZE-01 smoke-ja;
- elavult import, érvénytelen állapot elfogadása.

A tanúsítvány-algoritmusokhoz nem nyúltam.

## G1 · Reprodukció, majd javítás

### Reprodukció a javítás előtt

Forrás: [repro_before.json](../../headless_results/task_source_fix_01/repro_before.json) és
[repro_before.log](../../headless_results/task_source_fix_01/logs/repro_before.log).

A független elvárás egy gyorsítótár nélküli kiértékelő ugyanazon a gépen és világon. A döntési
határt ezzel kerestem meg felezéssel, szomszédos float64 értékekig.

| Eset | legacy | config-v1.2 |
|---|---|---|
| R1: `x` és `x + 4e-7` | találat; a `local_xyz` és a `motors` a másik kérésé | ugyanaz |
| R2: szomszédos float (`nextafter`) | találat | találat |
| R3: aktuátorhatár (helyi z) | `300.0000000000021` `SAFE` / `300.00000000000216` `UNREACHABLE`; a `SAFE` után a második pont gyorsítótárból **`SAFE`** → **hamis `SAFE`** | `280.00000000000216` / `280.0000000000022`: **hamis `SAFE`** |
| R4: anyag a fűtőblokk alatt (helyi x) | `7.250000000000015` `COLLISION` / `…016` `SAFE`; fordított sorrendben a `COLLISION`-pont **`SAFE`**-et kap → **hamis `SAFE`** | a z = 8 mm-es szál nem éri el a fejet, ezért nincs határ (nem gyártottam ellenpéldát) |
| Fej-Z eltolás (az új teszt felezése a régi forráson) | – | `nozzle_z` `1.0000000827403708e-09` `SAFE` / `…371e-09` `COLLISION`: **hamis `SAFE`** |
| R5: anyag +3e-7, `nozzle_z` 3e-7, előző fej +3e-7 | mind találat | mind találat; a `nozzle_z = 3e-7` valójában `COLLISION`, a gyorsítótárból mégis `SAFE` jött |
| R6: NaN célpont / NaN előző motor / Inf előző fej | `INVALID_INPUT` kulccsal és gyorsítótárazva / `UNKNOWN` + `KINEMATIC_OK` / **`UNREACHABLE`** | ugyanaz |
| R7: kulcsverzió nélküli JSONL | betöltve (1) | betöltve (1) |

**A kiváltó ok** (a régi fájl sorai):

- `cache_key` 596–624: `'location': _rounded(request.local_xyz)` és a többi kerekített mező;
- `evaluate` 637–641: a keresés a kinematikai elutasítás után is lefut, és találatkor csak a `metadata` cserélődik.

### Javítás

Csak a `path_point_evaluator.py` változott: a javítás előtti (M16B) változathoz képest 95 sor
be, 11 ki. A HEAD-hez képest 98/12, mert az az M16B 3/1 sorát is tartalmazza. Sorszámok az új fájlban:

| Hely | Változás |
|---|---|
| 83–110. sor | `CACHE_KEY_VERSION = 'EVAL_CACHE_KEY_EXACT_F64_V2'`, `_f64()` (`float.hex`, a −0,0 megkülönböztetve), `_finite()`. A régi `_rounded` megmaradt, de az identitás már nem használja. |
| 229–246. sor | Új `MaterialState.exact_digest()`: az ellenőrzésnek átadott szálak egzakt float64 bájtjai, darabszám-előtaggal, sorrendtartóan. A régi `digest()` megmaradt. |
| 527–545. sor | A `save_jsonl` fejlécében `cache_key_version`. A `load_jsonl` nem tölt be fájlt eltérő vagy hiányzó kulcsverzióval (a régi névtér el van utasítva). |
| 556–575. sor | `_request_is_finite()`, `_cached_matches()`. Ez utóbbi védelmi ellenőrzés: azonos kulcs, azonos pont-bitek, azonos pose/motion mód; különben nincs találat. |
| 653–690. sor | `cache_key()`: kulcsverzió, szabályok, egzakt hely, egységnormális pontosan úgy számolva, ahogy a kiértékelés teszi (`n/‖n‖`), `nozzle_z`, előző állapot, egzakt anyag, világ, lefedettség, kötelező komponensek, gép. Kanonikus JSON (`sort_keys`, `allow_nan=False`), teljes SHA-256 (64 hexa). Nem véges kérésre `ValueError`. |
| 700–718. sor | `evaluate()`: érvénytelen bemenetnél nincs kulcs, és nincs gyorsítótár-olvasás vagy -írás. A `config_fingerprint` kitöltve, a `computed` nő. Találat csak `_cached_matches` mellett. |
| 759–770. sor | `_solve_kinematics`: a nem véges vagy hibás alakú `previous_state` `INVALID_INPUT` (`UNKNOWN`). |

### Megváltozott szerződés és kompatibilitás

- **Kulcs:** 64 hexás SHA-256 a `EVAL_CACHE_KEY_EXACT_F64_V2` névtérben. A régi (20 hexás,
  kerekített) kulcsot a kód nem állítja elő, és nem is egyezhet vele, mert eltérő a hossza és
  a hasznos tartalma.
- **Dokumentált ekvivalenciák:**
  - azonos float64 értékek, típustól függetlenül (pl. `int` 20 = 20,0), mert a kiértékelés ugyanígy konvertál;
  - normálisok, amelyek `n/‖n‖` alakja bitre azonos, mert a kiértékelés csak ezen át függ a
    normálistól. A nyers normális metaadatként találatkor a kérésé.
  - Minden más eltérés, köztük a ±0, a sorrend, a fordított szál és bármely ulp, más kulcsot ad.
- **Változatlan szerződések:**
  - az azonos kérés továbbra is találat;
  - a kocka/gömb/STL kérések kulcsegyezését előíró meglévő teszt (`test_cube_sphere_and_stl_requests_solve_identically`) változatlanul zöld, mert a tényleges bemenetek bitre azonosak.
- **Érvénytelen kérés:** `UNKNOWN` / `INVALID_INPUT`, `cache_key = ''`.
  - Ennek következménye: a tanuló-adatbázisban az ilyen rekord `sample_hash`-e a helyi
    (`'l:'`) úton képződik, nem `'e:'`-n.
  - A `cache_key()` közvetlen hívása `ValueError`-t ad.
- **Perzisztencia:**
  - az új JSONL-fejléc: `{'rules_version': 'TASK-04/1', 'cache_key_version': …}`;
  - a régi fájl betöltése 0;
  - a `RULES_VERSION` szándékosan változatlan, mert a verdiktszabályok nem változtak. Így
    nincs globális identitásváltozás a tanuló-adatbázisban (`ENGINE_ORIGIN`, rekord-`rules_version`).
- **Változatlan identitások:**
  - `world_fingerprint`, `machine_config_fingerprint`, profil, config, geometria,
    extrudálás, ütközési korlátok és hézagpolitika;
  - a rögzített értékek tesztben ellenőrizve: v1.2 `66edf433…` / `c69fab72…`, legacy `6d8f4e74…`.

## G2 · Célzott bizonyítás

### Új hibaregressziós teszt (`tests/test_evaluator_cache_identity.py`)

- **Burkoló:** az M18–M20 mintáját követi (darabszám-ellenőrzött), és a gyermek-kihagyást is tiltja.
- **Gyermekosztályok (13 teszt):**

  | Osztály | Lefedett kötelező eset |
  |---|---|
  | `ExactIdentityTest` | egzakt ismétlés = találat; a régi rekeszen belüli és a szomszédos float nem találat; a gyorsítótárazott eredmény = friss; ±0; az ekvivalenciák |
  | `DecisionBoundaryTest` | aktuátorhatár mindkét profilon; fej-Z határ v1.2-n; anyag-ütközési határ legacy-n; mindkét sorrend = gyorsítótár nélküli verdikt |
  | `ContextInvalidationTest` | anyag / ±3e-7, fordított szál, `nozzle_z`, előző állapot, profil, kötelező komponensek, deklaráció → nem találat; kikapcsolt gyorsítótár = ugyanaz |
  | `NonFiniteTest` | 7 nem véges vagy hibás kérés × 2 profil: `INVALID_INPUT`, nincs kulcs, nincs bejegyzés, 0 találat, `cache_key()` → `ValueError` |
  | `PersistenceAndResourceTest` | oda-vissza mentés találattal; régi névtér → 0; szerkesztett tárbejegyzést nem szolgál ki; méret = különböző érvényes kérések; ujjlenyomatok változatlanok |

- **A régi forráson** (rekonstrukció: HEAD + M16B, hash `48c4cbce…`, egyezik a STABILIZE-01
  rögzített értékével) **10/13 hibát ad**. Mind a várt okból: találat a régi rekeszben, 20 ≠ 64,
  hamis határ-verdikt, NaN-kulcs, 13 ≠ 12 bejegyzés, hiányzó `cache_key_version`.
  Napló: [new_test_on_old_source.log](../../headless_results/task_source_fix_01/logs/new_test_on_old_source.log).
- **Utánra:** [repro_after.json](../../headless_results/task_source_fix_01/repro_after.json).
  - minden álnév nem találat;
  - minden határ-verdikt egyezik a gyorsítótár nélkülivel;
  - a nem véges kérésnek nincs kulcsa;
  - a régi névtér 0.

### Közvetlenül érintett meglévő tesztek (egyszer, a tényleges hívók alapján)

**A kiválasztás:**

- A változott viselkedést (kulcs, keresés, érvénytelen bemenet, JSONL) csak a
  `PathPointEvaluator`-t ténylegesen létrehozó vagy perzisztáló kód éri el:
  - aktív forrás: a `learning/adapters.py` és az `importers.py`;
  - tesztek: az alábbiak.
- A GUI, a `boundary_search`, a `machine_profiles` és a `fiveaxis_headless.py` csak a
  változatlan ujjlenyomatokat használja.
- Az M20 nem hívja a kiértékelőt, ezért az M20 stale/tanúsítvány/előd tesztjei nem érintettek, és nem futottak.

**Az eredmények** ([targeted_summary.json](../../headless_results/task_source_fix_01/targeted_summary.json)).
Minden futásban ténylegesen az aktív `v2.0.12/.../path_point_evaluator.py` töltődött be; v2.0.11-modul egyikben sem.

| Futás (egyenértékű parancs) | Teszt | Eredmény | Idő |
|---|---:|---|---:|
| machine `test_path_point_evaluator.py` (TASK-04) | 25 | OK | 30,5 s |
| machine `test_machine_config.py` | 7 | OK | 2,0 s |
| machine `test_collision_clearance.py` | 12 | OK | 2,7 s |
| machine `test_machine_geometry.py` | 26 | OK | 3,9 s |
| machine `test_machine_profiles.py` | 25 | OK | 3,0 s |
| machine `test_kinematics.py` (a grep szerint hívó, valójában nem tölti be a kiértékelőt) | 35 | OK | 16,5 s |
| learning `test_learning_db.py` (JSONL, `engine_key`, `lookup_verified`) | 25 | OK | 4,9 s |
| learning `test_fix01.py` | 11 | OK | 12,3 s |
| learning `test_task0201_safety.py` | 4 | OK | 1,8 s |
| learning `test_fast_cube.py` | 20 | OK | 13,2 s |
| gyermek `tests/test_evaluator_hygiene.py` (M16B) | 8 | OK | 3,2 s |
| gyermek `tests/test_material_candidate_index.py` (M16) | 7 | OK | 5,4 s |
| gyermek `tests/test_evaluator_cache_identity.py` (új) | 13 | OK | 6,0 s |
| burkoló `tests/test_evaluator_cache_identity.py` (új; a darabszám- és kihagyás-ellenőrzés miatt) | 1 | OK | 6,7 s |
| **összesen** | **219** | **14/14 kilépés 0, 0 kihagyás** | 112 s |

- **Parancsok:**
  - `discover` futások: `.venv-dev/bin/python -E -m unittest discover -s <könyvtár> -p <fájl> -v` (cwd: a repó gyökere);
  - gyermekek: `.venv-dev/bin/python -E -B tests/<fájl> -v` (cwd: az aktív forrás);
  - mindkettő egy importrögzítő indítón át futott ([run_targeted.py](../../headless_results/task_source_fix_01/probes/run_targeted.py)).
- **Kettőzés:** az M16/M16B gyermekeit közvetlenül futtattam a burkolójuk helyett, mert a
  burkolójuk csak kilépési kódot néz. Az új fájlt mindkét szinten futtattam, mert a burkoló
  saját ellenőrzése is új kód.
- **Környezet:** Python 3.9.6, macOS 12.7.6 x86_64, a terhelés 3,8 → 3,6;
  `path_point_evaluator.py` `fc9f1787…`.
- **Rögzített első kísérlet:** az első futás saját indítóhibán állt meg. A `python indító.py` a
  saját könyvtárát tette a `sys.path[0]`-ra, ezért 6 futás nem találta a `core` csomagot.
  Megőrizve: `logs/targeted_attempt1_harness_error/`, `targeted_summary_attempt1_harness_error.json`.
  Javítva: a `sys.path[0]` az emulált parancséval azonos. Utána egyszer futott újra, a
  forrás ugyanaz volt. Zöldre hajtó ismétlés nem volt.

### Nem futott (`NOT_RUN`, nem PASS)

- **Teljes motor-regresszió:** a TEST-STALE-01 és a TEST-HARDEN-01 után következik.
- **GUI/render csomag:** a `test_machine_profile_gui.py` importálja a kiértékelőt; a GUI csak
  ujjlenyomatot használ. Későbbi szűkített ellenőrzésre jelölve.
- **Profil/headless tesztek** (`tests/test_headless_profiles.py`, `tests/test_profile_regressions.py`):
  csak ujjlenyomatot használnak, és ezek változatlansága tesztelve van.
- **Nem érintettek:** az M20 és a többi MATH-gyermek.

## G3 · Lezárás

### Manifestek és engedélyezett eltérések

- **Forrásmanifest** (pre `ee2c07e8…` → final `f6c484d3…`, 231 → 232 sor):
  - módosult: `path_point_evaluator.py`;
  - új: `tests/test_evaluator_cache_identity.py`;
  - más nincs; a configok változatlanok (`2247aacd…`).
- **Teljes leltár** (4289 → 4290):
  - a fenti kettő, valamint a `check.md` és a `check1.md` (gráf-metaadat);
  - minden más, köztük a teljes STABILIZE-01 és minden történeti bizonyíték, bájtra azonos.
- **Jelölt-útvonal delta ([candidate_delta.txt](../../headless_results/task_source_fix_01/candidate_delta.txt)):**
  - a STABILIZE-01 javaslatához képest 3 módosult (`path_point_evaluator.py`, `check.md`, `check1.md`) és 78 új útvonal (új teszt, riport, bizonyíték);
  - kizárások 58 = 57 + `TASK-SOURCE-FIX-01_Codex.md`;
  - besorolatlan nem követett fájl 0;
  - stage üres, `git diff --check` kilépés 0.
- **Gráf:** a `check.md` munkapontja és naplósora, valamint a `check1.md` naplósora frissült. Állapot nem változott; a PARTIAL/PLANNED/NOT_QUALIFIED jelölések megmaradtak.

### Maradó kockázatok

- **Forrás helyessége (ez a feladat):** a kiértékelő gyorsítótára mostantól csak bitre azonos
  tényleges bemenetre ad találatot. A verdiktszabályok (`TASK-04/1`) és a modell-szemantika
  változatlanok (L4, L5).
- **Tesztlefedettség (külön kérdés):** a teljes regresszió még nem futott a javított forráson;
  a 28 elavult teszt és a 19 csak kilépési kódot néző burkoló változatlan.
- **Potenciális kockázatok, nem igazolt hibák:**
  - L1: a történeti tanuló-adatbázis rekordjai régi kulcsúak;
  - L2/L3: közelítő rács és lekérdezés;
  - L6: a gyorsítótár mérete nincs korlátozva.

### Következő feladatok (nincs elindítva)

1. **TEST-STALE-01:**
   - auditálni a `tests/test_reference_layer_sequence.py` 19 és a
     `tests/test_reference_plane_slicing.py` 9 tesztjét, valamint a
     `tests/test_headless_profiles.py` v2.0.11-es GUI-ujjlenyomat-orákulumát;
   - a történetieket kifejezetten történetiként megőrizni;
   - egyenértékű aktív forrású teszteket hozzáadni vagy átirányítani.
2. **TEST-HARDEN-01:**
   - a 19 csak kilépési kódot néző burkoló darabszám-ellenőrzése;
   - mind a 22 (+ az új) burkoló kihagyás-láthatósága;
   - a futtató darabszám- és kihagyás-szemantikája.
3. **Teljes motor-regresszió** egyszer, a javított forráson.
4. **TASK-CHECKPOINT-04** új manifestekkel. A STABILIZE-01 javaslata történeti.

## Hash-ek (SHA-256)

A riport saját hash-e nincs itt (önhivatkozás). Az `inventory_final.txt` és a `candidate_delta.txt` nem hasheli ezt a riportot.

| Fájl (`headless_results/task_source_fix_01/`, ha nincs más jelölve) | SHA-256 |
|---|---|
| `versions/v2.0.12/source/core/machine/path_point_evaluator.py` (új) | `fc9f1787b8bab36152e47899ae7d8d50d89aceec03eaced40d71c2a57c3998c4` |
| ugyanez a javítás előtt (M16B, STABILIZE-01 pin) | `48c4cbcea3fd212ecaefcf8879fdd80540dd9bc53682d5c7066566b67f3f5455` |
| `tests/test_evaluator_cache_identity.py` | `0e21eeae112530ae5b342283ee051e4efefab2c77afebaf201928228530347e9` |
| `state_pre.txt` | `99402ae5364aa283eb2f16b9159819ed70df73e0e75369b50af86fd3e33796a1` |
| `manifest_pre.txt` | `ee2c07e84dd5439dc60beef5823ab4250ceb1340edfbf9912f5ac97dde71e1b5` |
| `manifest_final.txt` | `f6c484d32968fe63f7850d48b510d4be13ebb69647b13f8eea5807790e97706d` |
| `inventory_pre.txt` | `4da3f72711bfa3ca28ad6381d4b9d47fa1cde5aa026fe291b21be3a75379249a` |
| `inventory_final.txt` | `7d8a470e2c05ebd9e20b1ace41f905c8d12866d57c3b55be13e14956bf347bb3` |
| `candidate_delta.txt` | `7b31df57b7eb5b0fa9bb5b1163f8895333a9be699daacf5e98847aefa4ae4b1a` |
| `repro_before.json` | `d6b8cec3b7570d441bb434b72322d144745e771cfc3471131fe8685b7e8027fe` |
| `repro_after.json` | `11f602f95fc5cdddb37a2edf9818122d3f867aa027c54f5c90a955fb500de0ec` |
| `targeted_summary.json` | `de658f71af27fbe74f0ea270436ee1174a3e61b7af34b943cdc4053444d60dec` |
| `targeted_summary_attempt1_harness_error.json` | `81e278e70f92634c1479f97e70a2630eac58be6e494007c2e2792067ab4b04a0` |
| `logs/repro_before.log` | `137289467d90f52dac1c314eec0272a96f71f017cf4b9a45a6da4c08a8deb1ef` |
| `logs/repro_after.log` | `7a207e39086fe64bc55cb302af009a5a0bc2d76086a3842922898b0ff5c3ce55` |
| `logs/new_test_on_old_source.log` | `eefc0c01f13063285e8afb3c90ac98b0105abecb5988875f523985aa94cfca27` |
| `logs/targeted_run.log` | `8601baf22186704cf11c8b6b8f0c5f160530576386140e16e76c623956344bc5` |
| `docs/reports/logics/check.md` | `195129c34a7df38c0989625161e76c86602a91fad6880bdc23844ecb251397ce` |
| `docs/reports/logics/check1.md` | `9224a9e5e1cdceebb16bc32a2a43ed7a8131561a312c1ee247ca5fa46bd7e8d8` |
