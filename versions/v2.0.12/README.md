# FiveAxis Slicer v2.0.12

Kiadás dátuma 2026. november 26. Referenciaállapot: `v2.0.12` git tag.

## Mi változott a v2.0.11-hez képest

### Új szeletelő munkaterület (GUI-LAYOUT-01)

- Az alapértelmezett **1 + 3 elrendezésben** egy nagy fő nézet és mellette oszlopban három kicsi
  látszik: referenciasíkos 3D szeletelés, U–V metszeti kontúr, XY vetület és a virtuális gép.
  Ha egy kis nézetre kattintasz, az kerül a nagy helyre, a korábbi fő nézet pedig a helyére. A
  nézetek közti elválasztó húzható, a 2 × 2 elrendezés a felső sávból választható, bármelyik
  nézet maximalizálható (⤢). A nézetek nem kapnak új szülőt, ezért az OpenGL-es gépnézet a
  csere közben is megtartja a kontextusát.
- A szeletelés **vezérlői jobb oldali sávba** kerültek, csoportokba rendezve: modell és
  referenciasík, léptetés, megjelenítés, rétegsorozat (S0 / S1 / S2), rétegnézet és extrudálási
  paraméterek, állapot. A sáv görgethető, szélesíthető és elrejthető, és nem vágja le a panelt.
- Az ablak induláskor a képernyő hasznos területének ~88 %-át foglalja el, középre igazítva. A
  hosszú feliratok tördelődnek vagy rövidülnek, így az ablak nem lóg ki a képernyőről
  (legkisebb szélesség ~620 px).

### Eltávolítva (nem használt, régi szeletelő megjelenítés)

- A régi STL-síkszeletelés a felületről (rétegmagasság, infill, „STL szeletelése”), a
  lejátszási mód, a pályasebesség, az STL-pályakövetés a gépen (lerakott anyag, támasz,
  hipotetikus ütközésdiagnózis), a vizualizációs előnézet-animáció, a sehonnan nem hívott
  CSV-lejátszás és a „Klasszikus gépnézet”. A főablak 2623 sorról 1692 sorra csökkent.
- A referenciasík-előnézet különálló ablakos módja (VIS-01 önálló ablak).
- A gyökér `core/ui/` régi v1-es felülete, valamint a hozzá tartozó, nem használt
  `fiveaxis_meshpoints.py`, `install_head_lock.py` és `optimalizalas.csv`.

A gépnézet a gép saját geometriáját mutatja. A **GUI-kockateszt** (élő nézet és gyors mérés,
Start / Pause / Stop) megmaradt; futás közben a kocka és a mintapálya a gépnézetben látszik.
A gépvezérlés, a gépprofilok, a Klipper-összevetés és a headless futások változatlanok.

### Önálló forrás

- A `core/slicer.py`, `path.py`, `mesh_io.py` és `runtime_log.py` a verzió saját `core`
  csomagjában van. A gyökér `core/` csak a v2.0.11-et szolgálja ki; a gyökérből importálva
  (pipeline-tesztek, gyökéreszközök) az aktív verzió `core` csomagjára mutat, így a tesztek az
  aktív forrást ellenőrzik.
- A forrásexport (`source/export_source.py`) már nem csomagol a gyökérből.

### Rendezés

- A jelentések a `docs/reports/`, a Codex-utasítások a `docs/instructions/` mappába kerültek,
  és az ARCHITECTURE, BACKLOG és INTEGRATION_NOTES is a `docs/` alá. A scriptek témák szerinti
  jegyzéke: `scripts/README.md`.

A korábbi feladatok bizonyítékai (TASK-02.7.6B, VIS-01–03, EVOLVE-02A/02B stb.) a v2.0.11
forrásra hivatkoznak, ezért a v2.0.11 változatlanul megmaradt.

## Ellenőrzés

| Tesztcsoport | Teszt | Eredmény |
| --- | ---: | --- |
| pipeline (STL, szeletelő modulok, export, VIS-szeletelés) | 154 | OK |
| machine (gépmodell, kinematika, ütközés, 5D mozgásellenőrzés) | 325 | OK |
| learning (tanulási DB, EVOLVE-02A/02B) | 109 | OK |
| render (megjelenítési geometria) | 6 | OK |
| gui (offscreen; benne az új elrendezés- és kockateszt-tesztek) | 82 | OK |

Mind az öt csoport 0-s kilépési kóddal fut ([tesztnapló](../../headless_results/v2.0.12/tests.log)).
A valódi macOS-ablakban (OpenGL-es gépnézet) a négy nézet, a nézetcsere és a rétegsorozat
generálása ellenőrizve ([képernyőkép](../../headless_results/v2.0.12/screenshot_main_window.png)).

Fizikai minősítés: `NOT_QUALIFIED` / `NOT_VALIDATED`; vezérlő-végrehajtás `NOT_ESTABLISHED`;
G-code nem készül. A még szükséges méréseket az [FA-08 hibajegy](FA-08-RAIL-REFERENCE-FRAME.md)
sorolja fel. Az alkalmazás a projekt gyökeréből a `python main.py` paranccsal indul.
