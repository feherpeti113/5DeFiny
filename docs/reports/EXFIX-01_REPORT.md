# EXFIX-01 · Aktív gépprofil-konzisztencia

**Dátum** 2026. november 30.  
**Alap** FiveAxis v2.0.12, `evolve-03`, HEAD `a964bdf` és a nem commitolt munkafa.  
**Hivatkozás** [EXMATH-00](EXMATH-00_REPORT.md), [konfliktustábla](EXMATH-00_CONFLICTS.csv), [paraméterleltár](EXMATH-00_PARAMETERS.csv)  
**Bizonyítékok** [`headless_results/exfix_01/`](../../headless_results/exfix_01/)  
**Záró ellenőrzés és STL-naplók** A 13–14. szakasz rögzíti a további módosítások utáni eredményeket.

## Eredmény

A gépprofil kiválasztása az aktív forrás minden belépési pontján egyetlen szabályt követ:

1. kifejezett választás,
2. a `FIVEAXIS_MACHINE_PROFILE` környezeti változó,
3. `config-v1.2`.

Ez a sorrend érvényes a GUI-ban, a headless futtatóban, a gömbszkriptben, a Motion5D-ben és az M18–M20 láncban. A `legacy` profil csak néven kérve használható. Ismeretlen, üres vagy rossz típusú név `ProfileError`-t ad, más profilra nincs visszaesés.

Az öt Z-mennyiség (aktuátor-, asztalfelület-világ-, modell lokális Z, fúvókareferencia, csukló–asztal eltolás) külön, elnevezett szerződést kapott, és bekerült minden profiljelentésbe. Az új matematikai eredmények hordozzák a tényleges profilazonosítót és a konfigurációs ujjlenyomatot. Az M20 elutasítja a más profilon készült M18/M19 bizonyítékot.

A config-v1.2 és mindkét profil ujjlenyomata változatlan. A Motion5D geometriai alapkapuja változatlanul átmegy, és változtatott geometriát továbbra is blokkol.

Célzott futás: **14 futás, 248 teszteredmény, mind OK, 0 kihagyás**. Benne vannak az M18–M20 gyermektesztek közvetlenül is (16 + 21 + 13), és a 86 tesztes offscreen GUI-csomag. A tanulási adatbázis érintetlen. Nincs stage, commit vagy tag. A fizikai minősítés továbbra is `NOT_QUALIFIED`, a vezérlőn való végrehajtás `NOT_ESTABLISHED`.

## 1. Előtte és utána

A feladat kezdetekor (16:34) a munkafában már volt egy félbehagyott, nem commitolt módosítás 15:43-ról, a szerzője nincs rögzítve. Öt követett fájlt érintett (`machine_profiles.py`, `motion_5d.py`, `main_window.py`, `test_headless_profiles.py`, `test_profile_regressions.py`), és létrehozta a `test_nonplanar_profile_context.py` fájlt. Ezt nem dobtam el: átnéztem, megtartottam és befejeztem. Az előállapotot hash-sel és másolattal rögzítettem: [state_pre.txt](../../headless_results/exfix_01/state_pre.txt), [pre_worktree/](../../headless_results/exfix_01/pre_worktree/).

A követetlen M18–M20 modulok előállapotát a cserék visszafordításával rekonstruáltam. Mindhárom bitre egyezik a SOURCE-FIX-01 `manifest_final` SHA-jával: [reconstruct_pre.py](../../headless_results/exfix_01/probes/reconstruct_pre.py).

| Belépési pont | HEAD `a964bdf` | Munkafa EXFIX-01 előtt | EXFIX-01 után |
|---|---|---|---|
| Szabály (`resolve_profile_name`) | `explicit or env or legacy` | explicit → env → `config-v1.2` | ugyanez, plusz forrás (`explicit`/`environment`/`default`). Az üres név nem esik vissza. |
| GUI indítás, nincs kérés | `legacy` | **összeomlik**: `TypeError: … 'profile_identity'` | `config-v1.2` |
| GUI érvénytelen profillal | `legacy` csak megjelenítésre, mozgás tiltva | összeomlik (ugyanaz) | nincs profil, nincs ütközési világ, mozgás és headless tiltva, `PROFILHIBA` |
| Headless / gömbszkript | `legacy` | `config-v1.2`, a súgó még „legacy” | `config-v1.2`, a súgó és a verziócímke helyes |
| Headless összesítő JSON | csak profilnév | csak profilnév | teljes azonosító, ujjlenyomatok, határok, koordináta-szerződés |
| `Motion5DEngine()` / `engine_for()` | fixen `config-v1.2`, a környezetet figyelmen kívül hagyja | közös szabály | közös szabály; legacy-re `ProfileError` |
| M18 dőléskorlát | fixen 30° | fixen 30°; `machine_profile` paraméter nincs | a kiválasztott profilé (v1.2: 30°, legacy: 45°); explicit érték csak szűkíthet |
| M18/M19 eredmény | nincs profilazonosító | nincs | `machine_identity` minden sorozaton, rétegen és lerakási modellen |
| M20 | nem nézi az M18/M19 profilját | nem nézi | `MODEL_MACHINE_PROFILE_MISMATCH`, ha a profil idegen vagy hiányzik |

A futási próba ugyanazzal a szkripttel készült előtte és utána: [state_probe_pre.json](../../headless_results/exfix_01/state_probe_pre.json), [state_probe_post.json](../../headless_results/exfix_01/state_probe_post.json).

## 2. A tényleges profilfeloldás

| Hely | Feloldás |
|---|---|
| Gyökér [`main.py`](../../main.py#L22), [`versions/v2.0.12/source/main.py`](../../versions/v2.0.12/source/main.py#L11) | `MainWindow()` profil nélkül → közös szabály |
| [`machine_profiles.py`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L341) | `resolve_profile_selection` → `load_profile` / `load_active_profile` → `validate_profile`. Könyvtári hívóknak: `select_profile` (név, `None` vagy `MachineProfile`). |
| [`MainWindow`](../../versions/v2.0.12/source/core/ui/main_window.py#L66) | Induláskor a közös szabály. A választó `set_machine_profile(name)`-ot hív. Sikertelen váltásnál az aktív profil marad. |
| [`headless_panel.py`](../../versions/v2.0.12/source/core/ui/headless_panel.py#L165) | Az aktív GUI-profil nevét kifejezett `--profile`-ként adja át az alfolyamatnak, így a GUI és a headless mindig egyezik. |
| [`fiveaxis_headless.py`](../../fiveaxis_headless.py#L189) | `ProfileBackend` → a projekt `machine_profiles` szabálya. Profilrendszer nélküli régi kiadásnál a `legacy` az egyetlen gép. |
| [`sphere_fast_calibration.py`](../../sphere_fast_calibration.py#L88) | Ugyanez a backend |
| [`motion_5d.py`](../../versions/v2.0.12/source/core/machine/motion_5d.py#L1222) | `engine_for(None)` és `Motion5DEngine(None)` a közös szabályt követi, utána jön a geometriai alapkapu. |
| M17 | A `real` parancs a közös Motion5D-feloldást használja és a betöltött motort adja át a `SeamProblem`-nak. [M17](../../scripts/task_math_17.py#L165) |
| M18–M20 futtatók | Az `evidence` parancsok és az M20 `audit` az argumentum → környezet → alapértelmezés sorrendet követik. Az M20 minden bemeneti rétegsorozatnak a tényleges motorprofilját adja át. [M18](../../scripts/task_math_18.py#L354), [M19](../../scripts/task_math_19.py#L302), [M20](../../scripts/task_math_20.py#L331) |
| PATH-BRIDGE, EVOLVE-03 | `PROFILE = mp.CONFIG_V1_2` kifejezetten, változatlan |

## 3. Módosított aktív fájlok

Jelmagyarázat: **P** = a 15:43-as előzetes módosítás, átnézve és változatlanul megtartva; **E** = EXFIX-01; **PE** = mindkettő; **N** = új. A SHA-k (HEAD, előtte, utána): [manifest_final.txt](../../headless_results/exfix_01/manifest_final.txt).

| Fájl | Eredet | Változás |
|---|---|---|
| [`machine_profiles.py`](../../versions/v2.0.12/source/core/machine/machine_profiles.py) | PE | P: `DEFAULT_PROFILE = config-v1.2`, a közös szabály, `profile_identity`/`profile_report(world=)`. E: [`resolve_profile_selection`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L341), [`select_profile`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L363), ismeretlen név → `ProfileError`, [`plate_frame`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L419), [`coordinate_frames`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L463), `coordinate_frames` a `profile_report`-ban |
| [`motion_5d.py`](../../versions/v2.0.12/source/core/machine/motion_5d.py#L1222) | P | `engine_for(None)` és `Motion5DEngine(None)` → közös szabály. A kapu nem változott. |
| [`main_window.py`](../../versions/v2.0.12/source/core/ui/main_window.py#L64) | P | Érvénytelen induló profil: nincs `legacy` helyettesítés, a választó elérhető marad. Profilazonosító a kalibrációs naplóeseményekben és az előnézetnek. |
| [`reference_plane_preview.py`](../../versions/v2.0.12/source/core/ui/reference_plane_preview.py#L111) | E | `profile_identity` paraméter (ez okozta a GUI-összeomlást). Az exportban `machine_profile_identity`, a gépi keret leírása profilfüggő. |
| [`nonplanar_layers.py`](../../versions/v2.0.12/source/core/slicing/nonplanar_layers.py#L1131) (M18) | E | `machine_context`. A `build_sequence(machine_profile=…)` a profil dőléskorlátját használja; az ennél nagyobb explicit kérés `TILT_ABOVE_LIMIT`. `machine_identity` a sorozaton és a rétegeken. |
| [`nonplanar_deposition.py`](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L772) (M19) | E | `DepositionModel.machine_identity` a hash-elt identitáson kívül, így a `plan_id` és a `content_sha256` bitre azonos marad. |
| [`nonplanar_motion.py`](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L179) (M20) | E | `verify_machine_profile`: az azonosítókulcsok és a dőléskorlát egyezése a motorral, a contractban is rögzítve. |
| [`fiveaxis_headless.py`](../../fiveaxis_headless.py#L956) | E | `--profile` súgó, a profilrendszer nélküli visszaesés leírása, `machine_profile_identity` az összesítő JSON-ban |
| [`sphere_fast_calibration.py`](../../sphere_fast_calibration.py#L155) | E | Súgó. Az összesítő `version` mezője a futó háttér verziója; korábban fixen `'2.0.11'` volt. |
| [`README.md`](../../README.md#L10) | E | A kiválasztási szabály és a környezeti változó dokumentálva |

Nem változott: a config JSON, `kinematics.py`, `machine_config.py`, `collision.py`, `path_point_evaluator.py`, a Klipper-modulok és a tanulási adatbázis. A [close_checks.json](../../headless_results/exfix_01/close_checks.json) hash-őrei ezt rögzítik.

## 4. Koordináta-szerződés (`EXFIX_01_COORDINATE_FRAMES_V1`)

A kódban eddig is minden adat megvolt, de a „world” szó két ellentétes Z-irányú keretet jelölt: a `kinematics.py`-ban a +Z felfelé, a configban a +Z lefelé mutat. A szerződés ezeket megnevezi. A [`plate_frame`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L419) friss gépen számol, és a profilt nem mozgatja. A [`coordinate_frames`](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L463) minden `profile_report`-ban megjelenik: GUI, headless, gömb.

| Mennyiség | Definíció | config-v1.2 | legacy |
|---|---|---|---|
| **Aktuátor Z** (q, Z1–Z3) | A gömbcsukló-középpont Z-je, lefelé pozitív, a fúvókacsúcs világ-Z-jéhez mérve. A gépkeretben: z_csukló = −q. | 7…300 mm, home 20 mm | −50…300 mm, home 0 mm |
| **Gépkeret** | X, Y = CoreXY; +Z felfelé; Z = 0 a fúvókacsúcs síkja. A `kinematics.py` „world” pontjai ebben a keretben vannak. | XY 0…420 mm | XY 0…400 mm |
| **Asztalfelület világ-Z** | Konfigurációs világ, +Z lefelé: z_világ = z_csúcs,világ − z_gép | home: 0 mm (= csúcs); q=7 → −13 mm; q=300 → 280 mm | nincs konfigurációs világ (`None`) |
| **Modell lokális Z** | Asztal-lokális keret: origó az asztalfelület középpontja, Z = 0 a felület, +Z az asztalnormális | 400 × 400 mm lap | 400 × 400 mm lap |
| **Fúvókareferencia** | TCP = fúvókacsúcs; gép-Z 0, világ-Z `nozzle_tip_world_z_mm` | 0 mm, `DERIVED` (naplóból) | gép-Z 0 |
| **Csukló → asztalfelület eltolás** | `plate_top_above_joints_mm` az asztalnormális mentén. A gép-Z vetülete offset · cos(dőlés), tehát nem állandó világ-Z eltolás. | 20 mm (`VALIDATED` mező) | 0 mm |

A tesztek számszerűen igazolják:

- **Home:** q = 20 mellett a csuklók gép-Z-je −20, világ-Z-je 20; az asztalfelület gép-Z-je 0, világ-Z-je 0, azaz pontosan a csúcson.
- **Dőlés:** ±10°-nál mindhárom csukló pontosan 20 mm-re van az asztalfelülettől a normális mentén, a gép-Z vetület 20·cos 10° = 19,696 mm.
- **Tükrözés:** az azimut 0° és 180° egymás tükörképe; a lejtőirányú oldal a világ-Z-ben nő.
- **Dőléshatár:** a 31° elutasítva, mert 30° kikényszerített.
- **Körút:** a modell → gép → világ → gép → modell út 5 ponton, 5 pózon, mindkét profilon 1e-9 mm-en belül visszaadja a pontokat.
- **Síkon fekvés:** a Z = 0 lokális pontok a gépkeretbeli asztalsíkon vannak.

## 5. A config-v1.2 ellenőrzött értékei (nem módosítva)

A config SHA-256 változatlan: `2247aacd…c668` = `m5.EXPECTED_CONFIG_SHA256`.

| Érték | Elvárt | Config | Felépített gép |
|---|---|---|---|
| XY munkatér | 0–420 mm | `corexy.x/y_limits_mm` [0, 420] | `workspace_x/y` (0, 420) |
| Asztal | 400 × 400 mm | `bed.size_mm` 400 × 400 | `platform_width/depth` 400 × 400 |
| Aktuátorok | 7–300 mm | `z_actuators.limits_mm` 7 / 300 | `actuator_limits` (7, 300) |
| Home aktuátor | 20 mm | `home_actuator_mm` = 0 − 0 + 20 = 20 | `fresh_machine().bed.motors` (20, 20, 20) |
| Gömbcsukló-eltolás | 20 mm | `plate_top_above_ball_joint_center_mm` 20 | `plate_top_above_joints_mm` 20 |
| Max. dőlés | 30° | (beépített a profilépítőben) | 30°, kikényszerítve |
| Világ Z | lefelé pozitív | `z_down` igaz | `model_to_world`: z_világ = −z_gép |
| Híd | X irányban átível, Y-ban mozog, 420 mm, közép 210 mm, fej −10 mm | `gantry` | `machine.beam` (x, y, 420, 210, −10, fej 0…420) |

Teszt: `ConfigValuesTests` a [test_profile_consistency.py](../../tests/test_profile_consistency.py) fájlban. A Motion5D alapkapu ugyanezeket külön is ellenőrzi.

## 6. Profilazonosító az eredményekben

| Eredmény | Mező |
|---|---|
| Headless futás- és összesítő JSON, gömb összesítő | `machine_profile` = `profile_report`: név, `profile_config_id`, `config_sha256`, gép- és világ-ujjlenyomat, határok, `coordinate_frames`. Az összesítőben most már `machine_profile_identity` is. |
| GUI naplóesemények (profilaktiválás, kalibráció indítása/mintái/vége) | `profile_identity` + határok |
| GUI referenciaszelet-export | `machine_profile_identity` a geometriai és validációs JSON-ban, profil- és ujjlenyomat-oszlopok a rétegmetrikák CSV-jében |
| M17 gépvalidált útvonal | `machine_identity` a `RouteProblem` eredményében és a futtató JSON-jában |
| M18 sorozat és réteg, M19 lerakási modell | `machine_identity` = `profile_identity` + `max_tilt_deg`, `max_tilt_enforced` |
| M20 | `identity.machine` (motorazonosító); a bemenet profilját a kapu ellenőrzi |
| Motion5D szegmens | profil, gép-ujjlenyomat, config SHA, regiszter-ujjlenyomat; eltérésre `PROFILE_MISMATCH` (meglévő) |

Az M18 `sequence_id`-je és az M19 `plan_id`/`content_sha256` szándékosan nem tartalmazza az azonosítót. Az alapértelmezett úton ezek így bitre azonosak maradnak a korábbi bizonyítékkal; az M20 a mentett M19 tórusz-alapvonalat ellenőrzi. A profilfüggő bemenet, a dőléskorlát, eddig is benne volt a `sequence_id`-ben.

## 7. Érintett paraméterrekordok

| Rekord (EXMATH-00) | Előtte | Utána |
|---|---|---|
| `PROFILE_DEFAULT` | `legacy`, `CONFLICT` | `config-v1.2`, egységes; a forrás a `resolve_profile_selection` |
| `M18_TILT_LIMIT` | 30, `DUPLICATE` | a kiválasztott profilé (v1.2: 30, legacy: 45); explicit érték csak szűkíthet |
| `M5_ENVELOPE_ID` | `config-v1.2`, `CONFLICT` | változatlan kapu. Az alapértelmezés most egyezik vele, ezért nincs többé ellentmondás. |
| `V12_TIP_WORLD_Z` | 0, `UNVERIFIED` | változatlan érték, most elnevezett fúvókareferencia; továbbra is `DERIVED` |
| `V12_BED_JOINT_OFFSET`, `V12_HOME_Z`, `V12_BED_TOP`, `V12_WORLD_Z_SIGN`, `V12_Z_REFERENCE` | adat | változatlan érték, explicit szerződésben és tesztben |
| `V12_X_LIMIT`, `V12_Y_LIMIT`, `V12_Z_MIN`, `V12_Z_MAX`, `V12_TILT_MAX`, `V12_ENFORCE_TILT`, `V12_GANTRY_*`, `V12_BED_CX/CY` | adat | ellenőrizve, változatlan |
| `LEGACY_*` (határok, home, eltolás, dőlés) | alapértelmezés | csak explicit választással; értékek és ujjlenyomat változatlan |
| `M5_FIXED_Z_LIMIT`, `M5_FIXED_TILT` | kapu | változatlan, tesztelve |

## 8. Konfliktusok

| ID | Állapot | Indoklás |
|---|---|---|
| **C01** profilnév és futási alapértelmezés | **FELOLDVA** | Egy szabály, egy alapértelmezés (`config-v1.2`) a GUI-ban, a headlessben, a gömbben, a Motion5D-ben és az M18-ban. Dokumentált környezeti változó, nincs visszaesés. Az eredményekben azonosító. |
| **C02** profilfüggő geometria | **KEZELVE, megmarad** | A két névleges gép szándékosan eltér. Új: minden eredmény azonosítót visz, és a keresztbe használat ki van zárva (kiértékelő-kulcs, Motion5D-szegmens, M20-kapu, külön headless/gömb mappák). Fizikai illeszkedés `UNVERIFIED`. |
| **C03** Z-max források | **ellenőrizve, megmarad** | 300 a `kinematics`-ben, a JSON-ban, az 5D-kapuban és a referenciában, egybehangzóan. A 400 mm-es emelés tiltott (H02). |
| **C04** 400 × 400 asztal és munkatér | **ellenőrizve, megmarad** | A v1.2 külön kezeli (asztal 400, XY 420). A legacy közös konstansa nem változhat (tilos asztalt csökkenteni). |
| **C05** híd tengelye | **részben feloldva** | Az aktív forrás docstringje helyes (X-ben átível, Y-ban mozog, fej −10). A configban a régi `_source_task_02_6_1` szöveg megmaradt, mert a config nem módosítható; a `_source_2026_11_24` felülírja. |
| **C06** híd-invariánsok | **ellenőrizve, megmarad (szándékos duplikáció)** | A profilépítő és a független 5D kapu is ellenőrzi; teszt. |
| **C07** home Z és csukló–lap konvenció | **FELOLDVA a kódban** | Elnevezett szerződés, home/dőlés/körút tesztek. A valódi fizikai nullpont `UNVERIFIED`; a csúcs világ-Z-je `DERIVED`. |
| **C08** asztalközép duplikátumai | **ellenőrizve, megmarad** | 210/210 egyezik (asztal, jelölt, váz, híd); adatforrás-duplikáció, nem módosítva |
| **C09** fej- és fűtőblokk-doboz | **ellenőrizve, megmarad** | Mindkettő 30×50×70, az eltolás `null`. A valós fűtőblokk-geometria mérést igényel. |
| **C14** dőléskorlátok | **részben feloldva** | Az M18–M20 lánc és a GUI-előnézet a kiválasztott profil korlátját használja. Megmarad a síkbeli szeletelő 45°-a ([slicer.py:26](../../versions/v2.0.12/source/core/slicer.py#L26)), a kalibrációs API alapértéke és a raszter < 90°; ezek külön bemeneti kapuk, a hatókörön kívül. |

A többi EXMATH-00 konfliktust (C10–C13, C15–C23, H01–H02) ez a feladat nem érintette.

## 9. Futtatott tesztek

**Záró célzott futás**, egyszeri, újrapróbálás nélkül. Környezet: `FIVEAXIS_MACHINE_PROFILE` eltávolítva, offscreen Qt, a projektfuttató beállításai. Részletek: [targeted_summary.json](../../headless_results/exfix_01/targeted_summary.json), naplók: [logs/final/](../../headless_results/exfix_01/logs/final/).

| # | Cél | Futott | Eredmény | Idő (s) |
|---:|---|---:|---|---:|
| 1 | **új** [`tests/test_profile_consistency.py`](../../tests/test_profile_consistency.py) | 15 | OK | 3,4 |
| 2 | [`tests/test_nonplanar_profile_context.py`](../../tests/test_nonplanar_profile_context.py) (P, átnézve) | 3 | OK | 2,0 |
| 3 | `tests/test_headless_profiles.py` | 8 | OK | 10,3 |
| 4 | `tests/test_profile_regressions.py` (legacy SHA-pinek, sorszintű újraszámolás) | 20 | OK | 62,3 |
| 5–6 | M18 burkoló / gyermektesztek | 1 / 16 | OK / OK | 10,9 / 10,2 |
| 7–8 | M19 burkoló / gyermektesztek | 1 / 21 | OK / OK | 6,5 / 6,4 |
| 9–10 | M20 burkoló / gyermektesztek (benne a tórusz M19-alapvonal) | 1 / 13 | OK / OK | 12,1 / 12,9 |
| 11 | `core/machine/test_profile_activation.py` | 18 | OK | 0,7 |
| 12 | `core/machine/test_machine_profiles.py` | 25 | OK | 1,6 |
| 13 | `core/machine/test_motion_5d.py` | 20 | OK | 14,5 |
| 14 | GUI-csomag `core/ui/test_[hm]*.py`, offscreen | 86 | OK | 117,0 |
| | **Összesen** | **248** | **OK, 0 kihagyás** | |

A burkolók a gyermekteszteket saját alfolyamatukban is lefuttatják, ezért ezek kétszer szerepelnek. A tanulási adatbázis mérete és `mtime_ns` értéke a futás előtt és után azonos (`learning_db_unchanged: true`).

A kötelező tesztek helye:

| Kötelező teszt | Teszt |
|---|---|
| GUI és headless azonos alapértelmezés | `test_default_is_config_v1_2_in_every_active_entry_point`; GUI: `test_default_start_is_config_v1_2_like_the_headless_cli` (valódi CLI-futással) |
| Explicit legacy | `test_explicit_selection_wins_over_the_environment`, `test_explicit_legacy_keeps_its_historical_identity`; GUI: `test_explicit_legacy_start_is_unchanged`; a legacy CSV SHA-pinek (3, 4) |
| Környezeti változó elsőbbsége | `test_environment_variable_overrides_the_default`; GUI: `test_environment_selects_the_profile_before_the_default` |
| Érvénytelen profil elutasítása | `test_invalid_profiles_are_rejected_without_fallback` (6 név × könyvtár/headless/M18/env), `test_headless_cli_rejects_an_invalid_profile_and_writes_nothing`; GUI: `test_invalid_environment_profile_starts_without_any_profile` |
| Home Z és asztalfelület | `test_home_z_and_plate_surface_transform` |
| Pozitív és negatív dőlés | `test_positive_and_negative_table_tilt` |
| Modell–gép–modell körút | `test_model_machine_model_round_trip` |
| Ujjlenyomat változatlansága | `test_profile_fingerprints_are_unchanged_and_not_moved_by_the_new_services`, `test_config_v1_2_values_are_verified_and_unchanged` |
| Régi checkpointok újrahasználásának kizárása | `test_evaluator_results_of_another_profile_are_never_hit` (közös és JSONL-ből töltött gyorsítótár), `test_motion_segment_of_another_profile_is_rejected`, `test_motion_rejects_foreign_and_missing_profile_evidence` (M20) |
| Motion5D geometriai alapkapu | `test_existing_geometry_baseline_gate_passes_on_the_default`, `test_gate_still_blocks_a_changed_geometry`, valamint a `test_motion_5d` 20 tesztje |

A fejlesztés közbeni próbafutások naplói, a javítás előtti hibákkal együtt, külön mappában vannak: [logs/dev/](../../headless_results/exfix_01/logs/dev/).

**Mutációs próba** ([mutation_check.json](../../headless_results/exfix_01/mutation_check.json)). Projekten kívüli másolaton futott, a két új tesztfájllal (18 teszt). A módosítatlan másolat 18/18 OK, és mind az öt mutációt elkapják:

| Mutáció | Bukó teszt |
|---|---:|
| Régi `legacy` alapértelmezés | 3 |
| Visszaesés üres vagy ismeretlen névre | 3 |
| M18 fix 30° | 2 |
| M20 profilkapu nélkül | 1 |
| Csukló–lap eltolás állandó világ-Z-ként | 1 |

**Felülvizsgált gyermektesztek.** Csak ott módosítottam, ahol a specifikáció változott. Az elvárt értékek egyike sem igazodik hibás implementációhoz:

- **`test_profile_activation`**: a „argument → environment → legacy” sorrendből „… → config-v1.2” lett, és üres-név esetet is kapott. A fejlesztői futásban egyedül ez bukott (`'config-v1.2' != 'legacy'`).
- **`test_machine_profiles`**: a `load_profile()` → legacy helyett `load_profile(mp.LEGACY)`. Minden legacy-invariáns (pontok, határok, ujjlenyomat) változatlan.
- **`test_machine_profile_gui`**: négy teszt bukott a régi „indulás = legacy” feltevés miatt.
  - A három váltási teszt kifejezett legacy indulást kapott; a szándékuk változatlan.
  - Az indulási tesztek: az alapértelmezés `config-v1.2`, és megegyezik a valódi headless CLI-vel; az explicit legacy változatlan; a környezeti változónak elsőbbsége van; érvénytelen környezeti profilnál nincs profil.
  - A törött-config tesztbe bekerült, hogy nincs `legacy` helyettesítés.
- **Előzetes (P) tesztmódosítások** (`test_headless_profiles`, `test_profile_regressions`, `test_nonplanar_profile_context`): átnézve.
  - A legacy SHA-pinek érintetlenek, csak `--profile legacy` lett kifejezett.
  - A GUI-ujjlenyomat összevetése a régi `v2.0.11` fa helyett az aktív verziót használja.
  - Egy előzetes állítás valódi hibát fogott: a gömb-összesítő `version` mezője fixen `2.0.11` volt; ezt a forrásban javítottam.

**Nem futott (`NOT_RUN`):** a teljes motor-regresszió (pipeline/machine/learning/render), a `test_evolve_path` és a `test_evolve_layer_travel`, valamint az EVOLVE-03/PATH-BRIDGE kampányok.

- **Miért elég ez:** a fenti tesztek csak közvetve érintettek: tiszta környezetben az `engine_for()` előtte és utána is `config-v1.2`-t ad, a Motion5D saját tesztje pedig lefutott.
- **Ütemezés:** a teljes regresszió a projekt szabálya szerint külön lépés.

## 10. Nem igazolható területek

- **Fizikai nullpont:** a fúvókacsúcs világ-Z = 0 `DERIVED`, naplóból származtatott érték, nem mérés. A home q = 20 és az asztal yaw-ja konfigurációs állítás. A váz, a Z-kocsik és a teleszkópok geometriája `APPROXIMATE`/`MISSING`. Mindkét profil fizikailag `NOT_QUALIFIED`.
- **A q definíciója:** a config szerint q „a csuklóközép világ-Z-je”; a kód q-t a csúcs világ-Z-jéhez méri. A kettő csak azért egyezik, mert a csúcs világ-Z-je 0. Nem nulla csúcsértéknél a config szövegét is pontosítani kellene; a config itt nem módosítható.
- **Futó GUI:** a felhasználó futó GUI-példányának tényleges választása `UNVERIFIED`; az OpenGL-ablak vizuális ellenőrzése nem történt meg, csak offscreen tesztek futottak. Profilhiba állapotban a nézet a beépített géppel rajzol helykitöltőként; ebből nincs mozgás, ütközés vagy eredmény.
- **Legacy dőléskorlát:** a legacy 45° névleges, nem kikényszerített korlát; az M18 ezt a deklarált értéket alkalmazza.
- **Klipper:** a valós `printer.cfg` és a vezérlő nem volt vizsgálva, a Klipper fizikai kinematikája nem változott.
- **Régi bizonyítékok:** az M17–M20 futtatók nem futottak újra. Mentett M18/M19 JSON-jaikban nincs `machine_identity`, ezért ezeket az M20 új kapuja nem fogadná el bemenetként. Ez szándékos: az azonosító nélküli régi bizonyíték nem használható újra.

## 11. Viselkedésváltozások, amelyekre figyelni kell

- Környezeti változó vagy argumentum nélkül a GUI, a headless és a gömbszkript most `config-v1.2`-vel indul. Az alapértelmezett kimeneti mappa `headless_results/config-v1.2/`, illetve `sphere_fast_config-v1.2/`; a legacy mappák nem íródnak.
- `FIVEAXIS_MACHINE_PROFILE=` (üres) eddig legacy-t adott, most hibát.
- `FIVEAXIS_MACHINE_PROFILE=legacy` mellett a paraméter nélküli `engine_for()` hibát ad, mert a legacy profilnak nincs alkatrész-nyilvántartása. Ugyanez vonatkozik a legacy profilt választó M17 és M20 futásokra. A történeti PATH-BRIDGE és EVOLVE-03 kampányok saját, kifejezetten rögzített profilkapujukat használják.

## 12. Az EXFIX-02 megkezdhetősége

Az EXFIX-02 feladatleírása nincs a repóban, ezért a megkezdhetőséget az EXFIX-01 kimeneteihez mérem. A profil- és koordinátaoldali előfeltételek teljesülnek:

- egységes alapértelmezés;
- elnevezett, tesztelt koordináta-szerződés;
- profilazonosító az új eredményekben;
- a keresztbe használat kizárva;
- változatlan config és Motion5D-kapu.

**Az EXFIX-01 profiloldali előfeltételei teljesültek.** Az EXFIX-02 saját elfogadási feltételei a feladatleírás alapján ellenőrizhetők. A C10–C13 és C15–C23 eredményeit továbbra is az EXMATH-00 tartalmazza.

## 13. Záró célzott ellenőrzés a munkafán

A már meglévő EXFIX-01 megvalósítást és előző futási bizonyítékait megtartottuk. A záró módosítások az M17–M20 futtatók tényleges profilátadását, a rétegmetrikák és az M17 eredményazonosságát, valamint a headless backend explicit forrás- és profilválasztását fedik le. Profilrendszer nélküli archív backendet a headless futtató kifejezett `legacy` választással fogad. A fájl alapján jelen lévő, de betöltéskor hibázó profilszolgáltatás hibája továbbterjed.

| Érintett aktív fájl | Záró változás |
|---|---|
| [`fiveaxis_headless.py`](../../fiveaxis_headless.py) | Importeredet-ellenőrzés, explicit régi fallback, az átadott ütközési világ tényleges ujjlenyomata |
| [`sphere_fast_calibration.py`](../../sphere_fast_calibration.py) | A megosztott profilalapérték szerepel a súgóban és az API leírásában |
| [`task_math_17.py`](../../scripts/task_math_17.py), [`task_math_18.py`](../../scripts/task_math_18.py), [`task_math_19.py`](../../scripts/task_math_19.py), [`task_math_20.py`](../../scripts/task_math_20.py) | `--profile` az érintett számítási parancsokon és a betöltött profil ujjlenyomata a kimenetben |
| [`global_route.py`](../../versions/v2.0.12/source/core/learning/global_route.py) | Az élő validáló eredménye tartalmazza a motorazonosságot |
| [`reference_plane_preview.py`](../../versions/v2.0.12/source/core/ui/reference_plane_preview.py), [`reference_layer_sequence.py`](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py) | A GUI rétegexport validációs JSON-ja és metrika-CSV-je hordozza a profilt. A pusztán geometriai CSV-hívás oszlopai változatlanok. |

A friss ellenőrzés **120 célzott unittest eredményt**, nulla hibát és nulla kihagyást adott. A profilváltozó el volt távolítva a tesztfolyamatok alap-környezetéből. Az offscreen tesztek `QT_QPA_PLATFORM=offscreen` és `QT_API=pyside6` beállítással futottak.

| Tesztválasztás | Sikeres |
|---|---:|
| `test_profile_consistency`, `test_nonplanar_profile_context`, `test_profile_activation`, `test_machine_profiles`, Motion5D `BaselineTest`, az EVOLVE `SmallRun` checkpoint-tesztje | 67 |
| `test_headless_profiles`, benne az explicit legacy korábbi CSV-hashei | 8 |
| `test_machine_profile_gui.StartupTests` és `SwitchingTests` | 9 |
| M17 `KernelTest` és `LiveTwoTowersTest` | 9 |
| GUI `LayerSequenceWindowTest.test_export_layer_sequence` | 1 |
| `test_reference_layer_sequence.py` | 19 |
| M20 `HorizontalStackTest`, `SimultaneousMotionTest`, `TorusReplayTest` | 7 |

Hét közvetlen CLI-próbában az M17–M20 hibás környezeti értékét elutasította, az M17 és M20 explicit legacy kérését pedig a meglévő regiszterkapu állította meg. A dokumentált fizikai profil és a Motion5D geometriai alapkapu értékei változatlanok. A módosított kiválasztáskód miatt a Motion5D motor forrásazonossága megváltozott, ezért az archivált EVOLVE-02A checkpoint ugyanazzal a konfigurációval és problémával is elutasításra kerül. Az új regressziós teszt valódi mentett állapotot tölt be, ellenőrzi a hash-eket és az elutasítást az optimalizáló állapotának módosítása előtt. [Checkpoint-teszt](../../tests/test_profile_consistency.py#L300)

## 14. A gyökérben lévő STL-ek headless futása

A `fiveaxis_headless.py` külön folyamatban futott mind az öt gyökérszintű STL-lel, fájlonként 400 Halton-pózzal és `--collision pose` módban. Minden folyamat 0-val lépett ki. Az összesítő az STL- és profilhash-eket, valamint az egyedi naplók, CSV-k és JSON-ok útvonalát tartalmazza. Valamennyi futás a `config-v1.2` profil `mcfg-5fd2239aed36b1a4` azonosságával készült. [Kötegelt napló](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/batch.log), [összesítő](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/batch_summary.json)

| STL | Póz | Kinematikailag érvényes | Gépütközés | Közelítő fúvókacsúcs–STL találat | Futási napló |
|---|---:|---:|---:|---:|---|
| `definy test snakes.stl` | 400 | 257 | 7 | 0 | [Napló](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/01-definy-test-snakes/headless.log) |
| `definy test.stl` | 400 | 257 | 7 | 0 | [Napló](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/02-definy-test/headless.log) |
| `modell.stl` | 400 | 257 | 7 | 0 | [Napló](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/03-modell/headless.log) |
| `modellsphere.stl` | 400 | 257 | 7 | 2 | [Napló](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/04-modellsphere/headless.log) |
| `test.stl` | 400 | 257 | 7 | 0 | [Napló](../../headless_results/exfix_01/stl_runs/20261130-224322-412335/05-test/headless.log) |

Fájlonként 143 minta az aktuátorhatáron kívül esett. A közelítő STL-próba lefedettsége a mintázott XY-pozícióktól függ. A `modell.stl` és a `test.stl` vetületébe egyetlen érvényes minta sem esett.
