# Aktív architektúra — v2.0.12

```text
main.py ─ VERSION → versions/v2.0.12/source (önálló core csomag)
  ↓
core/ui/main_window.py (MainWindow)
  ├── bal oldalsáv: gépprofil (core/machine/machine_profiles), Klipper-összevetés,
  │   headless futások (headless_panel), tengelytábla, Haladó: STL-import/-méret, GUI-kockateszt
  ├── QuadWorkspace (core/ui/quad_workspace.py) – 1 + 3 (alap) / 2 × 2, nézetcsere kattintással
  │   ├── slice3d / uv / xy  ← ReferencePlanePreview vásznai
  │   └── machine            ← MachineViewer (viewport_gl, CPU-tartalék: viewport)
  └── jobb oldalsáv: ReferencePlanePreview (core/ui/reference_plane_preview.py) vezérlői
        ├── core/slicing/reference_plane_slicing.py   (36 sík / 72 irány, metszet)
        └── core/slicing/reference_layer_sequence.py  (S0 / S1 / S2 rétegsorozat, validálás)

core/machine:  kinematika, gépprofil, ütközés, motion_5d (02.7.6B), kalibráció
core/learning: tanulási adatbázis, evolve_path (02A), evolve_layer_travel (02B)
core/slicer.py, core/path.py, core/mesh_io.py, core/runtime_log.py: közös modulok
  (kalibrációs kocka, STL-betöltés, futási napló)
```

A v2.0.12-ből kikerült a régi síkszeletelés / pályakövetés felülete, a klasszikus
gépnézet és az önálló előnézet-ablak; a lenti ábra a v2.0.11 állapotát rögzíti.

---

## Előzmény: architektúra — v2.0.11

```text
STL mesh
  ↓
normalize_mesh_to_bed() / analyze_mesh()
  ↓
generate_planar_segments()
  ├── external_perimeter (narancssárga)
  └── infill (zöld)
  ↓
ToolpathFollower / FollowTarget
  ↓
MachineSimulator
  ├── CoreXYGantry (400×400 mm XY munkatér)
  ├── TriPointBed (Z1/Z2/Z3, merev 400×400 mm-es asztal)
  │   ├── MechanicalGeometry (radiális sín, csúszka, gömbcsukló paraméterek)
  │   ├── forward_kinematics() / inverse_kinematics()
  │   └── KinematicState (közös állapot a megjelenítőhöz és ütközéshez)
  ├── BuildPlateTransform (explicit gépi referencia-pont)
  ├── CollisionWorld (lerakott anyag / jövőbeli STL / gépszerkezet)
  └── InvertedCupHead (fix Z-szintű vizualizáció)
```

A gyökérben lévő `main.py` a `VERSION` által kijelölt aktív
PySide6 felületet indítja. A v2.0.6 állapot külön mentett pillanatképként
megmaradt a `versions/v2.0.6/` könyvtárban.

Az automatikus követés két réteget különít el: a slicer geometriai célpontot
ad, a `MachineSimulator` pedig ezt a merev asztal és a három Z-aktuátor
szimulált állapotára képezi le. Közvetlen G-code- vagy Klipper-export nincs az
aktív felületben.

```bash
.venv/bin/python main.py
```

A radiális sín–csúszka kinematika és a valós gépi végrehajtás még nincs
validálva. A hiányzó mechanikai méretek a
[`MECHANICAL_VALIDATION.md`](../versions/v2.0.11/MECHANICAL_VALIDATION.md)
fájlban szerepelnek. A rendszer kizárólag vizualizációs és geometriai
tesztelésre tekintendő.

## Forrásfák és importútvonalak

A gyökér `main.py` a `versions/v2.0.11/source` könyvtárat a Python
keresési út elejére illeszti. Az ottani `core/__init__.py` a gyökér
`core` könyvtárat hozzáadja a csomag keresési útjához, így közösen
használhatók a szeletelő és a gépszimulátor moduljai. Az importálási
sorrend megfigyelhető viselkedés, lásd a hibajegyzéket.

| Modul vagy belépési pont | Felelősség és kapcsolat |
| --- | --- |
| `main.py`, aktív `source/main.py` | Qt alkalmazásindítás. A gyökérbeli belépési pont futási naplót is nyit. |
| `core/mesh_io.py` | STL-betöltés és ellenőrzés Trimesh segítségével. A GUI-munkaszál és a CLI is használja. |
| `core/slicer.py`, `core/path.py` | NumPy-alapú síkmetszet, kontúr, infill és orientáció. A `path` adja a pont-, szegmens- és szigetmodellt, valamint a CSV-exportot. |
| Aktív `machine/kinematics.py`, `build_plate_transform.py` | CoreXY, merev hárompontos ágy és a szimulációs állapot. A közös transzformációt a megjelenítő és az ütközésvizsgálat használja. |
| Aktív `machine/path_follower.py`, `collision.py` | Pályacélok és orientációk előállítása, illetve konzervatív ütközésjelentés az asztal, az anyag és a gépszerkezet alapján. |
| Aktív `machine/klipper.py` | Szöveges konfigurációs váz segédfüggvénye. A grafikus szimulátor indítási útvonalán kívül áll. |
| `fiveaxis_headless.py` | Naplózott kalibrációs pontok újraszámolása és önálló ötdimenziós mintavétel az aktív gépmodellel. |
| Aktív `ui/main_window.py`, `model_jobs.py` | Felületi állapot, CSV-lejátszás, szimulációs időzítés, háttérben végzett STL-import, szeletelés és kalibráció. |
| Aktív `ui/render_geometry.py`, `viewport.py`, `viewport_gl.py` | A megjelenítési geometria előkészítése, CPU-s Matplotlib és GPU-s PyQtGraph/OpenGL backend. |
| `core/runtime_log.py`, a két `export_source.py` | Futási események és forráscsomagolás. Az aktív exportáló a közös modulokat külön listáról emeli be. |
| Gyökér `core/ui/` | Korábbi Matplotlib nézet; a gyökérszintű csomaghoz tartozik. |

A `versions/v2.0.6`–`v2.0.10` visszaállítási állapotok külön
`source` fákat és helyi teszteket tartalmaznak. A korábbi `fiveaxis_work`
munkamappa (v0.1–v2.0.1 prototípusok, korábbi szerkesztőfelület, korabeli
útvonal-, G-code- és gépmodellmodulok, saját importgyökérrel) már nem része a
munkakönyvtárnak: a `baseline-v2.0.10` git tag őrzi, a visszaállítás módját a
[verziójegyzék](../versions/README.md#archivált-anyagok) írja le. A
forrásleltár és a szintaktikai ellenőrzés minden meglévő Python-fájlra
kiterjedt, az egységes tesztfuttató hatóköre a gyökér és az aktív verzió.
