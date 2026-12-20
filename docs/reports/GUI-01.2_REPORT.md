# GUI-01.2 — Vezérlők rendbetétele és profilkezelés

**Dátum:** 2026-12-09 · **Ág:** `evolve-03` · **Kiinduló HEAD:** `b2f4e15a` · **Commit:** nincs (kérésre)
**Bizonyítékok:** `headless_results/gui_01_2/` (eredeti fájlok, akcióleltár, migráció, képernyőképek, tesztfutások)
**Állapot:** lezárva (2026-12-09): a #42 és #43 jóváhagyva, a `/profiles/` a `.gitignore`-ban (11. fejezet).
**Hatókör:** csak a felület és a profilok tárolása. Gépgeometria, numerikus alapértékek, ujjlenyomat-szemantika, eredményszerződések és a parancssoros headless nem változott. Hardvermozgás nem volt; gyártási alkalmasságot ez a riport nem állít.

## 0. A GUI-01.1 lezárása (registry #41)

A feladat szerint a GUI-01.1 jóvá van hagyva. A #41-es registry-bejegyzést a meglévő szabályok szerint, **minden GUI-01.2 módosítás előtt** véglegesítettem.

- A GUI-01.1 bizonyítékait egy csak olvasó ellenőrző nézte át ([`verify_gui_01_1_evidence.py`](../../headless_results/gui_01_2/registry_41/verify_gui_01_1_evidence.py) → `evidence.json`): **12/12 rendben**. Ellenőrzött dolgok:
  - #41 tartalma, a futási manifeszt (COMPLETED, 167), a registry hash-e és a manifesztben szereplő fájlhashek;
  - a 11 felderített ID, a napló;
  - a forrásfájlok módosítási ideje nem későbbi a futás kezdeténél;
  - 11 képernyőkép, a 29 kulcsos megfeleltetés és a riport megvan.
- Friss újrafuttatás: `--select test_main_window_settings.py` → SUBSET_COMPLETED, 11/11 OK (`registry_41/rerun_settings/`).
- A #41 `reviewed` mezője: `APPROVED: user approval in the GUI-01.2 instruction, 2026-12-09 (…)`, a korábbi `PENDING` szöveg megőrizve (`was: …`).
- Az eredeti fájlok (minden később módosított fájl és a registry) a módosítás előtti állapotban: `headless_results/gui_01_2/pre_change/` + `pre_change_SHA256SUMS`.

## 1. Akcióleltár

A főablak, a Beállítások ablak és az új fejlesztői ablak minden interaktív vezérlőjéhez tartozik egy bejegyzés. A bejegyzés tartalma: döntés, hely, korábbi hely, jel → slot / függőség, indok és forrásbizonyíték. A leltár a [`core/ui/gui_actions.py`](../../versions/v2.0.12/source/core/ui/gui_actions.py) fájlban van.

- **Teljes táblázat** fájl:sor bizonyítékokkal: [`action_inventory.md`](../../headless_results/gui_01_2/action_inventory.md); géppel olvasható változat: `action_inventory.json`. A [`action_inventory.py`](../../headless_results/gui_01_2/action_inventory.py) állítja elő, egy ténylegesen felépített ablakból.
- **Számok:** a felépített ablakban **114** interaktív vezérlő van. A leltár **118** bejegyzést tartalmaz, ebből 28 a Beállítások regiszteréből generált mentett beállítás; a 29. (gépprofil) a saját bejegyzésében szerepel. Döntések: KEEP 90, NEW 12, DEVELOPER 12, MERGE 3, REMOVE_FROM_GUI 1. Hiányzó, kettőzött vagy rossz helyen lévő vezérlő nincs; minden forrásbizonyíték megtalálható. Ítélet: **PASS**.
- **Ellenőrzés:** a `test_main_window_actions` megnézi, hogy minden vezérlő pontosan egyszer szerepel, és ott van, ahol a bejegyzése mondja. A Qt saját alkatrészei (görgetősávok, a spinbox szövegmezője, legördülő lista, táblafejléc, fülsáv) nem számítanak.
- A nem vezérlő jelek és visszahívások (időzítők, háttérszálak, QProcess-ek, nézetjelek, ráhúzás, bezárás, hibanapló) változatlanul megmaradtak (KEEP). Felsorolásuk: a táblázat „Infrastruktúra” része.

| Döntés | Vezérlő | Korábban | Most | Indok / forrás |
|---|---|---|---|---|
| **MERGE** | `import_button` („STL importálása”) | bal sáv · Haladó | — → `stl_button` (felső sáv) | Ugyanazt a `MainWindow.import_stl`-t hívta. A betöltés alatti tiltás most az `stl_button`-on van (`main_window.py` `_start_model_job`). |
| **MERGE** | `quad_restore_button` („Nézetek”) | munkaterület-sáv | — → a nézetpanelek saját ⤢ gombja | `open_reference_plane_preview` → `QuadWorkspace.restore`. A ⤢ ugyanezt végzi (`toggle_maximize`), az API megmaradt. |
| **MERGE** | `profile_selector` | Beállítások → Gép (nevek) | ugyanott, „ID · név” | A régi névlista és a gépprofil-rekordok egy listában. Az elem adata továbbra is a `machine_profiles` név. |
| **REMOVE_FROM_GUI** | `advanced_toggle` („Haladó: …”) | bal sáv | — | Csak egy dobozt nyitott ki. A tartalma átkerült (STL-import: felső sáv, kockateszt: fejlesztői ablak). Funkció nem veszett el. |
| **DEVELOPER** | Kockateszt · élő nézet / gyors mérés / leállítás, Következő minta, Start / Pause / Stop | bal sáv · Haladó | Fejlesztői eszközök → GUI-kockateszt | Kalibrációs eszközök. Ugyanazok a widgetek és jelkapcsolatok, ugyanaz a mozgászár. |
| **DEVELOPER** | Kalibrációs kocka, Gépállapotok generálása, Napló visszajátszása | HEADLESS lap | Fejlesztői eszközök → Headless diagnosztika | Diagnosztikai futások. A kimenet, a leállítás és az eredménymappa a HEADLESS lapon maradt; indításkor a program oda vált. |
| **DEVELOPER** | Gömb STL · gyorskalibráció (+ állapot) | HEADLESS lap | Fejlesztői eszközök → Gömbkalibráció | Kalibrációs eszköz. |
| **KEEP** (bizonytalan) | `update_button`, sík / azimut mező | bal sáv, MAIN | változatlan | Részben fedik egymást, de nem biztos, hogy fölöslegesek, ezért maradtak. |
| **NEW** | „Fejlesztő…”, profiljelvény (felső sáv); gépprofil Új / Duplikálás / Szerkesztés; szeletelési profil sáv (választó, Mentés, Mentés újként, Duplikálás, Átnevezés, Importálás) | — | felső sáv, Beállítások | 3. fejezet. |

A MAIN lap navigációja, léptetése, generálása és exportjai, a HEADLESS lap STL-ellenőrzése, az Eredmények lap, a kézi gépvezérlés, a Klipper-beolvasás és a beállításfájl Betöltés / Mentés / Alapértékek gombja **KEEP**.

A négynézetes munkaterület, az STL-import (gomb és ráhúzás) és minden backend-függvény megmaradt; a CLI változatlan. A meglévő eredmény- és tanulási adatokhoz a program nem nyúlt (`learning_db/`, `geometry_knowledge/` és `headless_results/gui/` a kezdés óta érintetlen).

## 2. Profilok: hely, azonosítók, revíziók

**Profilgyökér** (kanonikus, írható projekt-adatgyökér): `/Users/macbookpro/Downloads/FiveAxis-Slicer/profiles`. Ugyanez a gyökér, amelyet a `main.py`, illetve az aktív forrás `main.py`-ja a főablaknak átad (`MainWindow(profile_root=…)`).

```
profiles/
  machines/000.json, 001.json, …        gépprofil-rekordok (FIVEAXIS_MACHINE_PROFILE_RECORD_V1)
  machines/history/<id>/rNNNN.json      minden mentett revízió, egyszer írva
  slicing/000.json, 001.json, …         szeletelési profilok (FIVEAXIS_SLICING_PROFILE_V1)
  slicing/history/<id>/rNNNN.json
  active_profiles.json                  utoljára választott gép- és szeletelési ID (FIVEAXIS_ACTIVE_PROFILES_V1)
```

A tár modulja [`core/machine/profile_store.py`](../../versions/v2.0.12/source/core/machine/profile_store.py); Qt és numpy nélkül fut.

- **Gépprofil-rekord:**
  - nem tárol geometriát, csak egy meglévő `machine_profiles` nevet (`config-v1.2` vagy `legacy`), nevet és leírást;
  - a betöltést és az érvényesítést mindig a közös `machine_profiles` szolgáltatás végzi (`load_active_profile`, `profile_identity`); párhuzamos feloldó nincs;
  - az `identity_at_save` csak tájékoztató másolat; az aktív azonosítót a program minden aktiváláskor újraszámolja.
- **Beépített rekordok** (védettek: nem menthetők felül, nem nevezhetők át):

  | ID | Név | Mit jelent |
  |---|---|---|
  | gép 000 | config-v1.2 (alapértelmezett) | `config-v1.2` |
  | gép 001 | legacy (régi beépített gép) | a meglévő legacy alias, csak kifejezett választással |
  | szeletelés 000 | Alapértelmezett (program-alapértékek) | értékek nélkül: a program indításkori alapértékei |

  A config ID-k (`mcfg-…`), az ujjlenyomatok és a legacy alias változatlanok. A 000-s gép tárolt azonossága: `mcfg-5fd2239aed36b1a4`, ugyanaz, amit a szolgáltatás ad.
- **Azonosítók:** háromjegyűek; 000 fenntartva. Egy egyszer kiadott ID soha nem kerül újra kiosztásra: a következő ID a fájlok, az előzménymappák és a beépítettek közül a legnagyobbnál eggyel nagyobb.
  - A létrehozás kizárólagos (`os.link`), így két egyidejű létrehozás sem kaphatja ugyanazt az ID-t.
- **Nevek:** típusonként egyediek (kis- és nagybetű, valamint a szóközök nem számítanak).
- **Revízió:**
  - a mentés a betöltött revízióra hivatkozik; ha közben valaki más mentett, a mentés hibát ad;
  - minden revízió előbb az előzménybe kerül (egyszer írva), csak utána cseréli le atomikusan a fő fájlt (ideiglenes fájl → `os.replace`);
  - a rekordban `created_utc`, `saved_utc`, `software_version`, `content_sha256` is szerepel.
- **`active_profiles.json`:**
  - atomikusan íródik;
  - hiányzó fájl = még nincs választás;
  - hibás vagy érvénytelen fájl **látható hiba**: a gép zárolva, a fájl változatlan marad;
  - ha a felhasználó ezután kifejezetten választ, a hibás fájl `active_profiles.json.invalid-<UTC>` néven megmarad, csak ezután íródik az új.
- **Hibás rekordfájl:** nem kerül a listába, és a Gép fülön piros sorként látszik.

## 3. A felület

![Gép fül: gépprofil-rekordok és a szeletelési profil sáv](../../headless_results/gui_01_2/screenshots/after/10_settings_machine.png)

- **Gépprofil** (Beállítások → Gép):
  - **Választó** „ID · név” elemekkel. Az aktív rekord adatai: ID, név, revízió, védettség, `machine_profiles` név és config ID, a választás forrása, a profilgyökér.
  - **Új…**: név + alapprofil, a szolgáltatás érvényesíti.
  - **Duplikálás…**: a másolat megjegyzi, miből készült (`derived_from`).
  - **Szerkesztés…**: új revízió; a beépítetteknél tiltva. Ha az alapprofil megváltozik, a program át is vált rá.
- **Szeletelési profil sáv** (a Beállítások ablak tetején, minden fülön látszik):
  - választó;
  - aktív ID · név · revízió, a hivatkozott gép, és **MÓDOSÍTVA (nincs mentve)**, ha az értékek eltérnek a tárolttól;
  - **Mentés**: kifejezett, új revízió; a 000-nál tiltva;
  - **Mentés újként…**: új profil, és aktív is lesz;
  - **Duplikálás…**: nem lesz aktív;
  - **Átnevezés…**;
  - **Importálás…**: V1 beállításfájlból; nem lesz aktív.
  - Profil választásakor mind a 28 érték egyszerre töltődik, vagy semmi (érvénytelen profilnál semmi sem változik). Mentetlen módosítás esetén a program rákérdez.
- **Felső sáv:**
  - **profiljelvény** két sorban: `Gép: 000 · r1 · config-v1.2 (alapértelmezett)` és `Szeletelés: 002 · r1 · módosítva · fiveaxis-02`. Az ID, a revízió és az állapot elöl van, így szűk ablakban csak a név vége vágódik le; a teljes szöveg a tooltipben;
  - **Fejlesztő…** gomb.
- **Választás és felülbírálás:**

  | Forrás | Mikor győz | Mentődik? |
  |---|---|---|
  | `--profile` / `MainWindow(machine_profile=…)` | mindig | nem |
  | `FIVEAXIS_MACHINE_PROFILE` | ha nincs kifejezett | nem |
  | `active_profiles.json` | ha egyik sincs | — |
  | beépített 000 | ha nincs mentett választás | — |

  - A felülírást a jelvény „felülírva” szöveggel jelzi.
  - Ha egy mentett ID nem létezik (például gép 007 vagy szeletelés 009), az látható hiba, nem csendes visszaesés: a mozgás és a futások zárolva, a címsorban PROFILHIBA. A felhasználó ezután választhat.
  - A GUI-ban tett választás (a már futó gép kifejezett újraválasztása is) azonnal mentődik.

| Előtte | Utána |
|---|---|
| ![előtte](../../headless_results/gui_01_2/screenshots/before/01_main_sidebar_open.png) | ![utána](../../headless_results/gui_01_2/screenshots/after/01_main_sidebar_open.png) |
| ![előtte](../../headless_results/gui_01_2/screenshots/before/03_headless.png) | ![utána](../../headless_results/gui_01_2/screenshots/after/03_headless.png) |

További képek:
- „utána”: a modellnézet, az Eredmények lap, a felső sáv módosítás nélkül és módosítva, a Stratégia fül, a Rétegek fül a `fiveaxis-02` profillal (eredeti és módosított), valamint a fejlesztői ablak: `screenshots/after/`;
- „előtte”: `screenshots/before/`.

A „before” képek egy ideiglenes forrásfán készültek: az aktív forrás + a `pre_change` fájlok + a `config/` csak olvasott másolata. A képek `offscreen` Qt-platformon, a `random-part.stl` modellel készültek; a 3D nézet a matplotlib-tartalékkal rajzol. A félresikerült sorozatok átnevezve megmaradtak: `screenshots/_discarded/`.

![Fejlesztői eszközök](../../headless_results/gui_01_2/screenshots/after/30_developer_dialog.png)

## 4. A meglévő beállításfájlok átvétele

A [`migrate_presets.py`](../../headless_results/gui_01_2/migrate_presets.py) a valódi `profiles/` mappába dolgozott.

- A régi fájlokat csak olvasta: a sha256, a méret és az mtime előtte és utána azonos.
- Az `active_profiles.json`-t nem írta: a választás a tiéd marad.
- Második futtatásra semmit nem hozott létre; a profilfájlok bájtra azonosak.
- Eredmény: **PASS, 16/16** ellenőrzés ([`migration_mapping.md`](../../headless_results/gui_01_2/migration/migration_mapping.md), `migration_mapping.json`, első futás: `migration/run1/`).

| Régi fájl | sha256 | Új szeletelési profil | Gép |
|---|---|---|---|
| `fiveaxis-01.json` | `dff2a42d…` | `profiles/slicing/001.json` · 001 · fiveaxis-01 · r1 | `machine_ref` = 000 · config-v1.2 |
| `fiveaxis-02.json` | `06377d94…` | `profiles/slicing/002.json` · 002 · fiveaxis-02 · r1 | `machine_ref` = 000 · config-v1.2 |

A két fájl két külön szeletelési profil lett, ugyanarra a config-v1.2 gépre hivatkozva.

- **Megfeleltetés:**
  - a 29 kulcsból 28 a `values` alá került, változatlan névvel, értékkel és típussal (például `30` egész marad, nem lesz `30.0`);
  - a `machine_profile` a `machine_ref` alá került (rekord-ID + név);
  - a teljes eredeti dokumentum a `source.document` alá került (sha256-tal, mérettel, eredeti útvonallal, importidővel); hiányzó és ismeretlen kulcs: nincs.
- **Visszaalakítás:** a `settings_document()` tartalomban azonos V1 dokumentumot ad vissza: ugyanazok a kulcsok, ugyanabban a sorrendben, ugyanazokkal az értékekkel és típusokkal. Teszt: `test_the_users_presets_round_trip_without_loss`.
- **A két preset eltérései**, mind megmaradt:

  | Kulcs | fiveaxis-01 | fiveaxis-02 |
  |---|---|---|
  | `sequence_mode` | S0_PLANAR_XY | S2_VARIABLE_TILT |
  | `sequence_step_mm` | 0.2 | 1.0 |
  | `geometry_collect` | false | true |

  Az `s2_preset` mindkettőben `model`.
- **Szemantika:** a profil alkalmazása ugyanazt az all-or-nothing `apply_values` utat használja, mint a régi Betöltés…; a régi Betöltés… / Mentés… gomb is megmaradt.

## 5. Egy gép-pillanatkép: MAIN, HEADLESS, generálás

- **Pillanatkép:** `profile_snapshot()` = a választás (gép- és szeletelési ID, név, revízió, forrás) + a közös szolgáltatás azonossága (`profile_config_id`, `config_sha256`, gép- és világ-ujjlenyomat). Az aktiváláskor egyszer számolódik.
- **MAIN, rétegsorozat:**
  - a generálás és az exportok ugyanebből a pillanatképből kapják a gépet (`profile_identity`);
  - a `gui_state` és a LAYER_VALIDATION egy új, kiegészítő `profile_selection` kulcsot kap, csak a főablakban;
  - a meglévő mezők és jelentésük nem változott.
- **GUI-ból indított HEADLESS:**
  - a futás `--profile <név>` argumentumot kap a pillanatképből;
  - a mappába indulás előtt `gui_profile_selection.json` (pillanatkép + argumentumok), utána `gui_profile_parity.json` kerül;
  - a paritásfájl a futás összegzőjének `machine_profile` azonosságát hasonlítja a pillanatképhez (STL-futásnál a `profile_world_fingerprint`-et, mert a világ-ujjlenyomat ott az STL-t is tartalmazza);
  - eltéréskor az állapotsor HIBA-t mutat, az eredmény a mappában marad;
  - régi eredmény nem kapott új címkét.
- **Parancssoros headless (`fiveaxis_headless.py`):**
  - változatlan és Qt-mentes;
  - nem olvassa a GUI választását;
  - sorrend: `--profile` → környezeti változó → config-v1.2.

## 6. Módosított és új fájlok

| Fájl | Változás |
|---|---|
| `versions/v2.0.12/source/core/machine/profile_store.py` | **új** – profiltár (Qt-mentes) |
| `versions/v2.0.12/source/core/ui/developer_dialog.py` | **új** – fejlesztői ablak |
| `versions/v2.0.12/source/core/ui/gui_actions.py` | **új** – akcióleltár + `interactive_widgets` |
| `versions/v2.0.12/source/core/ui/main_window.py` | +798 / −66 sor: profilok, jelvény, fejlesztői ablak, Haladó-doboz és dupla gombok ki, pillanatkép |
| `versions/v2.0.12/source/core/ui/headless_panel.py` | +99 / −2: kifejezett `--profile`, választás- és paritásfájl |
| `versions/v2.0.12/source/core/ui/reference_plane_preview.py` | +18: `profile_selection` a gui_state-ben és a LAYER_VALIDATION-ben |
| `versions/v2.0.12/source/core/ui/settings_dialog.py` | +29 / −1: `changed` jel, fejléc-hely, `slicing_values()` |
| `main.py`, `versions/v2.0.12/source/main.py` | a profilgyökér átadása |
| `versions/v2.0.12/source/core/machine/test_profile_store.py` | **új**, 15 teszt |
| `versions/v2.0.12/source/core/ui/test_main_window_profiles.py` | **új**, 17 teszt |
| `versions/v2.0.12/source/core/ui/test_main_window_actions.py` | **új**, 12 teszt |
| `test_headless_panel.py`, `test_main_window_settings.py`, `test_main_window_model_jobs.py`, `test_main_window_reference_plane_preview.py` | helyállítások az új elrendezéshez (lásd 7.) |
| `scripts/test_id_registry.json` | #41 APPROVED; új #42, #43 (lezáráskor APPROVED, 10.) |
| `profiles/` (projektgyökér) | **új adat**, a migráció hozta létre; felhasználói adat, a `.gitignore` kizárja (11.) |
| `.gitignore` | +3 sor: `/profiles/` (lezáráskor, 11.) |

## 7. Tesztek

A futások sorban, egyenként mentek a végleges forráson. Egyik forrásfájl sem változott a futások kezdete után. Registry: `9249787e…`. Bizonyítékok: `headless_results/gui_01_2/runs/<név>/` (napló, felderítési és futási rekord, `run_manifest.json`).

| Futás | Parancs (`env -u FIVEAXIS_MACHINE_PROFILE QT_QPA_PLATFORM=offscreen .venv-dev/bin/python -B scripts/run_tests.py …`) | Eredmény |
|---|---|---|
| `gui_full` | `--suite gui` | **COMPLETED: 196/196 OK**, 0 kihagyás (167 régi + 29 új) |
| `render` | `--suite render` (render-füstteszt) | **COMPLETED: 6/6 OK** |
| `machine_profiles` | `--suite machine --select …/test_profile_store.py --select …/test_machine_profiles.py --select …/test_profile_activation.py` | SUBSET_COMPLETED: 58/58 OK (15 új) |
| `pipeline_profiles` | `--suite pipeline --select tests/test_headless_profiles.py --select tests/test_profile_consistency.py --select tests/test_profile_regressions.py --select tests/test_active_source_export.py --select tests/test_export_source.py` | SUBSET_COMPLETED: 49 egyedi teszt OK (34 felső szintű + 16 gyerek) |
| `learning_fast_cube` | `--suite learning --select versions/v2.0.12/source/core/learning/test_fast_cube.py` (a valódi főablak gyors kockamérése) | SUBSET_COMPLETED: 20/20 OK |

A SUBSET_COMPLETED futások csak a kiválasztott fájlokat jelentik, nem csomageredményt. Teljes projekt-regresszió nem futott: a közös backend nem változott, a `profile_store` új modul, amelyet csak a GUI használ.

Egy elrontott hívás: a `machine_profiles` első próbája rossz `--select` útvonalat kapott (fájlnév a repó-relatív útvonal helyett), és a futtató indítás előtt elutasította. Teszt nem futott; a napló `runs/machine_profiles.bad_select_args.log` néven megmaradt.

**Mit ellenőriznek az új tesztek:**

- `test_profile_store` (15):
  - beépítettek egyszeri írása;
  - a gép-rekord csak nevet tárol;
  - Qt- és numpy-mentes betöltés külön folyamatban;
  - ID-k egyszeri kiadása (törlés után sem újra), egyedi nevek, revíziók és előzmények;
  - védett beépítettek;
  - hiányzó, olvashatatlan és érvénytelen fájlok;
  - sikertelen csere után a régi fájl marad; létrehozás soha nem ír felül (párhuzamos ID-verseny is);
  - `active_profiles.json` oda-vissza, hibás fájlok, és a hibás fájl megőrzése új választáskor;
  - a két valódi preset veszteség nélkül, ismeretlen és hiányzó kulcsok, más fájltípus elutasítása.
- `test_main_window_profiles` (17):
  - első indulás, tár nélküli ablak;
  - újraindítás utáni visszaállás;
  - hiányzó gép 007, hiányzó szeletelés 009, érvénytelen profil (mindent vagy semmit), hibás választásfájl, hibás rekordfájl;
  - kifejezett és környezeti felülbírálás (nem mentődik);
  - a CLI headless nem olvassa a GUI választását és Qt-mentes;
  - a beépítettek védelme;
  - gép-rekord létrehozása, duplikálása, szerkesztése (ismeretlen alap elutasítva);
  - szeletelési profil mentés újként, mentés, átnevezés, duplikálás;
  - a két preset importja és mind a 29 érték alkalmazása;
  - MAIN, preview `gui_state` és egy valódi GUI-headless generálás (3 állapot) ugyanazzal a pillanatképpel (paritás MATCH, választásfájl);
  - másik géppel futott eredmény jelzése és megtartása;
  - paritás mindhárom összegző-fajtán.
- `test_main_window_actions` (12):
  - leltár-lefedettség, hely, döntések, a 29 beállítás, a forrásbizonyítékok;
  - fejlesztői ablak: rejtve indul, a mozgászár a régi;
  - a „Kockabeállítások…” gomb a Stratégia fület nyitja;
  - az onnan indított generálás a HEADLESS lapra vált;
  - megtartott funkciók: egyetlen STL-gomb valódi betöltéssel, ⤢ maximalizálás és visszaállítás minden panelen, lapok, beállítások, kézi vezérlés.
- **Régi tesztek, csak helyállítás** (az állítás erőssége nem csökkent, a megszűnt elemek hiányát külön teszt ellenőrzi):

  | Teszt | Régi állítás | Új állítás |
  |---|---|---|
  | `test_headless_panel.test_simplified_sidebar` | a futásgombok és a gömb a panelen; a Haladó dobozban az import és a kockateszt | az STL-ellenőrzés a panelen, a többi a fejlesztői ablak csoportjaiban; `advanced_box`, `advanced_toggle`, `import_button` nem létezik; a fejlesztői ablak rejtve indul és a gombbal nyílik |
  | `test_main_window_settings.test_left_bar_is_manual_machine_control_only` | `advanced_box` a bal sávban | a kockateszt nincs a bal sávban, az `advanced_box` nem létezik |
  | `test_main_window_model_jobs.test_cancel_of_a_stuck_load_is_bounded` | `import_button` újra engedélyezve | `stl_button` újra engedélyezve |
  | `test_main_window_reference_plane_preview.test_no_separate_window` | `quad_restore_button` kattintás | a panel ⤢ gombja maximalizál, majd visszaállít; nem nyílik új ablak |

- A `test_headless_panel` valódi futásai (kalibráció, generálás, STL, napló-visszajátszás legacy géppel) mind „Kész” állapottal zárultak. Paritáseltérésnél HIBA lenne, így ezek mind a négy módban közvetve a paritást is ellenőrzik.

## 8. Javítások menet közben

- **Futó gép kifejezett újraválasztása:** a már futó 000-s gép újraválasztása nem változtatta a forrást „gui”-ra, és nem mentődött (a pillanatkép-teszt mutatta ki). Most kifejezett választásnak számít, és mentődik. A javítás a forrásban történt, nem a tesztben.
- **Hibás választásfájl felülírása:** egy kifejezett választás nyom nélkül felülírta volna a hibás `active_profiles.json`-t. Most előbb `.invalid-<UTC>` néven megmarad.
- **Levágott jelvény:** a profiljelvény a felső sávban levágta a revíziót. Most az ID, a revízió és az állapot elöl van (lásd 3.).

## 9. Nyitott kérdések, korlátok

1. **Gépprofil-rekord csak meglévő gépre hivatkozhat** (`config-v1.2` vagy `legacy`). Új gépgeometria a GUI-ból nem hozható létre; a feladat ezt nem kérte, és tiltja a geometria változtatását.
   - Egy új rekord tehát elnevezett hivatkozás, leírással.
   - Két rekord ugyanarra a gépre ugyanazt az azonosságot és ujjlenyomatot adja.
2. **A 000-s szeletelési profil nem tárol értéket:** a program mindenkori indításkori alapértékeit jelenti. Ha egy későbbi verzió alapértéke változik, a 000 követi; a mentett profilok nem.
3. **A beépített gép-rekord egyszer íródik.** Ha egy későbbi verzióban a config-v1.2 ujjlenyomata változna, a `000.json` `identity_at_save` mezője a régit mutatná.
   - Ez csak tájékoztató adat: aktiváláskor mindig a szolgáltatás friss azonossága számít, és a paritás is azzal hasonlít.
   - Eltérés esetén figyelmeztetés nincs.
4. **A szeletelési profil `machine_ref`-je nem vált gépet.** Ha a profil más gépre hivatkozik, mint az aktív, a sáv narancs megjegyzést mutat (szándékos: a gépet a felhasználó választja). Tárolt `machine_ref` nélküli profil bármely géphez jó.
5. **A régi „Betöltés… / Mentés…” (V1 fájl) megmaradt** a profilok mellett. A Betöltés az értékeket a profil módosításaként tölti be (MÓDOSÍTVA), nem hoz létre profilt; erre az Importálás… való.
6. **A paritás a futás után dől el.** Ha eltér, a futás eredménye megmarad, és HIBA jelzést kap. A futás előtt az eltérés elvileg kizárt, mert a GUI kifejezetten átadja a `--profile`-t.
7. ~~**A `profiles/` mappa** nincs verziókezelés alatt, és nincs `.gitignore`-ban sem.~~ **Eldöntve:** felhasználói adat; a lezáráskor a `.gitignore`-ba került (`/profiles/`, 11.).
8. **Képek:** offscreen platformon, matplotlib-tartalékkal; a valódi ablakban a gépnézet OpenGL. Egy 1400 px-nél keskenyebb ablakban a jelvény a név végét levágja (a tooltip teljes).
9. **Teljes projekt-regresszió nem futott**, a 7. fejezet indoklása szerint.

## 10. Registry-állapot

| # | Feladat | Hatókör | ID-k | Állapot |
|---|---|---|---|---|
| 41 | GUI-01.1 | suite:gui | 11 | **APPROVED** (a GUI-01.2 utasítás alapján, ellenőrzött bizonyítékkal) |
| 42 | GUI-01.2 | suite:machine | 15 (`test_profile_store`) | **APPROVED** (lezárási utasítás, 2026-12-09) |
| 43 | GUI-01.2 | suite:gui | 29 (`test_main_window_profiles` 17 + `test_main_window_actions` 12) | **APPROVED** (lezárási utasítás, 2026-12-09) |

- A registry sha256-ja most `1817d972620273564c27f3ae2f84cfa09e2d6fd9753fcd5defa752ae2a4dbcc7`. Előzmények:
  - `c6586172…`: eredeti;
  - `accd8d1a…`: a #41 jóváhagyása után;
  - `9249787e…`: a #42 és #43 felvétele után, PENDING állapotban; a 7. fejezet futásai ezzel mentek;
  - `1817d972…`: a #42 és #43 jóváhagyása után.
- A jóváhagyás csak a `reviewed` mezőt írta át. Az ID-k, a csomaglisták és a befagyasztott alapállapot nem változtak; a korábbi `PENDING` szöveg megmaradt (`was: …`).
- A `child_protocol.load_registry` érvényesnek fogadja: minden hatókör a befagyasztott alapállapotra vezethető vissza.
- Csomagméretek: gui 196, machine 340, a többi változatlan.
- Az új ID-k a futtató saját felderítéséből (`--discover-only`) származnak.
- Lezáráskor a futtató mind a hat csomagot felderítette (`--discover-only`, teszt nem futott). Mindegyik **DISCOVERED**, a felderített ID-k pontosan egyeznek a registryvel: pipeline 162, machine 340, learning 133, render 6, gui 196, harness 124.
- Nyitott (PENDING) bejegyzés nincs. Az egyetlen nem APPROVED bejegyzés a #15: ez **AUTHORIZED**, egy korábbi döntés alapján (CHECKPOINT-04, 2026-12-03).

## 11. Lezárás (2026-12-09)

Az utasítás: a #42 és #43 jóváhagyása, a `/profiles/` felvétele a `.gitignore`-ba, a profilok és az előzmények megőrzése, a registry ellenőrzése és a riport frissítése. Algoritmus nem változott.

Bizonyítékok: `headless_results/gui_01_2/finalize/`.

| Lépés | Eredmény |
|---|---|
| Előtte-mentés | a registry (`9249787e…`), a `.gitignore` (`7c13862b…`) és a riport (`5ee3e244…`) a `finalize/pre_change/` mappában, hash-listával (`pre_change_SHA256SUMS`) |
| #42, #43 jóváhagyása | `reviewed` → `APPROVED: user approval in the GUI-01.2 finalisation instruction, 2026-12-09 (…)`; más mező nem változott |
| Registry-ellenőrzés | a `child_protocol.load_registry` érvényesnek fogadja; `run_tests.py --discover-only`: mind a hat csomag DISCOVERED, pontosan a registry ID-ivel (`finalize/discover_all/`, `discover_all.log`) |
| `.gitignore` | `/profiles/` (csak a gyökérbeli mappa) + kétsoros megjegyzés. A `git check-ignore` a rekordokra, az előzményekre és az `active_profiles.json`-ra a 18. sort mutatja; a forrásbeli `profile_store.py` nincs kizárva; a `profiles/` alatt nincs követett fájl |
| Profilok megőrzése | a 10 profilfájl (gép 000–001, szeletelés 000–002, mindegyik `history/<id>/r0001.json` előzménye) sha256-ja a lezárás előtt és után azonos, és egyezik a migráció utáni állapottal (`finalize/profiles_before.sha256`, `profiles_after.sha256`). Az `active_profiles.json` továbbra sincs létrehozva. A `fiveaxis-01.json` és `fiveaxis-02.json` érintetlen |

A tesztfutások (7. fejezet) a lezárás előtti forráson és registryn mentek. A lezárás forrást nem módosított, ezért nem kellett újrafuttatni őket.

Commit nem készült. A következő feladat nem kezdődött el.
