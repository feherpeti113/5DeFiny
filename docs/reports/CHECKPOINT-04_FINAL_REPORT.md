# CHECKPOINT-04 – záróriport (MATH-01–20)

**Állapot:** az 1–3. lépés **PASS**. A **CHECKPOINT-04 NOT_READY**, mert a 4. lépés (stage, commit, tag, visszaállítási minősítés) nincs engedélyezve.
**Dátum:** 2026-12-03 · **Ág:** `evolve-03` · **HEAD:** `a964bdf` (tag `math-01-16`)
**Feladat:** [CHECKPOINT-04.md](../../CHECKPOINT-04.md)
**Bizonyítékok:** [`headless_results/checkpoint_04_final/`](../../headless_results/checkpoint_04_final/)
**Jóváhagyások:** [`approvals.json`](../../headless_results/checkpoint_04_final/approvals.json)

Nem történt:
- stage vagy commit a valódi indexbe;
- tag, push vagy merge;
- törlés;
- matematikai, gép-, GUI- vagy SUPPORTFREE-kód módosítása;
- G-code vagy gépmozgás.

A kizárt fájlok mind a lemezen maradtak.

## Eredmény

| Lépés | Állapot | Lényeg |
|---|---|---|
| 1. Alapállapot, mentés, döntések | **PASS** | G0 PASS. Külső mentés teljes visszaállítással ellenőrizve. A1–S a döntéstáblán. ([1. lépés riportja](../../headless_results/checkpoint_04_final/step1/report_step1.md)) |
| Jóváhagyás | **MEGVAN** | A1, A2, A3, D2(a), D3, D4, D5, N1, N2, N3, E, E5, T, S, a javaslat szerint. A 4. lépés nincs engedélyezve. |
| 2. Eszközök | **PASS** | Stage-verifier V2 (a V1 változatlan); 22 új harness-teszt; regiszter R0 → R1 (metaadat) → R2 (eszköz); kódmanifest V2. Discover-only mind a 6 csomagra = regiszter; célzott harness 64/64. |
| 3. Stage-manifest és seal | **PASS** | 1833 bejegyzés (1772 add, 54 modify, 5 delete, 2 move) + 69 saját kimenet. 70 kizárás, mind a lemezen. A seal digestje a fájlokon kívül van rögzítve (3.3). |
| 4. Stage, commit, `math-01-20`, visszaállítás | **NEM INDULT** | Külön engedély kell a lezárt hatókörre |
| Gyártási készültség | **NOT_READY** | Nincs G-code- vagy exportút. Az M20 `SIMULTANEOUS_DEPOSITION` és `TIME_LAW` UNRESOLVED. |

## 1. Alapállapot és mentés (1. lépés, röviden)

- **G0** ([`step1/g0_pre.json`](../../headless_results/checkpoint_04_final/step1/g0_pre.json)):
  - kódmanifest `97399d55…` (259), regiszter `a9c1d251…`, motor `b1d8b390…`;
  - az identitás bájtra azonos a REGRESSION-04-ével;
  - a REGRESSION-04 281 és a SOURCE-VALIDATION 215 ellenőrzőösszege egyezik.
- **Mentés (D5):** `/Users/macbookpro/FiveAxis-Slicer_backups/checkpoint_04_pre_20261203T171136Z`.
  - `worktree.tar` `494442b5…`: 8543 fájl, benne a teljes `.git` és minden nem követett forrás és teszt;
  - `repo.bundle` `ef19240d…`;
  - teljes kicsomagolás és újrahash: 8543/8543 egyezik, `git fsck` rc 0, porcelain = élő.
  - Nincs benne: `.venv*`, `learning_db/`, a csatolt munkafa `szeletelo-app-fejlesztes` nem commitolt része.
  - Ugyanazon a lemezen van, ezért gépen kívüli másolat ajánlott.
- **A 2. lépés elején** ([`step2/g0/g0_step2_start.json`](../../headless_results/checkpoint_04_final/step2/g0/g0_step2_start.json)): megmagyarázatlan drift nincs. Az egyetlen új út a saját 1. lépéses riport volt.

## 2. Eszköz- és metaadat-változások (2. lépés, T és A2)

A szerkesztés előtti másolatok a hash-ükkel: [`step2/pre_edit/`](../../headless_results/checkpoint_04_final/step2/pre_edit/) (a `verify_checkpoint_stage.py` `.txt` kiterjesztéssel, hogy semmi ne importálja).

### 2.1 Megváltozott fájlok (pontosan ennyi)

| Fájl | Előtte | Utána | Miért |
|---|---|---|---|
| `scripts/verify_checkpoint_stage.py` | `be58d983…` | `2a5a5034…` | T: V2-séma |
| `tests/harness/test_checkpoint_stage_verifier_v2.py` | – | `66b8978c…` | T: 22 új teszt |
| `scripts/test_id_registry.json` | `a9c1d251…` | `b2f904b9…` | A2 metaadat (R1), majd T #15 (R2) |

### 2.2 Stage-verifier V2

A V2 új séma, `FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V2` / `…_SEAL_V2`, és zártan hibázik.
- **Bejegyzések:** minden művelet pontosan a saját kulcsait kapja:
  - `add`;
  - `modify`, kötelező `baseline_blob` és `baseline_mode` mezővel;
  - `delete`, ahol `baseline_blob`, `baseline_mode` és `baseline_sha256` írja le a HEAD-bejegyzést;
  - `move`, `from_path` mezővel; csak bájt- és módazonos lehet, egyébként delete + add kell.
- **Pontos indexlefedés:** a változások halmaza pontosan egyezik az add/modify/move-cél, a delete/move-forrás, a manifest és a seal halmazával. A törölt út a munkafából is hiányzik, és nincs extra.
- **A V1 változatlan:**
  - a V1-manifest a régi kódúton fut, a V2-ágak `v2` feltétel mögött vannak;
  - a V1 és V2 fájl nem keverhető;
  - a V1 tesztfájl változatlanul 42/42 az új verifierrel.

**Tesztek** (`StageVerifierV2Tests`, 22 db):
- érvényes négyműveletes változáshalmaz, `git mv`-vel is;
- nem jóváhagyott törlés és átnevezés;
- nem stage-elt törlés;
- a munkafában maradt törölt vagy move-forrás út;
- rossz baseline (blob, sha256, mód);
- HEAD-ben nem létező delete/move-forrás;
- másik move-cél, módosított move-tartalom;
- rossz hash az add, modify és own_output bejegyzésben;
- extra és hiányzó út;
- stage utáni munkafa-változás;
- seal-eltérés: manifest a lezárás után, seal kontra pin, újrapecsételt bővített hatókör;
- vegyes sémaverzió;
- a V1 továbbra is elutasítja a `delete`-et;
- 13 sémasértés.

**Negatív kontrollok** ([`step2/negctl/`](../../headless_results/checkpoint_04_final/step2/negctl/)):
- a V2-tesztek a szerkesztés előtti verifier ellen 21/22 bukást adnak; csak a V1-viselkedést rögzítő teszt megy át, ahogy kell;
- egy mutáns, amelyből hiányzik a munkafa-hiány ellenőrzése, pontosan a 2 megfelelő tesztet buktatja.

**Fejlesztési lelet:** egy már stage-elt törlésre a `git add <út>` hibát ad („did not match any files”). Ezért a stage-elés két lépés: `git add` a meglévő utakra, `git rm --cached --ignore-unmatch` a hiányzókra (3.3).

### 2.3 Regiszter: a metaadat és az eszköz külön rögzítve

Forrás: [`step2/registry/registry_update.json`](../../headless_results/checkpoint_04_final/step2/registry/registry_update.json).

| Állapot | SHA-256 | Mi változott |
|---|---|---|
| R0 | `a9c1d251…` | A REGRESSION-04 regisztere |
| R1 (A2, csak metaadat) | `a927d1a15dab6b307aa9ae2dc6d49bacda455cdc5ae3ba9ebf07170107fc1576` | A #1–14 `reviewed` mezője `APPROVED: user decision A2, CHECKPOINT-04, 2026-12-03 (…approvals.json); was: <régi szöveg>`. A #11-nél `(diff reviewed)`. Igazolt: semmi más nem tér el. Mentve: `registry_r1_metadata_only.json`. |
| R2 (T, eszköz) | `b2f904b9de46eb12d9bab6f493d9f0c8bc5d9064b42bd8abfebf05c2ed669e9a` | `suite:harness` +22 ID (102 → 124), és új #15 change (`kind: add`, `reviewed: AUTHORIZED: user decision T …`). Igazolt: semmi más nem tér el R1-től. |

- R0 és R2 között bájtra azonos: a többi suite, a `children` (32 hatókör, 460 ID), a `baseline`, a `pending_decisions` és a `resolved_decisions`.
- Az R1 és az R2 is átmegy a `child_protocol.load_registry` frozen-baseline visszajátszásán.
- A `resolved_decisions[0].decided_by` továbbra is a hiányzó `TEST-MIGRATE-01-FIX-01.md`-re hivatkozik. Ez történeti szöveg (D2), nem módosítottam.

### 2.4 Kódmanifest: régi és új (N3)

Forrás: [`step2/code_manifest.json`](../../headless_results/checkpoint_04_final/step2/code_manifest.json), `probes/code_manifest.py`.

| Manifest | Fájl | SHA-256 |
|---|---:|---|
| V1 @ REGRESSION-04 (alap) | 259 | `97399d5542165b902f9467c6bef14587a0ceadb786b573a720983ade483c6009` |
| V2 @ 1. lépés (eszközök előtt) = V1 − `SUPPORTFREE-00.md` | 258 | `d9c70900c33e47a23d6959d903f7efe550a19ab5c446250b824444a89ac85cec` |
| **V2 @ most (a checkpoint kötése)** | 259 | **`969e70936bbbe184855198868f759892108395eb6875423b4acdef4efc74f7d9`** |
| V1-módszer @ most (csak történeti összevetéshez) | 260 | `ac22b4e3…` |

- **V2 most a REGRESSION-04-hez képest:** 256 közös fájl bájtra azonos. 2 változott (verifier, regiszter), 1 új (V2-teszt). Pontosan a jóváhagyott eszközfájlok.
- A V1 manifestfájlok (`regression_04/manifest_*.json`, SV, preflight) változatlanok.

## 3. Stage-manifest (3. lépés, S)

### 3.1 Ellenőrzés a lezárás előtt

Forrás: [`step3/final_state.json`](../../headless_results/checkpoint_04_final/step3/final_state.json).
- HEAD `a964bdf`, ág `evolve-03`, üres index, `math-01-20` nincs, profilváltozó nincs beállítva.
- Az 1. lépéshez képest csak a 3 eszközfájl tér el.
- Az identitás bájtra egyezik (motor `b1d8b390…`).
- A tanuló-DB stat-ja azonos; a REGRESSION-04 ellenőrzőösszegei rendben.
- **Történeti kötések, amelyeket a jóváhagyott eszközváltozás fordított meg (nem írtam át őket):**
  - a SOURCE-VALIDATION `checksums.sha256` regiszter-sora;
  - a [`tooling_cascade.json`](../../headless_results/checkpoint_04_final/step3/tooling_cascade.json) szerint 21 történeti fájl rögzíti a régi verifier-hash-t, 22 a régi regiszter-hash-t (SV, REGRESSION-04, HARDEN-01, TEST-MIGRATE, preflight, SUPPORTFREE-00 és 2 riport);
  - élő újraellenőrző fogyasztójuk nincs: a `scripts/` és a `tests/` ezeket nem olvassa. Az N1-gyel azonos kezelést kapnak.
- Az első futás (V1) ezt még bukásnak számolta; megőrizve: `final_state_v1.json`.
- D2(a) rögzítve: [`step3/d2_acknowledged_absent.json`](../../headless_results/checkpoint_04_final/step3/d2_acknowledged_absent.json). Mind a 21 fájl név és rögzített hash szerint szerepel, mindegyik hiányzik, semmit nem állítottam vissza.

### 3.2 Tartalom

Generáló: `probes/stage_manifest.py` (előbb `plan`, utána `write`). Ugyanaz a besorolás, mint az 1. lépésben, bővítve a saját kimenetekkel.

| Kategória | Művelet | Út | Döntés |
|---|---|---:|---|
| Aktív forrás `versions/v2.0.12` | add/modify | 15 | S |
| Belépési pont (`fiveaxis_headless.py`, `sphere_fast_calibration.py`) | modify | 2 | A1 |
| Teszt | add/modify | 34 | S |
| Tesztinfrastruktúra (ebből 3 eszközfájl) | add/modify | 8 | S, T, A2 |
| Szkript | modify/add | 9 | S, N2 |
| Riport és dokumentum | add/modify | 30 | S |
| Feladatbizonyíték | add | 1631 | S |
| SUPPORTFREE-00 audit | add | 80 | D4 |
| EXFIX-01 STL-köteg | add | 17 | E5 |
| Áthelyezés (`ARCHITECTURAL_INVARIANTS.md` → `docs/`, `PATH-BRIDGE-01B_TELJES…` → `docs/instructions/`) | move | 2 | A3 |
| Törlés (`CHECK-ARCH-01_Codex.md`, `TASK-CHECKPOINT-01/02_Codex.md`, `TASK-MATH-07/08_Codex.md`) | delete | 5 | A3 |
| **Bejegyzések összesen** | | **1833** (1772 add, 54 modify, 5 delete, 2 move; 69,9 MB) | |
| Saját kimenetek: ez a riport és a `checkpoint_04_final/` (a manifest és a seal kivételével) | add | 69 | S |
| Kizárva, lemezen marad: 5 gyökérbeli utasításfájl, 25 felhasználói fájl, `.vscode/settings.json`, 32 GUI-export, 7 H01–H04 | – | 70 | E, D3 |

**Zárt hibakezelési feltételek** a generálóban; ezek bármelyike leállítja:
- besorolatlan út;
- nem jóváhagyott törlés;
- ignored jelölt;
- symlink vagy nem `100644`/`100755` mód;
- nem bájtazonos move;
- elmozdult HEAD;
- nem üres index.

A kizárások listája: [`stage/exclusions.json`](../../headless_results/checkpoint_04_final/stage/exclusions.json).

### 3.3 Fájlok és a jóváhagyási lánc

| Fájl | Szerep |
|---|---|
| `headless_results/checkpoint_04_final/stage/stage_manifest_v2.json` | V2-manifest. Minden bejegyzés és saját kimenet sha256-tal és móddal; a deletenél és a move-nál a HEAD-blob, a mód és a sha256 is. |
| `headless_results/checkpoint_04_final/stage/stage_seal_v2.json` | V2-seal: a manifest digestje, a HEAD és az út |
| `stage/stage_add.nul`, `stage/stage_rm.nul`, `stage/stage_paths.txt` | Stage-listák (saját kimenet) |
| `/Users/macbookpro/FiveAxis-Slicer_backups/CHECKPOINT-04_seal_pin.json` | **A seal SHA-256 pinje a repón kívül.** Egy fájl nem tartalmazhatja a saját digestjét. Ez a riport saját kimenetként benne van a manifestben, ezért sem a manifest, sem a seal digestjét nem tartalmazhatja. A digesteket a pinfájl és a jóváhagyáskérés adja. |

**A 4. lépés parancsai** (csak a külön engedélyed után; a verifiert nem lehet megkerülni):

```
git --literal-pathspecs add --pathspec-from-file=headless_results/checkpoint_04_final/stage/stage_add.nul --pathspec-file-nul
git --literal-pathspecs rm -q --cached --ignore-unmatch --pathspec-from-file=headless_results/checkpoint_04_final/stage/stage_rm.nul --pathspec-file-nul
.venv-dev/bin/python -E -B scripts/verify_checkpoint_stage.py \
  --manifest headless_results/checkpoint_04_final/stage/stage_manifest_v2.json \
  --seal headless_results/checkpoint_04_final/stage/stage_seal_v2.json --seal-sha256 <PIN>
```

A lezárás után az eljárás egy eldobható klónban próbát futtat: a fenti parancsok és a verifier, valamint egy negatív kontroll (egy kizárt fájl az indexben). A valódi indexhez nem nyúl. Az eredmény a lezárt halmazon kívülre kerül (a pin mellé), és a 4. lépés kiegészítésében jelenik meg.

## 4. Tesztek (célzott, a jóváhagyott hatókör szerint)

| Futás | Parancs | Eredmény |
|---|---|---|
| Discover-only, 6 csomag ([`step2/runs/discover/`](../../headless_results/checkpoint_04_final/step2/runs/discover/)) | `run_tests.py --suite {pipeline,machine,learning,render,gui,harness} --discover-only` | Mind DISCOVERED, a discovery = R2-regiszter: 154 / 325 / 133 / 6 / 86 / 124. Exit 0. |
| Célzott harness ([`step2/runs/harness_select/`](../../headless_results/checkpoint_04_final/step2/runs/harness_select/)) | `run_tests.py --suite harness --select tests/harness/test_checkpoint_stage_verifier.py --select tests/harness/test_checkpoint_stage_verifier_v2.py` | **SUBSET_COMPLETED 64/64**: V1 42, V2 22. 0 kihagyás, exit 0. Futtató `86885112…` (változatlan), regiszter `b2f904b9…`. |

**A REGRESSION-04 (1148) és a GUI (86) újrahasznosítása** ([`step2/code_manifest.json`](../../headless_results/checkpoint_04_final/step2/code_manifest.json) `input_equivalence`):

| Rész | Bemenet-egyenértékűség | Állapot |
|---|---|---|
| pipeline 154 (582 egyedi, 460 gyerekkel), machine 325, learning 133, render 6 | A 3 eszközfájlon kívül minden kódfájl bájtra azonos. A verifiert csak harness-teszt nevezi meg. A futtató és a `child_protocol` változatlan. A regiszter ezen hatókörei és a `children` bájtra azonosak. A discovery = regiszter. | **Újrahasznosítva** (REGRESSION-04, PASS) |
| GUI 86 | Ugyanaz; a `core/ui` és a `fiveaxis_headless.py` azonos | **Újrahasznosítva** (SOURCE-VALIDATION, 86/86) |
| harness: `test_child_protocol` 42, `test_run_tests_runner` 18 | A bemenetük azonos, a saját fixture-regiszterüket írják, nem a valódit | **Újrahasznosítva** (REGRESSION-04) |
| harness: `test_checkpoint_stage_verifier` 42 + V2 22 | A verifier változott | **Friss futás, 64/64** |

Lefedettség együtt: 1170 nem GUI egyedi teszt + 86 GUI.

Teljes regresszió nem kellett:
- aktív viselkedés nem változott;
- a nem eszköz jellegű tesztlefedettség nem változott.

## 5. Történeti állapotok (változatlanul, nem átmenőként)

- `engine_sha256` két FAIL-je (A4/F2-B): a HEAD és az öt tárolt bizonyíték `36a68016…`, a mostani `b1d8b390…`.
- Az M18–M20 `BOUND_EVIDENCE` elavult sorai: 7/12, 9/17, 6/17.
- N1: 90 megfordult rögzítés, és most +21/+22 eszköz-rögzítés (3.1). Az EVOLVE-02A/02B/03, PATH-BRIDGE-01B/01C, PATH-POST-01 és CHECK-CORE-01 kapuk BLOCKED/elavult állapotban maradnak.
- M20 `SIMULTANEOUS_DEPOSITION`, `TIME_LAW`: UNRESOLVED.
- A korábbi bizonyítékot nem írtam át. Az 1. lépés riportja és ellenőrzőösszegei megmaradtak: `step1/report_step1.md`, `step1/checksums_step1.sha256`.

## 6. Maradék blokkolók és nyitott pontok

1. **A 4. lépés engedélye** a lezárt hatókörre: a manifest, a seal és a pin, ahogy a jóváhagyáskérésben szerepelnek.
2. **A 4. lépés eredményei** (commit-hash, tag, visszaállítási ítélet) nem kerülhetnek ebbe a lezárt commitba. Egy commit nem tartalmazhatja a saját hash-ét, és a riport már lezárt. Javaslat: utólagos kiegészítés a `docs/reports/CHECKPOINT-04_FINAL_REPORT_STEP4.md` és a `headless_results/checkpoint_04_final_step4/` alatt; a kezeléséről a 4. lépésnél döntesz.
3. A mentésről gépen kívüli másolat (D5).
4. A csatolt munkafa `../FiveAxis-Slicer.worktrees/szeletelo-app-fejlesztes` (`agents/szeletelo-app-fejlesztes` @ `fa517ef`) a hatókörön kívül van.
5. A gyártási készültség NOT_READY.
6. A SUPPORTFREE-01 nem indult el.

## 7. Bizonyítékok (`headless_results/checkpoint_04_final/`)

| Hely | Tartalom |
|---|---|
| `approvals.json` | a jóváhagyások szó szerint |
| `step1/` | G0, mentésellenőrzés, leltár, döntéstábla, az 1. lépés riportja és ellenőrzőösszegei, próbák (`probes/`, `superseded/`) |
| `step2/pre_edit/` | szerkesztés előtti másolatok |
| `step2/g0/` | a 2. lépés eleji driftellenőrzés |
| `step2/registry/` | R0 → R1 → R2 |
| `step2/negctl/` | negatív kontrollok |
| `step2/runs/` | discover-only és célzott harness (futtatói kimenet) |
| `step2/code_manifest*.json` | V1/V2 leképezés, egyenértékűség, végső V2 |
| `step3/` | lezárás előtti állapot (V1, V2), D2-rekord, eszköz-kaszkád |
| `stage/` | manifest, seal, stage-listák, kizárások |
| `probes/` | `registry_update.py`, `code_manifest.py`, `cascade.py`, `final_state.py`, `stage_manifest.py` |
| `checksums.sha256` | minden saját kimenet, a manifest és a seal kivételével |
