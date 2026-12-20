# PERF-02 – Talpfelület kiválasztása, szálképzés és adaptív keresés

**Teljes, javított Codex-feladat • 5DeFiny v2.0.12**  
Ez az egyetlen végrehajtandó utasítás felváltja a korábbi PERF-02 feladatot és a GUI-kiegészítést.

A tulajdonos a SpiralEarring modellen felismerte, hogy az asztalon a csúcsára állított helyzetben jelenik meg a talpa helyett. Elsőként ezt az elhelyezést javítsd, majd vizsgáld meg, maradt-e szálképzési vagy alátámasztási hiba. A javasolt javítást valósítsd meg a helyi projektben, teszteld és dokumentáld.

A 5DeFiny helyi, STRAND-03-at tartalmazó munkafájában valósítsd meg és teszteld a következő módosításokat. A cél a Raspberry Pi 4 számítási és memóriaigényének csökkentése. A PERF-01 alapmérés ennek a feladatnak az első része. A dinamikus sorrendkeresés későbbi feladat.

## 1. Kiindulás és jóváhagyás

- Olvasd el a helyi AGENTS.md-t, a STRAND-03 riportot és a tesztregisztert. Ellenőrizd az ágat, a munkafa eltéréseit és a három érintett modul azonosságát a trial_20261217/summary.json alapján. Őrizd meg a helyi változtatásokat és az eredeti bizonyítékokat.
- A tulajdonos elfogadta a STRAND-03 #63–65 bejegyzéseit. Azonosítás után a helyi eljárás szerint vezesd át a jóváhagyást kizárólag a megfelelő három bejegyzésen. Eltérés esetén jelentsd, a többi független munkát folytasd. A PERF-02 új tesztjeire ez nem vonatkozik.
- Elfogadott kísérleti értékek az 1 mm emelés, 5 mm külső kerülő, 4 mm legkisebb szakasz, 0,25–0,75 vágási arány, 3 szigetsorrend és 6 alternatíva. A gépprofil és a fizikai korlátok változatlanok. Maradjon PREVIEW_ONLY, NOT_QUALIFIED és EXPORT_REFUSED.
- A lezáráshoz futtasd a teljes regiszter szerinti regressziót a STRAND-03 állapotán. Különítsd el az előzetes hibákat. Hiányos futást ne minősíts teljesnek. A PERF-02 módosításait és méréseit külön dokumentáld.

## 2. PERF-01 alapmérés és az eredeti állapot megőrzése

Mérd meg a változatlan motort a kilenc eredeti rétegablakon. Az eredeti Intel Mac futás 132,039 s, ebből 26,806 s az S2X két esete. Ez viszonyítási adat. A 82,3% a gépellenőrzés gyorsítótárára vonatkozik.

Őrizd meg a scripts/strand_03_trial.py eredeti esetenkénti S2X-beállításait. A headless_results/strand_03/gui_exports/ három külön GUI-futását az eredeti result.json paramétereivel reprodukáld. Ezek az 1–3. réteget vizsgálták a 0. réteg előzményével, robust módban, 1,0 méretaránnyal, evaluate_deviated=true mellett. Az S2_VARIABLE_TILT rétegsorozat és az S2X szálstratégia külön beállítás. Mentsd a tényleges síknormálokat is.

| GUI-export | Modell | Teljes adaptív idő | Szálmodell | Kiinduló eredmény |
|---|---|---:|---:|---|
| 20261217-185739-644649 | definy test snakes | 7,289 s | 0,670 s | 4/5 megfelelő, S2X nem igazolt |
| 20261217-190146-565909 | flower-vase | 25,860 s | 3,023 s | 11/11 első hiba L1:A |
| 20261217-192815-176624 | SpiralEarring | 656,192 s | 655,535 s | 11/11 első hiba L2:A |

A két hibás modell első elutasítási oka SUPPORT_FLOATING_LOOP. A modellazonosságot az exportált ujjlenyomatok alapján ellenőrizd. Az eredeti STL-eket ne írd felül. Ha valamelyik hiányzik, készíts reprodukálható szintetikus kontrollt és a valódi esetet jelöld ellenőrizetlennek.

## 3. Talpfelület és kezdeti elhelyezés

A modell asztalhoz viszonyított kezdeti tájolását a szeletelés előtt válaszd ki. Az asztal nyomtatás közbeni dőlése ettől független. A talp helyreállításához ne módosíts gépprofilt, tengelyhatárt vagy dőlési korlátot.

1. Kövesd végig az STL betöltésétől a GUI és a headless bemenetéig a tengelykonverziót, forgatást, központosítást, asztalra illesztést és az első metszetet. Mutasd ki, melyik lépésben kerül a modell a csúcsára. A gép világkoordinátájában +Z lefelé mutat. A modell saját koordinátáit a meglévő transzformációkon keresztül kezeld.
2. Az adaptív és SUPPORTFREE folyamatban kézi rögzítés hiányában javasolj automatikusan stabil talpat. Legyen választható eredeti helyzet és kézzel kijelölt talpfelület is. A rögzített kézi döntés elsőbbséget élvez. Hibás kézi helyzetet indoklással jelezz. Változatlan hagyományos futásnál új opció nélkül maradjon a régi elhelyezés.
3. Az eredeti póz mellett vizsgáld az összefüggő, közel egy síkba eső felületcsoportokat és az ellentétes véget is. A csoportosítás alapja a geometria legyen, hogy a háromszögelés sűrűsége ne döntse el a választást. Használd a projekt tűréseit, dokumentáld az új feltételezéseket.
4. Merev forgatással és eltolással illeszd a jelöltet az asztalra. Zárd ki az asztalon áthatoló vagy munkatéren kívüli pózokat. Mérd a tényleges érintkezési területet a lyukak levonásával, a támaszpoligont és a tömegközéppont vetületének peremtávolságát, ha a háló ezt lehetővé teszi. A tömör, homogén modellből számolt stabilitást jelöld becslésnek. Üreges, gyűrű alakú talpat is kezelj.
5. Olcsó előszűrés után a legígéretesebb jelölteknél vizsgáld az első nyomtatható szálakat, a korai alátámasztást és a várható segédanyagigényt. Ne futtass minden pózra teljes szeletelést. A SUPPORTFREE rangsorában első az igazolt építhetőség, majd a kisebb támaszigény. Az időveszteség önmagában ne zárjon ki előnyös pózt. A nagy oldalfelület önmagában nem igazolja a tervezett talpat. Bizonytalan választásnál mutasd az alternatívákat és engedd a talp kijelölését.
6. A GUI-előnézet, a szeletelő és a batch_slice.py ugyanazt a kiválasztott transzformációt alkalmazza pontosan egyszer. Mentsd a döntés eredetét, a mátrixot, érintkezési adatokat, elutasításokat és a kiválasztás okát. Új tájoláskor érvénytelenítsd az érintett metszet-, támasz- és pályaadatokat.

## 4. Döntő ellenőrzés a SpiralEarring modellen

| Futás | Elhelyezés | Mit bizonyít? |
|---|---|---|
| A | Eredeti, csúcson | Reprodukálható-e a korábbi hiba? |
| B | Kézzel igazolt talpon | Mit változtat önmagában a tájolás? |
| C | Automatikusan választott talpon | Megtalálja-e a program az igazolt vagy azzal egyenértékű talpat? |

Az A/B/C próbák között a kezdeti pózon kívül minden beállítást tarts azonosan. Készíts azonos nézetű előnézetet és 0–3. rétegképeket az asztalsíkkal. Ellenőrizd a méret- és térfogatmegőrzést, a tényleges felfekvést és az első nyomtatható réteget. Szimmetrikus talpnál az azonos felfekvést vizsgáld. Ha B működik, de C hibás, javítsd a talpkiválasztást. Ha B is hibás, folytasd az alábbi vizsgálatot. Az eredeti hibát csak reprodukált és ellenőrzött eredménnyel minősítsd javítottnak.

## 5. Alátámasztás és szálképzés

- A SpiralEarring és a Flower Vase esetén rétegenként rögzítsd a metszet területét, az eltolt kontúrokat, a szigetek és szálak számát, a kiesési okokat, az előzményből átvett anyagot, a mért átfedést és a küszöböt. A vázánál önállóan ellenőrizd a talpat. A két azonos hibakódnak eltérő oka lehet.
- A SpiralEarring eredeti 1. rétegén nulla sziget szerepelt. A két LOOP_TOO_SHORT jelzés a felosztásra vonatkozik. Kövesd a szálat az STL-metszettől a támaszvizsgálatig. Hasonlítsd össze a 0-ról indított és a 0. réteget előzményként használó számítást azonos fizikai rétegen. Ellenőrizd az indexelést, a vékony falak elvesztését és az asztalkontaktust. Ne támassz alá automatikusan egy magasabban kezdődő hurkot. Ne vezess be virtuális támaszt és ne lazíts küszöböt.
- A Snakes egyszigetes kontrollján külön jelöld a nulla szigetváltású, egyenértékű sorrendeket. A Pareto-tagság önmagában nem bizonyít váltakozási előnyt.

## 6. Teljesítmény és GUI

A csúcsra állított eset maradjon külön teljesítményteszt. A kedvezőbb talpra forgatás miatti időváltozást különítsd el az algoritmus gyorsításától. Mindkét rögzített pózon hasonlítsd össze a gyorsítás előtti és utáni kódot.

Profilozd a szálmodell építését, a kontúronkénti él- és csúcsszámot, az offsetképzést, metszésvizsgálatot és a perimeter_offset.py _winding hívásszámát és idejét. A napló veremképe nyom, az okot méréssel azonosítsd. Optimalizáld a legdrágább ismételt műveletet, majd ellenőrizd a lyukakat, kontúrtopológiát, szálakat és térfogatot.

A slicer_runtime_0148.log teljes munkamenetében 45 elakadást mértek, a leghosszabb 34,8 s volt. Külön mérd az adaptív szakaszt. Tartsd válaszkészen a GUI-t, legyen megszakítható a számítás, modellváltás után ne jelenhessen meg elavult eredmény. Vizsgáld a háttérmunka CPU- és memóriaköltségét a Pi szempontjából is.

## 7. Dőléskeresés, útvonalak és gyorsítótár

1. A hagyományos mód maradjon alapból változatlan. Az adaptív módot külön lehet bekapcsolni. Azon belül őrizd meg a STRAND-03 dőlésvizsgálatát és a kifejezett felhasználói beállítást. A GUI-ban és a batch_slice.py-ban közös paraméterrel legyen külön be- és kikapcsolható az S2X és TILT. A korábbi általános kikapcsolási előírás érvénytelen. A kapcsoló hatását naplózd, kikapcsolt állapotban a kizárólag kutatási előkészítést is hagyd ki.
2. Azonos elhelyezéssel mérd a két állapotot. Külön értékeld a tervezési időt, a becsült nyomtatási időt, a megépíthetőséget és a segédanyagigényt. Hiányzó támaszmodellt jelölj nem mért adatként. A lassabb tervet pusztán idő alapján ne vesd el. A dőlt lerakás bizonyítatlan marad, az S2X nem jogosít gyártási exportra.
3. A strand_transitions.py tervezőben először a DIRECT útvonalat ellenőrizd végig. REJECTED vagy UNRESOLVED esetén vizsgáld az elérhető OUTSIDE alternatívát. Elfogadott DIRECT mellett csak akkor hagyd el az OUTSIDE számítását, ha konzervatív alsó korlát és a tényleges kiválasztási szabály bizonyítja, hogy nem nyerhet. Figyelj a holtversenyre, a tűrésekre és a további célokra. Bizonytalan esetben értékeld mindkettőt. Legyen teljes keresésű referenciaüzem. A kihagyás okát külön naplózd, ne számítsd elutasításnak. A korábbi 1014 lassabb kerülő önmagában nem bizonyíték.
4. Mérd fel a meglévő gyorsítótárakat. Elsőként a bizonyíthatóan azonos, drága részszámításokat használd újra futáson belül, korlátos LRU tárral és kikapcsolható referenciaúttal. A kulcs tartalmazzon minden releváns bemenetet, köztük a gép és profil ujjlenyomatát, a dinamikát, aktuális pózokat, mozgásokat, orientációkat, útvonalat, paramétereket, tűréseket és az érintett lerakott anyag pontos állapotát. A kezdő és végszakasz azonosítója önmagában kevés. Bizonytalan azonosságnál számolj újra. Kerüld a teljes geometria másolását és a módosítható eredmények megosztását. Ne írj az élő tudástárba.
5. Mérd külön a találatokat, újraszámításokat, kiszorításokat, csúcsmemóriát, kulcsképzés idejét, DIRECT és OUTSIDE próbákat, igazolt kihagyásokat, nyertes kerülőket és a megoldatlan átmeneteket.

## 8. Tesztek, elfogadás és átadás

- Adj célzott tesztet a csúcsán álló, fejjel lefelé betöltött, gyűrűs talpú, kézzel rögzített, újraháromszögelt és ténylegesen lebegő kontrollokra. Ellenőrizd az ismételt betöltés és a GUI–headless elhelyezés azonosságát. A lebegő kontroll rögzített helyzetben maradjon elutasított.
- A kilenc eredeti referenciaablakot rögzített eredeti elhelyezésben mérd. Az új tájolású próbákat külön táblában közöld.

- Ugyanazon gépen és bemeneten hasonlítsd össze az eredeti beállítást, csak az S2X kikapcsolását, majd külön a feltételes keresést és a gyorsítótárat, végül együtt a kettőt. Azonos S2X-beállítással mérd a gyorsítás hatását. Legalább három ismétlés mediánját és tartományát közöld. A tervezési időt különítsd el a becsült nyomtatási időtől. Mac és Pi eredményt külön közölj, csak tényleges mérés alapján.
- Az eredeti esetenkénti S2X-beállítás mellett ellenőrizd a 74 tervet, 56 megfelelő, 16 lebegés miatt elutasított, 2 nem igazolt. Az S1 nyolc megfelelő ablakból hétben egyezett az S0-val. Az alapmódban az azonos megmaradó stratégiákat párosítva hasonlítsd össze. Az elfogadás, kiválasztott pálya, fizikai igazolás, térfogat, lefedés és Pareto-front egyezzen a megfelelő teljes keresésű referenciával. Az időmérés és a kihagyott jelöltek diagnosztikája eltérhet.
- Célzott esetek legyenek a DIRECT hibája melletti sikeres OUTSIDE, két sikertelen út, szoros döntetlen, változó lerakott anyag azonos végpontokkal, megváltozott gépprofil azonos névvel, tárkiszorítás, GUI és headless egyezés, valamint a hagyományos mód bájtszintű változatlansága. A két S2X eset maradjon kutatási státuszban. Ne lazíts ellenőrzést a gyorsulásért.
- Futtasd a módosított és közvetlenül érintett teszteket a helyi futtatóval. A STRAND-03 előzetes regresszióját ne tüntesd fel a módosított verzió eredményeként. Ha nincs mérhető előny, dokumentáld és hagyd kikapcsolva a veszteséges optimalizálást.
- Kimenetként készíts docs/reports/PERF-02_REPORT.md riportot, headless_results/perf_02/ alatt összehasonlító CSV-t, géppel olvasható mérési adatokat és reprodukálható parancsokat. Sorold fel a módosított fájlokat, a nyitott kérdéseket és a ténylegesen lefutott teszteket. Add át a talpválasztás előtte–utána képeit, az A/B/C mérési táblát, az első hibás réteg bizonyítékait, a profilozás eredményét és a tényleges GUI- és CLI-használatot. Ne pusholj és ne indíts gépi nyomtatást.
