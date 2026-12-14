# TASK-02.7 adatexport

UTC ellenőrzési idő: 2026-11-24T20:59:56+00:00

- ZIP: /Users/macbookpro/Downloads/FiveAxis-Slicer/2.7.x-latest.zip
- Méret: 192.865 MB (192,864,972 bájt)
- PNG: 15
- Generációs adatfájl: 23
- SQLite-forrás adat a csomagban: 22, ebből teljes pillanatkép: 22
- Exportált forrásrekord: 9,326,288; kihagyott: 0
- Generációk: G0 = COMPLETE_FOR_ALL_DEFAULT_POSITIONS, G1 = COMPLETE_FOR_ALL_DEFAULT_POSITIONS, G2 = COMPLETE_FOR_ALL_DEFAULT_POSITIONS, G3 = COMPLETE_FOR_ALL_DEFAULT_POSITIONS
- TASK-02.7.5 állapot: COMPLETE_FOR_ALL_DEFAULT_POSITIONS

## PASS

- A ZIP olvasható. Az összes fájl CRC-je, mérete és SHA-256 értéke egyezik a manifesttel.
- A változatlan bájtokkal exportált fájlok SHA-256 értéke egyezik a forrásból olvasott értékkel.
- Az adatfájlok formátumát és a pillanatképek SQLite-integritását a csomagolás előtt ellenőriztem.
- A ZIP megfelel a 200,000,000 bájtos méretkorlátnak.
- 88 forrás mérete, időbélyege és SHA-256 értéke egyezik az export előtti és utáni olvasáskor.
- 0 SQLite-pillanatkép bájtszinten egyezik a forrással, 22 eltérő fájlképet adott vissza a Backup API. Mindegyik pillanatkép átment az SQLite integritásellenőrzésén.
- A futási bizonyítékok befejezést jeleznek. Az ellenőrzéskor nincs aktív producer.
- A független ellenőrzés mind a 164 becsomagolt fájlt beolvasta, a 15 PNG-t dekódolta, a 22 SQLite-pillanatképet ellenőrizte, és az eredeti fájlként becsomagolt 66 állomány SHA-256 értékét egyeztette.

### Fejpozíciók

| Pozíció | Exportált állapot |
|---|---|
| C | COMPLETE |
| SW | COMPLETE |
| SE | COMPLETE |
| NW | COMPLETE |
| NE | COMPLETE |
| N | COMPLETE |

### Archivált futás

- Állapot: COMPLETE_FOR_ALL_DEFAULT_POSITIONS.
- Középső pozíció: [210.0, 210.0] mm.
- Vizsgált Z-tartomány: [-22.999999999999996, 137.0] mm.
- Újraellenőrzött korábbi ütközési pontok: 43746.
- Újonnan szabaddá vált pontok: 41913.
- N pozíció határellenőrzése: 59/60 sikeres.

### Aktuális futás

- Állapot: COMPLETE_FOR_ALL_DEFAULT_POSITIONS.
- Középső pozíció: [210.0, 210.0] mm.
- Vizsgált Z-tartomány: [-22.999999999999996, 137.0] mm.
- Újraellenőrzött korábbi ütközési pontok: 43746.
- Újonnan szabaddá vált pontok: 41913.

### Lezáró validáció

- A `hpfinal-8a8cfe7f6abe27d7f040` futás 2 134 512 rácspontot értékelt ki közvetlenül és 81 621 határintervallumot ellenőrzött. Az UNKNOWN rácspontok száma 0.
- Nyolc új határátmenetet rögzített. A résszonda 13 feloldatlan hézagsértést és egy aktuátorhatár-zsebet talált.
- A teljes `validation.sqlite` pillanatképet, a sémát, a statisztikát és a rétegzett mintákat is tartalmazza a ZIP.
- A változáslista a korábbi export időpontjához viszonyít. Magát a korábbi ZIP-et az összehasonlításhoz nem találtam.

## FAIL

- Nincs azonosított exporthiba.

## BLOCKED

- TASK-02.7.3 önálló Markdown-jelentés nem került a csomagba.
- TASK-02.7.4 önálló Markdown-jelentés nem került a csomagba.

## Kihagyások és rekordszámok

- Méretkorlát miatt kihagyott ZIP-bejegyzés: 0.
- Teljes adatbázisfájl helyett sémából, statisztikából és rétegzett mintából ábrázolt SQLite-forrás: 0.
- A rekordszámok forrásonként értendők. Különböző fájlok ugyanazt a fizikai mintát is tartalmazhatják.
- A kihagyások, a forrásutak, a hash-ek és a futás állapotjelzői a MANIFEST.json fájlban szerepelnek.
