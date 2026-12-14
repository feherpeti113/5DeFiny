# GEOMETRY-CLOSEOUT-02 – Utolsó javítások a REGRESSION-05 előtt

**Állapot:** kész (2026-12-07). A tulajdonos jóváhagyására vár a registry két új bejegyzése (27–28., 4. fejezet). A munka az `evolve-03` ágon, commit nélkül maradt.

**Minősítés:** a fizikai státusz `NOT_QUALIFIED`, gyártásra `NOT_READY`. Nem készült G-code, nem volt gépmozgás, teljes regresszió, stage, commit vagy tag. A tesztfutások részhalmazok (`SUBSET_COMPLETED`), nem PASS.

**Futáskönyvtár:** `headless_results/geometry_closeout_02/run_20261207T0750Z_closeout/`, a továbbiakban `RUN/`.

## 0. Röviden

1. **Az STL-betöltési lefagyás javítva.** A régi kód a próbában minden alkalommal lefagyott, legkésőbb kb. 220 betöltés után. Az új kód 3000 háttérfeladatot és 340 ablakos betöltést végzett el lefagyás nélkül.
2. **A betöltés megszakítható, az ablak betöltés közben is bezárható.** A várakozás korlátja 10 s, de nagyon nagy STL-nél ez hosszabb lehet (1. fejezet).
3. **Programhiba többé nem kerül geometriai tudásként a tudástárba.** Csak a típussal megjelölt geometriai elutasítás számít annak.
4. **A tesztek nem igénylik a `stl/` mappát.**
5. **A 16–26. registry-bejegyzés rendben van,** a jóváhagyása már korábban rögzítve lett.
6. **A REGRESSION-05 parancsa kész,** az elvárt mennyiség 1424 egyedi teszt (5. fejezet).

## 1. Az STL-betöltési lefagyás

### Az ok
A betöltést végző objektum a háttérszálon törölte saját magát. Közben lefoglalta a Qt egyik belső zárját, és a Python futási jogára (GIL) várt. A főszál ugyanekkor a GIL-t tartotta, és ugyanarra a zárra várt. Egyik sem engedett.

A régi kód mintavett veremképe megegyezik az eredeti hibajelentésével (`RUN/deadlock/old_job_frozen_sample.txt`).

### A javítás
| Terület | Új működés |
|---|---|
| Tulajdonos | A feladat és a szála végig a főszálhoz tartozik; a háttérszálon csak a számítás fut. |
| Eredmény | Sorba állított jelzéssel érkezik; a megszakított betöltés késői eredményét a program eldobja. |
| Törlés | Csak a szál tényleges leállása után, a főszálon. |
| Megszakítás | Új gomb, „STL-betöltés megszakítása”, csak betöltés közben látszik. Az előző modell megmarad. |
| Bezárás | Betöltés közben az ablak megszakítja a betöltést, majd magától bezárul. Kalibráció közben továbbra sem zárható be. |
| Kilépés | A program legfeljebb 5 s-ot vár a háttérszálakra, utána kényszerítve kilép. Szálat nem lő ki. |

### Próbák
| Próba | Régi kód | Új kód |
|---|---|---|
| Háttérfeladatok egymás után | 3-ból 3 futás lefagyott, kb. a 31–220. körben | 3000 kör rendben |
| Valódi főablak, ismételt betöltés | lefagyott az 51–60. betöltésnél | 40 + 300 betöltés rendben |
| Valódi STL-ek: betöltés, megszakítás, bezárás (10 kör, 2 modell) | – | 60 művelet rendben, 40 megszakítás |
| `test_main_window_model_jobs`, háromszor egymás után | – | 3 × 14 teszt sikeres |

### Mennyi ideig tart a megszakítás
Robusztus módban mérve (`RUN/lifecycle/`):

| Modell | Megszakítás beolvasáskor | Megszakítás előkészítéskor | Bezárás előkészítéskor | A GUI leghosszabb megállása |
|---|---|---|---|---|
| printable_trophy, 3,5 MB | legfeljebb 1,2 s | – | – | 1,9 s |
| lantern, 22 MB | 9,2 s | 9,6 s | 10,7 s | 3,0 s |
| voronoi_fox, 135 MB | **24,6 s** | 10,1 s | 11,9 s | **22,8 s** |

A kilépés a két nagy modellnél további 5,0 s volt.

**Korlátok:**
- **Nagy fájlnál a GUI beolvasás közben megáll.** A csúcsok egyesítése (`np.unique`, `mesh_io.py` 92. sor) egyetlen hívásban foglalja a GIL-t: a rókánál kb. 16 s-ig, egy 49 MB-os modellnél 6 s-ig. Ez régi viselkedés, nem lefagyás. Nem cseréltem le, mert megváltoztathatná a geometriát.
- **A megszakítás csak lépések között hat.** A 10 s után elengedett betöltés a háttérben végigszámol, és addig gépidőt és memóriát használ.
- **Maradék kockázat:** a Python szemétgyűjtője elvben más Qt-objektumot is törölhet a háttérszálon. 400 körös célzott próbában ez nem okozott lefagyást, de nem bizonyított, hogy lehetetlen.

## 2. Hibák szétválasztása

Korábban betöltéskor bármilyen `ValueError` geometriai elutasításként kerülhetett a tudástárba. Most a kivétel típusa dönt (`core/model_errors.py`):

| Kategória | Jelentés | Tudástárba kerülhet |
|---|---|---|
| `GEOMETRY` | a modell geometriája nem elfogadható, ismert hibakóddal | igen |
| `INPUT` | a fájl nem használható STL | nem |
| `IO` | fájlrendszerhiba | nem |
| `STORAGE` | a tudástár hibája | nem |
| `PROGRAM` | minden más, a puszta `ValueError` is | nem |

- **GUI:** a hibaablak és a napló megmondja a kategóriát.
- **Batch:** új `error_category` és `knowledge_error` oszlop. Tárolási hibánál a futás a többi modellel folytatódik, és 1-es kóddal ér véget. Tudástár nélküli legacy módban a kimenet nem változott.
- **Korábbi bizonyítékok:** a meglévő sorok változatlanok, ezt teszt is ellenőrzi.

## 3. Tesztek

| Futás | Eredmény |
|---|---|
| `RUN/tests_core/` | 233 pipeline- és 20 learning-teszt sikeres |
| `RUN/tests_core2/` | 39 pipeline-teszt sikeres |
| `RUN/tests_gui/` | 107 GUI-teszt sikeres, 260 s |
| `RUN/tests_gui_final/` | 21 GUI-teszt sikeres, az utolsó módosítás után |
| `RUN/nostl/` | `stl/` mappa nélküli másolaton 64 pipeline- és 52 GUI-teszt sikeres |
| `RUN/discover_final/` | mind a hat csomag egyezik a registryvel |
| `RUN/mutations*.json` | 63 szándékos hibából 5-öt nem vettek észre a tesztek; a pótlás után egy sem maradt |

Egyik futásban sem volt kihagyott vagy időtúllépett teszt.

- **Időtúllépés egy próbában:** a nagy modellek első próbáját (`real_large.log`) a saját 300 s-os korlátja állította le. Nem fagyás volt: a főszál szabad volt, a háttérszál számolt. A fenti táblázat az utána írt, célzott próbából való.
- **Az utolsó módosítás** két Qt-figyelmeztetést szüntetett meg kilépéskor (`model_jobs.shutdown`). Utána csak a 21 érintett GUI-teszt és a nagy modellek próbája futott újra.
- **Elvárásváltozás:** a `test_geometry_integration` egyik ellenőrzése tetszőleges hibára most `TypeError`-t vár elutasítás helyett. Az azonosítója ugyanaz.
- A tesztek és a próbák képernyő nélkül (offscreen) futottak.

## 4. Tesztregistry

### 16–26. bejegyzés
A `3a3a06de…` és az általad megadott `1edf8b3a…` változat között csak e tizenegy bejegyzés `reviewed` mezője tér el, és a régi szöveg is megmaradt benne. A jóváhagyást („jóváhagyom mind”, 2026-12-06) a `headless_results/geometry_closeout_01/approval_20261206/approvals.json` már rögzíti, ezért nem kellett újra beírni. Részletek: `RUN/registry/review_16_26.json`.

### Új bejegyzések, jóváhagyásra várnak
| # | Hatókör | Új teszt | A bejegyzés SHA-256 értéke |
|---|---|---|---|
| 27 | `child:tests/test_geometry_closeout.py` (hibakategóriák) | 9 | `92e5c8245864c359a66e8f27a8932793219a5040dd4a50891ec147762a499a7f` |
| 28 | `suite:gui` (betöltés, megszakítás, bezárás) | 14 | `dc8327f688861bfbeb24afd133373242cf388a3c1d9a242192ad8205cc00c4bf` |

**A jelenlegi registry:** `fbb47e98e4f516b28e637e3a4553cfefc3c51430dfd9cc4cce58a8e44339dc35`. Az 1–26. bejegyzés azonos a jóváhagyott változatéval.

## 5. REGRESSION-05

Nem futott. A parancs a projekt gyökeréből:

```
GIT_OPTIONAL_LOCKS=0 env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py \
  --suite pipeline --suite machine --suite learning --suite render --suite gui --suite harness \
  --suite-timeout 3600 --out headless_results/regression_05/run
```

| Csomag | Felső szintű | Ebből wrapper | Gyerekteszt | **Egyedi** |
|---|---|---|---|---|
| pipeline | 159 | 37 | 607 | **729** |
| machine | 325 | 0 | 0 | **325** |
| learning | 133 | 0 | 0 | **133** |
| render | 6 | 0 | 0 | **6** |
| gui | 107 | 0 | 0 | **107** |
| harness | 124 | 0 | 0 | **124** |
| **Összesen** | **854** | **37** | **607** | **1424** |

Elvárt: 0 kihagyás, 0 kilépési kód, a `fbb47e98…` registryvel. A 27–28. bejegyzés jóváhagyásának beírása megváltoztatja a registry hash-ét, a tesztszámokat nem.

A REGRESSION-04 18 konzisztencia-ellenőrzése külön lépés. Ott 2 történeti ellenőrzés hibás volt, és a gyökérből eltűnt STL-ek újabb történeti eltérést okozhatnak.

## 6. Ami nyitva maradt

| Kérdés | Mit akadályoz |
|---|---|
| A 27–28. registry-bejegyzés jóváhagyása | a következő checkpointot |
| A GUI megállása nagy STL beolvasásakor (1. fejezet) | semmit; külön feladatként javasolt, bitre azonos eredményt ellenőrző teszttel |
| `AMBIGUOUS_VERTEX` és a PR01 többi kontúrhibája | az érintett modellek teljes szeletelését |
| GUI-STL-01 (macOS fájlszűrő), 15 történeti szkript | semmit |

**A CHECKPOINT-05 tartalma** a CLOSEOUT-01 listájához képest: bekerül a `core/model_errors.py`, a `core/mesh_io.py`, a két `main.py` és a `test_main_window_model_jobs.py`. A `stl/modellsphere.stl` a tesztekhez már nem kell.

## 7. Állapot és hash-ek

A HEAD (`46831e66`), az ág, az index, a tagek, a `stl/` és a `learning_db/` nem változott (`RUN/state_post.json`).

**A geometriai tudástár a feladat közben bővült, de nem ettől a feladattól.** 10:25 és 10:33 között valaki a programot használta bekapcsolt tudásgyűjtéssel (`logs/slicer_runtime_0121.log`). Ez 2162 új megfigyelést mentett; régi sor nem veszett el és nem módosult (`RUN/knowledge_store_check.json`).

| Tudástár | SHA-256 | Megfigyelés |
|---|---|---|
| A feladat elején | `463da2bcaf9e94d210d965abe15c656ec6880640b9c6e2bac28361f00afc2042` | 2528 |
| Most | `5bf95ab2f018b9b2b3182351f1aa2492f3b48fc3a17378aceebbd7b9ef2df61a` | 4690 |

**Változott fájlok.** A `core/` útvonalak a `versions/v2.0.12/source/` alatt vannak. A teljes hash-ek és a diffek: `RUN/source_change/`.

| Fájl | Előtte | Utána |
|---|---|---|
| `batch_slice.py` | `afe69d3dd739` | `3fa2c628ff9e` |
| `main.py` | `276e8d320f8e` | `6d5b02c4bb14` |
| `versions/v2.0.12/source/main.py` | `6e12a74e618c` | `607e415cbb26` |
| `core/mesh_io.py` | `b9e75fcb2e3e` | `bf4ff07e8c4f` |
| `core/model_errors.py` | új | `1c2003eca1b0` |
| `core/slicing/geometry_integration.py` | `f34b9bd51e70` | `11e26c903ed4` |
| `core/slicing/geometry_knowledge.py` | `8ea12c1313cf` | `c7e6788b0197` |
| `core/slicing/geometry_preprocess.py` | `ece07ba31cc1` | `fe6c2aa69661` |
| `core/ui/main_window.py` | `782882eb4714` | `163c65fd0e7e` |
| `core/ui/model_jobs.py` | `5f3e11d2d340` | `43e0216c4912` |
| `core/slicing/test_geometry_closeout.py` | `6f82b83f07ca` | `e1d2985374b7` |
| `core/slicing/test_geometry_integration.py` | `0cf47757332d` | `d76087ef1840` |
| `core/ui/test_machine_profile_gui.py` | `d80d86ea2145` | `aafac7c118a6` |
| `core/ui/test_main_window_geometry_collect.py` | `69c775e432d1` | `900b4f1e5acf` |
| `core/ui/test_main_window_model_jobs.py` | új | `d55d9882fbd1` |
| `tests/test_geometry_closeout.py` | `9647b0026217` | `36f7272bd639` |
| `scripts/test_id_registry.json` | `1edf8b3a8d6a` | `fbb47e98e4f5` |
