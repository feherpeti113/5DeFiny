# FiveAxis Slicer · Prioritásos hibajegyzék

A P1 a következő generálásban szükséges fejlesztői vagy szimulációs
alapjavítás, a P2 a lefedettséget és hordozhatóságot javítja, a P3
karbantartási feladat. A mechanikai mérések külön fizikai bemenetet
igényelnek.

| Prioritás | Tétel | Bizonyíték és hatás | Elfogadási feltétel |
| --- | --- | --- | --- |
| P1 | **FA-01 · Importálási sorrendtől függő belépési pont** | Külön folyamatban az `import core; import main; import core.ui.main_window as ui; print(ui.__file__)` parancs a gyökér régi nézetét adja. A már betöltött `core` csomagot a `sys.path` későbbi módosítása nem cseréli le. Az optimalizáló kerülőúton tölti be a kinematikát. | Az aktív és régi csomag egyértelműen importálható, a támogatott belépési pontok ugyanazt az aktív osztályt választják fordított importálási sorrendben is. |
| P1 | **FA-02 · Támogatott Python referencia** | A tiszta referencia 3.9.6, melynek Python támogatása lejárt. A Qt 6.7.3 és a NumPy 1.26.4 metaadatai alapján létezik újabb célverzió, de futás még nincs igazolva. | Kiválasztott, támogatott Pythonra tiszta telepítés, `pip check`, mind a 102 aktív teszt és importellenőrzés Intel és Apple Silicon macOS-en. |
| P1 | **FA-03 · Hiányos fizikai kalibráció** | A [mechanikai jegyzet](../versions/v2.0.11/MECHANICAL_VALIDATION.md) szerint a sín-, csúszka-, rudazat- és referenciaadatok egy része feltételezett vagy hiányzik. A tesztek geometriai szimulációt igazolnak. | Mért paramétertábla, visszamérhető referenciahelyzetek és dokumentált toleranciák. Az eredményt a meglévő offline szimulátorral kell összevetni. |
| P1 | **FA-08 · A radiális sínek gépi referenciarendszere** | A szimulátor közös asztalreferenciát használ. A sínirányok, a csatlakozási pontok és a Z-nullpontok szerelési mérése nyitott. [Hibajegy](../versions/v2.0.11/FA-08-RAIL-REFERENCE-FRAME.md) | Mért lábankénti szerelési adatok és visszamért referenciapózok. |
| P2 | **FA-04 · Ütközési modell pontossága** | A `collision.py` világkoordinátás AABB közelítést használ. Az elforgatott geometriák befoglaló doboza olyan térre is kiterjedhet, amely üres. | Rögzített valódi és téves kontaktuspéldák, mérhető hibaarány és az elfogadott geometriai határesetek tesztjei. |
| P2 | **FA-05 · Natív OpenGL lefedettség** | Az offscreen mód a CPU-s backendet futtatja. Az OpenGL-import sikeres, a grafikus kontextus, rajzolás és futás közbeni visszaesés megfigyelése még hiányzik. | Reprodukálható macOS asztali smoke teszt STL-betöltéssel, szeleteléssel, jelenetfrissítéssel és hibajelzéssel. |
| P2 | **FA-06 · Tesztadatok a gyökérexportban** | A teljes `--full` export tartalmazza a verziófájlt és az STL-tesztadatokat. A hagyományos forrásexport szűrt bemenete továbbra sem tartalmazza az STL-fájlokat. | A teljes ZIP kibontása után a verziófájl és a tesztadatok rendelkezésre állnak, a dokumentált parancs ugyanazokat a teszteket futtatja. |
| P3 | **FA-07 · Mátrix és archivált verziók leltára** | Az aktív ellenőrzés kézzel indított, az archív tesztekhez külön importgyökér kell. A történeti dokumentumok eltérően jelölik az aktív verziót. | Az aktív platformmátrix automatizált, a régi tesztek futtatása verziónként dokumentált és elkülönül, a történeti linkek egyértelműek. |
