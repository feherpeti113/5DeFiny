# FiveAxis Slicer v2.0.11 integrációs jegyzet

## Aktív indítási útvonal

A projekt gyökerében lévő `main.py` a `versions/v2.0.11/source` alatt lévő
PySide6 felületet tölti be elsődleges modulként. A v2.0.6 mentett állapot a
`versions/v2.0.6/` könyvtárban található.

Indítás:

```bash
.venv/bin/python main.py
```

## Integrált működés

- STL import és arányos méretezés a merev, 400×400 mm-es asztalhoz.
- Síkbeli külső kontúr narancssárgán, infill zölden jelenik meg.
- A követett kontúrpont piros, a fúvóka tengelye piros vonal.
- `Start`, `Pause`, `Stop` és pont/tick sebességvezérlő animálja a fejet.
- A geometriai célpont külön `FollowTarget` adatként marad meg; az aktuális
  TriPointBed Z1/Z2/Z3 végrehajtható szimulációs állapota ebből számolódik.
- A dőlés és forgás a merev asztal orientációját vezérli, nem a fej kúpját.
- A gépi pályakövetés a pályapont `nx/ny/nz` orientációját használja, fix fej-Z
  magassággal. Elérhetetlen célpontnál a lejátszás megáll és az utolsó érvényes
  gépállapot marad meg. A teljes szeletelt pálya külön vizualizációs előnézetben
  tovább fut, így a későbbi szintek megtekinthetők a gép mozgatása nélkül.
- A szimulációs Z1/Z2/Z3 határ egységesen `−50…300 mm`. A kezdő vizsgálati
  dőlés 5°, a 20°-os pálya külön explicit tesztérték.
- A teljes gép nézete a mesh és a szeletelt pálya összes szintjére automatikusan
  kiterjeszti a megjelenítési keretet.
- A `BuildPlateTransform` explicit gépi referencia-pontból képezi le az
  aktuátorokból számított merev asztalpózt. Ezt használja a mesh, a pálya, a
  lerakott anyag és a támaszpontok megjelenítése.
- A `CollisionWorld` a teljes STL-t külön jövőbeli hozzáférhetőségi ellenőrzésként,
  a lerakott pontokat pedig tényleges nyomtatási ütközésként kezeli. A piros
  tényleges ütközési keretek, a narancssárga jövőbeli STL-figyelmeztetések és a
  minimális távolság a nézetben megjelennek.
- A lerakott szakaszok külön véges anyagcellák és uniform spatial hash indexben
  vannak. Távoli szigetek és régi rétegek nem alkotnak közös befoglaló dobozt.
- A teljes STL és a fejburkolat/fűtőblokk között háromszög–AABB vizsgálat fut,
  az interpolált aktuátormozgás pedig szög-, fej- és aktuátortávolság alapján
  mintavételezett.

## Mechanikai korlát

A radiális sín–csúszka kinematika és a valódi CoreXY/Z hajtás biztonságos gépi
végrehajtása nincs validálva. A vizualizáció ezért csak szimulációs és
geometriai ellenőrzésre használható; ebből közvetlenül nem készülhet valós gépi
mozgás vagy nyomtatási parancs.

## Tesztmodell és ellenőrzés

Az automatikus követéshez használható a
`tests/fixtures/automatic_follow_cube.stl` 10×10×2 mm-es tesztkocka. A jelenlegi
ellenőrzés:

```bash
.venv-dev/bin/python scripts/run_tests.py
.venv/bin/python -m compileall -q main.py versions/v2.0.11/source core
```

Az aktuális eredményeket a [kiadási jegyzet](../versions/v2.0.11/README.md)
rögzíti. Az infill-sűrűség tesztje a második, konfigurálható réteget hasonlítja
össze. Az első réteg fix, 97,5%-os kitöltést kap.

Korábbi renderelési és optimalizálási mérések a [v2.0.4 teljesítményjelentésében](reports/PERFORMANCE_REPORT.md).
Az optimalizált viewport a v2.0.6 és v2.0.10 UI-forrásában is azonos elven működik;
a v2.0.3 referenciafájlai változatlanok maradtak (ma a `baseline-v2.0.10` git
tag `fiveaxis_work` archívumában érhetők el, lásd
[`versions/README.md`](../versions/README.md#archivált-anyagok)).

A grafikus asztali indítás PyQtGraph/OpenGL viewportot használ, a headless
tesztkörnyezet automatikusan a cache-elt Matplotlib fallbackre vált. A Qt/OpenGL
rajzolás továbbra is a főszálon történik; a numerikus gépállapot nem függ a
kirajzolási FPS-től.

Az aktív `export_source.py` a verzió forrásfája mellett becsomagolja a
runtime által a projekt root `core/` könyvtárából importált slicer, path,
optimalizáló, STL és runtime-log modulokat is.
Legutóbbi futási napló csatolása:

```bash
.venv/bin/python versions/v2.0.11/source/export_source.py \
  --runtime-log --output FiveAxis_v2.0.11_Source.zip
```

A csatolt log érzékeny kulcsait és abszolút útvonalait az exporter eltávolítja.

## STL-feldolgozás

Az STL-betöltés és a szeletelés `QThread`/`ModelJob` háttérfeladat.
A sikeres eredmény csak a GUI-szálon kerül a meglévő modellbe és pályába; hiba
esetén a teljes kivételszöveg látható, az előző sikeres modell megmarad.
Bináris és ASCII STL regressziós tesztek is vannak a projektben.
