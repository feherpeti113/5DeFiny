# PATH-BRIDGE-01B – Folytonos kontúr → 5D géppálya → extrudálás → növekvő munkadarab

**Projekt:** FiveAxis Slicer v2.0.12  
**Feladat:** PATH-BRIDGE-01B  
**Referencia:** `v2.0.12` git tag, aktuális munkafa azonosítója és hash-e külön ellenőrizendő  
**Gépprofil:** `config-v1.2` – explicit választás, gépazonosító: `c69fab729cff2435e904`  
**Kiinduló audit:** `audit_path_bridge_01/PATH_BRIDGE_01_AUDIT.md` és `audit_path_bridge_01/ellenorzes/` (ha a repóban ténylegesen elérhető); `docs/reports/EVOLVE-02B_REPORT.md`  
**Állapot:** TELJES utasítás; kizárólag virtuális, modellalapú fejlesztés.

## 0. Kötelező előfeltételek és hatókör

A v2.0.12 audit szerint már létezik:

- STL → VIS-03 S0/S1/S2 geometriai rétegsorozat: `core/slicing/reference_layer_sequence.py`.
- Kontúrcsúcs → öttengelyes gépállapot: `core/learning/evolve_layer_travel.py` (`ModelPlacement`, `ContourMapper`, PathIR).
- E=0 utazópálya-tervezés: EVOLVE-02B; a fő kísérleteknél `NOT_IMPROVED` legitim eredmény; a `RETRACT_ONLY` kontroll nem azonos általános nyomtatási javulással.
- Folytonos gépmozgás-ellenőrzés: `core/machine/motion_5d.py`, `motion_5d_bound.py`.
- Régi, részben felhasználható lerakottanyag-ütközésmodul: `core/machine/collision.py` (`MaterialSpatialIndex`, `CollisionWorld`).
- Régi síkbeli `E`-becslés: verzió saját `core/slicer.py` – NEM automatikusan alkalmazható S1/S2-re.

**Hiányzik / nincs igazolva:** teljes kontúr menti Q(s), E(s), valódi nyomtatási rétegvastagság, folyamatfüggő fúvóka-kontaktus, időrendben épülő anyag, illetve mindezek integrált szegmensenkénti minősítése.

A feladat célja ezt a hidat felépíteni minimális adattárolással. **Ebben a feladatban nincs evolúciós optimalizálás, G-code, fizikai vezérlés, automatikus nyomtatás és régi GUI-funkció visszaépítése.** Az EVOLVE-03 majd az elkészülő ellenőrzött PathIR-re épít.

## 1. GATE-0 – Read-only forrás- és gépprofilazonosság

1. Vizsgáld meg a tényleges repó-, tag- és munkafaállapotot; ellenőrizd a fenti modulokat és a v2.0.12 saját verziócsomagjából történő importokat. Ne tételezd fel, hogy a projekt gyökerében lévő régi `core/` a v2.0.12 forrása.
2. Az audit megállapításait vesd össze az aktív kóddal. Ha egy komponens már megoldja a részfeladatot, használd újra; **ne duplikáld**.
3. Explicit `config-v1.2` profil; gépazonosító `c69fab729cff2435e904`, a tényleges profil SHA-256, algoritmus SHA-k és referencia-STL hash rögzítése. A `legacy` alapválasztást ne fogadd el csendben.
4. Rögzített geometria: 420 mm-es híd **X irányban ível át és Y irányban mozog**, `head_y = beam_y - 10 mm`, világ +Z lefelé; a belső kinematikai keret eltérő Z előjelét csak explicit transzformáció kezelheti. A profil aktuátorhatárai a profilból származzanak, ne egy régi logból.
5. A `FA-08` fizikailag nyitott referenciakeret-probléma, a hiányzó gépalkatrész-geometriák és a vezérlői szinkron továbbra is maradjanak nyitva.
6. Készíts `PATH_BRIDGE_01B_BASELINE.json`-t: path/hash/profil/függőségek, EVOLVE-02B és 02.7.6B kompatibilitás. **Eltéréskor BLOCKED**, ne módosítsd automatikusan a gépmodellt.

## 2. Új integrációs modell – kevés adat, egyértelmű jelentés

Alakíts ki könnyű, verziózott, újrahasználható objektumokat, például:

- `DepositionPathIR` / `PrintPathIR`: réteg- és kontúrazonosítók, eredeti geometriára mutató referencia, gép-/profil-/modell-hash, rendezett műveletek, technológiai paraméterek.
- `PathOperation`: `EXTRUDE` / `TRAVEL` / `START` / `STOP` / `UNRESOLVED`. A `TRAVEL` mindig `E=0`; az `EXTRUDE` kizárólag megfelelő geometriai és lerakási feltételekkel jöhet létre.
- `Curve5D`: parametrikus kontúrszakasz `q(s)` és lerakási adat `e(s)` **vagy** az ellenőrzött, korlátozott hibájú darabonkénti 5D approximáció. `s` jelentése és egysége explicit.
- `ProcessParams`: fúvókaátmérő, extrudálási szélesség, lokális rétegvastagság, szálkeresztmetszet-modell, filamentátmérő vagy kalibrált volumetrikus adagolás, tip-clearance, folyamatkontaktszabályok, választott interpoláció. Ne legyen keveredés az E-féle **filamenthossz (mm)** és az **anyagvolumen (mm³)** között.
- `PathEvidence`: minden kibocsátott szakaszhoz gépellenőrzés, lerakottanyag-ellenőrzés, gyárthatósági állapot, számítási feltevések, műveletazonosító és ellenőrzési verzió.

A teljes munkadarab minden köztes állapotát NE mentsd STL-ként; a létező metszeteket ne másold a PathIR-be, hanem verziózott hivatkozással kapcsolódj hozzájuk.

## 3. I. kapu – Teljes kontúrbejárás és kinematikai folytonosság

1. A VIS-03 rétegek és az EVOLVE-02B PathIR alapján haladj végig a **teljes** kontúrokon, a rögzített réteg- és kontúrsorrenddel. Ne csak horgonypontokat generálj.
2. Minden kontúrra zárt/nyitott státusz, helyes irány, varratpont, záróél, degenerált él és többkontúros lyuk/topológia kezelése. A 02B referenciakontúr geometriája és sorrendje ne változzon hallgatólagosan.
3. Használd a meglévő `ContourMapper` és IK/FK eljárásokat. A szomszédos csúcsok leképezhetősége **nem bizonyítja** a köztük választott 5D interpoláció követő hibáját vagy ütközésmentességét.
4. Vizsgáld a kontúrpontból generált fúvóka–munkadarab kapcsolatot a köztes állapotokban is. Adj meg mérhető, parametrikus geometriai hibát és orientációhibát a tervezett kontúrhoz képest; konzervatív korláttal vagy adaptív ellenőrzéssel igazold a felhasznált küszöböt. **Mintavételből önmagában ne állíts matematikailag bizonyított folytonos megfelelést.**
5. Szükség esetén adaptív szegmentálás: a feldarabolás csak akkor fogadható el, ha a darabok együttesen lefedik a teljes kontúrt és megőrzik a folytonosságot, továbbá a vezérlőileg vizsgált interpoláció és az ellenőrzött interpoláció azonos. Korlát elérése → `UNRESOLVED`, nem önkényes elfogadás.
6. Minden 5D szegmens ellenőrzése a TASK-02.7.6B API-val: `NO_DETECTED_VIOLATION` + mind a négy tanúsítvány. Ez csak a **modellezett géptestre** érvényes.
7. Kontúrok között `E=0` utazások az EVOLVE-02B logikával. Olyan utazást ne jelölj teljesen szabadnak, amelynek a már lerakott anyaggal való kapcsolata nincs ellenőrizve.

**I. kapu PASS:** legalább egy S0 kontúr teljes, körbezárt 5D bejárása reprodukálható, a teljes pálya köztes hibájának állapota explicit, a gépmodell ellenőrzője minden kibocsátott szegmensre lefutott. Sikertelen vagy elérhetetlen S1/S2 réteget ne helyettesíts szintetikus eredménnyel.

## 4. II. kapu – Technológiai paraméterek és E(s) integrálása

**Kritikus különbség:** a VIS-03 `step_mm=2.0` *vizualizációs metszetköz*, **nem** automatikusan 0,2 mm-es vagy más fizikai rétegvastagság. A geometriát 0,2 mm technológiai rétegmagasság megadásával nem szabad utólag „gyárthatónak” minősíteni.

1. Különítsd el a geometriai rétegezést és a nyomtatható anyaglerakási rétegeket. Minden helyi s paraméteren `h_local(s)` a tényleges, szomszédos lerakási felületekhez és a fúvóka tervezett lerakási irányához viszonyítva értelmezendő. Ha a szomszédos anyagfelület vagy a támasz hiányzik, a magasság **nem igazolt**.
2. Anyagmennyiség explicit, verziózott térfogatmodell alapján: `dV = A_bead(s) · ds_material`, ahol `ds_material` a munkadarab/asztal koordinátarendszerében mért anyagpályahossz, NEM az öt tengely koordinátáinak euklideszi hossza. A szálkeresztmetszet-modellt (például téglalap vagy lekerekített téglalap) és korlátait nevezzük meg; fizikailag nem kalibrált becslés = `ESTIMATED`, nem `QUALIFIED`.
3. Ha `E` filamenthosszban szerepel: `dE_mm = dV / (π·(d_filament/2)²)`. A filamentátmérőt mérésből/profilból/explicit tesztparaméterből szerezd; hiánya esetén `BLOCKED_PROCESS_PARAMETERS`, ne találj ki alapértéket. Ha volumetrikus kimenetet választasz, az egységet külön rögzítsd, ne keverd a kettőt.
4. Csak az elfogadott anyaglerakó műveletnél nőhet az E; `TRAVEL` esetén a lerakott volumen = 0. Varratzárásnál ne duplázd a térfogatot; nulla hosszú szakasznál nulla E.
5. A rétegek támasztása, lokális átfedése és a fúvóka–felület kapcsolata külön, fizikailag értelmezett ellenőrzést kapjon; elégtelen bizonyíték esetén `DEPOSITION_UNRESOLVED`. Az általános `max_overhang_ratio` önmagában nem bizonyít szálmegtartást, tapadást vagy mechanikai stabilitást.
6. S0 esetén először egyszerű, kifejezetten gyártható rétegközű tesztmodellt használj; S1/S2 esetén külön kezeld az orientációfüggő helyi rétegtávolságot. Ne nevezd a régi 2 mm-es VIS-metszetsorozatot 0,2 mm-es nyomtatási rétegnek.

**II. kapu PASS:** az E integrálja dimenzióhelyes és konzervatív ellenőrzéssel reprodukálható, a technológiailag hiányos pályák megkülönböztethetőek; nincs hamis, „fizikailag nyomtatható” minősítés. A `BLOCKED_PROCESS_PARAMETERS` részfeladat megengedett őszinte kimenet, nem fedhető el.

## 5. III. kapu – Növekvő munkadarab és időrendi ellenőrzés

1. Vizsgáld meg a meglévő `CollisionWorld`, `MaterialSpatialIndex`, `MaterialCell` adatmodelljét: mit reprezentál, milyen koordinátarendszerben van, milyen pontosság és hiányosság mellett működik. Ne használd vakon „teljes testütközésként”.
2. Készíts **időrendi, incrementális** anyagmodellezést: az n. szegmens előtt csak az 1…n−1 ténylegesen lerakott anyag szerepel a világban; az aktuális extrudálás csak a saját ellenőrzése után kerül be. A később lerakandó anyag nem lehet korábbi ütközés forrása.
3. Az extrudált szál térbeli befoglalója legyen konzervatív és hozzáférhető szegmens/réteg szerint. Ne váljon egyetlen pontból kész, hibátlan térfogat, és ne hagyd figyelmen kívül a szál méretét. S1/S2 esetén a tényleges 3D orientációt is kezelni kell.
4. Külön vizsgáld: fej/fűtőblokk/fúvóka a **korábban lerakott** anyaggal; E=0 utazások a növekvő anyaggal; szomszédos szálak támogatása/átfedése; asztal–fej–híd meglévő 5D ellenőrzése. Egy hibás elemre ne adj automatikusan műszaki megfelelőséget, ha a munkadarab-modell nem teljes.
5. Tervezett fúvóka–frissen lerakódó szál kapcsolat **csak kontextushoz kötött, helyileg korlátozott** engedmény lehet; a teljes fúvóka–asztal vagy munkadarab páros globális kikapcsolása tilos. A teljes fejburkolat és fűtőblokk erre nem kaphat felmentést.
6. A növekvő anyag tárolása legyen kis memóriaigényű: egy darab aktív inkrementális térindex, összevonható primitívek és célzott hibatanúsítványok. A memóriaigényt és a megőrzött geometria pontosságát mérd; ha a kívánt pontossághoz túl sok adat kell, adj kontrollált `RESOURCE_LIMIT/UNRESOLVED` státuszt. Ne törölj olyan aktív geometriát, amelyet még ütközési ellenőrzéshez használni kell.
7. Ha a jelenlegi geometriai primitívek vagy numerikus korlátok nem teszik lehetővé az elégséges *folytonos* munkadarab-ütközésbizonyítást, jelöld az érintett szakaszokat `WORKPIECE_COLLISION_UNRESOLVED`-nek. Egy ritka diszkrét ütközéskeresés nem tanúsít folytonos mentességet.

**III. kapu PASS:** sorrendhelyes felépülőanyag-modell, legalább egy bizonyított ütközés és egy kontrolláltan nem igazolt eset, a korábban lerakott anyag az E=0 utazásoknál is látszik; a hiányzó geometria nem kap hamis biztonsági minősítést.

## 6. IV. kapu – Teljes integráció, PathIR és API

A meglévő EVOLVE-02B `PathIR` kompatibilitását megőrizve adj új, **verziózott** nyomtatási módot; ne írd át a történeti E=0 referenciaformátumot és az eredményeket.

Egységes, GUI-tól és adattárolótól független API, például:

`build_deposition_path(sequence, placement, process_params, engine) -> DepositionPlan`

`evaluate_deposition_path(plan, geometry_context) -> DepositionEvaluation`

A kimenet különítse el:

- `KINEMATICS`: `NO_DETECTED_VIOLATION` / sértés / `UNRESOLVED`.
- `CONTOUR_FOLLOW`: folytonos geometriai követés és eltérés.
- `EXTRUSION`: E(s), volumen, filamenthossz vagy volumetrikus egység, becslés vagy blokk.
- `DEPOSITION`: magasság, támasztás, varrat és szálképződés állapota.
- `WORKPIECE_COLLISION`: időrendi ütközés / tanúsított mentesség / `UNRESOLVED`.
- `PHYSICAL`: mindig `NOT_QUALIFIED`; `CONTROLLER_EXECUTION = NOT_ESTABLISHED`.

A végső terv **nem** viselhet általános `PRINTABLE`, `SAFE`, `READY_FOR_GCODE` jelzést, ha akár egy szükséges folyamatvizsgálat hiányzik.

Az eredmények a v2.0.12 meglévő 1+3 / 2×2 GUI-jába később beköthetők, de **most csak tiszta API és headless demonstráció** szükséges. A régi, törölt UI-modulok, külön OpenGL-ablak, STL-lejátszás és korábbi gyökér-`core/ui` nem állíthatók vissza.

## 7. Negatív és pozitív referenciaesetek

Kötelező célzott esetek, a tényleges forrásokhoz illesztve:

- S0 egyszerű zárt kontúr; geometriai záróél, tartalomhash, rétegsorrend, E(s) és T=0 utazás (itt T helyett kifejezetten E=0-t rögzíts).
- Az archív audit `modellsphere.stl` S0 és S2 kontúrjai: az **eredeti VIS-03 2 mm-es sorozat csak geometriai bemenet**, technológiai gyárthatóságának állapota várhatóan `UNRESOLVED`, hacsak külön tényleges nyomtatási rétegmodellt nem generálsz és ellenőrzöl.
- S1 elérhetetlen csúcs / aktuátorhatár: megállás, nem helyettesítés.
- `S2_CROSSING` geometriailag elutasított réteg: nem kerül nyomtatási tervbe.
- Üreges és többkontúros STL: egyértelmű sorrend, lyukak és belső kontúrök, rétegek közötti E=0 utazás.
- Két végpontján helyes, de belül hibás mozgás (`hidden_interior_clearance`): továbbra is elutasítás a 02.7.6B szerint.
- Rövid munkadarab-ütközési ellenpélda: fej vagy E=0 út ütközik a *korábban* lerakott szállal; kimutatás.
- Nincs filamentátmérő vagy geometriai támasztás: egyértelmű `BLOCKED_PROCESS_PARAMETERS` / `DEPOSITION_UNRESOLVED`.
- Ismert záróél és nulla hossz: nem keletkezhet dupla vagy negatív extrudálás.
- Profil-, STL-, rétegmodell- vagy motorhash eltérés esetén cache és checkpoint elutasítás.

A tesztekben használhatsz *explicit, tesztben megadott* technológiai értékeket. A teszt nem jogosít fel arra, hogy ezek legyenek a tényleges nyomtató gyári alapértékei.

## 8. Tárolás, determinisztika, teljesítmény

- Nincs új 5D pontrács, nincs milliós CSV, nincs minden jelölthöz külön STL.
- Az eredeti kontúrok, modell és gépprofil hivatkozással, hash-fel együtt jelenjenek meg; csak az aktív pálya és aktív lerakott anyag szükséges a RAM-ban.
- A sikertelen kísérletek részletes adatait alapesetben ne archiváld, **de** a kötelező negatív regressziós mintákat, hibakódokat, géphatárokat és ellenőrzési bizonyítékot őrizd meg.
- Tartósan minimális `DepositionPathIR`, futásazonosság, technológiai paraméterek és rövid eredménytanúsítvány. FXCB opcionális, nagy kampánynál, ne duplikáld ugyanazt SQLite-ba és FXCB-be.
- Bounded cache, streaming, SIGINT checkpoint és azonos hash-ekkel folytathatóság, ha a kampány hossza indokolja. Félkész tervet ne jeleníts meg `COMPLETE`-ként.
- Egyezés soros / párhuzamos futásban rögzített seed és azonos konfiguráció mellett. Nincs kötelező genetikus keresés.
- Benchmark 1 kontúr → 4 kontúr → legfeljebb 100 kontúr; mért futásidő, p95, csúcs RSS, anyagtérindex-méret és archivált bájtok. Az összes műveletet csak szükség esetén sűrítsd.
- Ne indíts többórás, teljes STL-kampányt automatikusan. Nagyobb mérést külön engedéllyel.

## 9. Kötelező tesztfutások és regresszió

- Új modulok lokális egységtesztjei: belső koordinátakeretek, teljes kontúrlefedés, 5D köztes hibák, E dimenzió, pozitív/negatív E, zárás, fúvóka-kontaktus, időrend, munkadarab-ütközés, szigorú bizonyítékkapu.
- A v2.0.12 öt projektregressziós csoportja: `pipeline`, `machine`, `learning`, `render`, `gui`. Az audit előzetes állapota 154/325/109/6/82 teszt; a pontos új számokat csak a valódi futás után állítsd.
- Az EVOLVE-02B `PathIR` és E=0 próbaeredmények maradjanak azonosak; a 02.7.6B regressziós hibakategóriák változatlanok.
- A meglévő profil, kinematika, híd, Klipper és v2.0.11 történeti archívum ellenőrzőösszege ne változzon.
- Ahol csak részleges célzott regresszió fut, ne állíts milliós adatkészletre teljes ekvivalenciát.

## 10. Fájlok és zárójelentés

Új modulok kizárólag indokolt esetben, a **v2.0.12 aktív forráscsomagjába**, például:

- `versions/v2.0.12/source/core/slicing/deposition_path.py`
- `versions/v2.0.12/source/core/slicing/deposition_geometry.py`
- `versions/v2.0.12/source/core/slicing/test_deposition_path.py`
- `scripts/path_bridge_01b.py`

Ne írd felül az eredeti `evolve_layer_travel.py`, `motion_5d.py` vagy `reference_layer_sequence.py` referenciaműködését. Új, explicit integrációs adapter javasolt.

Jelentés: `docs/reports/PATH-BRIDGE-01B_REPORT.md` (vagy a repo már működő jelentéskezelésébe illő megfelelő).  
Futáskimenet: `headless_results/path_bridge_01b/c69fab729cff2435e904/<run_id>/`.

Kötelező kimenetek: `BASELINE.json`, `GATES.json`, `CONTINUITY.json`, `EXTRUSION.json`, `DEPOSITION.json`, `WORKPIECE_COLLISION.json`, `REGRESSION.json`, `BENCHMARK.json`, `VERIFY.json`, `PATH-BRIDGE-01B_REPORT.md`.

A jelentés tartalmazzon külön PASS / PARTIAL / BLOCKED értékelést **mind a négy kapura**, pontos hibaokokkal, a forrásváltozások listájával és a végrehajtható API-val. A hibát ne tüntesd el `NOT_EVALUATED` nélküli, üres összefoglalóval.

## 11. Megállási sorrend és tiltások

**GATE-0**: audit és geometriai alapállapot. Eltérés → **BLOCKED**, nincs kódmódosítás.

**GATE-I**: kontúr Q(s) és teljes 5D követés. Ha súlyos sértés vagy nem egyértelmű geometria, dokumentálj és ne engedd tovább az érintett tervet.

**GATE-II**: E(s) és valódi helyi anyaglerakási paraméterek. Hiányzó technológiai adat esetén blokk vagy részleges modellbemutató, nem hamis PASS.

**GATE-III**: növekvő munkadarab időrendi, konzervatív ütközéskezelése. Ha folytonos ellenőrzés nem bizonyítható, státusz `WORKPIECE_COLLISION_UNRESOLVED`.

**GATE-IV**: API-integráció, célzott regresszió, teljes projektregresszió és rövid benchmark.

Egy korábbi kapu problémája esetén a független részek egységtesztjeit lehet folytatni, de a hiányos pályát nem szabad végleges, nyomtatható eredményként továbbadni.

**TILOS:** profil vagy gépgeometria átírása; Klipper-konfigurációhoz igazítás; valódi gépmozgatás; G-code írás vagy végrehajtás; PATH-POST-01 vagy EVOLVE-03 automatikus indítása; régi GUI, CSV-lejátszó vagy régi síkszeletelő-felület visszahozása; teljes 5D rács; történeti referenciaadatok törlése; Git-commit külön jóváhagyás nélkül.

**Minősítés:** `NOT_QUALIFIED` / `NOT_VALIDATED`, vezérlő-végrehajtás `NOT_ESTABLISHED`. Az FA-08 és a hiányzó fizikai alkatrész-geometria a modellalapú PASS esetén is nyitott.

A feladat végeztével írd ki a négy kapu állapotát, a számított anyagmennyiség egyértelmű egységét, a folytonos munkadarab-ellenőrzés bizonyossági szintjét, az összes teszteredményt és a következő feladathoz szükséges nyitott pontokat, **majd állj meg**.

END PATH-BRIDGE-01B
