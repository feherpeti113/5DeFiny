# TASK-CHECKPOINT-03 · M09–M16 + M11B pillanatkép-audit (G0–G2)

> **G0 PASS, G1 PASS.** A G2-t a felhasználó 2026-11-29-én jóváhagyta: staging a 85
> explicit útvonallal, commit az `evolve-03`-on, annotált `math-01-16` tag. A végső
> commit SHA és a tag-objektum ezen a riporton kívül kerül rögzítésre (lásd a végén).
>
> - Nem módosult: forrás, teszt, profil, archívum, régi riport, bizonyíték.
> - A G0–G1 alatt nem futott `git add`; reset és stash egyáltalán nem.
> - **Ebben az auditban egyetlen tesztet sem futtattam.** A motor-oldali bizonyíték az M16
>   egyszeri nagy regressziója, hash-kötéssel újrahasznosítva.
> - A fizikai állapot `NOT_QUALIFIED` maradt.
>
> **Az állapotok nem emelkedtek:**
>
> | Feladat | Állapot |
> |---|---|
> | M07 | planáris rész `VERIFIED`; EVOLVE/VIS `PARTIAL` |
> | M08 | helyesség `VERIFIED`; teljesítmény `PARTIAL` |
> | M09 | `VERIFIED` (motor) |
> | M10 | opt-in inset; a geometriai korlátok nyitottak |
> | M11 / M11B | szűkített `VERIFIED`; alapértelmezés a geometria-megőrző |
> | M12–M15 | önálló kernel `VERIFIED`; élő bekötés `PLANNED` |
> | M16 | `VERIFIED`, élő, a tesztelt tartományon belül |
>
> A gui/render `NOT_RUN`. A mintavételezett `check_motion` nem folytonos tanúsítvány.

## G0 · Pillanatkép-audit — PASS

### Alap (friss lekérdezés)

Forrás: [g0_state.txt](../../headless_results/task_checkpoint_03/g0_state.txt).

- **Verzió, ág, HEAD:**
  - `VERSION` `2.0.12`, ág `evolve-03`.
  - `HEAD` = `math-01-08^{commit}` = `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e`.
  - Stage-elt útvonal: 0.
- **Aktív importok:** mind a 8 forrásmodul a `versions/v2.0.12/source/core/…` alól töltődik.
  - A gyökér `core/` kompatibilitási csomag az aktív könyvtárat teszi előre.
  - A gyökér `core/` a BASE-hez képest változatlan.
- **Profil és kernel:**
  - Aktív profil: `legacy` (`FIVEAXIS_MACHINE_PROFILE` nincs beállítva).
  - Anyagindex-kernel: `MATERIAL_CANDIDATE_INDEX_V1`, a referencia (`SPATIAL_HASH_V0`)
    választható.
- **Környezet:**
  - x86_64, macOS 12.7.6, CPython 3.9.6 (`.venv-dev`), NumPy 1.26.4.
  - A `.venv-dev`-ben egy fájl sem újabb az M16 `manifest_pre.txt`-nél.

### A változások besorolása

| Osztály | Darab | Állapot | Megjegyzés |
|---|---:|---|---|
| Forrás | 2 | M | `core/slicer.py` (M09–M11B), `core/machine/collision.py` (M16) |
| Forrás | 6 | új | `point_grid`, `perimeter_offset`, `adaptive_integration`, `path_subdivision`, `kinematic_jacobian`, `orientation_interpolation` |
| Teszt | 9 | új | M09–M16 és M11B; a követett tesztek a BASE-zel azonosak |
| Szkript | 8 | M (a váz helyett) | `task_math_09` … `task_math_16` |
| Szkript | 1 | új | `task_math_11b.py` |
| Riport | 8 | M (a sablon helyett) | `TASK-MATH-09` … `16` |
| Riport | 1 | új | `TASK-MATH-11B_REPORT.md` |
| Gráf | 2 | M | `check.md`, `check1.md` |
| Bizonyíték | 42 | új | 9 könyvtár (`task_math_09` … `16`, `11b`) |
| Checkpoint | 6 | új | ez a riport és 5 fájl a `headless_results/task_checkpoint_03/` alatt |

A fenti 79 tartalomfájl együtt 1,28 MB. Útvonalra pontosan megegyezik az M16 riport
checkpoint-listájával.
Ott a bizonyítékok könyvtárként szerepeltek; itt fájlonként vannak felsorolva.

- **Többletfájl és hiányzó fájl:** egyik sincs.
- **Hivatkozások:** a riportokban hivatkozott minden bizonyítékfájl létezik.
- **Egy nem hivatkozott fájl:** a `task_math_16/regression_timing.txt`. Ez a regresszió
  kilépési kódjának és idejének forrása.
- **Követett változás a listán kívül:** nincs.

### Kizárások (érintetlenül, bájtra megőrizve)

A 52 fájl SHA-256-ja: [exclusions_manifest.txt](../../headless_results/task_checkpoint_03/exclusions_manifest.txt).

| Útvonal | Fájl | Indok |
|---|---:|---|
| `.vscode/settings.json` | 1 | szerkesztőbeállítás |
| `demo/` | 23 | ismeretlen eredet |
| `TASK-MATH-09/10/11/11B/13/14/15/16_Codex.md`, `TASK-MATH-12_Codex_after_M11B.md` | 9 | utasításfájl, csak külön jóváhagyással |
| `TASK-CHECKPOINT-03_Codex.md` | 1 | utasításfájl, csak külön jóváhagyással |
| `fiveaxis-p1-populacio1.json`, `fiveaxis-retegek1_30D.json` | 2 | felhasználói fájl |
| `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210746/` | 8 | ismeretlen GUI-export |
| `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210753/` | 8 | ismeretlen GUI-export |

- **Szemét:** az érintett útvonalakon csak `.DS_Store` van (git által ignorált); nem
  kerül be.
- **`.gitignore`:** a javasolt fájlok közül egyiket sem ignorálja.

### Védett területek

| Ellenőrzés | Eredmény | Bizonyíték |
|---|---|---|
| `config-v1.2` SHA-256 | `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668`, egyezik | friss |
| `versions/v2.0.12/config/` diff a BASE-hez | üres | friss |
| Z-datum | határ +7 mm; csukló-Z = 7,0 → vízszintes lemezfelső −12,999999999999996 mm; 20 → 3,6·10⁻¹⁵ mm. A lemezfelső 20 mm-rel a gömbcsukló-középpont felett van. | friss FK |
| Z-datum értelmezése | numerikusan konzisztens, **nem fizikai datum-validáció**; `world_frame` = `UNKNOWN_UNVERIFIED` | friss |
| Tanúsított források (`motion_bound`, `motion_5d_bound`, `motion_5d`, `motion_transition`) és `machine_geometry`, `boundary_search`, `kinematics`, `path_point_evaluator`, `deposition_geometry` | a hash egyezik az M16 `evidence.json` „pre” értékével | friss |
| `machine_profiles.py`, `ui/`, `scripts/run_tests.py`, `versions/v2.0.11`, gyökér `core/` | diff a BASE-hez: üres | friss |
| Követett `headless_results/` (archívum) | diff a BASE-hez: üres | friss |
| M16 `manifest_final.txt` (217 forrás, teszt, szkript, config) | 217/217 egyezik a mostani fával | friss |

### A riportok és manifestek összevetése

**Hash-ek a riportokban.** Mind a 26 forrás-, teszt- és szkriptfájl mostani SHA-256-ja
szerepel abban a riportban, amely utoljára módosította. A 42 bizonyítékfájlból 35
hash-e szerepel a saját riportjában. A maradék 7-re csak útvonallal hivatkoznak:

- `task_math_09/baseline_state.txt`, `task_math_10/baseline_state.txt`;
- az M16 `manifest_pre/post/final.txt`, `state_pre.txt`, `regression_timing.txt`.

Ezeket most a [staging_manifest.txt](../../headless_results/task_checkpoint_03/staging_manifest.txt)
rögzíti.

**Dokumentált utólagos változások:**

- **`tests/test_layer_alignment.py` (M11 teszt).** Az M11B a `capture` segédben explicit
  legacy policy-t kér (`alignment_policy=ALIGNMENT_LEGACY_VERTEX_SHIFT`), ha a forrás
  ismeri. Az állítások nem változtak, a teszt a legacy szerződést változatlanul
  ellenőrzi. A hash (`cbad6bf5dfec8bb7`) az M11B riportban szerepel.
- **M09 lezárás.** A szubnormális `r²` javítás és a `test_subnormal_squared_radius_falls_back`
  az M09 riportban; a G3-lezáró kiegészítés az M09 riport végén van (M16). A régi
  szöveget nem írtam át.

**Pontosítások az M16 riporthoz** (a riportot nem írtam át, döntés lent):

1. A riport GATE-1-je a GUI-t „azonos transzformáció, növekvő szegmenslista” mintájú
   hívóként írja le. Valójában a `main_window` két `check_pose`-hívása (`:1107`, `:1524`)
   **lerakott anyag nélkül** fut: az index üres, a lekérdezés üres, mint a referenciánál.
   A növekvő listás inkrementális utat a `path_point_evaluator` (`:764`, `:771`) és a
   tesztek használják.
2. „A referencia példányon vagy osztályon állítható.” Ez csak részben igaz. A
   `PathPointEvaluator` a világ privát másolatát `dataclasses.replace()`-szel készíti
   (`path_point_evaluator.py:760`). Ez az osztályattribútumot nem másolja át, a
   példányszintű választást tehát elveszti (friss próba: `SPATIAL_HASH_V0` →
   `MATERIAL_CANDIDATE_INDEX_V1`). Az osztályszintű választás működik, ezt használja az M16
   kiértékelő-tesztje is. Az eredmény a két kernelnél azonos, ezért ez nem helyességi
   hiba.

## G1 · Bizonyíték- és kiadás-készültségi audit — PASS

### Az M16 regressziós bizonyíték hash-ei

| Fájl | SHA-256 | Riportban |
|---|---|---|
| `regression.log` | `a6a1a50e95f81ffaac0db3d66452fb0b3726d80535c4bfad1af5434c0bfcebdf` | egyezik |
| `regression_summary.json` | `4e98ed7dcc1c5e4e46f7cb6cccc7ab53e6e50d2597d61560c99db800628ce6f0` | egyezik |
| `evidence.json` | `e32ac8695cd7049d8e216cfff126428ae68d15a1960144bf63ba05fb8f5e6784` | egyezik |
| `manifest_pre.txt` | `4607fa4d9f9aaa8f20b9b0ff828ed6c490ddf6e014c861ef894961559b30aa33` | nem volt benne |
| `manifest_post.txt` | `e64171253d5cbf907a034e6d9ebdf316663fabca1b8ee979f1abff37582aeb7f` | nem volt benne |
| `manifest_final.txt` | `afa410fa8437b3fecb219b5cb9a69f9e647314ad227d49382cc23433be1df90d` | nem volt benne |
| `regression_timing.txt` | `40f61e74936f10863ae2a11043bd9332907ad9c9e9cadd325b2741119e74e44a` | nem volt benne |

### A napló független újraszámolása

| Készlet | `Ran` | Eredmény | Saját számolás |
|---|---:|---|---|
| pipeline | 174 | `OK` | 168 `… ok` sor + 6 sor, ahol a teszt kimenete beékelődött (külön `ok` sor) = 174 |
| machine | 325 | `OK` | 310 + 2 beékelt + 13 docstringes sor = 325 |
| learning | 133 | `OK` | 131 + 2 docstringes sor = 133 |

- **Összesen** 632 felső szintű teszt.
- **Hibák:** 0 `FAIL`/`ERROR`, 0 `skipped`/`expected failure`, nincs `Traceback`.
- **Kilépés:** a futtató összesítője mindhárom készletre `COMPLETED`; a
  `regression_timing.txt` szerint `exit 0`. Idő: 14:50:45Z → 15:04:58Z, valós 852,36 s.
- **Begyűjtés:** a naplóban minden tesztfájl szerepel: pipeline 36/36 (`tests/test*.py`),
  machine 23/23, learning 9/9.
- **Beágyazott sorok:** a pipeline-ban 42 `|` előtagú sor a `test_path_bridge_01b` gyerek-
  interpreterének továbbított kimenete (`core.slicing.test_deposition_*`). Ezek nem
  számítanak a 174-be.

**MATH-burkolók:** a 17 burkoló (M01–M16, M11B) mind `ok`.

- Mögöttük **260 tesztmetódus**. Ez **statikus AST-leltár**: ebben az auditban
  újraszámolva, egyezik az M16 számával.
- A gyerekek kimenete nem kerül a naplóba, ezért futási szám csak az M16 közvetlen
  futásából van: 7/7.
- A 260 **nem adódik hozzá** a 632-höz.

### A futtató és a burkolók

**Futtató** (`scripts/run_tests.py`, a BASE-hez képest változatlan):

- készletenként `python -E -m unittest discover … -v` fut;
- nem nulla kilépés esetén `FAILED`, a futtató kilépési kódja 1;
- hiányzó tesztfájlnál `FAILED`, hiányzó függőségnél `BLOCKED` (2).

**Burkolók** (mind a 17 fájlban):

- `subprocess.run([sys.executable, '-E', '-B', __file__, '-v'], cwd=SOURCE, timeout=…)`,
  majd `assertEqual(returncode, 0, stdout + stderr)`;
- a gyerek `unittest.main()`-je hiba esetén nem nullával lép ki, így a hiba a burkolóig
  terjed.

**Kockázat és ellenőrzése:**

- Python 3.9-ben 0 teszt esetén a `unittest.main()` 0-val lép ki.
- Ezért ellenőriztem: mind a 17 `load_tests` minden tesztosztályt betölt a
  gyerekfolyamatban (AST, hiányzó osztály nincs).
- Skip vagy `expectedFailure` nincs.
- A segédosztályok (`Assertions`, `Oracle`, `Profiles`) nem tartalmaznak tesztet.

### A manifestek egyeztetése és az újrahasznosítás feltételei

Részletek: [evidence_reuse_matrix.md](../../headless_results/task_checkpoint_03/evidence_reuse_matrix.md).

**Idővonal (UTC):**

| Időpont | Esemény | Hash |
|---|---|---|
| 14:26:57 | `manifest_pre` | – |
| 14:27:53 | `collision.py` utolsó módosítása | `dcb5c3df…` |
| 14:46:50 | teszt utolsó módosítása | `8a08a72d…` |
| 14:50:21 | `evidence.json` | – |
| 14:50:33 | `manifest_post` | – |
| 14:50:39 | közvetlen futás, 7/7 | – |
| 14:50:45 | regresszió indul | – |
| 15:05:37 | `manifest_final` | – |

**`manifest_post` → `manifest_final`:** csak a `scripts/task_math_16.py` változott
(`17fd78c8…` → `4aa4cccb…`, 14:51:20Z, a regresszió alatt).

- A munkamenet-napló szerint ez egyetlen csere volt.
- A `main()` lecserélődött: új `MATH_TEST_FILES`, `_test_methods`, `coverage()` és
  egy `coverage` parancs, valamint egy docstring-sor.
- Az `evidence()` érintetlen.
- A szkriptet egyetlen teszt vagy forrás sem importálja: csak egy megjegyzés hivatkozik
  rá. A `scripts/` nem tesztkészlet.
- **Ez a változás bizonyíthatóan csak riportolás.**

**Feltételek:**

| Feltétel | Állapot |
|---|---|
| Forrás | változatlan |
| Teszt | változatlan |
| Konfiguráció | változatlan |
| Futtató | változatlan |
| Környezet | változatlan |
| Aktív import | változatlan |

**Döntés:** az M16 regresszió **újrahasznosítható**. Újrafuttatás nem kell, mert hiányzó
szükséges ellenőrzést nem találtam.

### Lefedettség és tesztszerződések

| Szerződés | Teszt (a regresszióban a burkolón át futott) |
|---|---|
| M09 szubnormális sugár → visszaesés | `test_point_grid.test_subnormal_squared_radius_falls_back`, `test_smallest_normal_squared_radius_keeps_grid_exact`, `test_extreme_nonfinite_and_zero_radius_fall_back` |
| M09 explicit legacy | `test_geometry_preserving_alignment.test_legacy_explicit_grid_equals_exhaustive`, `test_point_grid.test_reference_is_the_original_function` |
| M11B alapértelmezés | `test_default_policy_and_validation`, `test_xy_unchanged_and_axes_as_before`, `test_inset_kept_where_legacy_breaks_it` |
| M16 referencia ≡ jelölt | a `test_material_candidate_index` 7 tesztje (lekérdezés, `check_pose`, `check_motion`, cache, profilok, nem véges bemenet, kiértékelő) |

**Gyengítés nincs:**

- a követett tesztek (M01–M08 és minden régebbi) diffje a BASE-hez üres;
- a `core/**/test_*.py` nem változott;
- az egyetlen utólagos tesztváltozás az M11B fenti, dokumentált legacy-választása.

### Az M16 kernel-audit (`collision.py`, kódolvasás)

1. **Ekvivalencia.**
   - A jelöltszűrés `reference_point + local @ basis.T`-t számol. Ez ugyanaz a kifejezés,
     ugyanazzal az `r`-rel és `B`-vel, mint a `BuildPlateTransform.local_to_world`.
   - A δ = 2⁻⁴⁶·(|r| + |l|·|B|ᵀ) + 2⁻¹⁰⁰⁰ korlát érvénye ezért a riportban leírt
     modellre épül.
   - A döntést a változatlan referencia-kifejezés hozza, a sorrend index szerint növekvő
     (= `sorted(indexes)`).
   - A float jelölthatár és az int lekérdezési határ összevetéséhez elég, hogy az
     int → float konverzió monoton.
2. **Cache-invalidálás.** A kulcs: `transform.matrix` bájtjai, sugár, magasság,
   cellaméret, `id`/hossz és **kernel**.
   - A `matrix` bitre a tengelyekből és a referenciapontból áll össze, így azonos kulcs
     bitre azonos transzformációt jelent.
   - A `BuildPlateTransform` frozen, a `from_bed` friss másolatot ad; helyben történő
     módosítást a forrásban nem találtam.
   - Az `add_local` nullázza a `_bounds`-t, a helyi pontok másolatként tárolódnak.
   - Csökkenő lista esetén újraépül, mint a referenciánál.
3. **Nem véges vagy érvénytelen bemenet.**
   - A referencia felépítéskor, a jelölt az első lekérdezéskor dob `ValueError`-t,
     ugyanazzal az üzenettel. A `check_pose` közvetlenül a felépítés után lekérdez,
     ezért a hívó felé azonos a viselkedés.
   - Szabálytalan alakú pontsor: azonnal pontos számítás, a referencia hibájával.
   - Ismeretlen kernel: `ValueError`.
4. **Egész tartomány.**
   - A referencia `.astype(int)` csak |x/cs| < 2⁶³ esetén definiált; ez dokumentált
     feltevés.
   - E fölött a két kernel eltérhet. Ez a tartomány véges gépen elérhetetlen, a nem
     véges anyagot pedig mindkettő elutasítja.

**Nem blokkoló megfigyelések** (meglévő szerződéshatárok; javítás nincs, ez a feladat nem
módosít forrást):

- **(a) Hiba utáni cache-állapot.**
  - Ugyanazzal a listával, nem véges szegmens után a referencia nem lépteti a
    `segment_count`-ot. Ismételt hívásnál a már felvett előtag duplán kerül be.
  - A jelölt léptet, a hibás cellát megtartja, és minden további lekérdezésnél újra hibát
    dob (fail-closed).
  - Eltérés csak akkor lehet, ha a listát helyben javítják. Ez a cache
    csak-hozzáfűzéses szerződésén kívül esik; egyik kernel sem kezeli.
- **(b) Nem véges fejpozíció.**
  - A `_head_geometry` nem ellenőrzi a végességet; ez már a BASE-ben is így volt.
  - A lekérdezés egész határait mindkét kernel ugyanazzal a kifejezéssel számolja. A
    nem véges középpontú `from_center_size`-doboznál tengelyenként mindkét határ ugyanaz
    az érték.
  - Ezért az eredmény azonos, de értelmetlen. Ez nem az M16 hibája.
- **(c)** A példányszintű kernelválasztás elveszik a `replace()`-en (lásd G0).

**Ítélet:** megoldatlan anyagi hiba nincs, ezért nem `BLOCKED`. A biztonsági garanciákat
nem bővítettem.

### GUI: közvetett hívó és indoklás

- **`main_window.check_pose`** (`:1107` jövőbeli STL-lel, `:1524` kalibrációs póz):
  lerakott anyag nélkül fut; az anyagindex üres, mindkét kernelnél.
- **`_profile_log_fields`:** `world_fingerprint` (legacy `6d8f4e74…`, `config-v1.2`
  `66edf433…`), ez változatlan.
  - Az egyetlen ütközési GUI-teszt (`test_machine_profile_gui`) ezt ellenőrzi.
  - A `test_incremental_cache_and_profiles` mindkét profilra igazolja.
- A `ui/` diffje a BASE-hez üres. **gui (84) és render (6): `NOT_RUN`, nem PASS.**

### Hatókör (változatlan)

- **M16 `VERIFIED`**, élő, a tesztelt tartományon belül.
  - A teljes készletek csak az alapértelmezett **legacy** profilon futottak.
  - A `config-v1.2`-t csak a célzott tesztek gyakorolták.
- **Mintavételezett `check_motion`:** nem folytonos tanúsítvány. Folytonos garanciát csak
  a `GEOM_BOUND_V2` / `motion_5d_bound` ad, a saját tartományán.
- **A gráf M10–M15 sorai** „teljes regresszió elhalasztva” szöveggel állnak.
  - Az M16 motor-regressziója a végleges forráson az ő burkolóikat is lefuttatta.
  - Állapotot ebben a feladatban nem emeltem; a gráfot nem módosítottam.
- Fizikai állapot: `NOT_QUALIFIED`.

### Whitespace

| Ellenőrzés | Eredmény |
|---|---|
| `git diff --check 866fd3f` (20 követett fájl) | kilépési kód 0, hibátlan |
| `git diff --no-index --check /dev/null <fájl>` (59 új tartalomfájl) | hibátlan, egy kivétellel |

**A kivétel:** `headless_results/task_math_16/regression.log`.

- 6 sor (250, 253, 280, 283, 299, 302): négy szóköz, `|`, majd záró szóköz.
- Ez a `test_path_bridge_01b` gyerek-kimenetének üres sorai, szó szerinti napló; nem írtam
  át.
- A G2 `git diff --cached --check` ezt jelezni fogja; ez várt, dokumentált eltérés
  (precedens: CHECKPOINT-02 `suites.log`, 7 sor).

**Tájékoztatás:** 22 tömör JSON-bizonyíték nem sorvéggel zárul (`task_math_09` … `11b`). A
git ezt nem jelzi hibaként, a fájlokat nem módosítottam. CRLF nincs.

### Tagek (változatlanok)

| Tag | Tag-objektum | Cél |
|---|---|---|
| `baseline-v2.0.10` | `656c1a39…` | `aaa536af…` |
| `v2.0.12` | `8257a086…` | `1ee1451c…` |
| `path-bridge-01b` | `b912391b…` | `fa517ef6…` |
| `math-01-06` | `c5edfaa3…` | `be68b550…` |
| `math-01-08` | `d48f2723…` | `866fd3fd…` |

- A `math-01-08` tag-objektuma egyezik a CHECKPOINT-02-ben rögzítettel.
- **`math-01-16` nem létezik.**

## Javasolt staging-lista (G2, csak jóváhagyás után)

**A lista és a hash-ek:**

- [staging_paths.txt](../../headless_results/task_checkpoint_03/staging_paths.txt): 85
  útvonal.
- [staging_manifest.txt](../../headless_results/task_checkpoint_03/staging_manifest.txt): 83
  útvonal teljes SHA-256-tal, `shasum -a 256 -c` formátumban.
  - A manifest SHA-256-ja:
    `a1db62cc33c558e655bd5148c1b8bfa4110db2dcb27d4f7dce6627b361360d53`.
  - A manifest **nem** hash-eli önmagát és ezt a riportot. A riport hash-ét a G2 a
    staging pillanatában rögzíti, a tagelt riporton kívül.

Csak explicit útvonalakkal, `git add -A` és könyvtár-szintű `git add` nélkül.

**Követett, módosított (20):**

```text
versions/v2.0.12/source/core/slicer.py
versions/v2.0.12/source/core/machine/collision.py
scripts/task_math_09.py
scripts/task_math_10.py
scripts/task_math_11.py
scripts/task_math_12.py
scripts/task_math_13.py
scripts/task_math_14.py
scripts/task_math_15.py
scripts/task_math_16.py
docs/reports/TASK-MATH-09_REPORT.md
docs/reports/TASK-MATH-10_REPORT.md
docs/reports/TASK-MATH-11_REPORT.md
docs/reports/TASK-MATH-12_REPORT.md
docs/reports/TASK-MATH-13_REPORT.md
docs/reports/TASK-MATH-14_REPORT.md
docs/reports/TASK-MATH-15_REPORT.md
docs/reports/TASK-MATH-16_REPORT.md
docs/reports/logics/check.md
docs/reports/logics/check1.md
```

**Új forrás, teszt, szkript és riport (17):**

```text
versions/v2.0.12/source/core/slicing/point_grid.py
versions/v2.0.12/source/core/slicing/perimeter_offset.py
versions/v2.0.12/source/core/slicing/adaptive_integration.py
versions/v2.0.12/source/core/slicing/path_subdivision.py
versions/v2.0.12/source/core/machine/kinematic_jacobian.py
versions/v2.0.12/source/core/machine/orientation_interpolation.py
tests/test_point_grid.py
tests/test_perimeter_offset.py
tests/test_layer_alignment.py
tests/test_geometry_preserving_alignment.py
tests/test_adaptive_integration.py
tests/test_path_subdivision.py
tests/test_kinematic_jacobian.py
tests/test_orientation_interpolation.py
tests/test_material_candidate_index.py
scripts/task_math_11b.py
docs/reports/TASK-MATH-11B_REPORT.md
```

**Új bizonyíték (42), fájlonként a `staging_paths.txt`-ben:**

| Könyvtár | Fájl |
|---|---:|
| `headless_results/task_math_09/` | 7 |
| `headless_results/task_math_10/` | 6 |
| `headless_results/task_math_11/` | 6 |
| `headless_results/task_math_11b/` | 7 |
| `headless_results/task_math_12/` … `task_math_15/` | 4 × 2 |
| `headless_results/task_math_16/` | 8 |

**Új checkpoint-fájlok (6):**

```text
headless_results/task_checkpoint_03/g0_state.txt
headless_results/task_checkpoint_03/exclusions_manifest.txt
headless_results/task_checkpoint_03/evidence_reuse_matrix.md
headless_results/task_checkpoint_03/staging_paths.txt
headless_results/task_checkpoint_03/staging_manifest.txt
docs/reports/TASK-CHECKPOINT-03_REPORT.md
```

**Csak külön jóváhagyással (nincs a 85-ben):**

- a 9 `TASK-MATH-*_Codex*.md`;
- a `TASK-CHECKPOINT-03_Codex.md`.

Precedens: a CHECKPOINT-02 a `TASK-MATH-07/08_Codex.md`-t és a
`TASK-CHECKPOINT-02_Codex.md`-t felvette.

## Javasolt commit és tag (G2)

- **Commit** az `evolve-03`-on, szülő `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e`.
  - Javasolt üzenet: `MATH-09–16 + 11B: rács, perimeter, rétegigazítás, kernelek, anyagindex (TASK-CHECKPOINT-03)`.
- **Annotált tag:** `math-01-16`. Ma nem létezik, felülírás nem lesz.
- **A `VERSIONED` jelentése:** a pillanatkép azonossága, nem magasabb helyességi vagy
  integrációs állapot.
- **A végső commit SHA és tag-objektum** a tagelt riporton kívül kerül rögzítésre.
- **A G2 előtt újra kell ellenőrizni:**
  - `shasum -a 256 -c staging_manifest.txt`;
  - `exclusions_manifest.txt`;
  - üres stage;
  - változatlan tagek.

## Akadályok és döntések

**Blokkoló nincs.** A felhasználó döntései (2026-11-29):

1. **A G2 elindítása:** jóváhagyva. Staging a 85 explicit útvonallal, commit, annotált
   `math-01-16` tag.
2. **A 10 utasításfájl:** kizárva marad, nem kerül a commitba.
3. **A M16 riport:** nem kap utólagos megjegyzést ebben a commitban; a pontosítások
   alább nyitott follow-upként szerepelnek.
4. **Gráf-metaadat:** a `check.md`/`check1.md` nem változik; a `VERSIONED` jelölés
   follow-up.

## G2 · Végrehajtás és nyitott follow-upok

**Végrehajtás (jóváhagyott hatókör):**

- A staging előtt újraellenőrizve:
  - `staging_manifest.txt` 83/83 egyezik (sha256 `a1db62cc…0d53`);
  - `exclusions_manifest.txt` 52/52 egyezik;
  - a stage üres, a `HEAD` = BASE, a régi tagek változatlanok;
  - `math-01-16` nem létezett.
- Csak a 85 explicit útvonal kerül a stage-be; a 10 utasításfájl és a többi kizárás nem.
- A `regression.log` 6 dokumentált, záró szóközös sora szó szerint megmarad.
- Tesztet nem futtattam; az M16 regresszió újrahasznosítva (lásd G1).
- Az állapotok nem változnak:
  - a `PARTIAL` (M07 EVOLVE/VIS, M08 teljesítmény) és a `PLANNED` (M12–M15 bekötés,
    `SEAM-SYNC-01`) állapotok megmaradnak;
  - a fizikai állapot `NOT_QUALIFIED`.
- A `VERSIONED` itt csak a pillanatkép azonosságát jelenti.
- A commit és a tag azonosítója nem szerepelhet abban a riportban, amelyet maga a commit
  tartalmaz. Ezért a munkamenet zárójelentése és a projektmemória rögzíti.

**Nyitott follow-upok (egyik sem blokkoló; mindegyikhez külön utasítás kell):**

| # | Follow-up | Típus |
|---|---|---|
| F1 | A M16 riport pontosítása: a GUI `check_pose`-hívásai (`main_window.py:1107`, `:1524`) lerakott anyag nélkül futnak | dokumentáció |
| F2 | A M16 riport pontosítása: a példányszintű `material_index_kernel` elveszik a `PathPointEvaluator` `dataclasses.replace()`-másolatán, az osztályszintű működik. Lehetséges kódjavítás: a mező átvétele vagy dokumentált osztályszintű kapcsoló. | dokumentáció; esetleg forrás |
| F3 | Hiba utáni cache-állapot (nem véges szegmens után): a referencia duplikál, a jelölt fail-closed. A csak-hozzáfűzéses cache-szerződés dokumentálása vagy kikényszerítése. | szerződés |
| F4 | A `_head_geometry` nem ellenőrzi a fejpozíció végességét (a BASE-ben is így volt). Fail-closed validáció a `check_pose` elején. | forrás, biztonsági higiénia |
| F5 | A `check.md`/`check1.md` `VERSIONED` jelölése az M09–M16 és az M11B sorokra, a CHECKPOINT-02 nyitott follow-upjával együtt (M07/M08) | gráf-metaadat |
| F6 | A gráf M10–M15 sorai „teljes regresszió elhalasztva” szöveggel állnak, pedig az M16 motor-regressziója a burkolóikat lefuttatta. Csak szöveges pontosítás lehet, állapotemelés nem. | gráf-szöveg |
| F7 | A gui (84) és a render (6) csomag `NOT_RUN`. Csak tényleges GUI/render-változásnál vagy külön utasításra fut. | teszt |
| F8 | A maradék szűk keresztmetszet az ismételt `solve_radial_pose` (FK-memoizálás jelölt) | teljesítmény |

Nincs merge, push, G-kód, fizikai mozgás, függőség-telepítés, forrásjavítás, és az `M17`
nem indult.
