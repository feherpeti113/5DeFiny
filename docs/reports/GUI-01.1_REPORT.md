# GUI-01.1 — A felület szerkezete

**Dátum:** 2026-12-09 · **Ág:** `evolve-03` · **Kiinduló HEAD:** `b2f4e15a` · **Commit:** nincs (kérésre)
**Bizonyítékok:** `headless_results/gui_01_1/` (képernyőképek, paraméter-megfeleltetés, tesztfutások)

## 1. Az új főablak

![MAIN lap betöltött modellel](../../headless_results/gui_01_1/screenshots/01_main_model.png)

| Rész | Hol van | Mi van benne |
|---|---|---|
| **STL kiválasztása** | felső sáv, bal | a meglévő STL-import gomb (ugyanaz a háttérbetöltés), a modell neve és háromszögszáma, a betöltés megszakítása, a méretarány |
| **Modell-előnézet** | középen | a meglévő négynézetes munkaterület, változatlanul (1 + 3 vagy 2 × 2) |
| **MAIN** | jobb oldalsáv, 1. lap | szeletelés a GUI-ban: referenciasík (sík, irány, azimut, dőlés, Z), a betöltött STL headless ellenőrzése, léptetés, rétegsorozat generálása és aktív rétege, exportok, állapot. Egy sor mutatja, milyen beállítással készül a következő rétegsorozat |
| **HEADLESS** | jobb oldalsáv, 2. lap | a headless futások (kalibrációs kocka, gépállapotok, napló-visszajátszás, STL-ellenőrzés, gömbkalibráció), az állapotok száma, a leállítás, a kimenet |
| **Eredmények** | jobb oldalsáv, 3. lap | gépállapot (célpozíció, fúvóka, hiba, orientáció) és a legújabb eredménymappák: headless futások, metszet- és rétegexportok. Csak olvas |
| **Beállítások…** | felső sáv, jobb | külön ablak hét füllel (2. fejezet) |

- Az üzenetsor (`path_status`) és a folyamatjelző eddig a rejtett bal oldalsávon volt, ezért nem látszott. Most a képernyő alján, állandóan látható.
- A bal oldalsáv („Gépvezérlés”, alapból rejtett) már csak a kézi gépvezérlést tartalmazza: tengelytáblázat, szimuláció frissítése, és az összecsukott GUI-kockateszt.
- A „Vezérlők elrejtése” gomb most a teljes jobb oldalsávot rejti el. Bármelyik lapgomb újra megjeleníti.
- Ha a MAIN lap „Headless” gombja elindítja a betöltött STL ellenőrzését, a program a HEADLESS lapra vált.

## 2. A beállítások ablaka

A fülek: **Gép**, **Extrudálás**, **Rétegek**, **Stratégia**, **Megjelenítés**, **Tudás** és **Hálózat**.

A régi vezérlőelemek kerültek át, nem új másolatok. Jelkapcsolataik megmaradtak, ezért egy változtatás pontosan úgy hat, mint korábban. Összesen **29 mentett paraméter** van; a teljes megfeleltetés: [`mapping.md`](../../headless_results/gui_01_1/screenshots/mapping.md) (géppel olvasható változat: `mapping.json`).

| Fül | Paraméterek | Honnan jöttek |
|---|---|---|
| Gép | gépprofil (+ határok), Klipper printer.cfg beolvasása (művelet, nem mentett) | bal oldalsáv |
| Extrudálás | extrudálási szélesség, rétegmagasság, max. túlnyúlás | jobb oldalsáv |
| Rétegek | rétegsorozat módja, S2-ütemezés, lépésköz, max. réteg | jobb oldalsáv |
| Stratégia | geometria-mód; kalibrációs kocka (6 érték); headless ütközésvizsgálat és STL-ráhagyás | jobb, illetve bal oldalsáv |
| Megjelenítés | nézetelrendezés, 3D gépnézet, 5 szeletnézet-kapcsoló, rétegnézet, hibás rétegek, előző réteg vetülete, STL-átlátszóság | munkaterület-sáv, bal és jobb oldalsáv |
| Tudás | geometriai tudás gyűjtése; a tudástár és a tanuló-adatbázis útvonala (csak kiírás) | jobb oldalsáv |
| Hálózat | nincs paraméter, csak egy megjegyzés: hálózati funkció még nincs | – |

Ami szándékosan maradt a helyén:
- a navigáció (sík, irány, dőlés, Z, aktív réteg), mert nem beállítás, hanem munka;
- a léptetés módja és sebessége, mert a lejátszó gombokhoz tartozik;
- a headless futás mérete (állapotok száma), mert a futás gombjaihoz tartozik.

**Mentés és betöltés** (`FIVEAXIS_GUI_SETTINGS_V1`, JSON):
- A **Mentés…** az összes paramétert kiírja; a fájl helyét te választod.
- A **Betöltés…** mindent vagy semmit tölt be:
  - ismeretlen kulcs, rossz típus, tartományon kívüli érték, nem létező választás vagy hibás fájl esetén semmi sem változik, és az ablak kiírja az okot;
  - a hiányzó kulcs megtartja a mostani értéket.
- A gépprofil töltődik be elsőként, mert ez adja a dőlési tartományokat. Ha utána bármi hibás, a profilváltás is visszaáll.
- Az **Alapértékek** az indításkori értékeket állítja vissza.
- Automatikus mentés nincs. Induláskor semmi nem töltődik be és semmi nem íródik.

## 3. Tesztek

| Futás | Eredmény |
|---|---|
| `gui` csomag, teljes (`run_tests.py --suite gui`, a végleges kóddal) | **COMPLETED: 167/167 OK**, 0 kihagyás (156 régi + 11 új) |
| `render` csomag, teljes | COMPLETED: 6/6 OK |
| `tests/test_active_source_export.py` (a főablakot listázza) | SUBSET_COMPLETED: 2/2 OK |
| `core/learning/test_fast_cube.py` (a főablakot betölti) | SUBSET_COMPLETED: 20/20 OK |

A többi csomag (pipeline, machine, learning, harness) nem futott teljesen; nem tölti be a módosított UI-modulokat.

**Új tesztek** (`core/ui/test_main_window_settings.py`, 11 db):
- a felső sáv részei;
- a lapváltás, amely megtartja a vezérlők állapotát;
- a bal sáv csak gépvezérlés, az üzenetsor alul;
- az Eredmények lap csak olvas, a legújabb mappa elöl;
- a hét fül sorrendje, az ablak nem modális és induláskor rejtett;
- minden paraméter pontosan egyszer, a saját fülén;
- a vezérlők a régi módon hatnak;
- a mentés–betöltés oda-vissza;
- 10 féle hibás fájlnál semmi nem változik;
- a profil elsőként töltődik, és hibánál visszaáll;
- a hiányzó kulcs megmarad.

Javítások a tesztek alapján:
- **Programhiba:** a „Beállítások…” gomb `clicked(bool)` jele a fül paraméterébe került. Lambdával javítottam.
- **Megjelenítési hiba** (a képernyőképen derült ki): a HEADLESS lapról kivett két sor címkéje egy pillanatig a gombok fölött maradt. Most azonnal eltűnik; ezt teszt is ellenőrzi.

**Régi tesztek, amelyeket a szerkezethez igazítottam.** Csak a „hol van” állítások változtak; a teszt-azonosítók nem.

| Teszt | Régi állítás | Új állítás |
|---|---|---|
| `test_headless_panel` · `test_simplified_sidebar` | kockabeállítás a headless panelen; méretarány a Haladó részben | Beállítások → Stratégia; felső sáv |
| `test_headless_panel` · `test_generate_and_stl_runs_use_the_active_profile` | a bal oldalsáv kinyílik | a HEADLESS lap jelenik meg |
| `test_main_window_layout` · `test_slice_controls_in_a_right_sidebar` | van `display` csoport | nincs `display` csoport; a kapcsolók a Megjelenítés fülön |
| `test_main_window_geometry_mode` · `test_selector_defaults_to_legacy_in_the_plane_group` | a sík-csoportban | a Stratégia fülön. A teszt neve így már pontatlan |
| `test_main_window_geometry_collect` · `test_off_by_default_and_then_only_read` | a sík-csoportban | a Tudás fülön |

**Tesztnyilvántartás:** új bejegyzés (#41, `GUI-01.1`, `suite:gui`, 11 azonosító), állapota **PENDING**, a te jóváhagyásodra vár. A nyilvántartás hash-e `c6586172…`.

## 4. Képernyőképek

`headless_results/gui_01_1/screenshots/`:
- `00`–`03`: üres főablak, MAIN betöltött modellel, HEADLESS, Eredmények;
- `10`–`16`: a hét fül.

A képek a `random-part.stl` modellel, `offscreen` Qt-platformon készültek (`make_screenshots.py`). Ott a 3D nézetek a beépített matplotlib-tartalékkal rajzolódnak; a valódi ablakban a gépnézet OpenGL-lel fut. A betűk a macOS-en kissé másképp nézhetnek ki.

## 5. Ami nem változott, és ami nyitott

- **Nem változott:** matematikai motor, szeletelőmag, headless futtató és gépprofilok. A változás négy fájlt érint: `core/ui/main_window.py`, `reference_plane_preview.py` (új, alapból kikapcsolt `settings_split` kapcsoló; önálló használatban a panel a régi), `headless_panel.py` (egy sor), és az új `settings_dialog.py`.
- **Szándékosan nincs:** új megjelenítés, pályamegjelenítés, hálózati funkció.
- **Nyitott:**
  - Az Extrudálás fülön csak a GUI meglévő rétegsorozat-paraméterei vannak. A headless pályatervezés (SLICE-TRIAL) szál-, filament-, kitöltés- és sebességértékei a GUI-ból még nem állíthatók.
  - A Klipper-fájl útvonala nincs a beállításfájlban.
  - Egy tesztnév pontatlan lett (3. fejezet).
  - A #41-es nyilvántartási bejegyzés jóváhagyásra vár.
- **Commit:** nincs.
