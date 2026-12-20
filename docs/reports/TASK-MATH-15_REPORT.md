# TASK-MATH-15 · Folytonos orientációinterpoláció

**Állapot:**

- A kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29).
- Az aktív bekötés `PLANNED`: élő kód nem változott, hívó nincs bekötve.
- Nincs commit és tag, nem `VERSIONED`. A fizikai állapot `NOT_QUALIFIED`.

**Eredmény röviden:**

- **Új önálló modul:**
  [orientation_interpolation.py](../../versions/v2.0.12/source/core/machine/orientation_interpolation.py)
  (`SLOPE_LINEAR_ORIENTATION_V1`). Interpolációs szabály:

  ```text
  g(u) = (1 − u)·g0 + u·g1,   g = n_xy / n_z = tan θ·(cos φ, sin φ)
  ```

  Ez a felfelé néző lemeznormális kétszabadságfokú lejtéstérbeli lineáris
  interpolációja.
- **Ez nem új önkényes választás.** Pontosan ezt az orientációt hajtja végre a gép
  elsődleges `JOINT_LINEAR(_5D)` szabálya. Mivel `g = P·Z` lineáris (M14), a lineáris
  Z-interpoláció lineáris `g`-t ad. A mért eltérés ≤ 4,2e-17, mindkét profilon.
- **Nincs azimut-aritmetika:**
  - 359° → 1° automatikusan a rövid úton megy;
  - 0°-os dőlésnél nincs azimutfüggés;
  - ellentétes azimutoknál determinisztikusan a vízszintes pózon halad át. A polár
    `POSE_LINEAR_5D` ezt `POSE_AMBIGUOUS`-nak minősíti.
- **Nyomvonal és sebesség:**
  - A nyomvonal a két normális közti kisebb gömbi főkör-ív, egyezés ≤ 1,1e-16-ig.
  - A SLERP és a slicer nlerp-je ugyanezt az ívet járja be, csak más sebességtörvénnyel.
    Ezt független referenciák mérik.
  - A polár `POSE_LINEAR` más görbe: legfeljebb ~0,20-ig tér el a főkör síkjától.
- **`config-v1.2` Z-datum:** `CONSISTENT`. A +7 mm-es csukló-határ a −13 mm-es
  legmagasabb lemezfelső és a 20 mm-es csukló–lemez távolság összege; ezt a forráskód
  és numerikus FK igazolja. A profil változatlan.
- **Tesztek:** 9/9 új célzott teszt, kilépési kód 0. Közvetlenül érintett meglévő teszt
  nincs, mert élő forrás nem változott.

## GATE-0 · Audit

### Kiinduló állapot és importútvonalak

- **VERSION:** `2.0.12`.
- **HEAD:** `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e` (`math-01-08`), ág `evolve-03`.
- **Munkafa:** az M09–M14 és az M11B munka commitolatlanul érintetlen. Nincs reset. A
  felhasználói fájlok érintetlenek.
- **Rögzítve:**
  [baseline_state.txt](../../headless_results/task_math_15/baseline_state.txt). Ez
  tartalmazza a git állapotot és 26 hash-t.
- **Valós importútvonalak:** `versions/v2.0.12/source/core/machine/kinematic_jacobian.py`,
  `…/core/machine/kinematics.py`, `…/core/slicer.py`.
- **Változatlan a bázishoz képest** (G3-ban újraellenőrizve):
  - `slicer.py` `22e9d3eb…`
  - `kinematics.py` `f5ff9a20…`
  - `kinematic_jacobian.py` `2fa4bf40…`
  - `motion_5d.py` `ad97992c…`
  - `motion_transition.py` `d2b8e151…`
  - `toolpath_follower.py` `b3a33830…`
  - `path_point_evaluator.py` `a6e39545…`
  - `machine_profiles.py` `287a2ac7…`
  - a gépprofil-konfiguráció `2247aacd…`

### `config-v1.2` Z-datum: +7 mm vs −13 mm és 20 mm

**Konfigurációs mezők** (`fiveaxis_machine_geometry_v1_2.json`):

- `z_actuators.limits_mm = {min: 7, max: 300}`;
- `z_actuators.z_reference = "ball_joint_center"`;
- `bed.plate_top_above_ball_joint_center_mm = 20` (a lemez normálisa mentén);
- `bed.top_face_world_z_mm_at_home = 0`;
- `head.nozzle_tip_world_z_mm = 0`;
- a világ +Z-je lefelé mutat.

A forrás szöveges magyarázata: „-13 + 20 = +7”. Ezt nem fogadtam el ellenőrzés nélkül;
a kódban végigkövettem.

**Egyenletek és forráshelyek:**

1. **Világ ↔ modell:** `w_z = tip_w − m_z`.
   - `MachineProfile.model_to_world` (machine_profiles.py:68);
   - `machine_config.world_z_to_internal` (machine_config.py:558).
2. **Csukló:** a modell-z `−Zᵢ` (`TriPointBed.carriage_joints`, kinematics.py:242). A
   csukló világ-Z-je tehát `Zᵢ`, a `z_reference` szerint.
3. **Lemezfelső = csuklósík + 20 mm a normális mentén.**
   - `_plate_pose` (kinematics.py:266);
   - a `_level_plate_alignment` eltolása tartalmazza a `plate_top`-ot;
   - a `build_machine` a configból olvassa (machine_profiles.py:200).
4. **Vízszintes lemeznél:** a lemezfelső világ-Z-je `Z − 20`. A legmagasabb lemezfelső
   −13 mm, vagyis 13 mm a csúcs fölött, ezért `Z_min = −13 + 20 = +7`.

**Numerikus ellenőrzés (élő FK):**

| Z1 = Z2 = Z3 (mm) | Lemezfelső-középpont modell-z (mm) | Lemezfelső világ-Z (mm) | Csukló világ-Z (mm) | Csukló − lemezfelső (mm) |
|---:|---:|---:|---:|---:|
| 7 | 13,000000000000 | −13,000000000000 | 7, 7, 7 | 20,000000000000 |
| 20 | −3,6e-15 | 3,6e-15 | 20, 20, 20 | 20,000000000000 |
| 50 | −30,000000000000 | 30,000000000000 | 50, 50, 50 | 20,000000000000 |

20°-os dőlésnél a lemezfelső-középpont és a csuklósík távolsága a normális mentén
19,99999999999999 mm.

**Eredmény:**

- `CONSISTENT`: a két érték nem ellentmondás, hanem két különböző referencia (csukló,
  illetve lemezfelső).
- A gépi integráció nem `BLOCKED`.
- **Megjegyzés:** a config `coordinate_convention.world_frame` értéke
  `UNKNOWN_UNVERIFIED`. A belső konzisztencia igazolt; a fizikai világkeret és a mért
  nullpont nem. Ez a `NOT_QUALIFIED` része.

### Konvenciók

- **Az orientáció a FELFELÉ néző lemeznormális** (`n_z > 0`), két szabadsági fokkal.
  - A szerszám függőleges (`InvertedCupHead.tool_axis = (0, 0, 1)`), így az egész
    orientáció az ágyban van.
  - A lemez-yaw ebben a modellben nem szabad változó. Teljes SO(3)-ra nincs állítás.
- **Lejtés:** `g = n_xy/n_z`. Ez a csuklósík negatív gradiense, és `_tilt_offsets = D·g`
  (M14).
- **Szögek:** `θ = atan2(|n_xy|, n_z)`, `φ = atan2(n_y, n_x) mod 360`, a lejtés
  iránya. Kanonikus jelentés: `θ ≤ 1e-9°` esetén `φ := 0` (`_orientation_from_normal`,
  `angles_from_normal`).
- **Érvényes félgömb:** `n_z > 0`. A `path_point_evaluator` `n_z < 0`-ra
  `SURFACE_INACCESSIBLE`-t ad. Az `apply_local_target` csendben átfordítaná, ezért a
  kernel ezt elutasítja, nem fordítja.
- **Dőléshatár:** legacy 45° (nem kényszerített), `config-v1.2` 30° (kényszerített).

### Meglévő interpolációk és fogyasztók

| Hely | Törvény | Viszony a kernelhez |
|---|---|---|
| `slicer._densify_segments` (slicer.py:229, élő alapértelmezés) | nlerp a pálya-normálisok között | Ugyanaz a főkör-nyomvonal, más sebesség. Nem változik. |
| `motion_5d` `JOINT_LINEAR_5D` (végrehajtott, elsődleges; motion_5d.py:1003 „affine joint-plane gradient”) | Z lineáris | **Pontosan ez a kernel orientációja** (`g = P·Z`) |
| `motion_5d` `POSE_LINEAR_5D` (összehasonlító; :567) | polár: azimut rövid íven, dőlés lineáris; 0°-nál a másik vég azimutja; ±180° → `POSE_AMBIGUOUS` | Más görbe |
| `motion_transition` `POSE_LINEAR` (:369) | polár, `da = (a1 − a0 + 180) % 360 − 180` | Más görbe |
| `toolpath_follower._check_motion` (:174, TASK-03) | polár lineáris körbefordulással | Más görbe |
| `motion_bound` `GEOM_BOUND_V2` | tanúsított burok mindkét szabályra | Nem érintett, nem váltható ki |

**Fogyasztó:** nincs valós, kompatibilis fogyasztó, amely új orientáció-interpolátort
igényelne.

- A végrehajtott út már lejtés-lineáris.
- A többi polár szabály összehasonlító célú.
- A densify nlerp az élő alapértelmezés része.

Ezért a kernel önálló, a bekötés `PLANNED`.

## GATE-1 · Kernel

**Reprezentációk és konverziók:**

- `normal_to_slope(n, max_tilt_deg=None)`, `slope_to_normal(g)`.
- `angles_to_slope(θ, φ)`: a `_tilt_offsets` irány-kifejezése.
- `slope_to_angles(g)`: újrahasznosítja a `TriPointBed._orientation_from_normal`-t, a
  kanonikus jelentéssel.

**Törvény:**

- `interpolate_slope(g0, g1, u) = (1 − u)·g0 + u·g1`, `u ∈ [0, 1]`.
- A végpontok bitre egzaktak. `g0 == g1` esetén a kimenet bitre `g0`.
- `interpolate_normal` ugyanez egységnormálisként.

**Szögdiagnosztika:**

- `angular_distance` atan2-alakban, így közeli normálisoknál is pontos.
- `angle_from_start`.
- `angular_speed`: `dα/du = |v × v′|/|v|²`, ahol `v = (g(u), 1)` és `v′ = (Δg, 0)`.

**Gépi ráta (csak diagnosztika):**

- `machine_orientation_rate`: `dq/du = J_g[:, g]·(g1 − g0)` az M14 láncszabályával,
  rögzített lemezpontnál és fúvókánál.
- Az M14 elérhetetlen állapotra hibát dob.
- Végpontokból vagy pontbeli Jacobiból útelérhetőségre nem következtet. Nincs
  előtolás- vagy gyorsulásvezérlés.

**Garantált tulajdonságok** (a szerződés része):

1. **Nyomvonal:** a gnómikus vetítés a `[g0, g1]` szakaszt a kisebb főkör-ívre képezi,
   és az ív a felső félgömbben marad.
2. **Monotonitás:** `α(u)` szigorúan nő.
3. **Dőléskorlát:** `|g(u)| ≤ max(|g0|, |g1|)` (konvex norma), ezért `θ(u) ≤ max(θ0, θ1)`.
4. **Nem garantált:** a dőlés monotonitása, az azimut monotonitása és az állandó
   szögsebesség. Ezt a SLERP adja, ezért szándékosan nincs összemosva vele.

**Elutasítások (`OrientationError`, nincs clamp, nincs átfordítás):**

- `ZERO_NORMAL`;
- `UNSUPPORTED_HEMISPHERE`: `n_z ≤ 0`, beleértve a vízszintes normálist és bármely
  érvényes normális antipódját;
- `INVALID_INPUT`: nem véges érték, rossz alak, bool, lejtés-túlcsordulás;
- `OUT_OF_DOMAIN`: `u ∉ [0, 1]`, `θ ∉ [0, 90)`, vagy `max_tilt_deg` túllépése. Ez
  geometriai tartomány, nem elérhetőség.

**Nincs benne:**

- szögfelosztás: nem implementált, `PLANNED`; ehhez az egész intervallumra érvényes
  korlát kell majd;
- ütközés, elérhetőség, előtolás.

**Változatlan:**

- XYZ-geometria, E, travel, varrat, szegmenstulajdon, profil, IK/FK, ütközés,
  GUI/render, kalibráció;
- az M13 kódja és állapota: a körív libm-feltevése és a `CALLER_ASSERTED` →
  `CONDITIONAL` megmarad.

## GATE-2 · Célzott bizonyíték

Forrás: [evidence.json](../../headless_results/task_math_15/evidence.json). A
referenciák függetlenek a kerneltől:

- polár gömbi koordináták;
- arccos-szög;
- gömbi koszinusztétel;
- a dőléstörvény `atan(u·tan θ)` és `atan(|1 − 2u|·tan θ)`;
- zárt alakú `cos α(u)` a merőleges esetre.

### Analitikus esetek (9 mintapont, `u = k/8`)

| Eset | Ω referencia (rad) | Ω kernel (rad) | Végpont egzakt | Egységnorma-hiba | Főkörtől | `α` monoton | max θ / végkorlát (°) | min θ (°) | Polár `POSE_LINEAR` a főkörtől |
|---|---:|---:|---|---:|---:|---|---:|---:|---:|
| azonos (17°/123°) | 0 | 0 | igen | 0 | – | igen | 17 / 17 | 17 | – |
| vízszintes → 25°/140° | 0,436332313 | 0,436332313 | igen | 2,2e-16 | 3,3e-17 | igen | 25 / 25 | 0 | – |
| ellentétes azimut, 10° (0°/180°) | 0,349065850 | 0,349065850 | igen | 0 | 2,3e-33 | igen | 10 / 10 | 6,2e-16 | 0,174 |
| 359° → 1°, 20° | 0,011938220 | 0,011938220 | igen | 1,1e-16 | 1,1e-16 | igen | 20 / 20 | 20 | 4,9e-5 |
| ~0° (1e-12°) → 10° | 0,174532925 | 0,174532925 | igen | 1,1e-16 | 6,5e-18 | igen | 10 / 10 | 1e-12 | – |
| merőleges azimut, 40° (0°/90°) | 0,943665347 | 0,943665347 | igen | 1,1e-16 | 6,9e-17 | igen | 40 / 40 | 30,7 | 0,162 |
| majdnem egybeeső (Δ = 1e-10°) | lásd lent | 1,9514624e-12 | igen | 2,2e-16 | nem definiált | igen | 30 / 30 | 30 | – |
| vegyes 30°/10° → 12°/250° | 0,651586369 | 0,651586369 | igen | 1,1e-16 | 4,6e-17 | igen | 30 / 30 | 8,67 | 0,204 |

**Az oszlopok jelentése:**

- „Főkörtől”: `|n·(n0 × n1)|/|n0 × n1|`.
- „Polár `POSE_LINEAR`”: ugyanez a mérőszám a polár törvényre. Ez nem nulla, tehát a
  polár törvény más görbét jár be.

**Részletek:**

- **Ellentétes azimutok:**
  - A középpont |g| = 1,1e-17, mert `sin(π)` float-ban nem 0. A jelentés kanonikus: a
    dőlés 6,2e-16°, az azimut 0.
  - Pontosan ellentétes lejtésnél (`g1 = −g0`) a középpont bitre `(0, 0)`.
  - A dőléstörvény hibája 1,8e-15°.
  - A normálisvektor 0,45…0,55 között egyenletes lépésekkel folytonos.
- **359° → 1°:** a pálya legnagyobb azimut-eltérése 0°-tól 1,0°; soha nem megy a hosszú
  úton.
- **Majdnem egybeeső eset:**
  - Az arccos-referencia itt 0-t ad, mert kerekítésen veszít.
  - A kis szögű referencia `√(dθ² + sin²θ·dφ²)` = 1,9513374e-12 rad.
  - Az eltérés 1,2e-16 rad, a bemeneti float normálisok kerekítési szintjén.
  - A főkörsík ennél nem definiált (`sin Ω ≈ 2e-12`), ezért a mérőszám nincs megadva.

### Sebességtörvény: lejtés-lineáris, SLERP és nlerp (`α(u)`, rad)

| Eset | u | Lejtés-lineáris | SLERP `u·Ω` | nlerp |
|---|---:|---:|---:|---:|
| vízszintes → 25° | 0,25 / 0,5 / 0,75 | 0,116053 / 0,229062 / 0,336435 | 0,109083 / 0,218166 / 0,327249 | 0,107770 / 0,218166 / 0,328563 |
| merőleges 40° | 0,25 / 0,5 / 0,75 | 0,222025 / 0,471833 / 0,721640 | 0,235916 / 0,471833 / 0,707749 | 0,222025 / 0,471833 / 0,721640 |
| vegyes 30° → 12° | 0,25 / 0,5 / 0,75 | 0,143958 / 0,305257 / 0,477643 | 0,162897 / 0,325793 / 0,488690 | 0,158457 / 0,325793 / 0,493129 |

- **Azonos dőlésű végpontoknál** a lejtés-lineáris és az nlerp egybeesik, mert a súlyok
  ugyanazzal az `n_z`-vel skálázódnak. Szimmetrikus esetben a középpont egyezik a
  SLERP-pel.
- **Általános esetben** mindhárom törvény különbözik. A lejtés-lineáris szögsebessége
  nem állandó: a merőleges esetben `dα/du` a középen nagyobb, mint a végen. A centrális
  differencia ezt 1e-7 pontossággal adja vissza.

### Gépi leképezés, két profil

Ellenőrzés a végrehajtott `JOINT_LINEAR` szabályon:

- Az `FK(Z0 + u(Z1 − Z0))` normálisából számolt `g` és az `interpolate_slope(g0, g1, u)`
  közti eltérés.
- `Zᵢ = IK(h, θᵢ, φᵢ)`. Fúvóka/középpont: legacy 0 mm, `config-v1.2` −40 mm (a +7 mm-es
  Z-határon belül).

Ráta-ellenőrzés:

- `dq/du` M14 láncszabállyal, összevetve az `apply_local_target` centrális
  differenciáival a `g(u)` mentén.
- Rögzített `p = (10, −5, 2)` és fúvóka, `u ∈ {0,25; 0,5; 0,75}`, lépés 1e-3…1e-7.

| Profil | Végpontok (θ/φ) | JOINT_LINEAR vs lejtés-lineáris | Ráta: legrosszabb „legjobb lépés” hiba (mm/u) | max \|dq/du\| (mm/u) |
|---|---|---:|---:|---:|
| legacy | 8/20 → 8/200 (vízszintesen át) | 2,1e-17 | 7,0e-9 | 68,9 |
| legacy | 3/359 → 6/1 (körbefordulás) | 1,4e-17 | 3,2e-10 | 11,8 |
| legacy | 0/0 → 10/135 (0°-ról) | 4,2e-17 | 2,1e-9 | 40,5 |
| `config-v1.2` | 8/20 → 8/200 | 4,2e-17 | 4,5e-9 | 78,4 |
| `config-v1.2` | 3/359 → 6/1 | 2,8e-17 | 6,0e-10 | 12,3 |
| `config-v1.2` | 0/0 → 10/135 | 2,8e-17 | 1,4e-9 | 48,8 |

- A rátahiba lépésenként: csonkolás `∝ s²`, kerekítés `∝ 1/s`; a legjobb lépés kb.
  1e-4…1e-5.
- A vízszintesen áthaladó úton a pózalakú M14 degenerált volna. A `g`-alak és a
  láncszabály ott is regulárisan működik.
- Ez nem fizikai minősítés.

### Hibakezelés

| Eset | Kód |
|---|---|
| nulla normális | `ZERO_NORMAL` |
| vízszintes normális, lefelé néző normális, antipód pár | `UNSUPPORTED_HEMISPHERE` |
| NaN komponens; lejtés-túlcsordulás (`n_z = 1e-320`) | `INVALID_INPUT` |
| 35° > 30° `max_tilt_deg` | `OUT_OF_DOMAIN` |
| `u = −0,1`, `u = 1,1`; θ = 90° | `OUT_OF_DOMAIN` |
| `u = NaN` | `INVALID_INPUT` |

- **Visszafordítás:** `g(g1, g0, 1 − u)` és `g(g0, g1, u)` eltérése ≤ 1e-16.
- **Determinizmus:** két futás azonos, sha256 `c0b6902f…bdd6f8db`.
- **Aktív hívók:** egyetlen aktív modul sem hivatkozik a kernelre, a bekötés `PLANNED`.
- XYZ- és E-összehasonlításra nincs szükség, mert egyetlen hívó sem változott; a
  hash-ek ezt igazolják. Időmérés nincs.

## GATE-3 · Szűkített lezárás

### Tesztek

[test_orientation_interpolation.py](../../tests/test_orientation_interpolation.py), 9
teszt:

- **`ConversionTest` (1):** vízszintes és ferde helyzet; az élő M14-konvenció
  (`D·g = _tilt_offsets`, IK-normális → `g`) mindkét profilon.
- **`LawTest` (6):**
  - azonos normálisok és végpontok, visszafordítás;
  - vízszintes → ferde;
  - ellentétes azimutok a vízszintesen át;
  - 359° → 1°;
  - merőleges azimutok: főkör, sebességtörvény, SLERP/nlerp;
  - dőléskorlát, ~0° és majdnem egybeeső eset.
- **`ContractTest` (2):** érvénytelen bemenetek; gépi `JOINT_LINEAR` és M14-ráta mindkét
  profilon.

A fájl tartalmaz egy `ActiveOrientationInterpolationTests` burkolót a discovery-hez. A
feladat szerint duplikált burkolófutás nem volt.

| Parancs (a repó gyökeréből) | Eredmény | Kilépési kód |
|---|---|---|
| `.venv-dev/bin/python -B tests/test_orientation_interpolation.py -v` | 9 teszt, OK (0,26 s) | 0 |
| `.venv-dev/bin/python -B scripts/task_math_15.py evidence` | `evidence.json` megírva | 0 |
| `git diff --check` | tiszta. Az új fájlokban sorvégi szóköz: nincs. | 0 |

**Fejlesztés közbeni futások:**

- **Első futás, 1 hiba:** az elvárás `sin(π) = 0`-t feltételezett. A teszt két részre
  bomlott: pontos ellentét esetén bitre 0, 180°-os szögbemenetnél |g| ≤ 1e-16.
- **Második futás, 1 hiba:** a kanonikus dőlés 6,2e-16°, nem 0. Az elvárás `θ < 1e-9°`
  lett, `φ = 0`-val.

A kernelben közben csak egy túlcsordulási figyelmeztetést némítottam el; a viselkedés
változatlan. A táblázat a végleges forrás egyetlen futása.

### Elhalasztva (`NOT_RUN`, nem PASS)

- teljes motor-, gép-, ütközés-, tanuló-, GUI- és render-regresszió (az `M16`
  mérföldkőnél), az `M09` függő G3-mal együtt;
- a meglévő kinematikai és mozgás-tesztfájlok, mert élő forrás nem változott;
- a teszt-burkoló külön futtatása (nem kellett az importellenőrzéshez).

### Módosított és új fájlok

- **Új:**
  - `versions/v2.0.12/source/core/machine/orientation_interpolation.py`
  - `tests/test_orientation_interpolation.py`
  - `headless_results/task_math_15/` (`baseline_state.txt`, `evidence.json`)
- **Lecserélt váz:** `scripts/task_math_15.py` (a váz `TASK_STATUS = "Várakozik"` volt).
- **Frissítve:**
  - `docs/reports/TASK-MATH-15_REPORT.md`;
  - `docs/reports/logics/check.md` és `check1.md`, csak az M15 sorai, a mermaid osztály
    és a napló.

### Hash-ek (sha256)

Python 3.9.6, numpy 1.26.4, macOS (Darwin 21.6.0).

| Fájl | sha256 |
|---|---|
| `core/machine/orientation_interpolation.py` (új) | `6d0549a9fa06432da4931f9d05470b5d16527dd84c174a0aa75b005dd38da85c` |
| `tests/test_orientation_interpolation.py` (új) | `4e4c24209538fef1f3c4b4edd5b16bcc1874fff5d2ec293d1287d20cfa08e201` |
| `scripts/task_math_15.py` | `f171baca3f5456e290560fb23501d589ddadefc715f9ba91add05a8393a8dc7a` |
| `headless_results/task_math_15/evidence.json` | `56daea6fb2bd994be4fe5b05564b5b20dada05be6aa649d4147808af5a1f0981` |
| `headless_results/task_math_15/baseline_state.txt` | `4752088e0c1e33e6b83b1614faafda72aa8470433a463c5b686763e45c5f933d` |

## Feltevések, korlátok, nyitott kérdések

1. **Kétszabadságfokú normális.** Lemez-yaw nincs a modellben, teljes SO(3) nem
   állítható.
2. **A lejtés-lineáris út nem állandó szögsebességű.** Ahol egyenletes szögsebesség kell
   (később pl. előtolás), ott külön újraparaméterezés vagy SLERP kell, saját
   szerződéssel. Szögfelosztás nincs; az ehhez szükséges, egész intervallumra érvényes
   korlát `PLANNED`.
3. **Az elérhetőség külön kérdés.**
   - Az orientáció-pálya a dőléskorláton belül marad (`θ(u) ≤ max`).
   - Az aktuátor-, munkatér- és ütközés-elérhetőséget ez nem garantálja. A
     `JOINT_LINEAR` aktuátorhatáraira a `motion_5d` saját bizonyítása vonatkozik.
   - Rögzített lemezponttal és fúvókával a Z(u) nemlineáris, ezért a végpontokból
     semmi nem következik.
4. **A config világkerete `UNKNOWN_UNVERIFIED`.** A Z-datum belsőleg konzisztens, de a
   fizikai nullpont mérése hiányzik (`NOT_QUALIFIED`).
5. **Bekötési jelöltek.** Csak explicit, verziózott opt-inként jöhet szóba:
   - a densify nlerp helyett: azonos nyomvonal, más sebesség, ezért a mintavétel
     változna;
   - a polár `POSE_LINEAR` összehasonlító szabályok helyett.

   Az élő alapértelmezés változatlan.
6. **`M16`-feltételek az `M13`-ból** változatlanok: a körív libm-feltevése és a
   `CONDITIONAL` hívói korlát.

## Gráfállapot

- `M15` kernel szűkített `VERIFIED`, élő integráció `PLANNED`, nem `VERSIONED`.
  Frissítve: [check.md](logics/check.md), [check1.md](logics/check1.md).
- `M09` `PARTIAL`, G3 az `M16`-nál.
- `M10` opt-in.
- `M11B` `GEOMETRY_PRESERVING_V1`.
- `M12`, `M13`, `M14` önálló kernel.
- Fizikai állapot `NOT_QUALIFIED`.
- Nincs commit, tag, merge, push, G-kód, fizikai mozgás vagy profilváltozás. Az `M16`
  nem indult el.
