# EVOLVE-02A – Folyamatos, kis adattárú evolúciós 5D pályaoptimalizáló

**Projekt:** FiveAxis Slicer v2.0.11  
**Feladat:** EVOLVE-02A  
**Hivatkozási alap:** TASK-02.7.6B, `MOTION_5D_V1+GEOM_BOUND_5D_V1`, `GEOM_BOUND_V2`, LOG-CODE-01, CONFIG-SYNC-01  
**Aktív gépprofil:** `config-v1.2`; gépazonosító `c69fab729cff2435e904`  
**Profil SHA-256 (ellenőrizendő):** `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668`  
**Státusz:** fejlesztési utasítás, nem végrehajtott feladat.

**FONTOS:** Ezt az utasítást teljes egészében olvasd be fájlból. Az utolsó sor pontosan `END EVOLVE-02A`. Ha hiányzik, `INCOMPLETE_INSTRUCTIONS` állapottal állj meg.

## 0. Cél és szigorú hatókör

Készíts **korlátozott méretű, steady-state evolúciós pályaoptimalizálót**, amely kis számú, modellezett feltételek szerint ellenőrzött 5D pályajelöltet tart meg. Az elfogadott pályákból mutációval, pályaszakasz-keresztezéssel és helyi finomítással képez újakat. A legjobb ismert pálya minősége nem romolhat a generációk alatt; a nem megfelelő jelöltek teljes adatait alapértelmezésben ne archiváld.

**NEM cél:** a teljes 5D mozgástér újraszámítása, a szeletelő réteggenerátorának lecserélése, új kollíziós motor létrehozása, a Python-forrás önmódosítása, fizikai G-code, valódi nyomtatás vagy firmware-vezérlés.

Az első iteráció **nem extrudáló, E=0 utazási pályákra** vonatkozik. Nyomtatási kontúr, infill, anyaglerakás, fúvóka–munkadarab kontaktus és topológia módosítása kifejezetten tiltott ebben a feladatban. A teljes munkadarab-geometria ütközésellenőrzése még nincs tanúsítva; a modellhatárokhoz kötött minősítést jelenítsd meg.

## 1. Változatlan gépalap és read-only előellenőrzés

Ellenőrizd a valódi repositoryban: `core/machine/motion_5d.py`, `motion_5d_bound.py`, `motion_bound.py`, `motion_transition.py`, `machine_geometry.py`, `kinematics.py`, a TASK-02.7.6B jelentés és a v1.2 profil. Az útvonalakat kereséssel oldd fel; ne feltételezz nem létező modulokat.

Rögzítsd a teljes SHA-kat és a fizikai modell korlátait. A híd **X-ben átível (420 mm), Y-ban mozog**, `beam_y = head_y + 10 mm`, `GantryBeam(axis='x', head_offset_mm=-10)`, világ **+Z lefelé**. A jelenlegi leegyszerűsített Klipper-cfg nem módosítja a virtuális gépet. A jóváhagyott profil, a kinematika, a geometria, az ütközésellenőrző, a régi referenciák és a Klipper fájljai **védettek**.

Kötelező alap-API: a tényleges megvalósításhoz igazodó `Motion5DSegment` és `evaluate_motion_5d(segment) -> MotionEvaluation`, vagy a dokumentált `m5.engine_for().segment(q0,q1)` + `m5.evaluate_motion_5d(...)`. Folyamatonként újrahasznált motort használj; ne építs motort minden jelölthöz. A motor numerikus F1/F2 feltételeit és a hiányzó 7 gépalkatrészt továbbra is jelöld; `NOT_QUALIFIED` és `NOT_ESTABLISHED` marad.

**1. kapu:** ha a profil vagy az API eltér, dokumentált `BLOCKED`/`INCOMPATIBLE_API`, változtatás nélkül állj meg. Ne alakítsd át a validáló motort az optimalizáló kedvéért.

## 2. Optimálható pálya-adatmodell

Hozz létre például `PathCandidate` típust:

- `start_q`, `goal_q`: változtathatatlan 5D végpontok; pontosan egyezzenek minden jelöltben.
- `waypoints`: legfeljebb **12 belső 5D csomópont** (konfigurálható felső korlát); nullától kezdődhet.
- `rule`: alapértelmezés `JOINT_LINEAR_5D`; `POSE_LINEAR_5D` csak explicit, külön kampányban; a két szabály eredményeit ne hasonlítsd azonosként.
- `path_context`: nem extrudáló `TRAVEL`, E=0, geometriai és interpolációs követelmények.
- `identity`: teljes gép-/geometria-/evaluator-/korlát-/numerikus-feltétel-/objective-hash.
- `candidate_id`: kanonikus tartalomhash, koordináták pontos, nem veszteséges kódolásából.

A pálya a szomszédos waypointokból képzett szegmensek rendezett sorozata. Minden szegmens ugyanazt a validáló API-t hívja. A teljes útban a végpontkapcsolatnak folytonosnak kell lennie; a waypointokat nem lehet úgy módosítani, hogy a kiinduló/célállapot vagy a mozgásszabály megváltozzon.

**Nem szükséges** előre minden köztes gépállapotot eltárolni. A fej–asztal relatív út geometriai hosszát a már rendelkezésre álló kinematikából számítsd, vagy ha ennek helyes definíciója a kezdő fejlesztési körben nem áll rendelkezésre, `METRIC_UNAVAILABLE` jelöléssel maradjon ki a fitnessből; semmiképpen ne nevezd öt tengely puszta euklideszi távolságát fúvókaút-hossznak.

## 3. Kemény elfogadási korlátok

A jelölt csak akkor **FEASIBLE_MODEL** lehet, ha **minden** szegmense `NO_DETECTED_VIOLATION`, és minden szegmensnél a négy igazolás `True`:

`GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED`.

`CLEARANCE_VIOLATION`, `INTERSECTION`, `ACTUATOR_LIMIT`, `AXIS_LIMIT`, `MECHANICAL_LIMIT`, `UNRESOLVED`, `INVALID_SEGMENT` mind **elutasítás**; egyik sem kaphat fitnessben jutalmat. Az átmenetek szegmenshatárain a pályafolytonosságot és a waypointok konzisztenciáját is ellenőrizd.

Nincs időzített mozgásprofil-igazolás: sebesség, gyorsulás, jerk, lépésvesztés, üzem közbeni szinkronizáció külön nyitott feltétel. A gyorsulás- és rántás-proxy ezért csak **geometriai simasági heurisztika**, nem valós dinamikai garancia. **Nincs G-code export, nincs fizikai SAFE.**

Az ismert hiányzó geometriák (vázoszlopok, három Z-kocsi, három teleszkóp; továbbá a jelentés szerinti további hiányosságok) mind bekerülnek a jelölt által örökölt `model_coverage` mezőbe. A modellben elfogadott jelölt soha ne váljon fizikai mozgási engedéllyé.

## 4. Mért célfüggvény és javulási szabály

Az optimalizáló **csak megfelelő jelöltek között** rangsorolhat. Legyenek külön, konfigurált célok:

1. **Pályahossz** a tényleges relatív fúvóka–munkadarab geometria alapján, ha igazolható a helyes leképezés. Ha ez nem elérhető, egyértelműen jelölt *gépkoordinátás proxy* használható, külön célként.
2. **Tengelyek összesített útja**, külön X, Y, Z1, Z2, Z3 értékekkel, dimenzióhelyes normalizációval.
3. **Pályatörések / irányváltozások** és a waypointok száma, mint geometriai simasági és bonyolultsági proxy.
4. **Igazolt hézagtartalék** (`certified_slack_lb_mm`) és aktuátormargó, a modellbeli bizonyíték részeként. A konzervatív alsó korlát szorossága függhet az ellenőrzés finomságától: azonos certifikációs beállításokkal mérj, és ne díjazd pusztán az eltérő numerikus bizonyítási szorosságot.

A prioritás és a célok súlya legyen a `run_config.json` fájlban, rögzítve a futás teljes idejére. Kezdésnek **többcélú Pareto-dominancia + determinisztikus döntetlenkezelés** javasolt. A diverzitás fenntartásához legfeljebb 16 megfelelő pálya tartható meg (`elite_cap=16`), és külön **egy változatlan best-so-far** rekord.

Új elitjelölt csak akkor kerüljön be, ha a többihez képest nem dominált, vagy egy rögzített, kis epsilon-küszöbnél nagyobb javulást ad valamely célban **elfogadhatatlan romlás nélkül** a megfelelő összehasonlítási szabály szerint. A pontos elfogadási képletet dokumentáld; a nem javuló és duplikált jelölteket dobd el.

A legjobb megoldás **soha nem romolhat** generációról generációra. Nem követelmény, hogy *minden* generáció új rekordot hozzon. Ha az adott költségkereten belül nincs javulás, dokumentált `PLATEAU` állapottal álljon meg.

## 5. Generációk és helyi finomítás

Készíts steady-state keresőt (nem többmilliós populációs kampányt):

- Kezdeti megoldás: felhasználó vagy a meglévő szeletelő által átadott, ugyanazzal a motorral **ellenőrzött és megfelelő** `PathCandidate`. A közvetlen `start_q → goal_q` szegmenst külön ki lehet próbálni, de **nem lehet alapértelmezetten megfelelőnek feltételezni**.
- Ha nincs egyetlen megfelelő seed sem, állj meg `NO_FEASIBLE_SEED` állapottal; ne találj ki hamis alapmegoldást.
- Mutáció: waypoint óvatos eltolása; waypoint beszúrása/törlése; szomszédos waypointok összevonása; lokális shortcut; koordinátás kis lépés. Végpontok, interpoláció, E=0 és profil kötött.
- Keresztezés: két megfelelő szülő belső pályarészének összeillesztése változatlan kezdő/célállapottal; **az új összekötő szegmenseket mindig újra ellenőrizni kell**.
- Javítás / local search: sikertelen jelöltből új, kisebb perturbációval próbálkozhat, de a hibás jelölt nem lehet végleges szülő; csak ellenőrzött, megfelelő állapot kerülhet az elitbe.
- Visszautasítás: hard constraint hiba, nem igazolt geometria, numerikus UNRESOLVED, duplikátum, semleges/romló objektívérték.
- Véletlenszám-generátor: rögzített seed, mentett RNG-állapot és determinisztikus generáció/utódindex; párhuzamos eredményeket **stabil sorrendben** dolgozd fel.

## 6. Kis tárhely, gyors cache, adatvédelem a hibák ellen

- A **részletes hibás pályajelöltek és köztes minták** csak RAM-ban élnek. Alapértelmezésben nem mentsd őket. Mérj csak összesített `rejected_by_status`, `rejected_by_reason`, `evaluations`, `cache_hits`, `improvements`, `plateau_generations` számlálókat.
- Az ismételt rossz próbálkozások ellen opcionálisan legfeljebb **1024 elemű, memóriabeli, lejáró hash-cache** használható; ez nem tanuló adatbázis, és új profilnál érvénytelen.
- A szegmens-evaluációk gyorsítótára maximum **4096 elem**, LRU-val vagy mért alternatívával. Kulcsába tedd bele a teljes szegmenstartalmat, irányt, szabályt, clearance-t, gép-/modell-/motor-/beállítás-hasht és a releváns numerikus feltételeket. Ne használj régi eredményt változott geometrián.
- Csak a maximum 16 megfelelő elitpálya, a best-so-far, a kompakt ellenőrzési tanúsítványok, a run_config, az RNG/checkpoint és az összesített metrikák legyenek tartósak. Kis futásnál JSON elegendő; FXCB csak érdemi mérhető előny esetén; ne tárolj teljes SQLite+FXCB duplikátumot.
- Az eredményfájlok írása tranzakciós/atomikus legyen (temp + fsync + rename és konzisztenciaellenőrzés); ne jelölj félkész checkpointot késznek.
- **Ne töröld** a TASK-02.7.5/6A/6A.1/6B korábbi hibaregresszióit, bizonyítékait, géphatárait vagy ellenőrzési archívumait. A hibás **új pályajelöltek** eldobása nem egyenlő a korábbi gépvalidáció törlésével.

## 7. Erőforráskeret és megállás

A TASK-02.7.6B költségreferenciája: kb. 12,43 ellenőrzött szegmens/s három folyamattal a 10 000-es vegyes benchmarkon. Ez nem azonos az egész több-szegmenses pályák/s értékével. Ezért:

- Kezdő próba: maximum 20 jelöltkiértékelés.
- Következő kapu: maximum 100 jelöltkiértékelés.
- Végső fejlesztési próba: maximum 500 jelöltkiértékelés vagy 30 perc falióra, amelyik előbb bekövetkezik.
- `elite_cap=16`, `max_waypoints=12`, `segment_eval_budget` és `max_wall_seconds` külön kötelező korlátok.
- Ha nincs javulás az előre konfigurált `patience` értékig, `PLATEAU`-val állj meg.
- A folyamat `SIGINT`/`SIGTERM` után checkpointból folytatható; idegen profil, új objective/engine hash vagy megváltozott szabály mellett ne folytasson inkompatibilis run-t.
- Nincs felügyelet nélküli végtelen futás; nem indul automatikusan új kampány.

## 8. Tesztek és három megállási kapu

**I. kapu – API/feasibility (csak ezután optimalizálj):**

- A 02.7.6B `evaluate_motion_5d()` eredményének változatlan átvétele, minden négy certifikáció ellenőrzése.
- A rögzített fejű kritikus regressziós hivatkozások megmaradnak: JOINT 10 clearance, POSE 13 clearance / 13 actuator, 331 requalified, 146 tie; szükség szerint célzottan, ne futtasd újra a hétmilliós térképet.
- A 02.7.6B `hidden_interior_clearance` két szabályos végpont közötti hibája **mindig elutasított**.
- Az `UNRESOLVED`, hiányzó geometria és hibás identitás nem juthat elitbe; a `NOT_QUALIFIED` változatlan.
- Rögzített start/goal és E=0; duplikátum- és határérvényesség-tesztek.

**II. kapu – evolúciós működés (20 és 100 jelölt):**

- Legalább két valóban validált, szintetikus, nem extrudáló tesztfeladat. Az induló seedeket a 5D motorral ellenőrizd; ne feltételezd alkalmasságukat.
- Mutáció, keresztezés, shortcut, szelekció; minden megváltozott szegmenst ellenőrizni kell.
- Best-so-far monotonicitás és Pareto-elit korlát: `elite_count <= 16`.
- Ugyanazzal a seeddel soros és párhuzamos futás: azonos rendezett végső elit/legjobb eredmény; döntetlen esetben kanonikus ID alapján dönts.
- Hibás pályából nem válhat szülő; a részletes elutasított jelöltek nem kerülnek tartós fájlba.

**III. kapu – megbízhatóság és teljesítmény (legfeljebb 500 jelölt):**

- A legjobb végleges pályát *friss, cache nélküli* 02.7.6B motorral, azonos profillal és interpolációval teljesen újraértékeled; minden szegmens ellenőrzése kötelező.
- Benchmark: valódi pályák/s, szegmensellenőrzések száma, cache hit, CPU, RSS, végleges tárolt bájtok, javulás generációnként, elutasítási okok, best-so-far idősor.
- Mutasd ki a baseline-hoz képesti változást **minden külön objektívre**. Ha nincs javulás, a helyes eredmény `PLATEAU`, nem hamis PASS a minőségjavulásra.
- SIGINT / folytatás; eltérő gép- vagy objective-hash elutasítása; atomikus mentés; cache-érvénytelenítés és determinisztikus futás.
- Teljes meglévő projektregresszió változatlan kódbázison, pontos tesztszámokkal és exit code-okkal.

## 9. Javasolt modulok és kimenetek

Új modulok a tényleges projektstruktúrához igazítva, például:

- `versions/v2.0.11/source/core/learning/evolve_path.py` — PathCandidate, célfüggvény, Pareto-elit, bounded cache.
- `versions/v2.0.11/source/core/learning/evolve_operators.py` — mutáció, keresztezés, shortcut, determinisztikus jelöltgenerálás.
- `versions/v2.0.11/source/core/learning/test_evolve_path.py` — egységtesztek.
- `scripts/evolve_02a.py` — fejlesztési kampány és checkpoint, csak headless.

Kimeneti mappa: `headless_results/evolve_02a/<machine_fingerprint>/<run_id>/`

Kötelező fájlok: `BASELINE.json`, `run_config.json`, `elite_paths.json`, `best_path.json`, `progress_summary.json`, `metrics.json`, `checkpoint.json`, `verification.json`, `EVOLVE-02A_REPORT.md`. Csak szükséges kompakt értékeket tárolj; részletes szegmenslog opcionális, alapból tiltott.

## 10. Elfogadási feltételek és biztonsági kapuk

**PASS (fejlesztési funkció):** megvan a kisméretű elit, determinisztikus újjelölt-generálás, kötelező teljes szegmensellenőrzés, megfelelő/módosított jelöltek visszaellenőrzése, reprodukálható ellenőrző API, checkpoint/folytatás, kemény adatmennyiség- és futásidőkorlátok, sikeres tesztek és nem romló best-so-far. A **javulás** külön mért `IMPROVED` vagy `PLATEAU`, nem előre feltételezett.

**BLOCKED:** nincs validálható seed; az 5D validáló visszajelzése vagy identitása ellentmondásos; tiltott modellmódosítás kellene; hibás/UNRESOLVED jelölt elitbe kerülne; a regresszió romlik; a pályaértékelési célfüggvény nem definiálható az adott teszthez. Dokumentáld az okot, és ne gyárts hamis optimális eredményt.

**TILOS:** v1.2 gépgeometria, kinematika, 02.7.6B validáló, Klipper-config, történeti kritikus referenciák módosítása; G-code vagy fizikai mozgás; nem extrudáló tesztből valós nyomtatási alkalmasság állítása; teljes 5D pontháló; korlátlan evolúció; forrás-önmódosítás; Git-commit külön jóváhagyás nélkül.

**Kötelező végállapot:** írd meg az `EVOLVE-02A_REPORT.md` fájlt az I–III. kapu PASS/FAIL/BLOCKED eredményeivel, a fizikai `NOT_QUALIFIED` és vezérlő `NOT_ESTABLISHED` címkékkel, a baseline–best értékekkel, a teljesítménnyel és a folytatásra kész API-val. Ekkor **állj meg**, ne indítsd automatikusan az EVOLVE-02B-t vagy a PATH-POST-01-et.

END EVOLVE-02A
