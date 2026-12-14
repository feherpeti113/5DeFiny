# TASK-02.7.5 – Fejpozíció-függő határkeresés: lezárás és validálás

- **Projekt:** FiveAxis Slicer v2.0.11
- **Gépprofil:** config-v1.2, gép-ujjlenyomat `c69fab729cff2435e904`
- **Validációs futásazonosító:** `hpfinal-8a8cfe7f6abe27d7f040`
- **Dátum:** 2026-11-24
- **Minősítés:** **NOT_QUALIFIED.** Egyetlen eredmény sem fizikailag igazolt SAFE állapot.
  - A vázoszlopoknak nincs geometriája (MISSING, `NOT_FULLY_VALIDATED`).
  - A Z-kocsik és a teleszkópok `USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP` jelölésűek. Ez tervezői kizárás, nem bizonyítás.

## 0. Összefoglaló

- **A futások állapota:** mind a hat fejpozíció (C, SW, SE, NW, NE, N) G0–G3 keresése igazoltan befejezett, mindkét korábbi futásban.
  - A feladatleírásban szereplő „C: G3 részleges, a többi nem igazolt” állapot a 2. futás közbeni pillanatkép volt.
  - A 2. futás azóta teljes; a `progress` táblában mind a hat pozíciónál megvan a G0, G1, G2 és G3 lépés.
- **Az 1. és a 2. futás eltérése:** a két futás modul-ujjlenyomata eltér, az adatok viszont bitre azonosak.
  - Mind a 6 × 5 táblát összevetettem: mintákat, páronkénti távolságokat, határátmeneteket, csomópont-állapotokat és vonalhatárokat.
  - Az eltérés oka a konfigurációs azonosító és az utólagos ellenőrzés (`verify_pose`), nem a keresés.
- **Minden rácspont közvetlen kiértékelése:** mind a hat pozícióban mind a 355 752 rácspontot közvetlen geometriai kiértékelés minősítette, nem cellakövetkeztetés.
  - Pozíciónként 247–254 ezer pont csak következtetett volt; ezeket most kiértékeltem.
  - **0 eltérés** a keresés következtetéseitől.
  - A C pozícióban mind a 43 746 referencia-ütközési állapot közvetlenül ellenőrzött.
- **Határpontok:** mind a 81 621 határintervallumot ellenőriztem.
  - Mindegyik a tolerancián belül van (dőlés ≤ 0,03125°, magasság ≤ 0,0625 mm).
  - Mindkét végpontot újra kiértékeltem: ugyanazt az állapotot adták.
  - A `registry.check` 73 végpontnál nem egyezett. Mind az 5,000 mm-es hézaghatáron fellépő döntetlen (lásd 5.1); valódi eltérés 0.
- **Állapotok:** minden állapot egyértelműen besorolt; az UNKNOWN darabszám 0. Az állapotok száma mindenhol egyezik a rácspontok számával.
- **Új ellentmondás:** két szabad rácspont között 13 élen rejtett hézagsértést találtam. Fizikai érintkezés egyik esetben sincs, csak hézagsértés.
  - A hézagba legfeljebb 0,73 mm-rel nyúlnak be.
  - 11 él azimut irányú, 2 dőlés irányú.
  - Egy további élen aktuátorhatár-zseb van, nem ütközés.
  - Ok: az azimutot a kereső nem felezi, csak 5°-onként mintavételezi.
  - Ezeket feloldatlannak jelölöm (lásd 5.2).
- **Mozgástartomány a referenciához képest:** veszteség sehol nincs (0 elvesztett csomópont), nyereség minden pozícióban van.
  - A legnagyobb nyereség a front pozíciókban van (C, SW, SE: 88–96 % felszabadul).
  - A hátsó sarkokban a nyereség kisebb (NW, NE: kb. 45 %), mert ott a híd lesz az első korlát.

## 1. A hat futás állapota

### 1.1 Folyamatok és ellenőrzőpontok

- **Futó folyamatok:** a validáció kezdetén nem futott TASK-02.7.5 folyamat (`ps` szerint), így párhuzamos írás nem volt.
- **Mindkét futás adatai érintetlenek:**
  - 1. futás: `/private/tmp/claude-501/-Users-macbookpro-Downloads-FiveAxis-Slicer/d1c588e7-d048-4372-bb24-f9cfb111c8ff/scratchpad/task_02_07_05_run1/`;
  - 2. futás: `headless_results/task_02_07_05/c69fab729cff2435e904/`.
- **A validáció módja:**
  - az adatbázisokat kizárólag csak olvasásra nyitotta meg (`mode=ro`);
  - új futásazonosítóval, külön könyvtárba írt: `headless_results/task_02_07_05_final/c69fab729cff2435e904/hpfinal-8a8cfe7f6abe27d7f040/`;
  - a fájlok módosítási ideje igazolja, hogy a korábbi adatbázisokhoz és forrásokhoz nem nyúlt (lásd 6.3).

| Poz. | Fej XY (mm) | Híd Y | Lépések (1. és 2. futás) | Minták | Átmenetek | Direkt menet (02.7.5) | Gépidentitás |
|---|---|---|---|---|---|---|---|
| C | 210, 210 | 220 | G0–G3 ✓ / ✓ | 80 048 | 9 915 | 43 746 | egyezik |
| SW | 30, 30 | 40 | G0–G3 ✓ / ✓ | 81 513 | 12 387 | 43 746 | egyezik |
| SE | 390, 30 | 40 | G0–G3 ✓ / ✓ | 83 771 | 13 364 | 43 746 | egyezik |
| NW | 30, 390 | 400 | G0–G3 ✓ / ✓ | 97 736 | 15 485 | 43 746 | egyezik |
| NE | 390, 390 | 400 | G0–G3 ✓ / ✓ | 97 421 | 15 407 | 43 746 | egyezik |
| N | 210, 390 | 400 | G0–G3 ✓ / ✓ | 92 535 | 15 055 | 43 746 | egyezik |

A „Lépések” oszlop az 1. és a 2. futás állapotát mutatja. A „Gépidentitás” oszlop azt jelzi, hogy a gép-, világ- és registry-ujjlenyomat, a profilazonosító és a konfiguráció SHA-ja megegyezik-e a jelenlegivel.

### 1.2 Konfigurációs egyezés

A validáció a jelenlegi kóddal újraszámolta mind a hat 2. futásbeli keresési azonosítót (`head_position_config_id`). Mind egyezik a tárolttal:

| Poz. | Keresési azonosító |
|---|---|
| C | `hpsrch-89a4b9a10811a6a3c6d4` |
| SW | `hpsrch-4c0c431f84582333e848` |
| SE | `hpsrch-8ac69b3a7d1d122b9744` |
| NW | `hpsrch-1e5b0f0a8b2e1f4c0d84` |
| NE | `hpsrch-a975829fd9f820863ca0` |
| N | `hpsrch-71b7c76cc991c225a5fd` |

Eltérő konfiguráció esetén a script leállna.

### 1.3 A validációs futásazonosító

A validációs futásazonosító egy SHA-256 hash, amely a következőkből számolódik:
- a gépidentitás;
- a motor SHA-ja (`engine_sha256`) és a modul SHA-ja (`module_sha256`);
- a keresési beállítások;
- a pozíciók;
- a hat keresési azonosító;
- a minták tartalmi hash-e;
- a referencia-keresés azonosítója;
- a szonda paraméterei.

Eltérő azonosítóval a script a meglévő validációs adatbázist nem írja felül, hanem `SearchConfigMismatch` hibával leáll.

## 2. Az új és a régi generációk különbségei

### 2.1 Algoritmus: 1. és 2. futás

A munkanapló szerint két különbség van a `head_position_search.py`-ban:

| Elem | 1. futás (modul `523575bf…`) | 2. futás (modul `352813b7…`) | Hatás az eredményre |
|---|---|---|---|
| `module_sha256` | az egész fájl hash-e | csak a kiértékelő kód (`inspect.getsource`) | csak a keresési azonosító változik |
| `verify_pose` | a `required + 10 mm` sávban pontos egyezést várt a `registry.check`-től | a hézagig pontos egyezést vár, azon túl felső korlátot | csak a 60 mintás utólagos ellenőrzés: N 59/60 → 60/60 |

A kiértékelő (`HeadPositionEvaluator`), a generációs motor és a beállítások azonosak (`settings_equal = true`, `machine_identity_equal = true`).

### 2.2 Adatszintű összevetés az összes közös rácsponton

Az összevetés mind a hat pozícióra kiterjedt.

| Kategória | Elem | Eltérés |
|---|---|---|
| konfiguráció | `search_config_id`, `module_sha256` | 6/6 pozíció (várt, lásd 2.1) |
| algoritmus | `verify_pose` eredmény | csak N: 59/60 → 60/60 |
| mintavétel | mintahalmaz (80–98 ezer pozíciónként) | 0 csak az egyikben szereplő |
| mintavétel | átmenethalmaz | 0 csak az egyikben szereplő |
| osztályozás | minta kódja | 0 |
| osztályozás | csomóponti állapot (6 × 43 746) | 0 |
| osztályozás | vonalhatár típusa (6 × 5832) | 0 |
| numerikus | páronkénti távolságok, határok, aktuátorok, pontos dőlés | 0 (bitre azonos) |
| idő | `timings` | eltér (futásidő, nem eredmény) |

Valódi osztályozási eltérés tehát nincs. A különbség kizárólag konfigurációs és algoritmikus (az utólagos ellenőrzésben).

### 2.3 A 2. futás és a lezáró validáció különbségei

| Pont | 2. futás | Lezáró validáció | Kategória |
|---|---|---|---|
| Nem kiértékelt rácspontok | 258–276 ezer, a G0-cella egyöntetűségéből következtetve | mind közvetlenül kiértékelve | mintavétel |
| Következtetés helyessége | nem igazolt | **0 eltérés** a 6 × 247–254 ezer ponton | – |
| Kiegészítő G3 | – | 8 új rácsátmenet felezve (NW 2, NE 2, N 4) | mintavétel |
| MIXED csomópontok | külön MIXED osztály | elsődleges pár + `secondary_pair` oszlop | osztályozás (5 osztály) |
| Pontos szabad dőlés | `build_maps`: csak egyetlen átmenetet tartalmazó cellában pontos, egyébként cellaközép (±0,25°) | az első FREE → nem-FREE átmenet felezett helye | algoritmus |
| Korlát típusa | rácsponti címke (0,5°) | rácsponti **és** pontos (`exact_limited_by`) | algoritmus |

**Pontos szabad dőlés.** A pontos dőlés 178 vonalon tér el a 2. futástól, legfeljebb 0,234°-kal (C 8, SW 69, SE 52, NW 24, NE 17, N 8 vonal).
- 174 vonalon a cellában két átmenet van egymás után: VALID → CLEARANCE → OUT_OF_LIMITS. Itt a 2. futás a cella közepét adta.
- 4 vonalon (69 mm, 220° és 320°; NW, NE, N) egyetlen felezett átmenet van, a 2. futás `build_maps` függvénye mégis cellaközepet adott (23,75°).
  - Ebből kettő (220°) nem monoton vonal.
  - A másik kettőnél a cellaközép-választás okát nem vizsgáltam tovább.
  - A lezáró érték mindegyiknél a felezett és ellenőrzött határ.

**Korlát típusa.** A pontos korláttípus szerint ezekben a vonalakban az első korlát valójában ütközés, közvetlenül az aktuátorhatár előtt, ugyanabban a 0,5°-os cellában. A rácsponti címke itt OUT_OF_LIMITS-et mutatna.
- C: 4 fej, 4 híd;
- SW: 69 fej;
- SE: 52 fej;
- NW: 15 fej, 8 híd;
- NE: 11 fej, 5 híd;
- N: 2 fej, 4 híd, valamint 4 vonalon a rácsponti „híd” címke helyett a fej sért előbb.

A korábban közölt összesített számok (új szabad csomópontok, nyereségmedián) ettől nem változnak lényegesen. A medián legfeljebb 0,03°-kal tér el (NW: 1,25 → 1,22°).

## 3. A határpontok ellenőrzött pontossága

| Poz. | Intervallum | Ebből a validáció G3-kiegészítése | Szélesség > tolerancia | Újrakiértékelés eltér | `registry.check`: döntetlen / valódi hiba | Több átmenetes cella |
|---|---|---|---|---|---|---|
| C | 9 915 | 0 | 0 | 0 | 13 / 0 | 167 |
| SW | 12 387 | 0 | 0 | 0 | 14 / 0 | 472 |
| SE | 13 364 | 0 | 0 | 0 | 11 / 0 | 360 |
| NW | 15 487 | 2 | 0 | 0 | 15 / 0 | 174 |
| NE | 15 409 | 2 | 0 | 0 | 10 / 0 | 177 |
| N | 15 059 | 4 | 0 | 0 | 10 / 0 | 92 |
| **Összesen** | **81 621** | **8** | **0** | **0** | **73 / 0** | 1 442 |

**Ellenőrzött numerikus felbontás:**
- **Dőlés:** célérték 0,05°, mért legnagyobb intervallum 0,03125°, a határ bizonytalansága ±0,016°.
- **Magasság:** célérték 0,1 mm, mért legnagyobb intervallum 0,0625 mm, bizonytalanság ±0,031 mm.
- **Azimut:** a meglévő 5°-os rács szerint, felezés nélkül; a bizonytalanság ±2,5°. Az azimut irányban a határ **nincs** felezve, lásd 5.2.
- **Távolság:** a kiértékelő pontos dobozátfedést számol; a döntési tolerancia 1e-6 mm, az érintési tolerancia 1e-9 mm.

**Vonalanként (6 × 5832 = 34 992 vonal):**
- minden vonal RESOLVED, CLOSED_AT_ZERO_TILT (648 vonal pozíciónként) vagy FREE_TO_TILT_MAX;
- **UNRESOLVED_\* állapotú vonal: 0** a dőlés mentén.

## 4. Felszabadult és korlátozott mozgástartomány

### 4.1 Állapotok (5 osztály, közvetlenül kiértékelve)

Pozíciónként 355 752 rácspont: 72 azimut × 61 dőlés × 81 magasság. A rács 0…30°, −23…137 mm.

| Poz. | Keresés: direkt / következtetett | Validáció: új direkt | FREE | HEAD_TO_BED | BEAM_TO_BED | OUT_OF_LIMITS | UNKNOWN | MIXED (másodlagos pár) | Szabad arány (összes / kinematikailag elérhető) |
|---|---|---|---|---|---|---|---|---|---|
| C | 80 048 / 275 704 | 254 424 + 21 280 direkt menet | 210 028 | 1 212 | 621 | 143 891 | 0 | 0 | 59,0 % / 99,1 % |
| SW | 81 513 / 274 239 | 253 355 + 20 884 | 208 170 | 3 691 | 0 | 143 891 | 0 | 0 | 58,5 % / 98,3 % |
| SE | 83 771 / 271 981 | 251 889 + 20 092 | 206 430 | 5 431 | 0 | 143 891 | 0 | 0 | 58,0 % / 97,4 % |
| NW | 97 736 / 258 016 | 247 109 + 10 907 | 188 152 | 20 035 | 3 674 | 143 891 | 0 | 3 011 | 52,9 % / 88,8 % |
| NE | 97 421 / 258 331 | 247 060 + 11 271 | 187 631 | 21 098 | 3 132 | 143 891 | 0 | 3 606 | 52,7 % / 88,6 % |
| N | 92 535 / 263 217 | 252 792 + 10 425 | 195 452 | 13 159 | 3 250 | 143 891 | 0 | 4 075 | 54,9 % / 92,3 % |

A „direkt menet” a 02.7.5 közvetlen kiértékelése azokon a referencia-ütközési pontokon, amelyeket a keresés csak következtetett. A következtetett és a közvetlen eredmény egyik pozícióban sem tér el (0).

**Az eredetjelölések teljes listája:**
- `search_sample`: a keresés mintája;
- `direct_pass_02_7_5`: a 02.7.5 közvetlen menete;
- `validation_direct`: a lezáró validáció közvetlen kiértékelése.

Ezek összege minden pozícióban 355 752. A keresés eredeti értéke és eredete (`search_code`, `search_direct`) külön oszlopban megmaradt.

**A kinematikai elérhetőség és az ütközésmentesség külön szerepel:**
- az OUT_OF_LIMITS kizárólag aktuátor- vagy dőléshatár;
- a 143 891 OOL csomópont mind a hat pozícióban azonos, és egyezik a referenciával (`limit_state_mismatch = 0`).

### 4.2 A referenciához („fej bárhol”) képest

| Poz. | Nyert csomópont | Elvesztett | Ütközés maradt | Nyereség a fej korlátozta 3699 vonalon (medián / átlag / max, °) | Negatív nyereség |
|---|---|---|---|---|---|
| C | 41 913 | **0** | 1 833 | 3,70 / 5,60 / 19,81 | 0 |
| SW | 40 055 | **0** | 3 691 | 3,53 / 5,33 / 24,11 | 0 |
| SE | 38 315 | **0** | 5 431 | 3,41 / 5,10 / 22,42 | 0 |
| NW | 20 037 | **0** | 23 709 | 1,22 / 2,58 / 18,11 | 0 |
| NE | 19 516 | **0** | 24 230 | 1,25 / 2,50 / 16,81 | 0 |
| N | 27 337 | **0** | 16 409 | 1,92 / 3,64 / 13,52 | 0 |

A „fej bárhol” modell monotonitása így a teljes közvetlen rácson igazolt: a fejpozíciós állapot sehol sem szigorúbb a referenciánál.

### 4.3 Mi korlátoz elsőként (pontos, felezett határ alapján)

| Poz. | Fej | Híd | Aktuátor | Nincs (szabad 30°-ig / már 0°-on zárt) |
|---|---|---|---|---|
| C | 98 | 111 | 3 774 | 1 201 / 648 |
| SW | 1 000 | 0 | 2 941 | 1 243 / 648 |
| SE | 1 197 | 0 | 2 766 | 1 221 / 648 |
| NW | 1 320 | 310 | 2 830 | 724 / 648 |
| NE | 1 302 | 287 | 2 858 | 737 / 648 |
| N | 998 | 358 | 2 933 | 895 / 648 |

- **A fej az első korlát** abban az irányban, amerre az asztal fej alatti sarka emelkedik. Középen csak alacsony asztalmagasságon (Z −13…−1 mm).
- **A híd az első korlát:**
  - csak ha a híd hátul áll (Y = 400; NW, NE, N), kb. 195–245° és 300–345° között, kb. 0–93 mm-en;
  - középen (C, Y = 220) 200–220° és 325–335° között, 7–49 mm-en.
  - Ha a híd elöl áll (Y = 40; SW, SE), sehol nem korlátoz.

### 4.4 Legnagyobb elérhető dőlés

A részletes adatok vonalanként a `final_line_limits.csv` fájlban vannak.

**Azimutonként (minden asztalmagasság közül a legjobb):**
- minden azimutban elérhető a 30°-os dőléshatár valamelyik magasságon;
- kivétel a 45° (26,3° 137 mm-en) és a 135° (27,2° 137 mm-en). Mindkettő aktuátorhatár, és mind a hat pozícióban azonos;
- ezen felül az NW-ben 315°-nál 28,0° (129 mm), az NE-ben 225°-nál 27,4° (127 mm).

**Asztalmagasságonként (a legjobb azimut):**

| Z (mm) | C | SW | SE | NW | NE | N |
|---|---|---|---|---|---|---|
| −5 | 0,02° | 6,80° (210°) | 5,42° (330°) | 6,80° (210°) | 5,42° (330°) | 2,17° (90°) |
| 1 | 11,86° (210°) | 11,86° (210°) | 9,48° (330°) | 9,70° (210°) | 9,48° (330°) | 5,30° (190°) |
| 21 | 21,52° (215°) | 29,17° (210°) | 23,33° (330°) | 14,89° (200°) | 14,89° (340°) | 14,89° (200°) |
| 41 | 28,73° (220°) | 30° | 30° | 21,92° (240°) | 20,73° (300°) | 20,64° (195°) |
| 61 | 30° | 30° | 30° | 30° | 30° | 26,08° (190°) |
| ≥ 81 | 30° | 30° | 30° | 30° | 30° | 30° |

**Minden irányban egyszerre szabad dőlés (a legkisebb érték az azimutok közül):**

| Z (mm) | Referencia | C | SW | SE | NW | NE | N |
|---|---|---|---|---|---|---|---|
| 1 | 1,20° | **2,70°** | 1,23° | 1,23° | 1,23° | 1,23° | **1,70°** |
| 21 | 5,27° | **6,52°** | 5,30° | 5,30° | 5,33° | 5,33° | **6,52°** |
| 41 | 9,36° | **10,23°** | 9,36° | 9,36° | 9,39° | 9,39° | **10,23°** |
| 61 | 13,48° | 13,86° | 13,48° | 13,48° | 13,48° | 13,48° | 13,86° |
| ≥ 81 | aktuátor | = | = | = | = | = | = |

A legjobb érték mindenhol 25,9° (135 mm), aktuátorkorláttal.

### 4.5 Ábrák

- **`final_polar.png`:** a 0°-tól folytonosan szabad dőlés azimut szerint, 6 asztalmagasságon (1, 11, 21, 41, 61 és 101 mm), mind a hat pozícióra és a referenciára.
- **`final_difference_map.png`:** különbségtérkép azimut × magasság szerint, pozíciónként.
  - A szín a dőlésnyereség a „fej bárhol” referenciához képest.
  - Narancs karika: a híd az első korlát.
  - `+`: nem monoton vonal (újra szabad).
  - Szürke: nem ütközés korlátozott.

## 5. Ellentmondások és maradék hibák

### 5.1 Döntetlen a hézaghatáron (nem hiba, dokumentált)

**Hol:** 73 határvégpontnál a `registry.check` nem egyezett a kereséssel. Mind ugyanaz a helyzet:
- 0° dőlés, Z = −5,0 mm (lebegőpontosan −4,9999999999999964);
- a fej és az asztal távolsága itt **pontosan 5,000 mm**, ami épp az előírt hézag.

**Miért:**
- a `registry.check` csak a hézagon belüli párokat listázza;
- 10⁻¹⁵ mm-es kerekítéstől függően a távolságot 5,0-nak vagy végtelennek adja;
- ezért az eredmény a feldolgozási sorrendtől függ: a C pozícióban a párhuzamos futásban 13, sorosan 72 eltérést adott, mind ezen a vonalon.

**Az ütközés tényében egyeznek:** érintkezés egyik oldalon sincs, és a keresés állapota (VALID ≥ 5 − 1e-6 mm) helyes.

A validáló script ezt `margin_tie` kategóriaként külön számolja. A feltétel: minden eltérő pár keresési távolsága legfeljebb 1e-6 mm-re van az előírt hézagtól, és a registry nem ad kisebb távolságot. Bármilyen más eltérés `mismatch` lenne; ilyen nincs (0).

**Megjegyzés:** a 02.7.2 motor `verify_record` függvénye ugyanazt a túl szigorú feltételt használja. Nem javítottam, mert a motor hash-e része a keresési azonosítónak.

### 5.2 Rejtett hézagsértés rácspontok között (feloldatlan)

**Módszer: résszonda.** A szonda két VALID rácspont közötti éleket vizsgált, élenként 7 belső pontban.
- **Kiválasztás:** a legkisebb margójú élek, tengelyenként legfeljebb 1500.
- **Lefedettség:**
  - C és SW: minden 2 mm alatti margójú él;
  - SE: 1,88 mm alatt minden él;
  - NW, NE, N: 1,38–1,46 mm alatt minden él;
  - ez minden pozícióban az összes 1 mm alatti margójú élt is jelenti.

| Poz. | Szondázott él | Sértő él | Tengely | Legnagyobb behatolás a 5 mm-es hézagba |
|---|---|---|---|---|
| C, SW, SE | 2 197 / 4 132 / 4 500 | 0 | – | – |
| NW | 4 500 | 3 | azimut | 0,73 mm (híd, 215–220°, 25° dőlés, 73 mm) |
| NE | 4 500 | 2 (+1 aktuátorzseb) | azimut | 0,19 mm (híd, 315°, 22,5°, 63 mm); a 270°, 26,5°, 75 mm-es él belsejében OUT_OF_LIMITS van, nem ütközés |
| N | 4 500 | 8 | 6 azimut, 2 dőlés | 0,73 mm (híd, 215°); dőlés irányban 0,06 mm |

**A sértések jellege:**
- a 13 ütközési rés mind CLEARANCE: fizikai érintkezés (INTERSECTION) nincs;
- a végpontok margója mind 0,4 mm alatti volt;
- 22–29° dőlésnél és 63–85 mm-es asztalmagasságon jelentkeznek, a hátsó (Y = 390) fejpozíciókban.

**Ok:** az azimut irányban a kereső nem felez, mert az azimut a meglévő 5°-os adaptív rács szerint van mintavételezve. A dőlésirányú két esetben a sértés egy 0,5°-os cellán belül tűnik el, így a két rácspont között nem keletkezik átmenet, amelyet a kereső felezhetne.

**Következmény:** a rácspont FREE besorolása nem garantálja a szabad állapotot a rácspontok között. Az érintett élek a `sliver_probe` táblában vannak.

**A 02.7.6-hoz javaslom:** a rácsponti FREE állapotot csak legalább 1 mm-es margóval vagy a két szomszéd közötti finomítással fogadja el. A szondázott 1 mm feletti margójú éleken nem volt sértés; a szondázatlan élek margója a fenti küszöbök felett van.

### 5.3 Nem monoton határok

- **Dőlés mentén:** a vonal egy ütközési sáv után újra szabad lesz.
  - Érintett vonalak: SW 42, SE 42, NW 148, NE 175, N 45, C 0.
  - Két típus:
    - (a) alacsony asztalnál (Z −13…−7 mm) 0°-on a fej ütközik, de az asztal kis dőléssel (4–5°) kibújik alóla;
    - (b) a hátsó pozíciókban a fej vagy a híd egy 13–24°-os sáv után kb. 30°-ig ismét szabad.
  - A „folytonosan szabad dőlés” csak a 0°-tól az első korlátig tartó szakaszt veszi. A legnagyobb szabad dőlés bárhol a vonalon (`max_free_tilt_any_deg`) és a `reentrant` jelölés külön oszlopban van.
  - A cellán belüli többszörös átmeneteket (1442 cella) a keresés minden átmenetre külön felezte.
- **Magasság mentén:** a szabad tartomány minden (azimut, dőlés) vonalon egyetlen összefüggő szakasz (0 nem monoton vonal).
- **Monotonitásra épülő következtetés:** a lezárt eredményben nincs; minden rácspont közvetlenül kiértékelt.
  - A G0-cella-következtetés helyességét a 6 × 247–254 ezer ponton empirikusan igazoltam (0 eltérés).
  - A „fej bárhol ⊇ fejpozíció” tartalmazás mind a 6 × 355 752 ponton teljesül.

### 5.4 Továbbra is ismeretlen

- **A vázoszlopok:** nincs geometriájuk (`NOT_FULLY_VALIDATED`).
- **A Z-kocsik és a teleszkópok:** a felhasználó döntése alapján kizárva.
- **Nem mért méretek:** a híd alsó síkja (−50 mm), a fej befoglaló mérete, a sarokrögzítők.
- **Fejpozíciók:** a hat vizsgált ponton kívüli fejpozíciók; a pontok között nem szabad interpolálni.
- **Mozgás közben:** a mozgás közbeni (két fejpozíció közötti) ütközés nincs vizsgálva.

## 6. Tesztek és megváltozott fájlok

### 6.1 Regresszió

| Csoport | Eredmény |
|---|---|
| pipeline | 83 teszt, OK (köztük 8 új: `tests/test_head_position_validation.py`) |
| machine | 261 teszt, OK |
| learning | 74 teszt, OK |
| render | 6 teszt, OK |
| gui | 24 teszt, OK |
| headless + profilregresszió + beam–plate + validáció | 46 teszt, OK (külön futtatva; ugyanezek a fájlok a pipeline csoportban is futnak) |

Sikertelen vagy nem futtatott teszt: nincs; kihagyott vagy blokkolt csoport sincs.

### 6.2 Új fájlok

- **`scripts/task_02_07_05_validate.py`:** a lezáró validáció.
  - Folytatható; tiszta függvényei: `final_class`, `analyse_line`, `compare_rows`.
- **`tests/test_head_position_validation.py`:** 8 egységteszt, köztük az 5 osztályos leképezés, a vonalelemzés, a feloldatlan esetek és a futásösszevetés.
- **`TASK-02_07_05_FINAL_REPORT.md`:** ez a jelentés.
- **Kimenet:** `headless_results/task_02_07_05_final/c69fab729cff2435e904/hpfinal-8a8cfe7f6abe27d7f040/`

| Fájl | Méret | Tartalom |
|---|---|---|
| `validation.sqlite` | 292 MB | lásd alább |
| `final_line_limits.csv` | 6,0 MB | 34 992 vonal |
| `final_summary.json` | 0,1 MB | futás-audit, pozíciónkénti összesítés, 1. és 2. futás összevetése |
| `final_polar.png`, `final_difference_map.png` | – | ábrák |

A `validation.sqlite` táblái:

| Tábla | Tartalom |
|---|---|
| `direct_samples` | 1,5 millió új minta, gépállapottal (z1–z3 aktuátorok, ok, távolságok) |
| `grid` | 2,13 millió rácspont, eredetjelöléssel |
| `extra_transitions` | a validáció G3-kiegészítésének felezései |
| `transition_checks` | a határpontok ellenőrzése |
| `sliver_probe` | a résszonda eredményei |
| `line_limits` | vonalankénti határok |
| `run_diff` | a futások összevetése |
| `codes` | kódtáblák |

### 6.3 Nem változott

- A géptörzs és a forráskód: `boundary_search.py`, `head_position_search.py`, a kinematika, a géphatárok, a legacy profil, a `fiveaxis_machine_geometry_v1_2.json` és a tanulási adatbázis.
- A korábbi kimenetek: a 02.7.5 1. és 2. futásának adatbázisai, valamint a 02.7.2 és 02.7.4 referenciák.
- Ezek módosítási ideje mind korábbi a validáció kezdeténél.
- Az adatbázissémán nem változtattam: a validáció külön adatbázisba ír, a meglévő meshpointLIMITS / EVOLVE-01 táblákhoz nem nyúlt.
- Git-commit nem készült.

### 6.4 Számítási költség

| Pozíció | Közvetlen kiértékelés | Határpont-ellenőrzés | Szonda |
|---|---|---|---|
| C | 462 s | 126 s | 60 s |
| SW | 589 s | 212 s | 106 s |
| SE | 419 s | 183 s | 111 s |
| NW | 404 s | 223 s | 113 s |
| NE | 404 s | 234 s | 119 s |
| N | 444 s | 237 s | 122 s |

- **Teljes futás:** 4675 s (78 perc) 4 szálon.
- **Lezáró újrafuttatások (folytatással):** 100–229 s.
- **Csúcsmemória:** 378 MB.
- **A 72 döntetlen soros reprodukálása (C):** 620 s.

## 7. Bemenetek a TASK-02.7.6 megkezdéséhez

1. **Kanonikus állapottér** (közvetlen, 5 osztály, eredetjelöléssel):
   - `validation.sqlite → grid` (pozíció, ia, it, iz → állapot, elsődleges és másodlagos pár, d_head, d_beam);
   - rácsdefiníció:
     - azimut 0…355°, 5°-os lépés (72 érték);
     - dőlés 0…30°, 0,5°-os lépés (61 érték);
     - Z −23…137 mm, 2 mm-es lépés (81 érték; z0 = −22,999999999999996);
   - kódtáblák: `codes`.
2. **Vonalhatárok:** `final_line_limits.csv` (34 992 vonal).
   - Oszlopok: `free_tilt_exact_deg` ±0,016°, `exact_limited_by`, `max_free_tilt_any_deg`, `reentrant`, valamint a referencia- és a 2. futásbeli értékek.
3. **Határrekordok:**
   - a 2. futás `positions/<név>/search.sqlite → transitions`;
   - a `validation.sqlite → extra_transitions` és `transition_checks`.
4. **Kiértékelő új fejpozíciókhoz:**
   - `core.machine.head_position_search.HeadPositionEvaluator(profile, settings, head_xy)`;
   - teljes 6-pozíciós keresés: `scripts/task_02_07_05_head_position.py`;
   - lezárás: `scripts/task_02_07_05_validate.py`.
   - Költség: egy pozíció keresése kb. 10 perc, a teljes közvetlen validációja további kb. 12 perc 4 szálon.
5. **Kötelező óvatossági szabályok:**
   - a rácsponti FREE csak margóval vagy finomítással fogadható el (5.2);
   - a hat XY között nincs interpoláció;
   - a hézaghatár-döntetlen (5.1) nem hiba;
   - az OUT_OF_LIMITS nem ütközés;
   - minden eredmény NOT_QUALIFIED.
6. **Ujjlenyomatok:**

| Elem | Érték |
|---|---|
| Gép | `c69fab729cff2435e904` |
| Referencia-keresés | `bsrch-1b01e1698dfd0c709898` |
| 2. futás modulja | `352813b72dbaf22740a146d073b2df46554dff2d1556b04446ca2df58ea4f0f2` |
| Validáció | `hpfinal-8a8cfe7f6abe27d7f040` |
