# ADAPT-01.4 – Kontúrgráf újraépítése

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `6e32c4f` + nem véglegesített munkafa · 2026-12-13
**Előzmény:** [ADAPT-01.1 / 01.2](ADAPT-01_REPORT.md)
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a többi útvonal a repó gyökeréhez képest értendő.
**Fizikai státusz:** `NOT_QUALIFIED`. A zöld réteg geometriai ellenőrzést jelent, nem nyomtathatóságot. Commit és tag nem készült.

## 1. Eredmény

Ha a 01.1 és a 01.2 nem tud kijavítani egy szürke réteget, a program újraépíti a réteg kontúrgráfját a hálóból, és meghatározza az anyagtartományt. Az új metszetet csak akkor fogadja el, ha az egyértelmű és igazolható. Egyébként a réteg `UNRESOLVED` (szürke) marad.

A korábbi tulajdonosi döntések érvényesek: automatikusan, a háttérben fut, nincs hozzá kapcsoló vagy külön szín, és a bizonyíték csak a futási naplóba kerül.

18 modellt mértem, ebből 15-öt mindkét geometria-módban (S0 rétegzés, 0,2 mm). Az „előtte” állapotban a 01.1 és a 01.2 már működik. Azok a futások szerepelnek, amelyekben volt szürke réteg:

| Modell | Mód | Réteg | Szürke előtte | Szürke utána | A megmaradók oka |
|---|---|---:|---:|---:|---|
| BE-body_ | legacy és robusztus | 328 | 68 | **0** | |
| sanding_stick | legacy és robusztus | 49 | 26 | **0** | |
| art_vase_3 | robusztus | 953 | 5 | **0** | |
| albero_natale_1 | robusztus | 949 | 4 | **1** | pontban érintkező kontúrok |
| grogu_door_stop | robusztus | 239 | 1 | **0** | |
| lattice_egg_lantern | robusztus | 577 | 1 | **0** | |
| EiffelTower_fixed | robusztus | 604 | 40 | **35** | többszörösen fedett anyag |
| snakes | robusztus | 534 | 1 | 1 | többszörösen fedett anyag (116. réteg) |
| snakes | legacy | 534 | 36 | 36 | nyitott háló |
| Baby_Yoda_v2.24 | legacy / robusztus | 449 | 72 / 83 | 72 / 83 | nyitott háló, átfedő testek, pontérintkezés |
| guinlet_flat_bottom | robusztus | 292 | 227 | 227 | átfedő testek, kisebb részben nyitott háló |
| koule1-meshed | legacy és robusztus | 53 | 25 | 25 | nyitott háló |
| dna-small | robusztus | 15 | 13 | 13 | átfedő testek |
| KaeporaGaebora | legacy / robusztus | 397 | 4 / 9 | 4 / 9 | nyitott háló, átfedő anyag |
| Hairy_Lion_small | robusztus | 259 | 9 | 9 | többszörösen fedett anyag |

- **Egyetlen réteg sem lett rosszabb**, és a tervezett síkok minden futásban azonosak.
- **Javítás nélkül semmi nem változik.** Mind a 11 korábbi esetben az időmezők nélküli eredmény SHA-256-ja, a sorozat-azonosító és a tervezett síkok listája is egyezik a `6e32c4f` verzióéval.

## 2. Hogyan működik

Új modul: `slicing/contour_graph.py`, `CONTOUR_GRAPH_REBUILD_V1`.

1. **Kontúrgráf.** Minden elmetszett háromszög egy irányított szakaszt ad, az anyag a bal oldalán van. Az irány a háromszög csúcssorrendjéből következik, nem számított hosszból vagy szögből. A síkra eső csúcs a sík fölöttinek számít, így a metszet a réteg saját, sík alatti anyagát mutatja.
2. **Anyagtartomány.** A meglévő egzakt elrendezésvizsgálat minden tartományra megadja, hányszor fedi anyag. Az egybeeső, ellentétes irányú falak kiejtik egymást.
3. **Igazolás.** Csak az a metszet fogadható el, amelyben minden tartomány 0-szor vagy 1-szer fedett. Ilyenkor a három szokásos kitöltési szabály ugyanazt adja, tehát egyetlen értelmezés lehetséges.
4. **Újraellenőrzés.** Az új kontúrok átmennek a változatlan kontúrellenőrzésen és még egyszer az elrendezésvizsgálaton. A területük a számítási tűrésen belül megegyezik a vágásokból számolt területtel.

A program rést nem hidal át, anyagot nem ad hozzá, és kitöltési szabályt nem választ. A kontúrtűrésnél közelebbi pontokat egy csomópontnak veszi, ahogy a síkszeletelő máshol is.

| Elutasítás oka | Jelentés |
|---|---|
| `OPEN_ORIENTED_CHAIN` | a háló nyitott vagy következetlen irányítású |
| `AMBIGUOUS_MATERIAL` | van többszörösen vagy fordítva fedett tartomány |
| `TOUCHING_AT_POINT` | kontúrok egyetlen pontban érintkeznek |
| `AMBIGUOUS_VERTEX` | nem dönthető el, mely pontok tartoznak össze |
| `NO_CUTS`, `NO_MATERIAL` | nincs vágás, illetve nincs anyag |
| `REBUILT_NOT_VALID`, `AREA_DIFFERS`, `CONTOUR_BELOW_TOLERANCE` | az új kontúr nem ment át az újraellenőrzésen |
| `TILT_ABOVE_PROFILE_MAX` | a sík dőlése a profil határa fölött van |

**Közös fallal érintkező testek:** az egybeeső fal kiesik, a két test egyetlen anyagtartomány lesz. Terület ettől nem keletkezik és nem vész el. A robusztus mód eddig is így kezelte, most a legacy módban javított rétegekre is igaz.

## 3. Pontosság

| Mennyiség | Legnagyobb érték |
|---|---|
| a kontúr elmozdulásának felső korlátja | 0,000052 mm (BE-body_) |
| eltérés a vágásokból számolt területtől | 0,0000069 mm² (albero_natale_1) |

**Független ellenőrzés:** a javított rétegekből modellenként és módonként legfeljebb 12-n, rétegenként legfeljebb 30 ponton összevetettem az új kontúrt az egész háló térszögéből számított anyaggal. Ez a számítás nem használja a vágásokat. A pontok fele közvetlenül a kontúrok mellett volt, 0,02 mm-re. Mind az 1851 pont egyezett. Ez mintavétel, nem minden rétegre kiterjedő bizonyítás.

## 4. Futásidő

CPU-idő a rétegsorozatra, egyetlen futásból, terhelt gépen. Az értékek tájékoztató jellegűek.

| Modell | Mód | Előtte | Utána | Javított réteg |
|---|---|---:|---:|---:|
| sanding_stick | legacy | 0,3 s | 3,8 s | 25 |
| BE-body_ | legacy | 12,2 s | 33,3 s | 66 |
| BE-body_ | robusztus | 46,9 s | 66,3 s | 66 |
| EiffelTower_fixed | robusztus | 317 s | 420 s | 5 |
| guinlet_flat_bottom | robusztus | 220 s | 328 s | 0 |
| koule1-meshed | legacy | 4,2 s | 11,8 s | 0 |

A BE-body_ modellen egy javított réteg kb. 0,3 s. A többlet az egzakt számításból adódik, és csak azokat a rétegeket terheli, amelyek egyébként szürkék maradnának. Szürke réteg nélküli modellnél nincs újraépítés. A `guinlet_flat_bottom` esetében a 108 s többlet eredmény nélkül telik el.

A BE-body_ 68 szürke rétegéből 66-ot, a sanding_stick 26-ból 25-öt kellett újraépíteni. A többi azért volt szürke, mert egy hibás szomszédos réteghez viszonyított.

## 5. Tesztek

Csak célzott, függőség szerint kiválasztott tesztek futottak. **A teljes regresszió nem futott.**

| Csoport | Eredmény |
|---|---|
| pipeline, 13 fájl | 318 egyedi teszt, mind sikeres, 0 kihagyás (`SUBSET_COMPLETED`) |
| gui, 9 fájl | 118 teszt, mind sikeres, 0 kihagyás (`SUBSET_COMPLETED`) |

Új teszt 12 van a `slicing/test_contour_graph.py` fájlban: 5 a javításra, 5 az elutasításra, 2 a vágásokra.

**Tesztregiszter:** két új bejegyzés `PENDING`, az ADAPT-01.1/01.2 három bejegyzésével együtt öt. SHA-256: `5201f945…`.

## 6. Korlátok

- A javítás csak a GUI referenciasíkos rétegsorozatára hat. A `batch_slice.py`, a `fiveaxis_headless.py`, a szálpróbák és az egysíkos nézet nem használják.
- A valós modelleket csak S0 (vízszintes) rétegzéssel mértem. A dőlt síkokat tesztek fedik le.
- Nyitott hálót nem javít. A koule1 modellben 0,39–2,3 mm-es rések vannak, ezeket lezárni már találgatás volna.

A támaszkezelés, a gépgeometria és a kinematika kódja nem változott.

## 7. Tulajdonosi döntések

1. **Egyesíthetők-e a valóban átfedő külön testek** (dna-small, guinlet_flat_bottom)? A „szigetet nem egyesítünk” szabály ezt most tiltja, ezért ezek a rétegek szürkék. Javaslat: egyelőre maradjon így.
2. **Az öt `PENDING` tesztregiszter-bejegyzés jóváhagyása** commit előtt.
3. Nyitott még a 01.1 0,1 mm-es kiterjedési határának megerősítése ([ADAPT-01, 9. pont](ADAPT-01_REPORT.md)).

## 8. Bizonyítékok

A `headless_results/adapt_01_4/` mappában:
- `compare.py`, `run_compare.sh`, `compare.txt`, `runs/`: előtte–utána mérés és független ellenőrzés;
- `survey.py`, `survey.json`: a szürke rétegek okainak felmérése;
- `run_tests.sh`, `tests/`, `tests.pipeline.txt`, `tests.gui.txt`: tesztnaplók;
- `profile_be.py`: a futásidő elemzése.

A javítás nélküli egyezés: `headless_results/adapt_01/runs/*__adapt014_off.json`.
