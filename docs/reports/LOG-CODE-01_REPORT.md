# LOG-CODE-01 – Kompakt, kódolt, blokkos adattárolás

- **Projekt:** FiveAxis Slicer v2.0.11
- **Forrás:** a TASK-02.7.6A lezárt eredménye, `headless_results/task_02_07_06a/c69fab729cff2435e904/mtrun-df53c9ed31c06f63cb9e/transitions.sqlite` (557 MB).
  - A forrás tartalmazza a POSE_LINEAR futást és a négyes megfelelőségi igazolást is.
  - A konverzió csak ezek lezárása után indult, hogy hibásan minősített állapot ne kerüljön archiválásra.
- **Kimenet:** `headless_results/log_code_01/mtrun-df53c9ed31c06f63cb9e/`
- **Dátum:** 2026-11-25
- **Minősítés:** változatlan, **NOT_QUALIFIED**. Az adatok csak a modellezett gépre vonatkoznak.

## 0. Összefoglaló

| Követelmény | Eredmény |
|---|---|
| Veszteségmentes visszanyerés | **teljesül:** 8 355 825 / 8 355 825 rekord bitre egyezik (14 tábla, típus és lebegőpontos bitminta is), séma azonos, CRC-hiba 0 |
| Adatmennyiség | **teljesül:** 557 MB → **67,2 MB (8,3×)**; a 100 ezres mintán 42,1 → 8,6 MB (4,9×) |
| Teljes és részleges olvasás | **teljesül:** oszlopos olvasás 3,2×, futásonkénti olvasás 3,2×, egy oszlop 2,2×, hibás átmenetek 12× gyorsabb |
| 10 hézagsértés, 165 feloldatlan, 13+1 eset | **teljesül:** mind megvan és visszakereshető (4. fejezet) |
| Megszakított mentés felismerése, sértetlen blokkok visszaolvasása | **teljesül:** csonkítás és bithiba felismerve, a sértetlen blokkok olvashatók |
| Ismeretlen és jövőbeli kódok | **teljesül:** változatlanul tárolva, jelentve, `UNKNOWN<…>` névvel dekódolva |
| Régi SQLite, CSV és JSONL fájlok | **teljesül:** 16 SQLite, 70 CSV és 5 JSONL olvasható; a forrás SHA-256-ja változatlan, adatbázist nem töröltem |
| Korábbi regressziós tesztek | **teljesül** (7. fejezet) |
| **Mentési sebesség javítása** | **NEM teljesül:** 76,6 s, szemben az SQLite 51,5 s-ával (1,5× lassabb) |
| **Véletlen kulcskeresés ne romoljon jelentősen** | **NEM teljesül:** 256 µs, szemben az SQLite 32 µs-ával (8× lassabb); a 100 ezres mintán 151 és 26 µs (5,9×) |

A két nem teljesült pont okát és a lehetséges megoldásokat a 6. fejezet tárgyalja. Ezekről a felhasználónak kell döntenie.

## 1. Felépítés

**Fájlok:**
- `versions/v2.0.11/source/core/logcode/codebook.py`: központi kódszótár;
- `versions/v2.0.11/source/core/logcode/blockstore.py`: konténer (`.fxcb`);
- `scripts/log_code_01.py`: konverzió, ellenőrzés, robusztussági próba, mérés.

### 1.1 Központi, verziózott kódszótár

- **Verzió:** v1.
- **Tartalom:** 13 névtér, mindegyik az eredeti értékkel és jelentéssel. A kódok jelentése nem változott.
  - `engine.sample_state`, `hp.class`;
  - `v0275.{state,pair,origin,raw}`;
  - `t0276a.{status,rule,axis,pair,sample_code,origin,flag}`.
- **Miért kell névtér:** ugyanaz a név a két adatbázisban mást jelent. Az `origin` 0 a 02.7.5-ös validációban `none`, a 02.7.6A-ban `endpoint_bound`.
- **Globális kód:** `alap + érték`, jelzőknél `alap + bitindex`, ütközés nélkül (ellenőrzött).
- **A forrás `codes` tábláinak ellenőrzése:** a konverzió előtt mindkét forrás-adatbázis `codes` tábláját összevetem a szótárral; eltérés esetén a konverzió leáll. Eltérés: 0.
- **A motor konstansaival is egyezik:** `motion_transition.STATUSES/RULES/FLAGS/PAIRS`, `boundary_search.state_label`, `head_position_search.CLASSES` (teszt).
- **Bővítés:** a szótár csak hozzáfűzéssel bővülhet; az `extends()` ellenőrzi, hogy egy újabb változat megtartja-e a régi jelentéseket.
  - A 02.7.6A igazolási bitjei (1024–16384) így kerültek be a `t0276a.flag` névtérbe.
- **Ismeretlen kódok:**
  - az ismeretlen érték `UNKNOWN<névtér:érték>`, az ismeretlen bit `UNKNOWN_BIT_k` néven dekódolódik;
  - a nyers egész szám mindig megmarad;
  - a fájl a saját szótárát is magában hordozza.

### 1.2 A konténer (`.fxcb`)

```
MAGIC | formátum | fejléc JSON (szótár, ujjlenyomatok) | CRC
blokk*: 'FXBK' | fejléc JSON + CRC | lapkönyvtár (bináris + CRC) | lapok
lábléc: minden blokk helye és fejléce (zlib) | 'FXCBEND!' | lábléc-offset | CRC  ← commit
```

- **Blokk:** egy tábla legfeljebb 16 384 sora, kulcsrendben.
  - A fejlécben: első és utolsó kulcs, zónatérkép (oszloponkénti min/max), ismeretlen kódok, oszloprend.
- **Lap:** 512 sor, PAX-elrendezésben.
  - Minden oszlop oszlopfolytonosan, egyetlen zlib-folyamban.
  - Saját CRC, bináris oszlopfejlécek.
  - Kulcskeresésnél egyetlen lapot kell kicsomagolni.
- **Gyakori és részletes rekordok külön:** a `grid_transitions` sorai két külön folyamba kerülnek.
  - `data`: a `NO_DETECTED_VIOLATION` sorok, nagy tömörített blokkokban.
  - `detail`: minden más státusz, kis, külön kereshető blokkokban (1 024 sor).
  - A zónatérkép a hibás átmenetek lekérdezésénél átugorja a `data` blokkokat.

**Oszlopkódolás (veszteségmentes):**

| Típus | Kódolás |
|---|---|
| egész | eltolás + legkisebb szélesség (u8…u64), szükség esetén delta |
| redundáns azonosító (`start_id`, `end_id`, `state_id`) | maradék a rácsindexekből számolt értékhez képest; **az eredeti azonosító megmarad** (hibás érték esetén is, tesztelve) |
| valós | pontos IEEE-754 bitek, bájtkeveréssel; NULL-hely nélkül; kevés különböző értéknél bitmintaszótárral |
| szöveg, blob | szótár vagy hosszelőtagos UTF-8 |
| vegyes SQLite tárolási osztály | címkézett JSON, a valós számok `float.hex` alakban |
| NULL | külön bittérkép |

**Rács-koordináták:**
- Az indexek (`ia`, `it`, `iz`, `axis`) egész számként tárolódnak.
- A belőlük következő állapotazonosítók csak maradékként: blokkonként néhány bájt.
- A kulcs laponként egy rejtett, összecsomagolt kulcsoszlopként (`__pk`) is megvan a gyors kereséshez.

**Változatlan futásparaméterek:**
- Egyszer szerepelnek: a `runs` és `meta` tábla, valamint a fájlfejléc (forrás SHA-256, `run_id`, ujjlenyomat-hash, a futásonkénti konfigurációazonosítók).
- Rekordonként csak a `run_key` egész szám marad.

**Eredeti azonosítók:**
- az elsődleges kulcsok változatlanok;
- rowid-táblákban a rowid is tárolódik (`_rowid_`);
- a `restore_sqlite()` az eredeti sémával és rowid-okkal építi vissza az SQLite-ot (tesztelve).

## 2. Veszteségmentesség

**Módszer:** az összevetés soronként, elsődleges kulcs szerint, közvetlenül az eredeti SQLite-tal történt.
- Az egyezés típusra is pontos: az `int` és a `float` nem keverhető.
- A lebegőpontos értékeket bitmintára hasonlítottam, így a −0,0 is megmarad.

| Adatkészlet | Tábla | Rekord | Eltérés | Többlet | Séma | CRC-hiba | Ismeretlen kód |
|---|---|---|---|---|---|---|---|
| teljes TASK-02.7.6A | 14 | **8 355 825** | **0** | 0 | azonos | 0 | 0 |
| 100 ezres minta | 14 | 330 902 | 0 | 0 | azonos | 0 | 0 |

**A teljes adatkészlet táblái:**

| Tábla | Rekord |
|---|---|
| `grid_transitions` | 7 029 060 |
| `nodes` | 1 195 863 |
| `kinematic_checks` | 52 327 |
| `transition_detail` | 30 944 |
| `samples` | 22 443 |
| `edge_profiles` | 17 424 |
| `control_metrics` | 7 200 |
| `case_transitions` | 380 |
| `runs` | 48 |
| `progress` | 54 |
| `codes` | 37 |
| `meta` | 25 |
| `kinematic_findings` | 13 |
| `certificate_basis` | 7 |

**További ellenőrzések:**
- **Visszaállítás:** az `.fxcb`-ből visszaépített SQLite soronként egyezik a mintával.
- **Kulcsonkénti visszaolvasás:** az egyérték-dekódolás minden típusra egyezik a teljes dekódolással (teszt).

## 3. Megszakított és sérült mentés

A próba a 100 ezres minta fájlján futott.

| Eset | Commit | Helyreállítás | Eredmény |
|---|---|---|---|
| levágva 95 %-nál | nincs | blokkok átvizsgálása | mind a 100 000 fősor visszanyerve, 12 táblaséma |
| levágva 75 %-nál | nincs | átvizsgálás | 100 000 fősor, 11 tábla |
| levágva 50 %-nál | nincs | átvizsgálás | 100 000 fősor, 7 tábla |
| levágva 20 %-nál | nincs | átvizsgálás | a fő tábla sémája megvan, adatblokkja még nem: 0 fősor, 6 tábla |
| 1 bájt átfordítva, commitolt fájl | van | – | a `verify()` megnevezi a hibás blokkot (21); a többi olvasható |
| 1 bájt átfordítva, commit nélkül | nincs | átvizsgálás | a 21. blokk CRC-hibás, kihagyva; 83 616 / 100 000 fősor sértetlenül visszanyerve |
| író megszakítva (`abort`) | nincs | átvizsgálás | minden lezárt blokk olvasható (teszt) |

- **Commit:** a lábléc és a záró blokk írja; ennek hiánya jelzi a megszakított mentést.
- **Átvizsgálás:** minden blokk fejlécét, lapkönyvtárát és lapját CRC ellenőrzi. Sérült bájtok esetén a következő blokkjelnél folytatja.

## 4. Megőrzött eredmények

Az `.fxcb`-ből lekérdezett számok egyeznek az eredeti SQLite-tal:

| Futás | Státusz | Szám |
|---|---|---|
| teljes, JOINT_LINEAR | CLEARANCE_VIOLATION | **10** |
| teljes, JOINT_LINEAR | UNRESOLVED | **165** |
| teljes, POSE_LINEAR | CLEARANCE_VIOLATION | 13 |
| teljes, POSE_LINEAR | ACTUATOR_LIMIT | 13 |
| teljes, POSE_LINEAR | UNRESOLVED | 166 |
| kontroll, JOINT_LINEAR és POSE_LINEAR | CLEARANCE / UNRESOLVED | 2 / 165, illetve 2 / 166 |

- **A 13+1 ismert eset:** mind a 14 résszonda-eset megvan a `case_transitions` táblában. Ez 56 sor: 2 szabály × 2 futás.
  - POSE_LINEAR-rel mind reprodukált (28 sor, `reproduced = 1`).
- **Kódolt lekérdezés:** a `select('grid_transitions', 'status', [1, 2, 3, 4])` mind a 702 nem szabad átmenetet visszaadja. Ez megegyezik a 02.7.6A `nonfree_transitions.csv` sorainak számával.

## 5. Teljesítménymérés

**Mérési körülmények:**
- minden mérés külön folyamatban fut;
- a csúcsmemória ennek RSS-értéke; a Python + numpy alapszint kb. 25 MB;
- a 100 ezres mintán 3 ismétlés legjobbja, a teljes adaton 1 futás;
- a gép macOS, Python 3.9, csak a standard tömörítők érhetők el (zlib).

**A 100 ezres minta** minden táblát legfeljebb 100 000 sorra vág, köztük 100 000 `grid_transitions` sort.

| Mérés | SQLite | FXCB | Arány |
|---|---|---|---|
| fájlméret | 42,07 MB | 8,59 MB | **4,9× kisebb** |
| mentés (forrásolvasással) | 2,24 s / 99 MB | 4,00 s / 69 MB | 1,8× lassabb |
| teljes beolvasás, Python-sorokként (330 902) | 0,89 s / 34 MB | 0,88 s / 58 MB | ≈ |
| fő tábla, minden oszlop | 0,30 s / 72 MB | 0,10 s / 54 MB | 2,9× |
| részleges: egy futás (92 800 sor) | 0,29 s / 69 MB | 0,10 s / 49 MB | 3,0× |
| részleges: egy oszlop | 0,058 s / 40 MB | 0,027 s / 27 MB | 2,2× |
| véletlen kulcskeresés (20 000 + 2 000 hiányzó kulcs) | 26 µs / 46 MB | 151 µs / 49 MB | **5,9× lassabb** |
| hibás átmenetek (335) | 0,015 s | 0,007 s | 2,0× |

**A teljes TASK-02.7.6A adatkészlet** (8 355 825 rekord, ebből 7 029 060 `grid_transitions`):

| Mérés | SQLite | FXCB | Arány |
|---|---|---|---|
| fájlméret | 556,6 MB | **67,2 MB** | **8,3× kisebb** |
| mentés (benne 24 s forrásolvasás) | 51,5 s / 146 MB | 76,6 s / 72 MB | **1,5× lassabb**, fele memória |
| teljes beolvasás, Python-sorokként | 21,2 s / 34 MB | 18,6 s / 66 MB | 1,1× |
| fő tábla, minden oszlop | 21,3 s / 1 147 MB | 6,6 s / 1 246 MB | 3,2× |
| részleges: egy futás (617 372 sor) | 1,94 s / 287 MB | 0,61 s / 150 MB | 3,2×, fele memória |
| részleges: egy oszlop (7 M) | 3,53 s / 632 MB | 1,61 s / 87 MB | 2,2×, 7× kevesebb memória |
| véletlen kulcskeresés (20 000 + 2 000 hiányzó kulcs) | 32 µs / 48 MB | 256 µs / 59 MB | **8× lassabb** |
| hibás átmenetek (702) | 0,53 s / 34 MB | **0,043 s** / 32 MB | **12×** |

**Tömörítési arány táblaszinten:**
- a teljes fájl 8,3×;
- a minta 4,9×; ennek oka, hogy a kis táblák (szövegek, JSON-részletek) aránya ott nagyobb.

**A fejlesztés közben mért változatok** (teljes adat):

| Változat | Méret | Mentés | Kulcskeresés | Fő tábla oszlopai |
|---|---|---|---|---|
| teljes blokkos oszlopok | 57,5 MB | 127 s | 1 119 µs | 3,8 s |
| PAX, 256 soros lap, JSON-könyvtár | 72,7 MB | 105 s | 367 µs | 11,6 s |
| **PAX, 512 soros lap, bináris fejlécek (végleges)** | **67,2 MB** | **76,6 s** | **256 µs** | **6,6 s** |

## 6. Nem teljesült követelmények: okok és lehetőségek

### 6.1 Mentési sebesség (1,5× lassabb)

- **Az idő megoszlása:** a 76,6 s-ból 23,5 s a forrás SQLite olvasása; ez az SQLite-írás mérésében is benne van.
- **A maradék kb. 53 s:**
  - a sorok oszlopokká fordítása Pythonban;
  - a típusellenőrzés: az SQLite dinamikusan típusos, a veszteségmentességhez minden értéket ellenőrizni kell;
  - a numpy-átalakítás;
  - a zlib 6-os szint.
- **Az SQLite** ezzel szemben C-ben szúr be, tömörítés nélkül.

**Lehetőségek:**
- zlib 1-es szint: a söprés szerint kb. 5–8 %-kal gyorsabb mentés, de kb. 12–13 %-kal nagyobb fájl;
- C-gyorsítású kodek (`zstandard`/`lz4` csomag) és vektorosított típusellenőrzés: ezek a gépen nincsenek telepítve;
- közvetlen oszlopos írás a számítás végén, SQLite köztes lépés nélkül. A 02.7.6A script ma soronként ír SQLite-ba; ha közvetlenül oszlopokat adna át, a forrásolvasás és az átfordítás elmaradna.

### 6.2 Véletlen kulcskeresés (8× lassabb)

**Egy keresés megoszlása:**
- blokk és lap helye: 8 µs;
- lap beolvasása `pread`-del;
- kicsomagolás: kb. 65 µs, 18,7 KB nyers lap;
- fejlécértelmezés és kulcsdekódolás: kb. 50 µs;
- 17 érték kinyerése: kb. 100 µs.

**Ok:** az SQLite B-fája tömörítetlen lapokból, C-ben ad vissza egy sort. Itt egy tömörített lapot kell kibontani, és az értelmezés Python-szintű. A lapméret ezen alig változtat: a 128–1 024 soros lapokkal mért értékek 350–420 µs között szórtak. Az értelmezés tehát a szűk keresztmetszet.

**Lehetőségek (döntést igényel):**
1. **A pontszerű lekérdezések maradjanak a meglévő SQLite-on.** Az eredeti adatbázis úgyis megmarad (a feladat szerint nem törölhető). Az FXCB az archív, tömeges és hibalekérdezési út.
2. **C-gyorsítás** (például numba vagy egy kis C-bővítmény a lapdekódoláshoz). Becslésem szerint 50 µs alá vihető, de új függőség.
3. **A rácsszerkezet kihasználása.** A teljes futás kulcsai szabályos rácsot alkotnak, így egy jelenlétbittérkép és rangszámítás alapján a sorszám közvetlenül számolható, lapdekódolás nélkül. Ez a lapon belüli keresést szüntetné meg, a kicsomagolást nem.

**Már most gyors:** az ismételt keresés ugyanazon a lapon (LRU-gyorsítótár), illetve a hibás és részletes rekordok keresése, mert azok kis blokkokban vannak.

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

**Új tesztek:** `tests/test_logcode.py` (11 teszt, a pipeline csoportban). Lefedi:
- a kódszótár globális egyediségét és ütközésfelismerését;
- az egyezést a motor konstansaival és a két forrás `codes` táblájával;
- az ismeretlen és jövőbeli kódokat, valamint a bővítési szabályt;
- minden SQLite-típus bitpontos körútját (szélső lebegőpontos és 64 bites értékek, NULL, vegyes típus);
- a maradékkódolt azonosítókat (hibás azonosító is megmarad);
- a partíciót, a zónatérképet és a kulcsrendet;
- a csonkítást, a megszakított írást és a bithibát;
- az ismeretlen kódok jelentését;
- az újabb formátum elutasítását;
- a valós adatos konverziót és a SQLite-visszaállítást.

## 8. Fájlok és változatlanság

| Fájl | Méret |
|---|---|
| `transitions.fxcb` | 67,2 MB |
| `sample_100k.fxcb` | 8,6 MB |
| `sample_100k.sqlite` | 42,1 MB (összehasonlítási alap) |
| `convert.json`, `verify.json`, `robustness.json`, `bench.json` | mérési jegyzőkönyvek |

**Változatlan maradt:**
- a forrás `transitions.sqlite` (SHA-256 a futás előtt és után azonos);
- a 02.7.5-ös és korábbi adatbázisok, CSV- és JSONL-fájlok (csak olvasva);
- a gépgeometria, a kinematika, a mozgásinterpoláció és a hibák besorolása.

**A munka során:** adatbázist nem töröltem, és Git-commit nem készült.
