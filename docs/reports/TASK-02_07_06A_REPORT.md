# TASK-02.7.6A – Folytonos mozgás és rejtett ütközési határok

- **Projekt:** FiveAxis Slicer v2.0.11
- **Gépprofil:** config-v1.2, gép-ujjlenyomat `c69fab729cff2435e904`
- **Előzmény:** TASK-02.7.5 FINAL (`hpfinal-8a8cfe7f6abe27d7f040`)
- **Átmenet-futásazonosító:** `mtrun-df53c9ed31c06f63cb9e`
- **Dátum:** 2026-11-24
- **Minősítés:** **NOT_QUALIFIED.** A `NO_DETECTED_VIOLATION` nem fizikai biztonsági tanúsítvány.
  - A vázoszlopoknak nincs geometriája (`NOT_FULLY_VALIDATED`).
  - A Z-kocsik és a teleszkópok továbbra is `USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP` jelölésűek.

## 0. Összefoglaló

> **Javítás (2026-11-25):** az első változat a végpontkorláttal lezárt éleket `NO_DETECTED_VIOLATION`-nek minősítette, de azoknál a pálya belsejében csak a geometriát igazolta, az aktuátor- és a mechanikai határt nem.
> - A POSE_LINEAR teljes futásban ez **3 499 248** élt érintett, egyetlen köztes aktuátorvizsgálat nélkül.
> - A megfelelőség azóta négy külön igazolásból áll: GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED (10. és 11. fejezet).
> - **Az aktuátor- és mechanikai újraellenőrzés után a végleges állapot:**
>   - JOINT_LINEAR: **3 510 755** teljesen igazolt él, 10 hézagsértés, 165 feloldatlan;
>   - POSE_LINEAR: **3 510 738** teljesen igazolt él, 13 hézagsértés, **13 aktuátorhatár-sértés**, 166 feloldatlan;
>   - `KINEMATIC_UNCHECKED`: 0.
> - Az alábbi összefoglaló JOINT_LINEAR számai ezzel egyeznek.

- **Vizsgált mozgások:** a fej XY-pozíciója a hat 02.7.5-ös pozíció egyikében rögzített; csak az asztal mozog.
  - Mind a **3 510 930** szabad–szabad rácsél ki lett értékelve, a végrehajtott pályán (JOINT_LINEAR).
  - Ez a hat pozíció összes szomszédos FREE–FREE rácspontpárja.
- **Hibás átmenet a végrehajtott pályán:** **10**, mind `CLEARANCE_VIOLATION`.
  - Pontosan a 02.7.5 résszondájának 10 ismert éle.
  - A teljes rácson **új** rejtett hézagsértés nincs.
  - Érintkezés (`INTERSECTION`) és aktuátorhatár-sértés (`ACTUATOR_LIMIT`) 0.
- **Legkisebb számított hézag:** **4,318 mm** (−0,682 mm a 5 mm-hez képest).
  - Hely: N és NW, a híd és az asztal között, 215→220° azimut, 25°, 73 mm.
- **Feloldatlan (`UNRESOLVED`):** **165** átmenet.
  - Mindegyik a pontosan 5,000 mm-es döntetlen csomópontból indul (0°, Z −5 mm) 0,5° dőlés felé.
  - Pozíciónként 33 (C-ben 0).
  - Sértést nem találtam, de a korlát csak −9,3·10⁻⁶ … −1,5·10⁻⁶ mm-ig zár, ami túllépi az 1·10⁻⁶ mm-es tűrést.
- **A 14 ismert hibás átmenet:** mind reprodukálható a pózlineáris interpolációval (POSE_LINEAR), amellyel a 02.7.5 megtalálta őket: 13 `CLEARANCE_VIOLATION` és 1 `ACTUATOR_LIMIT`.
  - A ténylegesen végrehajtott, aktuátortér-lineáris pályán (JOINT_LINEAR) ebből 10 sért.
  - A maradék 4 közül 3 hézagsértés eltűnik (+0,012 mm, +0,012 mm, +0,006 mm a legkisebb hézagtöbblet), és eltűnik az aktuátorzseb is.
  - A hiba tehát az interpolációs szabálytól függ (lásd 3.1).
- **Regresszió:** 73/73 hézaghatár-döntetlen és 8/8 G3-átmenet reprodukálva, mindkét szabállyal.
  - Párhuzamos és fordított sorrendű soros újrafuttatás: **0 eltérés**.
- **Tesztek:** minden csoport sikeres (lásd 7.).
- **A bemeneti adatok változatlanok:** a `validation.sqlite` és a `final_line_limits.csv` SHA-256-ja a futás előtt és után azonos.

## 1. Bemenetek és ujjlenyomatok

A script a 02.7.5 adatait kizárólag csak olvasásra nyitja meg (`mode=ro`). Bármely eltérésnél `SearchConfigMismatch` hibával leáll.

| Ellenőrzés | Eredmény |
|---|---|
| Gépidentitás (gép, világ, registry, profilazonosító, konfiguráció SHA) | egyezik |
| Keresőmotor (`engine_sha256`) és a fejpozíciós kiértékelő (`module_sha256`) | egyezik |
| Validációs futásazonosító | `hpfinal-8a8cfe7f6abe27d7f040` |
| Rács | 72 × 61 × 81 (5° / 0,5° / 2 mm, Z −23…137 mm) |
| `grid` | 2 134 512 rácsállapot |
| `final_line_limits.csv` | 34 992 vonal |
| `sliver_probe` (sértő) | 14 (13 hézag + 1 aktuátorzseb) |
| `transition_checks` | 81 621, ebből 73 registry-döntetlen |
| `extra_transitions` (G3) | 8 |
| Fejpozíciók | C, SW, SE, NW, NE, N; a híd Y = fej Y + 10 |

**Végpontok újraszámolása:** a teljes futás mind az **1 195 863** FREE végpontot újraszámolta, inverz kinematikával és a gyors elhelyezéssel.
- Mind egyezik a tárolt állapottal és a tárolt fej- és hídtávolsággal, 1·10⁻⁶ mm-en belül.
- Eltérő végpont: **0**.

## 2. A mozgásátmenet-ellenőrző modul

**Fájl:** `versions/v2.0.11/source/core/machine/motion_transition.py`

### 2.1 Interpolációs szabály

**`JOINT_LINEAR` – a végrehajtott pálya:**
- A gép az asztalt csak a Z1/Z2/Z3 aktuátorokkal mozgatja.
- Egy koordinált mozgás a vezérelt tengelyértékeket lineárisan és szinkron módon interpolálja: `m(u) = m0 + u·(m1 − m0)`.
- Az asztal pózát minden mintában a profil saját előre irányuló kinematikája adja.
- Ezen a pályán a dőlés, az azimut és a magasság **nem** lineáris; a pálya közepén a dőlés kisebb a végpontokénál.
- **Feltevés, nem hardveren igazolt:** a vezérlő (Klipper-vázlat, `klipper.py`) a három Z-tengelyt koordinált lineáris tengelyként hajtja.

**`POSE_LINEAR` – összehasonlítás:**
- Lineáris azimut (a rövidebb íven), dőlés és Z, mintánként inverz kinematikával.
- Ezt használja a TASK-03 `ToolpathFollower` és a 02.7.5 résszonda.
- A vezérlő csak akkor hajtja végre, ha a slicer a mozgást kis JOINT_LINEAR lépésekre bontja.

### 2.2 Mintánként vizsgált mennyiségek

- Z1/Z2/Z3 aktuátorérték.
- Mechanikai érvényesség: aktuátorút, 30°-os dőléshatár, teleszkóphossz.
- Távolságok: fej–asztal (fűtőblokk, fejburkolat), híd–asztal és keret–asztal.
- Az 5 mm-es előírt hézag, a registry 1·10⁻⁶ mm-es tűrésével.

A távolság pontos, irányított dobozok közötti távolság. A vektorizált `box_distance_fast` bitre azonos a `boundary_search.box_distance`-szel (tesztelve). Az asztal FK-alapú elhelyezése legfeljebb 1,3·10⁻⁹ mm-re tér el a `registry.place` eredményétől.

### 2.3 Adaptív mintavétel és konzervatív geometriai korlát

**A korlát:**
- Az asztal merev doboz; a fej, a híd és a keret áll.
- Két asztalhelyzet Hausdorff-távolsága legfeljebb a legnagyobb sarokelmozdulás.
- Minden pártávolság, így a hézagtöbblet (`slack = min_p d_p − 5`) is 1-Lipschitz ebben a mennyiségben.
- Egy [uᵢ, uⱼ] intervallumon ezért:

  `slack(u) ≥ (slackᵢ + slackⱼ − L) / 2`, ahol `L = 1,05 · max_sarok |cⱼ − cᵢ|`.

**Az 1,05-ös ívtényező:** ez fedi az ív és a húr különbségét, valamint az egyenetlen saroksebességet.
- Numerikusan ellenőriztem, analitikusan nem igazoltam.
- A kontrollmintán (7 200 él, 32 alpontos töröttvonal) a mért legnagyobb érték **1,0051**.
- A teljes futás csak akkor indul, ha ez 1,05 alatt van.

**Algoritmus:**
1. Kiindulás 4 intervallummal.
2. Ha egy intervallum korlátja ≥ −1·10⁻⁶ mm, lezárul.
3. Ha nem, felezés (kockázatvezérelt sűrítés), legfeljebb 2⁻¹⁷-es intervallumig és 400 mintáig.
4. Sértés esetén a legrosszabb pontot 0,01 mm-es pontossággal keresi meg.

A modul a monotonitást sehol sem feltételezi: a korlát a mozgás teljes hosszára érvényes.

**Teljes rácsnál előszűrés:** ha a két végpont alapján a teljes él korlátja már lezár, az élhez nem kell közbenső minta (`origin = endpoint_bound`). Minden más él adaptív (`origin = adaptive`).

### 2.4 Átmenetstátuszok

| Státusz | Feltétel |
|---|---|
| `INTERSECTION` | valamely mintán d ≤ 1·10⁻⁹ mm |
| `ACTUATOR_LIMIT` | valamely minta kívül esik az aktuátor- vagy mechanikai határon |
| `CLEARANCE_VIOLATION` | valamely mintán d < 5 − 1·10⁻⁶ mm |
| `UNRESOLVED` | nincs kimutatott sértés, de a korlát nem zárt (finomítási vagy mintakorlát, nem ellenőrizhető alkatrész, eltérő végpont) |
| `NO_DETECTED_VIOLATION` | nincs sértés a mintákon, és a korlát minden intervallumot lezárt; **nem SAFE**. A végleges eredményben ehhez mind a négy igazolás kell (11. fejezet). |

- Elsőbbségi sorrend: INTERSECTION > ACTUATOR_LIMIT > CLEARANCE_VIOLATION > UNRESOLVED > NO_DETECTED_VIOLATION.
- Minden észlelt jelenség megmarad egy bitmezőben (`flags`): `CLEARANCE`, `INTERSECTION`, `ACTUATOR`, `UNKNOWN`, `UNBOUNDED`, `BUDGET`, `TIE`, `ENDPOINT_MISMATCH`, `INTERIOR_DIP`, `ACT_NONMONOTONIC`.

### 2.5 Numerikus döntetlenek

- A döntetlen hézag 5 − 1,8·10⁻¹⁵ mm. Ez a meglévő szabály szerint megfelelő (≥ 5 − 1·10⁻⁶), és `TIE` jelölést kap.
- A döntés a pontos dobozgeometriából születik, nem a `registry.check`-ből, ezért nem függ a feldolgozási sorrendtől.
- A 73 eset párhuzamosan, majd fordított sorrendben sorosan, friss kiértékelővel futtatva bitre azonos eredményt adott.

## 3. Ismert hibák reprodukálása

### 3.1 A 14 hibás rácsél

| Eset | POSE_LINEAR (02.7.5 szabály) | JOINT_LINEAR (végrehajtott) | Pár |
|---|---|---|---|
| N, NW azimut 43:50:48 (215→220°, 25°, 73 mm) | CLEARANCE, −0,728 mm | CLEARANCE, **−0,682 mm** | híd |
| N azimut 58:56:54 (290→295°, 28°, 85 mm) | CLEARANCE, −0,531 | CLEARANCE, −0,488 | fej |
| NW azimut 54:53:51 (270→275°, 26,5°, 79 mm) | CLEARANCE, −0,155 | CLEARANCE, −0,202 | fej |
| N, NE azimut 63:45:43 (315→320°, 22,5°, 63 mm) | CLEARANCE, −0,186 | CLEARANCE, −0,124 | híd |
| NE azimut 53:52:50 (265→270°, 26°, 77 mm) | CLEARANCE, −0,076 | CLEARANCE, −0,122 | fej |
| N azimut 48:58:54 (240→245°, 29°, 85 mm) | CLEARANCE, −0,099 | CLEARANCE, −0,074 | fej |
| N dőlés 51:52:52 (255°, 26→26,5°, 81 mm) | CLEARANCE, −0,057 | CLEARANCE, −0,058 | fej |
| N dőlés 57:53:53 (285°, 26,5→27°, 83 mm) | CLEARANCE, −0,036 | CLEARANCE, −0,038 | fej |
| N, NW azimut 44:45:43 (220→225°, 22,5°, 63 mm) | CLEARANCE, −0,023 | **NO_DETECTED_VIOLATION**, +0,012 | híd |
| N azimut 49:55:53 (245→250°, 27,5°, 79 mm) | CLEARANCE, −0,026 | **NO_DETECTED_VIOLATION**, +0,006 | fej |
| NE azimut 54:53:49 (270→275°, 26,5°, 75 mm) – aktuátorzseb | **ACTUATOR_LIMIT** | **NO_DETECTED_VIOLATION**, +0,389 | – |

Az értékek a legkisebb hézagtöbbletet mutatják az 5 mm-hez képest. A táblázat 11 sora 14 esetet fed le, mert néhány él két pozícióban is előfordul (N és NW, N és NE).

**Értékelés:**
- **Reprodukció:** POSE_LINEAR-rel mind a 14 eset a várt státuszt adja; a végpontok mindegyike FREE.
  - Ezzel bizonyított, hogy két szabad végpont nem garantál szabad átmenetet.
- **JOINT_LINEAR-rel a sértés 10 esetben megmarad.**
  - Két esetben (+0,012 és +0,006 mm) a végrehajtott pálya hézaga épp az 5 mm fölött marad; ez szűk, de lezárt korlát.
  - Az aktuátorzseb eltűnik: a lineárisan interpolált aktuátorértékek a végpontok konvex kombinációi, így nem léphetnek ki a tartományból.
  - Ha a slicer a mozgást pózlineáris lépésekre bontja, mind a 14 hiba újra fennáll. Ezért a POSE_LINEAR szabály a modulban és az adatbázisban is megmaradt.

### 3.2 73 numerikus döntetlen és 8 G3-átmenet

| Esetcsoport | Végpontkód egyezik | Státusz | TIE jelölés | Determinizmus |
|---|---|---|---|---|
| 73 registry-döntetlen | 73/73 | 73 × CLEARANCE_VIOLATION | 73/73 | 0 eltérés |
| 8 G3-átmenet | 8/8 | 8 × CLEARANCE_VIOLATION | – | 0 eltérés |

- Ezek felezési intervallumok, és egyik végük már sért, ezért mindegyik `CLEARANCE_VIOLATION`.
- A legkisebb hézagtöbblet: döntetlenek −0,0625 mm, G3 −0,099 mm.
- Mindkét szabállyal azonos az eredmény.

## 4. A teljes rács (JOINT_LINEAR)

### 4.1 Lefedettség

| Poz. | FREE–FREE él (azimut / dőlés / Z) | Végpontkorláttal lezárt | Adaptív | Minta (adaptív) | NO_DETECTED | CLEARANCE | UNRESOLVED |
|---|---|---|---|---|---|---|---|
| C | 206 787 / 204 844 / 205 741 | 616 581 | 791 | 5 518 | 617 372 | 0 | 0 |
| SW | 204 773 / 202 944 / 203 883 | 610 676 | 924 | 6 945 | 611 567 | 0 | 33 |
| SE | 203 080 / 201 204 / 202 143 | 605 180 | 1 247 | 8 894 | 606 394 | 0 | 33 |
| NW | 184 885 / 182 820 / 183 890 | 548 790 | 2 805 | 19 404 | 551 560 | 2 | 33 |
| NE | 184 390 / 182 272 / 183 375 | 547 283 | 2 754 | 18 384 | 550 002 | 2 | 33 |
| N | 192 511 / 190 223 / 191 165 | 570 738 | 3 161 | 22 383 | 573 860 | 6 | 33 |
| **Össz.** | **3 510 930** | **3 499 248 (99,67 %)** | **11 682** | **81 528** | **3 510 755** | **10** | **165** |

**Lefedettség:**
- A szabad–szabad élek 100 %-a kiértékelt.
- A rács további 2 831 262 élének legalább egyik végpontja nem FREE (pozíciónként 1 057 032 élből). Ezek nem szabad állapotok közötti mozgások; a végpont állapota a `validation.sqlite → grid` táblában van.
- **Mozgásirányok:** az él mindkét irányban ugyanazt a pályát járja be. A JOINT_LINEAR és a POSE_LINEAR is szimmetrikus a végpontcserére, ezért irányonként egy rekord elég.

### 4.2 Hibás átmenetek

- A 10 `CLEARANCE_VIOLATION` megegyezik a 3.1 táblázat JOINT_LINEAR sértéseivel.
- A legrosszabb köztes állapot u = 0,38–0,57 között van, minden esetben a mozgás belsejében. Ez a `F_INTERIOR_DIP` jelölés: a hézag mindkét végpontnál nagyobb.
- **Legkisebb hézag:** 4,318 mm (híd–asztal, N/NW, u = 0,574). Ennél az élnél a végpontok hézagtöbblete csak +0,022 mm.
- **Nem monoton, de megfelelő átmenet:** 288 adaptív `NO_DETECTED_VIOLATION` élnek is belső hézagminimuma van; ezek a hézag nem monoton változását mutatják.
- **Legszűkebb megfelelő átmenetek:** a nem döntetlen `NO_DETECTED_VIOLATION` átmenetek közül a legkisebb hézagtöbblet 0,0001 mm, a legkisebb lezárt korlát 0,0 mm.

### 4.3 Feloldatlan átmenetek

- **Hol:** mind a 165 a 0° → 0,5° dőlésél a Z = −5 mm-es döntetlen csomópontokból, pozíciónként 33 azimutban.
- **Mit mutatnak:**
  - a minták hézagtöbblete nem negatív (a legkisebb a döntetlen végpont: 1,8·10⁻¹⁵ mm);
  - a legjobb korlát −9,3·10⁻⁶ … −1,5·10⁻⁶ mm, a 2⁻¹⁷-es finomítási határon.
- **Ok:** a mozgás pontosan a hézaghatáron indul, és a hézag lassabban nő, mint a leggyorsabb sarok elmozdulása. A Lipschitz-korlát ezért itt nem tud az 1·10⁻⁶ mm-es tűrésen belül zárni.
- **Besorolás:** determinisztikusan `UNRESOLVED` (`TIE` és `UNBOUNDED` jelölés). Ez nem bizonyított megfelelőség.
- **Z irányú döntetlen élek:** mind lezárultak. A 2⁻¹⁷-es finomítás bevezetése előtti fejlesztői futásban még 72 élt tettek ki pozíciónként.

### 4.4 Kontrollminta

A teljes futás előtt egy kontrollmintán ellenőriztem az algoritmust:
- **Méret:** pozíciónként és tengelyenként 100 véletlen és 100 legkisebb hézagú FREE–FREE él, mindkét szabállyal (7 200 kiértékelés).
- **Véletlen élek:** mind `NO_DETECTED_VIOLATION`; 5 minta élenként.
- **Legkisebb hézagú élek, JOINT_LINEAR:** 2 sértés (a 3.1-ből ismert élek), 165 feloldatlan (a 4.3-ban leírt döntetlenek), a többi lezárt.
- **Ívtényező:** legfeljebb 1,0051 (azimut, POSE_LINEAR).

## 5. Adatbázis

**Fájl:** `headless_results/task_02_07_06a/c69fab729cff2435e904/mtrun-df53c9ed31c06f63cb9e/transitions.sqlite` (347 MB, séma v1)

| Tábla / nézet | Tartalom |
|---|---|
| `meta` | ujjlenyomat, `run_id`, sémaverzió, rács, bemeneti audit (hash-ek, rekordszámok), futásidők, `qualification = NOT_QUALIFIED` |
| `runs` | kampány (regression, regression_repeat, control, full), szabály, pozíció, fej XY, híd Y, konfigurációazonosító (`mtrans-…`), beállítások |
| `nodes` | 1 195 863 FREE végpont: Z1–Z3, hézagok, a tárolt értékek és az eltérés |
| `grid_transitions` | 3 518 130 rácsátmenet: kiinduló és cél állapotazonosító, státusz, jelölések, mintaszám, legkisebb hézagtöbblet és távolság, pár, legrosszabb u, korlát, finomság, eredet |
| `transition_detail` | 19 262 adaptív és esetátmenet: legrosszabb köztes állapot (Z1–Z3, póz), páronkénti minimumok, sértéstartomány, intervallumok, aktuátormargó, futásidő |
| `case_transitions` | 380 regressziós eset (95 eset × 2 szabály × 2 futás): várt és kapott státusz, `reproduced`, forrásrekord |
| `control_metrics` | kontrollminta: réteg, végpontkorlát, ívtényező, idő |
| `samples` | 15 129 minta minden hibás, feloldatlan és regressziós átmenethez |
| `codes`, `v_grid_transitions` | kódtáblák; olvasható nézet (fejpozíció, szabály, póz, státusznév) |

- **Visszakereshetőség:**
  - a `v_grid_transitions` nézet minden átmenethez megadja a fejpozíciót, a szabályt, a konfigurációazonosítót és a kiinduló pózt;
  - a `nonfree_transitions.csv` az összes nem `NO_DETECTED_VIOLATION` átmenetet tartalmazza;
  - a `transition_summary.json` az összesítést tartalmazza.
- **A végpontkorláttal lezárt átmenetek legrosszabb állapota** maga a gyengébbik végpont (`worst_u` 0 vagy 1), amelynek teljes gépállapota a `nodes` táblában van.
- **Felülírás elleni védelem:** a `validation.sqlite` csak olvasásra nyílik meg. Eltérő ujjlenyomattal az átmenet-adatbázis nem folytatható (`SearchConfigMismatch`).

## 6. Erőforrásigény

| Fázis | Falióra | CPU | Megjegyzés |
|---|---|---|---|
| verify | 4 s | 2 s | hash-ek, számok, ujjlenyomatok |
| regression | 51 s | 59 s | 2 × 2 × 95 eset; POSE_LINEAR kb. 1,8× drágább |
| control | 518 s | 1 307 s | 7 200 kiértékelés + ívtényező |
| full (JOINT_LINEAR) | 2 051 s (34 perc) | 5 731 s | pozíciónként 287–478 s, ebből 250–460 s a végpontok újraszámolása |
| report | 9 s | 8 s | – |

- **Futtatás:** 4 folyamat.
- **Csúcsmemória:** a fő folyamat 435 MB (egy pozíció sarokpont-tömbje), a dolgozók kb. 30 MB.
- **Költségek:**
  - egy minta kb. 2,2 ms;
  - egy adaptív él átlagosan 7 minta;
  - a véletlen élek 5 mintával zárulnak.
- **Megszakítás és folytatás:**
  - SIGINT/SIGTERM esetén a folyamat a jelenlegi köteg után menti az eddigieket, és 130-as kóddal kilép;
  - újraindításkor a kész pozíciókat (`progress`) és a már tárolt átmeneteket átugorja.
- **Memóriahasználat:** az átmenetek nincsenek egyszerre a memóriában. Pozíciónként csak a végponttömbök vannak ott; az adaptív éleket 25-ös kötegekben dolgozza fel.
- **A POSE_LINEAR teljes futás** (felhasználói kérésre) 2 350 s és 6 720 CPU-s alatt készült el.
  - Az SW pozíciónál egy párhuzamos olvasás miatt `database is locked` hibával leállt, majd a checkpointból folytatódott; a kész pozíciókat nem számolta újra.
  - Azóta az írókapcsolat 600 s várakozási idővel nyílik.
- **Kiegészítő fázisok:**

  | Fázis | Falióra | CPU |
  |---|---|---|
  | `kinematic` (mintavételes keresztellenőrzés) | 37 s | 98 s |
  | `certify` (élprofilok és élenkénti igazolás) | 1 405 s | – |

## 7. Tesztek

A futtatás módja: `scripts/run_tests.py`, minden csoport külön folyamatban, 2026-11-25-én, a végleges kóddal.

| Csoport | 02.7.5 alapállapot | Most | Eredmény |
|---|---|---|---|
| pipeline | 83 | **104** (+10 `tests/test_motion_transition_study.py`, +11 `tests/test_logcode.py`) | OK |
| machine | 261 | 272 (+11 `test_motion_transition.py`) | OK |
| learning | 74 | 74 | OK |
| render | 6 | 6 | OK |
| gui | 24 | 26 | OK |

- Sikertelen, kihagyott vagy blokkolt teszt: nincs.
- A meglévő tesztek eredménye nem romlott.
- A gui csoport +2 tesztje egy e feladatokon kívüli módosításból származik (`core/ui/test_machine_profile_gui.py`).

**Új tesztek:**
- `core/machine/test_motion_transition.py` (11 teszt). Lefedi:
  - a gyors távolság bitre egyezését;
  - az FK-elhelyezés és a végpontállapot egyezését a keresővel;
  - hogy szabad végpontok mellett is lehet hibás az átmenet;
  - az aktuátorzseb szabályfüggését;
  - a lineáris aktuátorpályát;
  - a döntetlen determinizmusát;
  - hogy az UNRESOLVED megmarad;
  - a státusz-elsőbbséget, és hogy nincs SAFE státusz;
  - a korlátot és az ívtényezőt;
  - a gépgeometria változatlanságát;
  - a konfigurációazonosítót.
- `tests/test_motion_transition_study.py` (10 teszt). A kinematikai igazolás két tesztje: a Z-affinitás, valamint a régi NE- és az új SW-aktuátorzseb reprodukálása profilból (POSE_LINEAR alatt sért, JOINT_LINEAR alatt nem). Ezen felül lefedi:
  - az állapotazonosítókat és a szomszédokat;
  - az él- és intervallumpózokat;
  - a vektorizált szűrés egyezését;
  - a bemeneti számokat és ujjlenyomatokat;
  - a csak olvasható megnyitást;
  - a regressziós esetek teljességét;
  - a megszakítást és a folytatás azonosítóját.

**Változatlan maradt:**
- a kinematika, a gépgeometria és a v1.2 gépprofil;
- a `boundary_search.py` és a `head_position_search.py`, így a motor- és modul-hash-ek egyeznek a 02.7.5-ös értékekkel;
- a `validation.sqlite` és a `final_line_limits.csv` (SHA-256 egyezik).

**A munka során:**
- genetikus optimalizálás nem indult;
- Git-commit nem készült;
- egy korábbi fejlesztői futáskönyvtárat (`mtrun-d75baea217432e33ee97`, régebbi `min_du`) töröltem, mert a kód módosítása után elavult.

## 8. Fájlok

| Fájl | Szerep |
|---|---|
| `versions/v2.0.11/source/core/machine/motion_transition.py` | átmenet-ellenőrző modul |
| `versions/v2.0.11/source/core/machine/test_motion_transition.py` | modultesztek (machine csoport) |
| `scripts/task_02_07_06a_transitions.py` | futtató: verify / regression / control / full / report |
| `tests/test_motion_transition_study.py` | script- és tárolástesztek (pipeline csoport) |
| `headless_results/task_02_07_06a/<fp>/mtrun-df53c9ed31c06f63cb9e/` | `transitions.sqlite`, `transition_summary.json`, `nonfree_transitions.csv` |

## 9. Következtetések a TASK-02.7.6B-hez

1. **A FREE rácspontok közötti mozgás nem automatikusan szabad.** A végrehajtott pályán 10 él sérti a hézagot, legfeljebb 0,68 mm-rel, mind a hátsó fejpozíciókban (N, NW, NE), 22,5–29°-on és 63–85 mm-en.
2. **Az interpolációs szabály része a biztonsági döntésnek.**
   - A pózlineáris lépések (TASK-03 follower) további 3 hézagsértést és egy aktuátorzsebet okoznak.
   - A slicernek és a vezérlőnek ugyanazt a szabályt kell használnia, amelyikkel az ellenőrzés futott.
3. **A hézaghatáron (döntetlen) induló mozgás nem igazolható** 1·10⁻⁶ mm-es tűréssel. Javaslat: üzemi margó a pontosan 5,000 mm-es állapotokra, vagy ezek kerülése.
4. **A 02.7.6B-ben a fej is mozog.** Ott a híd és a fej doboza is mozog, így a Lipschitz-korlátba a fej sebességét is bele kell számítani; a mostani modul erre nem terjed ki.
5. **A gép fizikai minősítése továbbra is NOT_QUALIFIED.**

## 10. A teljes rács POSE_LINEAR szabállyal

A futás ugyanazt a 3 510 930 FREE–FREE élt értékelte ki, ugyanazzal a végpontkorláttal és adaptív mintavétellel. A végeredményt a 11. fejezet kinematikai igazolása után közlöm.

| Poz. | NO_DETECTED (teljesen igazolt) | CLEARANCE | ACTUATOR_LIMIT | UNRESOLVED |
|---|---|---|---|---|
| C | 617 369 | 0 | 3 | 0 |
| N | 573 856 | 8 | 1 | 34 |
| NE | 550 000 | 2 | 2 | 33 |
| NW | 551 558 | 3 | 1 | 33 |
| SE | 606 391 | 0 | 3 | 33 |
| SW | 611 564 | 0 | 3 | 33 |
| **Össz.** | **3 510 738** | **13** | **13** | **166** |

- **Hézagsértés:** a 13 sértés pontosan a 02.7.5 résszondájának 13 ismert éle; új hézagsértés nincs.
- **Legkisebb hézag:** 4,272 mm (−0,728 mm), N/NW, 215→220°, 25°, 73 mm, a híd és az asztal között.
- **Feloldatlan:**
  - 165 a döntetlen csomópontból induló dőlésél (mint JOINT_LINEAR-nél);
  - 1 geometriai eset: N, azimut 270→275°, 11,5°, 35 mm. A mintakorlát (400) elfogyott, a legkisebb talált hézagtöbblet +0,000132 mm.
- **Az előszűrés számai:**
  - végpontkorláttal lezárt él: **3 499 248** (azimut 1 167 909, dőlés 1 162 142, z 1 169 197), mind köztes minta nélkül;
  - adaptív él: 11 682.
  - A szám azért egyezik a JOINT_LINEAR értékkel, mert az előszűrés csak a két végpontot használja, és a végpontok azonosak. A pályát az előszűrés nem nézte; ezt pótolja a 11. fejezet.

## 11. Kinematikai hiány és külön igazolások

### 11.1 A hiány

- A végpontkorlát csak a geometriai hézagot igazolja.
- Az adaptív mintavétel az aktuátor- és mechanikai határt csak a mintapontokban nézte, a minták között nem.

| Szabály | Előszűrt él köztes aktuátorvizsgálat nélkül | Adaptív él (mintánként vizsgálva, korlát nélkül) |
|---|---|---|
| JOINT_LINEAR | 3 499 248 | 11 682 |
| POSE_LINEAR | **3 499 248** | 11 682 |

**JOINT_LINEAR:** az aktuátorhatár itt bizonyítottan nem sérülhet, mert a köztes értékek a végpontértékek konvex kombinációi. A mechanikai határ (30°-os dőlés, teleszkóphossz) viszont itt is igazolatlan volt.

### 11.2 Négy külön igazolás

Minden átmenet `flags` mezője külön biteket kap. Ezek hozzáfűzött kódok; a meglévő kódok jelentése nem változott.

| Bit | Igazolás |
|---|---|
| 1024 | `GEOMETRY_OK` |
| 2048 | `ACTUATOR_OK` |
| 4096 | `MECHANICS_OK` |
| 8192 | `INTERPOLATION_CHECKED` |
| 16384 | `KINEMATIC_UNCHECKED` |

- **Szabály:** `NO_DETECTED_VIOLATION` csak akkor lehet a státusz, ha GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED.
  - Igazolt sértés esetén a státusz a megfelelő sértés.
  - Ha valamelyik feltétel ismeretlen, a státusz `UNRESOLVED`. Ha az ismeretlen az aktuátor vagy a mechanika, ezen felül `KINEMATIC_UNCHECKED` jelzőt is kap.
- **Nyomonkövethetőség:**
  - az eredeti geometriai eredmény változatlanul megmarad a `geo_status` és `geo_flags` oszlopban;
  - az igazolások alapja a `certificate_basis` táblában van;
  - az élenkénti nézet: `v_certificates`.

**Az igazolások alapja:**

| Igazolás | Szabály, tengely | Alap |
|---|---|---|
| GEOMETRY_OK | mind | a Lipschitz-korlát minden intervallumot lezárt (1,05-ös ívtényező, numerikusan ellenőrizve) |
| ACTUATOR_OK | JOINT_LINEAR | **bizonyítás:** a köztes érték a két végpontérték konvex kombinációja |
| ACTUATOR_OK | POSE_LINEAR, z | **bizonyítás:** az IK aktuátorérték `F(azimut, dőlés) + Z`, a Z-mozgás tehát lineáris |
| ACTUATOR_OK | POSE_LINEAR, azimut/dőlés | élprofil: `kezdő motorok + D(u)`, ahol D független Z-től; 128 intervallum + 2× görbületi korlát (legfeljebb 3,0·10⁻⁵ mm) |
| MECHANICS_OK | mind, z | **bizonyítás:** a közös aktuátoreltolás csak eltolja az asztalt; a dőlés és a teleszkópsugarak állandók |
| MECHANICS_OK | mind, azimut/dőlés | élprofil, lásd alább |
| INTERPOLATION_CHECKED | mind | a futás szabálya alkalmazva; az él profilja létezik, és a tárolt végponti motorértékek közös eltolással (≤ 1·10⁻⁶ mm) illeszkednek rá |

**MECHANICS_OK az azimut- és dőlésélekre:**
- **Dőlés:** nem haladja meg a nagyobbik végpontét.
  - POSE_LINEAR-nél azért, mert lineáris.
  - JOINT_LINEAR-nél azért, mert az asztalsík a három Z-kocsicsuklón megy át rögzített XY mellett. A gradiens így affin u-ban, a nagysága konvex.
  - Mind a 17 424 profil 129 pontján ellenőrizve: a legnagyobb túllépés 2,1·10⁻¹⁴°.
- **Teleszkópsugár:** legalább 117,7 mm.

**A Z-függetlenség ellenőrzése:**
- 3 000 véletlen (azimut, dőlés) mellett 4–4 Z-értéken az aktuátorérték meredeksége pontosan 1,000 mindhárom aktuátorra, a maradék legfeljebb 1,6·10⁻¹¹ mm.
- Élenként is ellenőrizve: a tárolt végponti motorértékek egyetlen közös eltolással illeszkednek a profilra. Eltérés: 0.
- **Következmény:** 2 × 8 712 élalak-profil lefedi mindkét szabály összes azimut- és dőlésirányú élét (4 681 466 él); a 2 340 394 z-élet a bizonyítás fedi. Együtt ez a 7 021 860 él (2 × 3 510 930).

### 11.3 Az eredmény

| | JOINT_LINEAR | POSE_LINEAR |
|---|---|---|
| Teljesen igazolt (`NO_DETECTED_VIOLATION`) | **3 510 755** | **3 510 738** |
| `CLEARANCE_VIOLATION` | 10 | 13 |
| `ACTUATOR_LIMIT` | 0 | **13** |
| `UNRESOLVED` | 165 | 166 |
| `KINEMATIC_UNCHECKED` | 0 | 0 |
| Aktuátorállapot ismeretlen / mechanika ismeretlen | 0 / 0 | 0 / 0 |

**Mintavételes keresztellenőrzés (`kinematic_checks`):** az IK-t 17 pontban számolja; a POSE_LINEAR élek közül azokra futott, amelyeknél a végponti aktuátormargó 0,5 mm alatt van (13 172 él), plusz 2 700 véletlen él.
- Pontosan ugyanazt a 13 sértő élt találta, mint a profilos igazolás.
- A pálya legfeljebb 0,237 mm-rel tér el a húrtól. Ez nagyobb az első becslés 0,13 mm-énél, ezért a 0,5 mm-es küszöb önmagában nem lett volna bizonyíték.

### 11.4 Aktuátorhatár-sértések (POSE_LINEAR)

A kinematika független a fejpozíciótól. Ugyanaz az élalak minden pozícióban sért, ahol mindkét végpontja FREE.

| Él: azimut, dőlés, Z | Aktuátor | u | Számított érték | Határ | Túllépés | Pozíciók |
|---|---|---|---|---|---|---|
| 40→45°, 18°, 85 mm | Z1 | 0,461 | 6,9869 mm | 7 mm | 0,0131 mm | C, N, NE, NW, SE, SW |
| 270→275°, 13,5°, 25 mm | Z3 | 0,602 | 6,9752 mm | 7 mm | 0,0248 mm | C, SE, SW |
| 270→275°, 26,5°, 75 mm | Z3 | 0,359 | 6,9965 mm | 7 mm | 0,0035 mm | C, NE, SE, SW |

- **A régi NE-zseb** a harmadik sor; a 02.7.5 résszondája csak NE-ben vizsgálta.
- **Az „új SW-zseb”** az első sor; mind a hat pozícióban jelen van.
- **A második sor** eddig ismeretlen volt.
- Mindhárom az alsó, 7 mm-es aktuátorhatárt lépi át, legfeljebb 0,025 mm-rel.
- **JOINT_LINEAR:** egyik sem jelentkezik, mert ott a köztes aktuátorérték konvex kombináció.
- A végponti motorértékek a `kinematic_findings` táblában vannak.

### 11.5 Új táblák

| Tábla | Tartalom |
|---|---|
| `kinematic_checks` | 52 327 mintavételes ellenőrzés (jelölt és kontroll), előző és új státusszal |
| `edge_profiles` | 17 424 élalak-profil: Dmin/Dmax aktuátoronként, helyük, görbületi hiba, mechanikai korlát |
| `kinematic_findings` | 13 aktuátorhatár-sértés: pontos koordináták, aktuátor, érték, határ, túllépés |
| `certificate_basis` | az igazolások alapja |
| `v_certificates` | élenkénti igazolás-nézet |
