# CHECKPOINT-07 — BEAD-SCHEDULING – riport

**Dátum:** 2026-12-09 · **Ág:** `evolve-03` · **Kiinduló HEAD:** `6d6ccdb8`
**Commit üzenete:** „Integrate regional bead scheduling and adaptive layer thickness” · **Címke:** `bead-scheduling-01`
**Bizonyítékok:** `headless_results/checkpoint_07/` (a továbbiakban `CP7/`)

## 0. Röviden

| Kapu | Eredmény |
|---|---|
| Függő tesztbejegyzések (#34–#40) | **Nincs jóváhagyást akadályozó hiba.** Jóváhagyva a CHECKPOINT-07 utasítás alapján (1. fejezet) |
| Teljes regresszió, 6 csomag | **PASS:** 906 felső szintű + 701 gyerekteszt = **1567 egyedi teszt**, 0 kihagyás, kilépési kód 0 |
| Futás közbeni változás | **Nincs:** a forrás- és állapotfelvétel a futás előtt és után bájtra azonos |
| Alapvonalak | **Azonosak.** A SLICE-TRIAL-02 alapvonal-pályái tartalomra egyeznek a SLICE-TRIAL-01-ével. A ház vízszintes és döntött pályája a mostani kóddal újraszámolva is azonos. 5 régi pálya nincs újraszámolva (3. fejezet) |
| Forrás-konzisztencia | **16 OK, 2 történeti FAIL**, ugyanaz, mint a REGRESSION-05-FIX-01-ben; a motor hash-e `b1d8b390…` |
| Tudástár | **Ép:** 12 319 megfigyelés, integritás ok, a korábbi mentések mind részhalmazai |
| `learning_db/` | **Érintetlen** (csak a fájlrendszeri adatai vannak összevetve) |
| Gyártás | **NOT_READY**, változatlanul (8. fejezet) |

Új matematikai fejlesztés nem történt. A termékkód a futás előtt és után azonos, és pontosan ez kerül a commitba.

## 1. A függő tesztbejegyzések

A nyilvántartásban (`scripts/test_id_registry.json`) hét bejegyzés várt jóváhagyásra:

| # | Hatókör | Feladat | Azonosítók |
|---|---|---|---|
| 34 | `suite:gui` | GUI-BACKGROUND-01-FIX-01 (szál veremmérete) | 1 |
| 35 / 36 | wrapper / `child:tests/test_build_orientation.py` | SLICE-TRIAL-01 (tárgyhelyezés) | 1 / 28 |
| 37 / 38 | wrapper / `child:tests/test_layer_regions.py` | SLICE-TRIAL-01 (pályák, régiók) | 1 / 41 |
| 39 / 40 | wrapper / `child:tests/test_bead_scheduling.py` | SLICE-TRIAL-02 (szálcsoportok) | 1 / 18 |

**Hogyan néztem át** (`CP7/review/`):
- Minden tesztmetódust gépi szintaxiselemzéssel vizsgáltam (`test_audit.json`). Nincs kihagyott teszt, nincs assert nélküli teszt, nincs óra- vagy időfüggés. Véletlen csak rögzített maggal fordul elő. Fájlt és tudástárat a tesztek csak ideiglenes mappában írnak, és utánuk takarítanak.
- A gyanús sorokat kézzel is elolvastam.
- Mind a hat csomagot felderítő módban is lefuttattam: a felderített azonosítók pontosan a nyilvántartásbeliek (`CP7/discover_pre_approval/`).
- A #34-hez negatív kontrollt futtattam a forrás másolatán. A veremméretet beállító sor nélkül a teszt elbukik („0 not greater than or equal to 1048576”), a valódi forráson átmegy (`negative_control_34.txt`).
- A gyerektesztek azonosítóit a teljes regresszió futás közben is összeveti a nyilvántartással (40/40 egyezett).

**Ítélet:** `NO_APPROVAL_BLOCKER` (`registry_review.json`).

**A jóváhagyás alapja.** A jóváhagyást a CHECKPOINT-07 utasításra alapoztam („Review all pending test registry entries … Report approval blockers before proceeding … If all checkpoint gates pass, commit the reviewed source, tests and documentation”). Mivel akadályt nem találtam, a #34–#40 bejegyzés `reviewed` mezője elé ezt írtam: `APPROVED: CHECKPOINT-07 …`. Más mező nem változott, és a nyilvántartás visszajátszása a rögzített alapra rendben van.
- A nyilvántartás hash-e előtte `2953b061…`, utána `208ca927…` (`approvals.json`).
- A jóváhagyás előtti változat megmaradt (`test_id_registry.before_approval.json`). Ha a tulajdonos másképp dönt, ezzel visszaállítható.

## 2. Teljes regresszió

```
env -u FIVEAXIS_MACHINE_PROFILE .venv-dev/bin/python -B scripts/run_tests.py \
  --suite pipeline --suite machine --suite learning --suite render --suite gui --suite harness \
  --suite-timeout 3600 --out headless_results/checkpoint_07/run
```

| Csomag | Felső szint | Wrapper | Gyerek | Egyedi | Kihagyás | Futásidő |
|---|---:|---:|---:|---:|---:|---:|
| pipeline | 162 | 40 | 701 | 823 | 0 | 489 s |
| machine | 325 | 0 | 0 | 325 | 0 | 668 s |
| learning | 133 | 0 | 0 | 133 | 0 | 78 s |
| render | 6 | 0 | 0 | 6 | 0 | 0,1 s |
| gui | 156 | 0 | 0 | 156 | 0 | 190 s |
| harness | 124 | 0 | 0 | 124 | 0 | 132 s |
| **Összesen** | **906** | **40** | **701** | **1567** | **0** | |

- A futás 08:36:03Z-től 10:07:33Z-ig tartott (a felderítéssel és a gyerekfolyamatokkal együtt). Közben a GUI-tesztek mellett nem futott más nehéz folyamat.
- A nyilvántartás hash-e a futásban `208ca927…`, vagyis a jóváhagyott változat.
- Független ellenőrzés (`CP7/verify_run.json`): **pass**. A csomagok, a wrapperek, a gyerekek és az összegek mind egyeznek az elvárt értékekkel, a 40 gyerekhatókör mind rendben.
- A forrás- és állapotfelvétel (`files_pre_run.json` / `files_post_run.json`, 1641 fájl, illetve `tree_pre_run.json` / `tree_post_run.json`, 27 264 fájl) a futás előtt és után azonos.

## 3. Alapvonalak

### 3.1 SLICE-TRIAL-01 és SLICE-TRIAL-02

- A három eredménymappa (`slice_trial_01/`, `slice_trial_02/`, `head_motion_range/`) 206 fájljának hash-e rögzítve van (`CP7/baselines/trial_results.sha256`, 123 857 237 bájt).
- A SLICE-TRIAL-02 két futása (`beads_20261209_084522` és a felülírt `beads_20261209_081628`) a vízszintes és a régiós alapvonalat újraszámolta. Ezek 18 fájlpárban tartalomra egyeznek a SLICE-TRIAL-01 (`toolpaths_20261208`) fájljaival (`baseline_identity.json`):
  - `retegek.csv` és `agak.json`: bájtra azonos;
  - `palya.csv.gz`: kicsomagolva bájtra azonos. A tömörített fájl csak a gzip fejlécében tárolt időbélyegben (4–8. bájt) tér el.
- Kódazonosság (`run_code_identity.json`): az érvényes SLICE-TRIAL-02 futás minden modulja megegyezik a mostani forrással. A SLICE-TRIAL-01 pályái még a `layer_toolpath.py` korábbi változatával (`9116cf3a`) készültek. A javítás (`94488255`) csak a 14,5° fölötti dőlésnél keresett rossz rácscellában; a vázánál ezt akkor újraszámolták, és a pályák bájtra azonosak maradtak (`run.json` → `corrections`).

### 3.2 A ház döntött pályája a mostani kóddal

A SLICE-TRIAL-01 minden pályája a régi `layer_toolpath.py`-val készült. Dőlés csak két modellnél van:
- a váza: 26,3°, ezt a javításkor újraszámolták;
- a ház: döntve 8,46°, régiókra bontva 8,3–8,5°.

A vízszintes pályákat (snakes, random-part) a SLICE-TRIAL-02 már a mostani kóddal számolta (3.1). A ház vízszintes és döntött pályáját most a mostani kóddal újraszámoltam:

```
env -u FIVEAXIS_MACHINE_PROFILE nice -n 5 .venv-dev/bin/python -B scripts/slice_trial_01_toolpaths.py stl/2x_house_v5.stl \
  --workers 3 --known <a 20261208_toolpaths tudástár-mentés másolata> \
  --out-root ~/FiveAxis-Slicer_backups/CHECKPOINT-07 --run rerun_house
```

- Kimenet: a repón kívül (`rerun_house/`), mert tömeges pályát tartalmaz. A `--known` az élő tudástár helyett egy ideiglenes másolatra mutatott, így az élő fájlt nem nyitotta meg.
- **Eredmény:** a vízszintes (400 réteg) és a döntött (442 réteg, legfeljebb 8,46°) pálya tartalomra azonos a SLICE-TRIAL-01 alapvonallal (`CP7/baselines/house_rerun.json`):
  - `retegek.csv` és `agak.json`: bájtra azonos;
  - `palya.csv.gz`: kicsomagolva bájtra azonos, csak a gzip-időbélyeg tér el;
  - `osszefoglalo.json` és az összehasonlító sorok: a futásidőn kívül minden mező azonos.
- A futásidő 426,8 / 640,0 s helyett 235,5 / 219,0 s volt. Ez csak a gép terhelésétől függ; az összehasonlításban nem szerepel.

A SLICE-TRIAL-01 pályái közül a mostani kóddal tartalomra azonosnak bizonyult:
- snakes: vízszintes és régiós;
- random-part: vízszintes;
- ház: vízszintes és döntött;
- váza: döntött, a javításkori újraszámolással.

Nem számoltam újra:
- a ház három régiós tervét (8,3–8,5°);
- a Venator és a váza vízszintes pályáját (0°).

A javítás csak 14,5° fölött hat, de ezeknél futtatással ez nincs igazolva.

## 4. Forrás-konzisztencia

| Ellenőrzés | Eredmény |
|---|---|
| Motor hash-e (`CP7/consistency/engine_hash.json`) | `b1d8b3901ba8c22b…`, a HEAD-del azonos, a `motion_5d` nem változott |
| 18 konzisztencia-ellenőrzés (`consistency/consistency/consistency.json`) | **16 OK, 2 történeti FAIL** |
| Eltérés a REGRESSION-05-FIX-01-hez képest | Csak a 18. pont átvizsgált fájljainak száma: 94 → 107 (az új modulok). Új M18–M20 azonosító-fogyasztó nincs |
| Identitás (`consistency/identity_stdin.json`) | Bájtra azonos a REGRESSION-05 `identity_post.json`-jával: config-v1.2 az alapértelmezés, minden betöltött modul a v2.0.12 forrásból jön |

A két történeti FAIL ugyanaz, mint eddig: a motor hash-e a régi bizonyítékokkal, illetve a régi EVOLVE-02B mentés folytathatósága. Ezek továbbra is FAIL-ok, és nem számítanak átmenőnek.

Az identitásvizsgálat fájlként indítva a `__main__` modult is „v2.0.12-n kívülinek” jelzi (`identity.json`). Ez az indítás módjából jön, a forrástól független. A REGRESSION-05-tel azonos módon, szabványos bemenetről indítva az eredmény bájtra egyezik.

## 5. Tudástár épsége

Ellenőrzés a `geometry_knowledge/geometry_knowledge.sqlite` másolatán (`CP7/knowledge/integrity.json`):
- Az élő fájl hash-e a másolás előtt és után is `482ed358…`, mellette nincs WAL- vagy naplófájl. A fájl utoljára 2026-12-08 18:23-kor változott.
- `integrity_check` ok, idegen kulcsok rendben, 2-es séma, a csak-hozzáírást biztosító triggerek megvannak.
- Darabszámok: 23 szabály, 8 paraméterkészlet, **12 319 megfigyelés**, 114 gyűjtemény, 28 472 eredetrekord. Minden megfigyelés azonosítója a tartalmából újraszámolva egyezik, az eredetadatok hiánytalanok.
- A három korábbi mentés (20261207: 5406, 20261208: 12 088, 20261208_toolpaths: 12 213 megfigyelés) mind részhalmaza az élőnek: egy sor sem hiányzik és egy sem változott.
- A `learning_db/` fájljait nem nyitottam meg. A fájlrendszeri adataik (méret, időbélyegek, inode) megegyeznek a REGRESSION-05-ével.

## 6. Megőrzött eredmények

**A repóban** (a commitban):
- a SLICE-TRIAL-01 és -02 futások összes kis fájlja: terv, rétegtáblák, ágak, összefoglalók, képek, összehasonlító CSV-k, naplók;
- a `CP7/` bizonyítékok, köztük a 206 fájl hash-listája.

**A repón kívül**, `~/FiveAxis-Slicer_backups/CHECKPOINT-07/` (a commitba nem kerül):
- `slice_trial_results.tar`: a három eredménymappa teljes tartalma, a tömeges pályákkal (`palya.csv.gz`, 25 fájl, 102 MB) együtt. Kicsomagolva mind a 206 fájl egyezik a hash-listával.
- `geometry_knowledge/geometry_knowledge.sqlite`: az élő tudástár másolata (`482ed358…`). Ebben van az a 106 megfigyelés is, amely egyik korábbi mentésben sem szerepel.
- `rerun_house/`: a 3.2 fejezet újraszámolt pályái.
- `checksums.sha256`: az itt felsorolt fájlok ellenőrzőösszegei.

## 7. A commit tartalma

**Bekerül:**
- **Forrás (v2.0.12):**
  - `core/slicing/`: `build_orientation.py`, `adaptive_layers.py`, `layer_toolpath.py`, `region_slicing.py`, `strategy_knowledge.py`, `bead_scheduling.py`, a hozzájuk tartozó három tesztmodullal;
  - `core/ui/model_jobs.py`: a háttérszál veremmérete, a GUI-BACKGROUND-01 javítása, és a tesztje.
- **Szkriptek:** `scripts/slice_trial_01.py`, `scripts/slice_trial_01_toolpaths.py`, `scripts/slice_trial_02_beads.py`.
- **Tesztek:** a három wrapper (`tests/test_build_orientation.py`, `tests/test_layer_regions.py`, `tests/test_bead_scheduling.py`) és a jóváhagyott nyilvántartás.
- **Dokumentáció:**
  - `README.md`: a SLICE-TRIAL-01 szakaszok áthelyezve a „Forrás ZIP export” után, hogy ne vágják ketté azt a szakaszt, és új SLICE-TRIAL-02 alszakasz;
  - `scripts/README.md`;
  - ez a riport.
- **Bizonyítékok:** a SLICE-TRIAL eredmények a tömeges pályák nélkül, és a `CP7/`.

**Kimarad** (a munkakönyvtárban marad, a commitba nem kerül):
- a gyökérben törölt öt STL (P1), az `stl/` és a `geometry_knowledge/` (P2), a FUNCTIONAL-DEMO két tömeges pályája (P3);
- a gyökérben lévő utasítás- és beszélgetésfájlok, a `.vscode/`, a két saját `fiveaxis-*.json`;
- a `headless_results/H01–H04`, a `gui/`, a `gui_exports/` és a `batch_slice/` futási kimenetek;
- a SLICE-TRIAL tömeges pályái (`palya.csv.gz`).

A pontos lista és minden fájl hash-e: `CP7/stage/stage_manifest_v2.json`. A lezárás (`stage_seal_v2.json`) hash-ét a repón kívül, a `~/FiveAxis-Slicer_backups/CHECKPOINT-07_seal_pin.json` fájlban rögzítettem.

## 8. Megoldatlan geometriai és gyártási korlátok

Ezek a commit után is nyitottak; a checkpoint egyiket sem oldja meg.

**Geometria**
1. **Snakes („definy test snakes”)**: 9 réteg metszete `SELF_INTERSECTION` / `UNRESOLVED`. A modellt ezért minden szeletelési mód elutasítja: vízszintes, régiós, szálcsoportos, helyi rétegvastagságú. A levegőben futó 5 mm-nél hosszabb szakaszok közül kb. 52–54 közvetlenül ezek fölött van.
2. **Snakes, egyéb**: mind a négy módban, az alapvonalakban is, 101–107 mm magasan 5–10,6 mm-es kontúrszakaszok futnak alátámasztás nélkül. Az áthidalás megengedett hossza 5 mm. Ezen kívül a régiós alapvonalban 32,9 mm-en egy 19,2 mm-es kitöltés-szakasz, a helyi rétegvastagságú változatban 53,2 mm-en egy kontúrszakasz lóg a levegőben.
3. **Snakes lefedettsége** 97,8 % (a belső mintapontokból 87–89 hiányzik, 77 mélyebben 0,6 mm-nél, 21,6 és 23,1 mm magasan).
4. **Ház (2x_house_v5)**: elutasítva. A döntés (8,5°) 9 %-kal kevesebb lógó felületet ad, de marad megoldatlan metszet, a szálnál vékonyabb rész, és támasz kell. A három régiós terv elveszít vékony szigeteket.
5. **Váza (art_vase_3)**: elutasítva. A 26°-os döntés nem segít.
6. **Venator**: a döntés nem segít, mert az alsó felületei közel vízszintesek.
7. **Sisak**: egyik helyzetben sem fér el (a legkisebb oldala 287 mm).
8. Elfogadott terv eddig csak a **random-part**-ra van, vízszintes rétegekkel. A helyi rétegvastagsággal 191 helyett 128 réteg, a becsült idő 4,92 h helyett 3,24 h.

**Gép és gyártás**

9. Az első rétegnél bármely irányba csak **2,5°** dőlés lehetséges (a legjobb irányba 11°), így egy rögzített 30°-os S1 ott nem hajtható végre.
10. Az anyagáramot nem vetettem össze az extruder határával. A sebességek állandók (extrudálás 20, üresjárat 100, tálca 10 mm/s), gyorsulással nem számol; az idők ezért csak összehasonlításra jók.
11. Ütközésre nincs ellenőrizve a `frame_posts`, a `z_carriages` és a `telescopes`.
12. Az emelési szabály eltér a két megoldásban:
    - Az alapvonal fix értékkel emel: 5 mm-t, ha a tálca fordul vagy régiót vált, különben 0,5 mm-t.
    - A szálcsoportos ütemező az útban álló anyag magasságát is hozzáadja, ütközésnél pedig nagyobb emeléssel újrapróbálja.

    Az üresjárat- és időadatok ezért nem teljesen azonos szabállyal készültek.
13. A visszalépés (backtracking) csak tesztekben bizonyított; a valódi futásokban egyszer sem lépett működésbe (0 visszalépés).
14. Az M20 egyidejű anyagleadása (`NONPLANAR_MOTION_BRIDGE_V1`) továbbra is `UNRESOLVED`.
15. A két történeti konzisztencia-FAIL (4. fejezet) nyitott.
16. Gépi kód (G-code) nincs; a pályák fizikailag nincsenek kipróbálva. **Gyártási állapot: NOT_READY.**

**Szoftver**

17. A `scripts/slice_trial_01_toolpaths.py` `known()` függvénye (és rajta keresztül a `slice_trial_02_beads.py`) a `--known` tudástárat írható módban nyitja meg, pedig a súgó szerint „only read”. Írás nem történt (a fájl hash-e és időbélyege változatlan), de a megnyitási módot javítani kell. A checkpoint ezt nem javította, mert benne kódot nem módosítok.
18. A tárgyhelyezés, a teljes pályák és a szálcsoportos ütemezés csak parancssorból érhető el, a GUI-ban még nincs benne.
19. A SLICE-TRIAL futások `run.json`-ja a modulok hash-ét rögzíti, a futtató szkriptét nem mindig (a SLICE-TRIAL-02 a `slice_trial_01_toolpaths` hash-ét igen, a saját szkriptjéét nem).

## 9. Nyitott tételek

- **Jóváhagyás:** a #34–#40 jóváhagyását az utasítás alapján én jelöltem be (1. fejezet). Ha a tulajdonos ezt nem így akarta, a jóváhagyás előtti nyilvántartás visszaállítható.
- **Push:** nincs, távoli tároló nincs beállítva.
- A 8. fejezet tételei.
