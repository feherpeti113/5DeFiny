# STRAND-05-FIX-01 – A rész: hibagráf, célzott újratervezés, költség, export

**Állapot: az A rész elkészült, a B rész (GUI-STRAND-3D-01) nem indult el.** Minden új képesség opt-in, alapból kikapcsolt. Kikapcsolva az eredmények a STRAND-05-tel bitre azonosak (6.2).

- Gyártási státusz: `NOT_QUALIFIED`.
- Kísérlet: `PREVIEW_ONLY`.
- Gyártási export: `EXPORT_REFUSED`.
- Nincs G-kód és nincs gépi parancs.
- Az élő tudástárakat (`geometry_knowledge`, `learning_db`) a feladat nem nyitja meg.
- Nincs commit, tag és push. A regiszterbejegyzések PENDING állapotúak.

| Kérdés | Eredmény |
|---|---|
| Reprodukció | Az export (`fed4348c…`, két azonos mappa) visszaolvasva. Az S0 újraépítve: 2039 lépés és 1938 átmenet, **bitre azonos** (1.2). |
| Első hiba | 1158. lépés, `L5:BH.r2`, `SUPPORT_BRIDGE_TOO_LONG`, fizikai hídfeszítés 5,526403 mm (határ 5,0). A mellette álló `DEPENDENCY_NOT_MET:3` nem hiányzó anyag: 3 reprezentációs álnév (2.1). |
| Hibagráf | 100 hiba = **5 ROOT** (L5: BH, BG, BD, BF, BE `.r2`; hidak 5,526403–5,526413 mm) + **95 CASCADE_CANDIDATE**. Mindegyik pontosan egy ROOT-tól függ, ROOT-onként 19 (2.1). |
| Csoportok | Kontúr, irány, előző anyag és támaszfutás szerint mind az 5 egység azonos. Az akadályok szerint két csoport: {BH, BG, BD, BE} és {BF} (2.2). |
| Olcsó egységpróbák | Fordítás, varrat, vágás támaszpontban / hídvégen / hídban, az ablak saját bontásai: **mind NO_HELP**. A fizikai feszítés mindenhol 5,526403 mm. A sorrendkorlát **PROVEN_NO_ORDER_HOLDS_IT**, S3/S4-re is (3.1). |
| Újraszeletelés | **4×0,05: EXCLUDED_THICKNESS** (a sáv 0,137–0,191 mm, negyedelve 0,034–0,048 mm < 0,05). **2×0,10: mind az 5 egység ACCEPTED_CANDIDATE.** Nincs összeolvadás és nincs idegen test, a hézag ≥ 0,575 mm (3.2). |
| Dőlés (meglévő térkép) | 5 egység × 8 jelölt: **mind NO_HELP**. A vastagsági szabály a szigeten csak 0–1,25° dőlést enged, a térkép legkisebb lépése 2,5°. A változatlan kontúrhoz tartozó pózok egy része FEASIBLE, de az alátámasztás változatlanul REJECTED (3.3). |
| Hídhatár-érzékenység | 5,0 / 5,5: a 100 hiba marad. 5,6 / 6,0: mind a 100 megszűnik, új nincs. **Ez nem javítás**, az aktív határ 5,0 marad (3.4). |
| Javítás + teljes visszajátszás | Az 5 sziget 2×0,10-re szeletelve. Inkrementális folt (36,6 s) = teljes újraszámolás (144,2 s), azonos ablak. **Az S0 az eredeti ellenőrzővel COMPLIANT**, 100%. 75 kaszkád CAUSAL_CONFIRMED, 20 REPLACED_BY_REPAIR. Minden szülő pontosan egyszer szerepel (3.5). |
| Költség | Lásd 4. A GUI-futás „Teljes” (referencia) keresést kapott a felhasználótól, nem hibából. A kutatás (S2X + 7 TILT) a 26 284 s 87%-a, és az alapjával azonos támaszhibán bukott. |
| Export | `STRAND_PLAN_EXPORT_V1`, visszaolvasva és ellenőrizve (5). |
| Tesztek | Új: 34/34. Érintett pipeline wrapperek (STRAND-03/04/05, PERF-02): 123/123. GUI-csoport: 230/230. Harness: 124/124. Mind 0 kihagyással. Discover-only: 6/6 = regiszter. A többi csoport nem futott (6.4). |

**Keretek:**

- Ág: `evolve-03`, bázis `4840d4c` (STRAND-05, tag `strand-05`).
- Gép: Intel Mac (i5-6267U, 4 szál, 8 GB), macOS 12.7.6, Python 3.9.6. **Raspberry Pi 4-en semmi nincs mérve.**
- Az időmérések egyenként, külön folyamatban, egymás után futottak (`chain.log`). Saját futásaim nem fedték át egymást. A gépen futó más alkalmazások terhelését nem tudtam kizárni: az S4-mérés alatt memórianyomás volt (4.3).
- Az eredeti GUI-exportokat a feladat nem módosította. Minden kimenet a `headless_results/strand_05_fix_01/` alatt van.
- **Előtte/utána táblák:**
  - `A_measurements.csv`: 43 sor. Oszlopok: csoport, mérés, előtte, utána, egység, azonos bemenet, azonos bizonyítási szint, forrás, megjegyzés.
  - `replay/before_after.csv`: a 100 hiba sorsa a javítás után.
  - Gyorsításnak csak azt nevezem, ahol a bemenet és a bizonyítási szint is azonos.

## 1. Reprodukció és első hiba (A.1)

### 1.1 Bemenet

| Tétel | Érték |
|---|---|
| Futás | `logs/slicer_runtime_0152.log`, 2026-12-19 09:32:53 (UTC) indítás, params `81a81382…` |
| Exportok | `headless_results/strand_03/gui_exports/20261219-200046-907881` és `…200414-094125`: mind a 6 fájl bájtra azonos, digest `fed4348c…` |
| Modell | `chainmail_flowalistik_sample.stl` (9708 lap, 25 test), robusztus geometria, AUTO talp B00, elhelyezett háló `4288347f…` |
| Szeletelés | S2_VARIABLE_TILT „model” 3°, lépés 0,2 mm, szélesség 0,4 mm, kitöltés 20%, sorozat `seq-d98d89b2…` |
| Ablak | L0 a korábbi réteg, L1–L8 az ablak. 3019 elem, 4259 anyagbejegyzés. |
| Kapcsolók | S2X + TILT be, keresés „Teljes” (referencia), S3 + S4 (W = 8) |

### 1.2 Visszaolvasás és újraépítés

| Mérés | Export | Újraépítés |
|---|---|---|
| S0 lépések / lerakott / elutasított | 2039 / 1939 / 100 | 2039 / 1939 / 100 |
| Felépült pálya | 95,140317% | 95,140317% |
| Első hiba | 1158. lépés, `L5:BH.r2` | ugyanaz |
| Lépéssorok és átmenetek (1938) | – | **bitre azonosak** |
| Becsült nyomtatási idő (`total_s`) | 426,58 s | 426,58 s |

- Az újraépített ablak paraméter-, háló- és sorozatazonossága egyezik (`rebuild/rebuild.json`).
- Előkészítés: 201,3 s. Az S0 szimulációja 292,6 s volt, csúcsmemória 379 MB.
- Az ablak a repón kívüli gyorsítótárban van (pickle, 7), így a további parancsok nem építik újra.
- A GUI 39 stratégiás, 26 284 s-os futását nem ismételtem meg. Csak az S0 és a vizsgált keresések futottak újra.

## 2. Hibagráf (A.1)

### 2.1 Ok-okozati osztályok

`strand_repair.diagnose` az eredeti szál- és szakaszazonosítókkal dolgozik. A szigetbetűk nem kulcsok, csak címkék.

**ROOT – 5 egység.**

- Ezek az L5 hurkai: `BH.r2`, `BG.r2`, `BD.r2`, `BF.r2`, `BE.r2`. Szálazonosítók a 6.3 táblában.
- A végállapotban (az ablak teljes anyaga jelen) is `REJECTED / BRIDGE_TOO_LONG`.
- A lefedés monoton a jelen levő anyagban, és a hurok nem kap horgonyjóváírást. Így a végállapot minden sorrendet felülről korlátoz: **egyik sorrend sem tartja meg** (S3 és S4 sem).

**Bizonyíték (BH).**

- Egy laza futás: 75–131. minta, ív 6,971–12,498 mm, fizikai feszítés **5,526403 mm**.
- Z-tartomány 0,966–1,000 mm, vastagság 0,137–0,168 mm.
- Megtámasztott futás 25,016 mm, a hurok 82,5%-a támasztott.

**CASCADE_CANDIDATE – 95 elem.**

- Mindegyik végállapotban megtartott, de egy fizikai előfeltétele nem rakódott le, mert elbukott.
- Mindegyik pontosan egy ROOT-hoz tartozik, ROOT-onként 19.
- Rétegenként: L5 20, L6 25, L7 25, L8 25. Fajta szerint: 80 kitöltés és 15 kerület.
- A visszajátszás előtt ez csak együttes előfordulás. Ok-okozati állítás a javítás utáni újrajátszással lett belőle (3.5).

**ORDER_CANDIDATE, OTHER_STAGE: 0.** Nem igazolt lerakás nincs.

**Álnév-függőség.** Az első hiba ellenőrzője a `DEPENDENCY_NOT_MET:3` mellett hiányzó bejegyzéseket is számolt (`checker_missing_count` 3). Mindhárom az `L4:P` hurok (`str-e6207e48…`) egy-egy darabjának bejegyzése, a hurok viszont egészben rakódott le.

- A bontásokra hivatkozó függőség a szülő anyagát jelenti. `REPRESENTATION_ALIAS`-ként teljesül.
- Hiányzó fizikai előfeltétel nincs. Ugyanez igaz mind az 5 ROOT-ra.

### 2.2 Ismétlődő egységek

Az aláírás elemei: eltolásinvariáns alakhash, hossz, terület, irány, a híd húrjának iránya, laza és támasztott futások, alatta tartó szigetek, oldalsó akadályok (3 mm-en belül), idegen szigetek alatta.

| Csoport | Tagok | Oldalsó akadály | Idegen sziget alatta | Legkisebb hézag |
|---|---|---|---|---|
| G1 | L5: BH, BG, BD, BE `.r2` | 2 | 2 | 0,6 mm |
| G2 | L5: BF `.r2` | 1 | 1 | 0,6 mm |

- A kontúr, az irány, az előző anyag és a támaszfutások mind az 5 egységnél azonosak: laza 5,53 mm, támasztott 82,5%.
- Egy csoport megoldása csak jelölt. A 2×0,10-es újraszeletelést mind az 5 egységen külön ellenőriztem (3.2).

## 3. Célzott újratervezés (A.2)

### 3.1 Olcsó próbák egy egységen

A kontroll az első hibáig változatlan. A fizikai feszítést a **szülő hurkon** mértem, darabhatárnál nem nullázódik: egy kettévágott híd egy híd marad.

| Próba | Eredmény |
|---|---|
| BASELINE, REVERSE | NO_HELP, 5,526403 mm |
| SEAM_MID_LONGEST_SUPPORTED, SEAM_AT_BRIDGE_START | NO_HELP, 5,526403 mm |
| CUT_AT_SUPPORTED_POINTS (a leghosszabb támasztott futás 1/3, 2/3) | NO_HELP, 5,526403 mm |
| CUT_AT_BRIDGE_ENDS (±2 minta) | NO_HELP, 5,526403 mm |
| CUT_INSIDE_BRIDGE | NO_HELP. A szabály darabonkénti mérése rövidebb hidat látna, de a fizikai feszítés 5,526403 mm marad. **Nem fogadható el.** |
| WINDOW_SPLIT_PRIMARY / _ALTERNATIVE | NO_HELP, 5,526403 mm |
| Sorrendkorlát (S3, S4) | **PROVEN_NO_ORDER_HOLDS_IT** (végállapot REJECTED, monoton lefedés) |

Mind az 5 egységre azonos (`diagnose/unit_trials.json`).

### 3.2 Valódi újraszeletelés az STL-ből

A sáv a szigetek alatt ténylegesen 0,1369–0,1906 mm vastag (az S2 rámpa ék alakú rétegei).

- **4×0,05:** a résrétegek 0,034–0,048 mm-esek lennének. Ez a tulajdonosi szabály (0,05–0,30 mm) alatt van: **EXCLUDED_THICKNESS**, építés nélkül.
- **2×0,10:** 0,068–0,095 mm-es alrétegek. Az alrétegek építése 16,1 s, az ellenőrzésekkel együtt 51,6 s.

A sáv két alrétegét (`sg.build` az alatta levő réteggel mint varrathorgonnyal) szigetenként ellenőriztem:

| Ellenőrzés | Eredmény (mind az 5 egység) |
|---|---|
| Átmeneti síkok | az alsó sík = L4 felső síkja, a felső sík = L5 felső síkja, bitre |
| Test (25 lánctag) | minden alréteg a saját testében (13, 8, 3, 23, 18). **Nincs összeolvadás, nincs idegen test.** |
| Zártság, lyukak | zárt hurkok, lyukszám 0 → 0. A 2. alréteg nyaka 2 szigetre válik: TOPOLOGY_CHANGED, ez esemény, nem ok az elvetésre. |
| Vastagság | 0,0685–0,0953 mm, a szabályon belül |
| Héj | kontúr-Hausdorff ≤ 0,1025 mm. A sáv fedetlen héjrésze 4,81% → 5,08% / 5,00%. A bead legfeljebb 0,0009 mm-re lóg ki a metszetből. |
| Hézag a szomszédokhoz | 0,5754 / 0,6015 mm (eredetileg 0,5755). Az eltérés 0,0001 mm, a 0,02 mm-es tűrésen belül: nincs CLEARANCE_REDUCED. |
| Térfogat | 4,238 → 4,352 mm³ (+2,68%) |
| Kettős lerakás | 0,1396 → 0,0719 mm³ |

### 3.3 Dőlés a meglévő dőléstérképen

A jelölt irányok: a leghosszabb laza futás húrja (BRIDGE_CHORD) és a túlnyúlás (OVERHANG), mindkét előjellel. A dőlések a térkép kutatási dőlései (2,5° és 5°), a legközelebbi térképi csomópontra kerekítve. Jelöltenként két dolog került külön naplóba:

- **(a) a változatlan kontúr póza** (`PoseEvaluator.evaluate`);
- **(b) a dőlt síkon újraszámolt kontúr**: vastagság, metszet, alátámasztás.

| Mérés | Érték |
|---|---|
| A sáv felső síkja | 0,99° dőlés (S2 rámpa), a sziget 15,9 × 15,9 mm |
| Jelöltek | 5 egység × 8 = 40 |
| (a) póz | 30 FEASIBLE, 10 NOT_FEASIBLE. Az alátámasztás mindegyiknél változatlanul **REJECTED**: a szabály csak az anyagot és a kontúrt nézi, a póz nem tart hidat. |
| (b) vastagságszórás a szigeten | 0,401–1,459 mm > 0,25 mm. A forgáspont csak eltolja a tartományt, a szórást nem: **egyik forgáspont sem fér a 0,05–0,30 mm-be.** |
| Megengedett dőlés iránya szerint | BRIDGE_CHORD+ / OVERHANG−: 0–1,25°; a másik kettő: 0–0,15°. Mind a térkép 2,5°-os lépése alatt. |
| Eredmény | **mind NO_HELP**. Ha egy jelölt átmenne, akkor is legfeljebb NOT_PROVEN lenne: nem igazolt dőlt lerakás, a fölötte levő réteg újratervezése nélkül. |

Egy 1,25°-os, kutatási dőlés a térképen kívül esne. Ez STRAND-06 kérdés (8).

### 3.4 Hídhatár-érzékenység (elkülönítve)

Az érzékenységi ablak elszigetelt másolat, módosított határral. Minden elem végállapot-támasza újraszámolva. Az aktív határ (5,0) sehol nem változik.

| Határ | Állapot | Első hiba | Megmaradt | Megszűnt | Új | Statikus REJECTED |
|---|---|---|---|---|---|---|
| 5,0 | REJECTED | 1158 | 100 | 0 | 0 | 5 (= az export, bitre) |
| 5,5 | REJECTED | 1158 | 100 | 0 | 0 | 5 |
| 5,6 | COMPLIANT | – | 0 | 100 | 0 | 0 |
| 6,0 | COMPLIANT | – | 0 | 100 | 0 | 0 |

- Ebből látszik, hogy mind a 100 hiba egyedül a 0,026 mm-rel túl hosszú 5 hídon múlik.
- **Lazább határon kapott eredmény nem javítás.**
- Az 5,5-ös futás lépéssorai nem bájtra azonosak az 5,0-ás exporttal, pedig az állapot, az első hiba és a hibalista igen. Az eltérő mezőt nem azonosítottam (8, nyitott).
- Az időket nem hasonlítom össze: a második és további határ a közös gépi gyorsítótárat használta (36–52 s a 274 s helyett).

### 3.5 Javítás, inkrementális újraszámolás, teljes visszajátszás

`patch_window` az eredeti ablak sekély másolatán dolgozik:

- az 5 sziget helyére 2-2 alréteg kerül, az új szigetek, szálak és elemek az eredeti azonosítókhoz kötve;
- a kivont bejegyzések `retired_entries`-ként maradnak, és sosem rakódnak le;
- az eredeti ablak érintetlen, újra lejátszható.

| Mérés | INCREMENTAL | FULL (orákulum) |
|---|---|---|
| Futásidő | **36,6 s** | 144,2 s |
| Érintett elemek | 1569 (185 új + 1384 régi, változott láthatósággal) | 3019 + 185 |
| Eredmény | `compare_windows`: **azonos** | |

Mind a 185 új elem végállapota ACCEPTED. A FULL-lal azonos eredmény mellett ez valódi gyorsítás: ugyanaz a bemenet, ugyanaz a bizonyítási szint.

**Teljes visszajátszás az eredeti ellenőrzővel** (`replay/replay.json`, `replay/before_after.csv`):

| Mérés | Előtte | Utána |
|---|---|---|
| S0 állapot | REJECTED | **COMPLIANT** |
| Felépült pálya, támaszmegfelelés | 95,14% | **100%**, 100% |
| Hibák | 5 ROOT + 95 CASCADE | **0** |
| Új elemek | – | 105 lépés, mind COMPLIANT |
| Azonos előtag (a `state` mezőt kivéve) | – | 1097 lépés |
| Varrat a javításba és ki | – | `L4:E.i2 → L5~1/2:BD` (1098.) és `L5~2/2:BF#2.i3 → L5:B` (1203.): ACCEPTED, DIRECT |
| Minden szülő pontosan egyszer | – | igen. Kivont bejegyzés nincs a tervben. |
| Kaszkádok | 95 jelölt | **75 CAUSAL_CONFIRMED**, 20 REPLACED_BY_REPAIR (az újraszeletelt L5 kitöltés) |
| Becsült nyomtatási idő | 426,58 s | 459,06 s |

A becsült nyomtatási idők nem összevethetők. A javítás után a 100 korábban elutasított elem (illetve a helyükre lépő alréteg-elemek) is lerakódik: 1939 helyett 2089 lerakott lépés.

Szimuláció 293,9 s, csúcsmemória 684 MB.

## 4. Költség (A.3)

### 4.1 Átmenet-keresés: a GUI tényleges szabálya

Az export 45 246 DIRECT és 45 246 OUTSIDE tervezést mutat, 0 kihagyással. Ez nem hiba. A futtatási napló szerint:

1. `09:32:34` – indítás „Feltételes” (pruned, az alapérték, `DEFAULT_SEARCH`) kereséssel, params `5a93c597…`.
2. `09:32:49` – megszakítás.
3. `09:32:53` – újraindítás „Teljes” (referencia) kereséssel. Ez a vizsgált futás, params `81a81382…`.

A választó értéke eljut a `with_switches(search=…)`-ig. A `TransitionPolicy(outside_pruning=False)` a STRAND-03 paramétereit tartja meg: a `to_json`-ban nincs `outside_pruning` kulcs, a korlátot sosem értékeli (`bound_seconds` 0).

A választó értéke nem tárolódik. Ezért nincs régi beállítás, amelyet migrálni kellene. Maga a választóváltás nem kerül a naplóba, de az indítási esemény rögzíti a keresést (`"search": "reference"`).

**Mérés ugyanazon az ablakon** (S0, egy-egy külön folyamat, egymás után; `cost/transitions_*.json`):

| Mérés | Referencia | Pruned |
|---|---|---|
| S0 szimuláció | 276,5 s | **167,4 s / 171,1 s** (két futás; −39,5% / −38,1%) |
| DIRECT / OUTSIDE tervezve | 993 / 993 | 993 / 0 |
| OUTSIDE bizonyítottan kihagyva | 0 | 993 (korlátszámítás 0,28 s) |
| Lépéssorok és átmenetek (az `alternatives` mező nélkül) | = az export | **bitre azonosak az exporttal** |
| Állapot, `total_s`, felépült pálya | REJECTED, 426,58 s, 95,14% | ugyanaz |
| Lépéssorok (az `alternatives` mezővel) | = az export (bájtra) | 993 sor tér el, csak a kipróbált útvonalak listájában |

A bemenet ugyanaz, és a bizonyítási szint is: az OUTSIDE kihagyását a PERF-02 korlát bizonyítja. A döntések bitre azonosak. **Ez valódi gyorsítás.** Amit a „Teljes” keresés többletként ad, az a kihagyott OUTSIDE útvonalak listája (`alternatives`). A GUI-futásban a felhasználó ezt választotta.

### 4.2 Kutatási változatok: LOCAL_FIRST

A GUI-futás 8 kutatási változata összesen **22 934 s** volt, a teljes futásidő (26 284 s) **87,3%-a**:

- `S2X_RADIAL_TILT_RESEARCH` 3542 s;
- 7 TILT-alternatíva, egyenként 1936–4246 s.

Mind REJECTED, és mind **ugyanazon a lépésen és elemen** bukott, mint az alapja (SUPPORT_BRIDGE_TOO_LONG, RADIAL orientációval).

A `research_scope='LOCAL_FIRST'` (opt-in) minden változatot először az alapja hibájának környezetében vizsgál:

- **Támaszhibánál** (a szabály csak az anyagot olvassa, a pózt nem) a változat **NOT_EXAMINED**, indok POSE_INDEPENDENT_SUPPORT_FAILURE. Nem szimulálódik, és nem REJECTED.
- **Más hibánál** a hibás elemet a RADIAL jelöltjével ellenőrzi a hiba előtti állapotban. Csak átmenő helyi ellenőrzés után jön a teljes szimuláció.

Mérés a GUI-futás saját eredményein (`cost/research.json`, újraszimulálás nélkül):

| Mérés | FULL (GUI) | LOCAL_FIRST |
|---|---|---|
| Vizsgált / szimulált változat | 8 / 8 | 0 / 0 |
| Tervezési idő | 22 934 s | 0,28 ms |
| Eredmény | 8 × REJECTED (bizonyítva) | 8 × NOT_EXAMINED (nincs bizonyítás) |

A bizonyítási szint eltér: a FULL változatonként bizonyít REJECTED-et, a LOCAL_FIRST nem bizonyít semmit. **Ezért a megtakarítás nem gyorsítás**, csak egy választható szabály ára és haszna.

A tervezési idő és a becsült nyomtatási idő változatonként külön mezőben áll (`planning_s`, `estimated_print_s`).

Az alapértelmezés FULL marad: a STRAND-05 futás bitre azonos.

### 4.3 S3/S4 keretek az eredeti ablakon

Új, opt-in `DynamicParams` mezők, mind alapból kikapcsolva (a `to_json` és a sha akkor változatlan):

- `budget='PROGRESSIVE'`: frontonkénti helyi keret. A front az S3-nál az első befejezetlen réteg, az S4-nél `[f, f+W]`. A keret `per_item × aktív elem + per_edge × függőségi él`, és minden véglegesített lépés hozzáad egy névleges előretekintési adagot.
- `max_seconds`: csak nem determinisztikus módban számít. A determinisztikus mód (`deterministic=True`, az alapérték) az órát nem nézi.
- `max_state_mb`: az állapotmemória felső korlátja, mindkét keretmódban.
- `readiness='PHYSICAL'`: az előszűrő a darabbejegyzésre mutató függőséget a lerakott szülő anyagával is teljesítettnek veszi (álnév).
- `static_gate`: lásd 4.4.

A keresés belső ciklusa már a STRAND-04/05-ben is minden kibontás előtt hívta az `interrupt.check()`-et. Ez a FIX-01 opciókkal is így marad (teszt). Az új javítóeszközök ciklusai is hívják (`reslice`, `patch_window`, `tilt_candidates`, `sensitivity_window`).

A jelölések külön állnak:

- `BUDGET_EXHAUSTED` (fajtája: EXPANSIONS / LOCAL / TIME / MEMORY);
- `MISSING_PHYSICAL_SUPPORT`;
- `MOTION_NOT_PROVEN`;
- egyéb elutasítások;
- `PROVEN_INFEASIBLE`;
- `NOT_EXAMINED` (a meg nem vizsgált elemek; ezek sosem REJECTED-ek).

Egy kimerült keret soha nem bizonyítás.

Mérések: egy-egy külön folyamat, egymás után, csak a keresés (`cost/search_*.json`).

| Futás | Állapot | Kibontás | Döntés | Kibontás / döntés | Megfelelő lépés | Keresés | Csúcs-RSS |
|---|---|---|---|---|---|---|---|
| S3 (GUI-futás, FIXED / ENTRY) | NO_PLAN_BUDGET | 4000 | 121 | 33,1 | 4000 | 274,8 s * | – |
| S3 FIXED / ENTRY | NO_PLAN_BUDGET (EXPANSIONS) | 4000 | 121 | 33,1 | 4000 | 125,7 s | 465 MB |
| S3 PROGRESSIVE / PHYSICAL | NO_PLAN_BUDGET (EXPANSIONS) | 4000 | 121 | 33,1 | 4000 | 117,9 s | 622 MB |
| S3 PROGRESSIVE / PHYSICAL, 16 000 | NO_PLAN_BUDGET (EXPANSIONS) | 16 000 | 501 | 31,9 | 16 000 | 530,3 s | 969 MB |
| S4 W = 8 PROGRESSIVE / PHYSICAL | NO_PLAN_BUDGET (EXPANSIONS) | 4000 | 60 | 66,7 | 3565 | 1691,0 s * | 444 MB |
| S4 W = 8 (GUI-futás, FIXED / ENTRY) | NO_PLAN_BUDGET | 4000 | 60 | 66,7 | 2102 | 261,9 s * | – |

\* A GUI-futás idői nem vethetők össze a külön folyamatokéval. Az S3 állapotmemóriája mindkét futásban azonos (88,5 MB, 661 élő állapot). A két S4-idő:

- A GUI S4-e ugyanabban a folyamatban, 26 000 s egyéb stratégia után futott, meleg gépi gyorsítótárral (7125 találat, 153 hiány).
- A külön folyamat hidegen indult. A futás alatt a gépen memórianyomás volt (2,5 GB swap használatban), a rendszeridő 343 s.
- Ennek a futásnak a tervezőszámlálói nincsenek rögzítve (hiányzó adat).

**Megfigyelések:**

1. **A progresszív keret a 4000-es összkeret alatt nem köt.**
   - S3: az L1 front 305 aktív elemmel és 1439 éllel 3879-es helyi keretet kap. A haladásért további 6050 jár. A felhasználás 4000.
   - A 16 000-es futásban az L1 front 9770 kibontás után zárult (305 lépés). Az L2 front 309 elemmel és 845 éllel 3317-es keretet kapott.
   - S4 W = 8: az ablak egyetlen front (L1..L8, 2284 elem, 7291 él, keret 25 563).
2. **A PHYSICAL készenlét.**
   - Az S3-ban a döntéseken nem változtat: 121 = 121, mind a 4000 lépés megfelelő.
   - Az S4-ben ugyanannyi kibontásból több a megfelelő lépés: 2102 helyett 3565.
   - Az S4 95 elemnél CROSS_LAYER_DEPENDENCY-t jelöl. Ezek sorrendfüggő elutasítások, nem bizonyítások.
3. **A keret nagyságrendje.** A 2284 elemes S3-terv ilyen ütemben kb. 73 000 kibontást igényelne: 31,9 kibontás/lépés, kb. 2400 s keresés.
   - Az állapotmemória a 16 000-es futásban már 420 MB volt (2557 élő állapot).
   - A teljes terv ezen az ablakon a 8 GB-os gépen nem fér a mostani keretbe.
   - Az L5 öt hídja miatt amúgy sem létezne teljes terv (2.1). Ezt a 4.4 statikus kapuja kibontás nélkül kimutatja.
4. **Egyik futás sem jelöl MISSING_PHYSICAL_SUPPORT-ot.** A keresés az L5-ig el sem jut (121, illetve 501 döntés).
   - A futások a meg nem vizsgált elemeket (2085 / 1731 / 2073) `NOT_EXAMINED`-ként adják, nem REJECTED-ként.

### 4.4 Statikus kapu (`static_gate`, opt-in)

Egy terv akkor sem állhat meg, ha az ablak teljes anyaga jelen van, és benne egy elem végállapot-támasza még így is REJECTED. Az ok:

- a lefedés monoton a jelen levő anyagban;
- a hurok nem kap horgonyjóváírást.

Ilyenkor a kapu a keresés első kibontása előtt `PROVEN_INFEASIBLE`-t ad (`MISSING_PHYSICAL_SUPPORT`), és megnevezi az elemeket. Ha nincs ilyen elem, a kapu nyitva marad, és a keresés változatlanul fut. Ezt teszt ellenőrzi a két tornyon (FOUND, azonos út) és a snakes_122 ablakon (NO_PLAN_BUDGET, azonos állapot, kibontásszám és út) (6).

Az eredeti ablakon (`cost/search_*_gate.json`; egy-egy külön folyamat):

| Futás | Állapot | Kibontás | Keresés | Megnevezett elemek |
|---|---|---|---|---|
| S3 + kapu | **PROVEN_INFEASIBLE** (MISSING_PHYSICAL_SUPPORT) | 0 | 0,23 s | `L5:BH1.r2`, `BG1.r2`, `BD2.r2`, `BF2.r2`, `BE2.r2`: FINAL_STATE_SUPPORT_BRIDGE_TOO_LONG |
| S4 W = 8 + kapu | **PROVEN_INFEASIBLE** (MISSING_PHYSICAL_SUPPORT) | 0 | 0,22 s | ugyanaz az 5 elem |
| S3, GUI-futás (kapu nélkül) | NO_PLAN_BUDGET | 4000 | 274,8 s | – (az L5-ig nem jut el) |
| S4, GUI-futás (kapu nélkül) | NO_PLAN_BUDGET | 4000 | 261,9 s | – |

Az S3-univerzum a felosztott hurkok elsődleges darabjaiból áll (`BH1`, `BD2` …). A kapu ezeken ugyanazt az öt L5-hurkot nevezi meg, mint a hibagráf ROOT-jai (2.1).

A feladat szabálya szerint ez nem gyorsítás, mert a bizonyítási szint eltér. A kapu bizonyítást ad (PROVEN_INFEASIBLE), a keret kimerülése nem ad semmit (NO_PLAN_BUDGET). A kapu alapból kikapcsolt, és a STRAND-05 eredményeit nem érinti.

## 5. Verziózott export, visszaolvasás (A.4)

A `strand_plan_export` (STRAND_PLAN_EXPORT_V1) a B rész 3D nézetének adatforrása. Kimenet: `headless_results/strand_05_fix_01/export/`.

**Fájlok.** Mindegyik sha256-tal szerepel a manifestben:

| Fájl | Tartalom |
|---|---|
| `manifest.json` | verzió, koordináta-rendszer (PLATE, mm), egységek, rétegtranszformációk (normális, dőlés, alsó és felső sík), források, státusz (`EXPORT_REFUSED` / `PREVIEW_ONLY` / `NOT_QUALIFIED`) |
| `geometry.jsonl.gz` | a valódi 3D szálpontok, geometriánként egyszer (2144) |
| `transitions.jsonl.gz` | az E = 0 átmenetek a lap koordináta-rendszerében, tervenként (4026) |
| `steps.jsonl.gz` | tervenként és lépésenként (4128): azonosítók, szülőszál, eredeti réteg, helyi alréteg, sziget, sorrend, fizikai előfeltételek, θ/φ, irány, helyi vastagság, bizonyítás. Hiányzó adat `null`, és az `unknown` mező megnevezi. |
| `plans.json` | `ORIGINAL_S0` (2039 lépés, REJECTED) és `APPLIED_RESLICE_2X010` (2089 lépés, COMPLIANT, bázis: `ORIGINAL_S0`); tervezési és becsült nyomtatási idő külön |
| `events.jsonl.gz` | az alkalmazott terv eseményei a bázisához képest: RESLICE 5, THICKNESS_CHANGE 5, SPATIAL_GEOMETRY_CHANGE 5 |
| `variants.json` | 104 változat, mind az okával (lásd lent) |

A 104 változat:

- egységpróbák: 45 NO_HELP + 5 sorrendkorlát;
- dőlés: 40 NO_HELP;
- kutatás: 8 NOT_EXAMINED;
- érzékenység: 4 SENSITIVITY_ONLY_NOT_A_REPAIR;
- 4×0,05: DISCARDED, EXCLUDED_THICKNESS;
- 2×0,10: APPLIED.

**Visszaolvasás** (`export_check.json`): írás 2,04 s, olvasás 0,76 s, `content_sha256` `76e57805…`.

| Ellenőrzés | Eredmény |
|---|---|
| Az eredeti terv lépései = a GUI-export S0 lépései | igen |
| Minden szülő pontosan egyszer (eredeti, alkalmazott) | igen, igen |
| Minden geometria pontosan egyszer, minden hivatkozás feloldható | igen |
| Minden átmenet-azonosító feloldható | igen |
| Újraírás azonos tartalommal | igen (bájtra azonos sha) |
| Ismeretlen mező | nincs |

Az olvasó visszautasítja:

- a módosított fájlt (FILE_CHANGED);
- a hiányzó fájlt (MISSING_FILE);
- az ismeretlen verziót (UNKNOWN_VERSION);
- a lógó hivatkozást (DANGLING_*);
- a lépésszám-eltérést (STEP_COUNT);
- az ismeretlen eseményt és tervfajtát;
- a duplikált tervet;
- az ismeretlen bázistervet.

A nem lerakott lépésekhez nincs átmenet. A STRAND-05 TransitionRecord csak lerakott lépésnél keletkezik (8, hiányzó adat).

## 6. Tesztek (A.4)

### 6.1 Új tesztek

`versions/v2.0.12/source/core/slicing/test_strand_repair.py`: 34 teszt, 11 osztály. Wrapper: `tests/test_strand_05_fix_01.py` (child protocol, aktív forrás, `sanitized` profil).

| Osztály | Mit ellenőriz |
|---|---|
| UnitTests (6) | **Ismétlődő egység, eltérő akadállyal.** Két egyforma szintetikus egység (A egyedül; B mellett akadály és egy 0,2 mm-es szeleteléssel nem metszett perem). Ellenőrzi: 2 ROOT, egy kontúr, két csoport, egységpróbák, sorrendkorlát. A 2×0,10 **A-n segít, B-t a hézagellenőrzés elveti** (példányonként). INCREMENTAL = FULL folt, az eredeti érintetlen. A visszajátszásban csak A szűnik meg, új hiba nincs. Az eredeti S0 újra lejátszható. |
| FloatingControlTests (3) | **Lebegő kontroll.** ROOT, PROVEN_NO_ORDER_HOLDS_IT. Újraszeletelés után sem megfelelő: a hiba a helyettesítő szigeteken át megmarad. A statikus kapu 0 kibontással PROVEN_INFEASIBLE, a kapu nélküli keresés sem talál tervet. |
| TiltTests (2) | Széles egység: a vastagságszórás minden forgáspontnál > 0,25 mm, a megengedett dőlés < 2,5°. Keskeny egység: a dőlt síkon újraszámolt kontúr épül, de NOT_PROVEN vagy DROPPED marad, soha nem jobb. |
| SearchOptionTests (8) | Kikapcsolt opciók = STRAND-05 (6.2). Progresszív keret = rögzített, amíg a keresés halad. Helyi, memória- és időkimerülés: jelölt, NOT_EXAMINED, soha nem bizonyítás. A determinisztikus mód nem nézi az órát. Kapu nyitva elutasítás nélkül. PHYSICAL készenlét. S4 progresszív frontjai. A megszakítás a belső ciklusban. |
| ResearchScopeTests (2) | LOCAL_FIRST: támaszhibánál az S2X/TILT NOT_EXAMINED, szimuláció nélkül, soha nem REJECTED. A futás többi része azonos a FULL-lal. |
| ExportTests (4) | Az export visszaolvasása: geometria egyszer, lépések azonosítóval, alréteg és póz, események, változatok. Determinisztikus. Visszautasítja: FILE_CHANGED, MISSING_FILE, UNKNOWN_VERSION, DANGLING_GEOMETRY, ismeretlen tervfajta. |
| FlowerVaseTests (1) | L1–L3: S0 nem megfelelő, van ROOT. A kapu zár (PROVEN_INFEASIBLE), a kapu nélküli S3 sem talál tervet. |
| SpiralEarringTests (1) | L1–L3: S0 nem megfelelő, van ROOT. A kapu csak végállapot-REJECTED elemnél zár. |
| SnakesTests (1) | snakes_122 (4 réteg): nincs ROOT. A kapu nyitva, és nem változtat a keresésen (azonos állapot, kibontásszám, út). |
| MolingTests (1) | molingov6 L3–L8: van `L8:D` ROOT. A kapu megnevezi. Bizonyíték: FINAL állapot. |
| ChainmailTests (5) | L4–L5 az L3 fölött, ugyanaz az elhelyezett háló és ugyanazok az L3–L5 rétegazonosítók. Az 5 ROOT az eredeti szálazonosítókkal (6.3), egy-egy laza futással (5,526403–5,526413 mm). Álnév-függőség. Csoportok [1, 4]. A kettévágott híd egy híd marad. 4×0,05 EXCLUDED, 2×0,10 5 jelölt, összeolvadás nélkül; folt, visszajátszás: nincs ROOT, új hiba nincs. Érzékenység 5,5 REJECTED, 5,6 ACCEPTED, elszigetelve. Kapu PROVEN_INFEASIBLE, dőlés NO_HELP. |

### 6.2 Kikapcsolt opciók = STRAND-05

`test_the_defaults_are_strand_05` ellenőrzi:

- Az `AdaptiveParams()` és az S3-as paraméterek sha-ja = a STRAND-04/05 rögzített sha-ja.
- A két torony digestje = `STRAND_04_TWO_DIGEST`.
- A `DynamicParams()` `to_json`-jában nincs FIX-01 kulcs, az `AdaptiveParams` `to_json`-jában nincs `research_scope`.
- Az érvénytelen értékeket `INVALID_PARAMETER` utasítja vissza.

A korábbi feladatok tesztjei (STRAND-03/04/05, PERF-02) a 6.4 szerint futottak.

### 6.3 Valódi modellek: a chainmail ROOT-jai eredeti azonosítóval

| L5 hurok | Szál (`parent_strand_id`) | Fizikai híd |
|---|---|---|
| BH.r2 | `str-f7782d8fbaa293c2bd84b0c5` | 5,526403 mm |
| BG.r2 | `str-062829f48420033c849729ee` | 5,526413 mm |
| BD.r2 | `str-50d1e9029e5daea0259e1c60` | 5,526405 mm |
| BF.r2 | `str-bb4fc430d274ba02f8a606d6` | 5,526405 mm |
| BE.r2 | `str-d1cd1b829b5a536a6d9bb1b5` | 5,526407 mm |

A BF szigete (`isl-f324d95dd1952cb463666b31`) a G2 csoport (egy akadállyal kevesebb).

A tesztablak (L4–L5) sorozatazonosítója más, mint a GUI-é, mert az azonosító az ablak rétegszámát is tartalmazza. Az L3–L5 rétegazonosítók viszont azonosak.

### 6.4 Futások

Mind a `scripts/run_tests.py` futtatóval, a `956bd70b…` regiszterrel, alapprofillal (config-v1.2). Kimenetek: `headless_results/strand_05_fix_01/tests/`.

| Futás | Mappa | Eredmény | Idő (UTC) |
|---|---|---|---|
| `--discover-only` (mind a 6 csoport) | `discover_all` | pipeline 174, machine 345, learning 133, render 6, gui 230, harness 124: **mind = regiszter** (DISCOVERED, nem teszteredmény) | 2026-12-19 23:32 |
| `--select tests/test_strand_05_fix_01.py` | `select_fix01` | **SUBSET_COMPLETED: 34 egyedi teszt, 0 kihagyás, OK** (440 s) | 23:33–23:40 |
| `--select` az érintett wrapperekre: `test_strand_05.py`, `test_strand_04.py`, `test_adaptive_strand_scheduling.py`, `test_perf_02.py` | `select_affected` | **SUBSET_COMPLETED: 4 wrapper, 123 egyedi teszt, 0 kihagyás, OK** | 23:40–23:47 |
| `--suite gui` | `suite_gui` | **COMPLETED: 230 egyedi teszt, 0 kihagyás, OK** | 23:47–23:55 |
| `--suite harness` (a regiszter ellenőrzése) | `suite_harness` | **COMPLETED: 124 egyedi teszt, 0 kihagyás, OK** | 23:55–23:57 |

Az export visszaolvasási tesztjei (ExportTests, 4) az első sorban futottak. A valódi exporté az `export_check.json` (5).

**Nem futott (NOT_RUN, nincs PASS-állítás):**

- a pipeline többi 169 wrappere és sima tesztje;
- a machine, learning és render csoport;
- teljes regresszió.

Ezek a módosított modulokat (`adaptive_strand_scheduling`, `strand_dynamic`, `strand_multilayer`) nem töltik be. A `batch_slice.py` csak `--adaptive-strand-scheduling` kapcsolóval tölti be őket, és az ilyen tesztek a lefuttatott wrapperekben vannak. A teljes regresszió a checkpointhoz tartozik.

### 6.5 Amit a tesztek találtak

1. **Hiba a `compare_failures`-ben (javítva).**
   - Hiba: az újraszeletelés kivonja a régi szálat, és a régi szál hibáját „megszűntnek” számolta akkor is, ha a helyére lépő alréteg-elemek ugyanúgy elbuknak. Ezek a hibák ráadásul „újként” jelentek meg.
   - Javítás: a foltozott ablak megjegyzi, melyik új sziget melyik eredetit helyettesíti (`repaired_from`).
     - A kivont szál hibája csak akkor szűnik meg, ha a helyettesítőin sincs hiba. Ha van, a hiba `via`-val megmarad, és nem számít újnak.
     - A `confirm_cascades` hasonlóan REPLACED helyett NOT_CONFIRMED-et ad (`REPLACEMENT_STILL_FAILS`), ha a helyettesítő elbukik.
   - A lebegő kontroll mutatta ki.
   - A chainmail számait (3.5, 3.4) nem érinti: a javítás után ott nincs hiba, az érzékenységi ablakban pedig nincs kivont szál.
2. **Két hibás teszt-feltevés (javítva).**
   - A snakes_122-n az S3 alapkerete NO_PLAN_BUDGET. A STRAND-05 csak nagy kerettel (5, 3, 4, 12, 16 000) talált tervet.
   - A chainmail kisebb ablakának sorozatazonosítója más (lásd 6.3).

## 7. Reprodukció

**Előfeltételek:**

- A két GUI-export a `headless_results/strand_03/gui_exports/` alatt.
- A `logs/slicer_runtime_0152.log`.
- Az STL a `stl/Chainmail - 3D Printable Fabric - 3096598/files/` alatt.

A szkript az ablakot és a nagy eredményeket pickle-ben gyorsítótárazza a repón kívül: alapból a rendszer temp mappájában, vagy a `STRAND_05_FIX_01_CACHE` környezeti változó szerinti helyen.

**Futtatás.** Minden parancs egy folyamat. Az időmérésekhez egyenként, egymás után kell futtatni őket (a gépi gyorsítótár folyamatonként él).

```sh
P=".venv/bin/python -B scripts/strand_05_fix_01.py"
$P readback                      # export visszaolvasása, digest, S0 első hiba (readback/)
$P rebuild                       # ablak + S0 újraépítés, bitre összevetés (rebuild/); --fresh: gyorsítótár nélkül
$P diagnose                      # hibagráf, csoportok, egységpróbák (diagnose/)
$P reslice                       # 4×0,05 és 2×0,10 újraszeletelés + ellenőrzés (reslice/)
$P patch                         # INCREMENTAL vs FULL folt (patch/)
$P replay                        # teljes visszajátszás az eredeti ellenőrzővel (replay/)
$P sensitivity                   # hídhatár 5,0 / 5,5 / 5,6 / 6,0, elszigetelve (sensitivity/)
$P tilt                          # dőlésjelöltek a meglévő térképen (tilt/)
$P cost-research                 # S2X/TILT: FULL vs LOCAL_FIRST a GUI-eredményeken (cost/research.json)
$P cost-transitions --search reference   # S0, GUI-szabály (cost/transitions_reference.json)
$P cost-transitions --search pruned      # S0, PERF-02 szabály (cost/transitions_pruned.json)
$P cost-search --family s3                                   # FIXED / ENTRY, 4000
$P cost-search --family s3 --budget PROGRESSIVE --readiness PHYSICAL --max-expansions 4000
$P cost-search --family s3 --budget PROGRESSIVE --readiness PHYSICAL --max-expansions 16000
$P cost-search --family s4 --budget PROGRESSIVE --readiness PHYSICAL --max-expansions 4000
$P cost-search --family s3 --static-gate
$P cost-search --family s4 --static-gate
$P export                        # STRAND_PLAN_EXPORT_V1 + visszaolvasás (export/, export_check.json)
$P table                         # A_measurements.csv
```

**Mintafutás.** Kivonat a `chain.log`-ból és a konzolnaplókból:

```text
=== cost-transitions-pruned-r2 00:16:04
{"search": "pruned", "outside_pruning": true, "steps_identical_to_export_without_alternatives": true,
 "steps_with_alternatives_differing": 993, "simulate_s": 171.095, "status": "REJECTED", "steps": 2039, ...
 "routes": {"direct_planned": 993, "outside_planned": 0, "outside_skipped_proven": 993, ...}}
=== cost-s3-prog-physical-16k 00:04:32
{"family": "s3", "budget": "PROGRESSIVE", "readiness": "PHYSICAL", "max_expansions": 16000, "wall_s": 530.354,
 "decisions_committed": 501, "best_partial_steps": 501, "expansions_per_committed_step": 31.936,
 "seconds_per_expansion": 0.03315, "status": "NO_PLAN_BUDGET"}
=== export 00:13:26
{"write_s": 2.04, "read_s": 0.76, ..., "original_steps": 2039, "original_rejected": 100,
 "original_first_failure": [1158, "L5:BH.r2"], "original_matches_gui_export": true, "applied_steps": 2089,
 "applied_rejected": 0, ..., "rewrite_identical": true, "unknown_fields": {}}
```

**Tesztek:**

```sh
.venv-dev/bin/python scripts/run_tests.py --select tests/test_strand_05_fix_01.py --out <új mappa>
```

## 8. Hiányzó adatok, nyitott esetek, STRAND-06-ra maradó munka

**Hiányzó adatok**

1. **Raspberry Pi 4.** Semmi nincs rajta mérve. Minden idő Intel Macről származik.
2. **Az S4 PROGRESSIVE/PHYSICAL futás ideje és tervezőszámlálói.**
   - A futás alatt a gép memóriája szűkös volt (2,5 GB swap használatban, egy Safari-folyamat kb. 44% CPU-val). Az időt zavartként jelöltem, és nem hasonlítom össze a GUI S4 idejével.
   - Ennek a futásnak a gépi gyorsítótár-számlálói nincsenek rögzítve; a szkript azóta rögzíti őket. Hogy a PHYSICAL készenlét vagy a hideg gyorsítótár mennyit tesz ki az eltérésből, az nincs mérve.
3. **Az 5,5-ös érzékenységi futás bájt-eltérése.** Az állapot, az első hiba és a hibalista azonos az 5,0-ás exporttal, a lépéssorok mégsem bájtra azonosak. Az eltérő mezőt nem azonosítottam. Valószínűleg a támaszszótár egy mintavételi részlete (a hídhossz-mintázás), de ez nem bizonyított.
4. **A nem lerakott lépések átmenet-kísérletei.** A STRAND-05 TransitionRecord csak a lerakott lépésekhez kerül a `transitions` listába. Az export ezért a REJECTED lépésekhez nem ad átmenetet. Egy `transition_attempt` mező hiányzik (az export verziója ettől V1 marad).
5. **A GUI választóváltása.** A „Teljes” / „Feltételes” választó változása nem kerül a naplóba, csak az indítás keresési értéke. Ez magyarázza az A.3 kérdést (4.1), de a választás pillanata nem rekonstruálható.

**Nyitott esetek**

1. **Dőlés a térkép lépésénél finomabban.** A szigeten a vastagsági szabály legfeljebb 1,25°-ot enged (BRIDGE_CHORD+ / OVERHANG−). A dőléstérkép legkisebb kutatási lépése 2,5°. Ilyen jelölt nem vizsgálható a meglévő térképen.
2. **Dőlt lerakás bizonyítása.** A dőlt síkon újraszámolt kontúr akkor is csak NOT_PROVEN lehet, ha a vastagság és a támasz átmegy. Nincs egyidejű dőlt lerakási bizonyítás (M20: UNRESOLVED), és nincs a fölötte levő réteg újratervezése.
3. **S3/S4 méret.** Az eredeti ablakon a 4000-es keret 121 döntést enged az S3-nak (2284 elemből). A teljes sorrendhez kb. 73 000 kibontás kellene azonos ütemben, és az állapotmemória is nőne (16 000 kibontásnál már 420 MB). A statikus kapu a végállapot-REJECTED elemeket 0 kibontással kimutatja, de egy kapu nélküli, igazolható ablakon a keret továbbra is szűk.
4. **A javítás csak az 5 ROOT szigetet szeleteli újra.** A 2×0,10 sáv 0,068–0,095 mm-es alrétegeket ad. Ez a szabályon belül van, de a valódi nyomtatásban nincs mérve (NOT_QUALIFIED).
5. **TOPOLOGY_CHANGED.** A 2. alréteg nyaka 2 szigetre válik. Az alátámasztás mindkettőnél ACCEPTED, de a varratok és az átmenetek a két darabon a meglévő szabállyal mennek. Külön gyártási bizonyítás nincs.

**STRAND-06-ra maradó munka**

- Finomabb dőléstérkép (≤ 1,25°) a szigetre lokalizálva, a fölötte levő réteg újratervezésével.
- `transition_attempt` az exportban, verzióemeléssel (V2).
- S3/S4 kerete nagy ablakokra: a progresszív keret frontonként, a kibontásonkénti költség csökkentése.
- A GUI-ban az A rész eredményeinek megjelenítése (ez a **B rész, GUI-STRAND-3D-01, nem indult el**).

## 9. Fájlok

**Új:**

- `versions/v2.0.12/source/core/slicing/strand_repair.py` (STRAND_REPAIR_V1): `diagnose`, `confirm_cascades`, `signature` / `groups`, `unit_trials`, `reslice` + `MeshBodies`, `tilt_candidates` / `feasible_tilts`, `patch_window`, `compare_windows`, `sensitivity_window`, `compare_failures`.
- `versions/v2.0.12/source/core/slicing/strand_plan_export.py` (STRAND_PLAN_EXPORT_V1): `PlanExport`, `read`, `ExportError`.
- `versions/v2.0.12/source/core/slicing/test_strand_repair.py` és `tests/test_strand_05_fix_01.py`.
- `scripts/strand_05_fix_01.py`: reprodukció és mérések (7).
- `headless_results/strand_05_fix_01/`: minden mérés, az export, az `A_measurements.csv` és a tesztek kimenete.

**Módosított** (opt-in, alapból kikapcsolva):

- `adaptive_strand_scheduling.py`: `DynamicParams` FIX-01 mezők, `research_scope` / `local_first` / `state_before`, `AdaptiveResult.research`.
- `strand_dynamic.py`: keret, jelölések, PHYSICAL készenlét, statikus kapu, FIX-01 összegzés.
- `strand_multilayer.py`: S4 frontok és a FIX-01 összegzés.
- `scripts/test_id_registry.json`: +1 pipeline wrapper, +34 gyerek-azonosító, két `changes` bejegyzés `reviewed: PENDING …`. sha `13fc8122…` → `956bd70b…`.

**Nem változott:**

- a GUI;
- a `batch_slice.py`;
- a GUI-exportok;
- a `geometry_knowledge` / `learning_db`;
- a felhasználó fájljai (`TASK-STRAND-05*.md`, a törölt `GUI-01.2.md` és beszélgetés-fájl, a staged sqlite).

**A B rész (GUI-STRAND-3D-01) nem indult el:** nincs B-jelentés, nincs GUI-kép, a GUI-hoz nem nyúltam.
