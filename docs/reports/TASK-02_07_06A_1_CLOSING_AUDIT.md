# TASK-02.7.6A.1 – Rövid záróaudit (forráskóddal)

- **Futás:** `mtq-955a72e14e1052aa4f2c`
- **Dátum:** 2026-11-25
- **Minősítés:** NOT_QUALIFIED
- **Cél:** a TASK-02.7.6B indítása előtt egyetlen, önállóan átadható csomagban legyen meg minden, ami a 02.7.6A.1 eredményeinek ellenőrzéséhez kell:
  - önálló matematikai zárójelentés;
  - a bizonyítás és az újraminősítés **teljes** Python-forrása;
  - a gépkonstansok;
  - a bizonyítékok;
  - a végső regresszió.

A számítás nem futott újra; korábbi eredmény vagy export nem változott.

## 1. Hiány a korábbi exportban

| Elem | Korábbi állapot |
|---|---|
| ChatGPT-zip (`TASK-02_07_06A_1_chatgpt.zip`) | csak dekódolt eredmények (CSV/JSON); jelentés és forráskód nem volt benne |
| Fő archívum (tar.gz) | tartalmazta a mérnöki jelentést és 8 forrásfájlt, de: |
| | – nem volt önálló matematikai jelentés; a bizonyítás a magyar fő jelentés 2–3. fejezetében volt; |
| | – a forráskészlet nem volt teljes: hiányzott a `boundary_search.py` (dobozdistancia), a `head_position_search.py` (partnerek), a gépprofil-betöltés és a profil JSON, valamint a régi 02.7.6A script és a `log_code_01.py`, amelyeket az újraminősítés importál. |

## 2. A csomag tartalma

**Csomag:** `TASK-02_07_06A_1_closing_audit.zip`, a `headless_results/task_02_07_06a_1/closing_audit/<UTC>/` könyvtárban.

| Útvonal | Tartalom |
|---|---|
| `TASK-02_07_06A_1_MATH_PROOF.md` | **önálló matematikai zárójelentés**: modell (M1–M6), lemmák és bizonyítások (L1–L9, T1–T3), numerikus ráhagyások, feltevések (F1, F2), érvényességi tartomány, az 1,05 szerepe, forrásmegfeleltetés |
| `TASK-02_07_06A_1_CLOSING_AUDIT.md` | ez a dokumentum |
| `TASK-02_07_06A_1_REPORT.md` | a teljes mérnöki jelentés |
| `README.md` | olvasási sorrend (angolul, nyelvi modellnek is) |
| `source/…` | a futásidejű lezárás az eredeti repóútvonalakon: 29 Python-modul és -script, a gépprofil JSON, valamint 6 egységteszt-fájl |
| `constants/bed_model.json` | a bizonyítás tényleges gépkonstansai: csuklók, sugarak, a `solve_radial_pose` kotangensei, lemezdoboz, partnerdobozok mind a hat fejpozícióra, rács, tűrések, lökettartomány, modul-hash-ek, beállítások |
| `evidence/` | `audit.json` (SHA-rekonstrukció, pillanatkép, eredményellenőrzés, 1,05-ellenőrzés), a fő export `EXPORT_VERIFICATION.json` fájlja, `results_summary.json`, `violations.csv`, `requalified_331.csv`, `actuator_pockets.csv`, `source_closure.json`, a végső regresszió kilépési kódjai és naplói |
| `CLOSING_AUDIT_VERIFICATION.json` | a csomag önállóságának és teljességének gépi ellenőrzése |
| `manifest.json` | minden fájl tényleges SHA-256-ja és mérete |

## 3. Hogyan igazolt a forrás teljessége

1. **Futásidejű lezárás.**
   - Egy külön folyamat betölti az újraminősítő, az export- és a záróaudit-scriptet a régi segédscriptekkel együtt, majd betölti a `config-v1.2` profilt.
   - Ezután felépíti a `CertifiedMotionChecker`-t, és mindkét szabállyal lefuttat egy teljes V2 élellenőrzést kinematikával együtt (N, 270→275°, 11,5°, 35 mm).
   - Közben audit-hook rögzíti a megnyitott fájlokat; a végén a `sys.modules` adja a betöltött modulokat.
   - Minden betöltött repómodul és megnyitott adatfájl a csomagba kerül. Adatfájl egyetlen egy van: a profil JSON.
2. **Azonosság a repóval.** Minden csomagbeli forrásfájl SHA-256-ja megegyezik a repó fájljáéval (`sources_equal_repository`).
3. **Önállóság.**
   - A csomagot ideiglenes könyvtárba kibontva, a repótól függetlenül futtatja a bizonyítási egységteszteket.
   - Egy próba ellenőrzi, hogy a `core` és a `motion_bound` importja a kibontott csomagból történik.
   - Eredmény: 
  - `test_motion_bound` (munkakönyvtár `source/versions/v2.0.11/source/core/machine`): kilépési kód **0** – Ran 10 tests in 86.480s OK
  - `tests.test_requalify_study`, `tests.test_requalify_export`, `tests.test_logcode` (munkakönyvtár `source`): kilépési kód **0** – Ran 23 tests in 0.624s OK (skipped=3)
  - importok a kibontott csomagból: **igen**
  - a kihagyott tesztek a csomagban nem szereplő nagy adatbázisokat (transitions.sqlite, validation.sqlite) igénylik; a repóban lefutnak (4. fejezet)

## 4. Végső regresszió – a végleges forrásállapoton

Futtatás: `scripts/task_02_07_06a_1_closing_audit.py tests` – minden csoport külön folyamatban (`run_tests.py --suite X`), könyvtár `headless_results/task_02_07_06a_1/closing_audit/tests_20261125T093415Z`.

| Csoport | Teszt | Kilépési kód | Napló |
|---|---|---|---|
| pipeline | Ran 118 tests in 92.050s | **0** | `evidence/final_tests_pipeline.log` |
| machine | Ran 282 tests in 543.583s | **0** | `evidence/final_tests_machine.log` |
| learning | Ran 74 tests in 29.753s | **0** | `evidence/final_tests_learning.log` |
| render | Ran 6 tests in 0.175s | **0** | `evidence/final_tests_render.log` |
| gui | Ran 26 tests in 10.603s | **0** | `evidence/final_tests_gui.log` |

Forrásfa-kivonat a futás előtt és után: `7028d1d4f70a3026…` (111 `.py` fájl) – változatlan: **True**. Sikertelen teszt nincs; a gépi összesítés `evidence/test_exit_codes.json`.

## 5. Újraellenőrzött eredmények (a fő export bizonyítékaiból)

- **A korábbi 331 UNRESOLVED:** mind NO_DETECTED_VIOLATION, mind a négy igazolással (JOINT 165, POSE 166).
- **JOINT_LINEAR:** 10 hézagsértés, 0 aktuátorhatár-sértés, 0 UNRESOLVED.
- **POSE_LINEAR:** 13 hézagsértés, 13 aktuátorhatár-sértés, 0 UNRESOLVED.
- **Ugyanazok az élek:** a sértő élek kulcshalmaza azonos a 02.7.6A-belivel.
- **SHA-eltérés:**
  - a summary a `report` fázis saját késői commitja előtt rögzítette a hash-t;
  - ez bitre rekonstruálva igazolt (`evidence/audit.json → sha_mismatch`);
  - a script javítva.
- **Az 1,05:** a V2 döntési kódjában nem szerepel (`evidence/audit.json → empirical_factor`).
- **A fő archívum** SHA-256-ja most is egyezik a korábban rögzítettel (`bf325b885174a9c0…` = rögzített `bf325b885174a9c0…`).

## 6. Nyitott pontok – a TASK-02.7.6B-hez

- **Két dokumentált, nem bizonyított numerikus feltevés:**
  - F1: libm trigonometria ≤ 10⁻¹⁵;
  - F2: 10⁻⁹ mm mintaráhagyás.
- **A pontosan 5,000 mm-ről induló 330 él** csak a 10⁻⁶ mm-es tűrésszabály szerint megfelelő. Üzemi ráhagyást javaslok.
- **A 02.7.6B-ben a fej és a híd mozog**, ezért:
  - a sarokút-korlátba bele kell számítani a partnersebességet;
  - a szeparálásban y_j(u) dual szám lesz;
  - az élalak-invariancia nem érvényes.
- **A gép fizikai minősítése** továbbra is NOT_QUALIFIED.

**Záróaudit-ítélet:** **PASS** – a forrás teljes és önállóan futtatható, a végső regresszió minden csoportja 0-s kóddal zárt, a fő export sértetlen.
