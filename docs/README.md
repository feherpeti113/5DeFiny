# Dokumentáció

| Dokumentum | Tartalom |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Forrásfák kapcsolata, modulfelelősségek |
| [BACKLOG.md](BACKLOG.md) | Nyitott hibák és validálási feladatok |
| [INTEGRATION_NOTES.md](INTEGRATION_NOTES.md) | Integrációs és tesztinformáció |
| [CHECK-CORE-01.md](CHECK-CORE-01.md) | Bizonyítékalapú, célzott regressziós terv |
| [ARCHITECTURAL_INVARIANTS.md](ARCHITECTURAL_INVARIANTS.md) | Kötelező architekturális invariánsok (AI-01…AI-05; CHECK-ARCH-01) |
| [ALLAPOT_v2.0.12.md](ALLAPOT_v2.0.12.md) | A mostani munkaállapot anyagai, hiányok, visszaállítások |
| [../DEVELOPMENT.md](../DEVELOPMENT.md) | Telepítés, futtatás, tesztelés |
| [../versions/README.md](../versions/README.md) | Verziók és visszaállítási pontok |

## Feladatjelentések (`reports/`)

| Jelentés | Feladat |
|---|---|
| [TASK-02_7_DATA_EXPORT_REPORT.md](reports/TASK-02_7_DATA_EXPORT_REPORT.md) | TASK-02.7 adatexport |
| [TASK-02_07_05_FINAL_REPORT.md](reports/TASK-02_07_05_FINAL_REPORT.md) | Fejpozíció-keresés és validálás |
| [TASK-02_07_06A_REPORT.md](reports/TASK-02_07_06A_REPORT.md) | Mozgásátmenetek |
| [TASK-02_07_06A_1_REPORT.md](reports/TASK-02_07_06A_1_REPORT.md), [MATH_PROOF](reports/TASK-02_07_06A_1_MATH_PROOF.md), [CLOSING_AUDIT](reports/TASK-02_07_06A_1_CLOSING_AUDIT.md) | GEOM_BOUND_V2 újraminősítés |
| [LOG-CODE-01_REPORT.md](reports/LOG-CODE-01_REPORT.md) | FXCB blokktár |
| [EVOLVE-02A_REPORT.md](reports/EVOLVE-02A_REPORT.md) | 5D utazópálya-optimalizálás |
| [EVOLVE-02B_REPORT.md](reports/EVOLVE-02B_REPORT.md) | Rétegkontúrokhoz kötött utazópályák |
| [PATH-BRIDGE-01B_REPORT.md](reports/PATH-BRIDGE-01B_REPORT.md) | Kontúr → 5D pálya → E(s) → növekvő munkadarab |
| [PATH-BRIDGE-01C_REPORT.md](reports/PATH-BRIDGE-01C_REPORT.md) | Szálmagasság numerikus egyenlősége |
| [EVOLVE-03_REPORT.md](reports/EVOLVE-03_REPORT.md) | Extrudáló pályák varratoptimalizálása |
| [PATH-POST-01_REPORT.md](reports/PATH-POST-01_REPORT.md) | Pálya-utófeldolgozás (POST-IR) |
| [PERFORMANCE_REPORT.md](reports/PERFORMANCE_REPORT.md) | v2.0.4 render-teljesítmény (történeti) |
| [SPHERE-FIX-01_REPORT.md](reports/SPHERE-FIX-01_REPORT.md) | Keretoszlop-modell kikapcsolása (történeti) |

### TASK-MATH előkészítő jelentések

Központi gráfos ellenőrzési pontok: [logics/check.md](reports/logics/check.md) ·
[logics/check1.md](reports/logics/check1.md).

| Jelentés | Feladat |
|---|---|
| [TASK-MATH-07_REPORT.md](reports/TASK-MATH-07_REPORT.md) | Determinisztikus varratpontkeresés |
| [TASK-MATH-08_REPORT.md](reports/TASK-MATH-08_REPORT.md) | Háromszögek indexelése |
| [TASK-MATH-09_REPORT.md](reports/TASK-MATH-09_REPORT.md) | Páronkénti pontkeresés leváltása |
| [TASK-MATH-10_REPORT.md](reports/TASK-MATH-10_REPORT.md) | Perimeter offset |
| [TASK-MATH-11_REPORT.md](reports/TASK-MATH-11_REPORT.md) | Rétegeltolási heurisztika |
| [TASK-MATH-12_REPORT.md](reports/TASK-MATH-12_REPORT.md) | Adaptív numerikus integrálás |
| [TASK-MATH-13_REPORT.md](reports/TASK-MATH-13_REPORT.md) | Adaptív pályafelbontás |
| [TASK-MATH-14_REPORT.md](reports/TASK-MATH-14_REPORT.md) | Analitikus Jacobi-mátrix |
| [TASK-MATH-15_REPORT.md](reports/TASK-MATH-15_REPORT.md) | Folytonos orientációinterpoláció |
| [TASK-MATH-16_REPORT.md](reports/TASK-MATH-16_REPORT.md) | Geometriai és ütközési kernelek |
| [TASK-MATH-17_REPORT.md](reports/TASK-MATH-17_REPORT.md) | Globális pályaoptimalizálás |
| [TASK-MATH-18_REPORT.md](reports/TASK-MATH-18_REPORT.md) | Görbült rétegek |
| [TASK-MATH-19_REPORT.md](reports/TASK-MATH-19_REPORT.md) | Többrétegű anyaglerakás |
| [TASK-MATH-20_REPORT.md](reports/TASK-MATH-20_REPORT.md) | Szimultán öttengelyes trajektória |

A további feladatok jelentései a saját eredménymappájukban vannak
(`headless_results/<feladat>/…`, pl. VIS-01–03, CONFIG-SYNC-01, TASK-02.7.6B).

## Codex-utasítások (`instructions/`)

[EVOLVE-02A](instructions/EVOLVE-02A_TELJES_Codex_utasitas.md) ·
[EVOLVE-02B](instructions/EVOLVE-02B_TELJES_Codex_utasitas.md) ·
[PATH-BRIDGE-01B](instructions/PATH-BRIDGE-01B_TELJES_Codex_utasitas.md)

Az EVOLVE-03 (`EVOLVE-03_v2.0.12_PATH-BRIDGE-01B_UTAN_Codex.md`) és a PATH-BRIDGE-01C
(`PATH-BRIDGE-01C_NUMERIKUS_MAGASSAG_Codex.md`) utasítás soha nem került a repóba; a
PATH-POST-01 utasítás a beszélgetésben érkezett, nincs külön fájlja.

A feladatscriptek (`scripts/evolve_02a.py`, `scripts/path_bridge_01b.py`,
`scripts/evolve_03.py`, `scripts/path_bridge_01c.py`) az utasítást először itt, majd a régi
helyén, a projekt gyökerében keresik (SOURCE-VALIDATION). Hiányzó utasítás nem állítja meg a
futást: a kapu `instructions_complete = False` értéket rögzít, ezért nem lehet PASS. A
`task_math_18/19/20.py state` parancs a hiányzó `TASK-MATH-*_Codex.md` fájlt „absent”
jelzéssel naplózza.

Megjegyzés: a régebbi feladatscriptek a jelentéseiket a projekt gyökerébe írták; ha egy
ilyen scriptet újrafuttatsz, a friss jelentés a gyökérben jelenik meg, és ide kell áthelyezni.
