# TASK-STRAND-05 — Rétegek közötti dinamikus szakaszsorrend

**Projekt:** 5DeFiny / FiveAxis-Slicer v2.0.12  
**Bázis:** evolve-03 ág, STRAND-04 lezárási commit: 26868b98816828982a60c9f4d929353b8d6aa1de, tag: strand-04; az ezt követő tulajdonosi regiszter-jóváhagyási commitot is meg kell őrizni.  
**Feladat:** tényleges implementáció, integráció, célzott mérés és dokumentáció.  
**Javasolt stratégiaazonosító:** S4_MULTILAYER (MULTILAYER_STRAND_ORDER_V1). Ha a repositoryban már foglalt, a meglévő névkonvenció szerinti egyedi azonosítót használd, és dokumentáld.  
**Státusz:** kísérleti, alapértelmezetten kikapcsolt, PREVIEW_ONLY / NOT_QUALIFIED / EXPORT_REFUSED.

Az utasítás Claude Code és Codex számára egyaránt végrehajtható.

## 1. Cél és a fejlesztés lényege

A STRAND-04 S3_DYNAMIC egy rétegen belül már több, dinamikusan vizsgált szigetsorrendet képes előállítani. Még érvényes azonban a LAYER_BOUNDARY szabály: a következő réteg építése csak az aktuális réteg összes elemének elkészülése után indul.

A STRAND-05 célja ennek a globális réteghatárnak a **korlátozott, helyi és feltételes feloldása**, a fizikai ellenőrzés megtartásával.

Egy alkatrész rétege geometriai tulajdonság marad, de nem kötelezően egy teljes, oszthatatlan végrehajtási egység. Az építési egység továbbra is az önálló szál vagy a STRAND-03-ban kialakított folytatható szálszakasz.

Példa két sziget és három meglévő réteg esetén:

- S0/S3: A0 → B0 → A1 → B1 → A2 → B2.
- S4-jelölt: A0 → A1 → B0 → B1 → A2 → B2.

A második sorrendben az A sziget egy réteggel előrébb tart, miközben a B sziget alsó rétege még hiányzik. A példa nem előírt sorrend, és csak akkor elfogadható, ha minden egyes lépés ellenőrzötten végrehajtható. Az itt használt A0/A1 jelölés rétegszintet jelöl, nem a STRAND-03 darabazonosítóját.

Egy adott réteg egyes kerületei vagy kitöltési részei után már megengedhető a következő réteg megfelelő szakaszának építése, ha annak tényleges helyi támasza, további függőségei és megközelíthetősége igazolt. Nem kötelező az összes távoli szigetet, illetve a következő pályához nem szükséges teljes kitöltést előbb lerakni. A meglévő kerület–kitöltés szabályt azonban csak az igazolt helyi függőségek alapján lehet alkalmazni; nem szabad önkényesen törölni.

A cél:
- növelni az igazoltan végrehajtható pályasorrendek számát;
- csökkenteni az indokolatlan szigetváltásokat, a fej E=0 útját, az asztalmozgatást és a teljes becsült időt;
- megtalálni azokat az eseteket, amelyekben a rétegek összekapcsolt építése előnyt ad;
- egyértelműen elkülöníteni a sorrendfüggő és az alapgeometriából vagy fizikai támaszhiányból eredő problémákat.

## 2. Bázisellenőrzés (GATE-0)

Módosítás előtt:

1. Olvasd el a repository AGENTS.md fájljait, fejlesztési, tesztelési, bizonyíték- és regiszterszabályait.
2. Ellenőrizd a tényleges HEAD-et, aktív ágat, strand-04 taget, a jóváhagyási commitot, a git status és a staged/unstaged/untracked állapotot. Ne állítsd vissza, ne töröld és ne commitold a tulajdonos eltérő módosításait, exportjait vagy adatbázisait.
3. Ellenőrizd a STRAND-01–04, PERF-01–02 és a releváns ADAPT jelentéseket. A STRAND-04 lezárásakor: 1906 egyedi sikeres teszt, 0 kihagyás, 6 csomag; S3 nélkül bitazonos PERF-02 kimenet. A #69–71 az utólagos jóváhagyási jelentés szerint APPROVED (registry sha 1a793c62…); a helyi állapot a mérvadó.
4. Térképezd fel az aktív forrásfában a következőket: adaptive_strand_scheduling.py, strand_dynamic.py, strand_graph.py, strand_orientation.py, strand_schedule.py, geometriai előkészítés/section service, Motion5DEngine, ütközés- és anyagmodell, GUI és batch_slice.py, PERF-02 cache-ek.
5. Azonosítsd a LAYER_BOUNDARY összes közvetlen és közvetett alkalmazását: jelöltgenerálás, gráf, BuildState, anyagmaszk, statikus előszűrés, támaszellenőrzés, visszajátszás, cache-kulcs, ablakelőkészítés, előnézet, metrikák, bizonyítékexport. Egyetlen szabály kikapcsolása önmagában nem elegendő.
6. Rögzíts S4 nélküli referenciakimeneteket a már létező S0–S3 módokkal, azonos inputok, profil és paraméterek mellett. A STRAND-04 15 benchmark-esetéből ahol elérhető, használd a mentett bizonyítékokat.
7. Ha a jelenlegi kód vagy repository állapota eltér a dokumentációtól, rögzítsd az eltérést. Ne feltételezz nem létező API-kat. Csak valódi blokkoló előfeltétel esetén állj meg; a többi esetben a felmérés után folytasd az implementációt.

## 3. Hatókör: geometria marad változatlan

A STRAND-05 **sorrendi szabadságfokot** ad, nem új réteggeometriát.

Megőrzendő az eredeti feldolgozott STL, rétegtérkép, szeletelési mód, keresztmetszet, eredeti kontúr- és infillpálya, rétegmagasság, szélesség, anyageloszlás és extrúziós térfogat. Az S3-ban már alkalmazott szakaszolási pontok és meglévő engedélyezett belépési/irányjelöltek maradjanak használhatók. A kiválasztott pálya iránya és a meglévő, engedélyezett alternatívák változhatnak, de az előírt anyaglefedés nem.

- Az ADAPT automatikus javításait és a robusztus geometriai feldolgozást ne kapcsold ki és ne írd újra.
- A rétegmagasság 0,05–0,30 mm között később változtatható tervezési változó; ebben a feladatban a bemeneti rétegterv szerinti tényleges értékeket használd, ne optimalizáld újra őket, és ne feltételezz állandó osztásközt.
- Ne módosíts rétegsíkot, STL-geometriát, infill arányt, tájolást, talpat vagy segédtámaszt csak azért, hogy az S4 sikeresnek tűnjön.
- Az új görbült, nem síkbeli vagy szimultán döntéssel lerakott szálgeometria STRAND-06. Új, minősítetlen S2X/TILT-lerakást ne fogadj el.
- Nem engedélyezett virtuális alátámasztás, fizikai korlátok lazítása, a gépmodell átírása vagy ütközési toleranciák önkényes megváltoztatása.

A GATE-0 részeként készíts rövid, fejlesztés nélküli geometriai ellenőrzést a korábban problémás SNAKES, EiffelTower_fixed, guinlet_flat_bottom, Baby_Yoda, DNA-small, Hairy_Lion, molingov6 és az elérhető korábban javított kontrollmodelleken (pl. BE-body, sanding_stick, art_vase_3). Ahol a modell és a korábbi beállítások elérhetők, használd ugyanazt a profilt/rétegvastagságot és az eredeti geometriai javításokat. Külön mérd a hibás/nem igazolt rétegeket, kontúr- és pályalefedést, a hiányzó fizikai támaszt és az első sikertelen lépést. A geometriai hibás réteget ne jelentsd sorrendi kudarcnak. A nem hozzáférhető modelleket vagy nem összehasonlítható paramétereket jelöld. Ne kezdj külön ADAPT-fejlesztésbe; a fennmaradó geometriai akadályokat jelentésben rögzítsd. Geometriailag hibás/nem igazolt teljes modell ne legyen COMPLIANT.

## 4. Többrétegű építési állapot (GATE-I)

A STRAND-04 BuildState, check_step, apply_step és simulate struktúráját bővítsd; ne hozz létre független, gyengébb szimulátort.

Minden építési elemhez legyen egyértelmű, stabil azonosító és a meglévő rekordokból származtatott:
- geometriai rétegindex, rétegmagasság, rétegsík vagy koordinátatranszformáció;
- sziget-, szál- és szakaszazonosító, szülőszál és szakaszindex;
- kerület/kitöltés típus és már létező irányalternatívák;
- anyaggeometria és térfogat;
- kötelező sorrendi függőségek, potenciális helyi támaszforrások;
- belépési/kilépési állapot és engedélyezett géppóz.

A BuildState adott keresési ágán tartsa nyilván:
- minden réteg ténylegesen lerakott elemeit, az egész szál vs. darabok reprezentációját;
- az összes eddig ténylegesen lerakott anyagot közös, helyesen transzformált koordinátarendszerben, rétegcímkékkel;
- a függőben lévő és jelöltként vizsgálható szakaszokat;
- a legalsó még nem teljesen befejezett réteget (frontier), a legmagasabb érintett rétegszintet és a kettő különbségét;
- aktív szigetek helyi előrehaladását, anélkül, hogy az eltérő rétegek szigetazonosítóit automatikusan azonosnak tekintenéd;
- az utolsó kilépési helyet, orientációt, gépállapotot és a következő mozgás költségét befolyásoló szükséges előzményeket.

Elágazások, összeolvadások és újonnan megjelenő szigetek esetén geometriai kapcsolatokkal vagy a meglévő strandgráf kapcsolataival határozd meg a függőségeket. A puszta azonos szigetsorszám vagy kétdimenziós vetületi átfedés nem jelent bizonyított fizikai támaszt.

### 4.1. Korlátozott rétegablak

Vezess be konfigurálható, determinisztikus előreépítési korlátot (javasolt név: layer_lookahead). Ha f a legkorábbi befejezetlen geometriai réteg indexe, a jelöltek rétegindexe az [f, f + W] tartományba eshet. Üres rétegek és teljesen lezárt rétegek ne akadályozzák a frontier előrehaladását. W a rétegelőretekintési korlát, nem támaszfeltétel.

- W=0: a réteghatárt nem lépi át; az S3 szabályvilágának kontrollja.
- W=1: első kísérleti beállítás, egy következő geometriai réteg megnyitása.
- W=2: összehasonlítás, ha erőforrás és modell lehetővé teszi.
- Opcionálisan legyen külön fizikai magasságkorlát mm-ben, ha a jelenlegi koordinátakeretben egyértelműen definiálható. Ne keverd össze a rétegindexet, a világ Z (pozitív lefelé) és a modell lokális építési magasságát.

A W=1 kezdeti mérési feltevés (ASSUMED), nem felhasználó által jóváhagyott fizikai határ. Ne épüljön a gépprofilba. A nagyobb W nem írhatja felül a támasz-, ütközés- és kinematikai ellenőrzést. Soha ne ugorj át nem feldolgozott geometriai réteget csak azért, mert az nem igazolt vagy hibás.

### 4.2. Helyi függőségek

Az S3 globális LAYER_BOUNDARY szabályát kizárólag az S4 esetén cseréld a következő feltételekre:
1. A jelölt a megengedett rétegablakban található.
2. A meglévő valódi, kötelező függőségei teljesülnek. Kizárólag az azonosított, globális rétegzárásból származó mesterséges éleket lazítsd; a többi kötelező függőséget tartsd meg.
3. A szál egészben vagy darabokkal szerepel (ONE_REPRESENTATION_PER_STRAND); a darab-indexsorrend és a folytatható szálillesztés érvényes.
4. A saját kerületek után következő kitöltés meglévő szabálya megmarad, ahol valódi előfeltétel. Távoli sziget teljes kitöltése nem lehet automatikus előfeltétele a következő réteg független, igazoltan támasztott másik szakaszának.
5. Az aktuálisan lerakott anyaggal végzett teljes fizikai ellenőrzés COMPLIANT.

A szabály nem engedélyezi a később lerakandó anyag előrehozott figyelembevételét a támaszvizsgálatban.

## 5. Ellenőrzés és többrétegű visszajátszás

A meglévő check_step/apply_step párt terjeszd ki úgy, hogy a tényleges előrehaladás több rétegben is helyes legyen.

Minden jelöltnél külön ellenőrizd:
- a lerakás kezdőpontjának és teljes szálhosszának fizikai támaszát az aktuális anyag alapján;
- az érvényes támaszátfedési, cantilever-, bridge- és unsupported-start korlátokat változatlanul;
- az új pálya és a már lerakott összes anyag (az előreépített magasabb szakaszok is) geometriai kapcsolatát;
- a fúvóka megengedett lerakási érintkezését, az extruderfej/híd/asztal és a modell ismert ütközési geometriáját;
- a teljes E=0 átmenetet, nem csupán a végpontjait, az aktuális gépprofil és kinematikai korlátok mellett;
- az aktuátorhatárokat, orientációt, gépállapotot és rétegek közötti oda-vissza mozgás megengedhetőségét.

Példa: A sziget magasabb rétegét már megépítettük. A B sziget alacsonyabb szakaszához történő visszatéréskor az A teljes addigi geometriája ütközési akadály. Nem elegendő csak a B aktuális vagy alatta lévő rétegét vizsgálni.

Ablakos futásnál az ablakon kívüli alsó anyag csak dokumentált, igazolt előállítási állapotból vagy külön feltételezett diagnosztikai prefixből vehető át. Az utóbbi nem teljes STL-re bizonyított terv. A teljes modell futásában a tárgyasztalról, az aktuális gépprofil szerinti kezdőállapotból kell indulni. A már meglévő anyag és a célpályák előre kiszámított geometriája mindig külön adat legyen. Az ablakon belüli még meg nem épített anyagot tilos előre megépítettként kezelni.

A kiválasztott S4 tervet az adaptív motor közös, kiterjesztett, teljes simulate visszajátszási útjával ellenőrizd az eredeti kiindulási állapotból. A keresés közbeni siker önmagában nem bizonyíték. A solver és a visszajátszás kimenete legyen összevethető. A korábbi S0–S3 módokban a globális réteghatár és az eredeti ellenőrzés maradjon érvényes.

Csak COMPLIANT lépés bővíthető. NOT_PROVEN és REJECTED nem válhat elfogadott tervvé. Ha a gépgeometria hiányos vagy az ellenőrző modell nem alkalmas a többrétegű ütközés megítélésére, jelöld NOT_PROVEN-ként; ne szimulálj bizonyítást hiányzó adattal.

## 6. Dinamikus keresés és teljesítmény (GATE-II)

Használd újra az S3 gördülő előretekintéses, korlátos beam search algoritmusát (vagy a közvetlenül közösre bontható elemeit). A S4-ben az adott állapotból valamennyi megnyitott réteg helyileg jelölhető eleme közül válassz.

- A jelöltekbe kerülhessen egész szál és meglévő folytatható darab, a reprezentációs szabályok mellett.
- Elsődleges feltétel a teljes lefedés és igazolt végrehajthatóság.
- Az olcsó előszűrés nem helyettesíti a teljes fizikai ellenőrzést. A jelenleg nem támasztott jelölt később újra vizsgálható, ha az anyagállapot relevánsan megváltozott.
- Használd a PERF-02 egzakt cache-eket, de vizsgáld felül a kulcsokat. Rétegindex vagy azonos lerakott elemek halmaza önmagában nem elegendő, ha eltér az anyaggeometria, irány, megközelítési állapot, géppóz, releváns mozgáselőzmény vagy érvényes függőség.
- A keresési állapotok összevonása csak igazoltan ekvivalens jövőbeli ellenőrzések és költségállapot esetén megengedett. Heurisztikus dominancia ne legyen lehetetlenségi bizonyíték.
- Maradjon megszakítható és reprodukálható. Használj állapot-, jelölt-, mélység-, visszalépési és kibontási korlátot. A STRAND-04 NORMAL (candidates=5, beam=3, depth=4, backtrack=3, max_expansions=4000, max_states=20000) használható kezdeti összehasonlításnak, nem garantáltan optimális S4-határnak.
- Mérd W=1 és W=2, valamint W=0 kontroll esetét; szükség esetén külön, előre dokumentált nagyobb kerettel ismételd meg a keret miatt elhalt eseteket. Ne növeld korlátlanul az erőforrásigényt. Nagy modellen csak korlátos keresés; pontos teljes keresés kizárólag kis tesztesetnél.
- A rangsor ne csak XY-távolságot vagy a szigetváltások számát vegye figyelembe. Használja az elérhető valós gépmodell szerinti E=0 átmenet, teljes aktuátormozgás, asztalbillentés, lassítás/gyorsítás és várakozás időbecslését, a számítási költség dokumentálásával.
- A heurisztikus rangsor eredményét a teljes visszajátszás total_s értékével és a meglévő Pareto-értékeléssel vesd össze. A szigorú fizikai feltételek nem pontozható preferenciák.

Őrizd meg a STRAND-04 keresési státuszainak jelentését:
- FOUND: teljes, visszajátszva COMPLIANT terv.
- NO_PLAN_BUDGET / NO_PLAN_BACKTRACK: a keresés nem talált tervet a kereteken belül; nem lehetetlenségi bizonyítás.
- PROVEN_INFEASIBLE: csak a pontosan definiált szabályok és véges jelöltterület teljes, hiánytalan ellenőrzésével igazolható. Ha van levágott, nem igazolt vagy nem vizsgált alternatíva, ne állíts általános lehetetlenséget. A támasz monotonitását nem tekintjük bizonyítottnak.

Sikertelen S4 esetén a meglévő, bizonyítottan megfelelő S0–S3 terv megtartható, ha ugyanazon inputra és kezdőállapotra teljes visszajátszása COMPLIANT. Fallback külön néven és státuszban szerepeljen, ne számítson S4-találatnak. Az S3-mal azonos sorrend ne legyen új S4-találat.

## 7. Modellhiba-osztályozás

Az új rendszer különítse el legalább az alábbi okokat (a meglévő kód szerinti azonosítókat használhatod, ha jelentésük azonos):
- GEOMETRY_INVALID / GEOMETRY_NOT_PROVEN — probléma az STL feldolgozása, metszet vagy kontúr előállítása során;
- ORDER_DEPENDENT — aktuális anyagállapot miatt elutasított, de más sorrenddel lehetségesnek tűnő lépés;
- MISSING_PHYSICAL_SUPPORT — a vizsgált lerakási/támaszmodellben hiányzó fizikai támasz; a statikus teszt nem feltétlenül teljes lehetetlenségi bizonyíték;
- MACHINE_OR_TRANSITION — gépállapot, aktuátor-, megközelítési vagy ütközési probléma;
- CROSS_LAYER_DEPENDENCY — kötelező helyi függőség nem teljesül;
- LAYER_WINDOW_LIMIT — a jelölt a megengedett előreépítési ablakon kívül esik; nem fizikai elutasítás;
- SEARCH_LIMIT / NOT_PROVEN — nem igazolt vagy keret miatt nem feltárt megoldás.

Minden első akadályhoz rögzítsd a réteget, szigetet, szálat, szakaszt, konkrét ellenőrzési okot, aktuális anyagállapot-azonosítót és a megvizsgált alternatívákat.

### 7.1. Kiemelt eset: Molingov6

Reprodukálni kell a STRAND-04 beállításait (AUTO talp, B01, 180°, robust geometria, S2_VARIABLE_TILT model, 0,2 mm, S2X/TILT jelöltek az eredeti módnak megfelelően) és a három ablakot: L0, L3–8, L5–13. A korábbi jelentésben az L8:D külső hurok támaszhiányos a vizsgált geometriában, SUPPORT_FLOATING_LOOP; a 9–13. réteg dinamikus feltárása ezen az akadályon megállt.

Vizsgáld meg külön:
1. létezik-e a változatlan pályák között olyan már alátámasztott, másik réteghez tartozó elem, amely igazoltan korábban lerakva hozzájárulhat L8:D támaszához;
2. az ilyen előreépítés függőségei és átmenetei teljesíthetők-e;
3. a magasabb anyag valóban az L8:D megfelelő fizikai támaszterében található-e a modell koordinátarendszerében, nem csak vetületben;
4. hozzáférhető-e a 9–13. réteg a ténylegesen felépített prefixből.

Ha az L8:D változatlan geometriával továbbra sem igazoltan támasztható, az S4 eredménye legyen sikertelen vagy nem igazolt. Nem kötelező megoldani ezt a modellt a STRAND-05-ben; nem szabad mesterséges támaszt létrehozni vagy átugrani az L8:D szálat. Későbbi tájolási, segédtámasz- vagy STRAND-06 fejlesztésnek jelöld, ha valóban arra van szükség. Külön, feltételezett prefixű diagnosztikai futás lehetséges, de nem teljes nyomtathatósági igazolás.

## 8. GUI és Headless integráció (GATE-III)

A meglévő adaptív szeletelőmotorban legyen választható új kísérleti stratégia és beállítható W; alapértelmezetten kikapcsolva. A meglévő S0–S3 és hagyományos szeletelés módja ne változzon. S4 ne igényeljen külön szimulációs alkalmazást vagy új ablakrendszert.

Javasolt CLI (illeszd a meglévő argumentumokhoz): --adaptive-strand-scheduling --adaptive-s4 on --adaptive-s4-lookahead 1. Az S4 kikapcsolt állapotában a kapcsolófüggő paramétereket a jelenlegi CLI konvenció szerint validáld. S4 ne legyen összekeverve S3-mal, a két stratégia külön összehasonlítható. GUI és headless azonos backend, azonos effektív paraméterek és azonos terv/digest.

A GUI meglévő adaptív előnézetében mutasd:
- a globális építési lépéssorszámot K;
- a pálya geometriai rétegindexét L;
- sziget és szakasz azonosítóját;
- ténylegesen megépített, még függő elemeket és megnyitott rétegeket;
- az előreépített magasabb szakaszokat és az alacsonyabb réteghez való visszatérést;
- átmeneteket, elutasítási okot és összehasonlítható metrikákat a meglévő előnézeti/diagnosztikai eszközökben.

Különösen fontos: a globális építési sorrend nem rendezhető vissza automatikusan rétegindex szerint a renderelés vagy exportált bizonyíték során. Az előnézet a valós BuildState/replay adatokat mutassa, ne illusztrációt.

Az S4 továbbra is csak előnézeti/szimulációs mód. Gyártási G-code export, gépi parancs, valós nyomtatás tilos ebben a feladatban. A hagyományos export viselkedése ne romoljon; kikapcsolt S4 ne módosítsa a korábbi paraméterhash-eket és tartalmi digesteket.

## 9. Tesztek (GATE-IV)

Célzott, determinisztikus teszteket írj a meglévő runner, child-protokoll és test_id_registry szabályok szerint. Tesztek ne függenek külső, nem regisztrált first-party moduloktól. Új azonosítókat a ténylegesen következő szabad ID-k alapján csak PENDING állapotban adj hozzá. A #69–71 jóváhagyását ne módosítsd.

| Teszt | Kötelező ellenőrzés |
|---|---|
| T1: W=0 kontroll | Nincs rétegváltás a réteg befejezése előtt. A S3 szabálytere és a réteghatár egyezése. |
| T2: Két torony, 2–3 réteg | Legalább egy valós motorral igazolt teljes sorrendben A felső rétege a B alsó befejezése előtt épül meg. Minden anyag pontosan egyszer. |
| T3: Részleges kerület / kitöltés | A felső szakasz csak saját tényleges, szükséges alsó anyaga után indul. A hiányzó támasz esetét utasítsa el. |
| T4: Három sziget / több hurok | Megmarad a belső/külső kerület, darabsorrend, helyi infill-függőség és térfogat. |
| T5: Elágazás és összeolvadás | Rétegek közötti szigetazonosság nem tételezhető fel; csak igazolt kapcsolatokkal építhet. |
| T6: Lebegő kontroll | A még meg nem épített felső/alsó anyag nem számíthat támasznak. Nem adhat hamis COMPLIANT eredményt. |
| T7: Utólagos ütközés | A magasabbra előreépített torony ütközést okoz az alacsonyabb réteghez visszatérő fejnek. A teljes átmenet vizsgálja és utasítsa el a rossz sorrendet; ha van, találjon igazolt alternatívát. |
| T8: Kihagyás, duplikáció, hibás gráf | Hiányos vagy kétszeres anyaglerakás, egész+darab kettősség, ciklikus vagy nem teljesített függőség elutasítása. |
| T9: Cache és koordináták | Az eltérő többrétegű anyagállapot ne adjon hibás cache-találatot; azonos állapot cached/uncached eredménye egyezzen. Eltérő rétegosztás és orientációs koordinátakeret tesztje. |
| T10: Pontos keresési referencia | Kis, legalább két réteget tartalmazó véges példa összes érvényes sorrendjének független enumerációja és teljes simulate ellenőrzése. A pontos S4 az elfogadott halmazt és Pareto-frontot helyesen adja, legyen legalább egy elfogadott és egy elutasított sorrend. |
| T11: Keresési korlátok | Keretkimerülés, visszalépés, megszakítás, fallback, determinisztikus holtverseny-feloldás, hibás paraméter. Korlátkimerülés nem bizonyítás. |
| T12: Ablakok és teljes modell | Diagnosztikai prefix külön jelölése, nem legitim felhasználása elutasítva; teljes többrétegű egyszerű STL elejétől végéig. |
| T13: GUI / Headless | S4 on/off, W paraméter, azonos digest, tényleges globális sorrend visszajátszása, új bizonyítékfájlok, gyártási export megtagadása. |
| T14: Regresszió | S4 nélkül az S0–S3 referenciakimenetek bitazonosak a STRAND-04 bázissal, kivéve előre dokumentált nem szemantikus futási metaadatokat. |

Minden elfogadott teljes tervnél ellenőrzendő: 100% előírt pályalefedés; nulla duplikáció; eredeti anyagtérfogat a meglévő tolerancián belül; minden lépés, támasz, átmenet és kinematikai vizsgálat megfelel; visszajátszás COMPLIANT; az input geometriája és alapparaméterei változatlanok.

A kísérleti, szintetikus példákon kívül legalább a következő valós modell/eset mérését végezd el, ha rendelkezésre áll: SNAKES 115/122/300/480 körüli ablakok és több egymást követő réteg; tubes, branching, floating, vase, spiral; molingov6 fenti ablakai. Lehetőség szerint a STRAND-04 15 esetét reprodukáld. Mérj legalább egy valódi, kezelhető méretű teljes STL-t (nem csak kiválasztott réteget). A geometriai előszűrés miatt kizárt esetet külön jelöld, ne hagyd el csendben.

A napi fejlesztési ciklusban célzottan az érintett pipeline, gép- és GUI teszteket futtasd, a PERF-02 gyorsításokkal. A teljes 6 csomagos regresszió a lezárási jelölt végleges forrás-pillanatképén, a tesztregiszterrel egyeztetve fusson, 0 kihagyás/0 hiba követelménnyel. A korábbi 1906 egyedi teszt megmaradását és az új tesztek számát mutasd ki. Ha a teljes futás nem lehetséges, jelezd BLOCKED/PARTIAL állapotként, ne jelents végleges lezárást.

## 10. Összehasonlító mérőrendszer

Ugyanazt az STL-t, feldolgozott geometriát, gépprofilt, tájolást, talpat, rétegsíkokat, rétegmagasságokat, kerületeket, infillt, előírt anyagot, ablakot és kiindulási állapotot használd S0, S3, S4(W=0/1/2), valamint a már elérhető további stratégiák összehasonlításában.

Gyűjtsd legalább:
- megfelelőségi státusz, első akadály és hibakategória;
- új, visszajátszott és valóban réteghatárt átlépő sorrendek száma;
- megépített pályahossz és anyagtérfogat aránya, kihagyás, duplikáció, térfogateltérés;
- teljes becsült idő, extrúziós idő, E=0 átmenetidő, asztalmozgás ideje, csuklóvárakozás, gyorsítás/lassítás;
- fej XY teljes és E=0 útja, Z1/Z2/Z3 aktuátorok útja, legnagyobb sebességek (ha a modell rendelkezik velük), döntési szög és orientációváltozás;
- minimális ellenőrzött gép- és munkadarabhézag, támasz és átmeneti megfelelőség;
- szigetváltások, megszakítások, geometriai rétegek közötti váltások, alacsonyabb rétegbe visszatérések;
- maximális tényleges előreépítési rétegkülönbség és értelmezhető esetben fizikai magasságkülönbség, nyitott rétegek száma;
- keresés ideje, teljes számítási idő, csúcsmemória, állapotszám, kibontások, cache hit/miss, fallback, korlátkimerülés;
- minden bemenet és beállítás azonosítója, digest, ismétlések és determinisztikusság.

A teljesítménymérés különítse el a számítási és a becsült nyomtatási időt. A kiválasztott reprezentatív eseteket legalább háromszor futtasd azonos környezetben, medián és min–max közlésével; erőforrás- vagy időkorlát esetén dokumentáld a tényleges ismétlésszámot. A Raspberry Pi 4-en semmit ne állíts mérés nélkül. A Macen elért eredményeket ne nevezd fizikai nyomtatási igazolásnak.

A meglévő Pareto-értékelésben csak teljes, elfogadott terveket hasonlíts össze. Külön közöld az S0-hoz, az S3-hoz és a legjobb korábbi megfelelő tervhez viszonyított különbséget. Sikertelen baseline esetén a javulás elsődleges eredménye az építhetőség (ha valóban COMPLIANT); ilyenkor ne számíts nyomtatásiidő-nyereséget nem megfelelő referencia alapján.

## 11. Naplózás, tudástár és visszakereshetőség

Az új döntési bizonyíték a meglévő, verziózott kimeneti struktúrába kerüljön. Javasolt mappa: headless_results/strand_05/.

Rögzítsd a jelölt rétegét és szakaszát, frontier értékét, W-t, anyagállapot-azonosítót, függőségeket, a támaszt adó már lerakott elemeket (ahol az ellenőrző ezt megadja), előreépítési/visszatérési lépést, elutasítási okot, költséget, keresési döntést, fallback és replay státuszt. A diagnosztikai részletesség legyen kapcsolható; nagy modellen ne tarts szükségtelenül minden elutasított állapotot memóriában.

A meglévő bizonyítékformátumokat lehetőség szerint bővítsd kompatibilisen; ne írj az élő geometry_knowledge.sqlite vagy learning_db adatbázisba. A mérési rekordok később felhasználhatóak legyenek tanulási célra, de most ne változtasd meg automatikusan a tanuló rendszer szabályait vagy a termelési profilokat.

## 12. Elfogadási kapuk és eredményjelentés

A feladat eredménye akkor tekinthető implementált, integrált és tesztelt kísérleti funkciónak, ha:
- a normál adaptív backendben S4 bekapcsolható, GUI/headless eredménye egyezik;
- egy teljes, valódi ellenőrzővel visszajátszott terv demonstrálja a rétegek közötti tényleges előreépítést, majd visszatérést;
- a korábbi réteghatáros stratégiák tovább működnek; S4 kikapcsolva megőrzi a referenciakimenetet;
- a teljes anyaglefedés és fizikai ellenőrzések változatlan követelményrendszer mellett igazoltak;
- a szándékosan hibás, támaszhiányos, ütköző, hiányos és nem igazolt tervek elutasítottak;
- a keresés állapotkorlátos, megszakítható, determinisztikus, a sikertelen eseteket helyesen osztályozza;
- a mérőrendszer valós és reprodukálható összehasonlítást ad;
- a célzott és a lezárási teljes regressziós tesztek eredménye dokumentált.

A siker mércéje **nem az, hogy minden S4 terv gyorsabb vagy minden STL megépíthető**. Ha nincs számszerű előny egy megfelelő baseline-hoz képest, dokumentáld. Ha nincs egyetlen igazolt réteghatár-átlépő teljes terv sem, a funkció nem teljesíti az alapvető elfogadási feltételt; ne jelents sikeres integrációt pusztán a kapcsoló létezése alapján.

Készíts jelentést: docs/reports/STRAND-05_REPORT.md.

Kötelező tartalom:
1. tényleges báziscommit, az előfeltételek és a geometriai állapotfelmérés eredménye;
2. módosított modulok, függőségek, adatstruktúrák és új paraméterek;
3. rétegablak és helyi támasz szabályai, az ellenőrzések koordinátakerete, cache érvényességi feltételei;
4. példasorrend tényleges K/L/sziget/strand ID-kkal, ahol a rétegindex nem monoton;
5. tesztmátrix és GATE-0–IV eredmények, pontos parancsok és bizonyítékútvonalak;
6. mért geometriai és építhetőségi eredmények, baseline-hoz viszonyított mutatók, számítási/idő- és memóriaigény;
7. a molingov6 és SNAKES külön elemzése, első akadályok, mi javult sorrenddel és mihez kell geometriai változtatás;
8. nyitott problémák és döntési pontok, új regiszter-ID-k és PENDING státusz;
9. STRAND-06 előfeltételei, de ne kezdd el a következő feladatot.

Mentendő: commands.sh vagy azzal egyenértékű reprodukciós utasítások, összesített CSV/JSON, reprezentatív döntés- és visszajátszási bizonyítékok, tesztösszegzés, forráshash-lista. Ne másold szükségtelenül az STL-adatbázist, korábbi naplókat vagy teljes futási mappákat.

## 13. Lezárási szabályok

- Az audit után végezd el a tényleges implementációt, ne állj meg tervnél vagy különálló mock demonstrációnál.
- Az elkészült módosításokat mutasd be tulajdonosi ellenőrzésre, PASS/PARTIAL/BLOCKED státusszal, a fennmaradó korlátokkal.
- A STRAND-04 taget, korábbi commitokat, jóváhagyásokat, gépprofilt, egyéb felhasználói változásokat és adatbázisokat őrizd meg.
- Tesztregiszter-jóváhagyás, git stage/commit/tag/push csak a felhasználó erre vonatkozó külön döntésével és a repository szabályai szerint.
- Gyártási státusz: NOT_QUALIFIED, kísérlet: PREVIEW_ONLY, gyártási export: EXPORT_REFUSED.
- Ne indítsd el a STRAND-06-ot. A STRAND-05 a változatlan geometriai pályák több rétegen átívelő ütemezését bizonyítja; a következő feladat az eltérő/térbeli lerakás külön szabadságfokát vizsgálhatja.

**Várt végső válasz:** rövid összegzés a ténylegesen futtatott tesztekről, a sikeres és sikertelen modellekről, a legjobb S4-tervek számszerű előnyéről vagy annak hiányáról, az első geometriai/fizikai akadályokról, az erőforrásköltségről és a felhasználótól szükséges döntésekről. A kód megírása önmagában nem a feladat vége.
