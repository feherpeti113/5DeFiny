# SPHERE-FIX-01 jelentés

Állapot: **PASS** a kért változtatásra, a v2.0.11 UI-tesztekre **FAIL** (lásd lent).

## Változtatás

- Fájl: `versions/v2.0.11/source/core/machine/collision.py`
- A régi keretoszlop-modell (`_machine_structures` alapértelmezett ága) már nem ad dobozt: alapértelmezetten `()`.
- A régi, nem validált értékek megmaradtak a `LEGACY_FRAME_POST_BOUNDS_UNVALIDATED` konstansban (az eredeti 40 mm-es elrendezés), a `FRAME_GEOMETRY_STATUS = 'UNKNOWN'` jelöli a státuszt.
- Indok: a régi oszlopok a 100×100 mm-es platform belsejébe esnek, így minden pózban hamis `build_plate_machine_structure` ütközést adnak. A teszt 28/28 elérhető pózt jelölt ütközőként, mindegyik ezzel az oka.
- Visszaállítás: a `machine_structure_bounds` paraméterrel explicit dobozok adhatók meg, vagy a konstansból visszaépíthető az alapértelmezett ág. A valódi keretgeometria mérése után ezt kell cserélni.

Nem változott: CoreXY kereszthíd, fej, fűtőblokk (`heater_block`), asztal (`head_cover`), kinematika. Ellenőrzés: a fűtőblokk–anyag ütközés (`heater_block_deposited_material`) és az üres pózban nincs kontaktus.

## 100 mintás gömbteszt (azonos paraméterek)

Futtatás: `sphere_fast_calibration.py --points 100` (alapértelmezett többi paraméter).
Fájlok: `headless_results/sphere_fix01/before_*` és `after/`.

| Kategória | Előtte | Utána |
|---|---|---|
| Kinematikailag elérhetetlen | 42 | 42 |
| Dőléskorlát miatt elutasítva | 30 | 30 |
| Ütköző | **28** (mind `build_plate_machine_structure`) | **0** |
| Elérhető, ütközésmentes | 0 | 28 |
| Ellenőrizetlen | 0 | 0 |

**Nem SAFE minősítés.** A 28 ütközésmentes pont csak a gépi pózt és a fúvóka-, fűtőblokk- és asztalütközést ellenőrzi. A keretgeometria UNKNOWN, ezért teljes fizikai biztonsági minősítés nincs.

## Tesztek

| Csomag | Eredmény | Státusz |
|---|---|---|
| `versions/v2.0.11/source/core/machine` | 51/51 OK | PASS |
| `tests/` (gyökér) | 51/51 OK | PASS |
| `versions/v2.0.11/source/core/ui` | 22 teszt: 2 FAIL, 2 ERROR | FAIL (nem elemzett) |

A UI-hibák: `test_collision_stops_target_…` (FAIL), `test_test_stl_index_75_…` (FAIL), `test_main_window_applies_winner_then_slices` (ERROR, a `segment_generator` átadása a régi hiba), `test_physical_path_stops_on_unreachable_oriented_target` (ERROR: `AttributeError: 'NoneType' object has no attribute 'layer'`, a követő célpont hiányzik; a ok még nem elemzett). Az első kettőt a keretoszlop-kikapcsolás befolyásolhatja, ez nincs ellenőrizve. Ezeket külön kell átnézni.

## Megmaradt bizonytalanságok

- A keretgeometria ismeretlen; a valódi méretek mérése nélkül a keret nem ellenőrizhető.
- A UI-tesztek két hibája nincs elemezve.
- A `SAFE` státusz nincs bevezetve; a jelenlegi kimenet nem tartalmaz ilyen minősítést.
