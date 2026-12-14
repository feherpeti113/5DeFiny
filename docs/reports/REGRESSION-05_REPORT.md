# REGRESSION-05 – riport

**Dátum:** 2026-12-07 · **Ág:** `evolve-03` · **HEAD:** `46831e66` (a munkafa módosításai nincsenek commitolva)
**Bizonyítékok:** [`headless_results/regression_05/`](../../headless_results/regression_05/), a továbbiakban `R5/`

## 0. Röviden

| Kérés | Eredmény |
|---|---|
| 27. és 28. registry-bejegyzés | **Jóváhagyva.** Az új registry SHA-256: `a0d0526aef57987a2df5523b63d104c39632961f10fda492d25e75d0ce58be1e` |
| Teljes tesztfutás | **PASS.** 1424 egyedi teszt, 0 hiba, 0 kihagyás, mind a hat csomag végigfutott |
| 18 konzisztencia-ellenőrzés | **15 OK, 3 FAIL.** Kettő régi és ismert, **egy új** a REGRESSION-04 óta (3. fejezet) |
| A 2162 új megfigyelés | **Igazolva.** Mind a 2162 bitre azonosan újraszámolható a jelenlegi kóddal |

**A REGRESSION-05 összesített állapota: PARTIAL.** A tesztek hibátlanok, de az új FAIL miatt döntésre van szükség (3. fejezet). Kódot nem módosítottam, commit nem készült.

## 1. Registry-jóváhagyás

| | SHA-256 |
|---|---|
| Előtte (a jóváhagyott állapot) | `fbb47e98e4f516b28e637e3a4553cfefc3c51430dfd9cc4cce58a8e44339dc35` |
| **Utána** | **`a0d0526aef57987a2df5523b63d104c39632961f10fda492d25e75d0ce58be1e`** |

- Csak a 27. és 28. bejegyzés jóváhagyási mezője változott.
- Az 1–26. bejegyzés és minden tesztazonosító változatlan. Jóváhagyatlan bejegyzés nincs.
- A jóváhagyás szövege és az előtte/utána példány: `headless_results/geometry_closeout_02/approval_20261207/`.

## 2. Teljes tesztfutás

```
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py \
  --suite pipeline --suite machine --suite learning --suite render --suite gui --suite harness \
  --suite-timeout 3600 --out headless_results/regression_05/run
```

Egyetlen futás, újrapróbálás nélkül: 09:48:31–10:18:42 UTC, kilépési kód 0.

| Csomag | Felső szint | ebből wrapper | Gyerekteszt | Egyedi | Hiba / kihagyás | Idő |
|---|---|---|---|---|---|---|
| pipeline | 159 | 37 | 607 | 729 | 0 / 0 | 491 s |
| machine | 325 | 0 | 0 | 325 | 0 / 0 | 836 s |
| learning | 133 | 0 | 0 | 133 | 0 / 0 | 100 s |
| render | 6 | 0 | 0 | 6 | 0 / 0 | 2 s |
| gui | 107 | 0 | 0 | 107 | 0 / 0 | 207 s |
| harness | 124 | 0 | 0 | 124 | 0 / 0 | 154 s |
| **Összesen** | **854** | **37** | **607** | **1424** | **0 / 0** | |

- **Független újraszámolás** (`R5/verify_run.json`): PASS. A számok egyeznek az előre rögzített elvárással, a lefutott tesztek pontosan a registry tesztjei, és mind a 37 gyerekfutás rendben van.
- **Történeti részek:** a pipeline egy része és néhány learning-teszt továbbra is v2.0.11-es kódot használ, ahogy a REGRESSION-04-ben is.
- **Futásidő:** a machine csomag lassabb volt, mint a REGRESSION-04-ben (603 s). Az okát nem vizsgáltam.

**A futás nem változtatott semmit.** A 25 582 figyelt fájl mérete és módosítási ideje előtte és utána azonos. Ebben benne van a registry, a `stl/`, a `learning_db/`, a geometriai tudástár és a git-index is.

## 3. A 18 konzisztencia-ellenőrzés

Az ellenőrző program bájtra ugyanaz, mint a REGRESSION-04-ben. **15 OK, 3 FAIL**; a FAIL-ek közül egyiket sem számítom átmenőnek.

| FAIL | Mióta | Jelentése |
|---|---|---|
| A motor hash-e nem egyezik a tárolt bizonyítékokkal | REGRESSION-04 előtt | A mostani motor (`b1d8b390…`) már azonos a HEAD-del, de öt régi bizonyíték a korábbi motorral (`36a68016…`) készült. |
| A régi EVOLVE-02B mentés nem folytatható | REGRESSION-04 előtt | Ugyanez az ok. A program biztonságosan visszautasítja a mentést. |
| **M18–M20 modulokon kívüli kód hivatkozik az M18–M20-ra** | **új** | A HEAD-ben nincs ilyen fájl, a munkafában három van. |

### Az új FAIL oka

Az ellenőrzés azt várja, hogy más modul ne használja az M18/M19 azonosítóit. A gyakorlatban minden olyan fájlt jelez, amelynek szövegében az M18–M20 modulneve szerepel.

| Fájl (`core/slicing/`) | Mit csinál valójában | Azonosítót használ? |
|---|---|---|
| `geometry_preprocess.py` | csak a leírásában említi | nem |
| `deposition_process.py` | az M19 négy síkgeometriai segédfüggvényét hívja | nem |
| `geometry_integration.py` | az M18 rétegazonosítóját beírja a megfigyelés adatai közé | **igen** |

A harmadik eset valódi, de a hatása kicsi:
- A tudástárban 74 korábbi megfigyelés tartalmaz ilyen azonosítót (GEOMETRY-INTEGRATION-01). **A 2162 új között egy sincs.**
- A program sehol nem keres vissza ezzel az azonosítóval, ezért téves újrafelhasználást nem okozhat. Legfeljebb ugyanaz a metszet kétszer kerül a tárba, ha más dőléskorláttal számolták.
- A három fájl a korábbi, nem commitolt fejlesztésekből való. A 18 ellenőrzés a REGRESSION-04 óta most futott először, ezért nem derült ki korábban.

### Döntést igényel

| Lehetőség | Következmény |
|---|---|
| **A) Az ellenőrzés pontosítása (javasolt)** | Csak az azonosítók tényleges használatát figyelje, és a 74 rekord címkéje legyen rögzített kivétel. Termékkód nem változik. |
| B) A kód módosítása | Az azonosító kikerül a megfigyelésekből, a segédfüggvények közös modulba. Hátránya: a 74 régi megfigyelés újragyűjtve új azonosítót kapna, vagyis duplázódna. |

## 4. A 2162 új geometriai megfigyelés

### Eredet: igazolva
- **Forrás:** a főablak 2026-12-07-i munkamenete (09:25:51–09:33:04 UTC, `logs/slicer_runtime_0121.log`), bekapcsolt gyűjtéssel. A napló minden gyűjtést megnevez, és a darabszámok összeadódnak: 534 + 534 + 526 + 568 = 2162.
- **Modell:** egyetlen fájl, a `definy test snakes.stl`, azonos a HEAD-ben tárolttal.
- **Tár:** 2528 régi és 2162 új rekord, összesen 4690. Régi rekord nem veszett el és nem változott; minden rekord azonosítója megegyezik a tartalma hash-ével.

### Az algoritmus azonossága: igazolva
A megfigyeléseket az STL-ből újraszámoltam, és bitenként összevetettem a tárolttal:

| Újraszámolás | Azonos |
|---|---|
| Jelenlegi kód, ablak nélkül | 2162 / 2162 |
| Jelenlegi kód, a valódi főablakon keresztül | 2162 / 2162 |
| A CLOSEOUT-02 előtti kód | 2162 / 2162 |
| Negatív kontroll: szándékosan elrontott másolat | 2138 / 2162, a 24 érintettet jelezte |

A futásban használt geometriai modulok mind a munkamenet kezdete előtt módosultak utoljára. Közben csak a `model_jobs.py` és a tesztje változott, ezek geometriát nem számolnak.

### Mit tartalmaznak

| Gyűjtés | Új | Elfogadott | Elutasított |
|---|---|---|---|
| normalizált mód, vízszintes síkok | 534 | 524 | 10 |
| robusztus mód, vízszintes síkok | 534 | 524 | 10 |
| robusztus mód, S2 sorozat 0° dőléssel | 526 | 516 | 10 |
| robusztus mód, S2 sorozat 27°-ig | 568 | 564 | 4 |
| **Összesen** | **2162** | **2128** | **34** |

A tárban nincs egymásnak ellentmondó megfigyelés. A két mód ugyanazt a 10 vízszintes réteget utasítja el (z = 21,0–23,2 mm, önmetszés).

### Korlátok
1. **A 2162 nem 2162 független eredmény.** A 0°-os S2 sorozat ugyanazokat a vízszintes síkokat méri újra. Módonként számolva 1636 különböző metszet van, 1102 különböző síkon, egyetlen modellről.
2. **Az „elfogadott” csak egy-egy metszetre szól, a nyomtathatóságra nem.** A 27°-os sorozat 569 rétegéből 557 a rétegsorozat saját ellenőrzése szerint érvénytelen. Minden rekord fizikai állapota `NOT_QUALIFIED`.
3. **A rekord az ítéletet tárolja, a kontúrt nem.** Az azonosság ezért az ítéletekre bizonyított.
4. **A tár csak egy modul hash-ét rögzíti** (`geometry_integration.py`). A többi modul azonosságát most az újraszámolás bizonyítja; későbbi kódváltozás után ez a tárból önmagában nem lesz megállapítható.

## 5. Ami nyitva marad

- **Döntés az új FAIL-ről** (3. fejezet).
- **CHECKPOINT-05:** nem kezdtem el, a munkafa nincs commitolva.
- **Gyártás:** továbbra is `NOT_READY`. A tesztek sikere erről nem mond semmit.
- **Ismert hibák:** nagyon nagy STL beolvasásakor a GUI megáll; az `AMBIGUOUS_VERTEX` eset nincs javítva.

## 6. Bizonyítékok

| Mi | Hol |
|---|---|
| Futás, konzolnapló, független ellenőrzés | `R5/run/`, `R5/logs/regression_console.log`, `R5/verify_run.json` |
| 18 ellenőrzés, az új FAIL elemzése | `R5/consistency/consistency/consistency.json`, `R5/consistency/check18_analysis.json` |
| Megfigyelések: eredet, újraszámolás, ellentmondások | `R5/knowledge/provenance.json`, `recompute_*.json`, `crosscheck.json` |
| Állapot előtte és utána | `R5/tree_diff.json`, `state_*.json`, `files_*.json`, `identity_*.json` |
| Ellenőrzőösszegek | `R5/checksums.sha256` |

Két megjegyzés a bizonyítékokhoz:
- Az első újraszámoló próba rossz sorozattípust (S0) kapott. A megfigyelések így is egyeztek, de két gyűjtés azonosítója nem. Az eredménye megmaradt (`recompute_current_first_s0_plan.json`).
- A 18 ellenőrzés írásvédelme öt ideiglenes fájl takarítását is jelezte (`writes_blocked`). A projektben nem törölt és nem írt semmit.
