# CHECK-CORE-01 – Minimális, bizonyítékalapú ellenőrzési terv

**Eszköz:** `scripts/check_core.py` (`bootstrap` → `plan` → `run`)
**Verzió:** `CHECK_CORE_01_V1`
**Cél:** a változatlan, már ellenőrzött modulok teljes regresszióját nem ismételjük automatikusan. A megváltozott modulokhoz tartozó teszteket és a kötelező integrációs próbákat viszont mindig lefuttatjuk.

A terv **nem módosít megfelelőségi kritériumot**. Csak azt dönti el, hogy egy korábbi PASS bizonyíték bájtra azonos bemenetre vonatkozik-e. Ha nem, a vizsgálat újra lefut.

## 1. Bizonyíték (`bootstrap`)

Bizonyíték csak teljes, PASS eredményű futásból képezhető. Ilyen futásnak három feltételt kell teljesítenie:

- `REGRESSION.json` `passed` és mind az 5 csomag (pipeline, machine, learning, render, gui) OK;
- `VERIFY.json` PASS;
- a HEAD változatlan.

A rögzített fájllista (SHA-256) forrása fájltípusonként:

| Fájl | Honnan jön a hash | Feltétel |
|---|---|---|
| követett, nem módosított | a HEAD tartalma | – |
| követett, módosított | a futás `VERIFY.json`-jában rögzített hash | csak ha egyezik |
| nem követett | a futás `BASELINE.json`-jában szereplő fájl | csak ha a regressziós napló előtt módosult utoljára |

A bizonyíték rögzíti a futtatókörnyezetet is: Python-verzió, platform, numpy/trimesh/PySide6/matplotlib verziók.

Ha bármelyik feltétel nem teljesül, a bizonyíték **INVALID**, és a terv FULL lesz.

## 2. Hatókör

- `versions/v<VERSION>/source` (minden fájl);
- `tests/`;
- `scripts/` (top-level modulokként is az importgráfban);
- `versions/v<VERSION>/config`;
- `VERSION`;
- a gyökér-`core/__init__.py`.

A macOS `.DS_Store` és a `__pycache__` nincs a hatókörben. Ezek nem forrásfájlok.

## 3. Döntés (`plan`)

**FULL** (teljes, ötcsomagos regresszió), ha bármelyik teljesül:

- hiányzó, sérült vagy érvénytelen bizonyíték;
- eltérő környezet;
- hiányos csomageredmény;
- törölt fájl;
- infrastruktúra-változás: `VERSION`, `scripts/run_tests.py`, `core/__init__.py`, aktív `core/__init__.py`, konfiguráció;
- nem elemezhető importgráf;
- változott modul, amelyhez nincs teszt.

**TARGETED** egyébként. Ilyenkor ezek a tesztfájlok futnak:

1. minden új vagy megváltozott tesztfájl;
2. minden tesztfájl, amely egy megváltozott vagy új modult importál, közvetve is (statikus AST-importgráf, relatív importok feloldva);
3. konzervatív kiegészítés: minden tesztfájl, amelynek szövege megnevezi a megváltozott modult (szöveges importok, gyermekfolyamatos futtatók, `importlib`);
4. nem `.py` adat- vagy fixture-változás esetén az érintett könyvtár minden tesztje;
5. a feladat kötelező integrációs próbái (`--probe NÉV=PARANCS`).

A változatlan csomageredményeket a terv a forrásukkal együtt **újrahasznált**-ként (REUSED) jelöli, a futás azonosítójával.

## 4. Végrehajtás (`run`)

- Minden kiválasztott tesztfájl külön folyamatban fut, pontosan úgy, ahogy a `scripts/run_tests.py` futtatja: `python -E -m unittest discover -s <csomagkönyvtár> -p <fájl>`, `QT_QPA_PLATFORM=offscreen`, külön `MPLCONFIGDIR`.
- Az eredmény **PASS** csak akkor, ha minden kilépési kód 0 és minden tesztfájl legalább egy tesztet futtatott.
- Bármilyen hiba esetén az eredmény **BLOCKED**: a fejlesztés megáll, nincs részleges elfogadás.

## 5. Szabályok

- Ismeretlen, hibás vagy nem igazolt állapot mindig blokkol, vagy teljes futást indít. Újrahasznosítás csak bájtra azonos fájlhash, azonos környezet és teljes PASS bizonyíték mellett lehetséges.
- A pozitív tanúsítványt sosem viszi át megváltozott bemenetre. Ez a feladatok saját gyorsítótáraira is igaz: idegen feladathash esetén elutasítás.
- Kiadás, tag vagy `main`-be olvasztás előtt a teljes regresszió kötelező marad; a CHECK-CORE-01 a fejlesztés közbeni ismétlést rövidíti.
- A terv és az eredmény JSON-ban, a feladat futáskönyvtárában marad meg: `CHECK_CORE_PLAN.json`, `CHECK_CORE_RESULT.json`.
