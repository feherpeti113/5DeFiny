# ADAPT-01.1 / ADAPT-01.2 – Apró önátfedések egyesítése és vágósík-áthelyezés

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `6e32c4f` + nem véglegesített munkafa · 2026-12-13
**Előzmény:** [ADAPT-00](ADAPT-00_REPORT.md) (a szürke rétegek okai)
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a többi útvonal a repó gyökeréhez képest értendő.
**Fizikai státusz:** `NOT_QUALIFIED`. A zöld réteg geometriai ellenőrzést jelent, nem nyomtathatóságot. Commit és tag nem készült. A tervezett ADAPT-01.3 diagnosztikai nézet tulajdonosi döntéssel **törölve**.

## 1. Eredmény

Mindkét javítás elkészült, és a GUI-ban **automatikusan, a háttérben fut** minden rétegsorozaton. Ez a tulajdonos második döntése (2026-12-13); az első változatban még alapból kikapcsolt kapcsolók voltak.

- Nincs hozzá kapcsoló, külön szín vagy jelzés. A sikeresen javított réteg a szokásos szabályok szerint, a javított kontúrral jelenik meg.
- Ha a javítás nem sikerül, a réteg szürke (`UNRESOLVED`) marad.
- A javítás bizonyítéka csak a futási naplóba kerül.
- A topológiai védelmek nem változtak.

| Modell | Geometria-mód, rétegzés | Javítás | Réteg | Szürke előtte | Szürke utána |
|---|---|---|---:|---:|---:|
| snakes | robusztus, 0° | 01.1 | 534 | 10 | **1** |
| snakes | robusztus, 30° | 01.1 | 601 | 10 | **0** |
| flower-vase | legacy, S0 | 01.2 | 817 | 3 | **0** |
| definy test | legacy, S0 | 01.2 | 432 | 3 | **0** |
| chainmail | legacy és robusztus, S0 | 01.2 | 22 | 3 | **0** |
| Fantastic_Crift | legacy és robusztus, S0 | 01.2 | 124 | 9 | **0** |
| maró talpa p2 | legacy, S0 | 01.2 | 99 | 3 | **0** |
| Clone Trooper | legacy, S0 | 01.2 | 1433 | 3 | **0** |
| snakes (ellenpróba) | legacy, S0 | 01.2 | 534 | 36 | 36 |

- **Javítás nélkül semmi nem változik.** Mind a 11 mért esetben az időmezők nélküli teljes eredmény SHA-256-ja és a sorozat-azonosító egyezik a `6e32c4f` verzióéval.
- **A tervezett réteghatárok nem változnak.** Minden esetben azonos a síkok listájának SHA-256-ja a javítás előtt és után.
- **Az ellenpróba helyesen nem változik.** A legacy snakes szürke rétegeit nyitott lánc és nem-manifold él okozza, nem síkba eső lap. Ilyenkor a 01.2 nem próbálkozik.
- **A snakes 0°-os futásában a 116. réteg szürke maradt** (3.2). Ez eltér a korábbi várakozástól, amely mind a tíz réteg javulását jelezte.

## 2. Mit csinálnak

Mindkettő az új `slicing/section_corrections.py` modulban van.

### 2.1 ADAPT-01.1 – `SMALL_OVERLAP_UNION_V1`

Csak robusztus módban hat. Ha egy kontúr önmagát metszi, és emiatt egy apró területet kétszer fed le, a metszet anyagát egyesítettnek veszi. Minden feltételnek teljesülnie kell:

| Védelem | Feltétel | Elutasítás oka |
|---|---|---|
| Terület | a kétszer fedett terület rétegenként **összesen** ≤ 0,001 mm² | `AREA_ABOVE_LIMIT` |
| Kiterjedés | egy átfedés legfeljebb 0,1 mm hosszú | `EXTENT_ABOVE_LIMIT` |
| Érintkezés | csak valódi keresztezés, és csak egy kontúron belül | `CONTACT_NOT_A_CROSSING`, `CROSSES_ANOTHER_CONTOUR` |
| Fedettség | nincs fordított vagy háromszor fedett terület | `INVERTED_REGION`, `COVERED_MORE_THAN_TWICE` |
| Topológia | minden kontúrból pontosan egy, azonos értelmű kontúr lesz | `CONTOUR_COUNT_CHANGES`, `CONTOUR_SENSE_CHANGES` |
| Önálló kontúr | átfedés belsejében lévő kontúrt nem dob el | `CONTOUR_INSIDE_OVERLAP`, `OVERLAP_INSIDE_MATERIAL` |
| Újraellenőrzés | az új metszet átmegy a változatlan kontúrellenőrzésen és az egzakt elrendezésvizsgálaton | `UNION_NOT_VALID`, `REVALIDATION_FAILED` |

A 0,1 mm-es kiterjedési határ saját választás (a 0,4 mm-es szál negyede), tulajdonosi megerősítésre vár.

### 2.2 ADAPT-01.2 – `COPLANAR_RESAMPLING_V1`

Csak akkor próbálkozik, ha a síkba eső lap igazolt, és nincs mellette nyitott lánc vagy nem-manifold él. A vágási arányok és a számításuk a meglévő kódból jönnek: `layer_toolpath.PathSettings.shares` (0,5 / 0,4 / 0,6 / 0,3 / 0,7) és `adaptive_layers.TrialLayer.section_level`. Az első olyan vágást fogadja el, amely:
- szabályos metszet, és a réteg tervezett határai között van;
- átmegy a robusztus mód metszetszabályain, legacy módban is;
- egy az egyben ugyanazokat a kontúrokat adja (a lyukakat is), mint a közvetlenül a tervezett sík alatti metszet.

Ezután a teljes sorozat ellenőrzése már a ténylegesen használt metszetekkel fut le.

### 2.3 Megjelenítés és bizonyíték

- **Megjelenítés és export:** a réteg metszete a javított metszet (egyesített kontúr, illetve az áthelyezett sík kontúrja). Figyelmeztető jelző nem kerül rá.
- **Memóriában:** az eredeti metszet a rétegnél megmarad (`planned_slice_result`), a 01.1-nél az eredeti `REJECTED` ítélet is.
- **Futási napló** (`logs/`, `layers_finished` esemény, `section_corrections`): összesítés és rétegenkénti rekord az elutasított próbálkozásokról is. Tartalmazza az okot, a mért eltéréseket, a 01.2-nél az eredeti és a kiválasztott síkot. Az eredeti kontúrpontok nincsenek a naplóban, a modellből újraszámolhatók.
- **Exportfájlok:** bizonyítékot nem tartalmaznak. A sorozat `params` mezőjében a két javítás beállítása szerepel, mert része a sorozat-azonosítónak.

## 3. Eltérések

### 3.1 Legnagyobb értékek

| Mennyiség | Legnagyobb érték | Határ |
|---|---|---|
| 01.1: kétszer fedett terület rétegenként | 0,000123 mm² (snakes 0°, 114. réteg) | 0,001 mm² |
| 01.1: a határvonal elmozdulásának felső korlátja | 0,0372 mm (ugyanott) | 0,1 mm |
| 01.1: területmérleg hibája (eredeti − egyesített − kétszer fedett) | 3·10⁻¹² mm² | – |
| 01.2: a vágósík távolsága a tervezettől | 0,1 mm (minden esetben a 0,5-ös arány) | a rétegen belül |

### 3.2 A 116. réteg (snakes, 0°, z = 23,2 mm)

A kétszer fedett terület itt is elenyésző (0,0000018 mm²). Két átfedés azonban egy kb. 0,05 mm hosszú, 2·10⁻⁸ mm² területű rést zárna be, így az egy kontúrból kettő lenne: egy külső és egy új lyuk. A topológiai védelem ezt elutasítja (`CONTOUR_COUNT_CHANGES`). A védelmet nem lazítottam.

### 3.3 Áthelyezett vágások

Terület közvetlenül a tervezett sík alatt és a kiválasztott síkon:

| Modell | Réteg | Tervezett z → vágás z (mm) | Kontúr alatta → vágásnál | Terület alatta → vágásnál (mm²) | Változás |
|---|---:|---|---|---|---:|
| flower-vase | 10 | 2,0 → 1,9 | 1 → 1 | 3215,6 → 3215,1 | −0,02 % |
| definy test | 100 | 20,0 → 19,9 | 1 → 1 | 2526,7 → 2565,2 | +1,52 % |
| chainmail | 20 | 4,0 → 3,9 | 25 → 25 | 1354,0 → 1444,8 | +6,71 % |
| Fantastic_Crift | 10 | 2,0 → 1,9 | 16 → 16 | 5714,1 → 5713,7 | −0,01 % |
| Fantastic_Crift | 19 | 3,8 → 3,7 | 11 → 11 | 1606,7 → 1617,2 | +0,66 % |
| Fantastic_Crift | 25 | 5,0 → 4,9 | 9 → 9 | 1375,6 → 1376,6 | +0,07 % |
| maró talpa p2 | 25 | 5,0 → 4,9 | 1 → 1 | 357,2 → 322,6 | −9,67 % |
| Clone Trooper | 1105 | 221,0 → 220,9 | 4 → 4 | 3105,5 → 3103,4 | −0,07 % |

A százalékos változás a ferde falakból adódik, a réteg közepe és teteje között.

**Külön ellenőrizve:** a tervezett síkon a hibás metszet kontúrszáma néha más. A maró talpánál 4, a chainmailnél 13, a Fantastic_Crift 19. rétegénél 3 volt. Ezek már a sík **fölötti** réteg kontúrjai: a vágás itt kerekítési hiba miatt hol a sík alatti, hol a fölötti anyagot mutatja. Négy modellen egy kontúroktól független területszámítás minden vizsgált síkon 3 tizedesre egyezett. A kiválasztott metszet a réteg saját anyaga, kontúr nem veszett el (`boundary_check.txt`).

## 4. Futásidő

CPU-idő a rétegsorozatra, a legjobb futás három közül (Clone Trooper: egy futás), javítás nélkül → javítással. Az első változaton mért értékek; az automatikus változatot esetenként csak egyszer futtattam, terhelt gépen, ezért abból többletet nem számolok:

| Modell | Kikapcsolva | Bekapcsolva | Többlet |
|---|---:|---:|---:|
| snakes 0° (01.1) | 11,45 s | 12,61 s | +10 % |
| snakes 30° (01.1) | 10,22 s | 11,45 s | +12 % |
| flower-vase | 13,50 s | 13,68 s | +1 % |
| definy test | 0,86 s | 0,85 s | mérési zajon belül |
| chainmail (legacy / robusztus) | 3,02 / 9,69 s | 3,33 / 10,45 s | +10 % / +8 % |
| Fantastic_Crift (legacy / robusztus) | 0,48 / 3,14 s | 0,69 / 3,50 s | +43 % (0,2 s) / +11 % |
| maró talpa p2 | 5,47 s | 5,79 s | +6 % |
| Clone Trooper | 164,7 s | 165,4 s | mérési zajon belül |

Az első változat kétszer ellenőrizte a sorozatot, ez a Clone Troopernél kb. 40 % többletet adott. A síkválasztás most az egyetlen ellenőrzés előtt fut, minden eredmény bitre azonos maradt. A régi mérés a `superseded/` mappában van.

## 5. Tesztek

Csak célzott, függőség szerint kiválasztott tesztek futottak, az automatikus változaton. **A teljes regresszió nem futott.**

| Csoport | Eredmény |
|---|---|
| pipeline, 12 fájl | 306 egyedi teszt, mind sikeres, 0 kihagyás (`SUBSET_COMPLETED`) |
| gui, 9 fájl | 118 teszt, mind sikeres, 0 kihagyás (`SUBSET_COMPLETED`) |

Új teszt 21 van: 19 a `slicing/test_section_corrections.py` fájlban, 2 a GUI-ban. Lefedik:
- a határ feletti területet (összesítve is) és kiterjedést;
- a nyitva maradó vékony rést és az átfedés által lezárt rést;
- a szándékos lyukat, a lyuk saját falának átfedését és a réteg közben kezdődő lyukat;
- az egymást metsző szigeteket és a falat átmetsző lyukat;
- a dőlt rétegeket, a következő vágási arányra lépést és a sikertelen próbálkozást;
- az automatikus működést: nincs kapcsoló, jelzés vagy exportált bizonyíték, a naplóban viszont ott a rekord;
- a korábbi kapcsolókkal mentett fájlok betöltését.

**Valós modellek újra:** mind a 11 esetben a javítás nélküli futás SHA-256-ja egyezik a bázissal, a tervezett síkok azonosak, és a szürke rétegek száma az 1. pont táblázata szerinti.
**Beállítástesztek:** a három korábban módosított GUI-tesztfájl visszaállt az eredetire, a mentett beállítások száma ismét 29.
**Tesztregiszter:** három új bejegyzés `PENDING`, SHA-256: `c7bebca4…`. Az [ADAPT-01.4](ADAPT-01.4_REPORT.md) további két bejegyzést adott hozzá, a jelenlegi SHA-256: `5201f945…`.

## 6. Használat

Nincs teendő, a javítások minden rétegenerálásnál maguktól lefutnak. A 01.1 csak robusztus geometria-módban hat.

Az első változatban mentett beállításfájlok (például a `fiveaxis-beallitasok.json`) és profilok továbbra is betölthetők. A bennük lévő két régi kapcsoló értékét a program figyelmen kívül hagyja.

A kutatási szkriptek és a kódkönyvtár alapértéke továbbra is javítás nélküli (`SectionCorrections()`), hogy a korábban rögzített eredmények megismételhetők maradjanak.

## 7. Korlátok

- A javítások csak a GUI által is használt referenciasíkos rétegsorozatra hatnak. A `batch_slice.py`, a `fiveaxis_headless.py` és a szálpróbák nem használják őket. A 01.1 normalizálója a síkszeletelőnek átadható, de nincs bekötve.
- Az egysíkos nézetben kézzel beállított síkot a program nem javítja, ott az eredeti ítélet látszik.
- Áthelyezett vágásnál a kiírt „távolság az előző rétegtől” a tényleges vágástól számít, ezért 0,2 mm-es lépésnél 0,1 és 0,3 mm is megjelenhet. A réteghatárok ettől nem változnak.
- Ha egy csúcs pontosan egy másik élre esik, a 01.1 elutasítja az átfedést. Ez szándékosan szigorú.
- Egy rétegsorozat-azonosító eltér a javítás nélküli azonosítótól, mert a javítások a paraméterek részei.

## 8. Változatlan területek

A támaszkezelés, a gépgeometria és a kinematika kódja nem változott. A futások a felhasználói profilokat, a beállításfájlt és a geometriai tudástárat nem módosították (SHA-256 előtte és utána azonos). A tudástár git-eltérése már a feladat előtt is megvolt.

## 9. Tulajdonosi döntések

1. Megfelel-e a 0,1 mm-es kiterjedési határ?
2. A 116. réteghez hasonló, átfedés által lezárt parányi rés kitölthető legyen-e, saját területhatárral? Javaslat: egyelőre maradjon elutasítva.
3. A három `PENDING` tesztregiszter-bejegyzés jóváhagyása commit előtt.

## 10. Bizonyítékok

A `headless_results/adapt_01/` mappában:
- `validate.py`, `boundary_check.py`, `run_all.sh`: a mérés megismétléséhez;
- `runs/`, `matrix.txt`, `comparison.txt`, `boundary_check.txt`: eredmények;
- `tests/`: az első változat tesztnaplói;
- `run_auto.sh`, `matrix_auto.txt`, `tests_auto/`: az automatikus változat ellenőrzése (`runs/*__auto_*.json`).
