# TASK-CHECKPOINT-01 · MATH-01–06 és CHECK-ARCH-01 alapállapot (G0–G2)

**Állapot: G0–G2 PASS, G3 jóváhagyásra vár.** Nem készült commit vagy tag, nem
történt staging, és forráskód, profil vagy archívum sem módosult. A MATH-07 nem
indult el. A fizikai minősítés továbbra is `NOT_QUALIFIED`.

## G0 · Audit — PASS

Kiinduló állapot: ág `evolve-03`, HEAD `fa517ef`, `math*` tag nincs. A
munkafában 13 követett fájl módosult vagy törlődött, a többi nem követett.

| Osztály | Fájlok |
|---|---|
| MATH-01 | `core/slicer.py` (rétegek), `tests/test_planar_layer_height.py` |
| MATH-02 | `core/slicing/planar_contours.py`, `tests/test_planar_contour_topology.py` |
| MATH-03 | `core/mesh_identity.py`, `reference_plane_slicing.py`, `reference_layer_sequence.py`, `deposition_path.py`, `slicing/test_deposition_path.py`, `learning/evolve_layer_travel.py`, `ui/reference_plane_preview.py`, `tests/test_model_identity.py` |
| MATH-04 | `reference_layer_sequence.py`, `reference_plane_slicing.py` (verzióállandó), `tests/test_slice_cache_identity.py`, `ui/test_main_window_slice_cache.py`, `scripts/task_math_04.py`, `headless_results/task_math_04/` |
| MATH-05 | `core/slicing/planar_infill.py`, `planar_contours.py` (`nesting`), `slicer.py`, `machine/calibration.py`, `tests/test_planar_infill.py`, `scripts/task_math_05.py`, `headless_results/task_math_05/` |
| MATH-06 | `core/slicing/extrusion_math.py`, `slicer.py`, `calibration.py`, `core/path.py`, `tests/test_extrusion_math.py`, `scripts/task_math_06.py`, `headless_results/task_math_06/` |
| Korábbi feladatok (EVOLVE-03, PATH-BRIDGE-01C, PATH-POST-01, CHECK-CORE-01, SPHERE-FIX) | `learning/evolve_deposition.py`, `learning/test_evolve_deposition.py`, `learning/test_path_post.py`, `slicing/path_post.py`, `scripts/{check_core,evolve_03,path_bridge_01c,path_post_01}.py`, `headless_results/{evolve_03,path_bridge_01c,path_post_01}/`, a megfelelő riportok, `docs/CHECK-CORE-01.md`, `docs/ALLAPOT_v2.0.12.md`, `docs/README.md`, `docs/INTEGRATION_NOTES.md` |
| Dokumentáció és vázlatok | `docs/reports/TASK-MATH-01…06_REPORT.md`; MATH-07–20 riportsablonok; `scripts/task_math_07…20.py` vázlatok; `scripts/README.md` (MATH-táblázat); `docs/reports/logics/`; `ARCHITECTURAL_INVARIANTS.md`, `CHECK-ARCH-01_REPORT.md`, ez a riport |
| Ismeretlen vagy nem a feladathoz tartozó | `.vscode/settings.json`, `demo/` (15 MB képkockák), `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210746/` és `…-210753/` (GUI-export, ismeretlen futásból). Nincsenek stage-elve |
| Utasításfájlok | `CHECK-ARCH-01_Codex.md`, `TASK-CHECKPOINT-01_Codex.md` |
| Törölt követett fájl | `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` |

**Védett elemek:**

| Elem | Ellenőrzés | Eredmény |
|---|---|---|
| `core/machine/` | `git diff HEAD`, a `calibration.py` kivételével (MATH-05/06) | Változatlan |
| Profilok | `*.cfg`, `*profile*` követett módosítása | Nincs |
| Archivált bizonyítékok | Követett `headless_results` módosítása | Nincs |

A riportlinkek célfájljai léteznek. A MATH-07 vázlat nem futtatható: a
`main()` `SystemExit`-tel áll le.

## G1 · Dokumentáció — PASS

Mindkét gráf megmaradt.

- **Részletes gráf (`check1.md`).** Bájtra változatlan.
- **Fő gráf (`check.md`).** Csak az érintett csomópontok és élek változtak:
  - két új tervezett csomópont, `XS` (EXTRUSION-SYNC-01) és `PR`
    (PATH-REVALIDATE-01), mindkettő F-előfeltétel (`B1, P → XS`,
    `XS, P1 → PR`, `XS, PR → F`);
  - a `planned` stílus;
  - `D3` a `partial` osztályba került.

| Csomópont | Új jelölés |
|---|---|
| Jelmagyarázat | Új `VERIFIED` és `VERSIONED` (a `PLANNED` megmaradt) |
| `B1` | `DONE` · `VERIFIED`, `VERSIONED` függőben; mind a hat riport belinkelve (mindkét fájlban) |
| `D3` | `PARTIAL`: a rétegsorozat és a GUI implementálva, a végponttól végpontig integráció nem igazolt |
| `P1` | Történeti PASS; élő újrafelhasználásra `LEGACY_UNVERIFIABLE` |
| `F` | Előfeltételei bővültek: `E`, `P2`, `XS`, `PR` |
| `A5` | Megjegyzés: az `A2` és az `A5` a teljes E-integráció kapuja |
| `A6`, `H` | `BLOCKED`, fizikai minősítés nincs |
| `M07` | Közvetlen topológiai függés: `M02`. Végrehajtási alap: az igazolt és verziózott `M01`–`M06`. Követelmény: a 02B `START_VERTEX_RULE`, a `ContourAnchor` és a 03 `SeamProblem` auditja és újrahasznosítása, párhuzamos varratkernel nélkül, geometriai sorrendinvarianciával és a célfüggvény, valamint a korlátok megőrzésével. Implementáció nincs |

Új „TASK-CHECKPOINT-01 rögzítések” szakasz a `check.md`-ben:

- **Koordinátaeltérés.** A planáris pontok a réteg középsíkján, a PATH-BRIDGE
  pontjai a szál tetején vannak. Megkülönböztetjük a szál-középvonalat, a szál
  tetejét, a fúvóka TCP-t és a helyi keretet. A feloldás az `EXTRUSION-SYNC-01`
  feladata.
- **Élő alapértelmezések.** Változatlanok: `RECTANGULAR_V1`,
  `RECTANGULAR_BEAD_V1`; a `ROUNDED_RECTANGULAR_V1` csak explicit
  választással.
- **Szétválasztás.** Az analitikus térfogat elkülönül a LOD-geometriától, és
  csendes konverzió nincs.

## G2 · Ellenőrzés — PASS

Környezet: macOS 12.7.6 x86_64, CPython 3.9.6, NumPy 1.26.4, trimesh 4.6.13,
PySide6 6.7.3.

| Parancs | Teszt | Kilépés |
|---|---:|---:|
| `.venv-dev/bin/python -B tests/test_planar_layer_height.py` (MATH-01) | 14 OK | 0 |
| `… tests/test_planar_contour_topology.py` (MATH-02) | 28 OK | 0 |
| `… tests/test_model_identity.py` (MATH-03) | 29 OK | 0 |
| `… tests/test_slice_cache_identity.py` (MATH-04) | 18 OK | 0 |
| `… tests/test_planar_infill.py` (MATH-05) | 22 OK | 0 |
| `… tests/test_extrusion_math.py` (MATH-06) | 14 OK | 0 |
| `.venv-dev/bin/python scripts/run_tests.py --suite machine --suite pipeline --suite learning --suite gui --suite render` | machine 325, pipeline 163, learning 133, render 6, gui 84 — mind OK | 0 |
| `git diff --check` | hibátlan | 0 |

Kihagyott vagy gyengített teszt nem volt, hibát sem kaptunk. A tesztek után a
védett elemek ellenőrzése újra lefutott: a `core/machine/` változatlan, a
követett állomány változásainak száma ugyanaz (13), és új GUI-export sem
keletkezett.

## Törlési döntés

A `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` törlését nem stage-eltem; a fájl a
HEAD-ben megmarad. A kifejezett jóváhagyásig a törlés nem kerülhet be a
commitba. Két lehetőség van: visszaállítás (`git checkout --
PATH-BRIDGE-01B_TELJES_Codex_utasitas.md`) vagy a törlés jóváhagyása.

## Javasolt staging-lista (G3, jóváhagyásra)

Csak pontos útvonalakkal, `git add -A` nélkül:

```
ARCHITECTURAL_INVARIANTS.md
docs/ALLAPOT_v2.0.12.md
docs/CHECK-CORE-01.md
docs/INTEGRATION_NOTES.md
docs/README.md
docs/reports/CHECK-ARCH-01_REPORT.md
docs/reports/EVOLVE-03_REPORT.md
docs/reports/PATH-BRIDGE-01C_REPORT.md
docs/reports/PATH-POST-01_REPORT.md
docs/reports/PERFORMANCE_REPORT.md
docs/reports/SPHERE-FIX-01_REPORT.md
docs/reports/TASK-CHECKPOINT-01_REPORT.md
docs/reports/TASK-MATH-01_REPORT.md … TASK-MATH-20_REPORT.md
docs/reports/logics/check.md
docs/reports/logics/check1.md
docs/reports/logics/flowchart TD1
headless_results/evolve_03/
headless_results/path_bridge_01c/
headless_results/path_post_01/
headless_results/task_math_04/
headless_results/task_math_05/
headless_results/task_math_06/
scripts/README.md
scripts/check_core.py
scripts/evolve_03.py
scripts/path_bridge_01c.py
scripts/path_post_01.py
scripts/task_math_04.py … task_math_20.py
tests/test_extrusion_math.py
tests/test_model_identity.py
tests/test_planar_contour_topology.py
tests/test_planar_infill.py
tests/test_planar_layer_height.py
tests/test_slice_cache_identity.py
versions/v2.0.12/source/core/learning/evolve_deposition.py
versions/v2.0.12/source/core/learning/evolve_layer_travel.py
versions/v2.0.12/source/core/learning/test_evolve_deposition.py
versions/v2.0.12/source/core/learning/test_path_post.py
versions/v2.0.12/source/core/machine/calibration.py
versions/v2.0.12/source/core/mesh_identity.py
versions/v2.0.12/source/core/path.py
versions/v2.0.12/source/core/slicer.py
versions/v2.0.12/source/core/slicing/deposition_path.py
versions/v2.0.12/source/core/slicing/extrusion_math.py
versions/v2.0.12/source/core/slicing/path_post.py
versions/v2.0.12/source/core/slicing/planar_contours.py
versions/v2.0.12/source/core/slicing/planar_infill.py
versions/v2.0.12/source/core/slicing/reference_layer_sequence.py
versions/v2.0.12/source/core/slicing/reference_plane_slicing.py
versions/v2.0.12/source/core/slicing/test_deposition_path.py
versions/v2.0.12/source/core/ui/reference_plane_preview.py
versions/v2.0.12/source/core/ui/test_main_window_slice_cache.py
```

A bizonyítékkönyvtárak 137 fájlt tartalmaznak, összesen kb. 2,2 MB-ot.

**Kizárva:**

- `.vscode/settings.json`;
- `demo/`;
- a két ismeretlen `gui_exports/20261126-2107*` könyvtár;
- a `PATH-BRIDGE-01B_TELJES_Codex_utasitas.md` törlése.

**Felhasználói döntés:** a `CHECK-ARCH-01_Codex.md` és a
`TASK-CHECKPOINT-01_Codex.md` bekerüljön-e. Az alapjavaslat: nem.

## Akadályok és nyitott kérdések

- G3-hoz explicit jóváhagyás kell a fenti listára, a törlési döntésre és a
  két Codex-fájlra.
- A MATH-07–20 riportsablonok és scriptvázlatok verziózása szándékos (a
  verziózott állapot része), de ezek nem implementációk.
- A korábbi ellentmondások (TCP/középvonal, két élő extrúziós szerződés) a
  `XS` és `PR` csomópontokban rögzítve vannak, nem feloldva.

## M07-készenlét

Feltételesen kész. A MATH-01–06 `VERIFIED` (friss bizonyítékkal), az
előfeltételek és az újrahasználati követelmények dokumentálva. A MATH-07 a G3
(`VERSIONED`, tag `math-01-06`) után indítható.
