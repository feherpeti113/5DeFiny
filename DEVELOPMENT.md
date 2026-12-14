# Fejlesztési alapállapot 1 · FiveAxis Slicer v2.0.10

A tesztfuttató a gyökér `VERSION` fájljából választja ki az aktuális forrást.
A v2.0.12 ellenőrzési eredményei a [kiadási jegyzetben](versions/v2.0.12/README.md)
szerepelnek. Az alábbi mérési adatok a v2.0.10 fejlesztési alapállapotot rögzítik.

## macOS környezet

A referencia macOS 12.7.6 Intel (x86_64), CPython 3.9.6, az Apple Command
Line Tools Pythonja. A projekt gyökeréből, egy új `.venv-dev` könyvtárba
telepíts. A meglévő `.venv` használható párhuzamosan.

```bash
/usr/bin/python3 -VV
/usr/bin/python3 -m venv .venv-dev
.venv-dev/bin/python -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-dev-macos.lock
.venv-dev/bin/python -m pip check
.venv-dev/bin/python scripts/run_tests.py
```

Ha az `/usr/bin/python3` az Xcode Command Line Tools telepítését kéri, futtasd
az `xcode-select --install` parancsot, majd ellenőrizd újra a Python-verziót.
Másik telepített Pythonhoz a fenti parancsokban használd annak elérési útját.
A pontosan reprodukált interpreter az Apple 3.9.6-os buildje. Ugyanerre
a Python-verzióra a Python.org külön Intel telepítőt is kínál. A
`--only-binary=:all:` korán jelzi, ha a platformhoz vagy a Python-verzióhoz
nincs megfelelő wheel. [Python 3.9.6 kiadás és telepítők](https://www.python.org/downloads/release/python-396/)

A két futtatási `requirements.txt` verziókorlátjai megmaradtak. A
[fejlesztői verziólista](requirements-dev-macos.lock) a ténylegesen
telepített közvetlen és tranzitív csomagokat rögzíti. A futtatási listák a
telepítési tartományt, a lock pedig a mért referenciakörnyezetet adja meg.

| Python | Kompatibilitási állapot |
| --- | --- |
| 3.8 és korábbi | A rögzített NumPy, Matplotlib és Qt kiadások legalább 3.9-et igényelnek. |
| 3.9.6 | Tiszta telepítés és tesztfuttatás Intel macOS-en. A 3.9 támogatási ciklusa lezárult. |
| 3.10–3.12 | A rögzített NumPy és Qt kiadások által támogatott tartomány. Ebben a generálásban nincs teljes telepítési és futási eredmény ezekre a verziókra. |
| 3.13 és újabb | A rögzített PySide6 Essentials 6.7.3 metaadata `<3.13`. A NumPy 1.26.4 dokumentált támogatása 3.12-ig terjed. |

A PySide6 Essentials és a Shiboken azonos, 6.7.3-as verziójú. A Qt
6.7.3-hoz macOS 11+ universal2 wheel érhető el. Az Intel referencia
eredményei mellett az Apple Silicon környezet futási ellenőrzése nyitott.
Források: [Qt wheel és metaadatok](https://pypi.org/project/PySide6-Essentials/6.7.3/),
[NumPy 1.26.4 kiadási jegyzet](https://numpy.org/doc/stable/release/1.26.4-notes.html),
[Python támogatási állapotok](https://devguide.python.org/versions/).

## Indítás és importellenőrzés

A grafikus indítást macOS asztali munkamenetből, a projekt gyökerében
végezd.

```bash
.venv-dev/bin/python main.py
```

Az importellenőrzést külön Python-folyamatokban végezd, mert a gyökér és
az aktív szimulátor is `core` néven látja a saját csomagját. Az OpenGL
modul importja nem hoz létre grafikus kontextust.

```bash
.venv-dev/bin/python -E -c 'import export_source, core.ui.main_window'
env -u QT_QPA_PLATFORM .venv-dev/bin/python -E -c 'import main; import core.machine.klipper, core.machine.path_follower, core.ui.viewport, core.ui.viewport_gl; from pathlib import Path; assert Path(__import__("core").__file__).parent == main.ACTIVE_SOURCE / "core"'
```

## Egységes tesztfuttatás

```bash
.venv-dev/bin/python scripts/run_tests.py
.venv-dev/bin/python scripts/run_tests.py --suite machine --suite render
```

| Csoport | Lefedett terület | Referencia |
| --- | --- | ---: |
| `pipeline` | STL-import, szeletelés, topológia, CSV, naplózás, forrásexport | 46 |
| `machine` | Kinematika, pályakövetés, asztaltranszformáció és ütközés | 37 |
| `render` | Megjelenítési geometria, Qt nélkül | 5 |
| `gui` | Korábbi optimalizálási munkaszál és offscreen felületellenőrzés | 14 |

A futtató csoportonként új Python-folyamatot indít. A GUI teszt előtt egy
külön folyamat ellenőrzi a Matplotlib Qt backend betöltését és az
offscreen `QApplication` létrehozását. A tesztek `QT_QPA_PLATFORM=offscreen`,
`QT_API=pyside6` és ideiglenes `MPLCONFIGDIR` értéket kapnak. Ilyenkor
az aktív felület a Matplotlib renderelőt használja. A natív macOS-es
ablakkezelés és a tényleges OpenGL-rajzolás külön asztali ellenőrzés.

- `COMPLETED`, kilépési kód 0, ha minden kijelölt csoport lefutott és a
  `unittest` sikeres kódot adott. A konzol külön kiírja a tesztek számát
  és az esetleges `unittest`-kihagyásokat.
- `BLOCKED`, kilépési kód 2, ha a csoporthoz szükséges, felsorolt
  csomagok egyike hiányzik vagy az önálló Qt-előellenőrzés hibázik. A
  diagnózis csoportszintű. A `pipeline` csoport külön is futtatható
  standard könyvtári tesztjeit ilyenkor a csoporttal együtt kihagyja.
- `FAILED`, kilépési kód 1, ha teszt vagy tesztbetöltés hibázik, illetve
  hiányzik egy tesztfájl-csoport. Ha egy másik csoport közben blokkolt,
  a folyamat kilépési kódja 1, a két ok külön jelenik meg.
  A megtalálható, de hiányosan telepített csomagok hibáit a traceback és a
  `python -m pip check` alapján lehet tovább vizsgálni.

## Ellenőrzési jegyzőkönyv · 2026. november 18.

- A változtatás előtt a három meglévő discovery parancs 46, 37 és 19
  tesztet futtatott sikeresen a korábbi `.venv` környezetben.
- A rögzített csomagok tiszta `.venv-dev` környezetbe települtek. A
  `pip check` és az aktív és gyökérszintű importellenőrzések sikeresek.
- Az egységes futtató eredménye a friss környezetben 46 + 37 + 5 + 14,
  összesen **102 sikeres**, 0 sikertelen és 0 kihagyott aktív teszt.
- A `/usr/bin/python3 -S scripts/run_tests.py` futtatása szándékosan
  csomagok nélkül történt. Mind a négy csoport `BLOCKED` állapotot adott,
  2-es kilépési kóddal. Ebben a futásban a tesztek nem indultak el.
- Ideiglenes tesztfában egy szándékosan hibázó állítás `FAILED` állapotot
  és 1-es kilépési kódot adott. A forrásexport külön ellenőrzése
  igazolta, hogy a lock a ZIP-be kerül, a `.venv-dev` fájljai pedig kimaradnak.
- A sandboxon belüli első PyPI-elérés DNS-hibával megszakadt. A hálózati
  engedéllyel ismételt tiszta telepítés sikeres volt.
- A rendszer-Python által telepített pip nem ismeri a `--dry-run` kapcsolót.
  A futtatási listákat hálózat nélküli `pip install --no-index` ellenőrizte
  a már rögzített környezetben.
- A 245 meglévő, Git-indexben szereplő Python-fájl szintaktikai ellenőrzése
  sikeres. A történeti verziók futtatása, az Apple Silicon és a natív
  GPU-rajzolás nem része a lefuttatott tesztkészletnek.

## Változásjegyzék

| Fájl | Változás |
| --- | --- |
| `.gitignore` | Kizárja a helyi `.venv-dev` környezetet. |
| `requirements-dev-macos.lock` | Rögzíti a tiszta referencia telepítési készletét. |
| `scripts/run_tests.py` | Izolált discovery, Qt-előellenőrzés, csoportválasztás és állapotjelentés. |
| `export_source.py` | Kizárja a fejlesztői környezetet és exportálja a verziólistát. |
| `README.md` | A dokumentált környezethez és az egységes tesztparancshoz irányít. |
| `docs/ARCHITECTURE.md` | Rögzíti a forrásfák kapcsolatát és a modulok felelősségét. |
| `DEVELOPMENT.md` | Telepítési, futtatási, tesztelési és ellenőrzési útmutató. |
| `docs/BACKLOG.md` | Rendezett hibák és validálási feladatok. |
