# FiveAxis Slicer v2.0.10 · Kinematikai tesztjelentés

## Mechanikai határfeltételek véglegesítése

2026. november 19. · Python 3.9.6 · névleges szimulációs geometria

A 33 kinematikai teszt átment. Ezek ellenőrzik a három aktuátor −50 és 300 mm-es végpontját és a közvetlenül határon kívül eső értékek elutasítását, a fix XY-kocsicsuklókat, az asztal passzív elmozdulását és yaw-ját, a pozitív radiális zárást, valamint a kinematikai hiba és az ütközés külön kezelését. Az egyik teszt egy ismert térbeli pózból generálja a kocsikoordinátákat. Egy másik 50°-os elérhető pózt ellenőriz. [Tesztek](source/core/machine/test_kinematics.py)

| Ellenőrzés | Eredmény |
| --- | --- |
| Dőlés 0–30°, dőlésirány 0–360°, 1°-os rács, asztalközéppont Z = −90 mm | 11 191 sikeres póz. Legnagyobb XY-eltolódás 7,735 mm, legnagyobb abszolút yaw 4,117°. |
| 17 szint aktuátoronként a teljes −50…300 mm-es tartományban | 4 913 sikeres forward–inverse kör. Legnagyobb csuklózárási eltérés 2,15 × 10⁻¹³ mm, legnagyobb aktuátor-eltérés 3,13 × 10⁻¹³ mm. |
| A 4 913 aktuátorkombináció geometriai terjedelme | Legnagyobb dőlés 66,801°, XY-eltolódás 62,731 mm, abszolút yaw 25,695°. A névleges kocsisugarak 37,269–330,789 mm között változtak. |
| Mozgás validált végpontokkal, érvénytelen köztes geometriával | A szintetikus 110 mm-es T1 szerelési sugárnál a [15, 165, 165] és [165, 15, 15] mm állapot közötti 58. mintán a teleszkóp előjelet váltana. A megoldó külön kinematikai hibát jelzett és visszaállította a gépet. |

Minden póz fizikai minősítése `NOT_VALIDATED`. A valódi összeépítési méretekhez az FA-08 mérései és visszamért referenciapózai szükségesek. [FA-08](FA-08-RAIL-REFERENCE-FRAME.md)

```sh
.venv-dev/bin/python -E -m unittest discover -s versions/v2.0.10/source/core/machine -p test_kinematics.py -v
.venv-dev/bin/python scripts/run_tests.py
```

A teljes tesztkészletben 106 sikeres és 8 sikertelen teszt volt futási hiba nélkül. A négy ütközési és négy GUI-bukás a FIX-02 futásban is szerepelt, a konkrét tesztneveket az alábbi táblázat tartalmazza. Mind a négy GUI-eset az első mozgásmintán, az asztal és a szimulált gépkeret metszésénél áll meg (`build_plate_machine_structure`). Az aktuátorhatár öt korábbi tesztje az újonnan rögzített és ellenőrzött tartományhoz igazodik. A kézi GUI és a kalibráció alapértelmezett 45°-os teszttartománya külön beállítás. A gép kinematikai megoldója a Z-határok és a radiális zárás alapján dönt.

## Korábbi FIX-02 tesztjelentés

2026. november 19. · `rendrakas` · `4d4dbd5` és a FIX-02 módosításai · Python 3.9.6

## Inverz kinematika

A `TriPointBed.inverse_kinematics()` a kért pózból számolja a Z-aktuátorokat. A teleszkóp hossza a két világkoordinátás csuklóközéppont távolsága. T1, T2 és T3 minimuma és maximuma külön-külön megadható. Automatikus csúszkavezérlésnél az ismert hossz- és úthatárokon belül a korábbi koordinátához legközelebbi pozíciót választja. Az explicit csúszkakoordinátákat ellenőrzi. A hiányos mechanikai profillal megoldható póz minősítése `NOT_VALIDATED`. [Konfiguráció](MECHANICAL_VALIDATION.md)

A sikertelen gépi célállapot tesztje a munkatéren kívüli cél elutasítása után ellenőrzi mindhárom Z-aktuátort, a három csúszkát, a CoreXY A/B motorokat, a kocsi X/Y és a fej X/Y/Z koordinátáit. A teszt átment. [Kinematikai tesztek](source/core/machine/test_kinematics.py)

## Szögtartomány és teleszkóphossz

A teszt 1°-os lépésközzel, a végpontokkal együtt vizsgálta a 0–30° dőlést és a 0–360° dőlésirányt, −12 mm-es asztalközépponttal. A 0° és 360° azonos irány, vízszintes pózban az irány geometriailag közömbös. A független mérés a kért normált, a középpont Z-jét és a csuklópárok távolságát ellenőrizte mindkét konfiguráción.

| Szimulációs profil | Sikeres pózok | Eltérő csúszkakoordinátával megoldott pózok | Számított teleszkóphossz |
| --- | ---: | ---: | ---: |
| Névleges, mért hossz- és úthatárok nélkül | 11 191 / 11 191 | 0 | 0–17,721162 mm |
| Szintetikus, 70–130 mm csúszkaúttal és lábankénti hosszakkal | 11 191 / 11 191 | 11 105 | 5–17,721162 mm |

A szintetikus minimumok `(5, 7, 9)`, a maximumok `(18, 18.5, 19)` mm. Mindkét futás összes pózának minősítése `NOT_VALIDATED`. A legnagyobb normálvektor-eltérés 2,36 × 10⁻¹⁶, a legnagyobb Z-eltérés 1,24 × 10⁻¹⁴ mm, a két csukló távolságától mért legnagyobb hosszeltérés 3,55 × 10⁻¹⁵ mm. A három aktuátor együttes értéktartománya −45,735027…69,735027 mm.

## Tesztfutások

```sh
.venv-dev/bin/python -E -m unittest discover -s versions/v2.0.10/source/core/machine -p test_kinematics.py -v
.venv-dev/bin/python scripts/run_tests.py
.venv-dev/bin/python -m compileall -q versions/v2.0.10/source/core/machine
git diff --check
```

| Futtatás | Sikeres | Sikertelen | Futási hiba | Kilépési kód |
| --- | ---: | ---: | ---: | ---: |
| `test_kinematics.py` | 27 | 5 | 0 | 1 |
| Teljes aktív tesztkészlet | 100 | 13 | 0 | 1 |
| Teljes tesztkészlet részletezése | Pipeline 46, gép 36, render 5, GUI 13 | Gép 9, GUI 4 | 0 | |

A módosítás előtti `test_kinematics.py` futás 29 tesztből két bukást és a hiányzó attribútum miatt 65 futási hibabejegyzést adott. Az utóbbiak a részteszteket is tartalmazzák. A fordíthatóság és a `git diff --check` ellenőrzése sikeres.

### Az aktív konfigurációban sikertelen tesztek

A kinematikai tesztek a korábbi −20…200 mm-es aktuátortartományra épülnek. Az aktív szimuláció −100…300 mm-es tartománya elérhetővé teszi az elutasításra szánt célokat. Az ütközési tesztekben a 100 × 100 mm-es asztallap metszi a modell keretdobozait, ezért a mozgásvizsgálat már az első mintán megáll. A négy GUI-tesztben az útvonalkövetés a várt állapot előtt megáll. [Korábbi mechanikai visszaellenőrzés](MECHANICAL_RECHECK.md)

Mind a 13 alábbi teszt átment azzal a folyamaton belüli kontrollal, amely a korábbi −20…200 mm-es aktuátorhatárt és a 40 × 40 mm-es platformot használta. Az összesítés az aktív konfiguráció eredményét mutatja.

| Tesztfájl | Sikertelen tesztek |
| --- | --- |
| `test_kinematics.py` | `test_actuator_limit_rejection_is_atomic`<br>`test_auto_nozzle_z_preserves_requested_table_tilt`<br>`test_fixed_nozzle_z_rejects_target_that_demo_mode_can_reach`<br>`test_simulation_actuator_limits_are_minus20_to_200`<br>`test_unreachable_target_is_rejected_by_actuator_limits` |
| `test_transform_collision.py` | `test_distant_material_islands_do_not_form_one_false_aabb`<br>`test_future_stl_collision_is_separate_from_deposited_material_collision`<br>`test_motion_check_samples_actuator_and_angle_interpolation`<br>`test_nozzle_contact_is_allowed_but_head_body_contact_is_not` |
| `test_optimization_dialog.py` | `test_demo_mode_can_follow_oriented_layers_with_virtual_z`<br>`test_missing_path_orientation_uses_and_marks_explicit_default`<br>`test_physical_path_stops_on_unreachable_oriented_target`<br>`test_test_stl_index_75_reports_actuator_and_filters_false_material_collision` |

## Nyitott hibák

- **FA-08 · Sínreferencia.** A modell közös XY sínorigóból és az aktuátorértékekből számolja az alsó csuklókat. A konfigurált forgáspont Z-jét a csuklók transzformációja és a forward állapot eltérően kezeli. A hibajegy reprodukciót és lábankénti mérési követelményeket tartalmaz. [FA-08](FA-08-RAIL-REFERENCE-FRAME.md)
- **Egyedi aktuátortartomány.** Az `apply_local_target()` előbb köztes döntött állapotot állít be. Pozitív alsó aktuátorhatár mellett ez a köztes állapot már egy elérhető végpózt is meghiúsíthat. A 10…50 mm-es tartományban az inverz megoldó a vízszintes −30 mm-es pózra `[30, 30, 30]` mm-t ad, miközben a gépi célmegoldó a köztes `[0, 0, 0]` mm-t elutasítja.
- **Forward dőléshatár és motorsugár.** A forward állapotból közvetlenül beállított aktuátorokkal túlléphető a maximális dőlés. A `motor_radius` átállítása nem generál új pontkoordinátákat. [Korábbi reprodukciók](MECHANICAL_RECHECK.md#reprodukált-szoftverhibák)
