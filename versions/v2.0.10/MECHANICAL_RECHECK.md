# FiveAxis v2.0.10 – Független mechanikai visszaellenőrzés

2026. november 19. · `rendrakas` · `9f81386` és a vizsgált munkafa módosításai

## Eredmény

**Mind a 8 640 állapot fizikai minősítése `NOT_VALIDATED`.** A táblázat a tesztkocka mind a 180 rácspontján lefedi a 0°, 5°, 10°, 15°, 20° és 30° dőlést nyolc irányban, 0°-tól 315°-ig. Vízszintesen az irány meghatározatlan, így a nyolc felirathoz ugyanaz a póz tartozik. Összesen 7 380 különböző rácspont-orientáció kombináció szerepel. A rács XY-ban 2 mm-es, a rétegsíkok Z = 1, 3, 5, 7 és 9 mm-nél vannak. [Állapotonkénti CSV](MECHANICAL_RECHECK.csv)

| Ellenőrzés | Eredmény |
| --- | --- |
| Szoftveres célmegoldás, rögzített fúvóka-Z = 0 | 8 640 megoldás. A parancsolt Z1/Z2/Z3 teljes tartománya −59,369…68,029 mm. |
| Független sík-, aktuátor- és merevségellenőrzés a névleges modellen | A legnagyobb normálhiba 2,39 × 10⁻¹⁴°, a Z-parancs eltérése 4,27 × 10⁻¹⁴ mm, a mereven forgatott csuklópárok távolsághibája 5,69 × 10⁻¹⁴ mm. |
| A program által kiadott csúszkaállások és állandó hosszú rudak | 7 200 `FAIL` a döntött állapotoknál. Mindhárom kiadott csúszka minden mintán 100 mm-en maradt. A névleges csuklók közötti szükséges összekötőhossz 0…16,905 mm között változott, miközben egy merev rúd hossza állandó. |
| Keretmetszet a konfigurált szimulációs geometriában | 8 640 `FAIL`. A mereven transzformált asztallap mindegyik pózban metszi mindkét keretdobozt. A független poligonmetszés eredményét a szimulátor ütközésvizsgálata is visszaadta. |

A táblázat szoftveres `PASS` értéke a célmegoldó sikeres visszatérését jelzi. A `mechanikai_minosites` a fizikai profilra vonatkozik. A keret és a rögzített csúszkák oszlopában szereplő hibák a jelenlegi névleges modell belső eredményei.

## A számítás alapja

- A ténylegesen futtatott munkafában a platform 100 × 100 mm, az aktuátorhatár −100…300 mm, a dőléshatár 45°, az XY-munkatér 0…40 mm. A három névleges Z-tengely 100 mm sugarú körön áll, a középpont (20, 20) mm, a sínirányok −90°, 30° és 150°. Megadott sínorigó híján a névleges számításhoz a középpontot vettem origónak. A vizsgált asztal- és Z-paraméterek eltérnek a régi dokumentáció kompatibilitási értékeitől. [Aktuális konfiguráció](source/core/machine/kinematics.py#L128) · [Mechanikai jegyzet](MECHANICAL_VALIDATION.md#nem-validált-konfigurációs-értékek)
- A tesztkocka és a rácspontok az aktív `calibration.py`-ból származnak. A Z-parancsot és a három csúszkakoordinátát az automatikus követésben hívott `MachineSimulator.apply_local_target()` adta. A geometriai ellenőrzés az esetenként kapott értékeket használta bemenetként, saját vektorszámítással. [Pályagenerálás](source/core/machine/calibration.py#L72) · [Célmegoldó](source/core/machine/kinematics.py#L554)
- A `qᵢ` kapott Z-parancs pozitív lefelé. A rögzített XY helyen felvett három névleges végpont `Aᵢ = (Bᵢₓ, Bᵢᵧ, −qᵢ)`. Az `(A₂ − A₁) × (A₃ − A₁)` normalizálásával számítottam a felfelé mutató normált. A kért normál és a rekonstruált normál közti szöghiba a kereszt- és skalárszorzatból adódott.
- A névleges inverz számításhoz a kért normálból ortonormált `R` bázist építettem. A modell szerinti helyi X tengely a gépi XZ síkban marad. A fix fúvókához a középpont `C_z = −(R·p_cél)_z`, a várható Z-parancs `qᵢ = (Bᵢ − C_xy)·n_xy / n_z − C_z`. A felső csukló `Jᵢ = C + R·pᵢ`, ahol `pᵢ` a névleges, vízszintes csuklópont az asztal középpontjához képest. A három eredeti csuklótávolság egyenként 173,205 mm. Az `Aᵢ` végpontok rögzített XY-ja mellett ezek a távolságok akár **26,795 mm-rel** megnyúlnának. A rögzített XY sínpontok és az asztal mereven elfordult csuklópontjai külön pontok.
- A modellbeli alsó csukló `Sᵢ(s) = Oᵢ + s·dᵢ`, ahol `Oᵢ` a sínorigó az aktuátor `−qᵢ` magasságában, `dᵢ` a sín egységvektora. A független vetület `aᵢ = (Jᵢ − Oᵢ)·dᵢ`, a legkisebb csuklótávolság `hᵢ = ‖Jᵢ − Sᵢ(aᵢ)‖`. A vetített csúszkakoordináta elmozdulása a névleges 100 mm-es vízszintes helyzethez képest legfeljebb **13,397 mm**. A legnagyobb `hᵢ` **15,622 mm**. Korlátlan sínnél is legalább ekkora rúdhossz kellene ahhoz, hogy az adott láb az adott névleges pózt elérje.
- Ismert `Lᵢ` rúdhosszal a két megoldás `sᵢ = aᵢ ± √(Lᵢ² − hᵢ²)`. Negatív gyök alatti értéknél egyik ág sem ér el a csuklóig. Valós gyökök esetén mindkettőt ellenőrizni kell a mért végállások és a szerelési ág alapján. A táblázat a fizikai zárási hibát `‖Jᵢ − Sᵢ(sᵢ)‖ − Lᵢ` formában definiálja. A vetület a legközelebbi pontot adja a végtelen sínen. A forgatáson és a csuklók távolságán alapuló feltételek módszertani háttere a NIST párhuzamos mechanizmusokon végzett vizsgálata. [Conti és mtsai, Workspace Variation of a Hexapod Machine Tool](https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=820612)
- A keretet a mereven forgatott asztallap négy sarkából képzett poligon és a két modellbeli keretdoboz 3D metszésével ellenőriztem. Vízszintes állapotban az asztallap X-tartománya −30…70 mm. A két régi keretdoboz X-tartománya −20…−2 mm és 42…60 mm. Az átfedés a munkafában mindkét oldalon fennáll. [Keretdobozok](source/core/machine/collision.py#L333)

## Hiányzó fizikai adatok

A `MechanicalGeometry.validated` hamis. A sínorigó, a két csúszkavégállás, a rúdhossz, az illesztési tűrés és a gépi forgáspont mezője üres. A három sínirány és a 100 mm-es pontsugár névleges érték. Továbbá hiányzik a sín geometriája lábanként, a csuklóközéppontok és a csuklók szögútja, a lábankénti mért rúdhossz, a Z-aktuátor nullpontja, előjele és lökete, valamint a gépkeret tényleges mérete. A névleges felső csuklópontok a 100 × 100 mm-es lap körvonalán kívülre esnek. A csatlakozó tartókarok geometriájához sincs mérés. [Profilmezők](source/core/machine/kinematics.py#L45) · [Mérési hiányok](MECHANICAL_VALIDATION.md#nem-validált-konfigurációs-értékek)

Három csuklós rúd hossza három skalárfeltételt ad a platform hat szabadságfokára, és a passzív csúszkák további ismeretlenek lehetnek. A valós kényszerrendszerhez a vezetéseket, a csuklótípust és a szerelési ágat is azonosítani kell. Egy visszamérhető referenciaállapothoz legalább három, a platformhoz rögzített, nem egy egyenesbe eső jelölő 3D koordinátája és a hozzájuk tartozó Z1/Z2/Z3 érték szükséges.

## Reprodukált szoftverhibák

| Megfigyelés | Reprodukció és ok |
| --- | --- |
| A szigorú mód elfogad hiányos profilt. | Csak `validated=True` beállítással a szigorú `forward_kinematics()` `valid=True`-t adott. A kapu a logikai jelzőt ellenőrzi. [Validálási feltétel](source/core/machine/kinematics.py#L266) |
| Valós gyökök közül a megengedett ág kieshet. | Szintetikus példa 1 mm-es rúddal, 99,5…101,5 mm határokkal és 99,7 mm-es kezdő csúszkákkal. Az automatikus megoldó a közelebbi 99 mm-es gyököt választotta, majd hibát jelzett. A 101 mm-es ág explicit megadással mindhárom lábon teljesítette a rúdhosszt. A választás a határvizsgálat előtt történik. [Csúszkaág választása](source/core/machine/kinematics.py#L332) |
| A forward ellenőrzés túllépheti a dőléshatárt. | A Z1/Z2/Z3 = [−100, 300, 300] mm állapot 69,444° mellett is `valid=True`. Az inverse ág a 45°-os limitet alkalmazza. [Forward számítás](source/core/machine/kinematics.py#L288) · [Inverse szöghatár](source/core/machine/kinematics.py#L412) |
| Megadott forgáspontnál a célmegoldó eltérő referenciákat használ. | A (20, 20, 0) mm-re rögzített referenciával a vízszintes (0, 0, 1) mm-es célra sikert jelzett. A fúvóka helyi koordinátája (0, 0, 0) lett. Az élő transzformáció Z = 0 mm-t, a forward állapot Z = −1 mm-t adott. [Referenciapont](source/core/machine/kinematics.py#L166) · [Transzformáció](source/core/machine/build_plate_transform.py#L29) |
| A sugár paraméterezése és a csúszkavisszaállítás hiányos. | A `motor_radius=80` beállítás mellett mindhárom névleges pont 100 mm-en maradt, mert a pontlista külön alapértéket kap. Szintetikus 10 mm-es rúddal, 90 mm-es kezdő csúszkákkal egy 2°-os, munkatéren kívüli cél után a gépmegoldó 90 / 89,95435 / 89,95435 mm-en hagyta a csúszkákat. A kocka követésében a hívó külön visszaállítja őket. [Pontlista](source/core/machine/kinematics.py#L128) · [Visszaállítás](source/core/machine/kinematics.py#L597) · [Kalibrációs hívó](source/core/ui/main_window.py#L824) |

A teljes tesztfuttatás eredménye 92 sikeres és 13 sikertelen a 105-ből. Az öt aktuátorral kapcsolatos gépi teszt a korábbi −20…200 mm-es Z-határok viselkedését várja. Négy ütközési és négy GUI-teszt eredményét a 100 × 100 mm-es lap és a régi keret közti metszet befolyásolja. A mozgásvizsgálat az első keretütközésnél megáll, így a várt későbbi mintákig sem jut el. A régi asztalmérettel és Z-határokkal végzett külön, folyamaton belüli összehasonlításban mind az 54 gépi és GUI-teszt lefutott sikeresen. A tényleges munkafán a 13 hibát reprodukáltam. A korábban látott 20 aktuátorhatár-hiba 45°-hoz tartozik, a most kért legnagyobb szög 30°. [Tesztfuttató](../../scripts/run_tests.py) · [Mozgásvizsgálat](source/core/machine/collision.py#L495)

## A részletes CSV olvasása

- `z_szim_*_mm` a megoldó három parancsa. `z_nevleges_*_mm` a független síkszámítás eredménye. Az összes koordináta mm-ben, az összes szög fokban szerepel.
- `csuszka_szim_*` a kiadott csúszkakoordináta és elmozdulás. `csuszka_legkozelebbi_*` a sínre vetített pont és elmozdulása a vízszintes referenciahelyzetből. Az `asztalcsuklo_*` és `csuszka_csuklo_*` mezők világkoordináták.
- `rud_minimum_*` az elérhetőség geometriai alsó korlátja. `rud_igenyelt_szim_*` a kiadott csúszkaálláson szükséges hossz, `rud_igenyelt_delta_vizszinttol_*` ennek változása a névleges vízszintes állapothoz képest. A mért rúdhosszal számított zárási hiba és a gyökök mezői adat hiányában üresek.
- A független ellenőrzések numerikus összehasonlítási küszöbe 10⁻⁸ mm. A valós gép tűrését mérési adat alapján kell megadni.

## Szögenkénti áttekintés

Minden sor 180 rácspont összesítése. A Z-oszlopok a legkisebb és legnagyobb parancsot mutatják. A Δs a sínre vetített hely elmozdulása lábanként. Az utolsó két hosszérték a három láb közül a legnagyobb.

| Dőlés | Irány | Z1 (mm) | Z2 (mm) | Z3 (mm) | Δs₁ / Δs₂ / Δs₃ (mm) | Szükséges rúdhossz (mm) | Rúdhossz alsó korlátja (mm) | Fizikai minősítés |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 0° | 0° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 45° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 90° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 135° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 180° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 225° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 270° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 0° | 315° | 1,000…9,000 | 1,000…9,000 | 1,000…9,000 | 0,000 / 0,000 / 0,000 | 0,000 | 0,000 | NOT_VALIDATED |
| 5° | 0° | 0,560…9,402 | 8,137…16,978 | −7,016…1,825 | 0,000 / −0,285 / −0,285 | 0,331 | 0,167 | NOT_VALIDATED |
| 5° | 45° | −5,806…3,396 | 8,831…18,033 | −1,884…7,318 | −0,190 / −0,355 / −0,026 | 0,427 | 0,382 | NOT_VALIDATED |
| 5° | 90° | −8,188…0,653 | 4,935…13,776 | 4,935…13,776 | −0,381 / −0,095 / −0,095 | 0,382 | 0,166 | NOT_VALIDATED |
| 5° | 135° | −5,806…3,396 | −1,884…7,318 | 8,831…18,033 | −0,190 / −0,026 / −0,355 | 0,427 | 0,382 | NOT_VALIDATED |
| 5° | 180° | 0,560…9,402 | −7,016…1,825 | 8,137…16,978 | 0,000 / −0,285 / −0,285 | 0,331 | 0,167 | NOT_VALIDATED |
| 5° | 225° | 6,566…15,768 | −8,071…1,131 | 2,644…11,846 | −0,190 / −0,355 / −0,026 | 0,427 | 0,382 | NOT_VALIDATED |
| 5° | 270° | 9,309…18,150 | −3,814…5,027 | −3,814…5,027 | −0,381 / −0,095 / −0,095 | 0,382 | 0,166 | NOT_VALIDATED |
| 5° | 315° | 6,566…15,768 | 2,644…11,846 | −8,071…1,131 | −0,190 / −0,026 / −0,355 | 0,427 | 0,382 | NOT_VALIDATED |
| 10° | 0° | 0,117…9,732 | 15,387…25,002 | −15,154…−5,539 | 0,000 / −1,139 / −1,139 | 1,336 | 0,698 | NOT_VALIDATED |
| 10° | 45° | −12,711…−2,377 | 16,789…27,123 | −4,807…5,527 | −0,757 / −1,423 / −0,108 | 1,721 | 1,545 | NOT_VALIDATED |
| 10° | 90° | −17,516…−7,901 | 8,933…18,548 | 8,933…18,548 | −1,519 / −0,380 / −0,380 | 1,543 | 0,671 | NOT_VALIDATED |
| 10° | 135° | −12,711…−2,377 | −4,807…5,527 | 16,789…27,123 | −0,757 / −0,108 / −1,423 | 1,721 | 1,545 | NOT_VALIDATED |
| 10° | 180° | 0,117…9,732 | −15,154…−5,539 | 15,387…25,002 | 0,000 / −1,139 / −1,139 | 1,336 | 0,698 | NOT_VALIDATED |
| 10° | 225° | 12,225…22,559 | −17,275…−6,941 | 4,321…14,655 | −0,757 / −1,423 / −0,108 | 1,721 | 1,545 | NOT_VALIDATED |
| 10° | 270° | 17,749…27,364 | −8,700…0,915 | −8,700…0,915 | −1,519 / −0,380 / −0,380 | 1,543 | 0,671 | NOT_VALIDATED |
| 10° | 315° | 12,225…22,559 | 4,321…14,655 | −17,275…−6,941 | −0,757 / −0,108 / −1,423 | 1,721 | 1,545 | NOT_VALIDATED |
| 15° | 0° | −0,328…9,987 | 22,877…33,193 | −23,533…−13,218 | 0,000 / −2,556 / −2,556 | 3,055 | 1,674 | NOT_VALIDATED |
| 15° | 45° | −19,811…−8,424 | 25,018…36,405 | −7,799…3,588 | −1,689 / −3,208 / −0,258 | 3,923 | 3,541 | NOT_VALIDATED |
| 15° | 90° | −27,123…−16,807 | 13,069…23,385 | 13,069…23,385 | −3,407 / −0,852 / −0,852 | 3,528 | 1,544 | NOT_VALIDATED |
| 15° | 135° | −19,811…−8,424 | −7,799…3,588 | 25,018…36,405 | −1,689 / −0,258 / −3,208 | 3,923 | 3,541 | NOT_VALIDATED |
| 15° | 180° | −0,328…9,987 | −23,533…−13,218 | 22,877…33,193 | 0,000 / −2,556 / −2,556 | 3,055 | 1,674 | NOT_VALIDATED |
| 15° | 225° | 18,083…29,470 | −26,746…−15,359 | 6,071…17,458 | −1,689 / −3,208 / −0,258 | 3,923 | 3,541 | NOT_VALIDATED |
| 15° | 270° | 26,467…36,782 | −13,726…−3,410 | −13,726…−3,410 | −3,407 / −0,852 / −0,852 | 3,528 | 1,544 | NOT_VALIDATED |
| 15° | 315° | 18,083…29,470 | 6,071…17,458 | −26,746…−15,359 | −1,689 / −0,258 / −3,208 | 3,923 | 3,541 | NOT_VALIDATED |
| 20° | 0° | −0,770…10,167 | 30,750…41,688 | −32,291…−21,353 | 0,000 / −4,523 / −4,523 | 5,558 | 3,230 | NOT_VALIDATED |
| 20° | 45° | −27,214…−14,862 | 33,679…46,031 | −10,898…1,454 | −2,969 / −5,719 / −0,499 | 7,107 | 6,457 | NOT_VALIDATED |
| 20° | 90° | −37,167…−26,230 | 17,428…28,366 | 17,428…28,366 | −6,031 / −1,508 / −1,508 | 6,418 | 2,833 | NOT_VALIDATED |
| 20° | 135° | −27,214…−14,862 | −10,898…1,454 | 33,679…46,031 | −2,969 / −0,499 / −5,719 | 7,107 | 6,457 | NOT_VALIDATED |
| 20° | 180° | −0,770…10,167 | −32,291…−21,353 | 30,750…41,688 | 0,000 / −4,523 / −4,523 | 5,558 | 3,230 | NOT_VALIDATED |
| 20° | 225° | 24,259…36,611 | −36,634…−24,282 | 7,943…20,295 | −2,969 / −5,719 / −0,499 | 7,107 | 6,457 | NOT_VALIDATED |
| 20° | 270° | 35,627…46,564 | −18,969…−8,031 | −18,969…−8,031 | −6,031 / −1,508 / −1,508 | 6,418 | 2,833 | NOT_VALIDATED |
| 20° | 315° | 24,259…36,611 | 7,943…20,295 | −36,634…−24,282 | −2,969 / −0,499 / −5,719 | 7,107 | 6,457 | NOT_VALIDATED |
| 30° | 0° | −1,634…10,294 | 48,366…60,294 | −51,634…−39,706 | 0,000 / −10,048 / −10,048 | 13,397 | 8,862 | NOT_VALIDATED |
| 30° | 45° | −43,485…−29,504 | 53,107…67,088 | −17,603…−3,622 | −6,459 / −12,965 / −1,392 | 16,905 | 15,622 | NOT_VALIDATED |
| 30° | 90° | −59,369…−47,441 | 27,234…39,162 | 27,234…39,162 | −13,397 / −3,349 / −3,349 | 15,470 | 7,735 | NOT_VALIDATED |
| 30° | 135° | −43,485…−29,504 | −17,603…−3,622 | 53,107…67,088 | −6,459 / −1,392 / −12,965 | 16,905 | 15,622 | NOT_VALIDATED |
| 30° | 180° | −1,634…10,294 | −51,634…−39,706 | 48,366…60,294 | 0,000 / −10,048 / −10,048 | 13,397 | 8,862 | NOT_VALIDATED |
| 30° | 225° | 38,164…52,146 | −58,428…−44,447 | 12,282…26,264 | −6,459 / −12,965 / −1,392 | 16,905 | 15,622 | NOT_VALIDATED |
| 30° | 270° | 56,101…68,029 | −30,501…−18,573 | −30,501…−18,573 | −13,397 / −3,349 / −3,349 | 15,470 | 7,735 | NOT_VALIDATED |
| 30° | 315° | 38,164…52,146 | 12,282…26,264 | −58,428…−44,447 | −6,459 / −1,392 / −12,965 | 16,905 | 15,622 | NOT_VALIDATED |

## Futtatási adatok

Python 3.9.6, NumPy 1.26.4, macOS x86_64. A programtesztet a projekt gyökeréből a `PYTHONDONTWRITEBYTECODE=1 .venv-dev/bin/python -B scripts/run_tests.py` paranccsal futtattam.

| Fájl | SHA-256 |
| --- | --- |
| `kinematics.py` | `7fd359efe154bdff7f31ed6f1b6b788db199c457182349d792c29f18ebed0add` |
| `build_plate_transform.py` | `67b3151b667b10b89622bd77d0f49aae706633c54c1cc52b1f66e9cc613c59ce` |
| `calibration.py` | `44e02cb30fe9e20271b9a3af48c1166244b7d198af9fdc5fa59418a0eef6f3ee` |
| `collision.py` | `b34b17ff5d0e38fec3983d68c4db89d2461ee9e49e8fdd8f881c6f29f9a6e37c` |
| `MECHANICAL_RECHECK.csv` | `a5adf85ec93dfe684fdbbaf7fa5987faf69709030356c5dfab9f9d46790fbd04` |
