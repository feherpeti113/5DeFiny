# TASK-MATH-19 · Többrétegű anyaglerakás (nemsík rétegeken)

**Állapot:**

- A **kernel/modell részhalmaz** szűkítve `VERIFIED` (G0–G3, 2026-11-29).
- **Eredmény:** opt-in `NONPLANAR_DEPOSITION_V1` modell
  ([nonplanar_deposition.py](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py)).
  - Az M18 referencia-rétegeiből explicit, időrendi, többrétegű lerakási modellt készít.
  - A modell típusos rekordokból és bizonyítékból áll, nem végrehajtható kimenet.
  - Az STL, az M18-rétegek és a bemeneti pályák változatlanok.
- **`PLANNED` / `UNRESOLVED` marad:**
  - élő bekötés (PATH-BRIDGE / szeletelő);
  - felületi perimeter és infill;
  - folytonos átmenet a csomóvonalakon;
  - gépmozgás és fejütközés (M20);
  - `EXTRUSION-SYNC-01` és `PATH-REVALIDATE-01`.
- Nincs G-kód és gépmozgás. Nincs commit vagy tag, az állapot nem `VERSIONED`. A fizikai
  állapot `NOT_QUALIFIED`.
- Ez **modellszintű bizonyíték**: nem fizikai minősítés és nem gépi végrehajtás.

**Eredmény röviden:**

- **Rétegsáv, középvonal-távolság, normálvastagság:** a modell négy mennyiséget külön kezel.
  - `h_k`: a rétegsáv függőleges vastagsága s-ben.
  - A szomszédos rétegközepek távolsága: `(h_k + h_(k+1))/2`. Részleges sávnál eltér `h_k`-tól.
  - A foltonkénti síknormális-vastagság: `h_n = h_k/√(1+m²)`. Csak egy folton belül érvényes.
  - A legközelebbi felület távolsága (M18): völgy-csomó mellett nem a helyi képlet. Ezt
    ellenpéldával igazoltam.
- **Szál:** téglalap-prizma.
  - A középvonala a rétegsáv közepén van; a magassága a folt normálisa mentén `h_n`; a
    szélessége `w`.
  - A szál teteje és a TCP (fúvókacsúcs) explicit: TCP = tető + `tip_clearance` · n (a
    PATH-BRIDGE konvenciója).
- **Anyag:** M06 keresztmetszet `h = h_n`-nel; `V = A·L` a valódi 3D hosszal,
  `ΔE = V/A_filament`. Az utazás és az átmenet `ΔE = 0`.
  - A feladat példája: `h_n = 0,1788854382`, `V = 0,7155417528 mm³`. Az eltérés 7e-14.
- **Időrend:**
  - Egyetlen folytonos anyagtörténet van, a rétegek határán nincs visszaállítás.
  - Csak az elfogadott szál lesz anyag; a jelenlegi és a jövőbeli szál nem támaszt.
  - Négy ellenőrzés külön tengelyen fut, egyetlen címkébe nem vonom össze:
    - teljes alsólap-lefedés (alátámasztás);
    - rétegsávba és régióba illeszkedés;
    - anyagütközés;
    - TCP-behatolás.
- **Csomóvonal:** kötelező darabhatár, egyoldali normálisokkal. Az átmenet
  `TRANSITION_UNVALIDATED`, és az egész pálya elfogadását blokkolja. A csomóvonalat
  átlépő szál `UNRESOLVED`.
- **Valós STL (tórusz):** 218 szál.
  - Elfogadva 12: az 1. réteg sík sávja a tárgyasztalon.
  - Elutasítva 194, indokkal; `UNRESOLVED` 12.
  - 32 blokkolt átmenet; a terv állapota `PARTIAL`. Nincs kierőltetett PASS.

## GATE-0 · Audit és szerződés

### Kiinduló állapot

[state_pre.txt](../../headless_results/task_math_19/state_pre.txt) adatai:

- **HEAD és tag:** a HEAD `a964bdf` egyezik a `math-01-16` tag céljával (`2eb9d1e4…`).
- **`math-01-06`:** → `be68b55`. Az M01–M06 `VERSIONED` állapota változatlan.
- **Hash-kötött worktree-bizonyíték:** mind a 17 fájl **egyezik**.
  - M16B: 5 fájl.
  - M17: 4 fájl.
  - M18: 8 fájl. Ezek a modul, a teszt, a szkript, a `tests.log`, az `evidence.json`, a
    `regression.log`, a `regression_summary.json` és a `manifest_final`.
- **M18 nagy regresszió:** pipeline 177 / machine 325 / learning 133 OK, összesen 635, 0
  kihagyás, 0 hiba. **Csak a változatlan függőségekre** használom újra, nem futtattam újra.
- **Kizárások:** 52/52 hash egyezik. A `TASK-MATH-17/18/19_Codex.md` kizárva marad. A
  stage üres.
- **Manifest:** a kiinduló manifest az M18 `manifest_final` (`4a816c2c…`, hash-kötött).
  Az M19 utáni manifest ehhez képest:
  - két új fájl: a modul és a teszt;
  - egy módosított fájl: a `scripts/task_math_19.py` váz.
  - Minden más fájl bájtra azonos (225 fájl).

### A meglévő szerződések (audit)

Forrás: [audit.json](../../headless_results/task_math_19/audit.json). A 19
újrahasznosított/auditált modul változatlan a HEAD-hez képest, vagy M16B-hash-kötött.

| Fogyasztó / szerződés | Tényleges viselkedés | M19-döntés |
|---|---|---|
| `deposition_path.build_deposition_path` (PATH-BRIDGE) | VIS-03 `LayerSequence` + gépmotor; rétegenként **egy** `plane_normal`; a pontok a szál **tetején**; TCP = tető + `tip_clearance` · n; utazás `JOINT_LINEAR_5D`, E = 0 | Az M18-réteg foltonként más normálist ad, ezért **nem** kapja meg (nem tettetem egy-normálisúnak) |
| `deposition_process.evaluate_deposition_segment` | csak `FlatSupport` (vízszintes téglalap); n ≠ (0,0,1) → `DIRECTIONAL_SUPPORT_UNPROVEN`; `V = w·h_közép·L` | Újrahasznosítva: `ProcessParams`-validálás, `FlatSupport`, `NUMERIC_MARGIN_MM`; a sík redukció független referenciája |
| `deposition_geometry` | `BeadSegment`: egyenes téglalap-prizma a tető-középvonal alatt, tetszőleges normálissal; `WorkpieceModel`: gépfejtestek (motor kell) | `BeadSegment`/`Box` újrahasznosítva; a fejtest-ellenőrzés gépi hatókör (M20) |
| `collision.MaterialSpatialIndex` (M16 referencia) | csak-hozzáfűzéses AABB-hash, a lekérdezés egy cellával bővít (nincs kimaradás) | Saját index, csak hozzáfűzés → megfelel az M16B szerződésének; `CollisionWorld`-cache nincs használva |
| M06 `extrusion_math` | `CrossSection`: `A`, `V = A·L`, `ΔE = V/A_fil`; `RECTANGULAR_V1` alap, `ROUNDED` opt-in (`0 < h ≤ w`) | Anyagszámítás `h = h_n`-nel |
| M18 `nonplanar_layers` | `SECTION_BOUNDARY` = a metszetrégió határa a rétegközép-felületen, **nem** nyomtatható perimeter; foltnormális szakaszonként; M01 függőleges sávütemezés; TCP/tető/szélesség nincs definiálva | Forrásgeometria; a kontúrt soha nem extrudálom közvetlenül |
| M10 `perimeter_offset` | XY-offset (Fraction-kernel); lejtős felületen az XY-offset nem felületi távolság | Csak konzervatív pályagenerátor az adapterben; az illeszkedést a modell külön ellenőrzi |
| M11B | `GEOMETRY_PRESERVING_V1`: nincs réteg-/modelleltolás a támasz javítására | Az M19 nem mozgat réteget vagy pályát |
| M12 / M13 / M14 / M15 | — | Az M12 nem kell (állandó integrandus); az M13 nincs használva (töröttvonal pályák); az M14 pont-Jacobi nem intervallumkorlát; az M15 csak csomó-ugrás diagnosztika |
| M17 | opt-in útvonal | nem használt, nem változott |

**Keretek és egységek:**

- **Modellkeret:** háló-mm, +Z fel; az STL változatlan.
- **Lemezkeret:** a PATH-BRIDGE `ModelPlacement` csak eltolás, a normálisokat nem
  változtatja. Az M19 nem alkalmazza.
- **Világ- és q-keret:** gépi hatókör (M20).
- **Egységek:** mm, mm², mm³; az E mm szálhossz.
- **Gépprofil:** az M19 **nem használja** (nincs motor, nincs mozgás). A config-v1.2
  változatlan (`audit.json`).

**Élő importálók:**

- Az M19-et senki nem importálja.
- Az M18 egyetlen importálója az M19.
- Az M15-öt az M18 és az M19 használja, csak diagnosztikaként.

### A legkisebb támogatott részhalmaz

- **Forrás:** M18 `M01_MID_SLAB` sorozat. Explicit offsetek esetén nincs rétegsáv
  (`SLAB_UNDEFINED`).
- **Pálya:** explicit XY töröttvonal egy réteghez. A szakaszokat a csomóvonalaknál
  darabolom; egy darab egy folt egyenes szakasza.
- **Szál:** egy darab egy folt egy rétegsávjában, téglalap-prizmaként. Ennél többet nem
  állítok.
- **Elhalasztva** (`PLANNED` / `UNRESOLVED`):
  - felületi metrikájú perimeter és infill;
  - keskeny szigetek;
  - általános (nem profil) görbült mezők;
  - sima felület közelítésére vonatkozó szálállítás;
  - folytonos csomó-átmenet;
  - gépmozgás és elérhetőség;
  - fej- és fúvókatest-ütközés.
- **A 30°-os M18-korlát** geometriai mezőkorlát, **nem** gépi elérhetőség.

## GATE-1 · Korlátos lerakási modell

### Rétegsáv, középvonal-távolság, normálvastagság, legközelebbi távolság

A modell négy mennyiséget külön kezel:

1. **Rétegsáv-vastagság s-ben.** A határok `b_k = s_min + k·Δs` (k < K) és
   `b_K = s_max`. A `k`-adik rétegsáv `{b_k ≤ z − φ(u) ≤ b_(k+1)}`, vastagsága
   `h_k = b_(k+1) − b_k`.
   - A szomszédos sávok egyetlen float-határon osztoznak (bitre ellenőrizve).
   - Az M18 offset (`s_min` + M01-közép) bitre egyezik a rétegsáv-tábla középpontjával.
2. **Középvonal-távolság:** `s_(k+1) − s_k = (h_k + h_(k+1))/2`. Részleges utolsó sávnál
   eltér `h_k`-tól.
3. **Síknormális-vastagság** az `j`-edik folton belül: a két sávhatár párhuzamos sík,
   a távolságuk `h_n = h_k/√(1+m_j²)`. **Csak** akkor érvényes, ha a teljes szerkezet
   egy foltban marad.
4. **Legközelebbi felület távolsága** (`dist(p, S_(k+1))`, M18): más mennyiség.
   Völgy-csomó mellett nagyobb a helyi képletnél (G2 ellenpélda).

A **tényleges anyagi alátámasztás** ezek egyike sem: külön, időrendi lefedési teszt.

### Szál, tető, TCP, keret

- **Darab, emelés:** a `j`-edik folt, `k`-adik rétegsáv egy darabja egzaktul a
  rétegközép-felületre kerül: `c = (x, y, φ_j(u) + s_k)`. Ez egyenes szakasz, mert a folt
  sík. Az XY bemenet bitre megmarad (tesztelve).
- **Helyi keret:**
  - `t = (c1 − c0)/L` (L a valódi 3D hossz);
  - `n = n_j` (egyoldali foltnormális);
  - `b = n × t` (a folt síkjában).
- **Prizma:** `{c(λ) + β b + ν n : |β| ≤ w/2, ν ∈ [ν_lo, ν_hi]}`.
  - `ν_lo = (b_k − s_k)/√(1+m²)` és `ν_hi = (b_(k+1) − s_k)/√(1+m²)`.
  - Az alsó lap a `σ = b_k`, a felső lap a `σ = b_(k+1)` síkon fekszik.
- **Pontok:** a szál középvonala `c` (a rétegsáv közepe); a teteje `c + ν_hi n`;
  a TCP `tető + tip_clearance · n`.
- **Újrahasznosítás:** a prizma a PATH-BRIDGE `BeadSegment` (tető, normális, szélesség,
  magasság).
- **Lemezkeret:** a PATH-BRIDGE csak eltolásos elhelyezése a pontokat eltolja, a
  `t, b, n` irányokat nem. Lemezkeret-rekordot az M19 nem ad.

### Ellenőrzések (külön tengelyeken)

| Tengely | Szabály | Bizonyítási szint |
|---|---|---|
| `slab` | mind a 8 prizmacsúcs a zárt foltsávban (± 1e-9 mm) ⇒ a prizma a `k`-adik rétegsávban van | **bizonyított**: a sávban φ = φ_j, így `σ = s_k + ν√(1+m²) ∈ [b_k, b_(k+1)]`; különben `KNOT_CROSSING_UNRESOLVED` |
| `region` | a deklarált rétegrégió (az M18-metszet XY-régiója × a `k`-adik rétegsáv, a planáris szeletelő 2,5D konvenciója s-ben) tartalmazza a prizmát | **bizonyított**: ha egy metszetél metszi a margóval szűkített XY-burkot → `REGION_BOUNDARY_CROSSES_BEAD` (az él külső oldalán lévő pontok a szálban vannak); különben a burok súlypontjának páros–páratlan tesztje. Az STL rétegsávon belüli 3D eltérése (lépcső) **nincs** kiértékelve |
| `material` | 15 tengelyes SAT minden lekötött korábbi szállal (M16 index, nincs kimaradás) | belső átfedés > margó → `MATERIAL_CONFLICT`; érintkezés megengedett; a közvetlen láncszomszéd (közös csatlakozás) mentesítve, és ez jelentve |
| `support` | `FULL_BOTTOM_FACE_COVER_V1`: az alsó lapot az azonos síkú (azonos folt, felső szint `b_k`) **lekötött** korábbi szálak felső lapjai és a deklarált vízszintes alapok fedik | egzakt konvex kivonás XY-ban (a sík affin képe): nincs margónál szélesebb maradék → `SUPPORTED`; ellenőrzött tanúponttal → `PARTIAL_SUPPORT` (lefedett hányad); egyéb → `UNRESOLVED` |
| `tip` | a TCP-szakasz a lekötött anyaggal és az alapokkal szemben | margónál mélyebben belül → `TIP_PENETRATION` (tiltott); határérintés vagy nulla clearance → `DEPOSITION_CONTACT` (szándékos, megengedett); különben `TIP_CLEAR`. Fúvóka-/fejtest: `NOT_EVALUATED` |
| `cross_section` | M06 `CrossSection(h = h_n)` | tartományhiba (`ROUNDED`, `h > w`) → `UNRESOLVED` |

**Alátámasztás jelölt nélkül:**

- **0. réteg, lejtős folt:** `NONPLANAR_FIRST_LAYER`, `UNRESOLVED`. Sík asztal legfeljebb
  egy vonalon támaszt, ezért nemsík első réteg nem támaszkodik automatikusan.
- **Nincs deklarált asztal:** `NO_DECLARED_BED`, `UNRESOLVED`.
- **1. rétegtől:** `NO_PRIOR_MATERIAL_BELOW`, `REJECTED`.
- **Asztal alá nyúló alsó lap:** `BASE_PENETRATION`.

### Időrend, anyag, E

- **Egy anyagtörténet:** a deklarált korábbi anyag, majd az elfogadott tervszálak.
  - A rétegek határán nincs visszaállítás.
  - A jelenlegi és a jövőbeli szál soha nem támaszt.
  - Elutasított vagy `UNRESOLVED` szál nem lesz anyag.
- **Halmozott E:** csak az `ACCEPTED` szál növeli. A tervezett `ΔE` minden szálnál
  jelentve van.
- **Utazás és átmenet:** `ΔE = 0`. Az utazás mozgása és ütközése `NOT_EVALUATED` (M20).
- **Csökkenő rétegsorrend:** `LAYER_ORDER_DECREASES` jelzést kap, és blokkolja a
  `MODEL_ACCEPTED` állapotot.
- **Rekordok:** a szakasz tulajdonlása (`path_id`, darab, szakasz, réteg, folt,
  `operation_id`) és a lekötött anyaglista is rögzítve van.
- **Terv-állapot:**
  - `MODEL_ACCEPTED` csak akkor, ha minden szál elfogadott, nincs átmenet és nincs
    sorrendsértés;
  - különben `PARTIAL` vagy `UNRESOLVED`.
  - `PRINTABLE`, `SAFE` és hasonló címke tiltott.
- **Anyagszámítás:** egyenes, állandó keresztmetszetű darabon `V = A·L` egzakt, az M12
  nincs használva. A szálak térfogatösszege nem az unió térfogata; a sarkoknál a
  téglalapos csatlakozás átfed, ezt az M06 is rögzíti.

### Csomóvonalak

- **Kötelező darabhatár:** a vágópont `p + t(q − p)`.
- **Egyoldali normális:** minden darabnak a saját foltja normálisa jut.
- **Foltváltás** a láncban (és zárt gyűrű záró pontján) `KNOT_TRANSITION` rekordot kap:
  `UNRESOLVED`, `TRANSITION_UNVALIDATED`, `ΔE = 0`. A normálugrás szöge M15-diagnosztika.
- **Nincs** csendes simítás, emelés, forgatás vagy utazás.
- **Knot-vonalon fekvő pálya:** `PATH_ON_KNOT_LINE`, mert nincs egyoldali folt.
- **Csomót átlépő prizma:** `KNOT_CROSSING_UNRESOLVED`. Nem extrudálok véges szögű
  normálugráson át.

### Azonosság és költségvetés

- **`plan_id`:** `'npd-'` + M03 `context_sha256`. Lefedi:
  - a mezőt és a sorozatot (háló, ütemezés, tűrések);
  - a folyamatot és a policyt (M06-modell, szabályok, margó, költségvetés);
  - a pályákat, a deklarált korábbi anyagot és az alapokat (egzakt float).
- **`content_sha256`:** az identitás és a műveletrekordok hash-e.
- **Költségvetés:** a műveletszám túllépése `BUDGET_EXHAUSTED` elutasítást ad. A
  támaszdarab- és jelöltszám túllépése az adott műveletet `UNRESOLVED` állapotba teszi.
- **Elutasítási kódok:** `INVALID_INPUT`, `INVALID_PROCESS`, `PROCESS_SPACING_MISMATCH`,
  `INVALID_PARAMETER`, `SLAB_UNDEFINED`, `SLAB_SCHEDULE_MISMATCH`,
  `MODEL_IDENTITY_MISMATCH`, `INVALID_PRIOR`, `BUDGET_EXHAUSTED`.

### Valós STL adapter (opt-in)

- **Függvény:** `section_inset_paths`. Az M10 a metszetrégiót
  `r_k = √((w/2)² + (h_k/2)²)`-vel szűkíti.
- **Miért ez a sugár:** minden prizmapont legfeljebb `r_k` XY-távolságra van a saját
  középvonal-szakaszától (a vetítés 1-Lipschitz, `|β b + ν n| ≤ r_k`).
- **Szerepe:** csak pályajavaslat, nem perimeter-állítás. Az illeszkedést a modell
  függetlenül ellenőrzi.

## GATE-2 · Minimális bizonyíték

Forrás: [evidence.json](../../headless_results/task_math_19/evidence.json) és a tesztek.
Minden elvárt érték zárt alakú, vagy független referenciakódból származik.

### Rétegsáv-tábla, részleges utolsó sáv

Fixture: `20×20×1` doboz, sík mező, `Δs = 0,3`.

| k | `h_k` | középpont | középvonal-távolság a következőig |
|---|---|---|---|
| 0 | 0,3 | 0,15 | 0,3 |
| 1 | 0,3 | 0,45 | 0,3 |
| 2 | 0,3 | 0,75 | **0,2** (= (0,3 + 0,1)/2) |
| 3 | **0,1** | 0,95 | — |

- A határok bitre közösek.
- A 0,2-es középvonal-távolság sem a 0,1-es, sem a 0,3-as vastagsággal nem egyezik.

### Döntött rétegsáv, a feladat példája

Fixture: `30×30×4` doboz, egyfoltos lejtés 0,5, `Δs = 0,2`, 42. réteg.

| Mennyiség | Modell | Analitikus |
|---|---|---|
| `h_n` | 0,17888543819998254 | 0,1788854382 (= 0,2/√1,25) |
| `V` (w = 0,4, L = 10) | 0,7155417527999302 mm³ | 0,7155417528 mm³ |
| `ΔE` | 0,2974876916159946 mm | 0,7155417528 / (π·0,875²) |
| normális | (−0,4472, 0, 0,8944) | (−0,5, 0, 1)/√1,25 |

- Az eltérés `V`-ben 7,0e-14, `h_n`-ben 1,7e-14. Ez a `h_k` kerekítéséből jön
  (0,1999999999999993).
- **Pontok:** a középvonal z-je `0,5·x + s_k`; a tető a `σ = b_(k+1)` síkon van; a
  `TCP − tető` pontosan `0,1·n`; a `tető − közép = (h_n/2)·n`.
- **Emelkedő irányú darab:** XY-hossza 4, 3D hossza `4·√1,25 = 4,4721`.
  - A térfogat a 3D hosszal számol: 0,32 = 0,4 · (0,2/√1,25) · 4√1,25.

### Sík redukció (azonos reprezentáció és policy)

Sík mező, 0. réteg, asztal z = 0, clearance 0,05.

| Mennyiség | M19 | PATH-BRIDGE `evaluate_deposition_segment` | zárt alak |
|---|---|---|---|
| `V` | 0,8000000000000002 | 0,8000000000000002 (`ESTIMATED`) | 0,8 |
| `ΔE` | 0,3326013504614303 | 0,33260135046143036 | 0,8/A_fil |
| TCP − asztal | 0,25 | tervezett magasság 0,2 + 0,05 (az intervallum ±1e-9 margóval) | 0,25 |

- A relatív eltérés `V`-ben 0, `E`-ben 1,7e-16.
- Az eltérés oka a kiértékelési sorrend: M06 `L·w·h/A_f`, illetve PATH-BRIDGE
  `w·h_közép·L`. Bitazonosságot **nem** állítok.

### Kétrétegű anyagtörténet

Fixture: sík doboz, explicit asztal (`FlatSupport` z = 0), w = 0,4.

| Eset | Eredmény | Független elvárás |
|---|---|---|
| Igazított 3 réteg (l0, l1, l2) | mind `ACCEPTED`, támasz BASE → BEAD → BEAD, E = 3 · 0,3326 | `3·w·h·L/A_fil`, nincs visszaállítás a határokon |
| Túlnyúlás (+0,25 mm) | `PARTIAL_SUPPORT`, lefedett 0,375 | `(0,4 − 0,25)/0,4` |
| Hézag (nincs alatta anyag) | `NO_PRIOR_MATERIAL_BELOW` | — |
| Rossz sorrend (felső előbb) | felső `REJECTED` (a később jövő alsó nem támaszt), alsó `ACCEPTED` + `LAYER_ORDER_DECREASES`; 1 lekötött szál | nincs jövőbeli támasz |
| Deklarált korábbi szál **fölötte**, clearance 0,05 | `TIP_PENETRATION` (tanú z = 0,25 a felső szál belsejében); az anyagteszt `NO_INTERIOR_OVERLAP` (csak érintkezés) | tiltott behatolás ≠ anyagátfedés |
| clearance 0 | `DEPOSITION_CONTACT`, saját szál teteje | szándékos érintkezés, nem ütközés |
| Ugyanaz a vonal kétszer | `MATERIAL_CONFLICT` | — |
| L alakú sarok | mindkét darab `ACCEPTED`; a sarokátfedés mentesítve és jelentve; a második TCP a csatlakozásnál érinti az elsőt | — |
| Döntött első réteg, asztal z = −1 | `NONPLANAR_FIRST_LAYER` (`UNRESOLVED`), min. hézag 0,43 mm | lejtős alsó lap ≠ sík asztal |
| Döntött első réteg, asztal z = 0 | `BASE_PENETRATION` (0,39 mm) | `z = 0,5 x − 7,5` az asztal alá ér |
| Nincs asztal | `NO_DECLARED_BED` (`UNRESOLVED`) | — |
| Döntött: **normális** rakás (XY-eltolás `(s_(k+1) − s_k)/sec · n_xy` = −0,08 mm) | `ACCEPTED`, `FULL_COVER_WITHIN_MARGIN` | a felső lap = alsó lap |
| Döntött: **függőleges** rakás (ugyanaz az XY) | `PARTIAL_SUPPORT`, fedetlen 0,22360679774998005 | `c_k · sin θ / w` = 0,22360679774998019 |

A döntött eset fontos tanulsága: a **függőleges** egymásra rakás lejtőn
`Δs·sin θ`-val elcsúsztatja a támaszlapot. Ugyanaz az XY lejtőn **nem** igazított pálya.

### Csomó melletti távolság (ellenpélda)

Fixture: völgyprofil, lejtés ±0,5, csomó u = 0, `Δs = 0,4`. A helyi képlet
`Δs·cos θ = 0,3577708764`. A képlet `δ ≥ Δs·sin θ·cos θ = 0,16` esetén érvényes.

| δ | M18 egzakt | analitikus (`√(δ² + (Δs − mδ)²)`, ill. `Δs·cos θ`) | helyi képlet |
|---|---|---|---|
| 0 | **0,4** | 0,4 | 0,3578 |
| 0,04 | **0,382099** | 0,382099 | 0,3578 |
| 0,12 | **0,360555** | 0,360555 | 0,3578 |
| 0,16 | 0,357771 | 0,357771 | 0,3578 |
| 0,5 / 2,0 | 0,357771 | 0,357771 | 0,3578 |

Gerinc-csomónál a helyi képlet érvényes marad (teszt).

### Kétfoltos M18 fixture (gerinc)

Fixture: gerinc, lejtés +0,5 / −0,5, csomó x = 0; doboz `30×30×4`, `Δs = 0,2`; a 20.
réteg deklarált korábbi anyag, a 21. réteg a terv.

- **Bal és jobb folt:** mindkét normálisan rakott szál `ACCEPTED`.
  - A bal (0. folt) normálisa `(−0,5, 0, 1)/√1,25`, a jobb (1. folt) normálisa
    `(0,5, 0, 1)/√1,25`. Ez egyoldali normális.
- **Csomót keresztező pálya:** két darabra esik.
  - A vágópont `x = 0,0` egzaktul; a kötelező csomópont megmarad.
  - Mindkét darab `KNOT_CROSSING_UNRESOLVED`.
  - Ezen a rétegen a csomó környéke a dobozon kívül esik, ezért a régióteszt és a
    támaszteszt is elutasít; ez is jelentve van.
- **Átmenet:** 1 `KNOT_TRANSITION`.
  - `UNRESOLVED` / `TRANSITION_UNVALIDATED`.
  - A normálugrás 53,13010235415598°; az analitikus `2·atan 0,5` = 53,13010235415599°.
  - `ΔE = 0`.
- **Terv:** `PARTIAL`.
- **Zárt gyűrű, amely csomóponton kezdődik:** mindkét foltváltás rögzítve, a záró pontot
  is beleértve.
- **Csomóvonalon fekvő pálya:** `PATH_ON_KNOT_LINE`.

### Elutasítások, költségvetés, determinizmus

- **Elutasítások:**

  | Eset | Kód |
  |---|---|
  | NaN pont | `INVALID_INPUT` |
  | nulla hosszú szakasz | `INVALID_INPUT` |
  | rossz rétegindex | `INVALID_INPUT` |
  | duplikált pálya | `INVALID_INPUT` |
  | hiányzó folyamatérték | `INVALID_PROCESS` |
  | végtelen clearance | `INVALID_PROCESS` |
  | `layer_height ≠ Δs` | `PROCESS_SPACING_MISMATCH` |
  | NaN margó | `INVALID_PARAMETER` |
  | explicit offsetek | `SLAB_UNDEFINED` |
  | másik háló | `MODEL_IDENTITY_MISMATCH` |
  | `max_operations = 1` | `BUDGET_EXHAUSTED` |

  A `max_support_pieces = 1` beállítás a műveletet `UNRESOLVED` / `BUDGET_EXHAUSTED`
  állapotba teszi (2 maradékdarab).
- **Determinizmus:**
  - Két futás: azonos `plan_id` és `content_sha256`.
  - Permutált háromszögsorrend: azonos műveletek (geometria, állapot, E). A `plan_id`
    eltér, mert a reprezentáció-hash más; ez szándékos.
  - A hálótömbök bitre változatlanok.
  - A középvonal XY-ja bitre a bemenet.

### Valós STL: `demo_torus.stl` (opt-in adapter)

**Bemenet:**

- **Mező:** kupola. A sík sáv `|x| ≤ 4`, kifelé 0,3-as lejtéssel (16,7°).
- **Sorozat:** `Δs = 0,4`, 89 réteg, mind `VALID`.
- **Ablak:** a 0–3. réteg.
- **Pályák:** M10-szűkítés 0,2828 mm-rel, 8 zárt gyűrű.
- **Asztal:** `FlatSupport` a `z_min` síkon.

| Réteg | Elfogadva | Elutasítva / `UNRESOLVED` (indok) |
|---|---|---|
| 0 | **12** (1. folt = sík sáv, támasz: asztal) | 12 `UNRESOLVED` (csomóátlépés); 12 `REJECTED` (csomóátlépés + asztal alá nyúlik) |
| 1 | 0 | 14 asztal alá nyúlik; 16 nincs alatta anyag; 22 csomóátlépés + nincs alatta anyag |
| 2 | 0 | 12 asztal alá nyúlik; 24 nincs alatta anyag; 24 csomóátlépés + nincs alatta anyag |
| 3 | 0 | 12 asztal alá nyúlik; 40 nincs alatta anyag; 18 csomóátlépés + nincs alatta anyag |

**Összesítés:**

- 218 szál: 12 `ACCEPTED`, 194 `REJECTED`, 12 `UNRESOLVED`.
- 32 blokkolt átmenet, 7 utazás (`ΔE = 0`).
- Terv: `PARTIAL`.
- Lekötött mennyiség: E = 2,0296 mm, V = 4,8819 mm³.
- Régió: mind a 218 szál `CONTAINED`, a szűkítés tehát működik. Az elutasítás oka a
  rétegsáv, az alátámasztás és a csomó.

**Ellenőrzések:**

- Mind a 12 elfogadott szál a 0. réteg sík foltján van, az asztal támasztja.
- `V = w · 0,4 · L` független újraszámolással: eltérés 0,0.
- Független pont-a-poligonban mintavétel: a szál alapja a metszetben van.
- A STL SHA-256 előtte és utána `de01ad2f…`; a hálóreprezentáció változatlan.
- Ismételt kiértékelés: azonos tartalom-hash.
- Idő: betöltés + M18 3,4 s, M10 0,36 s, kiértékelés 0,64 s. Max RSS 49,5 MB (kis
  mérés, nem benchmark).

**Értelmezés:**

- A kupola alakú mező lejtős részei a tórusz alsó rétegeinél az asztal alá nyúlnak.
- Az 1–3. réteg gyűrűi más sugáron futnak, mint az alattuk lévők, ezért nincs alattuk
  anyag.
- A csomót keresztező gyűrűszakaszok `UNRESOLVED` állapotúak.
- Teljes pálya-PASS nincs, és nem is erőltetem.

## GATE-3 · Szűkített lezárás

### Tesztválasztás

- **Változott:**
  - új: a [nonplanar_deposition.py](../../versions/v2.0.12/source/core/slicing/nonplanar_deposition.py)
    modul és a [test_nonplanar_deposition.py](../../tests/test_nonplanar_deposition.py)
    teszt;
  - a vázból kész: a [task_math_19.py](../../scripts/task_math_19.py) szkript.
- **Változatlan:** minden meglévő forrás- és tesztfájl bájtra azonos az M18
  `manifest_final`-lal (225 fájl, csak a fenti 3 eltérés). Az M19-et semmi nem importálja.
- **Érintett meglévő teszt:** **nincs**. A felhasznált függőségek változatlanok, rájuk az
  M18 nagy regressziója (635 felső szintű teszt) érvényes.

### Futtatás

[tests.log](../../headless_results/task_math_19/tests.log), egyszer, a végleges forráson.

| Parancs | Eredmény |
|---|---|
| `.venv-dev/bin/python -B -m unittest discover -s tests -p test_nonplanar_deposition.py -v` (repo gyökér; a pipeline-csomag discovery-konvenciója) | 1 burkoló `ok`. A gyermekfolyamatban **21** teszt futott; a várt szám = 21 > 0 (a burkoló ellenőrzi). Kilépés 0, 8 s |

A gyermekteszt-lista statikusan, futtatás nélkül:

| Osztály | Tesztek |
|---|---|
| `SlabThicknessTest` | 4 |
| `AnalyticBeadTest` | 4 |
| `HistoryTest` | 6 |
| `KnotFixtureTest` | 3 |
| `InputBudgetDeterminismTest` | 3 |
| `RealStlTest` | 1 |

A fejlesztés közbeni futások nem bizonyítékok.

### Elhalasztva (`NOT_RUN`, nem PASS)

- **Teljes motor-regresszió** (pipeline / machine / learning): az M20 mérföldkőnél. Az új
  burkolót a pipeline-discovery ott fogja futtatni.
- **GUI / render:** nem érintett.
- **Régi benchmarkok** és nagy benchmark: nem futottak.
- **`git diff --check`:** kilépés 0. Az új fájlokban nincs sorvégi szóköz, és nincs 100
  karakternél hosszabb sor.

## Hash-ek (SHA-256)

| Fájl | SHA-256 |
|---|---|
| `versions/v2.0.12/source/core/slicing/nonplanar_deposition.py` | `a7d41eeeb253c9b29d20fbe1e0515705c491eb536f1e23894ca7d2e0034efa4c` |
| `tests/test_nonplanar_deposition.py` | `b4e17510eb08bcf3c2fef9b9d6028bb29688dcdb29aa931175bda132354d76e9` |
| `scripts/task_math_19.py` | `fcbc4ed6b006e77be305416ebf31f762b98309fcb25878674938004ed7f965d5` |
| `headless_results/task_math_19/state_pre.txt` | `c9186958a18597e28c485a66ea48f3f3779874120586f8a115834e27a52d4999` |
| `headless_results/task_math_19/audit.json` | `6cbb2be7057018d4eb2d58e394b6b4c39f77b2a61d71e14cbe36aecea0899303` |
| `headless_results/task_math_19/evidence.json` | `f71647f0bad94cb79dbddc995b31eee394575ce3a0d0bd88172b5b623833d71d` |
| `headless_results/task_math_19/tests.log` | `c661b58b7dbf2dd8aaae3923bc92ac2ddb5dfc2f6a935d902fb97b89b9a5059e` |
| `headless_results/task_math_19/manifest_post.txt` = `manifest_final.txt` | `e056f5085a8fab3dc764cc097a2f2b6e4f95a1ddcb428e4187d3e78f20a239e0` |
| `demo_torus.stl` (változatlan) | `de01ad2f…` |

## Korlátok és kockázatok

- **Csak explicit pályák.**
  - Felületi metrikájú perimeter és infill nincs.
  - Az adapter M10 XY-szűkítése csak konzervatív javaslat, nem perimeter.
  - Keskeny szigetek: `PLANNED`.
- **Deklarált régió = metszet × rétegsáv (2,5D s-ben).** Az STL rétegsávon belüli 3D
  eltérését (lépcső) nem értékelem ki.
- **Alátámasztás = teljes alsólap-lefedés az azonos síkban.**
  - Ez geometriai modellkritérium: nem tapadás, nem fizikai áthidalás, és nem
    részleges-túlnyúlás tolerancia.
  - Csak szálak és vízszintes alapok támasztanak; más anyagreprezentáció nincs.
  - A deklarált alap csak felület, nem tömör test.
- **Numerikus margó:** 1e-9 mm (a PATH-BRIDGE `NUMERIC_MARGIN_MM`-je). A „lefedve” és
  „benne van” állítás ezen belül érvényes; a jelentések ezt jelölik.
- **Csomók:** az átmenet mindig `UNVALIDATED`, a csomó melletti szálak `UNRESOLVED`. Egyenlő
  lejtésű szomszédos foltok esetén is így van (konzervatív).
- **TCP:** csak a fúvókacsúcs pontját vizsgálom. A fúvóka- és fejtest, a gép és az utazás
  ütközése `NOT_EVALUATED` (M20). A `DEPOSITION_CONTACT` nem bizonyítja, hogy a fúvókatest
  szabad.
- **Anyag:** M06 téglalap (alapból) a `h_n`-nel; nem fizikailag kalibrált. Az
  `EXTRUSION-SYNC-01` és a `PATH-REVALIDATE-01` nyitott.
- **Élő bekötés `PLANNED`.** A PATH-BRIDGE API planáris (rétegenként egy normális); nemsík
  réteget nem adok neki. A GEOM_BOUND_V2 / `motion_5d_bound`, a profil, az M16B
  javítások és az M17 változatlan.

## M20 előfeltételei (ebből a feladatból)

1. **Folytonos átmenet a csomóvonalon:** pozíció, orientáció, clearance és lerakás együtt.
   Ma minden átmenet `TRANSITION_UNVALIDATED`.
2. **Gépi végrehajtás:** a lerakási rekordokhoz időparaméterezett, tanúsított
   `JOINT_LINEAR_5D` (vagy más) mozgás kell; a TCP–tető–normális kapcsolat ehhez adott.
3. **Fej- és fúvókatest-ütközés:** a lekötött szálakkal (`WorkpieceModel` / M16 index),
   utazáskor és lerakáskor egyaránt.
4. **Élő pályaforrás:** felületi metrikájú perimeter/infill, vagy egy jóváhagyott adapter
   a PATH-BRIDGE-hez szakaszonkénti normálissal.
5. **Teljes motor-regresszió** az M20 mérföldkőnél; az új burkoló már a pipeline-discoveryben
   van.

## Későbbi checkpointra szánt fájlok (M16B + M17 + M18 + M19)

| Csoport | Fájlok |
|---|---|
| Forrás | `versions/v2.0.12/source/core/machine/collision.py` (M), `core/machine/path_point_evaluator.py` (M), `core/learning/global_route.py` (új), `core/slicing/nonplanar_layers.py` (új), `core/slicing/nonplanar_deposition.py` (új) |
| Teszt | `tests/test_evaluator_hygiene.py`, `tests/test_global_route.py`, `tests/test_nonplanar_layers.py`, `tests/test_nonplanar_deposition.py` (mind új) |
| Szkript | `scripts/task_math_16b.py` (új), `scripts/task_math_17.py` (M), `scripts/task_math_18.py` (M), `scripts/task_math_19.py` (M, a váz helyett) |
| Riport | `docs/reports/TASK-MATH-16B_REPORT.md` (új), `docs/reports/TASK-MATH-17_REPORT.md` (M), `docs/reports/TASK-MATH-18_REPORT.md` (M), `docs/reports/TASK-MATH-19_REPORT.md` (M) |
| Gráf | `docs/reports/logics/check.md`, `check1.md` (M) |
| Bizonyíték | `headless_results/task_math_16b/` (3 fájl), `headless_results/task_math_17/` (5 fájl + `models/demo_four_towers.stl`), `headless_results/task_math_18/` (10 fájl), `headless_results/task_math_19/` (6 fájl) |
| Kizárva | `TASK-MATH-17_Codex.md`, `TASK-MATH-18_Codex.md`, `TASK-MATH-19_Codex.md` és a korábbi 52 kizárás |
