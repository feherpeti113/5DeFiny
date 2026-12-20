# A v2.0.12 munkaállapot anyagai

Összeállítva: 2026-11-26, ág `evolve-03`, HEAD `fa517ef` (`path-bridge-01b` címke) + commitolatlan munka.
Cél: egy helyen felsorolni mindent, ami a mostani állapot (GUI, headless futtatás, PATH-BRIDGE-01B/01C,
EVOLVE-03, PATH-POST-01) működéséhez kell, és jelölni, mi volt hiányzó.

## 1. Ellenőrzés

- Teljes regresszió (`python3 scripts/run_tests.py`, öt csomag): **mind az öt csomag OK, kihagyott teszt nincs** – pipeline 157, machine 325, learning 133 (109 + EVOLVE-03 12 + PATH-POST-01 12), render 6, gui 82 teszt; összesen 703.
- Minden `scripts/*.py` és gyökérszintű belépési pont importálható, egyetlen rögzített bemeneti útvonal
  (`Path` konstans) sem hiányzik.
- A dokumentáció relatív linkjei (README, DEVELOPMENT, `docs/**`, `versions/**/README.md`) mind élnek.

## 2. Futtatókörnyezet

| Elem | Állapot |
|---|---|
| Python | projekt `.venv` (`.venv/bin/python3`) |
| `requirements.txt` | numpy 1.26.4, matplotlib 3.8.4, trimesh 4.6.13, PySide6-Essentials 6.7.3, pyqtgraph 0.13.7, PyOpenGL 3.1.10 – mind telepítve, a megadott tartományban |
| `requirements-dev-macos.lock` | rögzített fejlesztői környezet |

## 3. Belépési pontok és aktív forrás

| Anyag | Hely | Git |
|---|---|---|
| verzióválasztó | `VERSION` (2.0.12) | követett |
| GUI | `main.py` | követett |
| headless futtatás | `fiveaxis_headless.py`, `sphere_fast_calibration.py` | követett |
| forrásexport | `export_source.py` | követett |
| gyökér-átirányítás | `core/__init__.py` (→ `versions/v2.0.12/source/core`) | követett |
| aktív forrás | `versions/v2.0.12/source/core/**` | követett + lásd 5. pont |
| gépprofil | `versions/v2.0.12/config/fiveaxis_machine_geometry_v1_2.json` (SHA `2247aacd…`), `machine_geometry_config.json` | követett |
| tesztfuttató | `scripts/run_tests.py` | követett |

## 4. Bemeneti modellek (STL)

| STL | Használja | Git |
|---|---|---|
| `modellsphere.stl` | PATH-BRIDGE referencia, EVOLVE-03, PATH-POST-01, GUI-tesztek | követett |
| `modell.stl`, `test.stl` | 9 modelles próbakészlet | követett |
| `definy test.stl`, `definy test snakes.stl` | 9 modelles próbakészlet | követett |
| `tests/fixtures/proba_20x20x5.stl`, `tests/fixtures/automatic_follow_cube.stl` | tesztek, 9 modelles készlet | követett |
| `headless_results/task_02_07_06b_vis_01/models/demo_two_towers.stl`, `demo_torus.stl` | VIS-03, EVOLVE-02B/03, PATH-POST-01, tesztek | követett |

A tesztekben szereplő `box.stl`, `flat.stl`, `garbage.stl`, `missing.stl` stb. a tesztek által ideiglenesen
létrehozott (vagy szándékosan nem létező) fájlok – nem hiányoznak.

## 5. A jelenlegi fejlesztési szakasz anyagai – NINCSENEK commitolva

Ezek csak a munkafában léteznek. Ha a munkafa elveszne, ezek elvesznének; jóváhagyás után commitolhatók.

| Feladat | Fájlok |
|---|---|
| PATH-BRIDGE-01C (módosított követett fájlok) | `versions/v2.0.12/source/core/slicing/deposition_path.py`, `test_deposition_path.py`, `scripts/path_bridge_01c.py`, `docs/reports/PATH-BRIDGE-01C_REPORT.md`, `PATH-BRIDGE-01C_NUMERIKUS_MAGASSAG_Codex.md`, `headless_results/path_bridge_01c/` |
| EVOLVE-03 | `versions/v2.0.12/source/core/learning/evolve_deposition.py`, `test_evolve_deposition.py`, `scripts/evolve_03.py`, `docs/reports/EVOLVE-03_REPORT.md`, `EVOLVE-03_v2.0.12_PATH-BRIDGE-01B_UTAN_Codex.md`, `headless_results/evolve_03/` |
| CHECK-CORE-01 | `scripts/check_core.py`, `docs/CHECK-CORE-01.md` |
| PATH-POST-01 | `versions/v2.0.12/source/core/slicing/path_post.py`, `versions/v2.0.12/source/core/learning/test_path_post.py`, `scripts/path_post_01.py`, `docs/reports/PATH-POST-01_REPORT.md`, `headless_results/path_post_01/` |
| Ez a rendezés | `docs/ALLAPOT_v2.0.12.md`, `docs/reports/PERFORMANCE_REPORT.md`, `docs/reports/SPHERE-FIX-01_REPORT.md`, `docs/README.md` és `docs/INTEGRATION_NOTES.md` (módosítva) |

Az utasításfájlok (PATH-BRIDGE-01B, EVOLVE-03, PATH-BRIDGE-01C) a projekt gyökerében maradnak, mert a
feladatscriptek onnan olvassák és ellenőrzik őket.

## 6. Hivatkozott korábbi eredmények (a scriptek bemenetként vagy védett referenciaként olvassák)

Mind megvan a `headless_results/` alatt (összesen ~1,7 GB):
`task_02_07_06a_1` (GEOM_BOUND_V2 futás, export, záró audit), `task_02_07_06b` (5D ellenőrző),
`task_02_07_06b_0`, `task_02_07_06b_vis_01…03`, `config_sync_01`, `evolve_02a`, `evolve_02b`,
`path_bridge_01b` (két futás), `path_bridge_01c`, `evolve_03` (az első, BLOCKED futás is), `path_post_01`,
`sphere_fix01`, `sphere_fast*`, `log_code_01`.

## 7. Futásidejű adatok (a Git szándékosan kihagyja)

| Anyag | Hely | Megjegyzés |
|---|---|---|
| tanulási adatbázis | `learning_db/fiveaxis_learning.sqlite` (~21 GB + WAL) | megvan |
| fast-cube naplók | `logs/fastcube_*.jsonl` | megvan |
| futási naplók | `logs/slicer_runtime*.log` | megvan |

## 8. Projekten kívüli függőség

| Anyag | Hely | Megjegyzés |
|---|---|---|
| Klipper-konfiguráció | `~/Downloads/config/` (`printer.cfg`, `macros.cfg`, `ebb-canbus.cfg`, `shell_command.cfg`, `mainsail.cfg`, `moonraker.conf`, `crowsnest.conf`, `sonar.conf`) | CONFIG-SYNC-01 és a védett-bemenet ellenőrzések olvassák; nincs a projektben, és szándékosan nem másoltam be (érzékeny beállítások lehetnek benne) |

## 9. Előzményekből visszaállítva

| Anyag | Honnan | Miért kellett |
|---|---|---|
| `docs/reports/PERFORMANCE_REPORT.md` | `49927e7^:PERFORMANCE_REPORT.md` | a `docs/INTEGRATION_NOTES.md` hivatkozik rá; a `49927e7` commit törölte. A link az új helyre mutat. |
| `docs/reports/SPHERE-FIX-01_REPORT.md` | `49927e7^:SPHERE-FIX-01_REPORT.md` | a `core/machine/collision.py` keretoszlop-döntése erre hivatkozik; ugyanaz a commit törölte. A kód nem változott (védett, hash-sel rögzített fájl). |

## 10. Szándékosan nem visszaállítva

| Törölt anyag | Ok |
|---|---|
| régi szeletelő GUI (`core/ui/main_window.py` a gyökérben), `fiveaxis_meshpoints.py`, `install_head_lock.py`, `optimalizalas.csv` | v2.0.12 rendrakás; a `versions/v2.0.12/README.md` rögzíti az eltávolítást, semmi nem hivatkozik rájuk |
| `core/optimization.py`, `optimize.py`, optimalizáló dialógus és tesztjei | eltávolítva; a `tests/test_active_source_export.py` kifejezetten ellenőrzi, hogy nincs az exportban |
| `install_sphere_fast.py`, `workspace_map/run.out`, `Untitled-1.py` | egyszeri segédfájlok, nincs rájuk hivatkozás |
| `TASK-01_REPORT.md`, `TASK-02_REPORT.md`, `TASK-03_REPORT.md` | nincs rájuk hivatkozás (a Git-előzményben elérhetők: `git show 49927e7^:TASK-01_REPORT.md`) |
| `fiveaxis_work/**` (régi v0.x–v2.0.1 fák) | régi munkakönyvtár, a `versions/` váltotta ki |

## 11. Nyitott, nem hiányból eredő probléma

- **GUI-STL-01:** a macOS fájlválasztóban az STL nem választható (`STL mesh (*.stl *.STL)` szűrő). Nem
  törlés okozza: a v2.0.10 óta ugyanez a szűrő; a régi, törölt GUI csak kisbetűs `*.stl *.3mf` szűrőt
  használt. Javítása külön feladat. Addig az STL a főablakra húzva betölthető.
