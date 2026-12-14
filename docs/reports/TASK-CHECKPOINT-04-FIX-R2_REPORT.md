# TASK-CHECKPOINT-04-FIX-R2 – munkafa-egyeztetés és tesztimport-izoláció

| | |
|---|---|
| Alapállapot | v2.0.12, ág `evolve-03`, HEAD `a964bdf53374491d0c3baadadefc3285d404700e` (tag: `math-01-16`), üres index. A munkafa nincs commitolva. |
| Mód | Célzott ellenőrzés és tesztizoláció. Csak `tests/test_profile_consistency.py` és `tests/test_nonplanar_profile_context.py` változott. Nincs stage, commit, tag, archívummozgatás, forrás-, config- vagy adatbázis-módosítás. |
| Hivatkozások | [CHECKPOINT-04](TASK-CHECKPOINT-04_REPORT.md), [SOURCE-FIX-01](TASK-SOURCE-FIX-01_REPORT.md), [EXFIX-01](EXFIX-01_REPORT.md), [ARCH-CLEAN-01](ARCH-CLEAN-01_REPORT.md), [ARCH-CLEAN-02](ARCH-CLEAN-02_REPORT.md) |
| Bizonyítékok | [`headless_results/checkpoint_04_fix_r2/`](../../headless_results/checkpoint_04_fix_r2/) – összesítő: [`summary.json`](../../headless_results/checkpoint_04_fix_r2/summary.json), hash-lista: [`manifest.txt`](../../headless_results/checkpoint_04_fix_r2/manifest.txt) |
| Eredmény | **A feladat: PASS (G0–G2).** Az F1 importizoláció kész és ellenőrzött. **A checkpoint: még NEM KÉSZ.** Hiányzik a 11 változott fájl célzott validálása (a GUI is), a futtató és az ellenőrző megerősítése, a tesztmigráció, az integrált regresszió, valamint a 22:44–22:49-es változások jóváhagyása. |

## 1. Eredmény kritériumonként

| Kritérium | Állapot | Röviden |
|---|---|---|
| G0.1 Rögzítés: HEAD, tag, index, útvonalak, SHA-256, környezet, függőségek, profilok | PASS | 26 módosított követett + 612 követetlen útvonal, mind hash-elve ([`inventory_pre.json`](../../headless_results/checkpoint_04_fix_r2/inventory_pre.json), [`g0_pin.json`](../../headless_results/checkpoint_04_fix_r2/g0_pin.json)) |
| G0.2 A 11 változott `.py` egyeztetése a CHECKPOINT-04 rögzítéseivel | PASS | Mind a 11 régi tartalom hash-ellenőrzötten visszaállt, a diffek besorolva (2.2). Plusz egy `.md`, amelyet az ARCH-CLEAN-02 nem vett észre (2.3). |
| G0.3 A 34 új bizonyíték- és naplófájl eredete, kizárások | PASS | Az STL-köteg a mostani kóddal bájtra reprodukálódik; a GUI-exportok futási kimenetek, kizárva (2.4) |
| G0.4 ARCH-CLEAN-01/02 nyers bizonyítékai hash- és alkalmazhatósági ellenőrzés után | PASS | 182/182, 68/68, és a CHECKPOINT-04 22/22 bejegyzése egyezik; 0 `.py` eltérés a frissített statikus térképhez képest |
| G0.5 Érintett tesztek és tanúsítvány-bemenetek | PASS | Hatásmátrix: 4.5; az érintett tesztek futtatása NOT_RUN |
| G0.6 Motorhash és profilazonosságok (érték kikényszerítése nélkül) | PASS | `engine_sha256` = `b1d8b390…` (mérve), mindkét profilazonosság változatlan |
| G0.7 Elutasítás a meglévő fogyasztókon keresztül | PASS | EVOLVE-02A és PATH-POST: helyes elutasítás PASS, történeti kompatibilitás FAIL (2.6) |
| G0.8 A 22:44–22:49-es változások szerzősége és jóváhagyása | PARTIAL | Bizonyítékkal indokolt (EXFIX-01 riport 13. szakasz), de a szerző nincs rögzítve. A checkpointhoz jóváhagyásod kell. |
| G0.9 Az EXFIX-01 riport 13. szakaszának „120 célzott eredménye” | NOT_RUN | Nincs hozzá nyers napló; ebből csak a 16 + 3 konzisztenciateszt futott újra |
| G1.1 E1/E2 reprodukció a javítás előtt, mindkét sorrendben | PASS | 3.1 |
| G1.2 A legutóbbi változások javították-e már az E1/E2-t | PASS | Nem javították: mindkét hiba fennállt |
| G1.3 Csak a két tesztfájl módosult | PASS | pre → post összevetés (7. fejezet) |
| G1.4 Friss `-E -B` gyerek, v2.0.12 forrás, profilváltozó nélkül, valós importútvonalak | PASS | 49, illetve 56 first-party modul, mind a v2.0.12 forrásból (plusz a kifejezetten engedett gyökérfájlok) |
| G1.5 Az eredeti 15 + 3 teszt megmaradt; pontos gyerek-azonosítók rögzítve | PASS | 16 + 3 = 19, a 16. egy már meglévő új teszt |
| G1.6 Zárva hibázó negatív kontrollok | PASS | 42/42 a várt okkal (3.5) |
| G1.7 Vegyes felfedezés a javítás után, mindkét sorrendben | PASS | 0 betöltési hiba, a wrapperek a szennyezett folyamatban is átmennek |
| G1.8 Nincs `sys.modules`-törlés, a történeti importok érintetlenek | PASS | A történeti tesztek mindkét sorrendben a v2.0.11-hez kötődnek |
| G1.9 Feltárt-e egy assertion aktív motorhibát | PASS | Nem tárt fel |
| G2.1 A 4 migrálandó fájl leltára, egyesített terv | PASS | Csak terv (4.1) |
| G2.2 A `sequence_id` MATH-03/04 szerződésének független ellenőrzése | PASS | 14/14 eset, két folyamatban azonos. A VIS-03 történeti elvárása ütközik vele. |
| G2.3 VERIFY-FIX-01 és TEST-HARDEN-01 körülhatárolása, minden wrapper auditálása | PASS | 25 wrapper (23 meglévő + 2 új) |
| G2.4 Hatásmátrix a 11 fájlra | PASS | 4.5 |
| G2.4b A 11 fájl célzott validálása, a GUI-t is beleértve | NOT_RUN | Ütemezve |
| G2.4c Integrált teljes regresszió | NOT_RUN | Ütemezve. A korábbi 730/732-es napló történeti, a mostani munkafát nem igazolja. |
| G2.5 Megőrzés | PASS | Semmit nem mozgattam, töröltem, tömörítettem vagy írtam át |
| G2.6 Tanulási adatbázis és őrei | PASS | A stat változatlan; a tesztek csak ideiglenes adatbázist nyitnak (4.6) |

## 2. G0 – rögzítés és egyeztetés

### 2.1 Állapot ([`g0_pin.json`](../../headless_results/checkpoint_04_fix_r2/g0_pin.json))

- **Git:** HEAD és tag a fenti. Az index üres. 26 módosított követett és 612 követetlen útvonal (ebben a saját mappa és a riport nincs benne). A CHECKPOINT-04 óta két követett fájl lett módosított: `reference_layer_sequence.py` és `test_main_window_layer_sequence.py`; akkor még a HEAD-del egyeztek.
- **Környezet:**
  - `.venv-dev`: Python 3.9.6, macOS 12.7.6, x86_64.
  - Csomagok: numpy 1.26.4, trimesh 4.6.13, pyside6_essentials 6.7.3, shiboken6 6.7.3, pyqtgraph 0.13.7, PyOpenGL 3.1.10, matplotlib 3.8.4; összesen 21 disztribúció rögzítve.
  - `FIVEAXIS_*`, `QT_*` és `PYTHON*` változó nincs beállítva.
- **Profilok:** friss gyerek, profilváltozó nélkül.
  - `config-v1.2`: `mcfg-5fd2239aed36b1a4`, gép `c69fab729cff2435e904`, világ `66edf433018d5d1aa76e`, config `2247aacd…c668`.
  - `legacy`: `mcfg-84617f3afca13389`, gép `15270318703e483673b9`, világ `6d8f4e74d4bd442fc3f5`.
  - `DEFAULT_PROFILE` = `config-v1.2`; a feloldás változó nélkül `('config-v1.2', 'default')`.
  - Az `engine_for()` regiszter-ujjlenyomata `geo-411b05127389ebe51fac`.
  - Az EXFIX-01 profilválasztása érintetlen.
- **Motor:** `engine_sha256` = `b1d8b3901ba8c22b636b00f33166f1fc0c79712430470d586c3a4744fddbd71a`. A `motion_5d.py` a CHECKPOINT-04 óta nem változott, így ez az érték az EXFIX-01 sorából jön, nem a 22:44-es változásokból. Nem kényszerítettem semmilyen értéket.
- **Tanulási adatbázis:** csak stat. `fiveaxis_learning.sqlite` 21 282 021 376 B, mtime 2026-11-24 14:55:47; `-wal` 110 201 792 B; `-shm` 229 376 B. Az elején és a végén azonos.

### 2.2 A változott fájlok: visszaállított régi tartalom és besorolás

A CHECKPOINT-04 csak SHA-256 értékeket rögzített. A régi tartalmat helyi, csak olvasott forrásokból állítottam vissza, és csak akkor fogadtam el, ha a hash egyezett a rögzítéssel:
- a HEAD blob, ha a fájl akkor tiszta volt;
- a Claude Code fájl-előzményei;
- a munkamenet-naplókban rögzített szerkesztési hunkok visszajátszása.

Mind a 12 fájl `RECONSTRUCTED_HASH_VERIFIED` lett ([`reconstruct.json`](../../headless_results/checkpoint_04_fix_r2/reconstruct.json)). A régi másolatok `.txt` kiterjesztéssel vannak tárolva, hogy semmi ne importálja és ne fedezze fel őket: [`cp04_reconstructed/`](../../headless_results/checkpoint_04_fix_r2/cp04_reconstructed/). A diffek: [`diffs/`](../../headless_results/checkpoint_04_fix_r2/diffs/).

| Fájl | +/− | Mi változott | Érintett tanúsítvány-bemenet | Viselkedés az alapúton |
|---|---|---|---|---|
| `fiveaxis_headless.py` | +13/−12 | **Importeredet-őr:** a `load_backend` hibát dob, ha a `kinematics` nem a kért projektből töltődött be. **Profilrendszer nélküli kiadásnál:** az implicit legacy helyett csak explicit `legacy` fogadható el; az üres név is hiba. **`machine_profiles` felismerése:** fájl alapján dönt, így egy importhiba nem nyelődik el. **Metaadat:** eltérő ütközési világnál annak ujjlenyomata kerül a kimenetbe. Súgó és docstring. | Profilválasztás (csak az archív ág), világazonosság a kimenetben | Az 5 STL-futás CSV-je és összesítője bájtra azonos (2.4) |
| `sphere_fast_calibration.py` | +5/−5 | Docstring és leírás. A nem használt `requested_profile` import törölve; sehol máshol nem hivatkoznak rá. | nincs | változatlan |
| `scripts/task_math_17.py` | +13/−4 | `--profile` a `real` parancsnak. A motor az `engine_for(profil)`-ból jön; eddig a `SeamProblem` fix `config-v1.2`-t használt. A kimenet a profilt és a config SHA-t a motorból veszi, és kap egy `machine_identity` mezőt. | Profilválasztás, kimeneti formátum | Változó nélkül ugyanaz a profil |
| `scripts/task_math_18.py` | +37/−22 | `--profile` az `evidence` parancsnak; a `build_sequence` és a `section_at` a betöltött profillal fut; plusz `machine_identity`. A „tilt 45 deg > 30” elutasítási eset helyére „field above profile tilt limit” került, meredekség = tan(max_tilt + 5°), v1.2-n 35°. | Profil, **határ-fixture (tűrés)**, kimeneti kulcs | Újrageneráláskor más evidence-JSON jön ki; a tárolt M18-bizonyíték történeti marad |
| `scripts/task_math_19.py` | +19/−10 | `--profile`, a `build_sequence` profillal, plusz `machine_identity` | Profil, kimenet | Változó nélkül ugyanaz a profil |
| `scripts/task_math_20.py` | +20/−12 | `--profile` az `audit` és az `evidence` parancsnak. A motor az `engine_for(profil)`-ból jön, az M18-sorozatok a motor profiljával készülnek. A `machine_identity` a teljes motorazonosság. | Profil, kimeneti formátum | Változó nélkül ugyanaz a profil |
| `tests/test_profile_consistency.py` | +19/−0 (22:45) | Új teszt: az archivált EVOLVE-02A checkpointot valós mentett állapottal tölti be, és ellenőrzi, hogy az `engine_sha256` miatt elutasítja | – | 2.6 |
| `core/learning/global_route.py` | +3/−1 | A `RouteProblem.optimize` eredménye kap egy `machine_identity` mezőt | Kimeneti formátum; az algoritmus nem változott | Az M18–M20 kötéseit érinti (2.7) |
| `core/slicing/reference_layer_sequence.py` | +6/−3 | `write_metrics_csv(..., profile_identity=None)`: azonosság megadásakor 5 extra oszlop | Opcionális kimeneti formátum | Alapértelmezésben változatlan |
| `core/ui/reference_plane_preview.py` | +5/−2 | GUI-rétegexport: profilazonosság a metrika-CSV-ben és a `LAYER_VALIDATION.json`-ban; kifejezett UTF-8 | GUI kimeneti formátum | GUI-teszt NOT_RUN |
| `core/ui/test_main_window_layer_sequence.py` | +8/−1 | Az export azonosságmezőit ellenőrzi | – | NOT_RUN (GUI) |
| `docs/reports/EXFIX-01_REPORT.md` | +48/−9 | Új 13. és 14. szakasz; a 2., 11. és 12. szakasz módosult | – | 2.3 |

Nem érintett tanúsítvány-bemenet: algoritmus (a sorrend- és szeletelő-kernelek), geometria (az ujjlenyomatok változatlanok), folyamat, pálya és anyagtörténet.

### 2.3 Idővonal és szerzőség

Az időpontok a fájlok mtime-jából és a bizonyítékok időbélyegéből származnak:

| Idő (2026-11-30, CET) | Esemény |
|---|---|
| 22:30:37 | ARCH-CLEAN-01 `state_final` |
| 22:33:21, 22:37:08 | GUI-rétegexportok (16 fájl) |
| 22:43:22–22:43:37 | Headless STL-köteg (17 fájl), egy repóban nem szereplő kötegfuttatóval |
| 22:44:16 | `global_route.py`, `task_math_17.py` |
| 22:44:46 | `fiveaxis_headless.py` |
| 22:45:13 | `task_math_18.py`, `task_math_19.py` |
| 22:45:58 | `test_profile_consistency.py` |
| 22:47:02 | `reference_layer_sequence.py`, `reference_plane_preview.py`, `test_main_window_layer_sequence.py` |
| 22:48:13 | `sphere_fast_calibration.py`, `task_math_20.py` |
| 22:49:08 | ARCH-CLEAN-02 G0-rögzítés |
| **22:49:39** | `docs/reports/EXFIX-01_REPORT.md` |
| 22:55:56 | ARCH-CLEAN-02 `state_pre_g1` |

- **Helyesbítés az ARCH-CLEAN-02-höz:** az `EXFIX-01_REPORT.md` 31 másodperccel a G0-rögzítése után változott. A későbbi állapotképei már az új változatot tartalmazták, ezért a változás egyik összevetésében sem jelent meg. A „11 változott fájl” így valójában 11 `.py` plusz ez az egy `.md`.
- **Szerzőség:** a repóban semmi nem rögzíti, ki végezte a módosításokat. Nem feltételeztem szerzőt, és nem olvastam más eszközök munkamenet-naplóit.
- **Indoklás:** az EXFIX-01 riport új 13. szakasza egy perccel az utolsó kódmódosítás után keletkezett. „Záró módosításként” pontosan ezeket a változásokat írja le, összhangban az EXFIX-01 szerződésével („legacy csak név szerint”, minden eredmény hordozza a profilazonosságot).
- **Jóváhagyás:** a checkpointba kerülésről neked kell döntened. Ezért G0.8 = PARTIAL, nem BLOCKED: a változás bizonyítékkal indokolt, de a szerzője nincs rögzítve.

### 2.4 A 34 új bizonyíték- és naplófájl, valamint a többi új útvonal

| Csoport | Fájl | Eredet | Javaslat |
|---|---:|---|---|
| `headless_results/exfix_01/stl_runs/20261130-224322-412335/` | 17 | Az EXFIX-01 riport 14. szakasza erre hivatkozik. A `fiveaxis_headless.py` **utolsó módosítása előtt**, repón kívüli kötegfuttatóval készült. | **Újrafuttattam** a naplózott 5 parancsot a mostani fájllal, a saját mappámba: [`stl_rerun.json`](../../headless_results/checkpoint_04_fix_r2/stl_rerun.json). Mind a 5 CSV bájtra azonos, az összesítők a kimeneti mappához viszonyított `stl` útvonalon kívül egyeznek, a tárolt köteg változatlan. Bizonyítékként felvehető, ezzel a reprodukcióval együtt. |
| `headless_results/task_02_07_06b_vis_03/gui_exports/20261130-2233*/2237*` | 16 | GUI-futási kimenet a változás **előtti** kódból: a metrika-CSV-ben nincs profiloszlop, a validációs JSON-ban nincs azonosság | Kizárva, a CHECKPOINT-04 szabálya szerint (futási kimenet) |
| `logs/slicer_runtime_0111.log` | 1 | Futási napló | Nem jelölt: a `.gitignore` 9. sora (`slicer_runtime*.log`) kizárja |
| `headless_results/arch_clean_01/` és riport | 182 + 1 | ARCH-CLEAN-01 | Feladatbizonyíték, hash-ellenőrizve |
| `headless_results/arch_clean_02/` és riport | 68 + 1 | ARCH-CLEAN-02 | Feladatbizonyíték, hash-ellenőrizve |
| `TASK-ARCH-CLEAN-02_Codex.md`, `TASK-CHECKPOINT-04-FIX-R2_Codex.md` | 2 | Utasításfájlok | Kizárva, ahogy a CHECKPOINT-01…04-ben |
| `headless_results/checkpoint_04_fix_r2/` és ez a riport | – | Ez a feladat | Saját kimenet; a manifest külön pecsételi |

### 2.5 A korábbi bizonyítékok újrahasznosítása

- **Hash-ellenőrzés:** a CHECKPOINT-04 22/22, az ARCH-CLEAN-01 182/182 és az ARCH-CLEAN-02 68/68 bejegyzése bájtra egyezik.
- **Alkalmazhatóság:** az ARCH-CLEAN-02 frissített statikus térképe (544 fájl) óta 0 `.py` változott, és nincs új first-party `.py`. A függőségi gráf ezért újrahasznosítható.
- **Korlát:** a változatlan elérhetőség nem jelent változatlan viselkedést. Viselkedést csak ott állítok, ahol friss futás van: az STL-köteg, a két elutasító fogyasztó, a 16 + 3 teszt és a `sequence_id` szerződés.

### 2.6 Motorazonosság: elutasítás a meglévő fogyasztóknál ([`rejection.json`](../../headless_results/checkpoint_04_fix_r2/rejection.json))

| Fogyasztó | Tárolt bizonyíték | Történeti kompatibilitás | Helyes elutasítás |
|---|---|---|---|
| EVOLVE-02A `Optimizer.compatible` / `load_state` | `ev2a-205c57b5fdcb4850afac` checkpoint. Az állapot, a konfiguráció és a probléma hash-e egyezik; a motor `36a68016…`. | **FAIL** (várt) | **PASS**: ok = `IDENTITY:engine_sha256`, hiba = `inkompatibilis checkpoint: IDENTITY:engine_sha256`, a generáció 0 marad |
| PATH-POST `verify_stream` | `stl9/probe-010c725cf996dda6.postir.gz`, 8 szegmens, 2026-11-26-án `VERIFIED` | **FAIL** (várt) | **PASS**: `MISMATCH`, `engine_matches_identity = false`. Mind a 8 szegmensben **egyedül az `engine_sha256` mező** tér el, minden más tanúsítványérték bitre azonos. |

- **Következtetés:** az új motorazonosság a kód szerint helyesen zárja ki a régi bizonyítékot, a geometriai eredmény pedig nem változott.
- A régi bizonyítékok érintetlenek; a bemeneti hash-ek a futás előtt és után azonosak.
- A régi jelöltek később újraértékelhetők, de nem bizonyítványként.

### 2.7 Az M18–M20 futtatók hash-kötései ([`bound_evidence.json`](../../headless_results/checkpoint_04_fix_r2/bound_evidence.json))

A `scripts/task_math_18/19/20.py` `BOUND_EVIDENCE` szótára korábbi feladatok fájljainak SHA-256 értékét köti. A `state` és az `audit` parancsuk ezzel jelez változást.

| Futtató | Bejegyzés | Egyezik most | Egyezett a CHECKPOINT-04-nél | 22:44 óta tört |
|---|---:|---:|---:|---|
| `task_math_18.py` | 12 | 9 | 11 | `task_math_17.py`, `global_route.py` |
| `task_math_19.py` | 17 | 12 | 15 | `task_math_17.py`, `task_math_18.py`, `global_route.py` |
| `task_math_20.py` | 17 | 10 | 14 | `task_math_17.py`, `task_math_18.py`, `task_math_19.py`, `global_route.py` |

- A CHECKPOINT-04-nél már tört bejegyzéseket a SOURCE-FIX-01 (`path_point_evaluator.py`) és az EXFIX-01 (`nonplanar_layers.py`, `nonplanar_deposition.py`) változtatásai okozták.
- Ez **történeti kompatibilitási FAIL, és helyes változásjelzés**, nem hiba. A kötéseket nem írtam át. Új tanúsítás csak új bizonyítékkal adható.

## 3. G1 – F1 importizoláció

### 3.1 Reprodukció a javítás előtt ([`f1_repro_pre.json`](../../headless_results/checkpoint_04_fix_r2/f1_repro_pre.json), naplók: `logs/f1_repro_pre_*.log`)

Minden forgatókönyv saját friss `.venv-dev/bin/python -B -E -c` folyamatban futott, a repó gyökeréből, `sys.path[0] = ''` mellett. Ez ugyanaz a környezet, mint a `scripts/run_tests.py` pipeline-felfedezése. A profilváltozót eltávolítottam.

| Forgatókönyv | Betöltött teszt | Betöltési hiba | `core` a folyamatban | Történeti teszt kötése | F1-teszt futtatása |
|---|---:|---|---|---|---|
| S1 történeti előbb (`test_[bp]*.py`) | 45 | **E1:** `test_profile_consistency`, `cannot import name 'nonplanar_layers'` (v2.0.11 `core.slicing`) | v2.0.11 | v2.0.11 | 0 teszt, FAIL |
| S2 történeti előbb (`test_[bn]*.py`) | 14 | **E2:** `test_nonplanar_profile_context`, `cannot import name 'deposition_process'` | v2.0.11 | v2.0.11 | 0 teszt, FAIL |
| S3 aktív előbb (`test_profile_consistency`, aztán `test_beam_plate_study`) | 17 | **Fordított E1:** a `test_beam_plate_study` nem töltődik be. Saját őre: „A core csomag nem az aktív forrásból jött” (v2.0.12). | v2.0.12 | – | 16 OK |
| S4 aktív előbb (`test_nonplanar_profile_context`, aztán `test_beam_plate_study`) | 4 | **Fordított E2:** ugyanez; a `core` a gyökér átirányítóból jött | gyökér `core` → v2.0.12 | – | 3 OK |
| S5 teljes pipeline-felfedezés, csak betöltés | 182 | E1 és E2 | v2.0.11 | v2.0.11 | – |

- **A legutóbbi változások nem javították** egyik hibát sem (G1.2).
- **Új lelet:** fordított sorrendben a két fájl a **történeti** teszt betöltését is eltörte. A modulszintű `sys.path`-átírásuk és `core`-importjuk szennyezte a közös folyamatot. A történeti oldal saját őre zárva hibázott, csendes aktívra cserélés nem történt.

### 3.2 A javítás

Mindkét fájl ugyanazt a mintát kapta. A meglévő tesztek tartalma nem változott, csak az importblokk került a gyerekágba. Diffek: [`diffs/F1__tests__test_profile_consistency.py.diff`](../../headless_results/checkpoint_04_fix_r2/diffs/F1__tests__test_profile_consistency.py.diff), [`diffs/F1__tests__test_nonplanar_profile_context.py.diff`](../../headless_results/checkpoint_04_fix_r2/diffs/F1__tests__test_nonplanar_profile_context.py.diff). A módosítás előtti, hash-ellenőrzött másolatok: [`pre_edit/`](../../headless_results/checkpoint_04_fix_r2/pre_edit/).

1. **Modulként betöltve** (felfedezés, `-m unittest`) a fájl nem importál `core` kódot, numpy-t vagy trimesh-t, és nem írja át a `sys.path`-t. A `load_tests` csak az `ActiveSourceIsolationTest` wrappert adja vissza.
2. **A wrapper** a fájlt friss `sys.executable -E -B <fájl> --child-record <útvonal>` gyerekben futtatja:
   - üres, ideiglenes munkakönyvtárban;
   - a `FIVEAXIS_MACHINE_PROFILE` változó nélkül.

   A gyerek beállítja a v2.0.12 forrást, lefuttatja a fájl összes többi `TestCase`-ét, és gépi rekordot ír. A rekord tartalma: tesztenkénti kimenetel, `testsRun`, a profilváltozó induláskori értéke, valamint minden first-party modul feloldott útvonala, a tranzitív importokat is beleértve.
3. **A szülő zárva hibázik**, ha:
   - a kilépési kód nem 0;
   - a rekord hiányzik, hibás, vagy idegen a szerződése;
   - a tesztazonosítók halmaza és száma nem pontosan a várt;
   - bármely teszt kimenetele nem pontosan egy `success` (kihagyás, hiba, bukás, subtest-bukás, várt bukás és váratlan siker egyaránt bukás);
   - a profilváltozó elérte a gyereket;
   - van first-party modul a v2.0.12 forráson kívül (engedett: maga a tesztfájl, és a konzisztenciatesztnél a `fiveaxis_headless.py`);
   - a `core` csomag nem a `versions/v2.0.12/source/core/__init__.py`;
   - a gyerek írt a munkakönyvtárába;
   - időtúllépés történt (600 s).
4. **A várt azonosítók** a fájl tényleges osztályaiból jönnek. Történeti alsó határ: 15, illetve 3. Ez alsó korlát, nem rögzített szám: új teszt hozzáadható, törlés vagy átnevezés azonban kiesik.
5. **Nincs `sys.modules`-törlés** és motorváltás a futó folyamatban. A történeti tesztek importjai nem változtak.
6. **Közvetlen futtatás:** a `python tests/test_….py` most is a teljes tesztkészletet futtatja (a gyerekágon át).

Nem vezettem be közös segédmodult: a feladat csak a két fájlt engedte, és nem volt elengedhetetlen. A két fájl ellenőrzője ezért szándékosan azonos kód; a TEST-HARDEN-01 feladata ezeket egy közös, negatív kontrollokkal igazolt segédbe vonni. Formai ellenőrzés: nincs 100 karakternél hosszabb sor és nincs sorvégi szóköz.

### 3.3 Friss bizonyíték ([`f1_verify.json`](../../headless_results/checkpoint_04_fix_r2/f1_verify.json))

| Fájl | CHECKPOINT-04 tesztek | Most (gyerek) | Új a CHECKPOINT-04 óta | Gyerekfutás | Importgyökerek | Wrapper önállóan |
|---|---:|---:|---|---|---|---|
| `test_profile_consistency.py` | 15 | **16**, mind `success` | `ReuseExclusionTests.test_archived_checkpoint_from_the_previous_engine_is_rejected` | PASS, 11,8 s | `versions/v2.0.12/source` (47 modul) + `fiveaxis_headless.py` + a tesztfájl | `Ran 1 test … OK`, exit 0 |
| `test_nonplanar_profile_context.py` | 3 | **3**, mind `success` | – | PASS, 4,2 s | `versions/v2.0.12/source` (55 modul) + a tesztfájl | `Ran 1 test … OK`, exit 0 |

- **Nyers naplók:** [`logs/f1_child_test_profile_consistency.log`](../../headless_results/checkpoint_04_fix_r2/logs/f1_child_test_profile_consistency.log), [`logs/f1_child_test_nonplanar_profile_context.log`](../../headless_results/checkpoint_04_fix_r2/logs/f1_child_test_nonplanar_profile_context.log), `logs/f1_wrapper_*.log`.
- **Azonosítók:** a 19 pontos gyerek-azonosító az `f1_verify.json` `actual_ids` mezőjében van. Az AST-ből számolt és a futás közben kapott lista azonos. Az eredeti 15 + 3 azonosító mind megvan.
- **Az új EVOLVE-02A elutasítási teszt** valós tárolt állapottal fut: az elutasítást ellenőrzi, a régi motorhash-t nem állítja vissza és nem „javítja”. Ez a feladatleírás F2-szabályát követi: az új motorazonosság marad, a régi bizonyíték történeti.

### 3.4 Vegyes felfedezés a javítás után ([`f1_repro_post.json`](../../headless_results/checkpoint_04_fix_r2/f1_repro_post.json))

| Forgatókönyv | Betöltött | Betöltési hiba | `core` a szülőben | Történeti teszt kötése | F1-wrapper futtatása ebben a folyamatban |
|---|---:|---:|---|---|---|
| S1 történeti előbb, E1 | 45 | 0 | v2.0.11 | v2.0.11 | 1/1 OK (gyerekben 16) |
| S2 történeti előbb, E2 | 14 | 0 | v2.0.11 | v2.0.11 | 1/1 OK (gyerekben 3) |
| S3 aktív előbb, E1 | 11 | 0 | v2.0.11 | v2.0.11 | 1/1 OK |
| S4 aktív előbb, E2 | 11 | 0 | v2.0.11 | v2.0.11 | 1/1 OK |
| S5 teljes pipeline, csak betöltés | 182 | **0** (előtte 2) | v2.0.11 | v2.0.11 | – |

- **Pipeline-számlálás:** a pipeline továbbra is 182 tesztet számol, mert a két korábbi betöltési hiba helyére két wrapper lépett. A 19 gyerekteszt a wrapperen belül fut. A TEST-HARDEN-01 elvárt számainál ezt figyelembe kell venni.
- **A történeti oldal változatlan:** mindkét sorrendben a v2.0.11-hez kötődik, így a javítás a történeti tesztek viselkedését nem változtatta meg.

### 3.5 Negatív kontrollok ([`negative_controls.json`](../../headless_results/checkpoint_04_fix_r2/negative_controls.json), fixture-ök: [`negative_controls/fixtures/`](../../headless_results/checkpoint_04_fix_r2/negative_controls/fixtures/))

**Módszer:**
- Mindkét fájl a **saját** `verify_active_child` és `run_child` függvényével futott.
- A szülő modulként töltötte be a fájlt; ekkor `core` nem töltődött be.
- A fixture-ök ideiglenes mappában futottak, éles fájlt nem módosítottak.

**Eredmény:** 2 × 21 kontroll, **42/42 a várt kimenetellel és a várt okkal.**

| Kontroll | Várt | Oka (üzenetrészlet) |
|---|---|---|
| Pozitív: aktív forrás, egy sikeres teszt | ELFOGADVA | – |
| Üres gyerek | ELUTASÍTVA | `test IDs differ … ran 0 of 1` |
| Rossz forrás: v2.0.11 | ELUTASÍTVA | `first-party modules outside the active source` |
| Gyökér `core` átirányító | ELUTASÍTVA | `core package loaded from core/__init__.py` |
| Nincs `core` import | ELUTASÍTVA | `core package loaded from None` |
| Kihagyott teszt | ELUTASÍTVA | `not passed: … ['skip']` |
| Bukó, hibázó, subtest-bukó teszt | ELUTASÍTVA | `['failure']` / `['error']` / `['subtest_failure']` |
| Várt bukás, váratlan siker | ELUTASÍTVA | `['expected_failure']` / `['unexpected_success']` |
| Rossz vagy többletazonosító | ELUTASÍTVA | `test IDs differ` |
| Nem nulla kilépés érvényes rekorddal | ELUTASÍTVA | `child exit code 3` |
| Hiányzó, hibás vagy idegen rekord; importhiba futás előtt | ELUTASÍTVA | `record missing or malformed` / `unexpected child record contract` |
| Időtúllépés (3 s) | ELUTASÍTVA | `child timed out` (a gyerek leállt) |
| A profilváltozó bejutott a gyerekbe | ELUTASÍTVA | `the profile variable reached the child` |
| Írás a munkakönyvtárba | ELUTASÍTVA | `child wrote into its working directory` |

### 3.6 Parancsok és kilépési kódok

| Parancs | Kilépés |
|---|---|
| `python3 -B headless_results/checkpoint_04_fix_r2/probes/f1_repro.py pre --run` (gyerekek: `.venv-dev/bin/python -B -E -c <CHILD> …`) | 0 (a gyerekek 0; a hibák a rekordban) |
| `python3 -B headless_results/checkpoint_04_fix_r2/probes/f1_verify.py` | 0 |
| `cd tests && .venv-dev/bin/python -B -E -m unittest -v test_profile_consistency` | 0, `Ran 1 test`, OK |
| `cd tests && .venv-dev/bin/python -B -E -m unittest -v test_nonplanar_profile_context` | 0, `Ran 1 test`, OK |
| `python3 -B headless_results/checkpoint_04_fix_r2/probes/f1_repro.py post --run` | 0 (mind az 5 forgatókönyv 0 betöltési hibával) |
| `env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B -E headless_results/checkpoint_04_fix_r2/probes/negative_controls.py` | 0, `ALL OK` |

Teljes pipeline- és teljes regressziós futás nem volt (NOT_RUN). Az S5 csak betöltés: modulimport, tesztfuttatás nélkül.

## 4. G2 – a következő lépések előkészítése (egyik sincs megvalósítva)

### 4.1 A négy migrálandó fájl és az egyesített feladat

| Fájl | Teszt | Mi történeti benne | Árnyékfutás az aktívon (ARCH-CLEAN-02) |
|---|---:|---|---|
| `tests/test_reference_plane_slicing.py` (VIS-01) | 9 (`PlaneSystemTest` 2, `SliceTest` 7) | A v2.0.11 szeletelőcsomagot saját néven tölti be | 9/9 OK |
| `tests/test_reference_layer_sequence.py` (VIS-03) | 19 (`PlacementTest` 7, `ValidationTest` 6, `CacheCancelExtrusionTest` 6) | v2.0.11 csomag; `RPS_SHA_VIS01` forráshash-őr | 17/19: a VIS-01 hash-őr és a címkefüggő `sequence_id` tér el |
| `core/learning/test_kin02.py` | 14 (`Configuration` 3, `SolverAgreement` 5, `Attribution` 1, `PipelineStore` 5) | Csak a `PipelineStoreTests`: KIN-02 szkript, v2.0.11 tanulási kód, `34d84e5` referencia, ideiglenes SQLite | Az egységtesztek az aktív `kinematic_reference`-et használják |
| `core/learning/test_fix01.py` | 11 (`EvidenceLevel` 5, `Migration` 1, `Eligibility` 3, `CubeDivergence` 2) | `CubeDivergenceTests.test_ablation_attributes_each_change`: a v2.0.11 gépkönyvtár `copytree`-je, `34d84e5` | – |

**Javaslat: a TEST-STALE-01 és az ARCH-CLEAN-03A egyetlen korlátos feladat legyen (munkanév: TEST-MIGRATE-01), két párhuzamos migráció helyett.** A tartalma:
- **Aktív rész:** a VIS-01/03 aktív megfelelője, valamint a KIN-02 és a FIX-01 egységtesztjei a v2.0.12 forráson, az F1-ben igazolt gyerekmintával.
- **Történeti rész:** külön csoport, külön folyamatban. Ide kerül:
  - a VIS-01 forráshash-őr (`RPS_SHA_VIS01`), változatlanul, történeti kontextusban;
  - a KIN-02 `PipelineStoreTests`;
  - a FIX-01 ablációs teszt.
- **Kihagyás nem lehet csendes:** a `reference_available()` alapú kihagyást külön kell számolni, nem lehet néma PASS.
- **Nincs elvárásmódosítás csak azért, hogy átmenjen.** A `sequence_id` elvárásáról döntened kell (4.2).

### 4.2 A `sequence_id` szerződés független ellenőrzése ([`sequence_identity.json`](../../headless_results/checkpoint_04_fix_r2/sequence_identity.json))

**Módszer:** két friss gyerekfolyamat számolta ki ugyanazt a 14 esetet a v2.0.12 forráson. A vizsgált szerződés (MATH-03, GATE-2; MATH-04 pontos kulcs): `seq-` = a hálóreprezentáció SHA-256-ja, a geometriai beállítások pontos float64-ként és a dőlési korlát; a hívói címke nem része.

| Eset | Szerződés | Mért |
|---|---|---|
| Ugyanaz a háló, `m1` és `m2` címke (builder és `generate_sequence`, rétegazonosítókkal) | AZONOS | AZONOS |
| Más háló (40 és 41 mm-es kocka), azonos címke | ELTÉR | ELTÉR |
| Azonos geometria, fordított lapsorrend (sorrendérzékeny reprezentáció) | ELTÉR | ELTÉR |
| `step` 2 és 2.0 | AZONOS | AZONOS |
| `step` 2.0 és 2.0 + 1e-10 (pontos float64) | ELTÉR | ELTÉR |
| `step` 4, `max_layers` 5, dőléskorlát 45°, mód S0→S1, irány 1→2, dőlés 10→10,5° | ELTÉR | ELTÉR (mind) |
| Extrudálási paraméter (nem szeletelési bemenet) | AZONOS | AZONOS |
| Ismétlés egy folyamaton belül és két külön folyamatban | AZONOS | AZONOS |

- **Eredmény:** 14/14 egyezik a szerződéssel; a két folyamat bitre azonos azonosítókat adott.
- **Ütközés:** a VIS-03 `test_identifiers_are_deterministic` tesztje `len({a, c, d}) == 3`-at vár, ahol `d` csak a címkében tér el. Ez a MATH-03 előtti, címkefüggő viselkedés, és ütközik a dokumentált szerződéssel.
- **Javaslat:** az aktív elvárás kövesse a MATH-03-at, a címkefüggő változat csak történeti kontextusban maradjon. Ez a te döntésed; nem módosítottam.

### 4.3 VERIFY-FIX-01 – a staging-ellenőrző hibái (`headless_results/checkpoint_04/probes/verify_staged.py`)

1. A saját kimeneteket (a `stage_paths.txt` nem jelölt sorait) csak útvonal alapján fogadja el, bájthash nélkül.
2. A hiányzó saját kimenetet nem jelzi, csak a hiányzó jelöltet. Nincs pontos halmazegyenlőség a jelöltek és a saját kimenetek uniójára.
3. A `git show :path` visszatérési kódját nem nézi, így egy git-hiba egy üres tartalom hash-ének látszik.
4. A jelöltlista elavult: a 22:44 előtti állapotot rögzíti. Kimaradnak belőle az ARCH-CLEAN-01/02 kimenetei, ez a feladat, a két tesztfájl új tartalma és a 12 változott fájl új hash-e.
5. Az önhivatkozásra nincs kimondott szabály: a manifest nem tartalmazhatja a saját hash-ét, ezért külön pecsét kell.
6. Nem ellenőrzi a fájlmódot, a szimbolikus linkeket, a törléseket és az átnevezéseket, sem azt, hogy a munkafa a `git add` után is egyezik-e az indexszel.

### 4.4 TEST-HARDEN-01 – futtató és wrapperek ([`wrapper_audit.json`](../../headless_results/checkpoint_04_fix_r2/wrapper_audit.json), [`.csv`](../../headless_results/checkpoint_04_fix_r2/wrapper_audit.csv))

**Az audit a jelenlegi fájlokon történt**, a korábbi darabszámot nem vettem át. 87 tesztfájl, **25 önmagát újraindító wrapper** (23 meglévő + az F1 két új wrappere), valamint 6 egyéb subprocess-használó fájl.

| Őr | Meglévő 23-ból | Az F1 két wrapperében |
|---|---:|---:|
| `-E`, `-B`, visszatérési kód, időkorlát | 23 | 2 |
| Futásszám a betöltőből (`Ran N` ↔ `getTestCaseNames`) | 4 | 2 |
| Kihagyás-ellenőrzés | 1 | 2 |
| Pontos tesztazonosítók, profilváltozó eltávolítása, importgyökér-ellenőrzés, üres munkakönyvtár, gépi rekord | **0** | 2 |
| **Csak kilépési kódot néz** | **19** | 0 |

**A futtatóval (`scripts/run_tests.py`) kapcsolatos teendők:**
- A teljes `os.environ`-t továbbadja, így a `FIVEAXIS_MACHINE_PROFILE` is bejut a csomagokba; a profilkörnyezet ezért nem determinisztikus.
- Nem ismeri az elvárt csomag- és tesztszámokat, a kihagyást nem tekinti hibának, és a nyers naplót nem őrzi meg.

**Javasolt elfogadás:**
- csomagonként elvárt azonosító- és számlista;
- 0 kihagyás;
- zárva hibázó kilépési kódok;
- tényleges importgyökerek naplózva.

**Közös segéd:** csak az F1 negatív kontrolljainak megismétlése után vonható be.

A történeti tesztek önállóan ellenőrizhetők maradjanak.

### 4.5 Hatásmátrix a 11 `.py` fájlra ([`impact.json`](../../headless_results/checkpoint_04_fix_r2/impact.json), [`impact_matrix.csv`](../../headless_results/checkpoint_04_fix_r2/impact_matrix.csv))

**Módszer:**
- A potenciális fogyasztók a frissített ARCH-CLEAN-02 gráf visszafelé bejárásából jönnek. Ez felső becslés: statikus, lusta, megfigyelt, dinamikus és folyamatélek.
- Ezt a szöveges hivatkozásokkal egészítettem ki.
- A régi hash élő rögzítését és a bizonyítékokban való előfordulását külön kerestem.

| Fájl | Érintett tesztek (célzott validálás: NOT_RUN) | Régi hash élő rögzítése |
|---|---|---|
| `fiveaxis_headless.py` | `test_profile_consistency`, `test_headless_profiles`, `test_profile_regressions`; GUI: `test_headless_panel`, `test_machine_profile_gui` (+5 GUI a `MainWindow` révén); `ENTRY:gui`, `ENTRY:headless` | nincs |
| `sphere_fast_calibration.py` | `test_headless_profiles`, `test_profile_regressions`, `test_machine_profile_gui` (QProcess); a GUI 7 | nincs |
| `scripts/task_math_17.py` | Teszt nem futtatja; az M17 `real` parancs | **Az M18, M19 és M20 futtatóban** (2.7) |
| `scripts/task_math_18.py`, `…19.py`, `…20.py` | Teszt nem futtatja (a `test_nonplanar_motion` csak az M19 bizonyíték-JSON-t olvassa) | Az M18-at az M19 és az M20, az M19-et az M20 köti |
| `tests/test_profile_consistency.py` | önmaga (F1: lefutott) | nincs |
| `core/learning/global_route.py` | `test_global_route` | **Az M18, M19 és M20 futtatóban** |
| `core/slicing/reference_layer_sequence.py` | Pipeline 7 (`test_global_route`, `test_model_identity`, `test_nonplanar_layers`, `test_nonplanar_motion`, `test_nonplanar_profile_context`, `test_path_bridge_01b`, `test_slice_cache_identity`); learning 3 (`test_evolve_deposition`, `test_evolve_layer_travel`, `test_path_post`); GUI 7 | nincs |
| `core/ui/reference_plane_preview.py` | GUI 7, köztük `test_main_window_layer_sequence` és `test_main_window_reference_plane_preview` | nincs |
| `core/ui/test_main_window_layer_sequence.py` | önmaga (GUI) | nincs |

- **Bizonyítékokban:** a régi hash-ek 7–34 bizonyítékfájlban fordulnak elő (leltárak, manifestek, riportok). Ezek történeti rekordok, maradnak.
- **Futtatva** ebből a 11 fájlból csak a `test_profile_consistency` (16) és a `test_nonplanar_profile_context` (3) gyerekfutása, valamint az STL-köteg ismétlése.
- **Integrált regresszió:** egyetlen teljes futás a migráció és a megerősítés után, a GUI- és render-csomaggal (mert GUI-forrás változott) és az aktív profilellenőrzésekkel. A korábbi 730/732-es napló történeti, a mostani munkafát nem igazolja.

### 4.6 Megőrzés és adatbázis-őrök

- **Megőrzés:**
  - Mind a 106 v2.0.11 fájl, a gyökér `core` átirányító és a történeti lezárt halmaz a helyén van.
  - Szintén a helyén van a v2.0.10 6 kompatibilitási fájlja és a 124 archívumjelölt.
  - Nem volt mozgatás, tömörítés, törlés, GC, történetátírás vagy adatbázis-karbantartás.
  - Nem futott új generáció, G-kód vagy fizikai minősítés, és az EXFIX-02 sem.
- **Adatbázis:**
  - A `LearningDatabase` csak kifejezett útvonallal nyit kapcsolatot; nincs alapértelmezett útvonala.
  - A két gyerekben betöltődnek SQLite-ot használó modulok (`core.learning` csomag, `boundary_search` stb.), de egyik teszt sem példányosít adatbázist.
  - A KIN-02 történeti része ideiglenes `kin02.sqlite`-ot használ.
  - Az éles 21 GB-os adatbázis stat-ja (méret, mtime, inode) a feladat elején és végén azonos, a `-wal` és a `-shm` fájlé is.
- **Korlát:** a stat nem zárja ki a méret- és mtime-megőrző tartalmi változást. Hash-t szándékosan nem számoltam.

## 5. Történeti kompatibilitási megállapítások

| Tárgy | Történeti kompatibilitás | Helyes viselkedés |
|---|---|---|
| EVOLVE-02A checkpoint (régi motor) | FAIL | PASS: elutasítva `engine_sha256` miatt |
| PATH-POST tárolt stream (régi motor) | FAIL | PASS: `MISMATCH`, csak a motorhash tér el |
| M18–M20 `BOUND_EVIDENCE` | FAIL (9/12, 12/17, 10/17 egyezik) | PASS: változást jeleznek, a kötés nincs átírva |
| VIS-03 `sequence_id` elvárás az aktív forráson | FAIL | A MATH-03 szerződés szerint az aktív viselkedés a helyes; döntés kell |
| VIS-01 forráshash-őr az aktív forráson | FAIL | Szándékosan történeti őr; történeti kontextusban marad |
| Archív headless implicit profillal | Csak explicit `legacy`-vel fut | Az EXFIX-01 „legacy csak név szerint” szabálya |
| A 2.4-es STL-köteg | PASS | A mostani kód bájtra azonosan reprodukálja |

## 6. Következő feladatok (sorrendben; egyik sincs elkezdve)

0. **A te döntéseid:**
   - a 22:44–22:49-es változások jóváhagyása a checkpointhoz;
   - a VIS-03 `sequence_id` elvárása;
   - az M18–M20 kötések kezelése: történetiként maradnak, új tanúsítás csak új bizonyítékkal.
1. **VERIFY-FIX-01 + TEST-HARDEN-01:**
   - a 4.3 és a 4.4 pontjai;
   - a 19 csak kilépési kódot néző wrapper megerősítése;
   - a `run_tests.py` profilkörnyezete és elvárt számai;
   - közös segéd az F1-mintából, negatív kontrollokkal.
2. **TEST-MIGRATE-01** (= TEST-STALE-01 + ARCH-CLEAN-03A): a 4.1 szerint, külön történeti csoporttal.
3. **Célzott validálás és integrált regresszió:**
   - a 4.5 tesztlistája a 11 fájlra, a GUI-val együtt;
   - ezután egyetlen teljes regresszió: pipeline, machine, learning, render, GUI és profilellenőrzések.
4. **CHECKPOINT-04 lezárás:**
   - újraleltár és újragenerált jelöltlista (a 2.4 javaslatai szerint);
   - a javított ellenőrző;
   - commit és tag a jóváhagyásod után;
   - kipróbált visszaállítás.
5. **Utána az ARCH-CLEAN-02 sorrendje:** HIST-ISOLATE-01 → ROOT-SHIM-RETIRE-01 → ARCH-COMPAT-01 (döntés) → HIST-PACKAGE-01 → ARCHIVE-RELOCATE-01. Az EXFIX-02 csak ezek után, külön feladatként.

## 7. Mellékhatások és korlátok

- **pre → post** ([`compare_pre_post.json`](../../headless_results/checkpoint_04_fix_r2/compare_pre_post.json)): a saját mappán és a riporton kívül csak `tests/test_profile_consistency.py` és `tests/test_nonplanar_profile_context.py` változott. Új vagy törölt útvonal nincs.
- **Git:** a HEAD változatlan, az index üres. A tanulási adatbázis stat-ja változatlan.
- **Futások:** minden futás `-B` volt, `.pyc` nem íródott. Az STL-ismétlés és a negatív kontrollok csak a saját mappába vagy ideiglenes mappába írtak.
- **Visszaállítás:** a régi tartalmak visszaállításához a Claude Code saját munkamenet-naplóit és fájl-előzményeit olvastam, csak olvasásra, hash-ellenőrzéssel. Más eszközök naplóit nem olvastam.
- **Ismeretlen:** a 22:44–22:49-es változások szerzője, és az STL-köteg futtatója (nincs a repóban).
- **A wrapper-audit heurisztika:** szöveges mintakeresés a forráson, őrönként kézzel ellenőrizhető.
- **A hatásmátrix felső becslés:** függvényszintű lefedettséget nem mértem.

## 8. Kimenetek ([`manifest.txt`](../../headless_results/checkpoint_04_fix_r2/manifest.txt): SHA-256, méret, útvonal; önmagát nem tartalmazza)

**Próbák** (`probes/`):
- `g0_pin.py`, `reconstruct.py`, `rejection.py`;
- `f1_repro.py`, `f1_verify.py`, `negative_controls.py`;
- `sequence_identity.py`, `wrapper_audit.py`, `impact.py`, `bound_evidence.py`, `stl_rerun.py`;
- `finalize.py`.

**Adatok:**
- `inventory_pre.json`, `inventory_post.json`, `compare_pre_post.json`, `g0_pin.json`;
- `reconstruct.json`, `cp04_reconstructed/`, `diffs/`, `pre_edit/`;
- `rejection.json`, `bound_evidence.json`, `stl_rerun.json`, `stl_rerun/`;
- `f1_repro_pre.json`, `f1_repro_post.json`, `f1_verify.json`;
- `negative_controls.json`, `negative_controls/fixtures/`;
- `sequence_identity.json`, `migration_inventory_raw.json`;
- `wrapper_audit.json`, `wrapper_audit.csv`, `impact.json`, `impact_matrix.csv`;
- `summary.json`, `logs/` (14 nyers napló).

**Módosított tesztfájlok:**
- [`tests/test_profile_consistency.py`](../../tests/test_profile_consistency.py)
- [`tests/test_nonplanar_profile_context.py`](../../tests/test_nonplanar_profile_context.py)
