# REGRESSION-05-FIX-01 – riport

**Dátum:** 2026-12-07 · **Ág:** `evolve-03` · **HEAD:** `46831e66`
**Döntés:** A lehetőség ([REGRESSION-05 riport](REGRESSION-05_REPORT.md), 3. fejezet)
**Bizonyítékok:** `headless_results/regression_05_fix_01/` (a továbbiakban `FIX/`) és `headless_results/checkpoint_05/` (`CP5/`)

## 0. Röviden

| Kérés | Eredmény |
|---|---|
| Szűk kivétel a 18. ellenőrzésben | **Kész.** A termékkód és az eredeti ellenőrzőprogram nem változott |
| 18 konzisztencia-ellenőrzés | **16 OK, 2 történeti FAIL.** Az új FAIL megszűnt, a két régi FAIL maradt |
| A 74 rekord | **Változatlan**, és mostantól soronként rögzített |
| Célzott tesztek | **34/34** (kivétel) és **64/64** (stage-ellenőrző) |
| Az 1424 regressziós teszt | **Újrahasználva**, mert a futtatási környezet azonos |
| CHECKPOINT-05 | **Előkészítve:** manifest, mentés, hatókör. Három döntés kell hozzá (5. fejezet) |

Nem történt stage, commit, tag, teljes regresszió, forrásaudit vagy algoritmus-átállás.

## 1. A kivétel

Az eddigi ellenőrzés minden fájlt jelzett, amelynek a szövegében szerepel egy M18–M20 modulnév. Az új szabály azt nézi, hogy valaki **használja-e** az M18–M20 azonosítóit. Minden tiltott, ami nincs itt felsorolva:

| Ami megengedett | Feltétel |
|---|---|
| Említés leírásban vagy megjegyzésben | Nem számít használatnak |
| `deposition_process.py`: négy M19 síkgeometriai segédfüggvény | Csak ez a négy név; azonosítót nem használ |
| `geometry_integration.py`: az M18 rétegazonosító beírása a megfigyelésbe | Csak eredetjelölésként, egyetlen függvényben |
| A 74 tárolt megfigyelés | Pontosan ezek a sorok, változatlan tartalommal |

Az ellenőrzés hibát jelez például, ha:
- új fájl importál M18–M20 modult, vagy egy engedélyezett fájl új nevet használ belőle;
- bármi visszaolvassa az azonosítót, vagy keres vele;
- a kivételt hordozó függvények egyike megváltozik (a forrásuk hash-e rögzített);
- a 74 rekordból egy is hiányzik vagy megváltozik, vagy megjelenik egy 75.

**Korlátok:**
- A szabály a kód szövegét vizsgálja; bonyolult közvetett adatutat nem tud kizárni.
- Az élő tudástár kell hozzá. Olyan másolatban, ahol ez nincs meg, a 18. pont szándékosan FAIL.

## 2. A 18 ellenőrzés

Az eredeti program (`headless_results/checkpoint_04/probes/consistency.py`) bájtra változatlanul fut. Az 1–17. pont eredményét az új program átveszi, és csak a 18. pontot ítéli meg a fenti szabály szerint. A régi szövegkeresés FAIL-je is benne marad a jegyzőkönyvben.

| Eredmény | Darab | Melyik |
|---|---|---|
| OK | 16 | köztük a 18. pont |
| **FAIL (történeti)** | 2 | a motor hash-e a régi bizonyítékokkal; a régi EVOLVE-02B mentés folytathatósága |

A két történeti FAIL továbbra is FAIL, és nem számít átmenőnek. Az új program azt is jelzi, ha harmadik hiba jelenik meg, vagy ha a kettő közül valamelyik váratlanul OK lesz.

## 3. Célzott tesztek

| Teszt | Eredmény |
|---|---|
| A kivétel tesztjei (`FIX/probes/test_identity_exception.py`) | **34/34** |
| Szándékosan gyengített szabályok (`FIX/mutants.json`) | mind a **11** lebukott |
| Stage-ellenőrző, V1 és V2 (a harness két fájlja) | **64/64**, 0 kihagyás; részhalmaz, nem csomageredmény |

A 34 teszt nem része egyik csomagnak sem. Így a registry (`a0d0526a…`) és az 1424 teszt köre nem változott. A fejlesztés közbeni hibás tesztfutások naplói megmaradtak (`FIX/logs/`).

## 4. Az 1424 eredmény újrahasználata

A REGRESSION-05 vége óta (`FIX/context_reuse.json`):
- a 25 582 figyelt fájl mérete és módosítási ideje azonos, a Python-környezet fájljaival együtt;
- a 660 rögzített tartalmi hash mind egyezik;
- a registry, a futtató, a HEAD és a Python-verzió azonos;
- új fájl csak a saját bizonyítékmappákban és riportokban keletkezett.

Ezért a **854 felső szintű, 1424 egyedi teszt, 0 hiba, 0 kihagyás** eredmény érvényes a mostani kódra is.

## 5. CHECKPOINT-05 előkészítése

### Hatókör

| Bekerül | Út | Megjegyzés |
|---|---|---|
| Aktív forrás és belépési pontok | 21 | 12 módosított, 9 új |
| Tesztek, tesztmodellek, registry | 26 | 8 módosított, 18 új |
| Riportok, README | 12 | 1 módosított, 11 új |
| Feladatok bizonyítékai | 2171 | 112 MB |
| **Bejegyzés összesen** | **2230** | **21 módosítás, 2209 új, 0 törlés** |
| A checkpoint saját fájljai | 15 | ez a riport, a hatókör és a mentés adatai, a manifest és a lezárása |

A 47 forrás-, teszt- és registryfájl bájtra azonos azzal, amit a REGRESSION-05 futtatott.

| Kimarad, a helyén marad | Út | Miért |
|---|---|---|
| `stl/` modellkönyvtár | 20 | felhasználói fájlok, 370 MB |
| GUI-, batch- és H01–H04-kimenetek | 198 | generált futási eredmény |
| Utasításfájlok, beszélgetésnaplók, szerkesztőbeállítás, két felhasználói JSON | 14 | a CHECKPOINT-04 szabálya szerint |
| Az alábbi három javaslat fájljai | 8 | **döntés kell** |

### Három döntés

Mindhárom javaslat **kihagyás**, így jóváhagyás nélkül semmi nem kerül a commitba.

| | Kérdés | Javaslat | Ha mégis bekerülne |
|---|---|---|---|
| **P1** | Az `stl/` mappába áthelyezett öt gyökérbeli STL törlése | Ne kerüljön be: a régi példány maradjon a gitben. Így egy friss klónban is van gömbmodell a kalibrációhoz. | A törlés visszakereshető az előzményekből. A README már az `stl/` mappára hivatkozik. |
| **P2** | Az élő geometriai tudástár (8 MB) | Ne kerüljön be: a program futás közben írja. A mentésben benne van. | Minden gyűjtés után módosítottként jelenne meg. |
| **P3** | Két nagy szerszámpálya-fájl a FUNCTIONAL-DEMO-01-ből (285 MB) | Ne kerüljön be: újragenerálható. A mentésben benne van. | Véglegesen megnöveli a git-tárolót. |

### Mentés

`/Users/macbookpro/FiveAxis-Slicer_backups/checkpoint_05_pre_20261207T131030Z/`

| Fájl | Méret | SHA-256 |
|---|---|---|
| `worktree.tar` (a munkafa és a teljes `.git`) | 6,35 GB | `35b7800626ef3110eefbbe0e82f0ca087f22d1d2827da7340faba2d751546e3d` |
| `repo.bundle` (minden ág és tag) | 0,60 GB | `6f75a629b84ecb36f52a89f97b50831a23582cba25abfd8951ed8d43efc935b7` |

- **Visszaállítási próba: sikeres.** Mind a 14 987 fájl egyezik; a git-ellenőrzés hibátlan; a tudástár 4690 rekordja megvan, köztük a 74.
- **Nincs benne:** a két Python-környezet, a 21 GB-os `learning_db/` és a másik munkafa nem commitolt része.
- **Ugyanazon a lemezen van,** ezért érdemes külső másolatot készíteni róla.
- Ez a riport és a lezárt manifest a mentés után készült; a mentés mellé, a `post_seal/` mappába kerülnek.

### Manifest és lezárás

| Mi | Hol |
|---|---|
| Manifest (minden út, hash, mód) | `CP5/stage/stage_manifest_v2.json` |
| Lezárás | `CP5/stage/stage_seal_v2.json` |
| A lezárás rögzített hash-e | `/Users/macbookpro/FiveAxis-Slicer_backups/CHECKPOINT-05_seal_pin.json` |
| Próba eldobható klónban (a lezárás után) | `/Users/macbookpro/FiveAxis-Slicer_backups/CHECKPOINT-05_rehearsal/` |

Ez a riport a manifest része, ezért a hash-eket nem tartalmazhatja.

Parancsok a későbbi jóváhagyás után, a pinfájlban lévő `<PIN>` értékkel:

```
git --literal-pathspecs add --pathspec-from-file=headless_results/checkpoint_05/stage/stage_add.nul --pathspec-file-nul
.venv-dev/bin/python -E -B scripts/verify_checkpoint_stage.py \
  --manifest headless_results/checkpoint_05/stage/stage_manifest_v2.json \
  --seal headless_results/checkpoint_05/stage/stage_seal_v2.json --seal-sha256 <PIN>
```

Ha a P1–P3 valamelyikében másképp döntesz, vagy bármelyik felsorolt fájl megváltozik, a manifestet újra kell készíteni.

## 6. Ami nyitva marad

- **A P1–P3 döntés és a stage engedélye.** A commit és a tag külön engedélyt kér.
- **A két történeti FAIL:** csak a régi bizonyítékok újrafuttatásával szűnne meg.
- **Gyártás:** továbbra is `NOT_READY`.
