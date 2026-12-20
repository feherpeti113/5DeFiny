# 5DeFiny • STRAND-05 javítás, majd 3D-s elemzőfelület

A helyi evolve-03 munkafában valósítsd meg és teszteld mindkét szakaszt a megadott sorrendben. Először a motor és az export készüljön el, majd ugyanabban a munkamenetben az integrált GUI. A GUI ne függjön attól, hogy a konkrét láncszövet teljesen megoldható-e. A valódi hibás állapotokat is be kell tudnia mutatni.

Olvasd el a helyi AGENTS.md-t, a STRAND-05 jelentést, az aktív verziót és a tesztregisztert. Rögzítsd a kiinduló commitot, profilt és munkafa-eltéréseket. A felhasználó módosításait, az eredeti exportokat és az élő tudástárat őrizd meg. Külön mérési könyvtárakba írj. Maradjon PREVIEW_ONLY, NOT_QUALIFIED és EXPORT_REFUSED. Ne pusholj, ne küldj gépi parancsot. A STRAND-06 szimultán dőlt lerakás külön feladat.

## A • STRAND-05-FIX-01

### 1. Reprodukció és első hiba

A chainmail_flowalistik_sample.stl 20261219-200046-907881 és 20261219-200414-094125 exportja azonos futás. A digest fed4348cb8be329a4a069524e014760baae26c9b88a06d77fa5d08211d7b16ad. A 0152-es napló és az exportált paraméterek alapján dolgozz. Az L0 előzmény, az L1–L8 az ablak. Robust, 0,20 mm réteg, 0,40 mm szélesség, 20% kitöltés. Az eredeti pózt, síkokat, tűréseket és támaszszabályokat őrizd meg kontrollként.

- Kezdd az export visszaolvasásával. S0 2039 lépés, 1939 lerakott, 100 elutasított, 95,140317% pályahossz-lefedés. L1–4 hibátlan, L5–8 mindegyikén 5 kontúr és 20 kitöltés esik ki. Első S0 hiba a felületen az 1158. lépés, L5:BH.r2. Öt híd hossza 5,526403–5,526413 mm. A teljes 39 stratégiás, 26 284 s-os keresést ne ismételd minden változtatásnál.
- Az eredeti szálazonosítókkal építs visszakövethető függőségi gráfot. Minden hibához rögzítsd a közvetlen okot, hiányzó előfeltételeket, geometriai bizonyítékot, érintett utódokat és az első hibás lépést. A szigetbetű rétegek között nem stabil kulcs. A megfigyelt együttállást csak javítás utáni visszajátszás alapján nevezd okozati kapcsolatnak.
- Az ismétléseket a lokális kontúr, szálirány, előző anyag, támaszszakaszok és környező akadályok alapján csoportosítsd. Egy csoportban a megoldás jelöltként újrahasználható, minden példányra külön ellenőrzéssel.

### 2. Célzott újratervezés

1. Készíts változatlan kontrollt az első hibáig, majd egyetlen ismétlődő egységre indíts olcsó próbákat. Vizsgáld a fordított haladást, eltérő varratot, alátámasztott vágási pontokat és a helyi S3/S4 sorrendet. A híd fizikai fesztávját folytonosan mérd, szakaszhatárnál ne nullázd. Valódi támasz nélkül a kettévágott híd nem válik elfogadhatóvá.
2. Ha a jelenlegi pályák nem elegendők, ténylegesen metszd újra az érintett régiót az STL-ből. Kísérleti jelöltek a 0,20 mm-es sáv két 0,10 mm-es vagy négy 0,05 mm-es részre osztásával, csak ha a profil megengedi. Ellenőrizd az átmeneti határokat, záródást, lyukakat, hézagot, dupla lerakást, rétegvastagságot és az új extrúziós térfogatot. A külső burkolatot és az egymásba fonódó elemek szabad hézagát őrizd meg. A láncszemek összeforrasztása hibás eredmény.
3. Helyben vizsgáld a dőlésirányt és -szöget a meglévő dőléstérképen, elsőként az áthidalás és túlnyúlás irányából képzett jelöltekkel. Külön naplózd a változatlan kontúrhoz választott géppózt és az új síkkal ténylegesen újraszámolt kontúrt. Kizárólag igazolt lerakási és mozgási ellenőrzéssel fogadj el tervet. A nem támogatott dőlt lerakás NOT_PROVEN. A csak kutatási jelölteket se töröld időtöbblet miatt.
4. Izolált érzékenységi próbaként értékeld az 5,0 / 5,5 / 5,6 / 6,0 mm-es hídhatárt. Ne módosítsd az aktív határt. A lazább feltétel mellett kapott eredményt ne számold javításnak. Mutasd ki, melyik korábbi hiba maradt fenn és milyen új hiba jelent meg.
5. Csak az érintett szakaszokat, függő utódokat és megváltozott akadálytereket számold újra. Változó síknál vagy póznál bővítsd az érintett tartományt. Ha a határfüggetlenség nem igazolható, számolj nagyobb tartományon. Egybefüggő utat ellenőrizz a változatlan tervből a javított részbe és vissza. Elfogadás előtt teljes ablakos visszajátszás kell az eredeti ellenőrzővel. Minden érintett elem pontosan egyszer szerepeljen. Az eredeti tervet tartsd visszaállíthatóan.

### 3. Számítási költség

- Az exportban 45 246 DIRECT és 45 246 OUTSIDE tervezés, nulla bizonyított kihagyás szerepel. Vizsgáld meg a tényleges GUI/CLI paraméterátadást, a régi beállítások migrációját és a STRAND-05 által használt átmenettervezőt. Rögzítsd a tényleges policy-t és a kihagyás elmaradásának okát. A nulla kihagyás önmagában nem bizonyít hibát.
- Az S3 és S4 külön-külön 4000 kibontásnál állt meg. Az S4 legjobb részterve 60/2284 elemig jutott. Használj lokális, fokozatos keretet az aktív elem-, kapcsolatszám és az előrelépés alapján. Legyen összesített idő-, memória- és kibontási korlát, determinisztikus tesztmód és belső ciklusbeli megszakítás. Külön jelöld a keretkimerülést, a hiányzó támaszt, a nem igazolt mozgást és a bizonyított lehetetlenséget.
- A drága S2X/TILT keresést először a hibás környezetben futtasd, a teljes kutatási mód legyen visszakapcsolható. A ki nem vizsgált lehetőség ne kapjon elutasított státuszt. Mérd a jelöltek számát, idejét és eredményét. Külön közöld a tervezési és a becsült nyomtatási időt.

### 4. A GUI adatforrása és az A szakasz tesztje

Verziózott, visszaolvasható export készüljön. Egyszer tárold a valódi 3D szálpontokat, az E=0 átmeneteket, koordinátarendszert, egységeket és transzformációkat. A lépés azonosítóval hivatkozzon rájuk. Rögzítsd a szülőszálat, eredeti réteget, helyi alréteget, szigetet, végrehajtási sorszámot, előfeltételeket, θ/φ értékeket, szálirányt, helyi vastagságot és a bizonyítottságot. Külön esemény legyen a sorrendváltás, felosztás, irányfordítás, újrametszés, vastagságváltozás, pózváltozás és térbeli geometria módosítása. A próbált, elvetett és alkalmazott változatokat különítsd el. A hiányzó adat maradjon ismeretlen.

Teszteld a láncszövet mellett a Flower Vase, SpiralEarring, snakes_122, molingov6 L8:D eseteket, egy ismétlődő egységet eltérő akadállyal és egy szándékosan lebegő kontrollt. Legyen olyan szintetikus próba, ahol a helyi újrametszés igazoltan segít, és olyan, ahol a változtatás a hézag miatt kiesik. A régi mód kikapcsolt javítással maradjon reprodukálható. Írd ki az A szakasz mérési tábláját és célzott tesztjeit a GUI-módosítások előtt.

## B • GUI-STRAND-3D-01

A meglévő adaptív előnézetet bővítsd. Az egyszerű alapnézet maradjon áttekinthető, a részletes fejlesztői nézet legyen külön nyitható. A felület a rögzített döntéseket mutassa, a nézetváltás ne indítson szeletelést.

1. Középen forgatható, nagyítható 3D nézet, felül-, oldal-, izometrikus nézet és kijelölésre fókuszálás. Mutasd a modell áttetsző héját, a már lerakott anyagot és a kiválasztott szálat. Az asztalhoz rögzített és a gépi nézet külön váltható. A gépi nézetben a valós kinematikát jelenítsd meg. Ne forgasd kétszer a modellt. A rétegek széthúzása csak jelölt nézeti nagyítás legyen, minden számérték az eredeti geometrián alapuljon.
2. Külön rétegszínek jelmagyarázattal. Megjeleníthető egy réteg, előző/aktuális/következő, tartomány vagy minden réteg. Állapotot vonalstílussal és ikonnal is jelölj. A feliratok csak kijelöléskor vagy kérésre jelenjenek meg. Kapcsolható E=0, csak hibák, csak újraszámolt részek és függőségek. Legyen ugrás az első hibára, következő hibára és a kiváltó előfeltételre.
3. Jelöld a kiválasztott szál haladási irányát, helyi rétegnormálisát és az asztaldőlés irányát eltérő nyilakkal. Írd ki a θ és φ értékét fokban, a vonatkoztatási rendszert, a rétegvastagságot és az aktív szálhoz tartozó réteget. Nulla dőlésnél az azimut legyen értelmezhetetlenként jelölve. Ne keverd a géppózt a szál térbeli lejtésével.
4. Alul két külön vezérlő legyen a geometriai réteg és az építési lépés kiválasztására. Lejátszás, szünet, léptetés, sebesség, rétegváltásra ugrás. S4 esetén mutasd, melyik felső rétegre lépett át, mi maradt alul nyitva, és mikor tért vissza. A résztervet és a tartalék sorrendet külön jelöld.
5. Jobb oldalon a „Mi változott?” panel az S0 és a választott terv különbségeit mutassa. Kérdésenként igen/nem/nincs adat és darabszám jelenjen meg a sorrend, szálfelosztás, új kontúr, vastagság, dőlés és térbeli pálya sorában. Legyen előtte/utána váltás azonos kamerával. A „Miért?” panelen legyen konkrét mérés, határ, hibakód, függőség, kipróbált alternatívák és elutasítási ok. A teljes terv és az aktuális lépés állapota egyszerre látszódjon.
6. Régi exportból csak elérhető adatokat jeleníts meg. Az üresjárati végpontokból ne találj ki extrudált kontúrt. Az új fájlokat fokozatosan töltsd be, használd újra a geometriát. Modellcsere és megszakítás után ne jelenhessen meg elavult kép. Frissítsd a gui_actions.py leltárát minden új vezérlőhöz.

## Átadás

Futtasd a regiszter szerinti érintett pipeline-teszteket, a teljes GUI-csomagot és az export-visszaolvasási teszteket. Az új azonosítók maradjanak jóváhagyásra várók. Ellenőrizd a GUI és headless azonos döntéseit, a rétegszíneket, a nyilakat ismert irányokkal, a régi exportot, a megszakítást és az S4 visszatérést. Mérd a tényleges ablak válaszkészségét és csúcsmemóriáját. Pi eredményt csak tényleges Pi-futásból adj meg.

Készíts külön docs/reports/STRAND-05-FIX-01_REPORT.md és GUI-STRAND-3D-01_REPORT.md jelentést, előtte/utána CSV-t, reprodukáló parancsokat, mintafutást, valamint három valódi GUI-képet az L5:BH.r2 hibáról, az L8 következményeiről és egy sikeres réteghatár-átlépésről. A gyorsulást csak azonos bemenet és azonos igazolási szint mellett nevezd javulásnak. Külön sorold fel a hiányzó adatokat, a nem lezárt eseteket és a következő STRAND-06-ra maradó munkát.
