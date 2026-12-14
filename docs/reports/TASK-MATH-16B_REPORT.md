# TASK-MATH-16B · Kiértékelő-higiénia (F2–F4)

**Állapot:** szűkített `VERIFIED`, élő hibajavítás (2026-11-29). Nincs commit és tag. A
fizikai állapot `NOT_QUALIFIED`.

**Előfeltétel (ellenőrizve):** a CHECKPOINT-03 lezárása a tényleges commitból és tagből.

- Commit `a964bdf53374491d0c3baadadefc3285d404700e`, szülő `866fd3fd…`.
- Annotált tag `math-01-16`, tag-objektum `2eb9d1e467a532062b9fd967bcd29e7b4a0af68b`.
- A commit pontosan 85 útvonalat tartalmaz.
- A 83 blob egyezik a staging-manifesttel; a manifest (`a1db62cc…`) és a riport
  (`29f3d538…`) hash-e is egyezik.
- A 52 kizárás érintetlen, a stage és a követett fa tiszta volt.
- Bizonyíték: [preflight.txt](../../headless_results/task_math_17/preflight.txt).

## Reprodukció a javítás előtt

A [task_math_16b.py](../../scripts/task_math_16b.py) `repro` parancsa (ugyanaz a
szkriptverzió előtte és utána) a tényleges forráson figyel meg. A forrás akkor:
`collision.py` `dcb5c3df…`, `path_point_evaluator.py` `a6e39545…`.

Bizonyíték: [repro_before.json](../../headless_results/task_math_16b/repro_before.json).

| Lelet | Megfigyelés (előtte) | Súly |
|---|---|---|
| **F2** | Egy példányon beállított `material_index_kernel = SPATIAL_HASH_V0` a kiértékelő privát másolatán (`dataclasses.replace`) `MATERIAL_CANDIDATE_INDEX_V1` lett: csendes visszaesés az osztály-alapértékre. | választási hiba (az eredmény azonos) |
| **F3** referencia | Egy kötegben két új szegmens (egy érvényes a fej alatt, egy NaN) → `ValueError`. A cache-ben 5 cella maradt `segment_count = 4` mellett. A helyben javított listán az újrapróba 7 cellát adott 6 helyett, és **kétszer** jelezte ugyanazt a kontaktot. | duplikált előtag |
| **F3** jelölt | Ugyanott a cache `segment_count = 6`-tal megtartotta a hibás cellát. Javított bemenetre is `ValueError` jött (elavult hibaállapot). | fail-closed, de nem helyreálló |
| **F4** | A fej X, Y vagy Z koordinátája NaN, +Inf vagy −Inf, mind a 9 esetben, mindkét kernellel: a `check_pose` hiba nélkül `collided = False`-t adott (távolság 0 vagy ∞). A kiértékelő **`SAFE` / `CLEAR`** eredményt adott, holott ugyanaz a véges póz ütközik. | **fail-open** |

## Javítás (csak a megerősített hibák)

**[collision.py](../../versions/v2.0.12/source/core/machine/collision.py)**
(`dcb5c3df…` → `e5415b8d095730db…`, +50/−10 sor):

- **`CollisionWorld.private_copy()` (F2).**
  - `dataclasses.replace` másolat friss anyag-cache-sel.
  - Ha a példányon kifejezetten be van állítva `material_index_kernel`, átviszi.
  - Az osztályt nem módosítja, és nem esik vissza csendben.
  - A kernel továbbra sem dataclass-mező, így a `world_fingerprint` változatlan.
- **`reset_material_cache()` és dokumentált cache-szerződés (F3).**
  - A cache csak az **ugyanahhoz a listaobjektumhoz való hozzáfűzést** támogatja.
  - Minden más változtatáshoz új lista vagy `reset_material_cache()` kell.
  - Tetszőleges helyben végzett módosítás támogatását nem ígérjük.
- **Atomikus invalidálás (F3).** A `check_pose` anyagfázisa (index-építés és lekérdezés) egy
  blokkban fut. Bármilyen kivételnél a teljes cache törlődik, és a kivétel tovább megy.
  - A referencia a beszúráskor, a jelölt a halasztott lekérdezéskor észleli a hibát.
  - Részleges előtag vagy elavult index nem marad.
  - A következő hívás a lista akkori állapotából újraépít.
- **`_require_finite_head()` (F4).**
  - Ha a fej X/Y/Z-je nem véges, `ValueError('Kinematikai pózhiba: …')` jön, a meglévő
    fail-closed szemantikával.
  - A `check_pose` legelején fut, minden geometriai, index- és távolságdöntés előtt.
  - A `_head_geometry` is meghívja.

**[path_point_evaluator.py](../../versions/v2.0.12/source/core/machine/path_point_evaluator.py)**
(`a6e39545…` → `48c4cbcea3fd212e…`, +3/−1 sor): a privát világmásolat
`self.world.private_copy()`, nem `replace(self.world)`.

**Változatlan:**

- érvényes geometria, kontakt-szemantika és küszöbök;
- a referencia `MaterialSpatialIndex` és a `MaterialCandidateIndex` osztály;
- `GEOM_BOUND_V2`, `motion_5d_bound`, interpolációs törvény;
- a jóváhagyott profil;
- `world_fingerprint` (legacy `6d8f4e74…`, `config-v1.2` `66edf433…`) és az osztály
  alapértelmezett kernele.

Az ismételt FK (F8) nem része ennek a feladatnak.

## Hívók (vizsgálva)

| Hívó | Viselkedés nem véges fejnél / hibás anyagnál |
|---|---|
| `check_motion` | A végpontok fejét már eddig is ellenőrizte. A mintánkénti `check_pose` most minden mintán ellenőriz; a gépállapotot a `finally` visszaállítja. |
| `PathPointEvaluator._check_collisions` | `ValueError` → `UNREACHABLE` / `collision_status = ERROR`, soha nem `SAFE`/`CLEAR` |
| `meshpoint_limits._pose_is_clear` | `ValueError` → `False` (nem szabad) |
| `workspace_map` | `ValueError` → hibasor |
| GUI `main_window` (`:1107`, `:1524`) | Véges spinbox-bemenet. A `ValueError`-szemantika a kinematikai pózhibával azonos és már létezett. GUI-teszt nem kell, mert a GUI-szerződés nem változott. |

## Ellenőrzés a javítás után

Bizonyíték: [repro_after.json](../../headless_results/task_math_16b/repro_after.json).

| Lelet | Utána |
|---|---|
| F2 | A kiértékelő privát másolata `SPATIAL_HASH_V0`-val fut; a fingerprint változatlan. A nyers `replace()` továbbra is eldobja (dokumentálva; a `private_copy()` a szerződés). |
| F3 | Mindkét kernelnél a hiba után üres cache. A javított újrapróba = friss világ: 6 cella, egyetlen kontakt. Javítatlan bemenetre újra `ValueError`. |
| F4 | 9/9 eset × 2 kernel → `ValueError`. A kiértékelő `UNREACHABLE`/`ERROR`. A véges referenciapóz változatlanul ütközik. |

**Tesztek** (napló: [tests.log](../../headless_results/task_math_16b/tests.log)):

| Parancs | Tesztek | Eredmény |
|---|---:|---|
| `.venv-dev/bin/python -B tests/test_evaluator_hygiene.py -v` (új) | 8 | OK, kilépési kód 0 |
| `.venv-dev/bin/python -B tests/test_material_candidate_index.py -v` (M16) | 7 | OK |
| `python -E -B -m unittest discover -s …/core/machine -p test_transform_collision.py -v` | 12 | OK |
| ugyanígy, `test_collision_clearance.py` | 12 | OK |
| ugyanígy, `test_path_point_evaluator.py` | 25 | OK |
| `… -s …/core/learning -p test_fix01.py -v` | 11 | OK |

Összesen 75 teszt: 0 hiba, 0 kihagyás.

**Az új tesztek** ([test_evaluator_hygiene.py](../../tests/test_evaluator_hygiene.py)):

- privát másolat mindkét kernellel és a profilok fingerprintjével;
- a kiértékelő a pózon és minden mozgásmintán a kifejezett kernelt használja; az eredmény a
  két kernelnél azonos;
- hibás hozzáfűzés → üres cache; javítatlan újrapróba → hiba; javított → friss világgal
  azonos, duplikáció nélkül;
- hibás szegmensalakok (2D, ±Inf) és a dokumentált `reset_material_cache()`;
- NaN/±Inf a fej minden tengelyén, anyaggal és anélkül;
- a véges referenciaesetek változatlanok;
- `check_motion` nem véges végponttal, illetve érvényes belső ütközéssel;
- a kiértékelő soha nem `SAFE` nem véges fejnél.

**`NOT_RUN` (nem PASS):** a teljes pipeline-, machine- és learning-csomag, valamint a
gui/render csomag. Az érvényes, véges viselkedés nem változott; a változás csak a hibás
utakat és a privát másolatot érinti. Ezt az érintett tesztek fedik le. A pipeline-
discovery egy új burkolóval bővül (174 → 175).

## Az M16 riport pontosításai (errata, a történeti riport nem íródott át)

- **F1.** A [TASK-MATH-16_REPORT.md](TASK-MATH-16_REPORT.md) GATE-1 a GUI-t „azonos
  transzformáció, növekvő szegmenslista” mintájú hívóként írja. Valójában a `main_window`
  két `check_pose`-hívása lerakott anyag nélkül fut, az index ott üres. Az inkrementális
  utat a `path_point_evaluator` és a tesztek használják.
- **F2.** „A referencia példányon vagy osztályon állítható.” Az M16 állapotában a
  kiértékelőben csak az osztályszintű választás működött. Az M16B óta a példányszintű is
  (`private_copy()`).

## Hash-ek (SHA-256)

| Fájl | SHA-256 |
|---|---|
| `core/machine/collision.py` | `e5415b8d095730db26a2c19cb38325cdfbe83084f6a3f43a3ac0bcfcc196e479` |
| `core/machine/path_point_evaluator.py` | `48c4cbcea3fd212ecaefcf8879fdd80540dd9bc53682d5c7066566b67f3f5455` |
| `tests/test_evaluator_hygiene.py` | `18a68e5864638adc7eb761a014d7a4f000c14e0c67dc8835a5ceec36557e81d6` |
| `scripts/task_math_16b.py` | `44ea1c2a597da16708ebe3d7f6dcb430282c4505a273a1151ab7bfb9a5567683` |
| `headless_results/task_math_16b/repro_before.json` | `de2d9ea71762502a633261b7669c59e2614f2e38281dd96f8c86556a79b79b03` |
| `headless_results/task_math_16b/repro_after.json` | `82f3e9687264bd4643e859458a64232dd9db359ba56ca57232f1d41c7ce0e2d9` |
| `headless_results/task_math_16b/tests.log` | `62d95be9ab458bc5cc7304983b897bb2315e386b4d3acb289d8d62d66194c7ba` |

A `git diff --check` kilépési kódja 0; az új fájlokban nincs záró szóköz.

## Korlátok

- A cache csak hozzáfűzést támogat. A nyers `dataclasses.replace(world)` továbbra is az
  osztály-alapértéket adja; a szerződés a `private_copy()`.
- A `check_motion` mintavételezett, nem tanúsított.
- A fizikai állapot `NOT_QUALIFIED`.
