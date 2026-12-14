# FiveAxis v2.0.12 · Mechanikai határfeltételek

## XY munkatér és Z-tengelyek

A fej X és Y irányban egyaránt 0…400 mm között mozoghat. A megadott
méretet a vízszintes nyomtatási felület méreteként is használjuk. A felület
középpontja gépi koordinátában `(200, 200, 0)`, a helyi X és Y iránya ebben
a pózban párhuzamos a gépi X és Y tengellyel.

| Tengely | Gépi X (mm) | Gépi Y (mm) |
| --- | ---: | ---: |
| Z1 | −8 | 80 |
| Z2 | 416 | 80 |
| Z3 | 200 | 420 |

A tengelytávolság Z1–Z2 között 424,000 mm, Z1–Z3 között 398,577 mm,
Z2–Z3 között 402,810 mm. A síkbeli teleszkóptengelyek osztása 120°.
Vízszintesen a sugarak metszéspontja X = 201,231 mm és Y = 202,383 mm. A
nyomtatási felület középpontját e ponthoz rögzített eltolással számoljuk, így
döntéskor a felület, a munkadarab és a mozgáspálya együtt fordul.

## Z-aktuátorok és radiális teleszkópok

```ini
z_min_mm = -50.0
z_max_mm = 300.0
```

Mindhárom Z-aktuátor külön teljesíti a zárt tartományt. A pozitív aktuátorérték lefelé mozgatja a kocsit. A kocsicsukló világkoordinátája `(xᵢ, yᵢ, −qᵢ)`, ahol `(xᵢ, yᵢ)` rögzített. A hívó szűkebb üzemi tartományt adhat meg a szimulátorban, a fizikai tartományon kívüli parancsokat a megoldó elutasítja.

A három radiális tengely az asztal síkjában, az asztalhoz rögzített irányban fut. A `rail_angles_deg` értékei −90°, 30°, 150° a rudazat saját koordinátáiban. A sínek metszéspontjától a kocsi felé mért radiális koordináta pozitív. Belső csatlakozási sugara a `platform_attachment_radii_mm` mezőben adható meg T1, T2, T3 sorrendben. A modell mindhárom belső csatlakozási pontot a közös metszéspontba helyezi. A teleszkóphossz a belső és a külső csatlakozási pont távolsága. A belső csatlakozás elérése vagy átlépése a radiális ág elvesztését jelenti.

A tengelyirányú hosszváltozás szabad. A megoldó az irányt, a síkbeli zárást és a pozitív radiális ágat ellenőrzi. A régi profilban tárolt hossz- és úthatárok nem vesznek részt a számításban. A gömbcsuklóknak nincs szimulált szögkitérési határuk.

## Forward és inverz megoldás

A `forward_kinematics()` a három kocsicsuklóra illeszti az asztal síkját, és megkeresi a radiális rudazat térbeli pózát. A `reference_point_world` és a `basis` a nyomtatási felület középpontját és bázisát tartalmazza. A `yaw_deg` a vetített helyi X tengely irányszöge. A `rotation_deg` a normál vízszintes vetületének iránya, vagyis a dőlésirány. A `slider_positions` a három kiszámított távolság a sínek metszéspontjától.

Az `inverse_kinematics()` bemenete az asztalközéppont világ-Z koordinátája, a dőlés és a dőlésirány. A dőlés meghatározza a három kocsi viszonylagos magasságát. Az asztal síkbeli zárásából adódik a passzív középpont és az elfordulás. A megoldó ezután együtt tolja a három kocsit a kért középmagasságra és ellenőrzi az egyedi Z-határokat. Az esetleg megadott csúszkakoordinátáknak a megoldott pozíciókkal kell egyezniük. Ugyanezt a pózt használja az asztaltranszformáció, a lokális célpont számítása és az ütközésvizsgálat.

## Fizikai minősítés és ütközésvizsgálat

A gépprofil a megadott Z-tengelyhelyeket és XY munkateret használja. A belső szerelési pontok, a Z-nullpontok, a tényleges löketek és a váz geometriája még ellenőrzendő. Minden geometriai póz fizikai minősítése `NOT_VALIDATED`. A `require_validated_mechanics=True` beállítás fizikai validálást igényel, ezért az aktuális profil elutasítja ezt a módot. [Szerelési mérések](FA-08-RAIL-REFERENCE-FRAME.md)

A `CollisionWorld` a kinematikailag elérhető pózokon a meglévő ütközési geometriát ellenőrzi. A rögzített gépkeret, a fej, az STL és a lerakott anyag érintkezése az ütközési jelentésbe kerül. Az elérhetetlen végpont vagy köztes minta külön kinematikai hibát ad.
