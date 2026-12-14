# EXMATH-00 · Öttengelyes extrúziós állapotaudit

**Dátum** 2026. november 30.  
**Mód** `READ_ONLY`  
**Vizsgált forrás** FiveAxis Slicer `2.0.12`, `evolve-03`, HEAD `a964bdf53374491d0c3baadadefc3285d404700e` és az audit kezdetekor ezen felüli munkafa.

## Eredmény

A motor geometriai, extrúziós és kinematikai részegységei szoftveresen használhatók a saját vizsgált tartományukban. Az összekapcsolt nem síkbeli útvonal egyenes, rögzített asztalpózú szálanként tud modellszintű pozitív adagolást elfogadni. A változó orientációjú, egyidejű XYZ1Z2Z3 mozgással lerakott szálhoz hiányzik a folytonos lerakási törvény, az épülő munkadarabra vonatkozó teljes ütközési bizonyíték és az időparaméterezés. A profilok fizikai állapota `NOT_QUALIFIED`, a vezérlőn való végrehajthatóság `NOT_ESTABLISHED`. A friss szimulációs tesztek ezeket a határokat is gyakorolták. [M20 felső szintű állapot](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L592), [profilminősítés](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L420)

| Értékelés | Állapot | Megfigyelt határ |
|---|---|---|
| Audit teljessége | A kért hét jelentés, az A–F funkcióleltár, a változók és az EXMATH-01–24 függőségei elkészültek. | A minősítés a megfigyelt forrásutak, a megjelölt fixture-ek és a célzott futások hatályára szól. A nyitott ellenőrzések `UNVERIFIED` jelölést kaptak. |
| Extrúziós felkészültség | `PARTIAL` a teljes szimultán modellre, fizikai alkalmazásra `NOT_QUALIFIED`. | Síkbeli és korlátozott nem síkbeli lerakás, hasznos FK/IK és ütközési részeredmények. A folytonos pozitív adagolási lánc és a fizikai megtámasztás igazolása nyitott. |

## 1. Forrás, futtatási utak és profil

A HEAD-en felül 12 követett fájl volt módosítva, az indexben nem volt előkészített változtatás, és 245 nem követett fájl volt az audit előtt (könyvtár-összevonás nélkül). A vizsgálat a helyi `collision.py`, `path_point_evaluator.py` és a négy új könyvtári modul (`global_route`, `nonplanar_layers`, `nonplanar_deposition`, `nonplanar_motion`) munkafáját is tartalmazza. Hat célzott tesztfájl is a felhasználó munkafájában volt a HEAD-en kívül. Az aktív forrásból 85 nem teszt Python-modul statikus importjait, valamint 53 `scripts/` alatti segédszkript importjait indexeltük. A teljes állapot és a fájlhash-ek a függőségi jelentésben vannak. [Import- és függőségi jelentés](EXMATH-00_DEPENDENCIES.json)

| Futtatási út | Adat és eredmény |
|---|---|
| Gyökér `main.py` | A `VERSION` alapján a v2.0.12 csomagból importálja a `MainWindow`-t. Betöltött STL és GUI-skála a modell bemenete. Az S0/S1/S2 referenciaszeletek a `ReferencePlanePreview` ágon keletkeznek, a gyökérindítás runtime JSONL-t ad. [Indítás](../../main.py#L6), [modellforrás](../../versions/v2.0.12/source/core/ui/main_window.py#L625) |
| `versions/v2.0.12/source/main.py` | Ugyanaz a `MainWindow` a release könyvtárból. A konstruktor ebben az indításban futásnapló-objektum nélkül kap hívást. [Release-indítás](../../versions/v2.0.12/source/main.py#L9) |
| `fiveaxis_headless.py` | Kalibrációs pontnapló visszajátszása, Halton-féle független pózok, vagy kalibrációs kocka. Opcionális STL-ellenőrzése a fúvókacsúcs és az STL magasságvetületének közelítése. A GUI Headless panelje a kiválasztott profilt átadja a külön folyamatnak. [Forrásválasztás](../../fiveaxis_headless.py#L114), [módok](../../fiveaxis_headless.py#L884), [panel](../../versions/v2.0.12/source/core/ui/headless_panel.py#L162) |
| GUI-kalibráció és gömbszkript | Gyors kockatesztnél SQLite és részletes pontnapló. A gömbszkript a `modellsphere.stl` háromszögeit terület szerint mintázza, normált számít és ugyanazt a profil-backendet használja. [Munkaszál](../../versions/v2.0.12/source/core/ui/model_jobs.py#L42), [gömb](../../sphere_fast_calibration.py#L35) |
| Opt-in PATH-BRIDGE, EVOLVE-03, M17–M20 | A v2.0.12 könyvtári kísérleteit külön szkriptek hívják. Az M17 sorrendet és varratot optimalizál. Az M18 → M19 → M20 azonos meshhez kötött referenciaréteget, lerakási rekordot és mozgásbizonyítékot képez. [M17](../../scripts/task_math_17.py#L167), [M20](../../scripts/task_math_20.py#L334), [EVOLVE-03](../../scripts/evolve_03.py#L496) |
| EVOLVE-02A/B és PATH-BRIDGE archív ág | A két EVOLVE runner explicit v2.0.11-ről tölt. A v2.0.12 PATH-BRIDGE futtató korábbi EVOLVE-02B bizonyítékokat fogyaszt és ellenőrző ágában külön folyamatban hívja a régi runnert. Az alap GUI/headless importpróbák v2.0.12 modulokat oldottak fel. [02A](../../scripts/evolve_02a.py#L41), [02B](../../scripts/evolve_02b.py#L42), [archív kapu](../../scripts/path_bridge_01b.py#L248), [külön folyamat](../../scripts/path_bridge_01b.py#L815) |

A `FIVEAXIS_MACHINE_PROFILE` változó nem volt beállítva az ellenőrzés környezetében. A feloldás explicit választás → környezeti változó → `legacy`. A README „aktív” `config-v1.2` megnevezése a dokumentált, külön kiválasztható profilt jelöli. Ezt az újabb folytonos ellenőrző és az opt-in útvonaltervezők külön kérik. Hibás profilnál a GUI csak megjelenítésre tölt be `legacy`-t és lezárja a mozgást, a headless hibával leáll. A futó külső GUI-munkamenet aktuális választása `UNVERIFIED`. A Klipper-konfigurációs út a betöltött fájlt a GUI-ban kiválasztott gépprofillal veti össze. A `--project` másik backendfát jelölhet ki. [README](../../README.md#L7), [profilfeloldás](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L333), [Motion5D factory](../../versions/v2.0.12/source/core/machine/motion_5d.py#L1222), [Klipper-összevetés](../../versions/v2.0.12/source/core/ui/main_window.py#L482)

| Profil | XY munkatér | Asztal | Z1/Z2/Z3 és home | Dőlés és referencia |
|---|---|---|---|---|
| `legacy` | 0–400 mm tengelyenként | 400 × 400 mm | −50…300 mm, home 0/0/0 mm | Névleges 45° korlát kikényszerítés nélkül. Asztalfelület–gömbcsukló eltolás 0 mm. |
| `config-v1.2` | 0–420 mm tengelyenként | 400 × 400 mm | 7…300 mm, home 20/20/20 mm | Kikényszerített 30°. Asztaltető 20 mm-rel a gömbcsuklók fölött, a normál mentén. A konfiguráció világ-Z-je lefelé pozitív. |

A profilpróba a `legacy` `15270318703e483673b9` és a `config-v1.2` `c69fab729cff2435e904` gépujjlenyomatát olvasta ki. A config-v1.2 a Motion5D geometriai alapkapuján átment. A legacy profilon a kapu gépalkatrész-nyilvántartás hiányát jelzi. Mindkét profil ellenőrzött kódja 13 fizikailag igazolatlan alkatrészt jelent. [Gépprofilok és futási próba](EXMATH-00_DEPENDENCIES.json)

A külön interpreteres importpróbák az alap GUI-importnál `numpy`, `PySide6`, `pyqtgraph` és `OpenGL` betöltését látták. A késleltetett STL- és előnézeti ágak `trimesh` és Matplotlib könyvtárakat használnak. A headless backend felépítése Qt nélkül sikerült. A gyökér kompatibilitási csomag a saját régi moduljai elé helyezi az aktív v2.0.12 modulútvonalat. [Deklarált függőségek](../../requirements.txt), [importpróbák és telepített verziók](EXMATH-00_DEPENDENCIES.json), [root shim](../../core/__init__.py#L13)

## 2. Matematikai képességek

A hat vizsgálati terület és a hozzájuk kapcsolódó optimalizálás 51 tételes rekordját a feladatstátusz-jelentés tartalmazza. [Matematikai bizonyítékok](EXMATH-00_TASK_STATUS.json) A rekordok a képletet vagy algoritmust, bemenetet, kimenetet, koordinátákat, egységeket, toleranciát, érvényességet, függőséget, hivatkozást és célzott tesztbizonyítékot adják meg. A hiányzó képességeknél ezek alkalmazhatósága is látható.

| Terület | Meglévő és vizsgált | Módosítandó vagy hiányzó |
|---|---|---|
| **A · Geometria** | STL-validálás és háromszögháló, determinisztikus rétegindex, modell- és kontextusazonosság, metszeti cache. Háromszögnormál, referenciasík normálja és darabonként állandó magasságmező-normál. | A mesh teljes felületi görbület- és falvastagságmezője, mediális tengelye/vázgráfja, SDF-je és geodetikus távolsága hiányzik. Az M18 térbeli eredményeinek általánosítása szükséges a rögzített irányú profilfoltokon túli alakokra. [Modellazonosság](../../versions/v2.0.12/source/core/mesh_identity.py#L73), [M18](../../versions/v2.0.12/source/core/slicing/nonplanar_layers.py#L208) |
| **B · Extrúzió** | Síkbeli rétegsávok tényleges vastagsága, rövid felső sáv, két M06 keresztmetszet. Téglalapnál `A=wh`, lekerekítettnél `A=(w-h)h+π h^2/4`, `0 < h ≤ w` (a kód korlátos Z-kerekítési engedménnyel), `V=AL`, `E=V/(π d_f^2/4)`. Az M12 változó keresztmetszetet külön integrál. M19-ben a modellbeli 3D szálhossz és a folt normálvastagsága határozza meg az állandó szakasz térfogatát. | Közös keresztmetszeti és TCP-középvonal-szerződés, valamint folyamatos gépre leképezett relatív hossz / `E(t)`. A lekerekített anyagmennyiség és a burkoló egybevágása, térfogatáram-határ, nyomásdinamika és fizikai anyagmodell hiányzik. [M06](../../versions/v2.0.12/source/core/slicing/extrusion_math.py#L72), [M12](../../versions/v2.0.12/source/core/slicing/adaptive_integration.py), [M19](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L477) |
| **C · Pályamatematika** | Síkbeli kontúrok és lyukak, eltolt perem, raszteres infill, determinisztikus varrat. Térgörbe-származék, ívhossz és adaptív felosztás külön kernelben. Lokális M19 irány–normál–keresztirány keret, M15 egységnormál-interpoláció. | A kontrollpontos térgörbét, tört- vagy folytonos orientációt és a változó keresztmetszetet egy elsődleges szálpályához kell kötni. A folthatár orientációváltása blokkolt. A térbeli száliránymező és elágazó szálgráf hiányzik. [Síkbeli szeletelő](../../versions/v2.0.12/source/core/slicer.py#L727), [adaptív osztás](../../versions/v2.0.12/source/core/slicing/path_subdivision.py), [M15](../../versions/v2.0.12/source/core/machine/orientation_interpolation.py) |
| **D · Kinematika** | CoreXY síkbeli fejmodell, három Z-aktuátoros asztal, radiális csúszómechanika, dőlés és azimut, ortonormált asztalbázis, kétirányú ponttranszformáció, FK és IK. Az M14 Jacobi-mátrix összevethető véges differenciával. A Motion5D geometriai út `u ∈ [0,1]` paraméterben vizsgálható. | Motoridőtörvény, tengelysebesség/gyorsulás/jerk, szinkron és dinamikus határok. Lerakás közben az M20 rögzített Z1/Z2/Z3-at követel. Az `E>0` szimultán esethez külön pályatörvény és igazolás szükséges. [Kinematika](../../versions/v2.0.12/source/core/machine/kinematics.py#L383), [transzformáció](../../versions/v2.0.12/source/core/machine/build_plate_transform.py#L58), [M20 szál](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L491) |
| **E · Ütközés** | Póz-szintű fej–asztal, fej–váz/asztal–váz, közelítő STL- és dinamikusanyag-vizsgálat. Motion5D folytonos intervallumbizonyíték a regisztrált géppárokhoz. Modell–fej/híd korlátozott munkadarab-bizonyítása, időrendben feltöltött anyagindex, lokális fúvóka-kontaktus-szabályok, pontos kérésfüggő cache. | A forgó, növekvő munkadarab teljes swept vizsgálata, modell–váz/kocsi/teleszkóp interakciók és kontaktus tanúsítása hiányos. A GUI az aktuális pózt ellenőrzi és a jövőbeli STL-ről diagnosztikát ad. Az opt-in PathPointEvaluator átmeneti vizsgálatának bizonyító ereje a mintapontokra terjed. A külső váz és hiányos geometria miatt a teljes fizikai mechanika igazolatlan. [GUI-póz](../../versions/v2.0.12/source/core/ui/main_window.py#L1104), [interpolált minták](../../versions/v2.0.12/source/core/machine/path_point_evaluator.py#L833), [géppárok](../../versions/v2.0.12/source/core/machine/motion_5d.py#L122), [munkadarab](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L249) |
| **F · Lerakási technológia** | Síkbeli támaszlábnyom és átfedésmérés, M19 geometriai támasz a korábban elfogadott anyagon/asztalon, rés és túlnyúlás elutasítása, szál–szál kontaktus közelítő geometriája. | A geometriai alátámasztást modellkoordinátájú gravitációval, áthidalási és túlnyúlási méréssel, lehűléssel és tapadással kell összevezetni. Anyagdeformáció, mechanikai szálirány és feszültségmező hiányzik. A GUI 30%-os mező névleges diagnosztika. [M19 támasz](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py#L629), [vizuális extrúziós paraméterek](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py#L83) |

A vizsgálat milliméterben olvassa a slicer modellezett adatát. Az STL egységét a bemeneti szerződés és skálázás adja. A modellkoordináták, az asztal lokális kerete, a fúvókareferenciájú belső tér és a lefelé pozitív konfigurációs világkeret külön jelentésűek. A lineáris motor-interpoláció köztes állapotában a modellpont és a fúvóka relatív igénybevétele a kinematikai leképezéstől függ. Az E=0 utazási költség már tartalmaz asztalkeretben mért relatív hosszt. A változó orientációjú pozitív E számítása nem igazolt. [Konfigurációs tengelyek](../../versions/v2.0.12/MECHANICAL_VALIDATION.md), [relatív úthossz tesztje](../../versions/v2.0.12/source/core/learning/test_evolve_path.py#L371)

## 3. Paraméterek, ellentmondások és méretváltoztatások

A leltár **273 paraméterrekordot** tartalmaz, aktiválási úttal és forrássorral. A szám a külön forrásokon vagy külön hatállyal szereplő definíciókat, illetve a hiányzó kötelező értékek rekordjait is tartalmazza. A kapcsolódó táblázat 25 eltérést, duplikációt és hipotetikus méretváltozást dokumentál.

| Paraméterállapot | Rekord |
|---|---:|
| `VALIDATED` | 2 |
| `IMPLEMENTED` | 84 |
| `PARTIAL` | 38 |
| `MODIFY` | 0 |
| `MISSING` | 24 |
| `CONFLICT` | 27 |
| `LEGACY` | 5 |
| `UNVERIFIED` | 9 |
| `UNUSED` | 22 |
| `DUPLICATE` | 62 |

A paraméterérték útfüggő. A kód szerinti alapértéket, a kiválasztott profil szerinti értéket, a dokumentált forrás jóváhagyását és a szimulációs validációt külön mezők rögzítik. A fizikai pontosság méréssel igazolható. [Paraméterleltár](EXMATH-00_PARAMETERS.csv), [ütköző vagy duplikált definíciók](EXMATH-00_CONFLICTS.csv)

| Kritikus eltérés | Következmény |
|---|---|
| Profilválasztás és geometriai kapu | A GUI/headless startup `legacy`, az opt-in Motion5D lánc rögzített `config-v1.2` SHA/ujjlenyomatot, hídgeometriát és tartományt követel. A 400 mm-es asztalél és a 400/420 mm-es XY munkatér azonos számot is kaphat eltérő fogalomként. [Kapufeltételek](../../versions/v2.0.12/source/core/machine/motion_5d.py#L272) |
| Párhuzamos extrúziós szerződések | A M06 `RECTANGULAR_V1` és az opcionális `ROUNDED_RECTANGULAR_V1` mellett a PATH-BRIDGE téglalapmodellje saját képlettel és a `RECTANGULAR_BEAD_V1` névvel fut. Az M19 lekerekített módot elfogadja a mennyiségmodellben, az M20 csak a téglalap-prizma egyezését engedi. [PATH-BRIDGE képlet](../../versions/v2.0.12/source/core/slicing/deposition_process.py#L236), [M20 keresztmetszeti kapu](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L172) |
| Technológiai GUI mezők és tényleges lerakás | Vizuális réteglépés, megjelenített rétegmagasság és vágó/raster tényleges vastagság más fogyasztóhoz tartozik. A 30% túlnyúlásból számolt kijelzés nem érvényesítési feltétel a lerakón. [Réteg és diagnosztika](../../versions/v2.0.12/source/core/ui/reference_plane_preview.py#L851) |
| Ütközési és kontaktus-szerződések | A `VALID`/mintavétel, a modellezett `NO_DETECTED_VIOLATION`, az M19 kontaktusengedélye és a fizikai minősítettség eltérő bizonyítéki szint. Az M20 a pozitív hibarés hiányában `TIP_CLEARANCE_UNPROVEN`-t ad. [Folytonos gépellenőrzés](../../versions/v2.0.12/source/core/machine/motion_5d.py#L40), [fúvókarés](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L511) |
| EVOLVE-03 kampánykapu | A friss GATE-0 forrásfeltételei a vizsgált állapotban nem teljesülnek. Az eredeti instrukció hiányzik, a HEAD eltér a PATH-BRIDGE tag és `main` közös commitjától, a `collision.py` SHA-256 eltér a mentett PATH-BRIDGE értéktől. A PATH-BRIDGE-01B friss GATE-0-ját is blokkolja a saját HEAD, tiszta munkafa és azonosságvizsgálata. Az operátor-, elit- és lerakási tesztek a könyvtári részt igazolják. [Kapuforrás](../../scripts/evolve_03.py#L193), [hash-összevetés](EXMATH-00_DEPENDENCIES.json) |
| Mozgásdinamika | A Klipper-sablon 300-as sebesség- és 3000-es gyorsulásmezőt tartalmaz. A sablon nem a live pályatervező bemenete. A GUI beolvasott értékei diagnosztikai összevetésre mennek, az M20 továbbra is `TIME_LAW_UNRESOLVED`. [Sablon](../../versions/v2.0.12/source/core/machine/klipper.py#L5), [M20 időtörvény](../../versions/v2.0.12/source/core/slicing/nonplanar_motion.py#L51) |

**Hipotetikus kisebb asztal.** A `legacy` közös `_WORKSPACE_SIZE_MM` változójának módosítása az asztal mellett az XY munkatartományt és a hozzá kötött középpontot is érintené. A `config-v1.2` külön kezeli az XY tartományt és az asztalméretet, a geometriai regiszter saját alkatrészméreteit és a lerakó támaszlábnyomát viszont a lemezhez kell újra összhangba hozni. Az érintett függőségek a modell elhelyezése, kalibrációs minták, fúvókarés, asztal–fej/híd/váz távolság, száltámasz, cache és profilujjlenyomat. A már mentett útvonalak profilazonossága és a Motion5D jóváhagyott alapkapuja újraellenőrzést igényelne. [Legacy geometria](../../versions/v2.0.12/source/core/machine/kinematics.py#L18), [config gépépítés](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L171), [méretfüggőségek](EXMATH-00_CONFLICTS.csv)

**Hipotetikus 400 mm-es Z maximum.** Az érték a három gömbcsuklóhoz tartozó aktuátortartomány felső határa a lefelé pozitív világkeretben. Az egyszerű JSON-módosítást a jelenlegi profilbetöltő elutasítaná a szimulátor működési tartományán túl. A headless felülírás csak szűkíthet. A változtatás érintené a motorhatárt és az IK/FK megvalósíthatóságát, a hídhoz/vázhoz viszonyított minimumréseket, a radiális rudazat érvényességi tartományát, a mintakeresőket, az optimalizáló dobozokat, a Motion5D alapkapuját és a profilhoz kötött eredményeket. A plusz 100 mm aktuátorút használható nyomtatási Z-tartományra gyakorolt hatása számítást és mérést igényel. [Profilkapu](../../versions/v2.0.12/source/core/machine/machine_profiles.py#L171), [headless felülírás](../../fiveaxis_headless.py#L259), [méretfüggőségek](EXMATH-00_CONFLICTS.csv)

## 4. Generáció és tanulás

A generációs leltár **96 változórekordot** tartalmaz. A v2.0.12 EVOLVE-03 kísérleti populáció implementációjában a kontúronkénti egész **varratindex** változik. A vektor variánsai helyi léptetéssel, újraválasztással és szülői kombinációval jönnek létre. A kontúrok geometriája, lerakási sorrendje, folyamatparaméterei és E-értékei kötöttek. A varratváltozásból új E=0 összekötések épülnek és mennek át gép-, munkadarab- és topológia-kapukon. Az elsődleges F az utazási hossz, az elit beléptetés a modellezett minimumrésre is figyel. Az M17 külön, korlátos, determinisztikus keresés sorrendre és varratokra. A v2.0.12 E=0 waypoint-optimalizáló API-ja megvan, a v2.0.11-re rögzített EVOLVE-02A/B kampányok használják tényleges populációként. A headless `--generate` Halton-pózokat mintáz. [EVOLVE-03 reprezentáció](../../versions/v2.0.12/source/core/learning/evolve_deposition.py#L80), [operátorok](../../versions/v2.0.12/source/core/learning/evolve_deposition.py#L469), [változók és hiperparaméterek](EXMATH-00_GENERATION_VARIABLES.csv)

| Út | Igazolható szint | Bizonyíték és határ |
|---|---|---|
| GUI és közönséges headless | **L0** | Szimuláció és diagnosztika. A GUI kockaútja mintákat, hibákat és profilt tárol. A napló és DB tartósan használható bemenet lehet az előkészítőnek. [Mintatárolás](../../versions/v2.0.12/source/core/ui/model_jobs.py#L42) |
| v2.0.12 EVOLVE-03 könyvtár és történeti kampány | **L1** | Varratgeneráció, elit-válogatás és elutasítási összesítő. Mentett elit újraellenőrizhető. Ezen az úton a korábbi elitből induló új generációhoz nincs igazolt visszatöltés. [Futtató](../../versions/v2.0.12/source/core/learning/evolve_deposition.py#L519) |
| E=0 travel `Optimizer` könyvtári API | **L2 azonos feladaton** | Bounded checkpoint teszt igazolja a visszatöltést és az eltérő identitás kizárását. Az archív 02A/B kampány külön belépési pont. A célzott teszt a betöltésig és az állapotellenőrzésig fut. A v2.0.12 GUI/headless utak a checkpointot nem fogyasztják. [Checkpoint](../../versions/v2.0.12/source/core/learning/evolve_path.py#L1085), [T07](EXMATH-00_DEPENDENCIES.json) |
| L3/L4 | **Hiányzik az igazolt képesség** | A mutációs eredmény belép a szelekcióba, az operátorok valószínűsége és az objektívsúlyok rögzítettek. A protokoll elkülöníti a gépprofil-kontextust és a tanító/értékelő mintákat. Adaptív súlyfrissítés és független, eredményjavulást kimutató modellközi átvitel nincs igazolva. [Tanulási leltár](EXMATH-00_LEARNING_STATUS.json) |

## 5. EXMATH-01–24 függőségi sorrend

| Ütem | EXMATH tétel | Bemenet és eredmény |
|---:|---|---|
| 1 | 01, 02, 14, 20, 24 | Térgörbe és keretek szerződése, modellváz-alap, verziózott tanulási adatmodell, mechanikai mező és egységei. |
| 2 | 04, 06, 08, 15 | Hiba-korlátos mintavétel, lokális szálkeret, IK-ág és tartomány, térbeli iránymező alapja. A 24 eredménye adhat mechanikai célt a 15-höz. |
| 3 | 07 | Folytonos, köztes pontokra is értelmezett orientáció és szabályozott átmenet. |
| 4 | 03, 05 | Modellhez viszonyított E és egyező geometriai szálburkoló. |
| 5 | 09, 10 | Időzített tengelypálya és időrendben épülő anyagmodell. |
| 6 | 11, 12 | Folytonos ütközési/kontaktusvizsgálat és gravitációs támasz. |
| 7 | 13 | Fizikailag értelmezett szálfüggőségi gráf. |
| 8 | 16 | Térfogati lefedettség, rés- és többletanyag-mérés. |
| 9 | 17 | A validáló kapukkal összeegyeztetett minőségi célok. |
| 10 | 18 | Kódolható, fizikailag értelmes egyedreprezentáció. |
| 11 | 19 | Korlátokat megőrző mutáció és keresztezés. |
| 12 | 21 | Mérhető, visszacsatolt adaptív keresés. |
| 13 | 22 | Független modellközi validáció. |
| 14 | 23 | Új vagy módosított gépprofilok optimalizálása és önálló visszaminősítése. |

A részletes mátrix feladatonként rögzíti a meglévő, módosítandó, hiányzó és igazolatlan komponenseket. A feladatok e jelentésben szereplő sorrendje tervezési javaslat. [Tételes megfeleltetés](EXMATH-00_TASK_STATUS.json)

## 6. Friss tesztbizonyíték

A meglévő `.venv-dev` interpreter CPython 3.9.6-on, Intel macOS 12.7.6-on futott. A célzott parancsok `-B` kapcsolóval, a meglévő tesztosztályokra és függőségekre korlátozva futottak. **23 érvényes parancs, 273 sikeres teszt, 0 megbukott, 0 kihagyott**. A T04 első próbájában egy nem létező tesztosztálynév miatt az unittest kiválasztása hibázott. A javított névvel mind a nyolc profil/transzformáció node sikeres. A T05 nem véges adatos negatív tesztjei két NumPy mátrixszorzási figyelmeztetést adtak, majd a várt elutasítás megtörtént. A parancsok, node-ok, státuszok és futási idők visszakereshetők. [Tesztfutások és kiválasztási hiba](EXMATH-00_DEPENDENCIES.json)

| Azonosító | Célzott vizsgálat | Sikeres |
|---|---|---:|
| T01 | STL, modell- és cache-azonosság, háromszögindex | 47 |
| T02 | Síkbeli rétegek, varrat, perem/offset, infill és támaszmetrika | 68 |
| T03 | Keresztmetszet, V/E, változó keresztmetszeti integrálás és adaptív térgörbe-osztás | 38 |
| T04 | Profilválasztás és határok, transzformáció, FK/IK Jacobi-mátrix, normálinterpoláció | 26 |
| T05 | Ütközés, rejtett köztes sértés, anyagindex, cache-azonosság és érvénytelen bemenet | 44 |
| T06 | Nem síkbeli magasságmező, lokális lerakás és szimultán utazás/korlátos szálkövetés | 35 |
| T07 | M17 kernel, genetikai operátorok, elit, kis futás checkpoint-visszatöltéssel és DB-profilazonosság | 15 |

## 7. Nem igazolt területek

- A teljes munkatér, az összes testpár és a valódi gép teherbírása, gyorsulása, jerkje, követési hibája és fizikai távolságai. A `NOT_QUALIFIED` eredményhez a geometria és a mechanikai mérések hiánya tartozik.
- M19–M20 általános görbült, változó orientációjú, egyidejű `E>0` rendszer és felületi alakok tetszőleges topológiával. A célzott teszt kifejezetten reprodukálja, hogy a forgó asztal plusz már lerakott anyag eset nem kap folyamatos munkadarab-igazolást.
- A futó GUI állapota, hardveres OpenGL-ablak, az éles SQLite WAL-lal együtt látható állapota, a valós vezérlőkonfiguráció, valamint az archív és teljes generációs kampányok újrafuttatása. Ezen állításokhoz forrás- vagy korábbi artifact-bizonyíték áll rendelkezésre a dokumentált határokon belül.
- A teljes modellközi átviteli eredmény, adaptív tanulási rendszer és fizikai lerakási minőség. Az azonos bemenetű checkpoint, az objektívfejlődés és a minták újraolvashatósága csak a saját szoftveres szerződésükhöz ad bizonyítékot.

