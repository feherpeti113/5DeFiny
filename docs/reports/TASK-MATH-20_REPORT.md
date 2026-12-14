# TASK-MATH-20 · Szimultán öttengelyes trajektória (korlátos modellintegráció)

**Állapot:**

- Az **opt-in adapter** (`NONPLANAR_MOTION_BRIDGE_V1`,
  [nonplanar_motion.py](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py))
  szűkítve `VERIFIED` (G0–G3, 2026-11-29).
- Az **integráció** `PARTIAL`. Részletesen:
  - a fix orientációjú lerakás igazolt;
  - a szimultán utazás gépi szinten tanúsított;
  - a **szimultán lerakás** `UNRESOLVED` / `PLANNED`;
  - az időtörvény `TIME_LAW_UNRESOLVED`;
  - az élő bekötés `PLANNED`.
- Nincs G-kód, firmware-parancs vagy gépmozgás. Nincs profil-, GUI- vagy függőségváltozás.
  Nincs commit és tag.
- A fizikai állapot `NOT_QUALIFIED`, a vezérlő-végrehajtás `NOT_ESTABLISHED`.
- **A MATH-sorozat M20-hoz érése nem jelenti, hogy kész, nyomtatható vagy fizikailag
  minősített szeletelő van.** A következő lépés a bizonyítékok áttekintése és a
  CHECKPOINT-04, nem fizikai nyomtatás.

**Eredmény röviden:**

| Képesség | Állapot | Mire alapul |
|---|---|---|
| Önálló kernelek (M01–M19) | korábban szűkítve `VERIFIED`; változatlanok | M20 végső regresszió |
| M20 opt-in adapter | `VERIFIED` (szűkítve) | 13 teszt + bizonyíték |
| Teljes többrétegű terv | csak a vízszintes, 2 rétegű, asztalról induló fixture: `MODEL_AND_MACHINE_ACCEPTED`; tórusz: `PARTIAL` | G2 |
| Fix orientációjú lerakás | elfogadott szakaszok: vízszintes, valamint 11,31° (ez `CONDITIONAL_ON_DECLARED_PRIOR`) | G2 |
| Szimultán utazás (E = 0, mind az öt tengely mozog, változó orientáció) | gépi tanúsítvány (02.7.6B, 4 tanúsítvány); munkadarab-tanúsítvány csak anyag nélkül, anyaggal `UNRESOLVED` | G2 |
| Szimultán lerakás (változó normálisú extrudálás) | `UNRESOLVED` / `PLANNED` | nincs ilyen M19-szakasz, nincs folytonos törvény és korlát |
| Folytonos gépi validálás | mozgásonként `VERIFIED` (gépi testpárok; kizárt párok és hiányzó geometriák felsorolva) | 02.7.6B változatlanul |
| Folytonos munkadarab-validálás | csak álló vagy eltolódó (nem forgó) lemeznél | G1 |
| Időtörvény | `TIME_LAW_UNRESOLVED` (csak `u` és `dq/du`) | a profilban nincs sebességkorlát |
| Élő szeletelő | `PLANNED` | opt-in |
| Fizikai minősítés | `NOT_QUALIFIED` | — |

Egyik sor PASS-állapota sem jelent semmit egy másik sorra.

## GATE-0 · Integrációs szerződés és blokkolók

### Kiinduló állapot

[state_pre.txt](../../headless_results/task_math_20/state_pre.txt) adatai:

- **HEAD és tag:** a HEAD `a964bdf` egyezik a `math-01-16` tag céljával (`2eb9d1e4…`).
  `math-01-06` → `be68b55`, `math-01-08` → `866fd3f`.
- **Hash-kötött bizonyíték:** mind a 17 M16B/M17/M18/M19 fájl egyezik, köztük az M19
  `manifest_final` (`e056f508…`).
- **Kizárások:** 52/52 egyezik. A `TASK-MATH-17…20_Codex.md` kizárva marad. A stage üres.
- **Importok:** a 17 érintett modul mind az aktív forrásból töltődik.
- **Újrahasznosított modulok** ([audit.json](../../headless_results/task_math_20/audit.json)):
  a 22-ből 18 változatlan a HEAD-hez képest, 4 hash-kötött (M16B `collision.py` és
  `path_point_evaluator.py`, valamint az M18 és M19 modul).
- **Importálók:** az M20-at senki nem importálja; az M19-et csak az M20.

### Tényleges API-k és tanúsítvány-hatókörök

| Tanúsítvány | Mit fed | Mit **nem** |
|---|---|---|
| `Motion5DEngine.evaluate` (02.7.6B, `GEOM_BOUND_5D` / `GEOM_BOUND_V2`, változatlan) | gépi testpárok csoportonként: `HEAD_TO_BED`, `BEAM_TO_BED`, `BED_TO_FRAME`, `HEAD_TO_FRAME`, `BEAM_TO_FRAME`, `HEAD_TO_BEAM`. Négy tanúsítvány: `GEOMETRY_OK`, `ACTUATOR_OK`, `MECHANICS_OK`, `INTERPOLATION_CHECKED`; a teljes `[0, 1]` intervallumon, csak a `JOINT_LINEAR_5D` (vagy a saját `POSE_LINEAR_5D`) törvényre | lerakott anyag. Kizárt párok: tervezett fúvóka–lemez érintkezés, híd–fej szerkezeti kapcsolat. Hiányzó geometria: `frame_posts`, `z_carriage_1…3`, `telescope_1…3` |
| `WorkpieceModel.check_segment` (PATH-BRIDGE 01B) | fejelemek (klipelt fúvóka, fűtőblokk, burkolat) a **korábbi** szálakkal; söprési AABB-bizonyítás álló vagy eltolódó lemeznél; mintán talált tanú = bizonyított ütközés | forgó lemez (a mintavétel nem tanúsít); a növekvő (aktuális) szál |
| `TIP_PLANE_SEPARATION_V1` (M20, új) | álló vagy eltolódó lemez; az anyag szigorúan a csúcssík alatt; a fejelemek és a híd a csúcssík fölött → a teljes mozgásra elválasztva | forgó lemez; anyag ↔ váz / kocsik / teleszkópok / lemez |
| M19-modell | alátámasztás, régió (2,5D), anyagátfedés, TCP-pont, keresztmetszet | gépi testek |

**Kezelési szabályok:**

- Egy tanúsítványt sosem terjesztek ki más párra vagy más interpolációra.
- A munkadarab-párokra nincs érintkezési fehérlista. A géprégió egyetlen engedett
  érintkezése a fúvóka–lemez tervezett kapcsolat (`PLANNED_CONTACT`); ezt csak jelentem,
  nem bővítem.
- A mintavételes `check_motion` eredményt sosem léptetem elő tanúsítvánnyá.

### Keretek, adatpontok (config-v1.2, változatlan)

- **Modellkeret:** háló-mm, +Z fel.
- **Lemezkeret:** `modell − (bbox XY-közép, z_min)`, csak eltolás.
- **q:** `(X, Y, Z1, Z2, Z3)` mm, Z lefelé pozitív.
- **Korlátok:** aktuátor `[7, 300]`, munkatér X/Y `[0, 420]`, max. dőlés 30°.
- **Fúvókacsúcs:** z = 0 a kinematikai modellkeretben.
- **Vízszintes adatpont:** Z = 20-nál a lemez teteje a csúcsnál van, a referenciapont
  `(210, 210)`. Az aktuátor-adatpont `+7 = −13 + 20`.
- **Testek z-tartománya vízszintes állásban:**

  | Test | z (mm) |
  |---|---|
  | fúvóka (regiszter, ±2) | a csúcsnál klipelve |
  | fűtőblokk, burkolat | 10…80 |
  | híd | 50…70 |
  | váz | −470…56 |
  | lemez | −5…0 |

- **Szálpontok:** középvonal → tető (`+ν_hi·n`) → TCP (`+ clearance · n`).
- **Az M18 30°-os korlátja nem elérhetőség.** Döntött póz csak magasan érhető el:

  | Lejtés | Dőlés | Szükséges magasság |
  |---|---|---|
  | 0,2 | 11,3° | z ≥ 40 mm |
  | 0,3 | 16,7° | z ≈ 60–80 mm |
  | 0,5 | 26,6° | z ≈ 140 mm |

  Alacsonyabban `CONTOUR_UNREACHABLE` (`ACTUATOR_LIMIT`).
- **Időtörvény:** a profilban nincs sebesség-, gyorsulás-, rántás- vagy előtolás-korlát →
  `TIME_LAW_UNRESOLVED`. Nem találtam ki korlátot.
- A hiányzó mechanika és a fizikai adatpont `NOT_QUALIFIED` marad.

### M19-tórusz alapállapot és blokkolók

- **Alapállapot:** 218 szál (12 elfogadott, 194 elutasított, 12 `UNRESOLVED`), 32 blokkolt
  csomó-átmenet, `PARTIAL`.
- **Tartalom-hash:** `bb625188…`. Az M20 újraépítése ezt **bitre** reprodukálja.
- **Blokkolók indokonként** (egy szálnak több indoka is lehet):

  | Indok | Szálak |
  |---|---|
  | nincs alatta anyag | 144 |
  | csomóátlépés | 88 |
  | asztal alá nyúlik | 50 |

- Az M19 `MODEL_ACCEPTED` modellkritérium, nem mozgáselfogadás.
- Nem töröltem műveletet, nem vezettem be nem deklarált anyagot, és nem lazítottam az
  alátámasztáson.

### M19 interfész-megállapítások (javítás nélkül)

| # | Megállapítás | M20-kezelés |
|---|---|---|
| F1 | A deklarált korábbi anyag geometriája nincs az M19-rekordokban (csak az azonosító) | Az M19 identitásából, az M19 saját függvényeivel épül újra (egzakt hex-float) |
| F2 | A prizma téglalap; a `ROUNDED` csak a térfogatot változtatja | Csak `RECTANGULAR_V1` modellt fogadok (`UNSUPPORTED_CROSS_SECTION`) |
| F3 | A csatlakozási átfedés-mentesség anyagmodell-közelítés | Nem fej-érintkezési engedély; nincs munkadarab-fehérlista |
| F4 | Az M19 `TRAVEL` helykitöltők az elfogadástól függetlenül kötik össze a pályákat | Helyettük validált E = 0 utazás (`SUPERSEDED`) |
| F5 | Két numerikus margó van: 1e-9 mm és 1e-7 mm | Mindkettő dokumentálva; egyik sem technológiai tűrés |
| F6 | A régió 2,5D, nem STL-szilárdtest | Korlátként megmarad |
| F7 | Az M19 TCP-ellenőrzése csak pont | A fejtesteket az M20 vizsgálja (lásd G2: az M19 elfogad, az M20 elutasít) |

Blokkoló hiba nincs, ezért M19-, PATH-BRIDGE- vagy gépi forrás nem változott.

## GATE-1 · Opt-in korlátos integráció

### Szakasz = egy elfogadott M19-szál

1. **Célpont:** a TCP lemezkeretben (`ModelPlacement`, csak eltolás) és a szakasz
   egyoldali foltnormálisa.
2. **Leképezés:** a PATH-BRIDGE `_fixed_pose_contour` függvénye.
   - A `ContourMapper` gondoskodik a lemezpózról (`R·n = +Z`) és a valós IK-ról, valamint
     egy független FK oda-vissza ellenőrzésről (1e-9 mm, 1e-9°).
   - Az első végpont motorjait tartja meg.
3. **Végrehajtott törvény:** `JOINT_LINEAR_5D`, ahol `q0[2:] == q1[2:]`, azaz csak X és Y
   mozog.
   - A lemezkeret rögzített, a cél és a tényleges TCP egyaránt affin `u`-ban.
   - A teljes szakasz pozícióhibája ≤ a nagyobb végponthiba (**bizonyított**). A mért érték
     ~3e-12 mm.
   - Az orientációhiba állandó.
   - Ez **fix orientációjú lerakás**; a szakasz nem szimultán.
4. **Csúcs-hézag:** bizonyított, ha `clearance − pozíciókorlát > 1e-9 mm`. Nulla
   clearance (szándékos érintkezés) esetén `UNRESOLVED`.
5. **Gépi tanúsítvány:** `Motion5DEngine.evaluate` és a tanúsítvány–szakasz egyezés
   (`_matches_certificate`). A rekord tartalmazza a kizárt párokat, a hiányzó elemeket,
   az aktuátor- és tengelymargókat, valamint a tanúsított hézag alsó korlátját.
6. **Munkadarab:** a `WorkpieceModel` VAGY a `TIP_PLANE_SEPARATION_V1` (a korábbi anyagra),
   ÉS a `TIP_PLANE_SEPARATION_V1` (a növekvő szálra). Ütközési tanú esetén `REJECTED`,
   egyéb hiányzó bizonyításnál `UNRESOLVED`.
7. **Lekötés:** csak ha minden feltétel teljesül. Az E az M19/M06 egzakt értéke, az
   utazás `ΔE = 0`.

### Időrend, függőség, utazás

- **Anyagtörténet:** egyetlen történet van. Először a deklarált korábbi anyag kerül bele,
  `DECLARED_PRIOR` provenanciával; ilyenkor a terv `CONDITIONAL_ON_DECLARED_PRIOR`. Utána
  következnek az elfogadott szakaszok, mindegyik a történet-hash láncával.
- **M19-műveletek egy az egyben megmaradnak:**
  - a nem elfogadott szál `BLOCKED_BY_MODEL` (az M19-indokkal és egy kinematikai
    diagnosztikával);
  - a csomó-átmenet `BLOCKED_TRANSITION`;
  - az M19-utazás `SUPERSEDED`.
- **Függőség:** ha egy szál támaszát az M20 nem kötötte le, a szál
  `BLOCKED_BY_PREDECESSOR`.
- **Utazás** két végrehajtott állapot között: E = 0, `JOINT_LINEAR_5D`, gépi és
  munkadarab-ellenőrzéssel.
  - Ha nem fogadható el, a cél-szakasz `BLOCKED_BY_TRAVEL`.
  - Csomón átmenő extrudálás nincs. Az E = 0 utazás nem oldja meg a csomóátlépő lerakást.
  - Visszahúzás–forgatás–közelítés nincs külön implementálva: forgó lemeznél a
    munkadarab-tanúsítvány e nélkül is hiányzik (`PLANNED`).
- **Első réteg:** a profil `build_plate` felső lapja, modellkeretbe tolva. Deklarált
  korábbi anyag csak izolált tesztben szerepel.
- **Mennyiségek:** a pálya `u` geometriai paraméter, nem idő. A rekord minden szakaszra
  tartalmazza:
  - modellállapot, IK/FK, interpolációs törvény;
  - folytonossági korlát, aktuátor- és munkatér-margó;
  - gépi tanúsítvány;
  - munkadarab- és érintkezési állapot;
  - alátámasztás és illeszkedés;
  - E, időtörvény-állapot, anyagtörténet-hash.
- **Elfogadás vs. végrehajthatóság:** a modellszintű elfogadás külön szerepel a
  végrehajthatóságtól (`NOT_ESTABLISHED`). `SAFE` vagy `PRINTABLE` címke nincs.

### Szimultán mozgás – diagnosztika (`simultaneous_motion_report`)

- **Tengelyek:** `dq/du` (állandó), mind az öt tengely mozog, és a belső minták szigorúan
  a végpontok között vannak.
- **FK-nyom:** a lemeznormális lejtése és a TCP lemezkeretben.
- **Orientációs törvény:** a végrehajtott orientáció **pontosan** az M15 lejtés-lineáris
  törvénye.
- **TCP:** nem lineáris; a húrtól való eltérését mintavétellel adom meg (diagnosztika).
- **M14:** az `inverse_g · dq` és a véges differencia összevetése (diagnosztika, nem
  biztonsági bizonyíték).

## GATE-2 · Kis, független bizonyítékok

Forrás: [evidence.json](../../headless_results/task_math_20/evidence.json).

### 1. Vízszintes, két rétegű fixture az asztalról

Fixture: `40×40×2` doboz, sík mező, `Δs = 0,2`, rétegenként két szomszédos vonal,
clearance 0,05.

- **Terv:** `MODEL_AND_MACHINE_ACCEPTED`. A 4 szakasz és a 3 utazás mind `ACCEPTED`; a 3
  M19-utazás `SUPERSEDED`.
- **Független adatpont:**
  - `X = 210 + x`, `Y = 210 + y`, `Z1 = Z2 = Z3 = 20 + z`: max. eltérés 3,6e-15 mm;
  - a réteghez egyetlen motorkészlet tartozik;
  - FK oda-vissza ≤ ~3e-12 mm.
- **PATH-BRIDGE-referencia** (`evaluate_deposition_segment`, profilasztal): `ESTIMATED`.
  - V: 0,8000000000000002, mindkét oldalon azonos.
  - E: 0,3326013504614303, illetve …036 (sorrendi kerekítés).
- **Összes E:** 1,3304054018457212 (analitikusan 1,3304054018457214).
- **Utazás:** `ΔE = 0`. A munkadarab-bizonyítás `STATIONARY_PLATE_SWEEP_DISJOINT`, illetve
  rétegváltáskor `TRANSLATING_PLATE_SWEEP_DISJOINT`, és `TIP_PLANE SEPARATED`.
- **Gépi hézag alsó korlátja:** 4,0–5,4 mm. A 7 tanúsítvány utólagos újraellenőrzése
  egyezik.

### 2. Lejtős folt (deklarált korábbi anyagon)

Fixture: `60×60×80` doboz, lejtés 0,2 (11,31°), 151. réteg (s ≈ 60,6 mm).

- **Terv:** `CONDITIONAL_ON_DECLARED_PRIOR`. Nem teljes építés.
- **Méretek:**
  - `h_n` = 0,39223227027636665 (analitikusan 0,4/√1,04);
  - `V` = 1,5689290811054668 (analitikusan 1,5689290811054724);
  - a normális bitre az analitikus `(−0,2, 0, 1)/√1,04`.
- **Gépi állapot:**
  - FK-dőlés 11,309932474020208° (analitikusan `atan 0,2`);
  - `q0 = (224,21; 209,19; 31,43; 111,43; 71,49)`, motorok rögzítve;
  - pozíciókorlát 3,2e-12 mm.
- **Tanúsítványok:**
  - gépi NDV, a hézag alsó korlátja 18,3 mm;
  - munkadarab `CONTINUOUS_SEPARATION_PROVEN`.

### 3. Valódi szimultán mozgás (E = 0 utazás)

A gerinc két foltja között. Ez **csak szimultán utazást** bizonyít, lerakást nem.

- **Állapotváltozás:** `dq/du = (−11,05; −10,01; +83,94; −76,06; +3,81)`, mind az öt
  tengely mozog, a belső minták szigorúan a végpontok között.
- **Dőlés:** 11,31° → ~0° → 11,31°, az azimut 180°-ot fordul.
- **Gépi tanúsítvány:** `NO_DETECTED_VIOLATION`, mind a négy tanúsítvány, hézag alsó
  korlátja 22,7 mm. A hatókör a gépi párokra szól, a kizárt párok és a hiányzó elemek
  felsorolva.
- **Orientációs törvény:** = M15 lejtés-lineáris, max. eltérés 5,6e-17.
- **TCP:** a húrtól **4,21 mm**-re tér el. A lineáris csuklómozgás nem lineáris TCP-mozgás.
- **M14 differenciális diagnosztika:** egyoldali véges differenciával `u = 0`-nál 1,6e-5,
  centrálissal `u = 0,5`-nél 8,4e-9.
- **Munkadarab:** anyag nélkül `NO_PRIOR_MATERIAL` (üres állítás). A gerinc-tervben,
  anyaggal: `UNRESOLVED` / `ROTATING_PLATE_NO_CONTINUOUS_BOUND`.
  - Emiatt a jobb oldali szál `BLOCKED_BY_TRAVEL`.
  - A keresztező szál `BLOCKED_BY_MODEL`, az átmenet `BLOCKED_TRANSITION`.
  - Terv: `PARTIAL`.
- **Szimultán lerakás:** `UNRESOLVED` / `PLANNED`. Nincs változó normálisú M19-szakasz,
  ezért egyet sem gyártottam le, és az utazási tesztet sem nevezem lerakásnak.

### 4. Negatív esetek

| Eset | Eredmény |
|---|---|
| Megengedett végpontok, belső sértés `(30,200,20,8,14) → (390,200,8,20,14)` | végpontok NDV; mozgás `CLEARANCE_VIOLATION`, `u = 0,465`, `build_plate|head_cover` |
| Nem véges állapot | `INVALID_SEGMENT` |
| Elérhetetlen cél (lejtés 0,2, z ≈ 1,8 mm) | M19 `MODEL_ACCEPTED`, M20 `REJECTED` (`mapping:CONTOUR_UNREACHABLE`, `Z1 = −22,5 mm`) |
| Sikertelen előd | a ráépülő szál `BLOCKED_BY_PREDECESSOR` (hiányzó támasz megnevezve) |
| Nulla clearance (érintkezés) | `UNRESOLVED`: clearance + `PENDING_BEAD_SEPARATION_UNPROVEN` |
| Behatolás / fejütközés: deklarált túlnyúlás 15 mm-rel a pálya felett | M19 mindkét szálat elfogadja; M20 `REJECTED` `MODEL_SOLID_INTERIORS_INTERSECT` (tanú: `head_cover`, u = 0, z = 15,1 mm); a ráépülő szál `BLOCKED_BY_PREDECESSOR` |
| Elavult M19-művelet / más folyamat | `STALE_M19_MODEL` |
| `ROUNDED` keresztmetszet | `UNSUPPORTED_CROSS_SECTION` |
| Skálázott elhelyezés | `INVALID_INPUT` |
| Műveleti / szakasz-költségvetés | `BUDGET_EXHAUSTED` |
| Interpolációs törvény eltérése (`POSE_LINEAR` a tanúsítványban) | `CERTIFICATE_MISMATCH` |
| Érvénytelen csomó-átmenet | `BLOCKED_TRANSITION` |
| Hiányzó korábbi anyag | `BLOCKED_BY_MODEL` (M19 `NO_PRIOR_MATERIAL_BELOW`) |

Gyengébb ellenőrzésre csendesen nem esek vissza.

### 5. M19-tórusz visszajátszása (0–3. réteg, teljes ablak)

**Számlálás:** az M19 tartalom-hash bitre egyezik. Mind a 218 szál és 32 átmenet el van
számolva.

| Művelet | Darab | Indok / bizonyítás |
|---|---|---|
| `SPAN ACCEPTED` | 12 | 0. réteg, sík sáv, asztalon; gépi NDV; munkadarab `STATIONARY_PLATE_SWEEP_DISJOINT` + `TIP_PLANE SEPARATED` (az első: nincs anyag) |
| `TRAVEL ACCEPTED` (E = 0, álló lemez) | 3 | — |
| `SPAN BLOCKED_BY_MODEL` | 206 | lásd az alábbi bontást |
| `KNOT_TRANSITION BLOCKED_TRANSITION` | 32 | — |
| `M19_TRAVEL SUPERSEDED` | 7 | — |

A 206 modell miatt blokkolt szál indokai:

| M19-indok | Szálak |
|---|---|
| nincs alatta anyag | 80 |
| csomóátlépés + nincs alatta anyag | 64 |
| asztal alá nyúlik | 38 |
| csomóátlépés | 12 |
| csomóátlépés + asztal alá nyúlik | 12 |

**Kinematikai diagnosztika a blokkolt szálakra** (nem elfogadás):

- 128 lejtős szál (16,7°) ebben a magasságban az M19-blokkolón felül **aktuátorkorlát
  miatt is elérhetetlen**.
- 78 vízszintes szál leképezhető; ezeket csak az M19 blokkolja.

**Összegzés:**

- A lekötött E azonos az M19 értékével (2,029647231952475 mm).
- 15 tanúsítványt újraellenőriztem.
- Futásidő: újraépítés 3,1 s, híd 2,5 s; RSS 55,8 MB.
- A STL bájtra változatlan (`de01ad2f…`).
- Terv: `PARTIAL`. Nincs kierőltetett PASS, és egy blokkoló sincs „megoldottnak” jelölve.

## GATE-3 · Végső matematikai mérföldkő-regresszió

### Fejlesztés közbeni célzott futások

- Az M20 13 tesztje közvetlenül futott a fejlesztés alatt. A végső OK-futás után a
  tesztfájlban csak egy sortördelés változott; ezután nem futtattam újra közvetlenül, mert
  a végső regresszió a burkolón át lefedi.
- Meglévő forrás nem változott, ezért közvetlenül érintett meglévő teszt nincs.
- A fejlesztési futások nem bizonyítékok.

### Végső motor-regresszió (egyszer, a lezárt forráson)

- **Parancs:** `.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine
  --suite learning` (repo gyökér; a meglévő discovery-konvenció).
- **Futás:** 2026-11-29 22:00:43Z → 22:15:22Z, kilépési kód 0, 879 s.
- **Forrás:** a futás előtti manifest (`557c6f9d…`, 227 fájl) bájtra egyezik a futás
  utáni `manifest_final`-lal. A regresszió közben `.py` fájl nem változott.
- **Profil:**
  - A meglévő tesztek a saját fixture-jeik profiljával futnak.
  - Az M20 bizonyítéka és tesztjei célzottan az aktív `config-v1.2` profilt használják:
    gépi ujjlenyomat `c69fab729cff2435e904`, config SHA-256 `2247aacd…`; a
    `motion_5d.EXPECTED_*` értékeivel egyező, az API-ellenőrzés `OK`.
  - Ez nem teljes profil-regresszió.

| Csomag | Tesztek | Eredmény | Idő |
|---|---|---|---|
| pipeline | 179 (= 177 + az M19 és M20 burkolója) | OK | 230 s |
| machine | 325 | OK | 571 s |
| learning | 133 | OK | 67 s |
| **összesen** | **637** | **0 kihagyás, 0 hiba** | 879 s |

**Megjegyzések:**

- A 14 `ResourceWarning` korábbi, és az M18-éval azonos számú. Mind a
  `test_headless_profiles.py` és a `test_profile_regressions.py` le nem zárt CSV-fájljaiból
  jön.
- Gyorsabb, mint az M18 (1718 s); az okát nem vizsgáltam, teljesítményállítást nem teszek.

### MATH-lefedettség a discovery-burkolókon át

Forrás: [regression_summary.json](../../headless_results/task_math_20/regression_summary.json),
statikus AST-számlálás, újrafuttatás nélkül.

| Feladat | Gyermekteszt | Feladat | Gyermekteszt | Feladat | Gyermekteszt |
|---|---|---|---|---|---|
| M01 | 14 | M09 | 16 | M15 | 9 |
| M02 | 28 | M10 | 16 | M16 | 7 |
| M03 | 29 | M11 | 16 | M16B | 8 |
| M04 | 18 | M11B | 10 | M17 | 9 |
| M05 | 22 | M12 | 12 | M18 | 16 |
| M06 | 14 | M13 | 12 | M19 | 21 |
| M07 | 14 | M14 | 9 | **M20** | **13** |
| M08 | 14 | | | | |

- Mind a 22 burkoló `ok`. A burkoló ellenőrzi, hogy a gyermekfolyamatban futott tesztek
  száma pontosan a várt, nem nulla érték.
- Hiányzó lefedettség nincs (`missing_math_coverage = []`).

### Nem futott (`NOT_RUN`, nem PASS)

- **GUI és render:** nem érintett; nincs GUI-változás.
- **Régi hosszú benchmarkok és térképek:** nem futottak.
- **Ismétlés:** a sikeres burkoló után nincs közvetlen ismételt futtatás.

### Manifestek és hash-ek (SHA-256)

| Fájl | SHA-256 |
|---|---|
| `versions/v2.0.12/source/core/slicing/nonplanar_motion.py` | `49ebb62722a9877e490eed6ee917446b0590ff76c063debb95c1dad55d13e27a` |
| `tests/test_nonplanar_motion.py` | `949c31065c9deead66e7b1005aa95d87761848ddb7050bbcf24d886901d764c7` |
| `scripts/task_math_20.py` | `31d5767000d98092e6dfb9d76946f3dd7d571ca3e2e064c18f2d7587d7d2ca92` |
| `headless_results/task_math_20/state_pre.txt` | `0344b6a2c33f2ea3eeba8674b16a14edf0e88ab1aef7bc6cc7565d349599a290` |
| `headless_results/task_math_20/audit.json` | `4a44d8c7a4c0c725fd8fabe76e713efae3f477f0f14a3f5d3224aad59e2b34e8` |
| `headless_results/task_math_20/evidence.json` | `a014deea6cba21efcf960d74d5780e2cfd71c87d82860a6e2d26cd81a0023f58` |
| `headless_results/task_math_20/manifest_pre_regression.txt` = `manifest_final.txt` | `557c6f9dda025505ad5c25296d47c098088c6a84c504037ffb90609b4ccca590` |
| `headless_results/task_math_20/regression.log` | `7c1e1443051c7b5f47261e42cc595aafc67041cc911e755518624ce8a65975a3` |
| `headless_results/task_math_20/regression_summary.json` | `5b19d6dc386f2c164da600e7d8ba7c19e534772e3ecbd0b8c0e7808e38cf7979` |
| `headless_results/task_math_20/regression_timing.txt` | `0d3904a1cc014fb06dbceea701248238abf5fc98b0ce9b5d5d9590671a6de0b1` |

- **Manifest-összevetés az M19 `manifest_final`-lal:**
  - két új fájl: a modul és a teszt;
  - egy módosított: a `scripts/task_math_20.py` váz;
  - minden más bájtra azonos.
- **`git diff --check`:** kilépés 0.

## Korlátok és kockázatok

- **Szimultán lerakás:** `UNRESOLVED` / `PLANNED`. Ehhez kellene:
  - változó normálisú szálmodell;
  - alátámasztás, illeszkedés, pozíció- és orientációs törvény;
  - bizonyított korlátok.
- **Forgó lemez munkadarab-tanúsítványa hiányzik:** szimultán utazás anyag mellett
  `UNRESOLVED`. Visszahúzás–forgatás–közelítés: `PLANNED`.
- **Munkadarab-hatókör:** csak a fejelemek és a híd. Az anyag ↔ váz / kocsik /
  teleszkópok / lemez nincs kiértékelve. A fúvóka a regiszter közelítő dobozának
  csúcsnál klipelt része (`NOZZLE_ABOVE_TIP_CLIP_V1`).
- **Gépi hatókör:** a regiszter kizárt párjai és a hiányzó geometriák (oszlopok, kocsik,
  teleszkópok) nincsenek ellenőrizve.
- **Elérhetőség:** döntött lerakás csak elegendő magasságban lehetséges. A tórusz alsó
  rétegeinek lejtős szakaszai e nélkül is elérhetetlenek lennének.
- **Időtörvény, vezérlő:** nincs időparaméterezés, előtolás, gyorsulás vagy szinkron;
  `NOT_ESTABLISHED`.
- **Modellszintű korlátok:** M19 2,5D régió, teljes alsólap-lefedés,
  `EXTRUSION-SYNC-01` és `PATH-REVALIDATE-01` nyitott.
- **Élő bekötés:** `PLANNED`. A PATH-BRIDGE planáris API-ja változatlan.
- **Változatlan:** a profil, a `GEOM_BOUND_V2` / `motion_5d_bound`, az M16B-javítások
  és az M17.
- **Fizikai állapot:** `NOT_QUALIFIED`.

## Következő checkpoint (CHECKPOINT-04) – javasolt pontos útvonalak

| Csoport | Fájlok |
|---|---|
| Forrás (M) | `versions/v2.0.12/source/core/machine/collision.py`, `versions/v2.0.12/source/core/machine/path_point_evaluator.py` |
| Forrás (új) | `versions/v2.0.12/source/core/learning/global_route.py`, `versions/v2.0.12/source/core/slicing/nonplanar_layers.py`, `versions/v2.0.12/source/core/slicing/nonplanar_deposition.py`, `versions/v2.0.12/source/core/slicing/nonplanar_motion.py` |
| Teszt (új) | `tests/test_evaluator_hygiene.py`, `tests/test_global_route.py`, `tests/test_nonplanar_layers.py`, `tests/test_nonplanar_deposition.py`, `tests/test_nonplanar_motion.py` |
| Szkript | `scripts/task_math_16b.py` (új), `scripts/task_math_17.py`, `scripts/task_math_18.py`, `scripts/task_math_19.py`, `scripts/task_math_20.py` (M) |
| Riport | `docs/reports/TASK-MATH-16B_REPORT.md` (új), `docs/reports/TASK-MATH-17_REPORT.md`, `docs/reports/TASK-MATH-18_REPORT.md`, `docs/reports/TASK-MATH-19_REPORT.md`, `docs/reports/TASK-MATH-20_REPORT.md` (M) |
| Gráf | `docs/reports/logics/check.md`, `docs/reports/logics/check1.md` (M) |
| Bizonyíték | `headless_results/task_math_16b/`, `headless_results/task_math_17/` (+ `models/demo_four_towers.stl`), `headless_results/task_math_18/`, `headless_results/task_math_19/`, `headless_results/task_math_20/` |
| Kizárva | `TASK-MATH-17_Codex.md` … `TASK-MATH-20_Codex.md` és a CHECKPOINT-03 52 kizárása |

Nincs commit, tag, merge vagy push. A következő lépés az áttekintés és a CHECKPOINT-04.
