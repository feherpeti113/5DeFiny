# FiveAxis Slicer v2.0.12

A gyökérből indítva a `VERSION` fájlban kijelölt PySide6 gépszimulátor és szeletelő
indul. Az aktív forrás önálló: [`versions/v2.0.12/source`](versions/v2.0.12/source).
[Kiadási jegyzet](versions/v2.0.12/README.md)

Az aktív gépprofil (`config-v1.2`) XY munkatere 420 × 420 mm, a Z1/Z2/Z3 aktuátorok
tartománya 7…300 mm. [Gépkoordináták](versions/v2.0.12/MECHANICAL_VALIDATION.md)

Profilválasztás a GUI-ban, a headless futtatókban és a könyvtárakban ugyanaz: kifejezett
választás (`--profile`, GUI-választó, függvényargumentum) → `FIVEAXIS_MACHINE_PROFILE`
környezeti változó → `config-v1.2`. A `legacy` profil csak néven kérve használható; ismeretlen
vagy üres név hibát ad, más profilra nem esik vissza. [EXFIX-01](docs/reports/EXFIX-01_REPORT.md)

## A felület

- **Négynézetes szeletelő munkaterület** (alapértelmezett elrendezés: 1 + 3): egy
  nagy fő nézet és mellette oszlopban három kicsi – referenciasíkos 3D szeletelés,
  U–V metszeti kontúr, XY vetület és a virtuális gép. Egy kis nézetre kattintva az
  kerül a nagy helyre; a 2 × 2 elrendezés a felső sávból választható, bármelyik nézet
  maximalizálható (⤢).
- **Jobb oldali vezérlősáv** csoportokba rendezve: modell és referenciasík, léptetés,
  megjelenítés, rétegsorozat (S0 / S1 / S2), rétegnézet és extrudálási paraméterek,
  állapot. Görgethető, szélesíthető, elrejthető.
- **A rétegsorozat a háttérben készül**: közben az ablak használható, a számítás
  megszakítható. Sok rétegnél a 3D nézet ritkítva rajzol, és ezt a címében jelzi.
- **S2, modellhez igazított rámpa** (alapértelmezett): rétegenként csak annyit dől,
  hogy a szomszédos rétegek a modell fölött sehol ne keresztezzék egymást; a
  rétegvastagság a lépésköz 50–150 %-a között marad.
- **Bal oldali gépvezérlés** (alapból összecsukva): gépprofil, Klipper-összevetés
  (csak olvasás), headless futások, tengelytáblázat; a *Haladó* részben az
  STL-import / -méret és a GUI-kockateszt.
- Az ablak induláskor a képernyő hasznos területének ~88 %-át foglalja el.

A gépnézet a gép saját geometriáját mutatja; a GUI-kockateszt alatt a kockát és a
mintapályát is. Fizikai minősítés: `NOT_QUALIFIED` / `NOT_VALIDATED`; G-code nem készül.

## Projektszerkezet

| Mappa / fájl | Tartalom |
|---|---|
| `main.py`, `VERSION` | Indítás; az aktív verzió kijelölése |
| `versions/v2.0.12/` | Aktív verzió: önálló forrás (`source/core`), gépprofilok (`config/`), kiadási jegyzet |
| `versions/v2.0.6 … v2.0.11/` | Megőrzött korábbi verziók (visszaállítási pontok) |
| `core/` | A v2.0.11 által használt közös modulok; a gyökérből importálva az aktív verzióra mutat |
| `docs/` | Architektúra, hibajegyzék, integrációs jegyzet, [feladatjelentések](docs/reports/), [Codex-utasítások](docs/instructions/) |
| `scripts/` | Feladatonkénti futtatók és ellenőrzők ([jegyzék](scripts/README.md)), `run_tests.py` |
| `tests/` | Pipeline-tesztek (az aktív forráson) |
| `headless_results/` | Feladatonkénti eredmények és bizonyítékok |
| `fiveaxis_headless.py`, `sphere_fast_calibration.py`, `export_source.py` | Headless futtatás, gömbkalibráció, export |
| `stl/` | Tesztmodellek |
| `learning_db/`, `logs/`, `diagnostics/`, `workspace_map/` | Futási adatok (nincsenek a gitben vagy csak részben) |

## Indítás

A macOS-es, rögzített fejlesztői környezet lépései a
[fejlesztői útmutatóban](DEVELOPMENT.md) találhatók.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
.venv/bin/python main.py
```

A felülethez a `PySide6-Essentials` csomag elegendő. Ha egy korábbi
telepítés már tartalmazza a teljes PySide6 csomagot, a virtuális környezet
mérete az alábbi parancsokkal csökkenthető. Az Essentials újratelepítése
visszaállítja a Qt-csomagok közös fájljait.

```bash
.venv/bin/python -m pip uninstall PySide6 PySide6-Addons lxml
.venv/bin/python -m pip install --force-reinstall --no-deps "PySide6-Essentials>=6.5,<6.8"
.venv/bin/python -m pip install -r requirements.txt
```

Részletes integrációs és tesztinformáció: [`INTEGRATION_NOTES.md`](docs/INTEGRATION_NOTES.md).
Az aktív verzió mechanikai paraméterei és hiányzó mérései a [mechanikai
jegyzetben](versions/v2.0.12/MECHANICAL_VALIDATION.md), az ellenőrzési eredmények
a [kiadási jegyzetben](versions/v2.0.12/README.md) szerepelnek.

STL-t a **STL importálása** gombbal vagy közvetlenül az ablakra húzva lehet
betölteni. A betöltő bináris, ASCII és többtestű STL-fájlokat is kezel.

## Teljes projekt ZIP

```bash
.venv/bin/python export_source.py --full --output FiveAxis_v2.0.12_Full.zip
```

A teljes ZIP tartalmazza a forrásfájlokat, a megőrzött verziókat, a modelleket,
a tesztadatokat, a futási naplókat, a diagnosztikát, a munkatértérképeket és a
`headless_results/` eredményeit. Az `export.log` felsorolja a becsomagolt és
kihagyott fájlokat. A teljes export az eredeti futási naplókat tartalmazza.

## Gyors kockateszt

A **Kockateszt · gyors mérés** gomb a háttérben kiértékeli a teljes kinematikai
rácsot, rögzített fej-Z-vel. A futási naplóban a beállítások és az összesített
eredmény szerepelnek. Az élő kockateszt a részletes mintákból időközönként naplóz.

Ugyanez parancssorból, a `0034` naplóban futott beállításokkal:

```bash
.venv/bin/python fiveaxis_headless.py --calibration --progress 0 \
  --out headless_results/fast_calibration
```

A 100 mm-es kockán a mintaköz XY-ban 5 mm, a rétegmagasság 2 mm. A dőlés
0–20° között 5°-onként, az irány 30°-onként változik. A parancs egyetlen
`calibration_headless_summary.json` fájlba írja a mintaszámot, a hibás rétegek
összesítőjét és az első elutasított célpózt. A gyors mérés a kinematikai
elérhetőséget vizsgálja. A naplózott pózok ütközése külön visszajátszható.

## Headless napló-visszajátszás

```bash
.venv/bin/python fiveaxis_headless.py logs/slicer_runtime_0032.log \
  --collision pose --virtual-z off --out headless_results/replay
.venv/bin/python fiveaxis_headless.py --generate 2025 --stl stl/modell.stl \
  --collision pose --out headless_results/mesh
```

A visszajátszás a `calibration_sample` eseményeket az aktív gépmodellel számolja
újra, és mintánkénti CSV-t, illetve JSON-összesítőt készít. A `--summary-only`
kapcsoló csak JSON-összesítőket ír. A `--generate` új
ötkoordinátás (X/Y/Z1/Z2/Z3) állapotokat mintáz. A `--collision pose` a névleges
gépgeometriát ellenőrzi statikus pózokban. Az STL-opció külön a fúvókacsúcs és a
modell közelségét becsüli. Az eredmények szimulációs megfigyelések, fizikai
minősítésük `NOT_VALIDATED`.

A v2.0.11 friss futásait és értelmezésüket a [kiadási headless
jelentés](headless_results/v2.0.11/README.md) tartalmazza.

## Forrás ZIP export

A projekt forráskódját a következő paranccsal lehet ZIP-be menteni:

```bash
.venv/bin/python export_source.py --output FiveAxis_Source.zip
```

A ZIP gyökerében az `export.log` rögzíti az export időpontját, a becsomagolt
forrásfájlokat, a kihagyott fájlokat, a kihagyás okát és a legutóbbi slicer
teljes futási idejét. A futó alkalmazás minden indításkor új
`slicer_runtime_XXXX.log` fájlba írja a teljes session eseményeit, és ezek a
fájlok is bekerülnek a ZIP-be.

A futási napló (`logs/slicer_runtime_XXXX.log`) a szeletelést és a hibákat is rögzíti:

- `layers_started` / `layers_finished` / `layers_cancelled` / `layers_dropped` / `layers_failed`:
  beállítások, rétegszám, idő, és hogy melyik réteg miért hibás vagy nem ellenőrizhető; export:
  `layers_exported`, `slice_exported`.
- `application_error`: váratlan hiba teljes hibaüzenettel, az utolsó gombnyomásokkal és a
  program állapotával; az ismétlődő hibát csak számolja.
- `previous_session_unfinished`: az előző futás összeomlott vagy kilőtték. Az összeomlás nyers
  szövege a `logs/slicer_runtime-crash-XXXX.log` fájlban marad.
- `stl_loaded`: fájlnév, méret, háromszögek, betöltési idő, és hogy mit javított a program a
  modellen; a későbbi átméretezés: `model_scaled`.
- `headless_finished`: hány pont jó, elérhetetlen vagy ütközik.
- `window_frozen` / `window_recovered`: az ablak 2 másodpercnél tovább nem válaszolt; mennyi ideig,
  és hol tartott közben a program.

A `message` mező magyar nyelvű összefoglaló.

Az aktív v2.0.12 forrás külön is exportálható:

```bash
.venv/bin/python versions/v2.0.12/source/export_source.py
```

A legutóbbi futási napló biztonságos csatolása:

```bash
.venv/bin/python versions/v2.0.12/source/export_source.py \
  --runtime-log --output FiveAxis_v2.0.12_Source.zip
```

A GUI-kockateszt (*Haladó* → **Kockateszt · élő nézet**) a Start / Pause / Stop
gombokkal léptethető; a régi STL-síkszeletelés és -pályakövetés a v2.0.12-ből kikerült
(a v2.0.11-ben és a git-történetben elérhető).

## Automatikus tárgyhelyezés (SLICE-TRIAL-01)

```bash
.venv-dev/bin/python -B scripts/slice_trial_01.py stl/random-part.stl
```

A modellt arra az oldalára fekteti, amelyik a legnagyobb felületen ér az asztalhoz, és stabilan
megáll rajta; közel egyforma oldalak közül a kevesebb támaszt kérő nyer. A furatok és az asztal
fölött lógó részek nem számítanak. A forgatás független a gép dőlési határától, és az STL fájl
nem változik. Kép és számok az előtte–utána állapotról: `headless_results/slice_trial_01/`.
A `--knowledge-store geometry_knowledge/geometry_knowledge.sqlite` a vizsgált helyzeteket a
tudástárba is elmenti. A GUI-ban még nincs benne.

### Teljes pályák vízszintes, döntött és régiós rétegekkel

```bash
.venv-dev/bin/python -B scripts/slice_trial_01_toolpaths.py stl/random-part.stl --regions random-part
```

Egy modellhez kiszámolja a teljes pályát (körvonal, furatokat kikerülő kitöltés, helyi
rétegvastagság, szálhossz) háromféleképpen: vízszintes rétegekkel; annyira döntött rétegekkel,
amennyire a gép az adott helyen engedi; és a `--regions` után megnevezett modelleknél régiókra
bontva, régiónként saját rétegekkel és dőléssel. Megmutatja, hol nincs a réteg alatt semmi, mi mire
épül, és mi akadályozza a nyomtatást. Egy terv csak akkor elfogadott, ha hiánytalan, nem kell hozzá
támasz, és a gép végig tudja járni. Gépi kódot nem ír, a GUI-ban még nincs benne. Egy futás
eredményét ez teszi a tudástárba: `--collect FUTÁS_MAPPA --knowledge-store TUDÁSTÁR`.

### Szálcsoportos ütemezés és helyi rétegvastagság (SLICE-TRIAL-02)

```bash
.venv-dev/bin/python -B scripts/slice_trial_02_beads.py stl/random-part.stl "stl/definy test snakes.stl" --regions "definy test snakes"
```

A fenti pályák mellé kétféle szálcsoportos ütemezést is kiszámol a megtartott régiós terv régióin (vagy
az egész modellen). A rétegek szigetei külön egységek, bennük a kontúr és a kitöltés külön csoport. Egy
csoport csak akkor kerül sorra, ha minden alátámasztása elkészült; ezt egy visszafelé épített függőségi
gráf dönti el. A program legfeljebb a megengedett magasságig halad előre, és ütközésnél visszalép.
Egyszer az egyenletes, egyszer a régiónként saját, 0,1–0,3 mm-es rétegekkel számol.

A kiírt pályát a programtól függetlenül visszaolvassa és ellenőrzi: szál fekszik-e szálon, mi fut a
levegőben, helyes-e az extrudálás, és mennyire fedi le a pálya a modell belsejét. Gépi kódot és
tudástárba semmit nem ír, a GUI-ban még nincs benne. Eredmények: `headless_results/slice_trial_02/`;
a korlátokat a `docs/reports/CHECKPOINT-07_REPORT.md` sorolja fel.

## Kódszerkezet

A közös szeletelő és az aktív gépszimulátor modulkapcsolatai az
[architektúra-leírásban](docs/ARCHITECTURE.md) követhetők.

## Teszt

```bash
.venv-dev/bin/python scripts/run_tests.py
```

A tesztcsoportok, a Qt headless beállításai és a mért eredmények a
[fejlesztői útmutatóban](DEVELOPMENT.md) szerepelnek. A nyitott feladatokat
prioritás szerint a [hibajegyzék](docs/BACKLOG.md) sorolja fel.
