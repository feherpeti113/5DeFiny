# GEOMETRY-CLOSEOUT-01 – Az FD03, GR01/02, GI01 és PR01 változásainak lezárása

**Állapot:** kész (2026-12-06). A tulajdonos a 16–26. registry-bejegyzést jóváhagyta (1. fejezet). A munka az `evolve-03` ágon, commit nélkül maradt.

**Minősítés:** csak geometria. A fizikai státusz `NOT_QUALIFIED`, gyártásra `NOT_READY`. Nem készült G-code, nem volt gépmozgás, teljes regresszió, stage, commit vagy tag. A tesztfutások részhalmazok (`SUBSET_COMPLETED`), nem PASS.

**Futáskönyvtár:** `headless_results/geometry_closeout_01/run_20261206T1930Z_closeout/`, a továbbiakban `RUN/`.

## 0. Röviden

1. **A registry rendben van, és mind a 26 bejegyzése jóváhagyott.** A nyolc függő bejegyzést (16–23.) ellenőriztem, a feladat három újat tett hozzá (24–26.). A tulajdonos mind a tizenegyet jóváhagyta.
2. **Az STL-költözés hibái megszűntek.** A 36 érintett teszt a valódi munkakönyvtárban lefut. A költözés nem két, hanem hét tesztfájlt érintett; mind javítva.
3. **A PR01 tudástára bekerült az éles tudástárba:** 875 új megfigyelés, egy sem veszett el. Másodszorra az összefésülés semmit nem ad hozzá.
4. **A GUI gyűjthet geometriai tudást** (alapból kikapcsolva), a batch pedig a `stl/` mappából dolgozik.
5. **Legfontosabb nyitott hiba:** a GUI ritkán befagyhat STL-betöltéskor (6. fejezet). Régi hiba, ebben a feladatban nem javítottam.

## 1. Tesztregistry

### A tulajdonos jóváhagyása (2026-12-06)

A 16–26. bejegyzés jóváhagyva. A jóváhagyás szövege és hatóköre: `headless_results/geometry_closeout_01/approval_20261206/approvals.json`.

| Registry | SHA-256 |
|---|---|
| Amelyre a jóváhagyás szólt | `3a3a06de09def96e9563b9e2f7c3907336ddee0ac6108af52c0290863098dda9` |
| **Jelenlegi, a jóváhagyás beírása után** | `1edf8b3a8d6ade4deeff78c8f41542ea98f4b84777f0ac4671e41e951e4ac4cf` |

A két változat között csak a tizenegy bejegyzés `reviewed` mezője tér el. A jóváhagyott bejegyzések hash-ei, a beírás előtti állapotban:

| # | Feladat | Hatókör | Teszt | A bejegyzés SHA-256 értéke |
|---|---|---|---|---|
| 16 | GR02 | `suite:pipeline` | 1 | `a5069ef9153868ee101fc34e93fbd4fd8d4d614fcfbf950c2f4247202cf4f2a3` |
| 17 | GR02 | `child:tests/test_geometry_repair.py` | 47 | `e3730f93f83dc35b10a86adb2f3f2fe5162572bc707fbbe430f50fadf263b4cf` |
| 18 | GI01 | `suite:pipeline` | 2 | `9423c6d3bbd18654e2a9a9e1c141b36beb5158d388b23aa08e2da67c2f3d89b2` |
| 19 | GI01 | `child:tests/test_geometry_integration.py` | 17 | `bd171b9614d486b9ed58cc020e0887abf6a8b683ee863f26b6528e48d8266825` |
| 20 | GI01 | `child:tests/test_deposition_support.py` (FD03) | 11 | `ea2abe7fb1aade4a2963a86e1fd9cc41fb34951f39d15c56f338fb69d5dfb68b` |
| 21 | GI01 | `suite:gui` | 2 | `eefeea9aad00f83d677d153a7c5bc199ccdf7fbfca88b39478d7b14a5f577f83` |
| 22 | PR01 | `suite:pipeline` | 1 | `4cda1327095dded8ca0da53dc985819b880d55ff4a6666689d9d7c009030af42` |
| 23 | PR01 | `child:tests/test_perimeter_normalization.py` | 40 | `2d0cfcee6c351b4bb5d7b3e24f58a8f64a5bd1dcf6453b4b6d5b5dea815ea556` |
| **24** | **CLOSEOUT** | `suite:pipeline` | 1 | `63bf43fe04bee56421dec920b649261efdd77e80f375ced3c58c27f5b1cef13b` |
| **25** | **CLOSEOUT** | `child:tests/test_geometry_closeout.py` | 23 | `8293b6c21fba175dc085c4bf3d9515a593b43bdf11534f73ff352c0582fb0c88` |
| **26** | **CLOSEOUT** | `suite:gui` | 5 | `3a4c779a5fc35d59f8df4ec7ffef9b18b382b02254e497b747e9eccd9035a7a4` |

A 16–17. bejegyzésben korábban `AGENT-REVIEWED` állt. Ez nem számított felhasználói jóváhagyásnak, ezért erre a kettőre is kellett a döntés.

### Mit ellenőriztem

A feladat elején a registry SHA-256 értéke `59411140f2420bec1dad58148a00eaee2872a07ea41f928fb791be597e430649` volt, 23 bejegyzéssel. A régi `a9c1d251` auditot nem használtam alapnak.

| Vizsgálat | Eredmény |
|---|---|
| Visszajátszás a rögzített alapállapotokból | előtte 42/42, utána 43/43 hatókör egyezik |
| Jóváhagyott 1–15. bejegyzés | azonos a HEAD registryjével |
| Felfedezett tesztek a registryvel összevetve | mind a hat csomag egyezik, a feladat előtt és után is |
| Függő mennyiség (16–23.) | 115 gyerekteszt, 4 wrapper, 2 GUI-teszt; egyezik a feladatkiírással |
| Gyerektesztek azonosítói | a forrás, a registry és a korábbi futások egyeznek |
| 16–23. bejegyzés a feladat után | változatlan |
| Új 24–26. bejegyzés | az azonosítók egyeznek a forrással, és mind a 29 teszt sikeresen lefutott |

Forrás: `RUN/registry_review/review.json`, `RUN/registry/`. A `review_post.json` `gui_source_ids_equal: false` mezője nem eltérés: az a próba csak a GI01 GUI-fájlját ismeri. A 24–26. bejegyzést a `review_post_24_26.json` ellenőrzi.

### A 40 perimeter-teszt átnézése

A tesztek valódi ellenőrzéseket végeznek, üres teszt nincs köztük. A biztonsági ágakat viszont hiányosan fedték: a PR01 saját 23 mutációján felül kipróbált 13 szándékos hibából **7-et nem vettek észre**.

- Hatot a most írt `PerimeterFailClosedTests` kiszűr.
- A hetedik nem valódi hiba: olyan feltételt módosít, amelyet a kód soha nem ér el.

A 40 teszt egyike (`test_batch_flag`) a gitben még nem szereplő `batch_slice.py`-t használja, ezért annak a következő checkpointban benne kell lennie.

## 2. Az STL-fájlok költözése

**Előtte** (`RUN/tests_pre/`): a két ismert modulon kívül a `test_headless_profiles`, a `test_headless_panel`, a `test_machine_profile_gui` és a `test_main_window_reference_plane_preview` is elbukott. A `test_profile_regressions` szintén a gyökérmappából olvasott.

**Megoldás:**
- A tesztek négy rögzített fájlt használnak a `tests/fixtures/` mappából. Ezek bájtra azonosak a HEAD-ben lévő eredetikkel.
- A program és a szkriptek először a `stl/` mappában, utána a gyökérben keresnek (`core/model_files.py`).
- A tesztazonosítók és az elvárások nem változtak. A `stl/` fájljaihoz nem nyúltam, a gyökérbe semmit nem tettem vissza.

**Utána:** a 36 érintett teszt a valódi munkakönyvtárban sikeres (`RUN/tests_step2/`, majd `RUN/tests_post/`).

**Hivatkozások** (`RUN/path_audit/`): 360 fájl 449 hivatkozásából az aktív kódban nincs hiányzó útvonal. 15 történeti szkript (EVOLVE-02B/03, PATH-BRIDGE-01B/01C, VIS-01–03, MATH-04–11) továbbra is a gyökérben keresi az STL-eket. Aktív teszt nem használja őket, ezért változatlanul hagytam mindet.

## 3. Bizonyítékok és tudástár

### GI01-pillanatképek
Két azonos nevű fájl felülírta egymást a GI01 mentésében. A javított másolat teljes relatív útvonalakkal a `RUN/gi01_snapshot_repair/` mappában van; mind az 5 új és 9 módosított fájl hash-e egyezik. Az eredeti GI01-mappa változatlan.

### PR01-bizonyítékok
A 223 ellenőrzőösszeg mind egyezik. A 10 javított és 7 változatlan metszetet újraszámoltam, az eredmény azonos.

**Helyesbítés a PR01-riporthoz.** A riport szerint „a 102 metszetből egyet” utasít el a kontúrellenőrzés. Helyesen:

> 103 mintavett metszet = 102 kiértékelt (92 változatlan + 10 javított) + 1 offset előtti elutasítás (deer_doe 10. réteg, `AMBIGUOUS_VERTEX`).

A PR01-riport szövegét nem írtam át.

### Összefésülés az éles tudástárba
Biztonsági mentés, próba másolaton, majd éles futás; a két eredmény azonos (`RUN/knowledge_merge/`).

| | Előtte | Hozzáadva | Utána |
|---|---|---|---|
| Szabály | 14 | 5 | 19 |
| Paraméterkészlet | 2 | 2 | 4 |
| Megfigyelés | 1653 | 875 | 2528 |
| Gyűjtés | 56 | 16 | 72 |
| Eredetrekord | 1741 | 879 | 2620 |

- Az integritás- és idegenkulcs-ellenőrzés hibátlan; a második összefésülés 0 sort adott hozzá.
- Az éles tudástár SHA-256 értéke: `463da2bcaf9e94d210d965abe15c656ec6880640b9c6e2bac28361f00afc2042`.
- A mentés: `RUN/knowledge_merge/geometry_knowledge.pre_merge.backup.sqlite`.
- A PR01 saját tára és a `learning_db/` nem változott.

### Melyik szakasz hibázott
A tudástár lekérdezése most szétválasztja a szakaszokat:

| Szakasz | Kiszámolva | Hiba vagy elutasítás | Csak jelentve |
|---|---|---|---|
| Háló | 57 | 1093 elutasított javítás | – |
| Modell | 55 | – | – |
| Metszet | 228 | 364 | – |
| Offset | 34 | 28 | 669 |

A 669 „csak jelentett” eset eltűnt vagy kettévált vékony részlet. **Ez nem siker és nem hiba, és nem bizonyítja, hogy az alkatrész gyártható.**

## 4. GUI és batch

| Terület | Változás |
|---|---|
| GUI, tudásgyűjtés | Új jelölőnégyzet: „Geometriai tudás gyűjtése”, alapból ki. Kikapcsolva a program csak olvassa a tudástárat. |
| Mit ment | Befejezett normalizált vagy robusztus betöltést, elutasított modellt, teljes és nem átméretezett rétegsorozatot. Megszakított számítást nem. |
| Hogyan ment | Egy tranzakcióban, ismétlés nélkül. Mentési hiba nem állítja meg a GUI-t. |
| GUI, fájlválasztó | A `stl/` mappában nyílik. |
| Batch | Fájlnév nélkül a `stl/` modelljeit veszi, ha ott nincs, a gyökérét; kis- és nagybetűtől függetlenül, rögzített sorrendben. A megadott fájlok elsőbbséget élveznek. |
| Batch, tudásgyűjtés | Az elutasított modelleket és a perimeter-javítás adatait is menti. |

**Perimeter-normalizálás:** csak a Python API-ban és a batchben kapcsolható be, mert ezek szeletelnek ténylegesen síkrétegekre. A headless pózminta és a GUI nem készít perimetert, ezért ott nincs ilyen kapcsoló; ezt teszt is ellenőrzi.

Menet közben javított hiba: sérült tudástárfájl esetén a keresés kivételt dobott, most üres eredményt ad.

## 5. Tesztek

| Futás | Eredmény |
|---|---|
| `RUN/tests_post/` | 202 pipeline- és 72 GUI-teszt sikeres, 0 kihagyás, `SUBSET_COMPLETED` |
| `RUN/tests_post_b/` | 5 pipeline- és 21 GUI-teszt sikeres, 0 kihagyás, `SUBSET_COMPLETED` |
| `RUN/discover_post/` | pipeline 159, machine 325, learning 133, render 6, gui 93, harness 124; mind egyezik a registryvel |
| `RUN/mutation_closeout_b/` | 50 mutációból 49-et kiszűrtek a tesztek; az egy kivétel az 1. fejezetben említett elérhetetlen feltétel |

A GUI mind a 93 tesztje lefutott, de két részletben, ezért ez sem számít csomageredménynek. A machine, learning, render és harness csomag nem futott.

## 6. Nyitott kérdések

1. **A GUI ritkán befagyhat STL-betöltéskor.** A háttérszál a Qt-objektum törlésekor, a főszál egy időzítő bekötésekor egymásra várhat. Egy tesztfutás emiatt le is állt (`RUN/gui_deadlock_sample.txt`). Régi hiba: `main_window.py` 1388. sor (a HEAD-ben 1222.), `worker.finished.connect(worker.deleteLater)`. Javaslat: a törlést a főszál végezze a `_model_job_finished`-ben. A termékkódot nem módosítottam, csak az új tesztet írtam meg úgy, hogy elkerülje.
2. **Kontúrhibák:** az `AMBIGUOUS_VERTEX` és a PR01-ben felsorolt többi hiba nyitott. A javításukat nem kezdtem el.
3. **Elutasításnak számító programhiba:** betöltéskor minden `ValueError` geometriai elutasításként kerül a tudástárba, akkor is, ha kódhiba okozta.
4. **Átfedő megfigyelések:** a GI01- és PR01-futás néhány jelenséget más tartalommal is rögzített. 14 korábbi sort a lekérdezés most offsethibának sorol be; maguk a sorok nem változtak.
5. **macOS fájlszűrő (GUI-STL-01):** továbbra is hátralék.
6. **15 történeti szkript** csak akkor futna újra, ha az STL-ek a régi helyükön lennének.

## 7. REGRESSION-05 előkészítése

Nem futott, ez a javasolt terjedelem:

```
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py \
  --suite pipeline --suite machine --suite learning --suite render --suite gui --suite harness \
  --suite-timeout 3600 --out headless_results/regression_05/run
```

- **Elvárt mennyiség:** 840 felső szintű teszt (159 + 325 + 133 + 6 + 93 + 124) és 598 gyerekteszt 37 hatókörben, kihagyás nélkül.
- **Alap:** az `1edf8b3a…` registry.
- **Időkorlát kell a GUI miatt:** a 6/1. hiba megakaszthatja a futást. Jobb előtte kijavítani.
- **Konzisztencia:** a REGRESSION-04 18 ellenőrzése. Ott 16 volt rendben, 2 történeti kötés hibás; a gyökérből törölt STL-ek újabb történeti eltérést okozhatnak.

## 8. CHECKPOINT-05 előkészítése

Nem készült stage vagy commit. **Javasolt tartalom:**

| Csoport | Tartalom |
|---|---|
| Forrás | `core/model_files.py`; `core/slicing/`: `geometry_arrangement`, `_integration`, `_knowledge`, `_normalization`, `_preprocess`, `perimeter_normalization`; a módosított `slicer`, `deposition_process`, `perimeter_offset` és a négy UI-modul |
| Belépési pontok | `batch_slice.py` (új a gitben), `fiveaxis_headless.py`, `sphere_fast_calibration.py`, `README.md` |
| Tesztek | 5 új wrapper, 5 új geometriai és 2 új GUI-tesztfájl, `test_deposition_support.py`, a módosított tesztek, a registry |
| STL | 4 új fixture, a gyökérből eltűnt 5 STL törlése, `stl/modellsphere.stl` (a `test_machine_profile_gui` igényli) |
| Dokumentáció | FD01–03, GR01–02, GI01, PR01 és ez a riport |

**Előtte eldöntendő:**

| Kérdés | Javaslat |
|---|---|
| Nagy modellek a `stl/` mappában (370 MB, ebből a voronoi_fox 135 MB) | Kihagyni; csak az 5 eredeti kis STL kerüljön be |
| Éles tudástár (4 MB, bináris, folyamatosan változik) | Kihagyni; JSON-export elég |
| Bizonyítékmappák | GR01–02, GI01, PR01, CLOSEOUT bekerül (kb. 29 MB); az FD01 325 MB-os mappájából a két nagy pályafájl maradjon ki |
| `demo/`, H01–H04, beszélgetésnaplók, `.vscode/` | Kihagyni |

## 9. Változott fájlok

A `core/` útvonalak a `versions/v2.0.12/source/` alatt vannak. A teljes hash-ek: `RUN/state_post.json`; a diffek: `RUN/source_change/`.

| Fájl | Előtte | Utána |
|---|---|---|
| `README.md` | `0d3861d0739f` | `9e9b1ff6e5a4` |
| `batch_slice.py` | `5cfdf1220dfa` | `afe69d3dd739` |
| `sphere_fast_calibration.py` | `aa86a8371be5` | `8a0c4cc5d199` |
| `scripts/test_id_registry.json` | `59411140f242` | `3a3a06de09de`, a jóváhagyás után `1edf8b3a8d6a` |
| `geometry_knowledge/geometry_knowledge.sqlite` | `5dbd81cbf955` | `463da2bcaf9e` |
| `core/slicing/geometry_integration.py` | `e09dfa4f0892` | `f34b9bd51e70` |
| `core/slicing/geometry_knowledge.py` | `26228d09ae2e` | `8ea12c1313cf` |
| `core/ui/headless_panel.py` | `c5ee59658d7b` | `959ad98bc0ad` |
| `core/ui/main_window.py` | `921df1e1d106` | `782882eb4714` |
| `core/ui/model_jobs.py` | `dfc6d695a6d1` | `5f3e11d2d340` |
| `core/ui/reference_plane_preview.py` | `ab0b088d75b4` | `c75d6243267c` |
| `core/ui/test_headless_panel.py` | `1cab289c958b` | `a607c1befb6f` |
| `core/ui/test_main_window_reference_plane_preview.py` | `846468d381ed` | `b638cf593178` |
| `tests/test_headless_profiles.py` | `a34aac616cf9` | `295e071fdb86` |
| `tests/test_planar_infill.py` | `6f61d41712ec` | `f170fa3689ed` |
| `tests/test_profile_regressions.py` | `5f71b012af4c` | `fe602bfc685a` |
| `tests/test_triangle_index.py` | `ad90963c5348` | `2bab4454b929` |
| `core/model_files.py` | új | `b6e4e2696f71` |
| `core/slicing/test_geometry_closeout.py` | új | `6f82b83f07ca` |
| `core/ui/test_main_window_geometry_collect.py` | új | `69c775e432d1` |
| `tests/test_geometry_closeout.py` | új | `9647b0026217` |
| `tests/fixtures/test.stl` | új | `d2dedfa3ee06` |
| `tests/fixtures/definy test.stl` | új | `076727f79056` |
| `tests/fixtures/definy test snakes.stl` | új | `a0262842bfe8` |
| `tests/fixtures/modellsphere.stl` | új | `55f5407fe5db` |

**Állapotellenőrzés** (`RUN/state_post.json`): a HEAD (`46831e66`), az ág és az index változatlan. A felsoroltakon és ezen a riporton kívül más nem változott; a `stl/`, a `learning_db/` és a korábbi eredmények érintetlenek.

**Félbemaradt futás, megőrizve:** a `mutation_closeout` a GUI befagyása miatt leállítva (a naplója megvan); a `mutation_closeout_b` az érvényes.
