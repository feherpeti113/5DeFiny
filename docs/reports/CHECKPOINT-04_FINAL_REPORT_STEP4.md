# CHECKPOINT-04 – 4. lépés: stage, commit, tag, visszaállítás (kiegészítés)

**Állapot:** a 4. lépés **PASS**. A CHECKPOINT-04 mind a négy lépése lezárult. A jóváhagyott, lezárt hatókör commitolva és címkézve van, és tiszta helyen visszaállítható. **Gyártási készültség: NOT_READY** (változatlan).
**Dátum:** 2026-12-03 · **Ág:** `evolve-03`
**Commit:** `4d0f1f4c3aace3a99386210885f989e0d6e62d11` (szülő `a964bdf`, fa `b675ce5f9c70e1948f040f61c3b698f1d7449a26`)
**Tag:** `math-01-20`, annotált, tag-objektum `06afc3abb85b23fa75c334825851a751566dc668` → `4d0f1f4c`
**Alapriport:** [CHECKPOINT-04_FINAL_REPORT.md](CHECKPOINT-04_FINAL_REPORT.md). Lezárt, nem írtuk át; abban a 4. lépés még „NEM INDULT”. Ezt az állapotot ez a kiegészítés váltja fel.
**Bizonyítékok:** [`headless_results/checkpoint_04_final_step4/`](../../headless_results/checkpoint_04_final_step4/)
**Engedély:** [`approvals.json`](../../headless_results/checkpoint_04_final_step4/approvals.json) (szó szerint), seal-pin `52552451b0dc8326ab49d1f0e7b774538f9368c4091a77f2fb047c1608e9d48e`

Nem történt:

- push, merge, reset, force vagy felülírás a fő tárolóban;
- teljes regresszió: csak discover-only és a 64 célzott harness-teszt futott, a visszaállított fán;
- termékkód-, matematikai, gép-, GUI- vagy SUPPORTFREE-módosítás;
- G-code vagy gépmozgás;
- törlés a lemezen. A 70 kizárt fájl a helyén van, a hash-ük változatlan. A D2 21 hiányzó utasításfájlját nem állítottuk vissza.

A `math-01-20` tag a dokumentációs commit után is `4d0f1f4c`-re mutat.

## Eredmény

| Lépés | Állapot | Lényeg |
|---|---|---|
| P0 Előellenőrzés | **PASS** | A seal = az engedélyezett pin = a külső pin-fájl. Mind az 1906 út egyezik a lemezzel; a porcelain 1976 = 1906 + 70. Kódmanifest `969e7093…`, identitás bájtra azonos. |
| Stage | **PASS** | A riport két parancsa (rc 0 / 0). Az indexben 1906 változás: 1845 A, 54 M, 7 D. |
| V2 verifier | **PASS** | Exit 0, nincs probléma; 1906/1906 út, 1833 bejegyzés, 69 saját kimenet. |
| Commit | **KÉSZ** | `4d0f1f4c` az `evolve-03` ágon. A fája azonos a verifierrel ellenőrzött index fájával (`b675ce5f`). |
| Tag | **KÉSZ** | `math-01-20` annotált tag (`06afc3ab`), a `math-01-16` mintájára. Előtte nem létezett. |
| A commitolt fa ellenőrzése | **PASS** | Mind az 1904 bejegyzés-, saját kimenet- és pinnelt-fájl-ellenőrzés tiszta. A munkafa minden követett fájlja (5961) = commit. |
| Visszaállítási minősítés | **PASS** | Bundle → tiszta klón, fsck tiszta. 5961 fájl bájtra és módra egyezik. Kódmanifest és identitás egyezik; discover 6/6 = regiszter; harness 64/64. Visszajátszott verifier PASS. |
| Fő tároló érintetlen | **PASS** | A pillanatkép a minősítés előtt és után azonos: ref-ek, `.git/index` bájtjai, porcelain, követett fájlok, kizárások, learning-DB, `.venv-dev`. |
| Dokumentációs commit | **ebben a commitban** | Csak ez a riport és a `checkpoint_04_final_step4/` (7. pont) |
| Gyártási készültség | **NOT_READY** | Nincs G-code- vagy exportút. Az M20 `SIMULTANEOUS_DEPOSITION` és `TIME_LAW` UNRESOLVED. |

## 1. Előellenőrzés (P0)

Csak olvasott; az eredmény a tárolón kívülre került. [`preflight.json`](../../headless_results/checkpoint_04_final_step4/preflight.json), szonda: [`probes/preflight.py`](../../headless_results/checkpoint_04_final_step4/probes/preflight.py).

- **Állapot:**
  - HEAD `a964bdf`, ág `evolve-03`;
  - üres index, nincs konfliktus, nincs stash;
  - `math-01-20` nincs, a profilváltozó nincs beállítva.
- **Pin:**
  - a seal SHA-256-ja = a felhasználó által engedélyezett `52552451…` = a külső pin-fájl (`CHECKPOINT-04_seal_pin.json`);
  - a manifest `5101e281…` = pin-fájl = a seal `manifest_sha256`-ja;
  - a HEAD mind a hármon azonos;
  - a manifest és a seal a verifier saját betöltőivel is betölt.
- **Lezárt halmaz és lemez:**
  - a `checkpoint_04_final/checksums.sha256` mind egyezik;
  - minden add, modify és move cél, valamint mind a 69 saját kimenet SHA-256-ja és futtathatósági bitje a jóváhagyott;
  - az 5 törlés és a 2 move-forrás hiányzik a munkafából.
- **Stage-listák:**
  - `stage_add.nul` 1899 + `stage_rm.nul` 7, diszjunktak;
  - az uniójuk pontosan a manifest 1906 útja;
  - az `rm` lista = a törlések + a move-források.
- **Porcelain:**
  - 1976 út = 1906 stage-út + 70 kizárás;
  - nincs el nem számolt út;
  - a 70 kizárás mind követetlen és a lemezen van; a hash-üket rögzítettük.
- **Kódmanifest V2:** 259 fájl, `969e70936bbbe184855198868f759892108395eb6875423b4acdef4efc74f7d9`, a térkép = `step2/code_manifest_v2_final.json`.
- **Identitás:** bájtra azonos a `regression_04/identity_post.json`-nal; motor `b1d8b390…`.
- **Learning-DB:** a stat azonos az 1. lépésével.

## 2. Stage és V2 verifier

A stage pontosan a lezárt riport két parancsával futott ([`stage/stage_commands.log`](../../headless_results/checkpoint_04_final_step4/stage/stage_commands.log), 18:07:23Z):

```sh
git --literal-pathspecs add --pathspec-from-file=headless_results/checkpoint_04_final/stage/stage_add.nul --pathspec-file-nul
git --literal-pathspecs rm -q --cached --ignore-unmatch --pathspec-from-file=headless_results/checkpoint_04_final/stage/stage_rm.nul --pathspec-file-nul
```

- Mindkettő rc 0. A `git diff --cached --no-renames` szerint 1906 változás van az indexben.
- **Verifier** ([`stage/verifier_v2.json`](../../headless_results/checkpoint_04_final_step4/stage/verifier_v2.json)):
  - `verify_checkpoint_stage.py --seal-sha256 52552451…`, kimenet **PASS**, exit 0, `problems: []`;
  - tények: `expected_paths` 1906, `staged_changes` 1906, 1833 bejegyzés (1772 add, 54 modify, 5 delete, 2 move), 69 saját kimenet, 0 konfliktus.
- **Az ellenőrzött index fája** ([`stage/index_tree.txt`](../../headless_results/checkpoint_04_final_step4/stage/index_tree.txt)): `b675ce5f…`. Nincs unstaged változás követett fájlban; követetlen út: 70 (a kizárások). A konzolon látott értékek a parancsaikkal: [`stage/post_stage_console.txt`](../../headless_results/checkpoint_04_final_step4/stage/post_stage_console.txt).

## 3. Commit és tag

- **Commit** `4d0f1f4c3aace3a99386210885f989e0d6e62d11`:
  - csak akkor futott, ha a HEAD = `a964bdf` és a `git write-tree` = `b675ce5f` (közvetlenül előtte ellenőrizve);
  - egyetlen szülő: `a964bdf`; hook nincs;
  - üzenet: [`commit/commit_message.txt`](../../headless_results/checkpoint_04_final_step4/commit/commit_message.txt), objektum: [`commit/commit_object.txt`](../../headless_results/checkpoint_04_final_step4/commit/commit_object.txt).
- **Tag** `math-01-20`:
  - annotált, a `math-01-16` mintájára;
  - csak akkor jött létre, ha előtte nem létezett;
  - objektum `06afc3ab…`, típus `commit`, cél `4d0f1f4c` ([`commit/tag_object.txt`](../../headless_results/checkpoint_04_final_step4/commit/tag_object.txt)).

## 4. A commitolt fa ellenőrzése (P1)

[`commit/commit_check.json`](../../headless_results/checkpoint_04_final_step4/commit/commit_check.json), szonda: [`probes/commit_check.py`](../../headless_results/checkpoint_04_final_step4/probes/commit_check.py). Csak olvasott.

- **Ref-ek:**
  - `evolve-03` = HEAD = `4d0f1f4c`, szülő `a964bdf`;
  - a fa = az ellenőrzött index fája (`b675ce5f`);
  - a tag annotált, és a commitra mutat;
  - minden más ref azonos az előellenőrzéskorival.
- **Diff** `a964bdf..4d0f1f4c` (`--no-renames`): 1906 út, pontosan a lezárt halmaz; A 1845, M 54, D 7.
- **Bejegyzésenként**, 1904 ellenőrzés a commit fájából:
  - minden blob SHA-256-ja és módja a jóváhagyott;
  - a modify bejegyzések szülőoldali blobja a jóváhagyott `baseline_blob`;
  - a törlések és a move-források hiányoznak;
  - a move-célok a baseline blobot tartják;
  - a manifest és a seal bájtjai a commitban a pinnelt digestek.
  - Probléma: 0.
- **Munkafa:**
  - mind az 5961 követett út munkafa-blobja = a commité (`git hash-object --no-filters`, írás nélkül), a módok is;
  - az index = a commit;
  - a porcelain pontosan a 70 követetlen kizárás, a hash-ük változatlan;
  - kizárás nincs a commitban;
  - a learning-DB stat változatlan.

## 5. Visszaállítási minősítés tiszta helyen (P2)

A munkahely a tárolón kívül van: `/Users/macbookpro/FiveAxis-Slicer_backups/CHECKPOINT-04_step4/work/`, előtte nem létezett. Eredmény: [`restore/restore.json`](../../headless_results/checkpoint_04_final_step4/restore/restore.json), szonda: [`probes/restore.py`](../../headless_results/checkpoint_04_final_step4/probes/restore.py).

1. **Bundle:** `math-01-20.bundle` (`refs/heads/evolve-03` + `refs/tags/math-01-20`).
   - 578 222 438 B, SHA-256 `12ae5ffa341190313968daa1cf4a9f6d73a2966e08da568b360fedbfdb8e3369`;
   - `git bundle verify` rc 0, „complete history”.
2. **Tiszta klón a bundle-ből** (`work/restore/FiveAxis-Slicer`):
   - `git fsck --full --strict` rc 0, kimenet nélkül;
   - HEAD `4d0f1f4c`, fa `b675ce5f`, tag-objektum `06afc3ab`, a tag bájtjai azonosak a fő tárolóéval;
   - a status tiszta; a fa listája = a commité.
   - **Fájlok:** mind az 5961 bájtra (SHA-256) és módra azonos a fő munkafa megfelelő fájljával.
   - **Kódmanifest V2** a visszaállított fán: 259 fájl, `969e7093…`, a térkép = `step2/code_manifest_v2_final.json`. Az 1148 regressziós és 86 GUI-eredmény bemeneti egyenértékűségi kötése tehát a visszaállított fára is áll.
   - **Identitás** ([`restore/identity_restored.json`](../../headless_results/checkpoint_04_final_step4/restore/identity_restored.json)):
     - a `core` a visszaállított fából töltődött;
     - motor `b1d8b390…`;
     - a kimenet a checkout gyökerének cseréje után bájtra azonos a `regression_04/identity_post.json`-nal. Csak a `core_file` abszolút útja különbözik.
   - **Discover-only**, 6 csomag ([`restore/runs/discover/`](../../headless_results/checkpoint_04_final_step4/restore/runs/discover/)):
     - mind DISCOVERED, 154 / 325 / 133 / 6 / 86 / 124, exit 0;
     - regiszter `b2f904b9…`, futtató `86885112…`;
     - a teszt-ID-listák azonosak a 2. lépésével; csak az időmérés (`seconds`) tér el ([`restore/discovery_compare.json`](../../headless_results/checkpoint_04_final_step4/restore/discovery_compare.json));
     - a DISCOVERED nem teszteredmény.
   - **Célzott harness** ([`restore/runs/harness_select/`](../../headless_results/checkpoint_04_final_step4/restore/runs/harness_select/)):
     - a két verifier-tesztfájl: **SUBSET_COMPLETED 64/64** (V1 42, V2 22);
     - 0 kihagyás, exit 0, 107,9 s;
     - a klón utána is tiszta.
3. **Visszajátszás** (`work/replay/FiveAxis-Slicer`, eldobható klón):
   - `math-01-20` leválasztott checkoutja, majd a leválasztott HEAD az alapállapotra (`git update-ref --no-deref HEAD a964bdf`);
   - az index és a munkafa a commit marad; ág nem mozdult;
   - a commitolt verifier (`2a5a5034…`) a jóváhagyott pinnel: **PASS**, exit 0, 1906 staged út ([`restore/replay_verifier.json`](../../headless_results/checkpoint_04_final_step4/restore/replay_verifier.json));
   - negatív kontroll: hibás pinnel exit 2 (INVALID_INPUT).
4. **A fő tároló érintetlen.** A pillanatkép a minősítés előtt és után azonos:
   - HEAD és a ref-ek;
   - a `.git/index` bájtjai és az index listája;
   - a porcelain;
   - mind az 5961 követett fájl blobja;
   - a 70 kizárás hash-e;
   - a learning-DB stat;
   - a `.venv-dev` fájlszáma és legújabb mtime-ja.

   Minden git-olvasás `--no-optional-locks`-szal futott. A Python-gyerekek `-E -B`-vel futottak, `PYTHONDONTWRITEBYTECODE=1` mellett.

## 6. Kizárások és történeti bizonyíték

- A 70 kizárás érintetlen és a lemezen van:
  - 32 GUI-export;
  - 25 felhasználói fájl;
  - 7 H01–H04 kimenet;
  - 5 gyökér-utasítás;
  - 1 szerkesztőbeállítás.
- A 21 D2-fájl továbbra is hiányzik (ACKNOWLEDGED_ABSENT). A szándékukat nem következtettük ki.
- A `headless_results/checkpoint_04_final/` és a lezárt riport változatlan, bájtra a pinnelt digestekkel.
- Új bizonyíték csak a `headless_results/checkpoint_04_final_step4/` alá került.

## 7. Dokumentációs commit (ez a commit)

- **Tartalom:** csak ez a riport és a `headless_results/checkpoint_04_final_step4/` minden fájlja; mind új út (`A`).
  - Ellenőrzőösszegek: [`checksums.sha256`](../../headless_results/checkpoint_04_final_step4/checksums.sha256) (a manifest, a seal és önmaga kivételével).
- **Kapu:** ugyanaz a V2 verifier, külön manifesttel.
  - Manifest: [`docs_stage/docs_manifest_v2.json`](../../headless_results/checkpoint_04_final_step4/docs_stage/docs_manifest_v2.json) és `docs_seal_v2.json`. Csak `add` bejegyzések, HEAD `4d0f1f4c`.
  - A pin-t ez a lépés bocsátotta ki, a „külön, csak dokumentációs commit” engedélye alapján. Nem felhasználói pin. A szerepe az, hogy gépileg kizárja, hogy más út kerüljön a commitba.
  - A pin a tárolón kívül van: `/Users/macbookpro/FiveAxis-Slicer_backups/CHECKPOINT-04_step4_docs_seal_pin.json`.
- **Ami nem lehet ebben a commitban:** a commit saját hash-e, a dokumentációs verifier kimenete és az utóellenőrzés. Egy commit nem tartalmazhatja ezeket önmagáról. A tárolón kívülre kerülnek (`CHECKPOINT-04_step4/post_docs_commit.json`), és a záró válaszban szerepelnek.
- **A tag nem mozdul:** `math-01-20` = `06afc3ab` → `4d0f1f4c`.

## 8. Változatlan történeti állapotok (nem számítanak sikernek)

- **engine_sha256:** a két történeti FAIL marad. HEAD `36a68016…` (A4/F2-B kötés), jelenlegi `b1d8b390…`.
- **M18–M20 BOUND_EVIDENCE:** az elavult sorok maradnak (7/12, 9/17, 6/17).
- **EVOLVE / PATH-BRIDGE / PATH-POST / CHECK-CORE:** a kapuk BLOCKED vagy elavult állapotban maradnak (N1).
- **Eszköz-kaszkád:** a régi verifier-hash-t 21, a régi regiszter-hash-t 22 történeti fájl pinneli. Ezek listázva vannak, nincsenek átírva (`checkpoint_04_final/step3/tooling_cascade.json`).
- **M20:** `SIMULTANEOUS_DEPOSITION` és `TIME_LAW` UNRESOLVED.
- **Gyártás:** NOT_READY. Nincs G-code- vagy exportút; fizikailag nem minősített.

## 9. Külső fájlok és javaslatok

Külső fájlok (a tárolón kívül, ugyanazon a lemezen):

- `CHECKPOINT-04_step4/work/math-01-20.bundle`, valamint a két klón és a futtatói kimenetek;
- a lépés bizonyítékának forrásmásolata (`CHECKPOINT-04_step4/evidence/`);
- `checkpoint_04_pre_20261203T171136Z/` (D5 mentés);
- a két pin-fájl.

Javaslatok:

- **Gépen kívüli másolat:** a D5 mentésről és a `math-01-20.bundle`-ről. Mindkettő ugyanazon a lemezen van, mint a tároló.
- **Klónok:** a `work/restore` és a `work/replay` eldobható; törlésük a te döntésed.
- **SUPPORTFREE-01:** nem indult. Külön feladat és engedély kell hozzá.

## Reprodukálás

A szondák a futáskori állapothoz kötöttek:

- P0: HEAD `a964bdf`, üres index;
- P1 és P2: HEAD = `evolve-03` = `4d0f1f4c`.

A dokumentációs commit után az `evolve-03` továbblép, ezért változtatás nélkül nem futtathatók újra PASS-ra. A tag független ellenőrzése bármikor elvégezhető egy új, eldobható klónban:

```sh
git clone -q --no-hardlinks <REPO> <NEW_DIR> && cd <NEW_DIR>
git checkout -q --detach math-01-20
git rev-parse HEAD HEAD^{tree}        # 4d0f1f4c3aac…, b675ce5f9c70…
git fsck --full --strict
git update-ref --no-deref HEAD a964bdf53374491d0c3baadadefc3285d404700e   # csak az eldobható klónban
<REPO>/.venv-dev/bin/python -E -B scripts/verify_checkpoint_stage.py \
  --manifest headless_results/checkpoint_04_final/stage/stage_manifest_v2.json \
  --seal headless_results/checkpoint_04_final/stage/stage_seal_v2.json \
  --seal-sha256 52552451b0dc8326ab49d1f0e7b774538f9368c4091a77f2fb047c1608e9d48e   # PASS
```
