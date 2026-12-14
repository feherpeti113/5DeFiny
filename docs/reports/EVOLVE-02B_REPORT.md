# EVOLVE-02B – Rétegkontúrokhoz kötött adaptív 5D utazópálya-optimalizálás

**Állapot: PASS** (I. kapu PASS, II. kapu PASS, III. kapu PASS) · futás `ev2b-195ececa6f1c43a3` · gép `c69fab729cff2435e904` (`config-v1.2`) · 20261126T071532Z

Fizikai minősítés végig **NOT_QUALIFIED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, anyaglerakás **DEPOSITION_NOT_QUALIFIED**, munkadarab-ütközés **NOT_EVALUATED**. A terv legfeljebb `MODEL_MACHINE_VALIDATED`, soha nem `PRINT_TRAVEL_VALIDATED` / `GCODE_READY` / `SAFE`. G-code nem készült, gép nem mozdult, commit nem készült; EVOLVE-02C és PATH-POST-01 nem indult.

## 1. Összefoglaló

- A kontúr→5D leképezés **bizonyítható** (nem `BLOCKED_PATH_MAPPING`): a profil FK/IK-jával a fúvókacsúcs a munkadarab-koordinátákban legfeljebb 1.5e-13 mm, a rétegnormális és a szerszámtengely legfeljebb 5.5e-14° eltéréssel áll vissza (20 VIS-03 rétegsorozat, minden kontúrcsúcs).
- A VIS-03 S1 (20°) sorozata a kockán, hengeren, üreges testen és U-testen **minden rétegben kinematikailag elérhetetlen** (egy aktuátor 7 mm alá menne); a gömbön csak a 30. rétegtől érhető el. Ez bizonyított gépkorlát (`CONTOUR_UNREACHABLE`), nem leképezési hiba; ezek a rétegek nem kerülnek tervbe.
- 8 valós kontúrfeladat (4 alak: gömb, kocka, U-test, üreges kocka; S0, S1, S2), 3 seed, 20 és 100 jelölt/utazás: **minden legjobb és elit pálya friss, cache nélküli 02.7.6B motorral újraminősítve, minden szegmens négy tanúsítványa igaz**.
- **Javulás (fő futások, előírt seedszabály):** a közvetlen kontúr→kontúr mozgás a gépmodellben mindenhol `NO_DETECTED_VIOLATION`, és már ez a legrövidebb: 0 javult utazás a 100 jelöltes futásokban. Az eredmény pontosan `NOT_IMPROVED`, nem kitalált siker (indoklás: 6. fejezet).
- **Külön változat (RETRACT_ONLY, saját normalizáció):** a hagyományos z-hop visszahúzó seedekből az optimalizáló minden futásban javít; a teljes relatív fúvókaút 1479.9 mm → 580.3 mm (24 futás összesen). A legjobb pálya a gépmodellben érvényes, de a fúvóka a rétegsíkon halad – a munkadarab nincs modellezve, ezért ez fizikailag nem igazolt.

## 2. Forráshash-ek és read-only baseline

| Ellenőrzés | Eredmény |
|---|---|
| api_6b | OK |
| engine_sha256_equals_6b | OK |
| evolve_02a_sources_unchanged | OK |
| gantry_beam_x_span_y_travel_minus10 | OK |
| geometry_baseline | OK |
| instructions_complete | OK |
| klipper_unchanged_since_6b | OK |
| machine_fingerprint | OK |
| module_dependencies | OK |
| motion_5d_sources_unchanged | OK |
| nozzle_tip_model_z_zero | OK |
| profile_sha256 | OK |
| protected_unchanged_since_6b | OK |
| vis03_sequence_ids_reproduced | OK |
| vis03_sources_unchanged | OK |

| Fájl | SHA-256 (rövid) | Referencia |
|---|---|---|
| v1.2 profil JSON | `2247aacd4b59210a` | profil SHA |
| motion_5d motor | `36a68016ac2c15dc` | = TASK-02.7.6B |
| `scripts/evolve_02a.py` | `099359cb388e2d29` | EVOLVE-02A VERIFY: azonos |
| `scripts/evolve_02a_report.py` | `ced5d7f05c7e24c3` | EVOLVE-02A VERIFY: azonos |
| `scripts/task_02_07_06b.py` | `74069cc2e0062336` | TASK-02.7.6B VERIFY: azonos |
| `scripts/task_02_07_06b_vis_03_layers.py` | `2926c9cf16776c99` | VIS-03 SOURCE_CHANGES: azonos |
| `tests/test_reference_layer_sequence.py` | `888f42a76450cd31` | VIS-03 SOURCE_CHANGES: azonos |
| `versions/v2.0.11/source/core/learning/evolve_operators.py` | `a15abb0d8d1eba30` | EVOLVE-02A VERIFY: azonos |
| `versions/v2.0.11/source/core/learning/evolve_path.py` | `bac37b80391dd656` | EVOLVE-02A VERIFY: azonos |
| `versions/v2.0.11/source/core/learning/test_evolve_path.py` | `0254f599bcc5ef37` | EVOLVE-02A VERIFY: azonos |
| `versions/v2.0.11/source/core/machine/motion_5d.py` | `ad97992c8f179845` | TASK-02.7.6B VERIFY: azonos |
| `versions/v2.0.11/source/core/machine/motion_5d_bound.py` | `ab096f6688259ad3` | TASK-02.7.6B VERIFY: azonos |
| `versions/v2.0.11/source/core/machine/test_motion_5d.py` | `f29bad3f79a2ed52` | TASK-02.7.6B VERIFY: azonos |
| `versions/v2.0.11/source/core/slicing/__init__.py` | `32f70ba051e80fe7` | VIS-03 SOURCE_CHANGES: azonos |
| `versions/v2.0.11/source/core/slicing/reference_layer_sequence.py` | `9ebd9a10ae732d8f` | VIS-03 SOURCE_CHANGES: azonos |
| `versions/v2.0.11/source/core/slicing/reference_plane_slicing.py` | `85f85446eb333cf9` | VIS-03 SOURCE_CHANGES: azonos |
| `versions/v2.0.11/source/core/learning/evolve_layer_travel.py` (új) | `505d7562eea4f311` | EVOLVE-02B |
| `versions/v2.0.11/source/core/learning/test_evolve_layer_travel.py` (új) | `73b68ea7a8c4635a` | EVOLVE-02B |
| `scripts/evolve_02b.py` (új) | `954998066b660080` | EVOLVE-02B |

Rögzített geometria: GantryBeam axis=`x` (X-ben ível át, 420 mm), travel=`y`, head_offset -10 mm (head_y = beam_y − 10); világ +Z lefelé; Klipper nincs a döntési úton.

## 3. VIS-03 rétegstratégiák és a leképezés eredménye

| Modell / stratégia | sequence_id | Réteg geometria (OK/INVALID/UNRES) | Leképezés (rétegek) | Csúcshiba-okok | Ablak |
|---|---|---|---|---|---|
| cube/S0 | `seq-980c63f5f318` | 19/0/0 | {'MAPPED': 19} | – | [0, 1, 2, 3] |
| cube/S1 | `seq-20afe6c6ee02` | 25/0/0 | {'CONTOUR_UNREACHABLE': 25} | {'ACTUATOR_LIMIT': 187} | – |
| cube/S2 | `seq-d647b135009e` | 23/0/0 | {'CONTOUR_UNREACHABLE': 12, 'MAPPED': 11} | {'ACTUATOR_LIMIT': 87} | [0, 1, 2, 3] |
| cube/S2_CROSSING | `seq-b3d02874889b` | 0/18/0 | {'LAYER_REJECTED_GEOMETRY': 18} | {'TILT_OR_ACTUATOR_LIMIT_IN_SOLVE': 89} | – |
| cylinder/S0 | `seq-65211e8c0a33` | 24/0/0 | {'MAPPED': 24} | – | [0, 1, 2, 3] |
| cylinder/S1 | `seq-4ece93075a3e` | 30/0/0 | {'CONTOUR_UNREACHABLE': 30} | {'ACTUATOR_LIMIT': 3299} | – |
| cylinder/S2 | `seq-4c25ae3686bb` | 27/0/0 | {'CONTOUR_UNREACHABLE': 13, 'MAPPED': 14} | {'ACTUATOR_LIMIT': 1600} | [0, 1, 2, 3] |
| cylinder/S2_CROSSING | `seq-f92f0f80a952` | 0/24/0 | {'LAYER_REJECTED_GEOMETRY': 24} | {'TILT_OR_ACTUATOR_LIMIT_IN_SOLVE': 1874} | – |
| hollow/S0 | `seq-a131312c3acc` | 13/0/6 | {'LAYER_REJECTED_GEOMETRY': 6, 'MAPPED': 13} | – | [6, 7, 8, 9] |
| hollow/S1 | `seq-b5d7a8bd0803` | 25/0/0 | {'CONTOUR_UNREACHABLE': 25} | {'ACTUATOR_LIMIT': 284} | – |
| hollow/S2 | `seq-b160f2b5d4e4` | 23/0/0 | {'CONTOUR_UNREACHABLE': 12, 'MAPPED': 11} | {'ACTUATOR_LIMIT': 124} | [0, 1, 2, 3] |
| hollow/S2_CROSSING | `seq-070bf56fc850` | 0/18/0 | {'LAYER_REJECTED_GEOMETRY': 18} | {'TILT_OR_ACTUATOR_LIMIT_IN_SOLVE': 162} | – |
| multi/S0 | `seq-7ad463f90cef` | 24/0/0 | {'MAPPED': 24} | – | [4, 5, 6, 7] |
| multi/S1 | `seq-a144ea5edba9` | 33/0/0 | {'CONTOUR_UNREACHABLE': 33} | {'ACTUATOR_LIMIT': 412} | – |
| multi/S2 | `seq-930bad7e4659` | 30/0/0 | {'CONTOUR_UNREACHABLE': 13, 'MAPPED': 17} | {'ACTUATOR_LIMIT': 186} | [3, 4, 5, 6] |
| multi/S2_CROSSING | `seq-ca6a809f529d` | 0/24/0 | {'LAYER_REJECTED_GEOMETRY': 24} | {'TILT_OR_ACTUATOR_LIMIT_IN_SOLVE': 214} | – |
| sphere/S0 | `seq-86eac5d69fe3` | 49/0/0 | {'MAPPED': 49} | – | [0, 1, 2, 3] |
| sphere/S1 | `seq-baa5f6db11e8` | 49/0/0 | {'CONTOUR_UNREACHABLE': 30, 'MAPPED': 19} | {'ACTUATOR_LIMIT': 2069} | [30, 31, 32, 33] |
| sphere/S2 | `seq-5794209a75cb` | 49/0/0 | {'CONTOUR_UNREACHABLE': 13, 'MAPPED': 36} | {'ACTUATOR_LIMIT': 908} | [25, 26, 27, 28] |
| sphere/S2_CROSSING | `seq-ed82603903ca` | 0/48/0 | {'LAYER_REJECTED_GEOMETRY': 48} | {'TILT_OR_ACTUATOR_LIMIT_IN_SOLVE': 2262} | – |

- `GEOMETRY_OK` csak metszetgeometriai címke; a gyárthatóság `NOT_EVALUATED`, az anyaglerakás `DEPOSITION_NOT_QUALIFIED`. Az S2 helyi rétegtávolsága (pl. gömb {'max': 3.48638, 'min': 0.514386}) nem nyomtatási rétegvastagság.
- Az `S2_CROSSING` sorozatok minden rétege `GEOMETRY_INVALID` → tervbe nem kerül (kötelező negatív teszt, I. kapu). Az üreges kocka S0 6 `UNRESOLVED` rétege kizárva.
- Az S2_CROSSING 30°-os rétegeinél a lemez dőlése a 30°-os profilhatárba ütközik (`ORIENTATION_UNREACHABLE`).

## 4. 5D transzformáció (kontúrpont → gépállapot)

```
→ 5D mapping (MAPPING_VERSION)
-----------------------------------------------------
model frame   the mesh / VIS-03 coordinates (mm, +Z up). VIS-03 contours and
              layer planes (origin, normal) live here.
plate frame   the rigid build plate (``BuildPlateTransform`` / bed FK basis), +Z up,
              plate top at z = 0. Placement (GUI rule, ``viewport_gl._local_points``
              and README v2.0.10 "az alsó pont az asztal síkjára kerül"): plate =
              (model − (x_c, y_c, z_min)) · scale, (x_c, y_c) = model XY bounding-box
              centre, z_min = lowest model vertex, scale = 1. A pure translation, so
              plane normals are identical in both frames.
kinematic     the profile's internal frame (+Z up, nozzle tip at z = 0,
model frame   ``MachineProfile.world_to_model``); the configuration world is +Z DOWN
              (``model_to_world`` flips Z). The STL XYZ is NEVER used as X/Y/Z1/Z2/Z3.
tool axis     fixed vertical (``InvertedCupHead.tool_axis`` = +Z); the bed
              orientation is driven by Z1/Z2/Z3 only.

A layer plane with plate-frame normal n is printed with the tool perpendicular to
the layer: the plate pose R must satisfy R·n = tool axis (= +Z). For S0 this is the
level plate. The plate orientation is solved with the profile IK
(``TriPointBed.inverse_kinematics``; Newton on the requested plate normal, the
linkage's own yaw is kept), then every contour vertex p is placed under the nozzle
with the existing GUI/TASK-04 solver ``MachineSimulator.apply_local_target(p,
plate_normal, nozzle_z = tip)`` and checked by an independent FK round trip:
|Rᵀ(tip − t) − p| ≤ POS_TOL_MM and ∠(R·n, +Z) ≤ ORI_TOL_DEG.

A contour is MAPPED only if EVERY vertex maps (no actuator / workspace / beam /
tilt limit, round trip within tolerance). Unreachable contours are a proven
kinematic result (``CONTOUR_UNREACHABLE``), not a mapping failure. Anything that
makes the mapping itself undefined (no placement, non-finite / downward normal,
orientation solve not converged, round trip outside tolerance, nozzle tip not at the
model origin) is ``BLOCKED_PATH_MAPPING``.
```

Negatív példák (dokumentált): kocka S1 L0: `CONTOUR_UNREACHABLE` (Z2=-55.375 mm kívül esik a 7.0..300.0 mm határon); lefelé néző rétegnormális: `BLOCKED_PATH_MAPPING`; 35°-os réteg: `ORIENTATION_UNREACHABLE`; hiányzó elhelyezés: `BLOCKED_PATH_MAPPING: no model placement`.

## 5. Kiválasztott kontúrkapcsolatok (feladatok)

Ablak: 4 egymást követő réteg (GEOMETRY_OK, VALID párok, minden kontúr MAPPED; előny: topológiai esemény, majd legnagyobb orientációváltás). Kezdőpont-szabály: first contour of the window: vertex 0 (VIS-03 chain start); every later contour: the MAPPED vertex nearest (plate frame, euclidean) to the previous anchor, ties → lowest index; a closed contour ends at its start vertex. Sorrend: protected: layers in VIS-03 order; inside a layer the VIS-03 contour list order; every contour of layer k precedes every contour of layer k+1.

| Feladat | Rétegek | Kontúr | Utazás (INTER/INTRA) | Orientációváltás ° | Csúcsok (leképezve) |
|---|---|---|---|---|---|
| cube_S0 | [0, 1, 2, 3] | 4 | 3/0 | 0.000 | 32/32 |
| cube_S2 | [0, 1, 2, 3] | 4 | 3/0 | 3.000 | 32/32 |
| hollow_S0 | [6, 7, 8, 9] | 8 | 3/4 | 0.000 | 64/64 |
| multi_S0 | [4, 5, 6, 7] | 5 | 3/1 | 0.000 | 58/58 |
| multi_S2 | [3, 4, 5, 6] | 5 | 3/1 | 3.000 | 62/62 |
| sphere_S0 | [0, 1, 2, 3] | 4 | 3/0 | 0.000 | 256/256 |
| sphere_S1 | [30, 31, 32, 33] | 4 | 3/0 | 0.000 | 286/286 |
| sphere_S2 | [25, 26, 27, 28] | 4 | 3/0 | 3.419 | 286/286 |

## 6. Optimalizálás – valódi javulás

Az F értékek csak azonos feladat-, súly-, réteg-, motor- és profilazonosító és azonos baseline-normalizáció mellett hasonlíthatók; ezért feladatonként és utazásonként szerepelnek, a különböző normalizációjú F-eket nem vetem össze. A mm-ben mért relatív fúvókaút normalizációtól független.

| Feladat | Keret | Eredmény (3 seed) | Javult utazás | Rel. út baseline → best (mm) | Köztes pont | Idő (s) | RSS (MB) | Tárolt bájt |
|---|---|---|---|---|---|---|---|---|
| cube_S0 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [8.4853, 8.4853, 8.4853] → [8.4853, 8.4853, 8.4853] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [85.39, 84.55, 85.27] | [59.1, 59.5, 58.7] | [171352, 171338, 171339] |
| cube_S0 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [3, 3, 3] | [38.4853, 38.4853, 38.4853] → [8.4853, 8.4853, 8.4853] | [6.0, 6.0, 6.0] → [0.0, 0.0, 0.0] | [82.45, 85.47, 83.77] | [59.1, 59.3, 58.5] | [173981, 173970, 173963] |
| cube_S0 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [8.4853, 8.4853, 8.4853] → [8.4853, 8.4853, 8.4853] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [26.21, 26.26, 26.24] | [57.6, 58.0, 57.3] | [146762, 146754, 146756] |
| cube_S2 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [7.7862, 7.7862, 7.7862] → [7.7862, 7.7862, 7.7862] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [86.7, 87.77, 88.2] | [59.4, 59.2, 59.1] | [176253, 176251, 176250] |
| cube_S2 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [3, 3, 3] | [37.784, 37.784, 37.784] → [7.7862, 7.7862, 7.7862] | [6.0, 6.0, 6.0] → [0.0, 0.0, 0.0] | [91.21, 89.72, 92.44] | [57.5, 58.3, 57.5] | [179156, 179185, 179175] |
| cube_S2 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [7.7862, 7.7862, 7.7862] → [7.7862, 7.7862, 7.7862] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [26.98, 27.08, 25.99] | [56.4, 57.9, 58.2] | [151687, 151677, 151685] |
| hollow_S0 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [71.1769, 71.1769, 71.1769] → [71.1769, 71.1769, 71.1769] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [198.18, 195.19, 195.82] | [58.1, 59.2, 59.7] | [375567, 375560, 375561] |
| hollow_S0 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [7, 7, 7] | [141.1769, 141.1769, 141.1769] → [71.1769, 71.1769, 71.1769] | [14.0, 14.0, 14.0] → [0.0, 0.0, 0.0] | [191.55, 192.76, 189.37] | [59.7, 59.3, 59.2] | [381582, 381633, 381682] |
| hollow_S0 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [71.1769, 71.1769, 71.1769] → [71.1769, 71.1769, 71.1769] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [57.83, 57.92, 58.63] | [59.2, 58.2, 59.0] | [318677, 318667, 318680] |
| multi_S0 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [40.0622, 40.0622, 40.0622] → [40.0622, 40.0622, 40.0622] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [107.12, 106.83, 106.72] | [59.7, 58.5, 58.4] | [223428, 223424, 223426] |
| multi_S0 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [4, 4, 4] | [80.0622, 80.0622, 80.0622] → [40.0622, 40.0622, 40.0622] | [8.0, 8.0, 8.0] → [0.0, 0.0, 0.0] | [114.13, 112.44, 115.63] | [59.3, 59.5, 58.8] | [226740, 226813, 226925] |
| multi_S0 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [40.0622, 40.0622, 40.0622] → [40.0622, 40.0622, 40.0622] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [34.62, 33.39, 33.87] | [58.7, 58.4, 58.1] | [190652, 190646, 190649] |
| multi_S2 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [40.8011, 40.8011, 40.8011] → [40.8011, 40.8011, 40.8011] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [111.99, 112.94, 111.71] | [58.5, 58.5, 59.6] | [230327, 230330, 230324] |
| multi_S2 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [4, 4, 4] | [80.6906, 80.6906, 80.6906] → [40.8011, 40.8011, 40.8011] | [8.0, 8.0, 8.0] → [0.0, 0.0, 0.0] | [119.5, 117.78, 117.19] | [59.2, 58.6, 59.6] | [234139, 234175, 234445] |
| multi_S2 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [40.8011, 40.8011, 40.8011] → [40.8011, 40.8011, 40.8011] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [36.3, 36.97, 36.98] | [59.1, 59.1, 58.6] | [197546, 197550, 197555] |
| sphere_S0 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [15.1036, 15.1036, 15.1036] → [15.1036, 15.1036, 15.1036] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [92.79, 91.8, 90.87] | [57.5, 58.7, 57.3] | [175357, 175344, 175347] |
| sphere_S0 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [3, 3, 3] | [45.1036, 45.1036, 45.1036] → [15.1036, 15.1036, 15.1036] | [6.0, 6.0, 6.0] → [0.0, 0.0, 0.0] | [96.26, 96.68, 94.06] | [52.1, 55.7, 52.8] | [178036, 178192, 178232] |
| sphere_S0 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [15.1036, 15.1036, 15.1036] → [15.1036, 15.1036, 15.1036] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [31.32, 30.12, 30.85] | [56.7, 57.8, 55.7] | [150780, 150762, 150775] |
| sphere_S1 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [6.6122, 6.6122, 6.6122] → [6.6122, 6.6122, 6.6122] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [95.03, 95.48, 95.15] | [57.8, 56.5, 57.5] | [177880, 177882, 177875] |
| sphere_S1 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [3, 3, 3] | [36.6122, 36.6122, 36.6122] → [6.6122, 6.6122, 6.6122] | [6.0, 6.0, 6.0] → [0.0, 0.0, 0.0] | [93.55, 92.72, 94.84] | [57.9, 59.3, 58.4] | [180859, 180984, 180846] |
| sphere_S1 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [6.6122, 6.6122, 6.6122] → [6.6122, 6.6122, 6.6122] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [32.07, 32.11, 31.84] | [56.8, 58.2, 57.8] | [153046, 153052, 153050] |
| sphere_S2 | 100 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [3.3911, 3.3911, 3.3911] → [3.3911, 3.3911, 3.3911] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [93.08, 93.58, 92.48] | [58.8, 57.1, 59.0] | [177966, 177952, 177959] |
| sphere_S2 | 100|RETRACT_ONLY | {'IMPROVED': 3} | [3, 3, 3] | [33.3967, 33.3967, 33.3967] → [3.3911, 3.3911, 3.3911] | [6.0, 6.0, 6.0] → [0.0, 0.0, 0.0] | [91.49, 89.09, 90.84] | [58.8, 58.4, 59.1] | [180947, 180907, 180829] |
| sphere_S2 | 20 | {'NOT_IMPROVED': 3} | [0, 0, 0] | [3.3911, 3.3911, 3.3911] → [3.3911, 3.3911, 3.3911] | [0.0, 0.0, 0.0] → [0.0, 0.0, 0.0] | [33.02, 32.69, 32.6] | [57.1, 58.3, 57.5] | [153375, 153379, 153379] |

**Miért `NOT_IMPROVED` a fő futás?** A kontúrok közötti átmenet végpontjai egymáshoz közeli kontúrcsúcsok (zárt kontúr, legközelebbi csúcs szabály). A 02.7.6B gépmodellben a közvetlen JOINT_LINEAR_5D mozgás mindenhol hézagmentes, a seedek közül ez a legrövidebb, ezért ez a baseline-normalizáció alapja. S0-nál (vízszintes lemez) a közvetlen mozgás a lemez keretében egyenes szakasz, tehát globálisan a legrövidebb; S1/S2-nél a szomszédos rétegek 1–2°-os orientációváltása miatt a görbület elhanyagolható. Az optimalizáló így nem talál jobbat, és ezt nem állítom javulásnak.

**RETRACT_ONLY változat (külön kísérlet):** ugyanaz a validátor, de a közvetlen mozgás nem seed (csak a 5 és 15 mm-es z-hop visszahúzó seed). Az optimalizáló a visszahúzásból kiindulva visszatalál a közvetlen mozgáshoz (0 köztes pont). A legjobb pálya relatív fúvókaútja a kiinduló réteg síkja felett ~0 mm magasan halad (tájékoztató mérés) – a lerakott anyag/munkadarab nincs a validátorban, ezért ez a javulás csak a gépmodellre igaz.

Érzékenység (64/128/256 minta a legjobb és a baseline jelölten): rangsor stabil: **True**; a legjobb pálya úthosszának legnagyobb relatív változása 64→256 mintán 2.33e-06.

## 7. A három kapu

### I. kapu – szeletelés és transzformáció: **PASS**

- OK – fk_ik_round_trip
- OK – mapping_deterministic_twice
- OK – negative_crossing_unresolved_mapping
- OK – no_blocked_path_mapping
- OK – plan_ids_deterministic
- OK – print_travel_never_validated
- OK – readonly_baseline
- OK – s0_s1_have_mapped_plans
- OK – s0_s1_valid
- OK – s2_geometry_separate_from_printability
- OK – unit_tests
- OK – units_frames_z_down_beam_y

### II. kapu – valódi kontúrokhoz kötött E=0 optimalizálás: **PASS**

- OK – all_runs_exit_0
- OK – best_monotone
- OK – elite_le_16_per_travel
- OK – fresh_reverification_all_best_and_elite
- OK – ge_3_shapes_ge_2_strategies
- OK – never_print_travel_validated
- OK – no_rejected_persisted
- OK – pathir_self_check
- OK – three_seeds_per_plan
- OK – waypoints_le_12
- OK – within_limits_250_cand_20min

### III. kapu – stabilitás és átadhatóság: **PASS**

- OK – benchmark_recorded
- OK – evolve02a_6b_vis03_unchanged
- OK – full_regression_exit_0
- OK – pathir_reread_isolated
- OK – serial_equals_parallel_bytes
- OK – sigint_resume_bytes_and_refusals
- OK – verify

II. kapu: alakok ['cube', 'hollow', 'multi', 'sphere'], stratégiák ['S0', 'S1', 'S2']; eredmények {'DIRECT_AND_RETRACT|b100|NOT_IMPROVED': 24, 'DIRECT_AND_RETRACT|b20|NOT_IMPROVED': 24, 'RETRACT_ONLY|b100|IMPROVED': 24}.

## 8. Újraminősítés, determinizmus, megszakítás

- Friss, cache nélküli 02.7.6B motor (új `Motion5DEngine()` utazásonként): minden futás legjobb és elit jelöltje: **True**.
- Soros = párhuzamos (3 folyamat), multi_S0: best_plan.json / elite_index.json bájtra azonos: {'best_plan.json': True, 'elite_index.json': True}, utazásfájlok: True.
- Soros = párhuzamos (3 folyamat), sphere_S2: best_plan.json / elite_index.json bájtra azonos: {'best_plan.json': True, 'elite_index.json': True}, utazásfájlok: True.
- SIGINT a T1 utazás {'generation': 2, 'travel': 'T1'} pontján → kilépés 130; idegen gép / mesh-hash / rétegablak / súly / szabály → {'changed_rule': 3, 'changed_weight': 3, 'foreign_layer_window': 3, 'foreign_machine': 3, 'foreign_mesh_hash': 3} (3 = elutasítva), a futás érintetlen: True; folytatás után a best_plan.json és elite_index.json bájtra azonos a megszakítás nélkülivel: True.
- PathIR visszaolvasás izolált (`python -I`, más munkakönyvtár, csak standard könyvtár) olvasóval és VIS-03 újragenerálással: **True** (24 terv).

## 9. Regresszió

- VIS-03: 20 rétegsorozat újragenerálva, eltérés: 0.
- TASK-02.7.6B célzott regresszió: {'JOINT actuator (all cases)': 0, 'JOINT clearance (sliver)': 10, 'POSE actuator (pockets)': 13, 'POSE clearance (sliver)': 13, 'requalified_331 NDV': 331, 'ties CLEARANCE (both rules)': 146} = rekord (547 kiértékelés): True.
- EVOLVE-02A: a 3 feladat 20 jelöltes futása = rögzített elit/best/F-idősor: True.
- Teljes projektregresszió: gui 74 tests in 74.197s (kód 0), learning 109 tests in 47.217s (kód 0), machine 325 tests in 571.100s (kód 0), pipeline 154 tests in 91.331s (kód 0), render 6 tests in 0.188s (kód 0); forrás változatlan a futás alatt: True.
- VERIFY: PASS; más forrás nem változott: True; a 02A / 6B / VIS-03 referenciaeredmények változatlanok: True.

## 10. Teljesítmény, tárhely, RAM

| Feladat | Rétegek | Kontúr | Utazás | Leképezett csúcs | Építés (s) | Baseline-kiértékelés (s) | Szegmens/s | PathIR bájt | Python heap csúcs (MB) |
|---|---|---|---|---|---|---|---|---|---|
| sphere_S0 | 2 | 2 | 1 | 128 | 2.65 | 1.58 | 4.4 | 8534 | 1.1 |
| sphere_S0 | 4 | 4 | 3 | 256 | 4.51 | 4.96 | 4.2 | 14945 | 1.1 |
| sphere_S0 | 8 | 8 | 7 | 512 | 8.65 | 9.72 | 5.0 | 27782 | 1.1 |
| sphere_S0 | 16 | 16 | 15 | 1024 | 17.33 | 21.26 | 4.9 | 53470 | 1.1 |
| multi_S0 | 2 | 3 | 2 | 30 | 0.47 | 2.97 | 4.7 | 10758 | 0.6 |
| multi_S0 | 4 | 5 | 4 | 58 | 1.16 | 5.89 | 4.8 | 16986 | 0.7 |
| multi_S0 | 8 | 9 | 8 | 114 | 2.00 | 10.53 | 5.3 | 29446 | 0.7 |
| multi_S0 | 16 | 25 | 24 | 242 | 3.71 | 33.26 | 5.1 | 75142 | 1.1 |
| sphere_S2 | 2 | 2 | 1 | 144 | 2.58 | 1.77 | 4.0 | 9105 | 1.1 |
| sphere_S2 | 4 | 4 | 3 | 286 | 4.75 | 4.26 | 4.9 | 15910 | 1.1 |
| sphere_S2 | 8 | 8 | 7 | 524 | 8.16 | 10.01 | 4.9 | 29202 | 1.1 |

Korlátok: elit ≤ 16/utazás, köztes pont ≤ 12, szegmens-cache ≤ 4096 rekord (csak RAM), elutasítás-cache ≤ 1024 (azonosító, ok, lejárat). Kontúrpontok: nem: csak points_sha256 + kontúrazonosító + horgonypont. Legnagyobb futáskönyvtár: 381682 bájt, legnagyobb RSS: 59.7 MB. Nincs SQLite, nincs FXCB (a méret nem indokolja), nincs duplikált teljes mentés, elutasított jelöltek részletei nem tárolódnak.

## 11. Nem igazolt fizikai korlátok

- beam_end_supports_and_rails: NOT_MODELLED
- real_head_carriage: NOT_MODELLED
- heater_block_box: NOMINAL (= head box, to be confirmed)
- nozzle_workpiece_contact_zone: NOT_MODELLED (planned contact pair)
- workpiece_geometry_collision: NOT_CERTIFIED
- timed_motion_profile (speed, acceleration, jerk, step loss, sync): NOT_ESTABLISHED
- tilt 30° / actuator 7…300 mm: PROFILE_DATA (not measured)
- numeric assumptions F1 (libm ≤ 1e-15), F2 (EVAL_MARGIN 1e-9 mm): ASSUMED
- munkadarab / lerakott anyag mint ütköző test: NOT_EVALUATED (a 02.7.6B-ben nincs ilyen test; a terv ezért legfeljebb MODEL_MACHINE_VALIDATED)
- anyaglerakás, rétegvastagság, extrudálás (E), túlnyúlás: DEPOSITION_NOT_QUALIFIED / NOT_EVALUATED
- a kontúrnyomtatás közbeni (E > 0) mozgás nincs ellenőrizve; csak a horgonyállapotok és a köztük levő E = 0 utazások
- hiányzó gépalkatrész-geometria: frame_posts, telescope_1, telescope_2, telescope_3, z_carriage_1, z_carriage_2, z_carriage_3
- az STL-elhelyezés a GUI szabálya (bbox XY-közép, legalsó pont az asztalon, skála 1); más elhelyezés új leképezést igényel

## 12. PATH-POST-01 előfeltételei

1. Munkadarab- és lerakottanyag-test a validátorban (rétegenként növekvő geometria) – enélkül a közvetlen kontúr→kontúr utazás a nyomtatott rétegen halad.
2. A kontúrnyomtatás (E > 0) szegmenseinek 5D ellenőrzése és az extrudálás, rétegvastagság minősítése (a VIS-03 lépés nem rétegvastagság).
3. Időzített mozgásprofil (sebesség, gyorsulás, jerk, szinkron) és vezérlő-végrehajtás.
4. A 7 hiányzó gépalkatrész geometriája; a 30°/7–300 mm profiladat mérése.
5. Az S1/S2 stratégiák elérhetőségi korlátja (aktuátor-minimum) a szeletelési tervezésben; a PathIR → vezérlő-specifikus kimenet csak ezek után, külön engedéllyel.

## 13. Kimenetek

- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/PREFLIGHT.json` (90674 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/PATH_MAPPING.json` (689454 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/layer_travel_summary.json` (328120 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/regression.json` (4591 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/benchmark.json` (20030 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/verification.json` (27070 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/best_plan.json` (156222 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/elite_index.json` (67505 bájt)
- `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/EVOLVE-02B_REPORT.md`
- futáskönyvtárak: `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/plans/p2b-*` (utazásonként BASELINE, run_config, checkpoint, elite, best, travel_verification); kapuk: `headless_results/evolve_02b/c69fab729cff2435e904/ev2b-195ececa6f1c43a3/gates`; összes méret: 17197344 bájt


## 14. A III. kapu részletes elemzése (kiegészítés)

| Vizsgálat | Mit bizonyít | Eredmény |
|---|---|---|
| Soros = párhuzamos | sphere_S2 és multi_S0, 100 jelölt/utazás, 1 vs. 3 folyamat: `best_plan.json`, `elite_index.json`, minden utazás `elite.json` / `best.json` fájlja bájtra azonos | PASS |
| SIGINT + folytatás | multi_S0: a jel a T1 utazás 2. generációjánál → kilépés 130; T0 kész, T1 `INTERRUPTED`, checkpoint-hash rendben; folytatás után az eredményfájlok bájtra azonosak a megszakítás nélküli futáséval | PASS |
| Idegen konfiguráció | idegen gép-ujjlenyomat, idegen mesh-hash, más rétegablak, más célsúly, más mozgásszabály → mind kilépési kód 3; az eredeti futás fájljai érintetlenek | PASS (5/5) |
| VIS-03 regresszió | a 20 rögzített rétegsorozat újragenerálva, összefoglalójuk (időadatok nélkül) azonos | 0 eltérés |
| TASK-02.7.6B regresszió | 547 célzott eset: 10 / 0 / 13 / 13 / 331 / 146 = a 6B-rekord | PASS |
| EVOLVE-02A regresszió | a 3 feladat 20 jelöltes futása: legjobb azonosító, elit és F-idősor = a 02A-rekord | PASS (3/3) |
| Teljes projektregresszió | pipeline 154, machine 325, learning 109, render 6, gui 74 teszt, mind 0; a forrásfa a futás alatt nem változott | PASS |
| PathIR visszaolvasás | 24 terv: izolált (`python -I`, más munkakönyvtár, csak standard könyvtár) olvasó + a kontúrhivatkozások feloldása VIS-03 újragenerálással | PASS (24/24) |
| VERIFY | más forrás nem változott, a 02A / 6B / VIS-03 referenciaeredmények (fájlhash-ek) változatlanok, nincs G-code | PASS |

**Teljesítmény-megfigyelés.** A benchmark baseline-kiértékelése 4–5 szegmens/s, a 02.7.6B motor önmagában egy kontúrutazáson ~26 szegmens/s (37,8 ms/szegmens). A különbség oka a 64 mintás relatív fúvókaút-mérés: szegmensenként 65 FK-megoldás, 49,2 ms – a kiértékelési idő ~57 %-a. Ez rangsoroló mérőszám, nem tanúsítvány; ha a futásidő számít, a mintaszám csökkentése vagy vektorizált FK a következő gyorsítási lehetőség (a 64/128/256-os érzékenységi vizsgálat szerint a rangsor stabil, a legnagyobb relatív eltérés 2,3·10⁻⁶).

**Erőforrás.** 72 futás: legnagyobb futásidő 198 s (hollow_S0, 7 utazás), legnagyobb RSS 59,7 MB, legnagyobb futáskönyvtár 382 kB. A tárolt adat lineárisan nő az utazások számával (benchmark: ~3,5 kB PathIR / utazás).

**Korlát.** A kapu a modellbeli megfelelést és a determinizmust bizonyítja; a munkadarab-ütközést, az anyaglerakást és a fizikai végrehajtást nem (lásd 11. fejezet).

**A kapu utáni változás (GUI-LAYOUT-01).** A III. kapu lezárása után csak a GUI változott (`core/ui/main_window.py`, `quad_workspace.py`, `reference_plane_preview.py`, új `test_main_window_layout.py`); az EVOLVE-02B, 02.7.6B, 02A és VIS-03 forrásai változatlanok. A módosítás utáni teljes regresszió (`gates/post_gui_full_regression.json`): pipeline 154, machine 325, learning 109, render 6, gui 83 teszt – mind 0 kilépési kóddal.
