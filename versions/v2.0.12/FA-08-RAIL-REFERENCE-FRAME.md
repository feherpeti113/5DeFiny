# FA-08 · A radiális sínek gépi referenciarendszere

**Fizikai mérésekre vár.** A szimulátor a három fix XY-helyű kocsicsuklót az asztallal együtt mozgó radiális tengelyekre illeszti. A csuklók és az asztal transzformációja közös megoldott referenciát használ. A névleges csatlakozási méretek fizikai ellenőrzése az FA-03 kalibráció része. [Hibajegyzék](../../docs/BACKLOG.md) · [Aktív mechanikai modell](MECHANICAL_VALIDATION.md)

## A korábbi modell megfigyelései

A `MechanicalGeometry` három XY irányt és egy közös XY sínorigót kezel. Ha az origó hiányzik, a számítás a névleges Z-tengelyek súlypontját használja. Az alsó gömbcsukló XY-koordinátája az origóból a sínirány mentén felmért csúszkakoordináta, a Z-koordinátája `−aktuátor`. A modell így közös metszéspontú, vízszintes síneket, valamint zérus Z-eltolású alsó csuklókat feltételez. A felső csuklók helyi XY-koordinátáit ugyanezekből a névleges Z-tengelypontokból képezi. A külön sínorigók, a szerelési eltolások és a független felső csuklópontok gépi adatai ezzel a reprezentációval nem adhatók meg. Ezek befolyásolják, hogy a szimuláció milyen csúszkakoordinátát és teleszkóphosszt számít. [Kinematikai modell](source/core/machine/kinematics.py#L46)

A megadott asztalreferencia Z-koordinátájának használata is eltér a csuklók transzformációja és a forward állapot között. A felső csuklók transzformációja a konfigurált Z-t használja, miközben a forward állapot ugyanazon XY fölött az aktuátorokból számolt síkmagasságot adja vissza. [Asztaltranszformáció](source/core/machine/build_plate_transform.py#L29) · [Korábbi reprodukció](../v2.0.10/MECHANICAL_RECHECK.md#reprodukált-szoftverhibák)

## Kontrollreprodukció

A `versions/v2.0.12/source` könyvtárból, NumPy-t tartalmazó Python-környezetben futtatható.

```python
from core.machine.kinematics import MechanicalGeometry, TriPointBed

bed = TriPointBed(mechanical_geometry=MechanicalGeometry(
    rail_origin_xy=(25.0, 30.0),
    rotation_reference_world=(20.0, 20.0, 0.0),
))
state = bed.forward_kinematics(motors=[12.0, 12.0, 12.0])
print(state.reference_point_world.round(6).tolist())
print(state.platform_joints_world[:, 2].round(6).tolist())
print(state.slider_joints_world[0].round(6).tolist())
print(state.spherical_joint_distances.round(6).tolist())
```

Az aktív modell referenciapontja `[20.0, 20.0, -12.0]` mm, mindhárom belső csukló Z-koordinátája `−12.0` mm. Az első kocsicsukló `[20.0, -80.0, -12.0]` mm, a teleszkóphosszak `[100.0, 100.0, 100.0]` mm. A régi modell ugyanitt 0 mm-re helyezte a belső csuklókat és eltolta a kocsicsukló XY-koordinátáját.

## Elfogadási feltételek

- A három asztali radiális tengely iránya, a belső csuklók sugara, a kocsicsuklók XY-koordinátája és a Z-aktuátorok nullpontja mérhető gépi referenciához kötve dokumentált.
- Az előre- és az inverz számítás egyező csuklókoordinátáit mért referenciahelyzetekkel és dokumentált tűrésekkel is ellenőrizni kell. A jelenlegi szimuláció minősítése `NOT_VALIDATED`.
