# TEST-MIGRATE-01-FIX-01 – a VIS-03 azonosító-szerződés feloldása

**Bázis:** v2.0.12 · `evolve-03` · HEAD `a964bdf53374491d0c3baadadefc3285d404700e` · 2026-12-01
**Döntés:** „A” lehetőség (TEST-MIGRATE-01-FIX-01.md). Az aktív másolat a MATH-03 tartalmi, címkefüggetlen `sequence_id` szerződését állítja.
**Bizonyítékok:** [`headless_results/test_migrate_01_fix_01/`](../../headless_results/test_migrate_01_fix_01/), a [`manifest.txt`](../../headless_results/test_migrate_01_fix_01/manifest.txt) szerint. Összesítés: [`summary.json`](../../headless_results/test_migrate_01_fix_01/summary.json).

## Végeredmény

- **TEST-MIGRATE-01-FIX-01: PASS**
- **TEST-MIGRATE-01: PASS** (eddig BLOCKED)

Mind az öt kapu teljesül. A kapukat kumulatívan értékeltem: a TEST-MIGRATE-01 változatlan, újrahashelt bizonyítékai mellé ebben a feladatban friss futások és ellenőrzések kerültek.

| Kapu | Eredmény | Korábbi bizonyíték (TEST-MIGRATE-01, nem futott újra) | Friss bizonyíték (ez a feladat) |
|---|---|---|---|
| G0 – baseline és leltár | **PASS** | Baseline és 92 fájlos leltár. A manifest most 190/190 egyezik. | HEAD és index változatlan. A TEST-MIGRATE-01 óta csak a feladatfájl új. A 11 + 1 eltérő fájl változatlan. A HARDEN-01 manifest 273/273. |
| G1 – minden aktív teszt a kanonikus forráson, nincs nyitott eset | **PASS** | 6 ACTIVE_MIGRATE fájl migrálva, 1 metódus BLOCKED | A szerződés megerősítve (2. szakasz). A teszt visszakerült az aktív másolatba. Nyitott aktív migrációs eset: 0. Regiszter: 18 / 418. |
| G2 – nincs nem szándékolt történeti import | **PASS** | `inventory_post` (csomagban és önmagában mért származás); 58 gyerekrekord a v2.0.12-n | Discover-only mind a 6 csomagra = regiszter. A 2 friss gyerekrekordban csak v2.0.12-es és `tests/` modul van. A szerkesztett fájl importjai változatlanok, így a korábbi származásmérése érvényes marad. |
| G3 – szerződés megőrizve, célzott ellenőrzés zöld | **PASS** | 58 gyerek + 102 harness teszt; HARDEN-01: 359 matematikai gyerekteszt | 47 gyerekteszt (18 VIS-03 + 29 modellazonosság), 102 harness teszt, 3/3 negatív kontroll, pontos állításdiff, 0 kihagyás |
| G4 – termékkód és történeti fájlok megőrizve | **PASS** | 9 teszt- vagy infrastruktúra-útvonal | Pontosan 2 útvonal változott, mindkettő a 9 közül. A történeti eredetik, a 11 + 1 fájl és az adatbázis stat-adatai változatlanok. Nem volt stage. |

## 1. Kiinduló állapot ([`g0_pin.json`](../../headless_results/test_migrate_01_fix_01/g0_pin.json))

- **HEAD és index:** HEAD `a964bdf…`, ág `evolve-03`; az index üres, nincs ütköző fájl.
- **Eltérés a TEST-MIGRATE-01 záró állapotától:**
  - változott vagy törölt útvonal nincs, új csak a `TEST-MIGRATE-01-FIX-01.md`;
  - a tesztfájlok és a rögzített fájlok azonosak;
  - a tanulási adatbázis stat-adatai azonosak.
- **Régi bizonyítékok:** a TEST-MIGRATE-01 manifestje 190/190, a HARDEN-01-é 273/273 egyezik.
- **A 11 + 1 eltérő fájl** (a 22:44-es változások és az EXFIX-01 riport) a TEST-MIGRATE-01 G0 óta változatlan.
- **Szerkesztés előtti másolatok:** [`pre_edit/`](../../headless_results/test_migrate_01_fix_01/pre_edit/), a 2 szerkesztendő fájlról.

## 2. A MATH-03 szerződés ellenőrzése ([`contract_check.json`](../../headless_results/test_migrate_01_fix_01/contract_check.json))

Szerkesztés előtt három független oldalról ellenőriztem a szerződést. Mindhárom egyezik; az eredmény **CONFIRMED**.

**Aktív forrás (AST, a munkafa és a HEAD összevetve):**
- A `sequence_id_for(mesh_sha256, params, max_tilt_deg)` a háló reprezentációs hashéből, a szeletelési beállításokból és a max. dőlésből képez kontextushasht.
- A `LayerSequenceBuilder.__init__` pontosan így hívja: `sequence_id_for(mesh_sha256, params, max_tilt_deg)`. A `model_id` címke nem jut el az azonosítóig.
- A három érintett függvény a HEAD-ben és a munkafában bájtra azonos, tehát a 22:44-es változás nem érinti. A szerződés a `be68b55` (MATH-01–06) óta commitolva van.

**A MATH-03 tesztjei** (`test_model_identity.SequenceIdentityTests`, a HEAD-ben és a munkafában azonos):
- `second_seq` = `isolated` (`'fresh-label'`) = `repeated` (`'renamed-label'`);
- `first_seq` ≠ `second_seq` (eltérő tartalom);
- `sequence` = `repeated` (`'first label'` és `'second label'`).

**Dinamikus futás** friss `-E -B` gyerekben, az aktív forráson, az eredeti teszt fixtúráival. A betöltött modulok mind `versions/v2.0.12/source/core/…` alattiak.

| Sorozat | Bemenet | `sequence_id` |
|---|---|---|
| `a` | `cube()`, `'m1'`, S0, lépés 2,0 | `seq-d3b2fae0…94fb` |
| `b` | mint `a` | `seq-d3b2fae0…94fb` |
| `c` | `'m1'`, **lépés 4,0** | `seq-b44d0499…9dd2` |
| `d` | **`'m2'`**, lépés 2,0 | `seq-d3b2fae0…94fb` |

- **Mérés:** `a == b`, `a == d` (csak a címke tér el), `a != c` és `c != d`.
- **A képlet visszaszámolva:** a `sequence_id_for` mind a négy azonosítót pontosan visszaadja.
- **Egyezés a korábbival:** az azonosítók megegyeznek a TEST-MIGRATE-01 [`blocked_evidence.json`](../../headless_results/test_migrate_01/blocked_evidence.json) értékeivel.

A `c` nem a háló tartalmában tér el, hanem a szeletelési beállításban (lépésköz). A beállítás része az azonosító tartalmi kontextusának, ezért az `a != c` ellenőrzés az eredeti fixtúrákkal igazolt.

## 3. A pontos állításdiff ([`diffs/assertion.diff`](../../headless_results/test_migrate_01_fix_01/diffs/assertion.diff))

Az eredeti metódus (v2.0.11, változatlan) és a visszaállított aktív metódus különbsége:

```diff
--- a/tests/test_reference_layer_sequence.py::PlacementTest.test_identifiers_are_deterministic
+++ b/tests/test_reference_layer_sequence_active.py::PlacementTest.test_identifiers_are_deterministic
@@ -1,11 +1,12 @@
     def test_identifiers_are_deterministic(self):
         a = rls.generate_sequence(cube(), 'm1', S(rls.S0_PLANAR_XY))
         b = rls.generate_sequence(cube(), 'm1', S(rls.S0_PLANAR_XY))
         c = rls.generate_sequence(cube(), 'm1', S(rls.S0_PLANAR_XY, step_mm=4.0))
         d = rls.generate_sequence(cube(), 'm2', S(rls.S0_PLANAR_XY))
         self.assertEqual([l.layer_id for l in a.layers], [l.layer_id for l in b.layers])
         self.assertEqual(a.layers[3].layer_id, f'{a.sequence_id}-L0003')
-        self.assertEqual(len({a.sequence_id, c.sequence_id, d.sequence_id}), 3)
+        self.assertEqual(a.sequence_id, d.sequence_id)      # MATH-03: label-independent
+        self.assertNotEqual(a.sequence_id, c.sequence_id)   # different slice settings
         self.assertEqual(a.sequence_id, b.sequence_id)
         self.assertEqual(a.layers[1].previous_layer_id, a.layers[0].layer_id)
         self.assertIsNone(a.layers[0].previous_layer_id)
```

- **Csak az elavult állítás cserélődött.** A fixtúrák és a másik öt állítás szó szerint azonos: a `layer_id` determinizmusa és formátuma, `a == b`, a `previous_layer_id` lánc és az első elem `None` értéke.
- **Nem gyengült a teszt:** a régi `len({a, c, d}) == 3` három páronkénti eltérést várt. Ebből az `a ≠ d` helyett most `a == d` szerepel, ez maga az engedélyezett szerződésváltás. A `c ≠ d` az `a == d` és az `a ≠ c` következménye. Kihagyás vagy várt bukás nem került be.
- **Hely:** a metódus az eredeti sorrend szerinti helyére került a `PlacementTest`-ben, a `test_s2_…` után.
- **Docstring:** a modul docstringje a „BLOCKED, nem átvett” helyett most az átvételt és az egyetlen módosított állítást írja le.
- **A fájl többi része** ([`diffs/test_reference_layer_sequence_active.diff`](../../headless_results/test_migrate_01_fix_01/diffs/test_reference_layer_sequence_active.diff)):
  - a szerkesztés előtti minden osztály, segédfüggvény és metódus bájtra azonos;
  - az importok változatlanok;
  - az eredetitől csak a VIS-01 hash-őr hiányzik, ez továbbra is történeti.

## 4. Negatív kontrollok ([`negative_controls.json`](../../headless_results/test_migrate_01_fix_01/negative_controls.json))

Ezek jelölt futások, nem csomagtesztek. A visszaállított tesztet három eldobható, `-E -B` gyerekfolyamatban futtattam az aktív forráson. A mutációk csak a memóriában történtek, fájl nem változott.

| Kontroll | Mutáció | Várt | Eredmény |
|---|---|---|---|
| M0 | nincs | sikeres | sikeres |
| M1 | a címke bekerül a `sequence_id_for`-ba (a MATH-03 előtti viselkedés) | bukás az `a == d` soron | bukás pontosan ezen a soron |
| M2 | a `sequence_id_for` figyelmen kívül hagyja a beállításokat | bukás az `a != c` soron | bukás pontosan ezen a soron |

Mindkét új állítás tehát ténylegesen őrzi a szerződést.

**Az M1 első kísérlete** ([`negative_controls_attempt1.json`](../../headless_results/test_migrate_01_fix_01/negative_controls_attempt1.json)) a kontroll tervezési hibája volt, nem a tesztté:
- az azonosítót csak az `__init__` után írta át;
- a modul saját ellenőrzése (`require_matching_mesh`) ezt még az állítás előtt `MODEL_CONTEXT_MISMATCH` hibával elutasította;
- a javított M1 a címkét magába a `sequence_id_for`-ba vezeti.

## 5. Regiszter-delta ([`registry_delta.json`](../../headless_results/test_migrate_01_fix_01/registry_delta.json), [`diffs/test_id_registry.diff`](../../headless_results/test_migrate_01_fix_01/diffs/test_id_registry.diff))

| | Előtte | Utána |
|---|---:|---:|
| `child:tests/test_reference_layer_sequence_active.py` | 17 ID | **18 ID** |
| Regisztrált gyerektesztek összesen (31 hatókör) | 417 | **418** |
| Változásbejegyzések | 10 | 11 |
| `pending_decisions` | 1 (BLOCKED) | 0 |
| `resolved_decisions` | – | 1 (RESOLVED, „a” lehetőség) |
| Fájl SHA-256 | `2a5f4a23…` | `85ce8405…` |

**Az új bejegyzés** a változásnapló végére került (append-only), `add` típusú:
- új ID: `test_reference_layer_sequence_active.PlacementTest.test_identifiers_are_deterministic`;
- `maps_from`: az eredeti ID → az aktív ID;
- `assertion_change`: a törölt és a hozzáadott sor, valamint 5 szó szerint azonos állítás;
- `resolves`: a függő döntés;
- `reviewed`: „AUTHORIZED: user decision option (a) … covers this change only; diff review by the user before any checkpoint”.

**Változatlan maradt:**
- a csomagok ID-listái (pipeline 156 felső szintű ID);
- a többi 30 gyerekhatókör és a baseline;
- az előző 10 változásbejegyzés.

A `load_registry` visszajátszása és a `child_spec` hibátlan. A JSON-elrendezés azonos maradt, így a szöveges diff pontosan a delta.

## 6. Friss futások

| Parancs (`.venv-dev/bin/python -B scripts/run_tests.py …`) | Kilépés | Eredmény | Idő (fal) |
|---|---:|---|---:|
| `--select tests/test_reference_layer_sequence_active.py --select tests/test_model_identity.py` | 0 | SUBSET_COMPLETED: 2 wrapper + 47 gyerek (18 + 29), 0 kihagyás | 17,6 s |
| `--discover-only` (mind a 6 csomag) | 0 | pipeline 156, machine 325, learning 133, render 6, gui 86, harness 102; mind = regiszter; nem futott teszt | 16,5 s |
| `--suite harness` | 0 | COMPLETED: 102/102, 0 kihagyás | 1:36,5 |

Mindhárom futás a szerkesztett regiszterrel (`85ce8405…`) és a változatlan futtatóval (`86885112…`) ment.

**A gyerekrekordok** ([`runner/select/`](../../headless_results/test_migrate_01_fix_01/runner/select/)):

| Fájl | ID-k = regiszter | Kimenetel | First-party modul | `core` |
|---|---|---|---|---|
| `test_reference_layer_sequence_active` | 18 = 18, és = az ID-térkép (17 + 1) | mind success; a visszaállított teszt lefutott | 7; csak `versions/v2.0.12/source/…` és `tests/` | v2.0.12 |
| `test_model_identity` | 29 = 29 | mind success | 54; csak v2.0.12 és `tests/` | v2.0.12 |

**Továbbá:**
- **Szintaxis:** 56 fájl, 0 hiba (`tests/`, `tests/harness/`, a futtató, a staging-ellenőrző és a szondák; memóriában fordítva, bájtkód nélkül). A szerkesztett tesztben nincs 100 karakternél hosszabb sor.
- **Friss és korábbi eredmények:**
  - frissen futott: 47 gyerekteszt és 102 harness teszt;
  - a VIS-03 korábbi 17 gyerektesztje most frissen újrafutott;
  - a TEST-MIGRATE-01 másik 41 gyerektesztje és a HARDEN-01 359 matematikai gyerektesztjéből 330 nem futott újra; ezek kódja hash szerint változatlan.

## 7. Megőrzési ellenőrzések ([`final_check.json`](../../headless_results/test_migrate_01_fix_01/final_check.json): 0 probléma; [`compare_pre_final.json`](../../headless_results/test_migrate_01_fix_01/compare_pre_final.json))

**Változott útvonal pontosan 2:**
- `tests/test_reference_layer_sequence_active.py`;
- `scripts/test_id_registry.json`.

Mindkettő a TEST-MIGRATE-01 9 útvonala közé tartozik; a két feladat együtt is 9 útvonalat érintett.

**Bájtra változatlan:**
- a történeti eredetik, a `tests/test_reference_layer_sequence.py` és a `tests/test_reference_plane_slicing.py`;
- a másik 5 migrált fájl (a TEST-MIGRATE-01 `sha256_after` értékei szerint);
- a 11 + 1 eltérő fájl, köztük az aktív `reference_layer_sequence.py`;
- a rögzített fájlok, köztük a `scripts/run_tests.py`.

**A teljes munkafa-pillanatkép** (`git status`, fájlonkénti SHA-256) és a környezet:
- nincs más változás, törlés vagy új fájl;
- a HEAD azonos, nem volt stage;
- nem keletkezett bájtkód.

**Tanulási adatbázis:** a DB, a WAL és az SHM stat-adatai (méret, mtime, ctime, inode) azonosak. Csak `stat()` futott, a fájlokat nem nyitottam meg.

**Termékkód nem változott.** Nem volt archívummozgatás, törlés, stage, commit vagy tag.

## 8. Függő jóváhagyások (külön; ez a feladat egyiket sem hagyta jóvá)

1. **Ennek a feladatnak a változása:** az „A” döntés engedélyezte. A diffet a checkpoint előtt még át kell nézned.
2. **Regiszter, `reviewed: PENDING`:** 10 korábbi bejegyzés, változatlanul:
   - a HARDEN-01 harness-bővítése (99 ID);
   - a TEST-MIGRATE-01 kilenc bejegyzése: 32 pipeline ID áthelyezése, 6 wrapper, 6 gyerekhatókör és 3 `--select` teszt.
3. **A 22:44–22:49-es változások** (11 + 1 fájl): jóváhagyásuk továbbra is függőben van.
4. **Munkafa:** 48 módosított követett és több száz követetlen fájl. Nincs commitolva, és csak jóváhagyással lesz.

## 9. Megerősítendő gyerekfuttatók (follow-up, nem kezdtem el)

A TEST-MIGRATE-01-ben jelzett három hiány nyitott tételként marad. Helyük a HIST-ISOLATE-01-ben vagy a REGRESSION-04 előtt van. A forráskötésük rendben van; a gyerekfuttató megerősítése külön feladat.

1. **`tests/test_path_bridge_01b.py`:** saját gyerekfuttató, `-E`/`-B` nélkül. Nem ellenőriz pontos ID-ket, nem látja a kihagyásokat, és csak a `core` származását nézi.
2. **`tests/test_headless_profiles.py`:** subprocess-gyerekek `-E` nélkül.
3. **`tests/test_profile_regressions.py`:** subprocess-gyerekek `clean_env()`-vel, de `-E` nélkül.

A megállapodott migrációs sorrend nem változott.

## 10. Nem futott (NOT_RUN)

- teljes regresszió;
- GUI- és render-tesztek;
- a machine és learning csomag végrehajtása (ezeknél csak a felfedezés futott);
- a 4 sorrendfüggő wrapper és a VIS-01 aktív másolat: változatlanok, hash szerint igazolva; a TEST-MIGRATE-01 futása érvényes;
- a HARDEN-01 330 matematikai gyerektesztje;
- a történeti eredeti újrafuttatása: hash szerint változatlan; a TEST-MIGRATE-01 v2.0.11-es futása sikeres volt.
