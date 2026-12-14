# FiveAxis v2.0.10 · Mechanikai határfeltételek

## Z-aktuátorok és radiális teleszkópok

```ini
z_min_mm = -50.0
z_max_mm = 300.0
```

Mindhárom Z-aktuátor külön teljesíti a zárt tartományt. A pozitív aktuátorérték lefelé mozgatja a kocsit. A kocsicsukló világkoordinátája `(xᵢ, yᵢ, −qᵢ)`, ahol `(xᵢ, yᵢ)` rögzített. A hívó szűkebb üzemi tartományt adhat meg a szimulátorban, a fizikai tartományon kívüli parancsokat a megoldó elutasítja.

A három radiális tengely az asztal síkjában, az asztalhoz rögzített irányban fut. A konfigurált `rail_angles_deg` névleges értéke −90°, 30°, 150°. Az asztalközépponttól a kocsi felé mért radiális koordináta pozitív. A teleszkóp a kocsiból az asztal közepe felé mutat. Belső csatlakozási sugara a `platform_attachment_radii_mm` mezőben adható meg T1, T2, T3 sorrendben. Gyári mérés híján az alapmodell mindhárom belső csatlakozási pontot a közös origóba helyezi. A teleszkóphossz a belső és a külső csatlakozási pont távolsága. A belső csatlakozás elérése vagy átlépése a radiális ág elvesztését jelenti.

A tengelyirányú hosszváltozás szabad. A megoldó az irányt, a síkbeli zárást és a pozitív radiális ágat ellenőrzi. A régi profilban tárolt hossz- és úthatárok nem vesznek részt a számításban. A gömbcsuklóknak nincs szimulált szögkitérési határuk.

## Forward és inverz megoldás

A `forward_kinematics()` a három kocsicsuklóra illeszti az asztal síkját, és megkeresi azt a középpontot és teljes térbeli orientációt, amelyben mindhárom kocsi a megfelelő asztali radiális félegyenesre esik. Az eredmény tartalmazza a passzív XY-eltolódást adó `reference_point_world` koordinátát, az asztal `basis` bázisát és a vetített helyi X tengely `yaw_deg` irányszögét. A `rotation_deg` a normál vízszintes vetületének iránya, vagyis a dőlésirány. A `slider_positions` a három kiszámított kocsisugár.

Az `inverse_kinematics()` bemenete az asztalközéppont világ-Z koordinátája, a dőlés és a dőlésirány. A dőlés meghatározza a három kocsi viszonylagos magasságát. Az asztal síkbeli zárásából adódik a passzív középpont és az elfordulás. A megoldó ezután együtt tolja a három kocsit a kért középmagasságra és ellenőrzi az egyedi Z-határokat. Az esetleg megadott csúszkakoordinátáknak a megoldott pozíciókkal kell egyezniük. Ugyanezt a pózt használja az asztaltranszformáció, a lokális célpont számítása és az ütközésvizsgálat.

## Fizikai minősítés és ütközésvizsgálat

A névleges modell 100 mm-es kocsisugarat és 100 × 100 mm-es asztalt használ. Az asztali sínirányok, a belső szerelési pontok, a kocsicsuklók helye és a Z-nullpontok fizikai mérése továbbra is nyitott. Minden geometriai póz fizikai minősítése `NOT_VALIDATED`. A `require_validated_mechanics=True` beállítás fizikai validálást igényel, ezért az aktuális profil elutasítja ezt a módot. [Szerelési mérések](FA-08-RAIL-REFERENCE-FRAME.md)

A `CollisionWorld` a kinematikailag elérhető pózokon a meglévő ütközési geometriát ellenőrzi. A rögzített gépkeret, a fej, az STL és a lerakott anyag érintkezése az ütközési jelentésbe kerül. Az elérhetetlen végpont vagy köztes minta külön kinematikai hibát ad.
