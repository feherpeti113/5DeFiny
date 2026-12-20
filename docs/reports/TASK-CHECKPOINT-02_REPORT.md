# TASK-CHECKPOINT-02 · M07/M08 pillanatkép (G0–G1)

> **G0 PASS, G1 PASS. A G2 (staging, commit, `math-01-08` címke) nem indult; külön
> jóváhagyást igényel.** Forrás, profil és archívum nem módosult, `git add` nem futott.
> A fizikai `NOT_QUALIFIED` állapot változatlan.
>
> Az állapotok nem emelkedtek:
>
> - **M07:** planáris rész `VERIFIED`; EVOLVE/VIS integráció `PARTIAL`
>   (`SEAM-SYNC-01` `PLANNED`).
> - **M08:** helyesség `VERIFIED`, teljesítmény `PARTIAL`.
> - **`VERSIONED`:** mindkettőnél függőben.

## G0 · Audit — PASS

### Alap

`HEAD`, `evolve-03` és `math-01-06^{}` egyaránt
`be68b550374851fbe02149c3425b9aa67dad7288`. Az aktuális ág `evolve-03`. Staged
változás nincs.

### A változások besorolása (pontos útvonalak)

| Osztály | Útvonal | Állapot | Forrás |
|---|---|---|---|
| Forrás | `versions/v2.0.12/source/core/slicer.py` | M | M07 + M08 |
| Forrás | `versions/v2.0.12/source/core/machine/calibration.py` | M | M08 (dokumentált jelöltlekérdezés) |
| Forrás | `versions/v2.0.12/source/core/slicing/seam_selection.py` | új | M07 |
| Forrás | `versions/v2.0.12/source/core/slicing/triangle_index.py` | új | M08 |
| Teszt | `tests/test_seam_selection.py` | új | M07 |
| Teszt | `tests/test_triangle_index.py` | új | M08 |
| Szkript | `scripts/task_math_07.py` | M (a vázlat helyett) | M07 |
| Szkript | `scripts/task_math_08.py` | M (a vázlat helyett) | M08 |
| Riport | `docs/reports/TASK-MATH-07_REPORT.md` | M (a sablon helyett) | M07 |
| Riport | `docs/reports/TASK-MATH-08_REPORT.md` | M (a sablon helyett) | M08 |
| Gráf | `docs/reports/logics/check.md` | M | M07/M08 állapot |
| Gráf | `docs/reports/logics/check1.md` | M | M07/M08 állapot |
| Riport | `docs/reports/TASK-CHECKPOINT-02_REPORT.md` | új | ez a riport |
| Bizonyíték | `headless_results/task_math_07/` (6 fájl, 31 MB) | új | M07 |
| Bizonyíték | `headless_results/task_math_08/` (6 fájl, 44 KB) | új | M08 |
| Bizonyíték | `headless_results/task_checkpoint_02/` (13 fájl) | új | ez a G1 |
| Utasítás | `TASK-MATH-07_Codex.md`, `TASK-MATH-08_Codex.md`, `TASK-CHECKPOINT-02_Codex.md` | új | jóváhagyásra (lásd lent) |

**Kizárva, érintetlenül megőrizve:**

| Útvonal | Méret | Indok |
|---|---|---|
| `.vscode/settings.json` | – | szerkesztőbeállítás |
| `demo/` | 23 fájl, 15 MB | ismeretlen eredet |
| `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210746/` | 8 fájl | ismeretlen GUI-export |
| `headless_results/task_02_07_06b_vis_03/gui_exports/20261126-210753/` | 8 fájl | ismeretlen GUI-export |
| `TASK-MATH-09_Codex.md` | – | az M09 nem indult, a GUARD tiltja |

### Védett területek

- **Profil és kinematika:** `machine_profiles.py`, `klipper_profile_sync.py` (v2.0.11 és
  v2.0.12) és a `versions/v2.0.12/config/` (2 JSON) a BASE-zel azonos.
- **Régebbi verziók:** a `versions/v2.0.11` diffje üres.
- **Archívumok:** a követett `headless_results/` diffje üres. A három új bizonyítékkönyvtár
  új útvonal; felülírás nincs.
- **Gépkód:** a `core/machine/` alatt csak a `calibration.py` változott. A diff a
  rétegenkénti maszkot cseréli a `triangle_index.ZIntervalIndex` lekérdezésére
  (+8/−4 sor). Ez az M08 riportban dokumentált, és az orákulum szerint bitazonos
  kimenetet ad.
- **Egyéb:** a fenti 8 módosított, követett fájlon kívül nincs követett változás.

### A riportok és manifesztek összevetése

- **M07 pillanatkép-manifeszt** (`task_math_08/m07_baseline_manifest.txt`): 6/7 fájl
  egyezik. A `slicer.py` eltér, mert az M08 szándékosan módosította; az M08 riport ezt
  rögzíti.
- **Az M08 orákulum** (40/40, bitazonos) a végső `slicer.py`/`calibration.py` kimenetét
  az M07 pillanatképhez köti. Az M07 fingerprint-bizonyítékai a pre-M08 állapoton
  készültek, és ezen keresztül érvényesek a végső pillanatképre.
- **Történeti állítás az M07 riportban** (`TASK-MATH-07_REPORT.md:222`): „a teljes
  `core/machine/` … diffje üres”. Ez az M07 lezárásakor igaz volt; a végső
  pillanatképben az M08 miatt a `calibration.py` eltér. A riportot nem írtam át.
  **Döntés kérdése**, hogy kapjon-e egy egysoros utólagos megjegyzést a G2 előtt.
- **Gráfállapot:** a `check.md`/`check1.md` M07 és M08 sorai a fenti, nem emelt
  állapotokat mutatják. A `VERSIONED` függőben, az `M09` `WAITING`.

## G1 · Ellenőrzés — PASS

### Friss futtatás a pillanatkép hash-eihez kötve

A korábbi M08 futások a forrás utolsó módosítása (18:38:55) után készültek, de a
naplók csak ideiglenes helyen voltak, és a hash-ek nem voltak rögzítve. Ezért friss
futás készült (2026-11-28 19:47:50–20:03:18):

- előtte és utána a 27 útvonal SHA-256 manifesztje;
- a két manifeszt bájtra azonos, tehát a futás alatt nem változott semmi.

| Ellenőrzés | Kilépési kód | Eredmény |
|---|---:|---:|
| MATH-01 `test_planar_layer_height.py` | 0 | 14/14 |
| MATH-02 `test_planar_contour_topology.py` | 0 | 28/28 |
| MATH-03 `test_model_identity.py` | 0 | 29/29 |
| MATH-04 `test_slice_cache_identity.py` | 0 | 18/18 |
| MATH-05 `test_planar_infill.py` | 0 | 22/22 |
| MATH-06 `test_extrusion_math.py` | 0 | 14/14 |
| MATH-07 `test_seam_selection.py` | 0 | 14/14 |
| MATH-08 `test_triangle_index.py` | 0 | 14/14 |
| Pipeline-csomag | 0 | 165/165 |
| Machine-csomag | 0 | 325/325 |
| Learning-csomag | 0 | 133/133 |
| Render-csomag | 0 | 6/6 |
| GUI-csomag (offscreen Qt) | 0 | 84/84 |

**Kihagyások és számok:**

- Kihagyott teszt 0 (`skipped` találat nincs a naplókban); teszt nem gyengült.
- A pipeline 165 = a MATH-06 végi 163, plusz a MATH-07 és a MATH-08 egy-egy
  `discover`-burkolója. Ezek a teljes tesztmodult friss interpreterben, az aktív forráson
  futtatják.

**Környezet:** Intel macOS 12.7.6, CPython 3.9.6 (`.venv-dev`), NumPy 1.26.4.

**Parancsok:**

```sh
xargs shasum -a 256 < headless_results/task_checkpoint_02/snapshot_paths.txt   # előtte és utána
.venv-dev/bin/python -B tests/<MATH-01…08 tesztfájl>.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning --suite gui --suite render
```

**Bizonyíték:** `headless_results/task_checkpoint_02/`:

- `snapshot_paths.txt`;
- `snapshot_manifest_pre.txt` és `snapshot_manifest_post.txt`; a manifeszt SHA-256 hash-e
  `2fd4abfb32b257fe5a825765bd58a8e9b0b95d111a7144f55e13cd6cd9562470`;
- `logs/summary.txt`, `logs/suites.log` és 8 célzott tesztnapló.

A pillanatkép fő hash-ei (SHA-256, első 16 jegy; a teljes érték a manifesztben):

| Útvonal | SHA-256 |
|---|---|
| `core/slicer.py` | `4b7860657e7ac2b9` |
| `core/machine/calibration.py` | `dd5ed3d7955b74d4` |
| `core/slicing/seam_selection.py` | `accfda626563aae5` |
| `core/slicing/triangle_index.py` | `5ad8a12ffd7c07a9` |
| `tests/test_seam_selection.py` | `d4f8d647078c4378` |
| `tests/test_triangle_index.py` | `3fd2c6e0c0068eaf` |
| `scripts/task_math_07.py` | `0f1c4bfdaf7dbd6a` |
| `scripts/task_math_08.py` | `1bdececb8c77be57` |

### Whitespace

| Ellenőrzés | Eredmény |
|---|---|
| Követett módosítások (`git diff --check HEAD`) | hibátlan |
| Új fájlok, index nélkül (`git diff --no-index --check /dev/null <fájl>`) | hibátlan, egy kivétellel |

**A kivétel:** `headless_results/task_checkpoint_02/logs/suites.log` 7 sora
(241, 244, 271, 274, 290, 293, 833) szó szerinti tesztkimenetként záró szóközt tartalmaz:

- az exportáló eszköz táblázatsorai;
- egy unittest-sor, amelybe más kimenet ékelődött.

A naplót a szabály szerint szó szerint megőriztem. A G2 `git diff --cached --check`
ezt a 7 sort jelezni fogja; ez dokumentált, várt eltérés, nem javítandó.

A staging-ellenőrzés a G2-ben külön, a ténylegesen stage-elt útvonalakon fut le.

## Javasolt staging-lista (G2, csak jóváhagyás után)

Csak explicit útvonalakkal, `git add -A` nélkül.

**Követett, módosított (8):**

```
versions/v2.0.12/source/core/slicer.py
versions/v2.0.12/source/core/machine/calibration.py
scripts/task_math_07.py
scripts/task_math_08.py
docs/reports/TASK-MATH-07_REPORT.md
docs/reports/TASK-MATH-08_REPORT.md
docs/reports/logics/check.md
docs/reports/logics/check1.md
```

**Új, forrás, teszt és riport (5):**

```
versions/v2.0.12/source/core/slicing/seam_selection.py
versions/v2.0.12/source/core/slicing/triangle_index.py
tests/test_seam_selection.py
tests/test_triangle_index.py
docs/reports/TASK-CHECKPOINT-02_REPORT.md
```

**Új, bizonyíték (25):**

```
headless_results/task_math_07/bench_baseline.json
headless_results/task_math_07/bench_interleaved.json
headless_results/task_math_07/bench_new.json
headless_results/task_math_07/compare.json
headless_results/task_math_07/fingerprint_baseline.json
headless_results/task_math_07/fingerprint_new.json
headless_results/task_math_08/bench.json
headless_results/task_math_08/candidates.json
headless_results/task_math_08/compare.json
headless_results/task_math_08/m07_baseline_manifest.txt
headless_results/task_math_08/oracle_baseline.json
headless_results/task_math_08/oracle_new.json
headless_results/task_checkpoint_02/snapshot_paths.txt
headless_results/task_checkpoint_02/snapshot_manifest_pre.txt
headless_results/task_checkpoint_02/snapshot_manifest_post.txt
headless_results/task_checkpoint_02/logs/summary.txt
headless_results/task_checkpoint_02/logs/suites.log
headless_results/task_checkpoint_02/logs/test_planar_layer_height.log
headless_results/task_checkpoint_02/logs/test_planar_contour_topology.log
headless_results/task_checkpoint_02/logs/test_model_identity.log
headless_results/task_checkpoint_02/logs/test_slice_cache_identity.log
headless_results/task_checkpoint_02/logs/test_planar_infill.log
headless_results/task_checkpoint_02/logs/test_extrusion_math.log
headless_results/task_checkpoint_02/logs/test_seam_selection.log
headless_results/task_checkpoint_02/logs/test_triangle_index.log
```

**Új, utasítás (3, külön jóváhagyással):**

```
TASK-MATH-07_Codex.md
TASK-MATH-08_Codex.md
TASK-CHECKPOINT-02_Codex.md
```

Precedens: a `TASK-CHECKPOINT-01_Codex.md` és a `CHECK-ARCH-01_Codex.md` a gyökérben
követett.

Összesen 41 útvonal (38 a három utasításfájl nélkül).

## Akadályok és döntések

Blokkoló nincs. Jóváhagyást igényel:

1. **A G2 elindítása**: staging, commit az `evolve-03`-on, annotált `math-01-08` címke.
   A címke ma nem létezik, felülírás nem lesz.
2. **A három `*_Codex.md` utasításfájl** felvétele.
3. **A 31 MB-os M07 fingerprint-JSON-ok** felvétele. Precedens: a követett archívumban
   556 MB-os SQLite is van. Alternatíva lehet a csak `compare.json` + benchmark
   felvétele, de akkor a tűréses összevetés nyers adata kimarad.
4. **Opcionális:** egysoros utólagos megjegyzés a `TASK-MATH-07_REPORT.md:222` történeti
   állításához.

A végső commit SHA a címkézett riporton kívül kerül rögzítésre (follow-up), mert a
riport nem tartalmazhatja a saját commitjának hash-ét.
