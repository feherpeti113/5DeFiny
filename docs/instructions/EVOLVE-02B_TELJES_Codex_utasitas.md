# EVOLVE-02B – Rétegkontúrokhoz kötött adaptív 5D utazópálya-optimalizálás

**Projekt:** FiveAxis Slicer v2.0.11  
**Gépprofil:** `config-v1.2`; gépazonosító `c69fab729cff2435e904`  
**Profil SHA-256:** `2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668`  
**Kiindulás:** TASK-02.7.6B (5D folyamatos ellenőrzés), EVOLVE-02A (elit-alapú, E=0 optimalizálás), TASK-02.7.6B.VIS-03 (STL-metszetek és S0/S1/S2 rétegsorozatok).  
**Szabály:** ez a dokumentum önálló, teljes feladatleírás. Ne induljon el EVOLVE-02C vagy PATH-POST-01 automatikusan.

## 0. Cél és szigorú hatókör

Az EVOLVE-02A három szintetikus kezdő-/végpontfeladaton igazolta a nem extrudáló mozgások genetikus javíthatóságát. Az EVOLVE-02B célja **valódi STL-metszetkontúrokhoz tartozó E=0 utazópályák** optimalizálása, új teljes 5D pontháló és óriási naplóállomány nélkül.

A réteg és a kontúr geometriai alakja legyen **védett bemenet**: az optimalizáló ebben a generálásban nem módosíthatja a nyomtatandó kontúrt és nem generálhat extrudálási utasítást. A kész rendszer rétegsorrendhez és kontúrkapcsolatokhoz rendelt, ellenőrzött belső pályatervet (PathIR/TravelPlan) állítson elő, de nem G-code-ot.

**Nem cél:** nyomtatási sebesség/gyorsulás dinamikai validálása, extruder E kiszámítása, anyaglerakási stratégia, fizikai vezérlés, teljes alkatrészütközés tanúsítása, kész termék gyárthatóságának igazolása.

## 1. Read-only preflight és függőségek

Ellenőrizd a tényleges repositoryban a következők elérhetőségét és forráshashét:

- `core/machine/motion_5d.py`, `core/machine/motion_5d_bound.py`; `evaluate_motion_5d`, `engine_for`.
- `core/learning/evolve_path.py`, `core/learning/evolve_operators.py`; `PathCandidate`, `Optimizer`, `SerialEvaluator`, `PoolEvaluator`.
- `core/slicing/reference_plane_slicing.py`, `core/slicing/reference_layer_sequence.py` (VIS-03); a metszetkontúrok és a rétegközi `GEOMETRY_OK` / `GEOMETRY_INVALID` / `UNRESOLVED` eredmények.
- A `GantryBeam(axis='x', head_offset_mm=-10)` implementáció és a változatlan `config-v1.2` gépprofil.
- A VIS-03 rétegsorozat eredeti modell-, metszet-, orientáció- és koordinátadefiníciói.

**Rögzített geometria:** 420 mm híd X irányban átível, Y irányban mozog; `head_y = beam_y - 10 mm`; a fej X-ben a híd mentén mozog; világ +Z lefelé. Klipper nincs kinematikai döntési útvonalon. Ha bármelyik SHA/geometria eltér a lezárt 02.7.6B/EVOLVE-02A baseline-tól, állj meg `BLOCKED_BASELINE_DRIFT` jelzéssel; a profilt vagy régi validálót ne írd át automatikusan.

Kimenet: `PREFLIGHT.json` (minden szükséges forrás/hash, koordinátatér, modulfüggőség, hiányok, változatlan védett állományok).

## 2. Közös, kis méretű belső pályareprezentáció

Hozz létre pl. `LayerTravelProblem`, `ContourAnchor`, `TravelSegment`, `TravelPlan` vagy a meglévő strukturákhoz illeszkedő típusokat:

- Azonosítható STL (`mesh_sha256`), orientációs séma, rétegsorozat-azonosító, az egyes kontúrok determinisztikus azonosítója.
- A kontúr világ-/asztal-/modellkoordinátái és a köztük levő egyértelmű transzformáció; explicit egység (mm), +Z-lefelé.
- Védett réteg- és kontúrsorrend / részrendezési gráf: mely művelet előzi meg melyiket.
- Kontúr előtti/utáni E=0 átvezetési feladat: 5D kezdő- és végállapot, interpolációs szabály, környezeti korlátok, azonosító.
- Csak a már validált 02.7.6B gépállapotok közti átmeneteket minősítsd `MODEL_MACHINE_VALIDATED` státuszra.
- Az STL-kontúrpont és a 5D gépállapot közötti leképezést a profil FK/IK-jával igazold (fúvókacsúcs a munkadarab koordinátáiban). **Ne tekintsd az STL XYZ-t közvetlenül X/Y/Z1/Z2/Z3 koordinátának.**

Az eredeti kontúrok/mesh és a nyomtatási geometria ne változzanak, a tárolt terv a bemeneti kontúrokra hivatkozzon, ne duplikálja az összes pontjukat.

Ha a kontúrhoz szükséges fúvókaorientáció/asztalpóz vagy a kontúrpont→gépi állapot leképezés a forrásból nem vezethető le egyértelműen, állj meg `BLOCKED_PATH_MAPPING` jelzéssel, dokumentált példával. Ne gyárts kitalált, „életszerű” gépkoordinátákat.

## 3. Rétegek és kontúrok elfogadása

- A VIS-03 `GEOMETRY_INVALID` és `UNRESOLVED` rétegpárok soha ne kerüljenek jóváhagyott nyomtatási tervbe.
- A `GEOMETRY_OK` csak metszetgeometriai címke. Nem igazolja a gyártást, az extrudálást, a 3D munkadarab ütközésmentességét vagy a megfelelő rétegvastagságot.
- Az S0, S1 és S2 módszert külön kezeld. A VIS-03 `S2_CROSSING` szándékosan hibás sorozata kötelező negatív teszt.
- Az S2 rétegek helyi távolsága változhat (a VIS-03 tesztben a gömbnél 0,514–3,486 mm volt a 2 mm-es vizualizációs lépés mellett). Ezt ne állítsd be nyomtatási rétegvastagságnak; állapot `DEPOSITION_NOT_QUALIFIED`.
- A rétegek topológiai eseményei (szétválás, egyesülés, új sziget, megszűnés) ne veszítsék el az előírt feldolgozási sorrendet.

## 4. Utazópálya-előkészítés és optimálás

A tényleges kontúrok által megadott csatlakozó gépállapotok között csak `TRAVEL`, `E=0` mozgásokat optimalizálj.

1. A VIS-03 kontúrsorozatából állíts elő megengedett kapcsolatokat. Zárt kontúrnál a kezdőpont kiválasztása megengedhető, **ha** nem változtatja a kontúr geometriáját/sorrendjét és ellenőrizhető a 5D leképezés.
2. A meglévő EVOLVE-02A operátorokat és Pareto-elit eljárást használd. Ne írj új genetikus motort, ha nem szükséges.
3. Az elfogadás **minden** mozgásszegmensre: `NO_DETECTED_VIOLATION` és mind a négy igazolás `True`, azonos ujjlenyomat és interpoláció.
4. Az elit ≤ 16 jelölt/feladat, köztes csomópont ≤ 12, rossz jelölt részletes pontjai alapból csak RAM-ban.
5. A két végállapot közti közvetlen pályát mindig ellenőrizd; ha sért, ne használd seednek. Megfelelő seed hiányában `NO_FEASIBLE_SEED`, nem fiktív siker.
6. Cél: minimális relatív fúvóka–asztal út, mérsékelt tengelymozgás és irányváltás, kis útpontszám, nagyobb igazolt hézagmargó. A 64 pontos úthosszmérés csak ranking proxy; érzékenységvizsgálatot végezz 64/128/256 mintával a legjobb jelölteken.
7. Biztosítsd, hogy a javulás valóban azonos probléma-, súly-, réteg-, motor- és profilazonosító mellett történik. Ne hasonlíts eltérő baseline-normalizációjú F-értékeket.

**Kiemelt határ:** a 02.7.6B nem tanúsítja a már lerakott anyagot és a teljes munkadarabot mint ütköző testet. Ha ez nincs bekötve, a terv legfeljebb `MODEL_MACHINE_VALIDATED` lehet, de **soha nem** `PRINT_TRAVEL_VALIDATED` / `GCODE_READY` / `SAFE`.

## 5. Folyamatos javulás és adattárolás

- Determinisztikus generáció, reprodukálható seed, kanonikus PathIR-azonosító és tartalomhash.
- Csak a best + max. 16 elit + rövid metrikák + szükséges integritásadatok tartósan; ne archiválj minden utódot vagy minden ellenőrzési mintát.
- A sikertelen új jelöltek részleteit dobd el; egy kis összesített elutasítási kódtár maradhat. **Ne töröld** a korábbi, bizonyító erejű ütközési/regressziós eseteket.
- A kontúrokat/mesh-t csak hash és stabil hivatkozás kapcsolja a tervhez. A teljes STL és a kontúrpontfelhő ne legyen minden jelöltben ismételten eltárolva.
- Megszakítási checkpoint atomikus, minimális, olvasható, idegen hash/súly/geometria/szabály esetén visszautasítja a folytatást.
- Nincs kötelező SQLite, nagy állomány esetén FXCB opcionális, duplikált teljes mentés tilos.

## 6. Három ellenőrzési kapu

### I. kapu – Szeletelés és transzformáció

- A teljes read-only baseline PASS.
- STL → VIS-03 rétegsorozat → kontúrhivatkozás → 5D kontúrkapcsolat: determinisztikus azonosítók.
- Egységek, transzformációk, FK/IK round-trip, +Z és beam Y ellenőrzés.
- S0 és S1 érvényes tesztek; S2 geometriai érvényesség *külön* a nyomtathatóságtól.
- S2_CROSSING, degenerált/UNRESOLVED párok és hiányzó leképezés negatív tesztje.
- Ha a 5D kontúrhoz rendelés nem igazolható, `BLOCKED_PATH_MAPPING`; állj meg, ne végezz szintetikus pályákból „valós” eredményként kiértékelt optimalizálást.

### II. kapu – Valódi kontúrokhoz kötött E=0 optimalizálás

- Legalább három különböző valós/teszt STL alak (amelyek ténylegesen elérhetők: pl. gömb, kocka, többkomponensű test) és legalább két érvényes rétegstratégia.
- Először 20, majd 100 jelölt, adott esetben maximum 250 jelölt (≤ 20 perc/futás), 3 seed/feladat.
- Az összes legjobb és elit jelölt friss, cache nélküli 02.7.6B motorral újraminősítve, minden szegmens négy tanúsítványa igaz.
- Mérd a baseline→best F-javulást, relatív úthosszt, csomópontszámot, időt, RAM-ot és összes tárolt bájtot; a nem javuló futást pontosan így jelöld, PASS-t ne a javulásból feltételezd.
- Negatív teszt: a munkadarab geometriáját nem ismerő 02.7.6B validáló nem adhat `PRINT_TRAVEL_VALIDATED` minősítést.

### III. kapu – Stabilitás és átadhatóság

- Serial/parallel determinizmus fix jelöltkerettel.
- SIGINT megszakítás + byte-szinten rekonstruálható elit/eredmény és idegen konfiguráció visszautasítása.
- Meglévő EVOLVE-02A, TASK-02.7.6B és VIS-03 regressziók változatlan viselkedése, teljes projektregresszió nulla kilépési kóddal.
- A kimenő PathIR legyen más gépen is visszaolvasható, és értelmezhető referenciákat tartalmazzon a réteg- és kontúrgeometriához; ne legyen vezérlőspecifikus G-code.
- Teljesítménymérés a rétegszám és a kontúrok száma függvényében; memória- és lemezméret-korlát dokumentálása.

## 7. Kimenetek és jelentés

Javasolt új modulok (repo szerint ellenőrizve): `core/learning/evolve_layer_travel.py`, `core/learning/test_evolve_layer_travel.py`, `scripts/evolve_02b.py`; szükség esetén külön kis `core/path/path_ir.py` közös adatmodell. Ne hozz létre felesleges duplikátumokat.

Kimeneti könyvtár: `headless_results/evolve_02b/<machine_fingerprint>/<run_id>/`.

Kötelező: `PREFLIGHT.json`, `PATH_MAPPING.json`, `layer_travel_summary.json`, `regression.json`, `benchmark.json`, `verification.json`, `best_plan.json`, `elite_index.json`, `EVOLVE-02B_REPORT.md`. Nagy kontúr- és jelöltadat-tömböket ne duplikálj. Hibás jelöltek részletes archívuma alapból ne készüljön.

Jelentés: forráshash-ek; VIS-03 rétegstratégiák; geometriai / gyárthatósági / gépmodell státuszok külön; kiválasztott kontúrkapcsolatok; 5D transzformáció; a három kapu tesztjei; újraminősítés; valódi javulás metrikái; tárhely/RAM; minden nem igazolt fizikai korlát; PATH-POST-01 előfeltételei.

## 8. Védett állományok, tilalmak, leállás

Tilos a `config-v1.2`, a GantryBeam, 02.7.6B validáló, EVOLVE-02A baseline, VIS-03 szeletelő és régi bizonyítékok önkényes módosítása. Tilos Klipper-fájlokat javítani a virtuális géphez, fizikai gépmozgást vagy nyomtatást kezdeményezni, G-code-ot létrehozni, Git-commitot külön engedély nélkül készíteni.

Fizikai állapot végig: `NOT_QUALIFIED`; vezérlő-végrehajtás `NOT_ESTABLISHED`; anyaglerakás `DEPOSITION_NOT_QUALIFIED`; munkadarab-ütközés validálása külön állapotban (`NOT_EVALUATED`, ha nincs geometriai vizsgálat).

Ha nincs igazolt kontúr→5D leképezés, vagy nincs megfelelő utazóseed, állj meg `BLOCKED`/`NO_FEASIBLE_SEED` jelentéssel; ne állíts elő kitalált sikeres pályát. Ha a kapuk PASS-ok, készíts végleges jelentést és **állj meg**. EVOLVE-02C, fizikai G-code és PATH-POST-01 nem indulhat automatikusan.

END EVOLVE-02B
