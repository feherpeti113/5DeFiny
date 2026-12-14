# TASK-MATH-17 · Globális pályaoptimalizálás

**Állapot:**

- Szűkített `VERIFIED` (G0–G3, 2026-11-29).
- **Eredmény:** opt-in `GLOBAL_ROUTE_V1` kernel élő EVOLVE-03 / PATH-BRIDGE validálóval.
- **Alapértelmezett bekötés:** `PLANNED`; semmi nem hívja alapból.
- Nincs commit és tag, nem `VERSIONED`. A fizikai állapot `NOT_QUALIFIED`.

**Eredmény röviden:**

- **Mit optimalizál:** a független szigetek kontúrsorrendjét és minden zárt kontúr
  varratát. A cél a teljes E = 0 utazás síklap-XY hossza (mm).
  - A lerakott geometria, az anyag, a rétegek, a körüljárás, a szerszámtengely-törvény és
    az utazási interpoláció **nem változik**.
- **Hogyan keres:**
  - Kis esetben egzakt felsorolás: minden megengedett sorrend, mindegyikre egzakt
    varrat-DP. A minimum bitre egyezik a brute-force orákulummal.
  - Nagy esetben determinisztikus, korlátos lokális keresés; az eredmény `NOT_PROVEN`.
- **Elfogadás:** csak élő validálás után, szigorú javulással.
  - A jelölt tervét friss tanúsítvánnyal építem újra, és időrendben, új anyagtörténettel
    értékelem.
  - Utána a változatlan EVOLVE-03 B-validátor dönt.
- **Valós STL** (`config-v1.2`, mind `FEASIBLE`):

  | Modell | Baseline | Csak varrat (EVOLVE-03 DP) | **M17** |
  |---|---:|---:|---:|
  | `demo_two_towers.stl` | 60,000 mm | 40,000 mm | **40,000 mm** |
  | `demo_torus.stl` | 4,290 mm | 4,061 mm | **4,061 mm** |
  | `demo_four_towers.stl` (generált) | 178,642 mm | 153,137 mm | **120,000 mm** |

- **Előfeltétel:** az M16B (F2–F4 hibajavítás) külön riportban:
  [TASK-MATH-16B_REPORT.md](TASK-MATH-16B_REPORT.md).

## PRE-FLIGHT · CHECKPOINT-03 lezárása (a tényleges commitból)

Bizonyíték: [preflight.txt](../../headless_results/task_math_17/preflight.txt).

| Ellenőrzés | Eredmény |
|---|---|
| `VERSION`, ág | `2.0.12`, `evolve-03` |
| `HEAD` = `math-01-16^{commit}` | `a964bdf53374491d0c3baadadefc3285d404700e` |
| Annotált tag | `math-01-16`, tag-objektum `2eb9d1e467a532062b9fd967bcd29e7b4a0af68b` |
| Szülő, szülők száma | `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e`, 1 |
| Fa | `def3e0fa0fa0456e44ba9755d4d49f884058e72c` |
| Változott útvonalak | 85, egyezik a `staging_paths.txt`-vel |
| Commitolt blobok a 83 tételes staging-manifesthez | 0 eltérés |
| A manifest és a riport a commitban | `a1db62cc…0d53`, illetve `29f3d538…bcd9`, egyezik |
| Kizárások | 52/52 bájtra azonos, egyik sem követett |
| Régi tagek | változatlanok |
| Stage és követett fa | tiszta (0 / 0) |

**Gráf-metaadat** ([check.md](logics/check.md), [check1.md](logics/check1.md)):

- `M09`–`M16` és `M11B` `VERSIONED` (`math-01-16` → `a964bdf`).
- Az `M07`/`M08` jelölése (`math-01-08` → `866fd3f`) ellenőrizve, változatlan.
- A `PARTIAL`, `PLANNED` és `NOT_QUALIFIED` állapotok változatlanok.
- Az F1/F2 dokumentációs pontosítás külön, az M16B riportban szerepel; a történeti M16
  riport nem íródott át.
- **Megfigyelés:** a gráf az `M01`–`M06`-ot „`VERSIONED` függőben” állapotban mutatja,
  holott a `math-01-06` tag létezik. Hatókörön kívül nem javítottam.

## GATE-0 · Az optimalizálási tér auditja

Bizonyíték: [audit.json](../../headless_results/task_math_17/audit.json).

### Újrahasznosítás

Ezeket a modulokat a M17 nem módosította; mind a 12 bitre egyezik a `HEAD`-del:

- `evolve_deposition` (EVOLVE-03), `evolve_layer_travel` (02B), `evolve_path`,
  `evolve_operators` (02A);
- `deposition_path`, `deposition_process`, `deposition_geometry` (PATH-BRIDGE);
- `path_post`, `seam_selection` (M07);
- a tanúsított `motion_5d`, `motion_5d_bound`, `motion_bound`.

Az M17 ezekből ezt használja:

- **EVOLVE-03 `SeamProblem`:** feladat-identitás, kontúrleképezés, varrat-horgonyok
  (02B PathIR), PATH-BRIDGE build, a referencia-rekord és a `validate` B-validáció.
- **PATH-BRIDGE:** `_travel_segments` (direkt `JOINT_LINEAR_5D` friss 02.7.6B
  tanúsítvánnyal) és `evaluate_deposition_path` (időrendi kiértékelés).
- **PATH-POST minta:** a módosított terv identitásában egy transzformációs bejegyzés
  szerepel (ott `post_transform`, itt `route_transform`), így soha nem adható ki
  forrásként.
- **EVOLVE-03 `travel_optimum`:** független ellenőrzés, a varrat-DP rögzített sorrendre
  vele egyezik.

### Szabadságfokok

| Szabadságfok | Döntés |
|---|---|
| A zárt kontúr varrata (kezdő = záró csúcs) | **Legális**, a 02B PathIR horgonyain át (EVOLVE-03) |
| A független szigetek sorrendje egy rétegben | **Legális az M17-ben.** A PATH-BRIDGE terv újraszekvenálásával, friss utazási tanúsítvánnyal és időrendi újraértékeléssel. A `build_deposition_path` maga **nem** fogad el más sorrendet: az eredeti kontúrsorrend a bemeneti szerződése része. |
| Sorrend szigeten belül (külső kontúr és lyukak) | Rögzített: az eredeti relatív sorrend. A tóruszban a lyuk van elöl, és ott is marad. |
| Rétegsorrend, körüljárás, irány | Rögzített |
| Utazási interpoláció | Rögzített: direkt `JOINT_LINEAR_5D` |
| Utazás fix végpontok között (emelés, közbenső pontok) | Nem változik. Az EVOLVE-02B szerint a direkt utazás már optimális (`NOT_IMPROVED`). |
| Többrétegű ablak | Csak a kernelben. Az élő validátor a Z-váltó utazást elutasítja (`TRAVEL_METRIC_UNSUPPORTED`), és nincs bead-on-bead támaszmodell. |
| Planáris szeletelő (`core/slicer.py`, M07) | **Nincs bekötve:** nincs tanúsított utazási modellje; az alapértelmezés változatlan |

### Célfüggvény (`M17_E0_TRAVEL_XY_V1`, mm)

- **Definíció:** az egymást követő kontúrok varratcsúcsai közötti E = 0 utazási szakaszok
  síklap-XY hosszának összege (középvonal, LOD-0 csúcsok).
- **Egy S0 rétegnél** (rögzített ágypóz) ez az EVOLVE-03 rekordbeli `travel_mm` (fej-XY).
  A rekordból mért érték a geometriaival legfeljebb ~1e-14 mm-re tér el.
- **Nem jelenti:** gépidőt, biztonsági tartalékot vagy folytonos tanúsítványt.
- A tanúsított hézag (`min_certified_slack_mm`) csak jelentve van, nem kerül súlyozott
  kompromisszumba.

### Alapállapot, jelölttér, költségvetés

- **Determinisztikus baseline:** az eredeti kontúrsorrend és a 02B referenciavarratok.
- **Jelölttér:** a precedenciát tartó sorrendek, kontúronként egy csúcsvarrat.
- **Költségvetés:**
  - `EXACT_ORDER_LIMIT` = 5040 sorrend;
  - `LOCAL_BUDGET` = 2000 varrat-DP;
  - `VALIDATION_BUDGET` = 6 élő validálás a baseline-on felül.

### Régi bizonyíték és azonosító

Az EVOLVE-03 archívum feladat-identitása részben eltér a mostani fájloktól:

| Fájl | Archív hash | Mostani hash | Egyezik |
|---|---|---|---|
| `evolve_deposition` | `6f64ef33…` | `31d3e745…` | nem |
| `deposition_path` | `c8706bcd…` | `d0f676b3…` | nem |
| `deposition_geometry`, `deposition_process`, motor (`36a68016…`) | – | – | igen |

- Ez **már a `HEAD`-ben is így volt**; az M17 nem okozta. A nyilvántartott
  `PATH-REVALIDATE-01` (`PLANNED`) fedi.
- Ezért a valós STL-eredmények **friss futások** a mostani kódon, nem archív rekordok
  újrahasználatai.
- Számszerűen visszaadják az EVOLVE-03 riport értékeit: két torony 60 → 40, tórusz
  4,290 → 4,061, a DP-varrat a tórusznál [9, 9].

## GATE-1 · Korlátos implementáció

**Új fájl:** [global_route.py](../../versions/v2.0.12/source/core/learning/global_route.py)
(576 sor; `GLOBAL_ROUTE_V1`).

| Rész | Szerződés |
|---|---|
| `RouteInstance` | Véges `(n, 2\|3)` csúcstömbök, precedencia-párok és baseline. Ellenőrzi az indexeket, az önhurkot, a permutációt, a precedencia betartását (így a ciklust is) és a varratindexeket. Hibánál `RouteError`. |
| `leg_mm`, `route_cost` | Kanonikus aritmetika: `sqrt(dx·dx + dy·dy)`, balról jobbra összeg |
| `seam_dp` | Egzakt varrat-DP rögzített sorrendre. Ugyanabban a sorrendben összegez, és a lebegőpontos összeadás monoton, ezért a minimum **bitre** egyezik a kanonikus költség minimumával az összes varrat-n-esen. Döntetlennél a legkisebb csúcsindex nyer. |
| `admissible_orders` | Lexikografikus felsorolás, csak precedenciát tartó sorrendekkel |
| `search_exact` | Minden megengedett sorrend × varrat-DP. `OPTIMAL_IN_ADMISSIBLE_SPACE`, csak a definiált térre. |
| `search_local` | Determinisztikus, legjobb-javító relocate/swap a baseline-ból, költségvetéssel. `NOT_PROVEN`, soha nem globálisan optimális. |
| `optimize` | Lásd lent |
| `island_precedence` | Szigetek páros-páratlan tartalmazással; élen fekvő csúcs esetén konzervatívan azonos sziget. Szigeten belül és rétegek között az eredeti sorrend marad. |
| `RouteProblem` (élő, opt-in) | Lásd lent |

**Az `optimize` menete:**

1. A baseline az inkumbens.
2. A jelöltek geometriai költség szerint növekvő sorrendben jönnek; döntetlennél a
   felsorolási vagy generálási sorrend dönt.
3. Csak a baseline-nál `EPS_MM = 1e-9`-cel jobb jelöltek kerülnek élő validálásra.
4. Elfogadás csak akkor, ha a jelölt `FEASIBLE`, és a **validált** cél szigorúan kisebb a
   validált baseline-nál.
5. Különben a változatlan baseline marad. Ha a baseline maga nem `FEASIBLE`, a státusz
   `BASELINE_NOT_FEASIBLE`, és a baseline a saját státuszával marad.

**`RouteProblem` (élő, opt-in), egyetlen S0 réteg:**

1. Az EVOLVE-03 `SeamProblem` építi a tervet a jelölt varrataival, eredeti sorrendben.
2. Új sorrendnél újraszekvenálás, friss, direkt `JOINT_LINEAR_5D` utazással és 02.7.6B
   tanúsítvánnyal. Ha a tanúsítvány nem jön meg: `UNRESOLVED`.
3. Az identitás `route_transform` bejegyzést kap.
4. Friss `evaluate_deposition_path`: új anyagtörténet, új munkadarab-ellenőrzés.
5. Az EVOLVE-03 `validate` fut az új sorrendre.
6. Végül két további ellenőrzés:
   - **anyagaláírás:** a kontúronkénti él-multihalmaz a gépállapotokkal, a lerakási
     becsléssel és a térfogattal egyezik az EVOLVE-03 referencia-rekordéval;
   - **teljes E:** legfeljebb `FILAMENT_TOLERANCE_MM = 1e-9` eltérés.

**E-szemantika:**

- Az `e_start/e_end_filament_mm` **kumulatív**. A `delta_filament_mm` (relatív) ezek
  különbsége, ezért más sorrendnél az utolsó ulp-kben változik (mért: ≈1,2e-16 mm).
- Ezért az aláírás az élenkénti becslést (`deposition`) és a `delta_volume_mm3`-at
  hasonlítja, a teljes E-t tűréssel. Az E = 0 utazást az EVOLVE-03 `validate` ellenőrzi
  (`TRAVEL_EXTRUDES`).

**Bizonyíték-újrahasználat:**

- Jelöltek között semmi nem öröklődik: minden validálás friss build, friss utazási
  tanúsítvány és friss időrendi kiértékelés.
- Pontmintás ütközés vagy rövidebb út önmagában nem léptet elő pályát.
- Végrehajtásra kész kimenet nincs, G-kód sincs.

**M12–M15:**

- **Nem használtam őket**, a bekötésük továbbra is `PLANNED`.
  - M12: integrál nincs.
  - M13: az LOD-0 csúcsok változatlanok, nincs újrafelbontás.
  - M14/M15: az orientáció és a szerszámtengely-törvény rögzített.
- Az M17 az `M15`-öt csak gráf-előfeltételként követeli meg.
- **Élő importőr:** sem az M17-nek, sem az M12/M13/M15-nek nincs; egyedül az M14-et
  importálja az M15.

## GATE-2 · Minimális bizonyíték

**Szintetikus, független fixture-ök**
([test_global_route.py](../../tests/test_global_route.py), `KernelTest`, 7 teszt):

| Teszt | Mit igazol |
|---|---|
| `test_known_minimum_and_bitwise_brute_force_oracle` | Négyzet, 4 egyelemű kontúr: baseline (√200 + 10) + √200 → 30,0. Az első optimum `[0, 2, 1, 3]`. 40 véletlen esetben a minimum **bitre** = brute force (minden sorrend × minden varrat-n-es). |
| `test_seam_dp_matches_evolve03_dp_for_the_fixed_order` | 20 véletlen 3D eset: a varrat-DP = EVOLVE-03 `travel_optimum` (≤ 1e-9), a DP-költség = a kanonikus költség |
| `test_deterministic_ties_keep_baseline_and_repeat` | Az optimális baseline marad (`NOT_IMPROVED`, nincs validálás). Két futás JSON-ja azonos. |
| `test_blocked_shorter_route_and_unresolved_never_accepted` | Ha a rövidebb út `REJECTED` vagy `UNRESOLVED`, sosem fogadjuk el; a következő egyenértékű, megvalósítható jöhet. Ha minden jelölt blokkolt: baseline. |
| `test_infeasible_baseline_is_kept_with_its_status` | `BASELINE_NOT_FEASIBLE`, elfogadás nincs |
| `test_precedence_islands_and_holes` | Két sziget lyukkal és egy önálló sziget: a precedencia `{(1, 0), (2, 3)}`, 30 = 5!/(2·2) sorrend, mind tartja. Réteg-sorrend és él-érintés → azonos sziget. A precedenciát sértő baseline → hiba. |
| `test_no_dof_invalid_instances_and_heuristic_bounds` | Egy kontúr: `NO_DOF`. Hibás bemenet (NaN, ciklus, nem permutáció, rossz varrat, rossz index) → `RouteError`. 9 kontúr (9! > 5040) → `HEURISTIC`/`NOT_PROVEN`, ≤ 400 kiértékelés, determinisztikus, ≤ baseline; 7 kontúrnál a heurisztika ≥ az egzakt. |

**Élő, valós STL** (`LiveTwoTowersTest`, 2 teszt, `demo_two_towers.stl`, `config-v1.2`):

- **Eredeti sorrend:** a rekord `content_sha256`-ja **azonos** az EVOLVE-03
  `evaluate_full` referencia-rekordjáéval.
- **Fordított sorrend:** `FEASIBLE`, `route_transform` bejegyzéssel. Az első EXTRUDE a
  másik toronyé.
- **Új anyagtörténet:** az utazás munkadarab-ellenőrzése `MODEL_WORKPIECE_CLEAR`, a már
  lerakott másik toronyhoz képest újraellenőrizve.
- **Anyag:** térfogat és E azonos (tűrésen belül), az aláírás egyezik.
- **Nem megengedett sorrend:** `ORDER_NOT_ADMISSIBLE`.
- **Optimum:** az `optimize` eredménye `IMPROVED` 60 → 40 = EVOLVE-03 DP. A
  sorrend-döntetlennél a baseline-sorrend marad.
- **Elutasított utazás:** ha az újraszekvenált utazás tanúsítványa elutasított
  (célzottan injektált hiba), az eredmény `UNRESOLVED`, célérték nélkül.
- **Többrétegű ablak:** `LIVE_SINGLE_LAYER_ONLY`.

**Reprezentatív valós STL-futás** ([real.json](../../headless_results/task_math_17/real.json),
`scripts/task_math_17.py real`):

| Modell | Kontúrok / szigetek | Megengedett sorrend | Módszer | Validált baseline → eredmény | Sorrend, varrat | Min. tanúsított hézag | Idő |
|---|---|---:|---|---|---|---|---:|
| `demo_two_towers.stl` (repó) | 2 (8, 8) / 2 | 2 | egzakt | 60,0 → **40,0** | `[0, 1]`, `[3, 1]` | 1,50 → 0,25 mm | 4,1 + 5,9 s |
| `demo_torus.stl` (repó) | 2 (64, 64) / 1 (lyuk + külső) | 1 | egzakt | 4,2899 → **4,0613** | `[0, 1]`, `[9, 9]` | 4,35 → 4,35 mm | 10,4 + 26,3 s |
| `demo_four_towers.stl` (generált) | 4 × 8 / 4 | 24 | egzakt | 178,64 → **120,00** (csak varrat: 153,14) | `[0, 2, 1, 3]`, `[5, 1, 3, 7]` | 0,12 → 0,25 mm | 5,0 + 13,8 s |

- Minden eredmény élő `FEASIBLE`: `MODEL_EVALUATED_COMPLETE`, minden művelet
  `NO_DETECTED_VIOLATION` + 4 tanúsítvány, az utazás munkadarab-ellenőrzése
  `MODEL_WORKPIECE_CLEAR`.
- Térfogat és E változatlan (tűrésen belül). Mindegyik első validált jelölt elfogadva
  (1 validálás).
- **Csúcs-RSS:** 57,3 MB. A teljes `real` futás 66 s.
- **A négy torony** a [task_math_17.py](../../scripts/task_math_17.py) `models` parancsával
  generált fixture: négy 20 × 20 × 1 mm-es doboz (±30, ±30) mm-en, sha `551b6d00…`.
  - Nem repó-modell, de valódi STL-ként fut végig a teljes láncon.
  - Itt a sorrend-szabadságfok 33,1 mm-t ad a csak-varrat optimumhoz képest.
- **A tanúsított hézag** csak jelentve van, nem cél és nem súlyozott:
  - **A két toronynál csökkent: 1,50 → 0,25 mm.** Mindkét érték tanúsított (NDV). Ugyanez
    az EVOLVE-03 utazás-optimális elitje is; az EVOLVE-03 Pareto-archívuma a két
    változatot együtt tartotta meg.
  - A tórusznál változatlan, a négy toronynál 0,12 → 0,25 mm-re nőtt.
  - Az M17 egyetlen célt minimalizál, a megvalósíthatóság kemény feltétel. Hogy a
    hézag-csökkenés elfogadható-e, az felhasználói döntés; ezért nincs alapértelmezett
    bekötés.

Nagy generációs keresés, sűrű ütközéstérkép vagy régi benchmark nem futott.

## GATE-3 · Szűkített lezárás

**Futtatott tesztek** (napló: [tests.log](../../headless_results/task_math_17/tests.log)):

| Parancs | Tesztek | Kilépési kód |
|---|---:|---:|
| `.venv-dev/bin/python -B tests/test_global_route.py -v` | 9 OK, 0 kihagyás | 0 (21 s) |
| Discovery-begyűjtés futtatás nélkül (`discover -p test_global_route.py` / `test_evaluator_hygiene.py`) | 1 + 1 burkoló | 0 |

A naplóban egy első begyűjtés-ellenőrző kísérlet is szerepel: a saját segédkódom
lapítási hibája miatt kilépési kód 1 lett, nem a tesztek miatt. A javított kísérlet
eredménye 0.

**Újrahasznosított bizonyíték (hash-kötve):**

- **M16B:** 8 új + 67 érintett teszt OK
  ([tests.log](../../headless_results/task_math_16b/tests.log)).
  - Hash a G3-futáskor: `collision.py` `e5415b8d…`, `path_point_evaluator.py`
    `48c4cbce…`, `test_evaluator_hygiene.py` `18a68e58…`.
  - Azonos az M16B riportban rögzítettel, ezért nem futott újra.
- **M16 nagy motor-regresszió:** csak a változatlan függőségekre érvényes. A
  `collision.py` és a kiértékelő az M16B-ben változott; ezek érintett tesztjei az M16B-ben
  frissen futottak.

**Függőség-audit:**

- A `global_route.py` csak a változatlan EVOLVE- és PATH-BRIDGE-modulokat importálja (12/12
  hash = `HEAD`).
- Az új modult élő motormodul nem importálja.
- **Ezért nincs érintett meglévő regresszió** az M17-hez.
- A pipeline-discovery két új burkolóval bővül (174 → 176).

**`NOT_RUN` (nem PASS):**

- a teljes pipeline-, machine- és learning-csomag;
- a gui/render csomag (nincs GUI/render-változás);
- az EVOLVE-03/PATH-POST kampányok és a régi benchmarkok.

**Whitespace:**

- `git diff --check`: kilépési kód 0.
- Az új fájlokban (`git diff --no-index --check`) nincs záró szóköz.

## Hash-ek (SHA-256)

| Fájl | SHA-256 |
|---|---|
| `core/learning/global_route.py` | `cad5aa56385688de6c3146422e039351baed97ed8210b8187a6fc207d2d912da` |
| `tests/test_global_route.py` | `2687a1d1df8ceaf05374227f96bf2a6dcbe97c28dc68cedb4cad970e52762d84` |
| `scripts/task_math_17.py` | `c2197554e4e2fce9b494286fb326878b0e027ece5f026e250183f727b4f1d86f` |
| `headless_results/task_math_17/real.json` | `65af5747c27e3a6ce639084b28cabd0b11f44a6d6a300b3fa32ca5b83544ffb8` |
| `headless_results/task_math_17/audit.json` | `5edcfb9ef3f2a73065fe0116048e06ee485a77c289e5c6b8724e9a4e608527a9` |
| `headless_results/task_math_17/preflight.txt` | `a0f4a4360d613da9133ae52209f436d89a8ab6c3e9f9818a7c5d6aa5c6987db3` |
| `headless_results/task_math_17/tests.log` | `3b0bec77e914911e193d5199e128322b936480a75d4119fffea99a6176eec19d` |
| `headless_results/task_math_17/models/demo_four_towers.stl` | `551b6d00024ed57423693fdbfcc7b3e14b9b8a98cf01755d8627f70e87f5f3e0` |

- A `real.json` a `global_route.py` `cad5aa56…` állapotán készült; maga a fájl is rögzíti.
- A szkript `real` parancsa ezután nem változott; csak az `audit` bővült az
  archív-identitás összevetésével.

## Korlátok és kockázatok

1. **Hatókör:**
   - egyetlen S0 réteg élőben;
   - a többrétegű ablak csak a kernelben;
   - csak a szigetek sorrendje és a varrat;
   - utazási közbenső pontokat nem optimalizál.
2. **A cél geometriai hossz**, nem gépidő és nem biztonság. A tanúsított hézag csak
   jelentve van. A két toronynál az elfogadott útvonal hézaga kisebb (1,50 → 0,25 mm,
   tanúsítottan); egy élő bekötés előtt dönteni kell a hézag kezeléséről (pl. a Pareto
   megtartása vagy egy alsó korlát).
3. **Optimalitás:**
   - az egzakt felsorolás csak a definiált megengedett térben optimális (≤ 5040
     sorrend);
   - fölötte `NOT_PROVEN`;
   - globális optimalitást nem állítok.
4. **Az élő validálás** a meglévő PATH-BRIDGE modell szintjén történik:
   - csak az első rétegen van támasz;
   - a billenő lemeznél `UNRESOLVED` marad;
   - a `check_motion` mintavételezett, a folytonos garancia csak a 02.7.6B saját
     tartományán érvényes.
5. **Bekötés:** a `build_deposition_path` nem fogad sorrendet, ezért az M17 a tervet maga
   szekvenálja újra. A privát `_travel_segments`-et használja (a PATH-POST `_check_motion`
   precedense alapján). Élő, alapértelmezett bekötés: `PLANNED`.
6. **Régi azonosító-eltérés** (az EVOLVE-03 archívum ↔ a mostani `evolve_deposition` /
   `deposition_path`): már a `HEAD`-ben megvolt; `PATH-REVALIDATE-01` `PLANNED`.
7. Nincs commit/tag, GUI-fejlesztés, profilváltozás, függőség-telepítés, G-kód vagy
   fizikai mozgás; az M18 nem indult. **`NOT_QUALIFIED`.**

## Későbbi checkpointra szánt fájlok (M16B + M17)

| Csoport | Fájlok |
|---|---|
| Forrás | `versions/v2.0.12/source/core/machine/collision.py` (M), `core/machine/path_point_evaluator.py` (M), `core/learning/global_route.py` (új) |
| Teszt | `tests/test_evaluator_hygiene.py`, `tests/test_global_route.py` |
| Szkript | `scripts/task_math_16b.py` (új), `scripts/task_math_17.py` (M, a váz helyett) |
| Riport | `docs/reports/TASK-MATH-16B_REPORT.md` (új), `docs/reports/TASK-MATH-17_REPORT.md` (M) |
| Gráf | `docs/reports/logics/check.md`, `check1.md` (M) |
| Bizonyíték | `headless_results/task_math_16b/` (3 fájl), `headless_results/task_math_17/` (5 fájl + `models/demo_four_towers.stl`) |
| Kizárva | `TASK-MATH-17_Codex.md` és a korábbi 52 kizárás |
