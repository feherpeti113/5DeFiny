# TASK-MATH-14 · Analitikus Jacobi-mátrix

**Állapot:**

- A kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29).
- Az aktív bekötés `PLANNED`: az élő kódban nincs numerikus deriváltfogyasztó, ezért
  nincs mit kiváltani.
- Nincs commit és tag, nem `VERSIONED`. A fizikai állapot `NOT_QUALIFIED`.

**Eredmény röviden:**

- **Új önálló modul:**
  [kinematic_jacobian.py](../../versions/v2.0.12/source/core/machine/kinematic_jacobian.py)
  (`TRIPOINT_5AXIS_JACOBIAN_V1`).
  - `machine_jacobian`: az élő `MachineSimulator.apply_local_target` 5-tengelyes
    leképezésének Jacobi-mátrixa. Bemenet a lemezpont, a dőlés, az irány és a rögzített
    fúvóka-Z; kimenet `q = (X, Y, Z1, Z2, Z3)`.
  - `bed_jacobian`: az élő `TriPointBed.inverse_kinematics` Jacobi-mátrixa és az
    explicit előre irányú Jacobi.
- **Szerkezet:**
  - Mivel `Σ Dᵢ = 0`, az aktuátorvektor egyértelműen `Z = D g + s·1` alakú.
  - `D` a Z-kocsik XY-helyzete a középpontjukhoz képest, `g = tan θ·(cos φ, sin φ)` a
    lemez gradiense, `s` az aktuátorok átlaga.
  - Csak a lemezkeret `g` szerinti deriváltja nemlineáris. Ezt a változatlan
    `motion_bound.radial_pose` intervallum-duálisa adja; nincs duplikált levezetés.
- **A `g`-alak sosem szinguláris:**
  - Az inverz zárt alakú, mátrixinvertálás nélkül.
  - A kompozíció hibája ≤ 5e-14.
  - A kondíciószám 300–359 a vizsgált pózokon.
- **A dőlés/irány alak 0° dőlésnél `POLAR_DEGENERATE`:** az irány-oszlop nulla. A
  kondíciószám ∝ 1/θ (10° → 6,4; 1e-7° → 6,2e8). Pózalakú inverzet csak `θ > 1e-9°`
  esetén ad.
- **Független referencia: az élő függvények centrális differenciái**, két profilon
  (legacy, `config-v1.2`), lépésköz-söpréssel:

  | Leképezés | Legjobb max. abszolút eltérés |
  |---|---:|
  | `apply_local_target`, `g`-alak | 1,2e-8 |
  | `inverse_kinematics`, pózalak | 2,5e-10 |
  | `forward_kinematics` | 6,0e-11 |

  A csonkolási és a kerekítési tartomány jól elválik.
- **Tesztek:** 9/9 új célzott matematikai és kinematikai teszt, burkoló 1/1, mindkettő
  kilépési kód 0. Közvetlenül érintett meglévő teszt nincs, mert élő kód nem változott.

## GATE-0 · Audit

### Kiinduló állapot

- **VERSION:** `2.0.12`.
- **HEAD:** `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e` (`math-01-08`), ág `evolve-03`.
- **Munkafa:** az M09–M13 munka commitolatlanul érintetlen. A felhasználói és kizárt
  fájlok érintetlenek.
- **Rögzítve:**
  [baseline_state.txt](../../headless_results/task_math_14/baseline_state.txt). Ez
  tartalmazza a git állapotot és 25 hash-t, köztük a gépprofil-konfigurációt
  (`fiveaxis_machine_geometry_v1_2.json` `2247aacd…`).
- **A kinematikai források változatlanok:**
  - `kinematics.py` `f5ff9a20…`
  - `radial_geometry.py` `ee9f3289…`
  - `motion_bound.py` `a786321d…`
  - `machine_profiles.py` `287a2ac7…`

### Konvenciók a forrásból

- **Aktuátorok:**
  - Z1..Z3 lefelé pozitív, T1..T3 sorrendben.
  - Az i-edik kocsicsukló a modellkeretben `(xᵢ, yᵢ, −Zᵢ)`, ahol +Z felfelé mutat. Ez
    a `carriage_joints` szerint.
  - A sémában (1.2) a +Z lefelé mutat (`z_down`).
- **Fej:**
  - X, Y Descartes-koordináták. A CoreXY szíjak `A = X + Y`, `B = X − Y`: rögzített
    lineáris leképezés, nem része `q`-nak.
  - A szerszám függőleges, a fúvóka Z-je paraméter.
- **Szögek fokban:**
  - A dőlés `θ = atan|g|`.
  - Az irány `φ` a lejtő iránya, `atan2(g_y, g_x)`, mod 360.
  - 0° dőlésnél (≤ 1e-9°) az FK az irányt 0-nak jelenti.
- **Lemezkeret:**
  - A radiális csuklósík fölött a lemez a normális mentén `plate_top` távolságra van.
  - Az otthoni szintbe állítás rögzített eltolás/forgatás a radiális keretben
    (`_level_plate_alignment`).
- **Profilválasztás:** explicit → `$FIVEAXIS_MACHINE_PROFILE` → legacy. A rögzített
  geometria helyett mindkét jóváhagyott profilt betöltöttem:

| | legacy | `config-v1.2` |
|---|---|---|
| Kocsi XY (mm) | (−8, 80), (416, 80), (200, 420) | (0, 0), (400, 0), (200, 360) |
| Sugárirányok (°) | −90, 30, 150 | −135, −47,86, 93,81 |
| Z-határ (mm) | −50…300 | 7…300 |
| Max. dőlés | 45° (nem kényszerített) | 30° (kényszerített) |
| Lemez a csuklósík fölött | 0 mm | 20 mm |
| Szint-középpont, munkatér | (200, 200); 0…400 | (210, 210); 0…420, híd X-tengelyen |

### Leképezések, fogyasztók, deriváltkód

| Leképezés | Élő hívók (tesztek nélkül) | Derivált-fogyasztó |
|---|---|---|
| `apply_local_target(p, n, h)` → (X, Y, Z1..3) | `path_point_evaluator`, `calibration_sweep`, `workspace_map`, `kinematic_reference`, `evolve_layer_travel`, GUI `main_window` | nincs |
| `TriPointBed.inverse_kinematics(z, θ, φ)` → Z1..3 | `motion_5d`, `kinematic_reference`, `evolve_layer_travel`, valamint `set_pose`-on át `boundary_search`, `motion_transition`, `coverage_map`, `head_position_search` | nincs |
| `forward_kinematics(Z)` → lemezkeret | ütközés, UI, pályakövetés | nincs |

**Meglévő deriváltkód:**

- A `motion_bound` `Iv`/`Dv` intervallum-előremódja (`GEOM_BOUND_V2`, tanúsított
  sarokszebesség-korlát), valamint a `motion_5d_bound`, amely ezt használja.
- Véges differencia a kinematikára sehol nincs.
- A tanúsított korlátot pontbeli Jacobi nem válthatja ki. Ezért az M14 csak
  újrahasznosítja a duális `radial_pose`-t, a modult nem módosítja.

**Szingularitások és tartomány:**

- **Polár degeneráció:** `θ = 0`.
- **Tartomány:**
  - `0 ≤ θ < 90°`, a kényszerített dőléshatár alatt;
  - az aktuátor- és munkatérhatárokon belül, és a híd tartományán belül.
- **A radiális kötés hibái:** a csukló-sík lefelé néz, kollineáris kocsik, a teleszkóp
  ≤ ε. Ilyenkor a `solve_radial_pose` hibát dob.

## GATE-1 · Matematika és kernel

### Levezetés

Legyen `c(g)` és `B(g)` a lemez referenciapontja és bázisa az átlagmentes `Z = D g`
aktuátoroknál. A közös `s` eltolás függőlegesen mozgatja a lemezt, a bázist nem
változtatja. Az `apply_local_target` (snap és auto-fúvóka nélkül) ekkor:

```text
(X, Y) = (c + B p)_xy,      Z = D g + ((c + B p)_z − h)·1
```

Az ágy-IK ugyanez `p = 0` és `h = center_z` mellett. A Jacobi-mátrix (bemenetek
`p_x, p_y, p_z, g_x, g_y`; kimenetek `X, Y, Z1, Z2, Z3`):

```text
∂(X,Y)/∂p = B_xy                ∂(X,Y)/∂g_j = (∂c/∂g_j + ∂B/∂g_j·p)_xy
∂Z/∂p     = 1 ⊗ B_z             ∂Z/∂g_j     = D_j + 1·(∂c/∂g_j + ∂B/∂g_j·p)_z
∂q/∂h     = (0, 0, −1, −1, −1)
```

**A lemezkeret deriváltja:**

- `∂c/∂g` és `∂B/∂g` a `motion_bound.radial_pose` duálisából jön, `∂(csukló z)/∂g = −D`
  kezdőértékkel. Ezután következik a `_plate_pose` profilállandó eltolása és forgatása.
- Csak `+ − × ÷ √` műveletek vannak, mindegyik kifelé kerekítve. A burok tehát a
  valós modellre igaz a float bemenetnél; a riport a középpontot adja.
- A burokszélesség ≤ 9,1e-12.
- Az intervallumérték és az élő float FK eltérése ≤ 1,1e-13 mm. 1e-9 mm fölött a kernel
  `MODEL_MISMATCH` hibát ad.

**Explicit inverz (előre irányú leképezés), invertálás nélkül:**

```text
g = P·Z,  P = (DᵀD)⁻¹Dᵀ (állandó),  s = átlag(Z),  p = Bᵀ((X, Y, h + s) − c(g))
∂p/∂X = B_x,ᵀ   ∂p/∂Y = B_y,ᵀ   ∂p/∂Zᵢ = B_zᵀ/3 + Σⱼ [(∂B/∂g_j)ᵀ B p − Bᵀ ∂c/∂g_j]·P_ji
∂g/∂Z = P,      ∂g/∂(X,Y) = 0
```

**Ágyszint:**

```text
∂(ref_x, ref_y)/∂Z = ∂c_xy/∂g·P
∂center_z/∂Z      = ∂c_z/∂g·P − 1ᵀ/3
```

**Pózalak:** `J_pose = J_g·C`, ahol fokonként:

```text
∂g/∂θ = sec²θ·(cos φ, sin φ)·π/180
∂g/∂φ = tan θ·(−sin φ, cos φ)·π/180
```

- `det C ∝ tan θ`.
- Az inverz zárt alakja:
  `∂θ/∂g = cos²θ (cos φ, sin φ)·180/π`, `∂φ/∂g = (−sin φ, cos φ)/tan θ·180/π`.
- Radiánban az oszlopokat 180/π-vel kell szorozni.

### Állapotok és hibák

**Állapotok:**

- **`status_g`:** `OK`, vagy `ILL_CONDITIONED`, ha a kondíciószám > 1e12.
- **`status_pose`:** `OK`, `POLAR_DEGENERATE` (`θ ≤ 1e-9°`, ugyanaz a küszöb, mint az
  FK-ban) vagy `ILL_CONDITIONED`. A pózalakú inverz csak `OK` esetén létezik.
- **`domain`:** `INTERIOR`, vagy `ON_LIMIT_BOUNDARY`, ha az élő kerekítési snap-sávon
  belül van egy határhoz. Utóbbinál a sima formula jön vissza, de csak egyoldali mozgás
  lehetséges.

**Hibakódok (`JacobianError`):**

- `INVALID_INPUT`: nem véges érték, rossz alak, `θ ∉ [0, 90)`, bool.
- `UNREACHABLE`: dőléshatár, Z-, X/Y- vagy hídhatár sérül.
- `UNSUPPORTED_MODEL`: negatív sugár-körüljárás (a `motion_bound` modell ezt nem
  támogatja), kollineáris kocsik vagy validált mechanika igénye.
- `RADIAL_POSE_INVALID`.
- `MODEL_MISMATCH`.

**Megjegyzések:**

- Érvénytelen pózt a kernel nem értékel ki érvényesként.
- A véges differencia csak diagnosztikai referencia, sosem tartalékút.

### Változatlan

- `kinematics.py`, `radial_geometry.py`, `motion_bound.py`, `machine_profiles.py`, a
  gépprofil-konfiguráció.
- Az ütközés, a `GEOM_BOUND_V2` és minden élő hívó.
- Az `M13` kódja.
- Csak NumPy és a standard könyvtár.

## GATE-2 · Célzott ellenőrzés

Forrás: [evidence.json](../../headless_results/task_math_14/evidence.json). A 0°-os
`cond_pose` értéke `Infinity` (nem szigorú JSON).

### Analitikus egyszerű esetek

**Vízszintes lemez, `p = 0`:**

- `∂(X, Y, Zᵢ)/∂p` értéke `B = I`, azaz `(1,0,0)`, `(0,1,0)`, `(0,0,1)`.
- `∂q/∂h = (0, 0, −1, −1, −1)`.
- Az ágy-IK-ban `∂Z/∂center_z = (−1, −1, −1)`.
- Az élő IK ±1 mm-es különbsége is pontosan −1.

**Független XY:** a vízszintes `∂p/∂(X, Y)` értéke `(1,0,0)` és `(0,1,0)`.

**Sorrend, előjel és keret egzakt identitással:**

- `∂(Zᵢ − Zⱼ)/∂g = xyᵢ − xyⱼ`; a maximális eltérés 0,0 mm, minden pózon, mindkét
  profilon.
- +X felé döntve (φ = 0) `∂(Z2 − Z1)/∂θ` legacy profilon 7,400196 mm/°, várt
  `424·π/180`. `config-v1.2` profilon 6,981317 mm/°, várt `400·π/180`.
- A +X oldali kocsi lefelé megy.

**Profilfüggés:**

- A `config-v1.2` 20 mm-es lemezmagassága miatt ott `∂(X, Y)/∂g = 20 mm`: a dőlés
  vízszintesen tolja a referenciapontot. Legacy profilon ez 0.
- A két profil Jacobi-mátrixa > 1 mm-rel eltér.

### Centrális differencia, lépésköz-söprés

Öt belső póz profilonként:

- 0,5° φ = 0 és 180 (mindkét dőlésirány, kis dőlés);
- 3°/270°;
- 5°/30°;
- 12°/200°.

A lemezpontok különbözőek. Az eltérés a mátrix legnagyobb abszolút elemeltérése, a
bemenet mértékegységében (mm/mm, mm/egység g, mm/°). `|J| ≈ 210–230 mm`.

| Profil | `g`-alak, legjobb | pózalak (IK), legjobb | előre (FK), legjobb | kompozíció `g` / póz / ágy | burok | modelleltérés |
|---|---:|---:|---:|---:|---:|---:|
| legacy | 8,3e-9 | 2,1e-10 | 6,0e-11 | 1,7e-14 / 8,7e-15 / 8,7e-15 | 9,1e-12 | 8,5e-14 mm |
| `config-v1.2` | 1,2e-8 | 2,5e-10 | 4,8e-11 | 4,8e-14 / 1,0e-14 / 1,0e-14 | 8,3e-12 | 1,1e-13 mm |

Egy tipikus sor (`config-v1.2`, 5°/30°, `p = (10, −5, 2)`), `g`-alak, a lépéstől függő
max. eltérés:

| Lépés | 1e-2 | 1e-3 | 1e-4 | 1e-5 | 1e-6 | 1e-7 | 1e-8 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Eltérés | 1,0e-2 | 1,0e-4 | 1,0e-6 | 1,0e-8 | 2,3e-8 | 5,2e-7 | 5,4e-6 |

- **Csonkolási tartomány:** `∝ s²`, pontosan 100-as szorzó lépésenként.
- **Kerekítési tartomány:** `∝ ε|q|/s`.
- A pózalak egyoldali lépést nem használ: csak `θ − s > 0` sorok számítanak.

### Iránymenti derivált és linearizálás

`config-v1.2`, `v = (0,3, −0,7, 0,2, 0,004, −0,003)`:

- `‖q(u + εv) − q(u) − εJv‖/ε²` értéke 3,246e-3, 3,249e-3, 3,250e-3 és 3,250e-3, ha
  ε = 1, 0,1, 0,01, 0,001.
- A maradék tehát tisztán másodrendű.

### Polár degeneráció és kondíció (legacy, `p = 0`, φ = 0)

| θ (°) | 10 | 1 | 0,1 | 1e-3 | 1e-5 | 1e-7 | 1e-9 | 0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `cond_pose` | 6,4 | 61,9 | 619 | 6,2e4 | 6,2e6 | 6,2e8 | 6,2e10 | ∞ |
| `status_pose` | OK | OK | OK | OK | OK | OK | POLAR_DEGENERATE | POLAR_DEGENERATE |
| `cond_g` | 301,5 | 300,0 | 300,0 | 300,0 | 300,0 | 300,0 | 300,0 | 300,0 |

- 0°-nál az irány-oszlop pontosan nulla, a legkisebb szinguláris érték 0, pózalakú
  inverz nincs.
- A `g`-alak 0°-nál is egyezik a mindkét irányú centrális differenciával. A `g = 0` a
  `g`-térben belső pont.
- `cond_limit = 1e5` mellett 1e-5°-nál `ILL_CONDITIONED`, inverz nélkül.

### Fail-closed

| Eset | Eredmény |
|---|---|
| NaN lemezpont, 90° dőlés, negatív dőlés, végtelen irány, bool | `INVALID_INPUT` |
| `config-v1.2`, 31° > 30° | `UNREACHABLE` |
| `config-v1.2`, Z = 5 mm < 7 mm | `UNREACHABLE` |
| legacy, Z > 300 mm | `UNREACHABLE` |
| legacy, X a munkatéren kívül | `UNREACHABLE` |
| Fordított sugár-sorrend (negatív körüljárás) | `UNSUPPORTED_MODEL` |
| `config-v1.2`, a legkisebb Z pontosan az alsó határon | `ON_LIMIT_BOUNDARY` |

**Determinizmus:** két futás JSON-ja azonos, sha256 `2afe3283…abe3b9`.

**Aktív hívók:** egyetlen aktív modul sem hivatkozik a kernelre, az integráció
`PLANNED`. Időmérés nincs, mert élő deriváltat nem váltottam ki.

## GATE-3 · Szűkített lezárás

### Tesztválasztás

- Új: [test_kinematic_jacobian.py](../../tests/test_kinematic_jacobian.py), 9 teszt.
  - `StructureTest` (3): vízszintes póz, függőleges és XY; aktuátor-különbség
    identitás, előjel és sorrend; profilfüggés.
  - `ReferenceTest` (3): centrális differencia lépés-söpréssel; iránymenti derivált és
    linearizálás; előre irányú Jacobi és kompozíció.
  - `ContractTest` (3): polár degeneráció és kondíció; érvénytelen, elérhetetlen és
    határeset; burok és modellegyezés.
- Burkoló: `ActiveKinematicJacobianTests`, 1 teszt. Friss interpreterben ugyanazt a 9
  tesztet futtatja, ezért nem számolom külön.
- Meglévő tesztek: **nincs közvetlenül érintett**, mert egyetlen élő forrás sem
  változott (a hash-ek a bázissal egyeznek). Meglévő tesztet nem futtattam.

### Futtatott parancsok (a repó gyökeréből)

| Parancs | Eredmény | Kilépési kód |
|---|---|---|
| `.venv-dev/bin/python -B tests/test_kinematic_jacobian.py -v` | 9 teszt, OK (2,39 s) | 0 |
| `.venv-dev/bin/python -B -m unittest tests.test_kinematic_jacobian -v` | 1 burkoló teszt, OK (4,49 s) | 0 |
| `.venv-dev/bin/python -B scripts/task_math_14.py evidence` | `evidence.json` megírva | 0 |
| `git diff --check` | tiszta. Az új fájlokban sorvégi szóköz: nincs. | 0 |

Fejlesztés közben a közvetlen tesztfájl két korábbi futása hibázott, mindkettő
tesztfixture-hiba miatt, nem kernelhiba miatt:

- **Első futás, 3 teszt:**
  - a `config-v1.2` Z ≥ 7 mm határa más középmagasságot kér;
  - az egyik elérhetetlenségi esetben rossz `h` szerepelt.
- **Második futás, 1 teszt:** a határeset alapmagassága rossz volt.

A harmadik fejlesztési futás 9/9 OK volt. A fenti végleges futás egyszer, ismétlés
nélkül történt.

### Kifejezetten elhalasztva, nem PASS

- teljes motor-, gép-, ütközés-, tanuló-, GUI- és render-regresszió (`M16`-ig);
- a meglévő kinematikai tesztfájlok (`test_kinematics`, `test_motion_bound`,
  `test_motion_5d` stb.), mert nem érintettek;
- az `M09` teljes G3-regressziója (`PARTIAL` marad).

### Környezet és hash-ek (sha256)

Python 3.9.6, numpy 1.26.4, macOS (Darwin 21.6.0).

| Fájl | sha256 |
|---|---|
| `core/machine/kinematic_jacobian.py` (új) | `2fa4bf40245ffd5d61ec6bcd0ffd5fcddf0a8656a085f67268c8273fa883cc85` |
| `tests/test_kinematic_jacobian.py` (új) | `b54c100c6b4257846fb652f6f5d364eb1d5c10031f0da1abed30bc8d2cbcdaac` |
| `scripts/task_math_14.py` (váz lecserélve, a váz: `08ee1cbb…`) | `2d46c1917e4363319c1997bd7f7ea7461f94e8c3c35799e01e49bcbca6e4c934` |
| `headless_results/task_math_14/evidence.json` | `cbcc4a2cc59c21b9592f20d38ec4c2019bd4f2b516618dbaf89cc38493e5f179` |
| `headless_results/task_math_14/baseline_state.txt` | `94323f398ec845df1006681b7f8e348b484030a2944c0abff1484271e3edf3c9` |
| `core/machine/kinematics.py` (változatlan) | `f5ff9a20fcb7a8e92ea6d60424a51c45fa487be222145c38b79891e5b39abe65` |
| `core/machine/radial_geometry.py` (változatlan) | `ee9f328938f96b2a7864ce008b66f4aaf53f7022bfe03e4f8c83c6c2288980ca` |
| `core/machine/motion_bound.py` (változatlan) | `a786321d551154dd24f707b1d0254265ca858ddb37b937e460b8daff94518d39` |
| `core/machine/machine_profiles.py` (változatlan) | `287a2ac725fcd58ba32020bd7c73dd1a0bd4549a26c569554d803706ce0cf81d` |

## Feltevések, korlátok, nyitott kérdések

1. **Önálló kernel.** Élő numerikus deriváltfogyasztó nincs, ezért a bekötés
   `PLANNED`. Lehetséges fogyasztók: `M15` (orientációinterpoláció a reguláris
   `g`-alakban), `M16`, `M17`. A bekötés csak explicit, verziózott módban történhet. A
   `GEOM_BOUND_V2` tanúsított korlát nem váltható ki pontbeli Jacobival.
2. **A radiális kötés deriváltja a `motion_bound.radial_pose`-ra épül.**
   - Ez pozitív körüljárású sugarakat feltételez. Negatív esetben `UNSUPPORTED_MODEL`;
     mindkét jóváhagyott profil pozitív.
   - A modellegyezést az élő float FK-val minden hívás ellenőrzi.
3. **Csak a sima leképezés deriváltja.** Az élő IK kerekítési snapje
   (`_snap_actuator_roundoff`, `_snap_workspace_roundoff`) és az `auto_nozzle_z`
   nem differenciálható logika, nincs benne. Határon `ON_LIMIT_BOUNDARY`.
4. **A pózalak mértékegység-függő.** A kondíciószám vegyes egységekkel (mm/mm,
   mm/egység g, mm/°) számol. Az 1e12-es küszöb csak valódi szingularitást jelez.
5. **A dőlés/irány paraméterezés 0°-nál degenerált.** Ez a nyilvános szemantika része,
   nem változott. A reguláris `g`-alak ugyanazt a pózt írja le: `n ∝ (g, 1)`.
6. **A mechanika `NOT_VALIDATED` / `NOT_QUALIFIED`.** Hiányzó mért szerelési méretek:
   teleszkóp-hosszkorlát, asztal XY/yaw dőléskor (`UNKNOWN`). A Jacobi a modell
   deriváltja, nem a fizikai gépé.
7. **`M16`-integrációs feltételek az `M13`-ból** (az `M13` kódja nem változott):
   - a körív `CERTIFIED` állapota a libm `cos`/`sin` ≤ 2⁻⁵² feltevésen áll;
   - a hívói második-derivált-korlát csak `CONDITIONAL`.

## Gráfállapot

- `M14` kernel szűkített `VERIFIED`, élő integráció `PLANNED`, nem `VERSIONED`.
  Frissítve: [check.md](logics/check.md), [check1.md](logics/check1.md).
- `M09` `PARTIAL`.
- `M10` opt-in.
- `M11B` `GEOMETRY_PRESERVING_V1` alapértelmezés.
- `M12` és `M13` önálló kernel. Az `M13` feltételei az `M16`-sorban rögzítve.
- Fizikai állapot `NOT_QUALIFIED`.
- Nincs gépprofil-változás, fizikai mozgás, G-kód, GUI-munka, ütközéslogika-változás,
  commit, tag, merge vagy push. Az `M15` nem indult el.
