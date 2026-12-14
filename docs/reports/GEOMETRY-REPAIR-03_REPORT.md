# GEOMETRY-REPAIR-03 – Automatikus helyi kontúrjavítás

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `6e32c4f` + nem véglegesített ADAPT-munkafa · 2026-12-14
**Előzmény:** [ADAPT-01.4](ADAPT-01.4_REPORT.md) · [ADAPT-01.5](ADAPT-01.5_REPORT.md) · [ADAPT-01.6](ADAPT-01.6_REPORT.md)
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt, a bizonyítékok a `headless_results/geometry_repair_03/` alatt vannak.
**Fizikai státusz:** `NOT_QUALIFIED`. Commitot, taget és pusht nem készítettem.

## 1. Eredmény

**Az Eiffel-torony javult.** Robusztus módban a két eset 93 szürke rétegéből 67 lett ellenőrzötten jó, 26 maradt bizonytalan.

| Eiffel, 0,2 mm, azimut 0° | Réteg | Szürke előtte | Szürke utána | Megjavult |
|---|---:|---:|---:|---:|
| Céldőlés 0° | 604 | 35 | **12** | 23 |
| Céldőlés 10° | 596 | 58 | **14** | 44 |

- **Semmi nem romlott el.** 36 rétegsor 13 729 korábban elfogadott metszete bitre azonos maradt. A tervezett síkok azonosak, elveszett vagy új hibás réteg nincs.
- **A változtatás mérete:** a legnagyobb igazolt elmozdulás 0,0276 mm (határ: 0,05), a legnagyobb megváltozott terület 0,000196 mm² (határ: 0,001).
- **A többi modellen nincs nyereség.** A vizsgált 15 másik modell szürke rétegeit az új lépés egy esetben sem tudta biztonságosan javítani. Ezeknek más az oka (7. pont).
- **Ára:** a teljes Eiffel-szeletelés 35–40%-kal tovább tart (8. pont).

## 2. Mi volt a szürke rétegek oka

**A kiindulás egyezik a feladattal.** Az eredeti síkokon újramérve 0°-nál 35 réteg volt `AMBIGUOUS_MATERIAL`, 10°-nál 54 `AMBIGUOUS_MATERIAL` és 4 `AMBIGUOUS_VERTEX`.

**Az Eiffel hálója nem hibás irányítású.** Egyetlen zárt, végig következetes test 147 604 lappal. A negatív körülfordulás ezért nem megfordított háromszöget jelez.

**A valódi ok egy mikroszkopikus visszahajlás.** Egy fal néhol túlfut a sarkon, majd néhány tized mikrométerrel odébb visszajön. A háló csúcsainak kerekítése okozza. A vágásban ez egy hosszú, rendkívül keskeny csík, amelyet a szabály kétszer fedettnek vagy kifordítottnak lát.

| Vitás helyek mérete | 0°, javított | 0°, maradt | 10°, javított | 10°, maradt |
|---|---:|---:|---:|---:|
| Metszet / vitás hely | 23 / 42 | 12 / 65 | 44 / 74 | 14 / 30 |
| Hossz, középérték (mm) | 0,0011 | 0,0160 | 0,0012 | 0,0281 |
| Hossz, legnagyobb (mm) | 0,492 | 0,994 | 0,474 | 0,940 |
| Átlagos szélesség, középérték (µm) | 0,10 | 0,09 | 0,06 | 0,09 |
| Szélesség felső korlátja, legnagyobb (µm) | 1,10 | 0,78 | 1,32 | 1,55 |
| Terület helyenként, legnagyobb (mm²) | 0,000097 | 0,000397 | 0,000102 | 0,000481 |
| Körülfordulás: −2 / −1 / 2 (cella) | 0 / 36 / 6 | 0 / 32 / 35 | 0 / 59 / 15 | 1 / 26 / 7 |

A szélességet két független módon adom meg: átlag = terület / fél kerület; felső korlát = a hely burkolójának szélessége. Az első a hajlított helyeket alábecsülheti, a második felülbecsüli. Minden hely réteg, sík, koordináta, háromszög, komponens, terület és döntés szerint a `grey_0.json` és `grey_10.json` fájlban van. Ahol egy érték nem mérhető (például az elmozdulás, ha a javítás már előbb elbukott), ott nincs adat, és nem nulla szerepel.

## 3. Mit csinál az új lépés

A javítás a meglévő ADAPT-lépések után, metszetenként egyszer fut. Kapcsolója, színe és ablaka nincs.

1. **Hálóirányítás (`slicing/mesh_orientation.py`).** Csak vitás metszetnél készül el, hálónként egyszer. A szomszédos lapok bejárását ellenőrzi, az anyag oldalát pedig a testek egymásba ágyazásából és a térfogat előjeléből igazolja. Következetes felületet sosem fordít meg, az STL-t nem írja át. Nyitott, elágazó vagy ellentmondó felületnél nem dönt.
2. **Helyi javítás (`slicing/local_repair.py`).** A vágás zárt görbéit a háló élein követi végig, majd csak a vitás cellák **belső éleit** veszi ki.
   - **Belső él:** a két oldalán ugyanaz az anyagállapot áll, miután a vitás cella a bizonyított oldalra került.
   - **Valódi határ:** a két oldala eltér. Ez mindig megmarad.
3. **Újraellenőrzés.** Az új kontúr végigmegy a meglévő elrendezés-, kontúr- és területvizsgálaton, a rétegsorban pedig a szomszédos párok vizsgálatán is. Ha bármelyik elbukik, a korábbi eredmény marad, naplózott indokkal.

**Határok, mindkettő a határértékkel együtt megengedett.**

| Határ | Érték | Mit számol bele |
|---|---:|---|
| Elmozdulás | 0,05 mm | Felső korlát a teljes szakaszokra, a belsejükre is, mindkét irányban |
| Vitás és megváltozott terület, külön-külön | 0,001 mm² | Az összes hely abszolút összege, a levágott szilánkokkal és a pontegyesítéssel együtt |

**Mit véd.** Minden görbéből pontosan egy, azonos irányú görbének kell maradnia. Ezért elutasítja a javítást, ha:

- két kontúr összeérne, vagy egy kontúr eltűnne;
- két külön test érintett;
- a hibahelyen belül másik kontúr van;
- a helynek második értelmezése is lehetséges;
- pontérintkezés maradna.

Szándékos rést, hidat, lyukat, szigetet és egyvonalas falat teszt véd. A javítás nem zár be nyitott hézagot, és nem egyesít átfedő testeket.

## 4. Javítások típus szerint

| Eiffel, robusztus mód | 0° | 10° |
|---|---:|---:|
| Új helyi kontúrjavítás, réteg / hely | 23 / 42 | 44 / 74 |
| Ebből levágott szilánk | 8 | 14 |
| Korábbi kis átfedés-egyesítés, réteg / hely | 7 / 11 | 10 / 16 |
| Újraépített metszet (ADAPT-01.4, csak metszetre számolható) | 5 | 10 |
| Irányítás-helyreállítás | 0 | 0 |
| Síkeltolás | 0 | 0 |
| Szomszéd miatt közvetve megjavult réteg | 0 | 0 |
| Maradt ellenőrizetlen | 12 | 14 |

A 67 új réteg mindegyikét saját javítás tette jóvá. A szomszédos rétegek állapota egyik modellen sem változott.

**Összegző sor a felületen, a meglévő réteginformációban:**

> 604 réteg · 53 kontúrjavítás · 5 újraépített metszet · 12 ellenőrizetlen réteg
>
> 596 réteg · 90 kontúrjavítás · 10 újraépített metszet · 14 ellenőrizetlen réteg

A számláló síkonként és helyenként egyszer számol. Az elutasított vagy megismételt próbálkozás és a gyorsítótárból vett eredmény nem növeli. A részletek csak a futásnaplóba kerülnek.

## 5. Független ellenőrzés

Mind a 67 új metszetet olyan kóddal ellenőriztem, amely sem a vágót, sem a javítót nem használja.

| Vizsgálat | Eredmény |
|---|---|
| Térszög a teljes háló körül, a kontúr két oldalán, 3988 pontban | **0 eltérés** |
| Nyers vágás → új kontúr, teljes metszet, szakaszonként 11 pont | legfeljebb 0,02756 mm |
| Új kontúr → nyers vágás, ugyanígy | legfeljebb 0,000011 mm |
| A legnagyobb javítások (0°: 73., 75.; 10°: 66. réteg) | korlát 0,0276 · 0,0264 · 0,0220 mm, mért 0,0276 · 0,0264 · 0,0163 mm |

**Egy eltérés, amelyet kivizsgáltam.** 14 metszeten a mért távolság nagyobb a naplózott korlátnál, legfeljebb 0,0021 mm-rel a kontúrtól (a táblázatban *). Ott a fal egy tűként kifut, majd visszatér. Ezeket nem az új javítás veszi ki, hanem az ADAPT-01.4 meglévő szabálya, amely a javítás nélküli metszeteken is így működik. A tűk két oldalán a mérés szerint üres tér van, két réteg (0° 104., 10° 116.) egy-egy, a kontúrtűrésnél keskenyebb csúcsa kivételével. **A naplózott korlát tehát csak a helyi javításra vonatkozik, nem a teljes metszetre.** A teljes metszetek eltérése így is a 0,05 mm-es határ alatt van.

**A mintavétel korlátai.** A távolságmérés mintapontokon alapul, ezért korlátot cáfolhat, de nem bizonyíthat. A térszög-vizsgálat a hibahelyek 1,5 mm-es környezetét nézi. A nyers vágáshoz 0,003 mm-nél közelebbi pontokat kihagytam, mert ott maga a vitás csík van.

## 6. A felület és a háttérfutás egyezése

| Összevetés (Eiffel 0° és 10°, snakes 0° és 30° / 85°; összesen 2322 sík) | Eredmény |
|---|---|
| GUI-rétegsor és headless rétegsor | minden rekord azonos |
| GUI-rétegsor és az egysíkos számítófolyamat | 2322 / 2322 azonos |
| GUI-rétegsor és a batch/szál közös vágója | állapot mindenhol azonos, hat kontúr eltér a tűrésen túl |

A hat réteg (0°: 100., 210., 399.; 10°: 112., 391., 396.) ugyanaz, mint az ADAPT-01.6-ban. Az eltérés legfeljebb 0,001 mm, és egyik sem frissen javított réteg.

**Batch és szálak (vízszintes, 0,2 mm, robusztus mód).**

| Modell | Batch | Szálréteg, jó / összes |
|---|---|---:|
| Eiffel | hibával áll meg a 69. rétegen | 590 / 605 (javítási szolgáltatás nélkül 562) |
| snakes | 535 réteg | 535 / 535 |
| random-part | 254 réteg | 254 / 254 |
| BE-body | 329 réteg | 329 / 329 |
| sanding_stick | 50 réteg | 50 / 50 |
| chainmail | 23 réteg | 23 / 23 |
| guinlet_flat_bottom | hibával áll meg az 1. rétegen | 66 / 293 |

**Az Eiffel batch továbbra sem fut végig,** mert a batch az első bizonytalan rétegnél megáll.

## 7. Modellek összevetése és a maradék okok

Nem elfogadott rétegek száma, azonos síkokon. A CPU-idők közös, terhelt gépen készültek, egymás után.

| Modell | Réteg | Legacy, előtte → utána | Robusztus, előtte → utána | Robusztus CPU (s), előtte → utána |
|---|---:|---:|---:|---:|
| Eiffel 0° | 604 | 0 → 0 | **35 → 12** | 183,0 → 285,1 |
| Eiffel 10° | 596 | 0 → 0 | **58 → 14** | 242,8 → 311,4 |
| snakes 0° | 534 | 36 → 36 | 1 → 1 | 10,0 → 10,0 |
| snakes 30° / 0° | 601 | nem futott | 0 → 0 | 9,1 → 8,9 |
| snakes 30° / 85° | 588 | nem futott | 0 → 0 | 9,7 → 9,8 |
| random-part | 253 | 0 → 0 | 0 → 0 | 2,2 → 1,8 |
| BE-body | 328 | 0 → 0 | 0 → 0 | 59,1 → 61,1 |
| sanding_stick 10 × 10 | 49 | 0 → 0 | 0 → 0 | 2,9 → 2,9 |
| art_vase_3 | 953 | 0 → 0 | 0 → 0 | 481,3 → 479,1 |
| albero_natale_1 | 949 | 0 → 0 | 1 → 1 | 366,0 → 367,2 |
| chainmail | 22 | 0 → 0 | 0 → 0 | 9,8 → 9,8 |
| dna-small | 15 | 0 → 0 | 13 → 13 | 3,0 → 4,7 |
| guinlet_flat_bottom | 292 | 0 → 0 | 227 → 227 | 243,8 → 255,2 |
| Baby_Yoda | 449 | 72 → 72 | 83 → 83 | 6,6 → 6,7 |
| KaeporaGaebora | 397 | 4 → 4 | 9 → 9 | 23,6 → 23,9 |
| koule1 | 53 | 25 → 25 | 25 → 25 | 21,7 → 25,4 |
| grogu_door_stop | 239 | 0 → 0 | 0 → 0 | 7,4 → 7,1 |
| Hairy_Lion_small | 259 | 0 → 0 | 9 → 9 | 79,0 → 82,1 |
| lattice_egg_lantern | 577 | 0 → 0 | 0 → 0 | 186,5 → 185,7 |

**Miért maradt szürke az Eiffel 26 rétege.**

| Ok | 0° | 10° | Jelentés |
|---|---|---|---|
| Elmozdulás a határ fölött | 69, 74, 79, 80, 81, 96 | 70, 71, 82, 83, 89, 93, 97, 109 | A fal 0,066–0,274 mm-rel fut túl a sarkon. |
| Kontúrok összeérnének | 70, 76, 77 | 84, 85, 86 | A vitás hely két külön kontúrt érint. |
| Pontérintkezés marad | 106, 107 | 92, 110 | A javítás után sem egyértelmű a csúcs. |
| Két értelmezés | 93 | 214 | A hely anyagnak és üresnek is olvasható. |

**A többi modell.**

- **Baby_Yoda, koule1, guinlet, KaeporaGaebora:** jellemzően nyitott vagy elágazó háló, ezért az anyag oldala nem bizonyítható; néhány rétegen a területhatár vagy a szomszéd réteg az ok.
- **dna-small, Hairy_Lion:** a vitás terület a határ fölött van, vagy kontúr fekszik a hibahelyen belül.
- **albero_natale_1 (1 réteg):** pontérintkezés.
- **snakes 0° (116. réteg):** az elmozdulás 0,059 mm, a határ 0,05.
- **Legacy mód:** egyik modellen sem változott. A legacy Eiffel nem szürke, mert ez a mód elfogadja az önmetszést; ez nem jelenti, hogy a metszet jó.

## 8. Futási idő

Az Eiffel robusztus mérései külön, egymás után futottak, más mérés nélkül.

| Mérés (valós idő, s) | Előtte | Utána |
|---|---:|---:|
| Teljes rétegsor, 0° | 134,6 | 181,5 |
| Teljes rétegsor, 10° | 142,7 | 200,4 |
| 35 szürke sík, 0°: középérték / legrosszabb | 0,67 / 6,5 | 1,03 / 10,5 |
| 58 szürke sík, 10°: középérték / legrosszabb | 0,79 / 2,9 | 1,40 / 4,9 |
| 12 eleve jó sík összesen | 2,55 | 2,18 |

A többletidő a javított metszetek teljes újraellenőrzése. Jó síkon a javítás el sem indul. A számítás a háttérben fut, a felület a korábbi módon használható és megszakítható.

## 9. Tesztek

| Kör | Eredmény |
|---|---|
| Célzott pipeline-tesztek (31 fájl) | 656 egyedi teszt, mind sikeres, kihagyás nincs (második kör) |
| Célzott GUI-tesztek (14 fájl) | 181 egyedi teszt, mind sikeres, kihagyás nincs |
| Ebből új | 33 + 1 csatoló (`test_local_repair`), 2 GUI-teszt |

- **Egy meglévő tesztet módosítottam.** A `test_section_service` tételesen felsorolja a megpróbált lépéseket. Az első körben ezért elbukott, mert az új, elutasított próbálkozás is megjelent a naplóban. Három esetnél ezt felvettem az elvárt listába. Az elvárt végállapot (`UNRESOLVED`) nem változott. Az első kör naplója: `tests_first/`.
- **Tesztregiszter:** három új bejegyzés, jóváhagyásuk `PENDING`. A korábbi tizeneggyel együtt 14 vár jóváhagyásra.
- **Teljes regresszió nem futott,** a feladat szerint.

## 10. Ismert korlátok

1. **26 Eiffel-réteg bizonytalan maradt.** A határokat nem lazítottam. Tizennégynél a fal 0,05 mm-nél többet fut túl a sarkon, ez már nem mikroszkopikus hiba.
2. **Az irányítás-helyreállítás valós modellen nem hasznosult.** Csak mesterséges próbatesteken igazolt, mert egyetlen vizsgált modellben sem volt bizonyíthatóan megfordított, zárt felület.
3. **A naplózott elmozdulási korlát** a régi szabály által kivett, nulla területű tűket nem tartalmazza (5. pont).
4. **A 0,05 mm és a 0,001 mm²** ideiglenes szoftveres határ, nem mért gépi pontosság.
5. **Hiányzó bemenet nem volt.** A felsorolt modellek mind megvoltak. A `sanding_stick` modellek közül a 10 × 10-es változat futott.

## 11. Futtatás és bizonyíték

```
.venv/bin/python headless_results/geometry_repair_03/grey_planes.py 0 10
.venv/bin/python headless_results/geometry_repair_03/verify.py 0 10
.venv/bin/python headless_results/geometry_repair_03/whole.py 0 10
headless_results/geometry_repair_03/run_all.sh && .venv/bin/python headless_results/geometry_repair_03/compare.py
headless_results/geometry_repair_03/run_rest.sh      # GUI, belépési pontok, batch és szál, tesztek
headless_results/geometry_repair_03/timing.sh
```

| Fájl | Tartalom |
|---|---|
| `base/`, `base_status.txt`, `base_sha256.txt` | a forrás és a munkafa a módosítás előtt |
| `mesh_probe.txt` | a modellek hálójának állapota |
| `grey_0.json`, `grey_10.json`, `sizes.json` | minden vitás hely és a méreteloszlás |
| `verify*.json`, `whole*.json`, `needles.txt` | független ellenőrzés |
| `runs/`, `compare.txt`, `compare.json` | előtte/utána rétegsorok, modell-SHA-val és síkokkal |
| `gui_export/`, `parity.json`, `headless_cases.json` | GUI, belépési pontok, batch és szál |
| `timing.txt`, `tests/`, `tests_first/` | idők, tesztnaplók |

**Új fájlok:** `slicing/mesh_orientation.py`, `slicing/local_repair.py`, `slicing/test_local_repair.py`, `ui/test_main_window_contour_repair.py`, `tests/test_local_repair.py`, ez a jelentés.

**Módosított fájlok:** `slicing/` alatt `contour_graph.py`, `geometry_arrangement.py`, `section_corrections.py`, `section_service.py`, `reference_layer_sequence.py`, `geometry_integration.py`, `test_section_service.py`; `ui/` alatt `layer_log.py`, `reference_plane_preview.py`; `scripts/test_id_registry.json`.

**Gyorsítótár:** a kulcs verziója `SECTION_SERVICE_V2`, és a hálóirányítás verzióját, valamint az új határokat is tartalmazza, ezért régi eredmény nem kerülhet elő.

**Git:** commit, tag és push nem készült. A munka alatt, 16:11 körül a fájlok bekerültek az indexbe, és egy commit-üzenet is megkezdődött. Ezt nem ez a feladat végezte, ezért nem változtattam rajta. A felhasználói beállítások, a tudástár és az eredeti modellek ellenőrző összege változatlan. Pályaképzés, támaszszabály, gépgeometria, kinematika és G-kód nem változott.

## 12. Részletes lista: a 67 új metszet

Minden sor esetében egyetlen értelmezés volt, az anyag oldala igazolt, és a térszög-vizsgálat hibát nem talált. * = az 5. pontban leírt tű miatt a mért érték nagyobb a helyi korlátnál.

| Dőlés | Réteg | z (mm) | Hibahely | Igazolt korlát (µm) | Mért eltérés, teljes metszet (µm) | Megváltozott terület (µm²) | Vizsgált pont |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0° | 71 | 14,200 | 1 | 1,68 | 1,65 | 1,31 | 60 |
| 0° | 73 | 14,600 | 2 | 27,58 | 27,56 | 101,69 | 60 |
| 0° | 75 | 15,000 | 4 | 26,41 | 26,39 | 165,39 | 59 |
| 0° | 78 | 15,600 | 3 | 2,40 | 2,39 | 0,95 | 60 |
| 0° | 85 | 17,000 | 4 | 1,28 | 1,27 | 2,29 | 59 |
| 0° | 86 | 17,200 | 3 | 2,57 | 2,56 | 0,97 | 59 |
| 0° | 97 | 19,400 | 2 | 0,27 | 0,36 * | 4,10 | 60 |
| 0° | 98 | 19,600 | 2 | 0,15 | 0,57 * | 1,09 | 59 |
| 0° | 102 | 20,400 | 1 | 0,19 | 1,40 * | 0,72 | 60 |
| 0° | 103 | 20,600 | 1 | 0,31 | 1,60 * | 1,22 | 59 |
| 0° | 104 | 20,800 | 1 | 0,44 | 1,81 * | 2,76 | 60 |
| 0° | 105 | 21,000 | 1 | 0,56 | 1,63 * | 1,37 | 60 |
| 0° | 161 | 32,200 | 2 | 5,65 | 5,64 | 1,20 | 60 |
| 0° | 162 | 32,400 | 1 | 3,00 | 2,98 | 0,23 | 60 |
| 0° | 163 | 32,600 | 1 | 1,71 | 1,70 | 0,09 | 60 |
| 0° | 164 | 32,800 | 1 | 0,65 | 0,64 | 0,01 | 60 |
| 0° | 219 | 43,800 | 5 | 2,34 | 2,32 | 0,25 | 60 |
| 0° | 261 | 52,200 | 2 | 2,19 | 2,18 | 15,56 | 60 |
| 0° | 262 | 52,400 | 1 | 1,62 | 1,61 | 0,65 | 60 |
| 0° | 263 | 52,600 | 1 | 1,57 | 1,55 | 0,65 | 59 |
| 0° | 264 | 52,800 | 1 | 1,22 | 1,20 | 0,36 | 60 |
| 0° | 265 | 53,000 | 1 | 0,81 | 0,80 | 0,16 | 60 |
| 0° | 266 | 53,200 | 1 | 0,41 | 0,40 | 0,04 | 58 |
| 10° | 52 | 10,457 | 1 | 0,33 | 0,31 | 3,11 | 60 |
| 10° | 53 | 10,660 | 1 | 1,31 | 1,29 | 53,67 | 60 |
| 10° | 54 | 10,863 | 1 | 1,33 | 1,30 | 87,43 | 60 |
| 10° | 55 | 11,066 | 1 | 1,07 | 1,06 | 0,17 | 60 |
| 10° | 58 | 11,676 | 2 | 0,17 | 0,15 | 0,05 | 60 |
| 10° | 59 | 11,879 | 2 | 1,59 | 1,57 | 0,50 | 60 |
| 10° | 60 | 12,082 | 2 | 3,00 | 2,98 | 1,37 | 60 |
| 10° | 61 | 12,285 | 1 | 3,34 | 3,33 | 1,08 | 60 |
| 10° | 62 | 12,488 | 1 | 2,45 | 2,44 | 0,75 | 60 |
| 10° | 63 | 12,691 | 1 | 1,56 | 1,55 | 0,35 | 60 |
| 10° | 64 | 12,894 | 1 | 0,67 | 0,66 | 0,04 | 60 |
| 10° | 66 | 13,300 | 1 | 22,00 | 16,28 | 13,44 | 58 |
| 10° | 68 | 13,707 | 1 | 7,20 | 1,36 | 196,32 | 60 |
| 10° | 69 | 13,910 | 3 | 3,44 | 3,43 | 0,67 | 60 |
| 10° | 72 | 14,519 | 3 | 2,37 | 2,35 | 0,36 | 60 |
| 10° | 81 | 16,347 | 1 | 4,34 | 4,31 | 0,43 | 60 |
| 10° | 88 | 17,768 | 1 | 0,49 | 1,08 * | 102,01 | 60 |
| 10° | 90 | 18,174 | 7 | 9,41 | 6,34 | 21,17 | 55 |
| 10° | 91 | 18,377 | 1 | 0,32 | 1,51 * | 0,54 | 60 |
| 10° | 94 | 18,987 | 2 | 2,43 | 2,42 | 0,18 | 60 |
| 10° | 98 | 19,799 | 1 | 0,26 | 0,46 * | 1,80 | 59 |
| 10° | 99 | 20,002 | 1 | 0,87 | 0,86 | 0,65 | 60 |
| 10° | 100 | 20,205 | 3 | 1,77 | 1,67 | 9,36 | 60 |
| 10° | 101 | 20,408 | 1 | 0,42 | 0,38 | 0,92 | 59 |
| 10° | 103 | 20,814 | 1 | 0,28 | 0,26 | 3,11 | 60 |
| 10° | 105 | 21,221 | 6 | 1,27 | 1,26 | 3,04 | 59 |
| 10° | 108 | 21,830 | 2 | 0,11 | 0,09 | 0,48 | 60 |
| 10° | 111 | 22,439 | 1 | 0,10 | 0,75 * | 0,25 | 59 |
| 10° | 113 | 22,845 | 2 | 0,04 | 1,27 * | 0,00 | 60 |
| 10° | 114 | 23,048 | 1 | 0,18 | 1,53 * | 0,02 | 59 |
| 10° | 115 | 23,252 | 1 | 0,32 | 1,80 * | 0,08 | 60 |
| 10° | 116 | 23,455 | 1 | 0,46 | 2,06 * | 1,56 | 60 |
| 10° | 117 | 23,658 | 1 | 0,59 | 0,58 | 0,31 | 60 |
| 10° | 118 | 23,861 | 3 | 1,29 | 1,19 | 12,12 | 60 |
| 10° | 152 | 30,766 | 2 | 6,15 | 6,14 | 1,30 | 60 |
| 10° | 153 | 30,969 | 2 | 2,83 | 2,81 | 0,22 | 60 |
| 10° | 154 | 31,172 | 1 | 1,39 | 1,38 | 0,05 | 60 |
| 10° | 253 | 51,277 | 3 | 3,27 | 3,26 | 2,58 | 60 |
| 10° | 254 | 51,480 | 2 | 2,04 | 2,03 | 0,38 | 56 |
| 10° | 255 | 51,683 | 1 | 1,67 | 1,66 | 0,80 | 60 |
| 10° | 256 | 51,887 | 1 | 1,44 | 1,43 | 0,55 | 59 |
| 10° | 257 | 52,090 | 1 | 0,98 | 0,97 | 0,25 | 60 |
| 10° | 258 | 52,293 | 1 | 0,52 | 0,51 | 0,07 | 58 |
| 10° | 259 | 52,496 | 1 | 0,06 | 0,05 | 0,00 | 55 |
