# Scriptek – jegyzék témák szerint

A scriptek a helyükön maradnak (`scripts/`), mert a rögzített bizonyítékok
(`headless_results/…`) és az egymást importáló futtatók ezen az útvonalon hivatkoznak
rájuk; az áthelyezés megtörné a korábbi eredmények reprodukálhatóságát. A feladatscriptek
a saját feladatuk forrásverziójára (többnyire `versions/v2.0.11/source`) mutatnak.

## Általános

| Script | Feladat |
|---|---|
| `run_tests.py` | Az öt tesztcsoport (pipeline, machine, learning, render, gui) futtatása az aktív `VERSION` forrásán |
| `log_diagnostics.py` | Futási naplók elemzése |
| `slice_trial_01.py` | Automatikus tárgyhelyezés és szeletelés előtte–utána képpel (SLICE-TRIAL-01) |
| `slice_trial_01_toolpaths.py` | Teljes pályák vízszintes, döntött és régiós rétegekkel, összehasonlítással (SLICE-TRIAL-01) |
| `slice_trial_02_beads.py` | Szálcsoportos ütemezés (függőségi gráf, előrehaladás, helyi rétegvastagság) az alapvonalak mellett, visszaolvasott ellenőrzéssel (SLICE-TRIAL-02) |

## Matematikai feladatsor (TASK-MATH)

Az új feladatok előkészítő fájljai csak a sorrendet, az előfeltételeket és a
futtatási helyet rögzítik. A részleges vázlatok szándékosan nem írnak
eredményt; az implementáció, a célzott teszt és a mérési parancs a megfelelő
feladat megnyitásakor kerül beléjük.

| Script | Feladat | Állapot |
|---|---|---|
| `task_math_07.py` | Determinisztikus varratpontkeresés | Következő |
| `task_math_08.py` | Háromszögek indexelése | Várakozik |
| `task_math_09.py` | Páronkénti pontkeresés leváltása | Várakozik |
| `task_math_10.py` | Perimeter offset | Várakozik |
| `task_math_11.py` | Rétegeltolási heurisztika | Várakozik |
| `task_math_12.py` | Adaptív numerikus integrálás | Várakozik |
| `task_math_13.py` | Adaptív pályafelbontás | Várakozik |
| `task_math_14.py` | Analitikus Jacobi-mátrix | Várakozik |
| `task_math_15.py` | Folytonos orientációinterpoláció | Várakozik |
| `task_math_16.py` | Geometriai és ütközési kernelek | Várakozik |
| `task_math_17.py` | Globális pályaoptimalizálás | Várakozik |
| `task_math_18.py` | Görbült rétegek | Várakozik |
| `task_math_19.py` | Többrétegű anyaglerakás | Várakozik |
| `task_math_20.py` | Szimultán öttengelyes trajektória | Várakozik |

## Gépgeometria, ütközés, elérhetőség (TASK-02.7.x)

| Script | Feladat |
|---|---|
| `task_02_07_01_beam_plate_study.py` | Híd–asztal ütközési vizsgálat |
| `task_02_07_02_boundary_search.py` | Határkeresés |
| `task_02_07_03_coverage_maps.py`, `task_02_07_03_densify.py` | Lefedettségi térképek, sűrítés |
| `task_02_07_04_simplified_map.py` | Egyszerűsített térkép |
| `task_02_07_05_head_position.py`, `task_02_07_05_validate.py` | Fejpozíció-keresés és validálás |
| `export_task_02_7_analysis.py` | TASK-02.7 adatexport |

## Mozgásátmenetek és 5D ellenőrzés (TASK-02.7.6x)

| Script | Feladat |
|---|---|
| `task_02_07_06a_transitions.py` | Mozgásátmenetek (6A) |
| `task_02_07_06a_1_requalify.py`, `task_02_07_06a_1_export.py`, `task_02_07_06a_1_closing_audit.py` | GEOM_BOUND_V2 újraminősítés, export, záró audit (6A.1) |
| `log_code_01.py` | FXCB blokktár (LOG-CODE-01) |
| `task_02_07_06b_0_baseline.py` | Read-only baseline-zár (6B.0) |
| `task_02_07_06b.py` | 5D folyamatos mozgásellenőrző (6B) |

## Szeletelési vizualizáció (VIS)

| Script | Feladat |
|---|---|
| `task_02_07_06b_vis_01_preview.py` | Referenciasík-előnézet (VIS-01) |
| `task_02_07_06b_vis_02_quad.py` | Négynézetes munkaterület (VIS-02) |
| `task_02_07_06b_vis_03_layers.py` | Rétegsorozatok S0/S1/S2 (VIS-03) – modell- és stratégiadefiníciók |

## Konfiguráció

| Script | Feladat |
|---|---|
| `config_sync_01.py` | Klipper printer.cfg ↔ gépprofil összevetés (CONFIG-SYNC-01) |

## Tanulás és optimalizálás (EVOLVE)

| Script | Feladat |
|---|---|
| `evolve01_fix01_cube_ablation.py`, `fast_cube01_verify.py`, `kin02_kinematic_reference.py` | Tanulási adatbázis, gyors kocka, kinematikai referencia |
| `evolve_02a.py`, `evolve_02a_report.py` | 5D utazópálya-optimalizáló (EVOLVE-02A) |
| `evolve_02b.py` | Rétegkontúrokhoz kötött utazópályák (EVOLVE-02B) |
