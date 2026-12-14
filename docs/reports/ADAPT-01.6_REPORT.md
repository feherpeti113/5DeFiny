# ADAPT-01.6 – Reagáló előnézet, gyorsítás, teljes szálpróbák

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `6e32c4f` + nem véglegesített ADAPT-munkafa · 2026-12-13
**Előzmény:** [ADAPT-01.1 / 01.2](ADAPT-01_REPORT.md) · [ADAPT-01.4](ADAPT-01.4_REPORT.md) · [ADAPT-01.5](ADAPT-01.5_REPORT.md)
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt, a bizonyítékok a `headless_results/adapt_01_6/` alatt vannak.
**Fizikai státusz:** `NOT_QUALIFIED`. Commit, tag és push nem készült.

## 1. Eredmény

| Rész | Ítélet | Röviden |
|---|---|---|
| **A** – reagáló egysíkos nézet | **Részben teljesült** | A számítás többé nem állítja meg az ablakot: a leghosszabb kiesés 33,5 s helyett jellemzően 1 s alatti (egy zajos futásban 3,0 s). A javasolt 500 ms-os maximum viszont nem minden esetben teljesül, mert a Matplotlib-rajzolás önmagában 0,3–0,5 s. |
| **B** – gyorsítás változatlan geometriával | **Teljesült** | A 35 szürke Eiffel-sík összesen 237 s helyett 60,5 s, a legrosszabb 28,9 s helyett 6,6 s. Mind a 45 mért sík eredménye azonos. |
| **C** – valódi fogyasztók végig | **Teljesült** | Mindhárom próba hiba nélkül végigfutott mindkét modellen. Mind a 2923 referenciasík egyezik az ADAPT-01.5-tel, új eltérés nincs. |

**Egy megállapítás a kígyós modellről.** A metszetek most mind jók (535 / 535), a szálak közül mégis csak 1949 ütemezhető a 12 584-ből. Az ok nem a szeletelés: a 101. rétegen egyetlen, 2,58 mm hosszú kontúrhurok a levegőben kezdődik, és emiatt áll 10 557 további szál (6.4. pont).

## 2. A rész – az egysíkos nézet

### Mi változott

- **A metszet külön folyamatban készül.** A nézet elküldi a kérést, és azonnal visszatér (1,5–10 ms). Egyszerre egy számítás fut, és legfeljebb egy kérés vár, mindig a legutolsó.
- **Elavult eredmény nem jelenhet meg.** Közzététel előtt a program a kérés sorszámát és a teljes geometriai kulcsot is ellenőrzi. Új sík, másik modell, profil- vagy módváltás, illetve bezárás után a régi eredmény és a régi hiba is elveszik.
- **Az elavult számítás leáll.** A számítás ellenőrzőpontokon megszakítható. A megszakítás nem számít elutasításnak, és nem kerül a gyorsítótárba.
- **Számítás közben** a meglévő állapotsor a „Metszet számítása…” szöveget mutatja, és az export le van tiltva. Új kapcsoló, szín vagy nézet nincs.
- **Ablak nélkül semmi nem változott.** A headless hívások továbbra is szinkronok, a tár 64 elemű.

### Miért folyamat, és nem szál

Előbb szálon próbáltam. A legnehezebb sík közben az álló ablak jól reagált, forgatáskor viszont a számítás és a rajzolás egymást lassította: a kiesések 95%-os értéke 1523 ms, a maximuma 2614 ms lett, a számítás 33 s helyett 69 s-ig tartott. Ezért készült az újrafelhasználható folyamat.

| Átviteli költség | Idő |
|---|---:|
| Folyamat indítása, egyszer | 0,23–0,36 s |
| Eiffel háló átadása (147 604 lap, 8,5 MB), modellenként egyszer | 0,29 s |
| snakes háló átadása (3238 lap, 0,2 MB) | 0,002 s |

### Mérés: 50 ms-os Qt-szívverés

Eiffel 0°, a legnehezebb sík (z = 20,6 mm, 103. réteg), hideg tár. A feladatban említett 52,3 s terhelt gépen mért érték volt; itt ugyanez a régi kóddal 32,7 s.

| Mérés | Előtte | Utána, álló nézet | Utána, forgatás és nagyítás közben |
|---|---:|---:|---:|
| Eredményig eltelt idő | 32,7 s | 7,2 s | 7,6 s |
| Kiesés számítás közben, 95% | nincs válasz | 51 ms | 469 ms |
| Kiesés számítás közben, maximum | 33 451 ms | 580 ms | 479 ms |
| Ugyanez, rajzolás nélkül, maximum | – | 51 ms | 51 ms |
| Leghosszabb kiesés az eredmény kirajzolásával együtt | 33 451 ms | 868 ms | 777 ms |
| GUI-folyamat memóriacsúcsa | 525 MB | 528 MB | 528 MB |
| Számítófolyamatok száma / memóriája | 0 | 1 / 61 MB | 1 / 65 MB |

| További eset | Előtte | Utána |
|---|---:|---:|
| Tiszta sík (z = 80 mm), eredményig | 0,42 s | 0,32 s (forgatás közben 1,16 s) |
| Ugyanaz a sík másodszor (tárból), a hívás ideje | 0,38 s | 0,25–0,30 s |
| Lassú kérés, majd három másik sík: a legutolsó kérés eredményéig | nem mérhető, az ablak állt | 1,7 s |
| A panelről is elérhető nehéz sík (0,97-es méretarány, z = 20 mm) | 31,7 s | 7,7–8,1 s |

### A javasolt célértékekhez képest

| Cél számítás közben | Álló nézet | Forgatás közben |
|---|---|---|
| 95% < 150 ms | teljesült (51–70 ms) | **nem teljesült** (469–564 ms) |
| maximum < 500 ms | **nem teljesült** (580–991 ms) | **részben** (479–617 ms) |

A hiányt a rajzolás okozza, nem a számítás. Egy 3D-s kép kirajzolása kérés nélkül, pusztán forgatva is kb. 290 ms, ott a 95%-os érték 412 ms. Az eredmény megjelenítése három nézetet rajzol újra; ez 0,7–1,6 s-os egyszeri kiesés, nagyságrendben ugyanannyi, mint korábban. Egy zajos futásban egyetlen kép rajzolása 1,8 s volt, a kiesés pedig 3,0 s. A rajzoló lecserélése nem része ennek a feladatnak.

## 3. B rész – gyorsítás

**Mi volt lassú.** A legnehezebb síkon az idő 87%-a az egzakt elrendezésvizsgálat volt (25,2 s a 28,9 s-ból), azon belül a törtaritmetika és ugyanannak az elemzésnek az ismétlése.

| Módosítás | Hely | Miért nem változik az eredmény |
|---|---|---|
| Lebegőpontos előszűrő a sugárvetésben | `slicing/geometry_arrangement.py` | Csak bizonyított hibahatáron túl dönt, különben az eredeti törtek számolnak. |
| Az utolsó többértelmű elemzés megőrzése | `slicing/geometry_arrangement.py` | Egyetlen elem, teljes bemenet szerint, szálanként. |
| Fordulásvizsgálat egész számokkal | `slicing/planar_contours.py` | Egzakt; 200 000 véletlen eseten azonos a törtekkel. |
| Vektoros előszűrő az egymásba ágyazásnál | `slicing/planar_contours.py` | Csak biztosan kizárt párokat hagy ki. |

Pontosságot nem csökkentettem, és egyetlen javítási kísérletet sem hagytam ki.

| Mérés (hideg tár, s) | Előtte | Utána |
|---|---:|---:|
| 35 szürke Eiffel-sík, középérték | 1,52 | 0,69 |
| 35 szürke Eiffel-sík, legrosszabb | 28,9 | 6,6 |
| 35 szürke Eiffel-sík, összesen | 237 | 60,5 |
| Eiffel 103. réteg, szürke | 28,90 | 5,97 |
| Eiffel 97. réteg, szürke | 24,4 | 6,6 |
| Eiffel 100. réteg, jó | 3,33 | 1,42 |
| Eiffel 400. réteg, jó | 0,185 | 0,117 |
| Eiffel 210. réteg, jó | 0,166 | 0,22 (mérési zaj; a köztes mérésben 0,125) |
| snakes 116. réteg, szürke | 0,29 | 0,22 |
| snakes 106. réteg, javított | 0,124 | 0,051 |
| guinlet_flat_bottom 21. / 101. / 201. réteg | 1,44 / 1,95 / 1,20 | 1,12 / 1,29 / 0,59 |
| Memóriacsúcs | 405 MB | 405 MB |

- Mind a 45 sík eredményének ellenőrző összege azonos előtte és utána.
- A kiválasztott egyedi síkokat legalább háromszor mértem.
- A tárból vett eredményt a 2. pont táblázata mutatja külön.

**Teljes GUI-sorozat.** Eiffel 0°: 403 s (01.5, terheletlen gép) → 172 s. Eiffel 10°: 656 s → 170 s, de az előtte-érték erősen terhelt gépen készült, ezért ez az arány nem pontos. A snakes 13,5–15,8 s-ról 10,7–12,3 s-ra változott.

**Mérési körülmény.** A gép két magos, és a mérések alatt végig futott egy kb. egy magot lefoglaló böngészőfolyamat (terhelés 3–13). Az idők ezért nagyjából ±30%-ot szórhatnak.

## 4. C rész – az öt referenciasorozat

Robusztus mód, `S2_VARIABLE_TILT`, 0,20 mm, ugyanaz a profil, modellhelyzet és mintavétel.

| Eset | Összes / szürke | Egyezik a 01.5 exportjával | Egysíkos hívás a folyamaton át | Sík- és szálszeletelő |
|---|---:|---|---:|---:|
| snakes 0° / 0° | 534 / 1 | minden rekord | 534 / 534 | 534 / 534 |
| snakes 30° / 0° | 601 / 0 | minden rekord | 601 / 601 | 601 / 601 |
| snakes 30° / 85° | 588 / 0 | minden rekord | 588 / 588 | 588 / 588 |
| Eiffel 0° / 0° | 604 / 35 | minden rekord | 604 / 604 | 601 / 604 |
| Eiffel 10° / 0° | 596 / 58 | minden rekord | 596 / 596 | 593 / 596 |
| **Összesen** | **2923 / 94** | **0 eltérés** | **2923 / 2923** | **2917 / 2923** |

- **Mit hasonlítottam össze:** állapot, sík, kontúrok, lyukak, területek, párok és javítási döntések. Csak az időmezők maradtak ki. Az `ADAPT-01.5/check_adapt015.py` a három általa ismert exportra `PASS`.
- **A hat ismert eltérés ugyanaz maradt:** Eiffel 0° 100., 210., 399. és Eiffel 10° 112., 391., 396. réteg, legfeljebb 0,00101 mm. Ezek nulla szélességű tüskék, az okukat az ADAPT-01.5 jelentés írja le.
- **A legkisebb síktávolság** az Eiffel 10°-nál változatlanul 0,09998768279846038 mm.
- **Korlátos szálrétegek, külön alapérték:** a snakes robusztus módban 535 / 535, legacy módban 506 / 535, mint a 01.5-ben. Az 535 szálréteg nem ugyanaz, mint az 534 GUI-sík.

## 5. C rész – a három teljes próba

Minden futás ugyanazzal a két fájllal, a `config-v1.2` profillal, 0,2 mm-es lépéssel, egymás után történt. A pontos parancsok és idők a `c/run_trials.sh` fájlban és a `c/trials/*.log` naplókban vannak.

| Bemenet | SHA-256 | Azonos a korábbi futásokéval |
|---|---|---|
| `stl/random-part.stl` | `8ea38aa5…` | igen |
| `stl/definy test snakes.stl` | `a0262842…` | igen |

| Próba | Kimenet | Idő | Hiba |
|---|---|---:|---:|
| `slice_trial_01_toolpaths.py` | `c/trials/slice_trial_01/toolpaths/` | 602 s | 0 |
| `slice_trial_02_beads.py` | `c/trials/slice_trial_02/beads/` | 1499 s | 0 |
| `strand_02_trial.py` (6 generáció, 8 utód, mag 20261211) | `headless_results/strand_02/adapt_01_6/` | 1806 s | 0 |

**random-part:** mind a négy pálya, réteglista és ágjegyzék bájtra azonos a decemberi futásokéval. A szálgráf azonosítója és mind a négy ütemezés azonosítója is megegyezik.

**snakes:** a kilenc korábban hiányzó réteg elkészült.

| Út | Réteg előtte | Réteg utána | Leghosszabb alátámasztatlan szakasz | Kihagyott belső pontok | Üresjárat |
|---|---:|---:|---:|---:|---:|
| Vízszintes rétegek | 526 / 535 | **535 / 535** | 159,6 → 9,9 mm | 87 → 1 | 123,8 → 124,9 m |
| Régiók | 1267 / 1276 | **1276 / 1276** | 159,9 → 19,2 mm | 87 → 1 | 51,6 → 52,7 m |
| Csoportok, egyenletes réteg | 1267 / 1276 | **1276 / 1276** | 159,9 → 9,6 mm | 87 → 1 | 33,6 → 34,7 m |
| Csoportok, saját rétegvastagság | 904 / 911 | **911 / 911** | 159,9 → 10,5 mm | 89 → 3 | 24,6 → 25,4 m |

A snakes pályáit a próbák **továbbra sem fogadják el**. Az `UNRESOLVED_SECTIONS` ok megszűnt, de a `COVERAGE` mind a négy úton, a `BEAD_SPANS` a két csoportos úton megmaradt. A maradék hosszú áthidalások nagy része a 101 mm feletti rétegek kontúrjain van.

**Hiányzó fájlok:**

- A `random-part` mappában nincs régiós út és `metszetjavitasok.json`: a kereső egyetlen régiót talált, és javításra nem volt szükség.
- Régen meglévő fájl nem hiányzik.
- A `strand_02_trial.py` szállistát nem ír, csak a blokkolt szálakat és a jelölteket. A szálpopulációt ezért a `c/population.py` építette fel újra.
- A szálorientációk gyorsítótára a megváltozott kód miatt érvénytelen volt, a próba újraszámolta őket. Ez 201 s volt a random-partnál és 1083 s a snakesnél, vagyis a futásidő több mint kétharmada.

## 6. C rész – STRAND-02 a korábbi futáshoz képest

A szál azonosítója a pontjaiból, vastagságából, normálisaiból és keresztmetszetéből képzett kivonat, így az azonos azonosító azonos fizikai szálat jelent.

### 6.1. Számok

| Mennyiség | random-part | snakes előtte | snakes utána |
|---|---:|---:|---:|
| Réteg, ebből jó | 191 / 191 | 535 / 526 | 535 / **535** |
| Szál összesen | 8923 | 12 353 | **12 584** |
| Helyben elutasított | 0 | 124 | **71** |
| Szülő miatt blokkolt | 0 | 10 286 | **10 564** |
| Ütemezhető | 8923 | 1943 | **1949** |
| Ebből más alátámasztással | 0 | 23 | 28 |
| Ellenőrizhetetlen metszet | 0 | 9 | 0 |

### 6.2. Új szálak és újonnan ütemezhetővé vált szálak

- **Új szál: 231**, kizárólag a 106–111. és a 114–116. rétegen. Egyetlen korábbi szál sem tűnt el.
- **A közös 12 353 szálból egy sem lett újonnan ütemezhető**, és egy sem veszítette el ezt az állapotát.
- **A hat többlet mind az új szálak közül való.** Az 1943 → 1949 változás tehát a populáció bővülése, nem az ütemező javulása.
- **53 régi szál helyi ítélete elutasítottból elfogadottra váltott**, a 112. és a 117. rétegen. Ezek a hiányzó rétegek fölött feküdtek, most van alattuk anyag. Ütemezhetők ettől még nem lettek, mert egy másik szál továbbra is blokkolja őket.

### 6.3. Üzemmódok és generációk

Mindkét modellnél mind a négy üzemmód végrehajtható és egymással azonos eredményű. 52–52 jelölt készült, ebből 51–51 végrehajtható. A léptetett és a teljes kiértékelés eltérése 0.

### 6.4. Mi blokkolja a maradékot

| Hely | Elutasított szál | Ok | Blokkolt leszármazott |
|---|---:|---|---:|
| 101. réteg, z = 20,2 mm, x ≈ −8,0, y ≈ −1,3 (pályakoordináta) | 1 | `FLOATING_LOOP` | **10 557** |
| 503–535. réteg, z ≥ 100,6 mm | 70 | 68 `BRIDGE_TOO_LONG`, 2 `FLOATING_LOOP` | a többi 7, illetve részben ugyanazok |

Az első sor egy 2,58 mm hosszú kontúr, amely alatt nincs anyag: a modellnek ott egy új része kezdődik. Ez a szál a korábbi futásban is ugyanígy el volt utasítva, de akkor csak 34 szálat blokkolt, mert a fölötte hiányzó rétegek megszakították a láncot. A 10 564 blokkolt szálból 10 003-at most egyedül ez a hurok tart vissza. Virtuális támaszt és szabálylazítást a feladat kizár, ezért nem nyúltam hozzá.

## 7. Tesztek

| Kör | Eredmény |
|---|---|
| Célzott pipeline-tesztek (30 fájl) | 623 egyedi teszt, mind sikeres, kihagyás nincs |
| Célzott GUI-tesztek (13 fájl) | 179 egyedi teszt, mind sikeres, kihagyás nincs |
| Ebből új | 14 + 1 csatoló (`test_section_worker`), 17 GUI (`test_main_window_section_jobs`) |

- **Lefedett helyzetek,** késleltetett, determinisztikus feladatokkal: gyors A–B–A váltás, tárból vett eredmény lassú kérés közben, elavult hiba, folyamathiba és újrapróbálás, háló- és profilcsere, export számítás közben, bezárás számítás közben.
- **Négy meglévő GUI-tesztfájl módosult** (`test_main_window_reference_plane_preview`, `_geometry_mode`, `_layer_sequence`, `_background`). Most megvárják a háttérben készülő metszetet, az elvárásaik nem változtak.
- **Útközben talált hiba, javítva:** a leállítás eleinte 3,6 s-ig is tartott, mert az elrendezésvizsgálatban nem volt ellenőrzőpont. Most terhelt gépen kb. 1 s. A teszt időkorlátját 3 s-ról 5 s-ra emeltem.
- **Tesztregiszter:** `a272c92e…`, három új bejegyzés. Az előző nyolccal együtt **11 vár jóváhagyásra**.
- **Teljes regresszió nem futott**, a feladat célzott teszteket kért.

## 8. Maradék kockázatok és nem ellenőrzött pontok

1. **A rajzolás továbbra is 0,3–0,5 s képenként,** ritkán több. Ezt csak másik rajzolási megoldás javítaná.
2. **Nem ellenőrzött:** a GUI más operációs rendszeren és csomagolt alkalmazásból. A számítófolyamat a futtató Pythont indítja újra, ez csak forrásból, macOS-en van kipróbálva.
3. **Nem ellenőrzött:** a `task_02_07_06b_vis_01`–`03` szkriptek futása. Egy-egy sort kaptak, hogy szinkron metszettel dolgozzanak, de csak a fordításukat próbáltam.
4. **A legacy snakes batch** változatlanul hibával áll meg a 81. rétegen, mert a háló nyitott.
5. **A pályák fizikailag nem igazoltak.** Egyetlen eredmény sem nyomtathatósági állítás.

## 9. Döntésre vár

1. **A 11 `PENDING` tesztregiszter-bejegyzés** jóváhagyása.
2. **A snakes lebegő hurka a 101. rétegen:** a modell módosítása, más építési irány vagy későbbi támaszfeladat. Amíg ez nyitott, a snakes szálainak csak kb. 15%-a ütemezhető.
3. **Legyen-e külön feladat a rajzolás gyorsítása,** hogy az 500 ms-os célérték minden esetben teljesüljön.
4. **Korábbról nyitott:** a 0,1 mm-es kiterjedési határ, és hogy a 0,1 mm a rétegek normálisa mentén is alsó határ legyen-e.

## 10. Bizonyíték és git-állapot

| Hely | Tartalom |
|---|---|
| `base_status.txt`, `base_sha256.txt`, `base/` | a munkafa és a forrás a módosítás előtt |
| `a/` | szívverésmérések előtte, szállal, folyamattal és a gyorsítás után |
| `b/` | profilok és síkonkénti mérések |
| `c/gui_export/`, `c/compare_exports.json`, `c/check.txt` | a visszajátszás és az összevetése |
| `c/parity*.json`, `c/headless_cases.json` | belépési pontok, robusztus és legacy alapérték |
| `c/trials/`, `headless_results/strand_02/adapt_01_6/` | a három próba teljes kimenete |
| `c/population.json`, `c/trials/compare_history.txt` | szálpopulációk, összevetés a korábbi futásokkal |
| `tests/` | tesztfutások jegyzékei |

**Új forrásfájlok:** `slicing/interrupt.py`, `slicing/section_worker.py`, `slicing/test_section_worker.py`, `ui/section_jobs.py`, `ui/test_main_window_section_jobs.py`, `tests/test_section_worker.py`.

**Módosított forrásfájlok:** `slicing/` alatt `section_service.py`, `geometry_arrangement.py`, `planar_contours.py`, `contour_graph.py`, `reference_plane_slicing.py`; `ui/` alatt `reference_plane_preview.py`, `main_window.py` és a négy említett tesztfájl; `scripts/` alatt a három `vis` szkript és a `test_id_registry.json`.

**Git:** minden változás véglegesítetlen, semmi nincs stage-elve, a `git diff --check` tiszta. A `fiveaxis-beallitasok.json`, a `geometry_knowledge.sqlite`, az `ADAPT-01.5/` és a korábbi bizonyítékok változatlanok. A rámpa, a javítási határértékek, a topológiai védelmek, a támaszszabályok és a kinematika nem változtak. Az ADAPT-01-CLOSE nem kezdődött el.
