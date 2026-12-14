# ADAPT-01.5 – Közös metszetszolgáltatás

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `6e32c4f` + nem véglegesített ADAPT-munkafa · 2026-12-13
**Előzmény:** [ADAPT-01.1 / 01.2](ADAPT-01_REPORT.md) · [ADAPT-01.4](ADAPT-01.4_REPORT.md)
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a többi útvonal a repó gyökeréhez képest értendő.
**Fizikai státusz:** `NOT_QUALIFIED`. Az elfogadott metszet geometriai ellenőrzést jelent, nem nyomtathatóságot. Commit és tag nem készült.

## 1. Eredmény

A három automatikus metszetjavítás eddig csak a GUI rétegsorozatában működött. Most minden belépési pont ugyanazt az egy szolgáltatást hívja: a rétegsorozat, az egysíkos nézet, a `batch_slice.py` és a szálpróbák.

| Kérdés | Eredmény |
|---|---|
| Változott a GUI rétegsorozata? | **Nem.** A mellékelt ellenőrző mindhárom friss exportra `PASS`. Mind az öt esetben a teljes exportált sorozat azonos a módosítás előttivel. |
| Ugyanaz a metszet ablak nélkül? | **Igen.** Az öt sorozat minden rekordja egyezik a GUI-exportéval. |
| Ugyanaz a metszet egysíkos hívással? | **Igen**, mind a 2923 síkon bitre azonos. |
| Ugyanaz a metszet a sík- és szálszeletelőben? | Az állapot mind a 2923 síkon egyezik. A kontúr a 2829 elfogadott rétegből 6-nál tér el a tűrésnél jobban, legfeljebb 0,00101 mm-rel. Az ok ismert és régi (4. pont). |
| Mit nyer a headless út? | A snakes és a chainmail robusztus módban eddig hibával leállt, most végigfut. |

**Két dologról érdemes tudni:**

1. **Az egysíkos nézet lassabb lett a nem javítható síkokon.** A 35 szürke Eiffel-síkon a számítás középértéke 0,7 s-ról 2,5 s-ra, a legrosszabb 12,4 s-ról 52,3 s-ra nőtt, és ez alatt az ablak nem reagál. A tiszta síkokat ez nem érinti, és egy már kiszámolt sík újra azonnal megjelenik (9. pont).
2. **A legacy síkszeletelő néha hamis lyukat adott.** Ha a réteg közepe pontosan egy vízszintes lapra esett, nem létező lyuk kerülhetett a kontúrba. Ez régi hiba, ez a feladat javítja (5. pont).

## 2. Belépési pontok

| Belépési pont | Tényleges metszetfogyasztó | Tervezett sík | Állapot |
|---|---|---|---|
| GUI rétegsorozat | `reference_layer_sequence.LayerSequenceBuilder` → `geometry_integration.apply_to_layer_sequence` | a réteg teteje | a szolgáltatást használja, eredménye változatlan |
| GUI egysíkos nézet | `ui/reference_plane_preview._slice_plane` → `SectionService.section` | pontosan a kért sík | **új** |
| `batch_slice.py` | `slicer.generate_planar_segments` | a réteg közepe | **új** |
| `slice_trial_01_toolpaths.py`, `slice_trial_02_beads.py` | `slicing/layer_toolpath.layer_geometry` | a réteg közepe | **új** |
| `strand_01_trial.py`, `strand_02_trial.py` | `slicing/strand_graph.build` → `layer_geometry` | a réteg közepe | **új** |
| `slice_trial_01.py` | `LayerSequenceBuilder` (legacy mód) | a réteg teteje | **új** |

**Ahol nem alkalmazható:**

| Útvonal | Miért |
|---|---|
| `fiveaxis_headless.py` | Nem készít metszetet, csak a hálót készíti elő, és az STL-csúcsok magasságát olvassa. |
| `machine/calibration.py` | Egy kalibrációs kocka raszterét számolja. |
| `slicing/build_orientation.py` | Az első réteg metszete az orientáció összehasonlítására szolgál, pálya nem készül belőle. |
| `evolve_*`, `path_bridge_*`, `path_post_*`, `task_*` szkriptek | Lezárt, hash-hez kötött kutatási futások. A könyvtári alapérték kikapcsolt maradt, így az eredményeik reprodukálhatók. |

A geometriai modulok Qt és Matplotlib nélkül betölthetők, ezt teszt ellenőrzi.

## 3. Hogyan működik

Új modul: `slicing/section_service.py`, `SECTION_SERVICE_V1`. A javító algoritmusok, a határértékeik (0,001 mm² rétegenként összesen, 0,1 mm kiterjedés) és az újraellenőrzésük változatlan. A szolgáltatás csak a sorrendet és a jogosultságot rögzíti, egyetlen helyen.

| A metszet állapota | 1. próbálkozás | 2. próbálkozás |
|---|---|---|
| nem láncolható, a síkban lap van, és ismertek a réteg határai | másik vágás a rétegen belül (01.2) | kontúrgráf újraépítése (01.4) |
| nem láncolható, a síkban nincs lap | kontúrgráf újraépítése (01.4) | – |
| szabályos, de a robusztus mód `AMBIGUOUS_MATERIAL` okkal elutasítja | kis átfedés egyesítése (01.1) | kontúrgráf újraépítése (01.4) |
| szabályos, de a mód más okból elutasítja | kontúrgráf újraépítése (01.4) | – |
| elfogadott | nem nyúl hozzá | – |

- **Egy javítás vágásonként legfeljebb egyszer fut.** Egy már megítélt sorozat újbóli ellenőrzése nem változtat semmin.
- **A tervezett és a tényleges sík külön mező.** A réteg a tervezett magasságán marad akkor is, ha a vágás máshol történt.
- **Réteghatár nélkül nincs másik vágás.** Az egysíkos nézet mindig a kért síkot mutatja. Ha abban lap van, a metszet szürke marad (`NO_LAYER_BOUNDS`).
- **Más vágási magasság csak igazolt síkbeli lapnál megengedett**, és csak a tervezett vágás alatt.
- **Elutasított metszetből nem lesz pálya.** A batch az eredeti hibával áll le. A szálútvonalon a réteg `UNRESOLVED`: nincs szála, és nem támaszt alá semmit.
- **A bizonyíték csak belső naplóba kerül:** GUI-ban a futási naplóba, batch esetén a `section_corrections.json` fájlba, a próbáknál a futás mappájába. Új vezérlő, szín vagy felirat nincs.

**Gyorsítótárak.** A rétegsorozat gyorsítótára továbbra is csak nyers metszetet tárol. Az egysíkos nézet új, 64 elemű tárának kulcsában benne van a háló, a sík, a réteghatár, a mintavétel, a mód és szabályai, a javítások határértékei, a dőléshatár és az algoritmusok verziója. Az eredmény tárral és tár nélkül azonos. A `sequence_id` jelentése nem változott.

## 4. Azonos vágások összevetése

Robusztus mód, `S2_VARIABLE_TILT`, modellrámpa, 0,20 mm, névleges 0,40 × 0,20 mm, `config-v1.2` profil.

| Eset | Jó / szürke | Érvényes pár | Egyesítés / gráf | GUI előtte = utána | Ablak nélkül | Egysíkos | Sík- és szálszeletelő |
|---|---:|---:|---:|---|---|---|---|
| snakes 30° / 85° | 588 / 0 | 587 | 13 / 0 | azonos | azonos | 588/588 | 588/588 |
| Eiffel 0° / 0° | 569 / 35 | 603 | 7 / 5 | azonos | azonos | 604/604 | 601/604 |
| Eiffel 10° / 0° | 538 / 58 | 595 | 10 / 10 | azonos | azonos | 596/596 | 593/596 |
| snakes 0° / 0° | 533 / 1 (L116) | 533 | 9 / 0 | azonos | azonos | 534/534 | 534/534 |
| snakes 30° / 0° | 601 / 0 | 600 | 10 / 0 | azonos | azonos | 601/601 | 601/601 |

Az első három sor a megadott referenciákkal, az utolsó kettő a naplóból vett számokkal egyezik. A sík- és szálszeletelőt ugyanarra a síkra állítottam, mint a GUI-t (a réteg tetejére). Réteg teteje és réteg közepe között nem végeztem összevetést, mert az két különböző vágás.

**Az első eltérő réteg és az ok.** Eiffel 0°: a 100. réteg, utána a 210. és a 399. Eiffel 10°: a 112., a 391. és a 396. réteg.

- A háló néhány helyen a saját egyenesén visszafordul, ettől a kontúron nulla szélességű tüske keletkezik. A leghosszabb 0,00101 mm, a kontúrtűrés 0,0000121 mm.
- A GUI kontúrja megtartja a tüske csúcspontját, a síkszeletelő régóta törli.
- A tüskéktől eltekintve ezek a kontúrok is egybeesnek: a síkszeletelő kontúrja legfeljebb 9·10⁻¹⁶ mm-re van a GUI kontúrjától az Eiffel 0°-nál, és 4·10⁻¹⁵ mm-re a 10°-nál. A terület eltérése ezeken a rétegeken legfeljebb 7·10⁻⁹ mm².
- Az eltérés nem a mostani munkából ered, és az anyagot nem érinti. Nem javítottam, mert a GUI exportja megváltozna tőle.

## 5. Mit változtat a headless szeletelésen

Réteg 0,2 mm, vonalszélesség 0,4 mm, kitöltés nélkül. A „batch” oszlop a teljes modell szeletelése, a „szál” a jó rétegek száma.

| Modell | Mód | Batch előtte | Batch utána | Szál előtte | Szál utána | Változott réteg |
|---|---|---|---|---:|---:|---:|
| snakes | robusztus | hiba a 106. rétegen | **535 réteg** | 526 | **535** / 535 | 9 |
| snakes | legacy | hiba a 47. rétegen | hiba a 81. rétegen | 507 | 506 / 535 | 6 |
| random-part | robusztus | 254 réteg | 254 réteg | 254 | 254 / 254 | 0 |
| random-part | legacy | hiba a 191. rétegen | **254 réteg** | 254 | 254 / 254 | 1 |
| definy test | mindkettő | 433 réteg | 433 réteg | 433 | 433 / 433 | 0 |
| flower-vase | mindkettő | 818 réteg | 818 réteg | 818 | 818 / 818 | 0 |
| Fantastic_Crift | mindkettő | hiba a 126. rétegen | **126 réteg** | 125 | **126** / 126 | 1 |
| chainmail | mindkettő | hiba a 8. rétegen | **23 réteg** | 23 | 23 / 23 | 2 |

- **A tiszta rétegek bitre azonosak.** A `strand_01_trial.py` random-part futásának szálai, azonosítói és orientációi bájtra megegyeznek a 2026-12-10-i futáséval.
- **Legacy snakes, szálak: egy réteggel kevesebb.** Három réteg (89., 117., 120.) elveszett, kettő (111., 116.) megjavult. A három réteget a régi kód úgy mentette meg, hogy más magasságban vágott, pedig a síkban nem volt lap. Ezt a feladat tiltja. A rögzített szálpróbák robusztus módban futnak, azokat ez nem érinti.
- **A legacy snakes batch továbbra is hibával áll meg,** mert a háló nyitott.

**Hamis lyuk a legacy és a normalized síkszeletelőben.** Lépcsős próbatest, 0,8 mm-es réteg: a réteg közepe pontosan a lépcső vízszintes lapjára esett, és a szeletelő egy nem létező, 3 mm sugarú lyukat tett a kontúrba, hibajelzés nélkül. A szolgáltatás az ilyen vágást most meghatározatlannak veszi, ahogy a GUI is, és a rétegen belül lejjebb vág. Ilyen rétegeknél a legacy batch kimenete megváltozhat.

## 6. Eiffel 10°: a 0,099988 mm-es legkisebb síktávolság

| Mennyiség | Teljes pontossággal |
|---|---|
| Mért legkisebb távolság (10.–11. réteg) | 0,09998768279846038 mm |
| Dőlés | 1,886329° → 2,095825° |
| Függőleges rés ugyanott | 0,10005461320525821 mm |
| A rámpa által megengedett legkisebb függőleges rés (0,5 · 0,2 / cos 1,886329°) | 0,10005421953681787 mm |
| Ugyanez a rés az alsó sík normálisa mentén | 0,1000003934551108 mm |
| Ugyanez a rés a felső sík normálisa mentén | 0,09998768279846039 mm |
| A párellenőrzés tűrése | 0,00000014353857 mm |

**Magyarázat.** A rámpa a függőleges rést korlátozza, és a korlát teljesül. A párellenőrzés viszont a következő, kicsit jobban dőlő sík normálisa mentén mér. Ez a 0,1 mm-t cos(felső) / cos(alsó) arányban csökkenti, ezért a lehetséges alsó határ 0,09998728939336013 mm.

**Értékelés.**

- A távolság valóban 0,1 mm alatt van, 0,0000123 mm-rel. Ez a párellenőrzés tűrésének körülbelül 86-szorosa, tehát nem kerekítési hiba, és nem kerekítettem 0,1 mm-re.
- A sorozat tíz párjánál kisebb a távolság 0,1 mm-nél.
- A párok azért `VALID` állapotúak, mert a síkok sorrendje helyes és a távolság pozitív. Ezt vizsgálja a meglévő szabály, 0,1 mm-es alsó határa nincs.
- Ezen a két rétegen egyetlen javítás sem futott.
- Az érték két sík távolsága egy pontban, **nem lerakott rétegvastagság**. A kérdés nyitva marad: ha a 0,1 mm a normális mentén is alsó határ, a rámpa szabályát kell módosítani.

## 7. Tesztek

| Kör | Eredmény |
|---|---|
| Célzott pipeline-tesztek (29 fájl) | 609 egyedi teszt, mind sikeres, kihagyás nincs |
| Célzott GUI-tesztek (12 fájl) | 162 egyedi teszt, mind sikeres, kihagyás nincs |
| Ebből új | 18 + 1 csatoló (`test_section_service`), 1 GUI-teszt |
| Javítás nélküli könyvtári hívás a `6e32c4f` verzióval szemben | 11 / 11 eset SHA-256-ja azonos |

Az új tesztek kis, determinisztikus próbatesteken fedik le mindhárom javítást, az elutasítást, a változatlan tiszta réteget, a hiányzó réteghatárt, a lyukat és az egymásba ágyazott kontúrt, az ismételt alkalmazást, a gyorsítótár érvénytelenítését, a pályákba és szálakba jutást, valamint az azonos vágást minden belépési ponton.

- **Egy meglévő GUI-tesztet módosítottam.** A „egy állapotváltás = egy szeletelés” teszt a `slice_at` hívásait számolta, a nézet viszont már a szolgáltatáson át a `slice_mesh` függvényt hívja. Az elvárás nem változott.
- **Tesztregiszter:** `4c8dbcee…`, három új bejegyzés, jóváhagyásuk `PENDING`. Az előző ADAPT-feladatokkal együtt nyolc bejegyzés vár jóváhagyásra.
- **Teljes regresszió nem futott,** a feladat szerint.

## 8. Futási idők

Valós idő másodpercben. A GUI-sorok terheletlen gépen, egymás után futottak, a többi terhelt gépen mért processzoridő.

| Mérés | Előtte | Utána |
|---|---:|---:|
| GUI, snakes 30° / 85° (2 futás) | 15,9 · 15,5 | 15,8 · 15,3 |
| GUI, snakes 0° / 0° (2 futás) | 14,7 · 14,9 | 15,7 · 14,9 |
| GUI, snakes 30° / 0° (2 futás) | 13,7 · 13,7 | 13,5 · 13,9 |
| GUI, Eiffel 0° / 0° (1 futás) | 392,2 | 402,9 |
| Batch, flower-vase robusztus | 80,2 | 76,1 |
| Batch, random-part robusztus | 2,6 | 2,7 |
| Batch, snakes robusztus | hiba 2,9 s után | 25,8 |
| Egysíkos nézet, 35 szürke Eiffel-sík, középérték | 0,7 | 2,5 |
| Egysíkos nézet, 35 szürke Eiffel-sík, legrosszabb | 12,4 | 52,3 |
| Ugyanaz a sík másodszor, középérték | 0,7 | 0,004 |

A rétegsorozat ideje a mérési zajon belül nem változott. Az Eiffel 10° esetet csak terhelt gépen mértem (607,5 s előtte, 656,2 s utána), ezért az nem összehasonlítható. Teljesítményt nem módosítottam.

## 9. Ismert korlátok és döntésre váró kérdések

1. **Egysíkos nézet lassú síkjai.** Javaslat: a nem javítható síkok számítása kerüljön háttérszálra, külön feladatban. A mostani feladat a teljesítmény-átalakítást kizárta.
2. **Átfedő testek egyesítése.** Továbbra sem történik meg, ezért marad szürke az Eiffel 35, illetve 58 rétege. Javaslatom: maradjon így.
3. **A 0,1 mm-es kiterjedési határ** megerősítésre vár.
4. **A nyolc `PENDING` tesztregiszter-bejegyzés** jóváhagyásra vár.
5. **Nem ellenőrzött:** a `slice_trial_01_toolpaths.py`, a `slice_trial_02_beads.py` és a `strand_02_trial.py` teljes futása valódi modellen. A közös `layer_geometry` függvényüket a fenti modelleken mértem, a szkripteknél csak az indulást próbáltam ki.

## 10. Bizonyíték és git-állapot

Minden a `headless_results/adapt_01_5/` mappában van:

| Fájl | Tartalom |
|---|---|
| `base_status.txt`, `base_sha256.txt` | a munkafa a módosítás előtt |
| `gui_pre/`, `gui_post/`, `check.txt` | GUI-exportok előtte és utána, az ellenőrző kimenete |
| `parity*.json`, `parity_detail.txt` | azonos vágások összevetése, az eltérő rétegek részletei |
| `headless_cases.json` | batch és szál előtte-utána |
| `strand_01_random_part/` | a szálpróba megismételt futása |
| `min_distance.json` | a legkisebb síktávolság teljes pontossággal |
| `single_plane_cost.txt`, `timing.txt` | idők |
| `tests/` | tesztfutások jegyzékei |

**Új fájlok:** `slicing/section_service.py`, `slicing/test_section_service.py`, `tests/test_section_service.py`, ez a jelentés.

**Módosított fájlok:** `slicer.py`, `slicing/` alatt `contour_graph.py`, `geometry_integration.py`, `layer_toolpath.py`, `reference_layer_sequence.py`, `section_corrections.py`, `strand_graph.py`, `test_geometry_integration.py`; `ui/` alatt `reference_plane_preview.py`, `test_main_window_geometry_mode.py`, `test_main_window_reference_plane_preview.py`; `batch_slice.py`; `scripts/` alatt `slice_trial_01.py`, `slice_trial_01_toolpaths.py`, `slice_trial_02_beads.py`, `strand_01_trial.py`, `strand_02_trial.py`, `test_id_registry.json`.

**Git:** minden változás véglegesítetlen, semmi nincs stage-elve. A `fiveaxis-beallitasok.json`, a `geometry_knowledge.sqlite`, az `ADAPT-01.5/` mappa és a korábbi GUI-exportok érintetlenek. Gépgeometria, támaszszabály, kinematika és ütemezés nem változott. Az ADAPT-01.6 nem kezdődött el.
