# TASK-MATH-18 · Görbült (nemsík) rétegek

**Állapot:**

- Szűkített `VERIFIED` (G0–G3, 2026-11-29).
- **Eredmény:** opt-in `NONPLANAR_HEIGHT_FIELD_V1` kernel
  ([nonplanar_layers.py](../../versions/v2.0.12/source/core/slicing/nonplanar_layers.py)):
  determinisztikus, valódi nemsík referencia-rétegsorozat a **változatlan** STL-en,
  korlátos geometriával és explicit, foltonkénti normálisokkal.
- **Élő / alapértelmezett bekötés:** `PLANNED`. Semmi nem hívja alapból: a planáris
  szeletelő, a VIS-01/VIS-03, a SliceCache és a PATH-BRIDGE változatlan.
- Nincs G-kód, gépmozgás, anyag- vagy utazás-kibocsátás.
- Nincs commit és tag, nem `VERSIONED`. A fizikai állapot `NOT_QUALIFIED`.

**Eredmény röviden:**

- **Felületcsalád** (`PIECEWISE_AFFINE_PROFILE_FIELD_V1`): `z = φ(d·(x, y)) + s_k` a
  modellkeretben. A φ folytonos, darabonként affin profil explicit csomóvonalakkal.
  - A foltokon belül a réteg sík.
  - A csomóvonalon a normális **ugrik**: ezt jelentem, simítás nincs.
  - Egyetlen folt (`m = 1`) a sík/döntött sík: ez a VIS-03 S0/S1 analitikus redukciója.
- **Metszés:**
  - A háló lapjait a csomóvonalaknál előbb felosztja, a konvex darabokon egzakt lineáris
    metszést számol, élidentitás szerint láncol.
  - A topológiát az M02 validálja; az M05 a lyuk/sziget-tulajdonlást, az M07 a kanonikus
    sorrendet és kezdőpontot adja.
  - Minden érvénytelen, nem támogatott vagy költségvetést túllépő eset explicit
    `UNRESOLVED`/hiba.
- **Sima mező:** a parabola-profilt az M13 tanúsított húrinterpolánsa helyettesíti.
  - A felület függőleges eltérése **bizonyított** (`ε·√(1+L²)`).
  - A metszet eltérése függőleges lapokon bizonyított, máshol csak becslés (`CONDITIONAL`).
- **Valós STL** (`demo_torus.stl`, gerincmező, 0,4-es lejtő):
  - 41 réteg, mind `VALID`; ebből 24 nemsík, 9-ben lyuk van.
  - Felületi reziduum ≤ 7,1e-15 mm; 1,6 s, 56 MB RSS.
  - Az STL bájtra változatlan.

## GATE-0 · Audit és szerződés

### Kiinduló állapot

Bizonyíték: [state_pre.txt](../../headless_results/task_math_18/state_pre.txt),
[manifest_pre.txt](../../headless_results/task_math_18/manifest_pre.txt) (221 fájl).

| Ellenőrzés | Eredmény |
|---|---|
| HEAD = BASE = `math-01-16` cél | `a964bdf53374491d0c3baadadefc3285d404700e`, OK |
| `math-01-16` | annotált tag, objektum `2eb9d1e4…` |
| Ág, `VERSION` | `evolve-03`, `2.0.12` |
| Aktív importok | minden `core.*` modul a `versions/v2.0.12/source` alól töltődik (11 ellenőrizve) |
| M16B / M17 munkafa (külön, nem commitolt) | 12 hash-kötött fájl, mind egyezik a riportjaikkal |
| M16B ellenőrzések | a `tests.log` 6 blokkja: 8 új + 67 érintett = 75 teszt, mind OK; nem futtattam újra |
| M17 ellenőrzések | 9 teszt OK a saját `tests.log`-ban; nem futtattam újra |
| Kizárások | 52/52 hash egyezik, egyik sincs követve; a `TASK-MATH-17_Codex.md` és `TASK-MATH-18_Codex.md` utasításfájl, kizárva |
| Stage | üres |
| `math-01-06` | annotált tag (`c5edfaa3…`) → `be68b55`, a HEAD őse, a 6 MATH-01–06 riport a commitban van |

**Gráf-metaadat javítása:**

- A `math-01-06` ellenőrzése után az M01–M06 a gráfokban `VERSIONED` (`math-01-06` → `be68b55`).
- Az M07/M08 `PARTIAL` és a meglévő `PLANNED` állapotok változatlanok.

### A meglévő szerződések (audit)

Bizonyíték: [audit.json](../../headless_results/task_math_18/audit.json).
Minden újrahasznosított modul (21 fájl) bájtra egyezik a HEAD-del.

| Elem | Tényleges szerződés |
|---|---|
| Planáris szeletelő | Vízszintes síkok a rétegközépen (`z_min` + M01 középpont). M02 láncolás, M07 varrat, M05 infill, opcionális M10 inset, M11B: nincs eltolás. A pálya-Z a réteg **középsíkja**. |
| VIS-01 referenciasík | Egy sík: `n = (sin t cos φ, sin t sin φ, cos t)`, élidentitásos láncolás, legfeljebb 30° dőlés (`config-v1.2`). |
| VIS-03 S0/S1/S2 | S0 párhuzamos vízszintes, S1 párhuzamos döntött, S2 rétegenként más dőlés. **Minden réteg egyetlen sík, egyetlen normálissal.** |
| PATH-BRIDGE | VIS-03 `LayerSequence`-et fogyaszt, rétegenként **egy** `plane_normal`-lal. A pontok a szál **teteje**, a TCP = tető + `tip_clearance` a normális mentén. Modell → lemez: tiszta eltolás. |
| EVOLVE-03 / M17 | Csak S0 (planáris); az M17 opt-in. |
| M03 / M04 | Ábrázolás-, geometria- és kontextus-hash. A SliceCache V2 kulcsa csak `ReferencePlane`-biteket ismer, nemsík felületet nem tud leírni. |

**Fogalmi megkülönböztetés:**

- **Nemsík réteg:** a felületi normális egy rétegen **belül** változik; a metszet átlépi egy
  nem-affin magasságmező foltjainak határát.
- **Döntött sík réteg:** rétegenként egyetlen sík, akár döntve (S1, S2).
- **Görbe pálya:** görbe egy rétegfelületen (M13-spanok); a rétegfelületről nem mond semmit.

### A választott család és szerződés

- **Mező** (`PIECEWISE_AFFINE_PROFILE_FIELD_V1`):
  - csomópontok `u_0 < … < u_m`, értékek `Z_j`, `u = d·(x, y)`, `|d| = 1` (`1e-12` tűréssel);
  - `m_j = (Z_{j+1} − Z_j)/(u_{j+1} − u_j)`; legfeljebb 64 folt;
  - az első és az utolsó folt affin módon kiterjed, így a **tartomány az egész R²**;
  - a folthatárok a `u = u_j` (1 ≤ j < m) egyenesek.
- **Normális:** foltonként felfelé mutató egységvektor, `n_j = (−m_j d, 1)/√(1+m_j²)`. Az M15
  lejtésalakja `g_j = −∇φ`. A dőlés legfeljebb 30° + 1e-9° (VIS-01 / `config-v1.2`), különben
  `TILT_ABOVE_LIMIT`.
- **Rétegindex és ütemezés:**
  - `k = 0…K−1`, alulról felfelé.
  - Az alapértelmezett `M01_MID_SLAB`: a változatlan M01 `_planar_layers(s_min, s_max, Δs)`
    adja `s_k = s_min + középpont_k`-t.
  - A `h = z − φ` szélsőértékei a finomított csúcsokon vannak, mert `h` affin a darabokon.
  - A `EXPLICIT_OFFSETS` mód szigorúan növekvő eltolásokat fogad (VIS-03 reprodukció).
- **Távolság és vastagság:**
  - A `Δs` **függőleges** szintköz, nem normál rétegvastagság.
  - A normálvastagság `t_n(p) = dist(p, S_{k+1})`, a Lipschitz-gráf korlát szerint
    `Δ·cos θ_max ≤ t_n ≤ Δ`.
  - Folt belsejében `Δ·cos θ_j`, völgycsomóponton `Δ`.
  - Számítása egzakt (2D pont–töröttvonal távolság a `(u, z)` profilsíkban), a kontúrcsúcsokon.
    Ez minta, nem kontúrmenti minimum.
  - Állandó fizikai vastagságot **nem** állítok.
- **Nem metsződés:** `S_{k+1} = S_k + (s_{k+1} − s_k)·e_z`, ugyanannak a gráfnak a függőleges
  eltoltja, ezért **bizonyítottan** nem metszi `S_k`-t. A számolt pontokon rétegpáronként mérem.
- **Tűrések:**
  - Hegesztési tűrés `τ = max(1e-7·kiterjedés, 1e-8)` mm (a planáris szeletelő M02-tűrése).
  - Érintési sáv `0,1·τ`. Ez csak degeneráció-jelzés, geometriát nem tol el.
- **Azonosító:**
  - `layer_key`: séma `FIVEAXIS_NONPLANAR_LAYER_KEY_V1` + algoritmus + M03 hash + az irány,
    a csomópontok, az értékek, az eltolás és a tűrések egzakt float64 bitjei.
  - `sequence_id`: M03 `context_sha256` a mezővel, az ütemezéssel és a tűrésekkel.
  - A réteg `content_sha256` értéke csak a kibocsátott geometriát fedi.
  - Cache nincs (`PLANNED`); a SliceCache V2 érintetlen.
- **Degenerációk** (mind `UNRESOLVED`, geometria nélkül):
  - `COINCIDENT_FACE`, `TANGENT_POINT`, `TANGENT_EDGE`, `TANGENT_LOOP`;
  - `NONAFFINE_SIGN_PATTERN`, `OPEN_OR_BRANCHED`, `PATCH_CHANGE_OFF_KNOT`, `XY_COLLISION`;
  - `INVALID_CONTOUR_TOPOLOGY` (M02), `MANDATORY_CORNERS_COINCIDE`.
- **Elutasítások** (`NonplanarError`, státusz `UNRESOLVED`): `INVALID_FIELD`,
  `TILT_ABOVE_LIMIT`, `UNSUPPORTED_MESH` (nem zárt 2-sokaság), `REFINEMENT_INCONSISTENT`,
  `BUDGET_EXHAUSTED`, `INVALID_PARAMETER`, `DEGENERATE_EXTENT`, `APPROXIMATION_UNRESOLVED`.
- **Erőforrás-korlátok:** 2000 réteg (alapértelmezés; kemény korlát 5000), 2 000 000 finomított
  csúcs, 500 000 szakasz rétegenként.
- **Sima mező:** a `from_bezier_profile` az M13 `CERTIFIED_CHORD_SUBDIVISION_V1`-gyel
  (`BEZIER_HODOGRAPH`, egzakt racionális teszt) választja a csomópontokat.
  - Kétoldali korlát `ε`; ebből a függőleges korlát `ε·√(1+L²)`, ahol `L` az egzakt legnagyobb
    húrlejtés.
  - Csak `[u_0, u_m]`-en **bizonyított**.
  - A metszet eltérése:
    - függőleges lapon `PROVEN_PER_VERTICAL_FACE_PLANE`: mindkét metszet ugyanazon lapegyenes
      feletti `z(w)` gráf;
    - más lapon `CONDITIONAL_TRANSVERSALITY_ESTIMATE` (`ε_v/|∇_lap(z − φ)|`, elsőrendű becslés);
    - a tartományon kívül `NOT_APPLICABLE`.
  - A mintavétel soha nem bizonyíték.

## GATE-1 · Geometria és referencia-integráció

### Algoritmus

1. **Finomítás** (független `s`-től):
   - Minden élet, amely szigorúan átlép egy belső csomóvonalat, ott felosztok. Az osztópont
     a kanonikus élből számolódik, így mindkét szomszéd lap ugyanazt kapja.
   - A lapot sávonként konvex darabokra bontom.
   - A csomóvonalon fekvő csúcs mindkét sávhoz tartozik.
   - A csomósíkban fekvő függőleges lapot csak a felső sáv birtokolja (nincs kettős tulajdon).
   - Ellenőrzés: minden darabél pontosan két darabhoz tartozik.
2. **Réteg:** `g = (z − φ) − s` csúcsonként, a csomópontokon az egzakt `Z_j`-vel.
   - A `g ≥ 0` szimbolikus előjelszabály miatt egy darabon pontosan két él vágódik.
   - A vágás egy affin függvény zérushelye, élenként egyszer számolva.
   - Végpont-előjelekből nemlineáris metszést nem következtetek.
3. **Láncolás:** vágott-él identitás szerint.
   - A közeli pontokból álló futamok (≤ τ) **kanonikusan** egy pontba esnek össze. A
     reprezentáns a csomóponti pont, ha van; különben a lexikografikus minimum.
   - Az eredmény független a kezdőponttól és az iránytól; az összevonásokat számolom.
   - Foltváltás csak csomóponti pontban lehet.
4. **Topológia:** a magasságmező XY-vetülete injektív.
   - Az M02 `connect_segments` validál és orientál (külső CCW, lyuk CW a paramétertérben).
   - Az M05 `ScanRegion` páros-páratlan régiója adja a mélységet, a szülőt és a szigetet.
   - Az M07 `select_layer_seams` (rétegek közötti horgony nélkül) adja a sorrendet és a varratot.
5. **Emelés:** minden gyűrűcsúcs a pontosan számolt 3D vágáspontra képződik vissza. A szakasz
   foltja és forráslapja a kibocsátó darabé.

### A korábbi kernelek használata

| Kernel | Használat M18-ban | Indok |
|---|---|---|
| M01 | `_planar_layers` a `[s_min, s_max]` eltolás-tartományon | Rétegközép- és részréteg-szerződés |
| M02 | `connect_segments` a paramétertérben | Az injektív XY-vetület miatt érvényes |
| M03 | `representation_sha256`, `geometry_sha256`, `context_sha256` | Azonosító, permutáció-ellenőrzés |
| M04 | Nem; külön kulcsséma | A V2-kulcs síkot ír le; a planáris cache érintetlen |
| M05 | `ScanRegion`: páros-páratlan régió, sziget | Infill **nem** (paramétertérbeli lenne) |
| M06 | Nem | Anyag nincs (`NOT_EVALUATED`, M19) |
| M07 | `select_layer_seams` | Kanonikus sorrend és kezdőpont (XY paramétertér) |
| M10 | Nem (`PLANNED`) | Az XY-inset nem felületi offset |
| M11B | Szabály: semmi nem tolódik el; a támaszmetrika nem | A metrika planáris |
| M12 | Csak diagnosztika: a sima metszet ívhossza | Változó integrandus; becslés, nem korlát |
| M13 | `from_bezier_profile`: tanúsított húrinterpoláns | Bizonyított derivált- és kerekítési korlát; a töréspontok megmaradnak |
| M14 | Nem | Nincs kinematikai fogyasztó; pontbeli Jacobi nem megvalósíthatóság |
| M15 | Diagnosztika: `g = −∇φ`, normálugrás, lejtés-lineáris átmenet | Felső félgömb, explicit törvény; nem mozgás-igazolás |
| M16/M16B | Nem érintett | Hash-kötve változatlan |
| M17 | Nem érintett | Opt-in, csak S0 |
| `GEOM_BOUND_V2` / `motion_5d_bound` | Nem érintett | Bájtra azonos a HEAD-del |

### Reprezentáció (AI-01)

- **Pontok:** a réteg referencia-**középfelületének** középvonal-pontjai, a planáris
  szeletelő rétegközép-konvenciója (M01) szerint.
- **Típus:** `SECTION_BOUNDARY`. Az anyagrégió határa a rétegfelületen, nem kerületi pálya.
- **Szakaszonként:** felfelé mutató foltnormális, forráslap, folt; csúcsonként a kötelező
  csomóponti jelölés.
- **Magasság:** a függőleges szeletvastagság `h_k` és a normálvastagság-korlát.
- **Szélesség:** nem alkalmazott.
- **Szál teteje / TCP:** **nincs definiálva** (nincs lerakás; M19 / EXTRUSION-SYNC-01).

### Integráció

- **Opt-in:** élő modul nem importálja az M18-at (`audit.json`, `live_importers`).
- **A PATH-BRIDGE nem fogyaszthatja közvetlenül.** Rétegenként egyetlen `plane_normal`-t
  és planáris folyamatmodellt vár. Nemsík lerakáshoz szakaszonkénti normális és új
  anyagtörténet kell (M19/M20).
- Ezért a bekötés `PLANNED`.

## GATE-2 · Független bizonyíték

Bizonyíték: [evidence.json](../../headless_results/task_math_18/evidence.json) (a
`task_math_18.py evidence` parancs). Teszt: [test_nonplanar_layers.py](../../tests/test_nonplanar_layers.py),
16 teszt.

### Gerinces doboz (analitikus)

**Fixture:** doboz `[−10, 10]² × [0, 10]`, `φ = −0,5|x|`, `Δs = 1` (M01), 15 réteg.

| Mennyiség | Várt | Mért |
|---|---|---|
| Paraméterterület | `40·(min(10, 2s) − max(0, 2s − 20))` | max. eltérés **0,0** |
| Felületi terület | ugyanez × `√1,25` | max. eltérés **0,0** |
| 3D kontúrhossz | `4√1,25·szélesség + 20·(2 vagy 4)` | max. eltérés **0,0** |
| Kötelező pontok | a gerinc `(0, ±10, s)`, a doboz-sarkok, felső/alsó kilépés | mind megvan (≤ 1e-12) |
| Nemsík rétegek | `s < 10` (10 db) | 10 db; síkreziduum (RMS) ≤ 2,39 mm |
| Normálugrás a gerincen | `2·atan 0,5 = 53,130°` | 53,1301° |
| Felületi reziduum | 0 | 0,0 |
| Szigetek | `s > 10`: 2 sziget | 2 kontúr, mindkettő egy foltban (sík) |
| Normálvastagság | gerinc: mindenhol `cos 26,57° = 0,8944` | 0,8944 (korlát [0,8944; 1]) |
| Völgy (`φ = +0,5|x|`) | folt: 0,8944; völgycsomó: 1,0 | min. 0,8944, max. 1,0 |

### Topológia

- **Gyűrű** (`annulus`, r = 4…9, függőleges falak), gerincmező:
  - `4,5 ≤ s ≤ 10`: külső kontúr + lyuk (mélység 1, szülő 0, sziget 0), mindkettő átlépi a
    csomóvonalat;
  - `s < 2`: a sáv két szigetre vágja.
- **Két doboz:** két külső kontúr, sziget 0 és 1. `s = 1,5`-nél a felület pontosan az alsó
  éleken fut, így `UNRESOLVED` (érintés).
- **Csomósíkban fekvő függőleges lap:** 2 háromszög, csak a felső sáv birtokolja.
  Rétegenként 1 kontúr, terület = analitikus.
- **Háromfoltos, aszimmetrikus mező** (lejtők +0,3 / −0,1 / −0,5) a tóruszon: van olyan kontúr,
  amely mindhárom foltot érinti.

### Független orákulum és hálón maradás

Az orákulum független kódút: minden eredeti háromszöget metsz minden folt **teljes** síkjával,
és a sávra vágja. Nincs finomítás, láncolás vagy topológia.

| Eset | Rétegek | Hosszeltérés max. | Orákulum → M18 | M18 → orákulum | Távolság a forráslaptól |
|---|---:|---:|---:|---:|---:|
| Gerinces doboz | 5 | 1,4e-14 mm | 2,2e-15 mm | 1,3e-15 mm | 0,0 |
| Tórusz, 2 folt | 5 | 1,1e-13 mm | 1,1e-14 mm | 8,0e-15 mm | 9,4e-15 mm |
| Tórusz, 3 folt | 4 | 1,1e-13 mm | 9,0e-15 mm | 9,0e-15 mm | 7,9e-15 mm |

- A szakaszszámok minden rétegben egyeznek.
- Nincs elveszett vagy duplikált kontúr, és nincs hamis híd (kétirányú Hausdorff).
- Rejtett rétegeltolás nincs: a felületi reziduum ≤ 7,1e-15 mm.

### Degenerációk és elutasítások

| Eset | Eredmény |
|---|---|
| Sík mező a doboz felső lapján | `UNRESOLVED` (`COINCIDENT_FACE`, `TANGENT_POINT`) |
| Gerinc érinti a doboz tetejét a gerincvonalon | `UNRESOLVED` (`TANGENT_EDGE`, `TANGENT_POINT`) |
| Gúla csúcsa | `UNRESOLVED` (`TANGENT_POINT`) |
| Gerinc az alsó éleken át (élmenti átmetszés) | `VALID`, jelzés `EDGE_ON_SURFACE`, `VERTEX_ON_SURFACE` |
| Tórusz-egyenlítő: 64 csúcs a síkon | `VALID` 32 + 32 ponttal, 64 egzakt duplikátum összevonva |
| Nyitott háló | `UNSUPPORTED_MESH` (3 él nem két lapon) |
| 45°-os mező | `TILT_ABOVE_LIMIT` |
| Csúcs-, réteg-, szakaszkorlát | `BUDGET_EXHAUSTED` |
| Nem gráf Bézier-profil | `INVALID_FIELD` |
| A kerekítés alatti M13-tűrés | `APPROXIMATION_UNRESOLVED` |
| A modellen kívüli eltolás | `EMPTY` réteg |

### Determinizmus (valós tórusz, 14 réteg)

| Átalakítás | Tartalom-hash | Ábrázolás-hash | Geometria-hash |
|---|---|---|---|
| Lapok permutálva | **azonos** | eltér | azonos |
| Körüljárás megfordítva | **azonos** | eltér | eltér (az M03 megőrzi a körüljárást) |
| Ciklikus forgatás a lapon belül | **azonos** | eltér | azonos |
| Csúcsok permutálva | **azonos** | azonos | azonos |

A `sequence_id` szándékosan a rendezett M03 ábrázolás-hash-hez köt, ezért eltérő
ábrázolásnál eltér.

### Redukció a meglévő szerződésekre (tórusz)

- **Sík mező ↔ VIS-03 S0** (11 réteg, `step` = 2):
  - Kétirányú poliline-távolság **0,0**.
  - 10 rétegben a csúcshalmaz bitre azonos.
  - A `z = 12`-es egyenlítői rétegben a VIS-01 a síkon fekvő csúcsokat kettőzve tartja meg,
    az M18 explicit összevonja őket (64 egzakt duplikátum).
- **Sík mező, M01 ütemezés ↔ planáris szeletelő** (`_slice_contours` + M07, 12 réteg):
  - Az eltolások **bitre** azonosak (`z_min + középpont`).
  - A gyűrűk alakja egyezik, az XY-eltérés ≤ 7,1e-15 mm.
  - 0 réteg bitazonos: a szeletelő eltolt koordinátákban számol. Egyenértékű szerződés,
    bitazonosságot nem feltételezek.
- **Döntött sík ↔ VIS-03 S1** (20°, `step` = 2, 25 réteg):
  - Eltérés ≤ 3,0e-14 mm.
  - Függőleges köz `2/cos 20° = 2,1284` mm, normálvastagság **2,000** mm.
  - Ez mutatja a szintköz és a vastagság különbségét.

### Sima parabola (M13-tanúsítvány az analitikus referenciával)

**Fixture:** `φ = 0,025·u²` a `[−10, 10]`-en, másodfokú Bézier; tűrés 0,01 mm; doboz
`[−10, 10]² × [0, 20]`; `s` = 5, 10, 15.

| Mennyiség | Érték | Jelleg |
|---|---|---|
| Csomópontok / lépés | 17 / `h` = 1,25 mm | M13 |
| M13 paraméteres korlát | 0,009765625000001 mm | bizonyított |
| Függőleges felületi korlát `ε√(1+L²)`, `L` = 0,46875 | **0,010785 mm** | bizonyított, `[−10, 10]`-en |
| Analitikus legnagyobb húreltérés `κh²/4` | 0,009765625 mm | zárt alak |
| Profil, 200 001 minta | 0,009765625 mm | mintavétel (becslés) |
| Kontúrcsúcsok eltérése a falakon | ≤ 0,00945 mm | mintavétel |
| Sűrű szakaszminta a falakon | 0,009765625 mm | mintavétel |
| Metszet-státusz (mindhárom réteg) | `PROVEN_PER_VERTICAL_FACE_PLANE` | bizonyított |
| Valódi falhossz, M12 | 20,804576388691 mm (becslés 2,0e-11) | becslés, nem korlát |
| Ugyanez zárt alakban | 20,804576388691 mm | analitikus |
| Valódi / fazettás teljes hossz | 81,6092 / 81,6033 mm | a beírt töröttvonal rövidebb |

- **Tóruszon (nem függőleges lapok):** `CONDITIONAL_TRANSVERSALITY_ESTIMATE`. A felületi korlát
  0,0471 mm, a metszet-becslés 0,0477 mm. Ez nem korlát.
- **Ha a háló kilóg a `[u_0, u_m]` tartományból:** `NOT_APPLICABLE_OUTSIDE_APPROXIMATION_DOMAIN`.

### M15 orientációs diagnosztika (gerinc)

- **Foltok:** `g` = (−0,5; 0) és (0,5; 0); dőlés 26,565°, azimut 180° és 0°.
- **Normálugrás:** 53,130°.
- **A geometria a törést megtartja.** Ha egy mozgás összemosná a két orientációt, az M15
  lejtés-lineáris törvénye (= a végrehajtott `JOINT_LINEAR`) a függőleges normálison át
  vezetne, legfeljebb 26,565° dőléssel.
- Ez pontbeli diagnosztika, nem intervallumos mozgás-megvalósíthatóság.

### Valós STL: `demo_torus.stl`

**Fixture:** gerincmező (csomópontok −10/0/10, értékek −4/0/−4, dőlés 21,80°), `Δs = 1`.

| Mennyiség | Érték |
|---|---|
| STL SHA-256 előtte = utána | `de01ad2f…` (változatlan); az M03 ábrázolás-hash változatlan |
| Finomítás | 1024 csúcs, 2048 lap, 128 osztópont, 2176 darab, 128 felosztott lap |
| Rétegek | 41, mind `VALID`; 24 nemsík; 9 lyukas |
| Felületi reziduum | ≤ 7,1e-15 mm |
| Függőleges közök | 1,0 mm és 0,9617 mm (az utolsó részleges M01-szelet) |
| Normálvastagság (csúcsminta) | 0,8929…0,9285 mm; minden pár a saját korlátján belül |
| Közeli összevonás | 96 pont, a legnagyobb elmozdulás 1,2e-14 mm. Ok: a tórusz egyes csúcsai \|x\| ≈ 3e-15-re vannak a csomóvonaltól (szilánkdarabok). |
| Idő / memória | 1,6 s, 56 MB RSS (füstpróba) |

### Anyag, hossz, utazás

- **Hossz:** a 3D töröttvonal hossza a referencia; a gerinces dobozon az analitikussal
  0,0 eltéréssel egyezik.
- **Anyag / E:** `NOT_EVALUATED`. Görbült lerakás nincs implementálva, extrúziós állítás nincs.
- **Utazás:** nincs kibocsátva.

## GATE-3 · Mérföldkő-lezárás

### Célzott tesztek (fejlesztés, egyszeri közvetlen futás a végleges forráson)

- **Parancs:** `.venv-dev/bin/python -B tests/test_nonplanar_layers.py -v`, az aktív forrásból.
- **Eredmény:** 16 teszt OK, 12,0 s, kilépési kód 0.
- **Napló:** [tests.log](../../headless_results/task_math_18/tests.log); a fejléc a forrás-,
  teszt- és szkript-hash-eket tartalmazza.
- **Discovery** (futtatás nélküli gyűjtés): 1 burkoló,
  `test_nonplanar_layers.ActiveNonplanarLayerTests.test_active_nonplanar_layers`.
- **A burkoló nem üres:** friss interpreterben futtatja a gyermekcsomagot, és ellenőrzi, hogy
  a gyermek pontosan a statikusan várt 16 tesztet futtatta (`Ran N` = 16).
- **Egyéb tesztek:** meglévő tesztet közvetlenül nem futtattam, mert nem érintett: az M18 új
  modul, és egyetlen meglévő modul sem változott.

### Nagy motor-regresszió (egyszer, a végleges forráson)

**Parancs** (2026-11-29 19:28:20 → 19:56:58 UTC):

```sh
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --suite machine --suite learning
```

| Készlet | Tesztek | Eredmény | Idő |
|---|---:|---|---:|
| pipeline | 177 | OK | 440,3 s |
| machine | 325 | OK | 1130,9 s |
| learning | 133 | OK | 130,7 s |

- Összesen 635 teszt. **0 kihagyás, 0 hiba**, kilépési kód 0, valós idő 1718 s.
- **Napló:** [regression.log](../../headless_results/task_math_18/regression.log).
- **Összesítő:** [regression_summary.json](../../headless_results/task_math_18/regression_summary.json),
  a `task_math_18.py coverage` állítja elő.
- **Tesztszám:** pipeline 177 = 174 (M16) + 3 új burkoló (M16B, M17, M18). A machine (325) és
  a learning (133) száma azonos az M16-éval.
- **Futásidő:**
  - Az összidő magasabb, mint az M16-nál (852 s).
  - A machine-csomag sem M18-at, sem M17-et nem importál, mégis 584 → 1131 s.
  - Az ok nem diagnosztizált (valószínűleg a gép terhelése). Teljesítmény-állítást nem teszek.
- **Figyelmeztetések:** a naplóban csak a régi `test_headless_profiles` `ResourceWarning`-jai
  vannak (lezáratlan CSV-fájl a tesztkódban).

**MATH-lefedettség a pipeline discovery-ben** (burkolónként friss interpreter; a tesztszám
AST-alapú, újrafuttatás nélkül):

| Feladat | Tesztfájl | Tesztek a burkoló mögött | Napló |
|---|---|---:|---|
| M01 | `test_planar_layer_height.py` | 14 | ok |
| M02 | `test_planar_contour_topology.py` | 28 | ok |
| M03 | `test_model_identity.py` | 29 | ok |
| M04 | `test_slice_cache_identity.py` | 18 | ok |
| M05 | `test_planar_infill.py` | 22 | ok |
| M06 | `test_extrusion_math.py` | 14 | ok |
| M07 | `test_seam_selection.py` | 14 | ok |
| M08 | `test_triangle_index.py` | 14 | ok |
| M09 | `test_point_grid.py` | 16 | ok |
| M10 | `test_perimeter_offset.py` | 16 | ok |
| M11 | `test_layer_alignment.py` | 16 | ok |
| M11B | `test_geometry_preserving_alignment.py` | 10 | ok |
| M12 | `test_adaptive_integration.py` | 12 | ok |
| M13 | `test_path_subdivision.py` | 12 | ok |
| M14 | `test_kinematic_jacobian.py` | 9 | ok |
| M15 | `test_orientation_interpolation.py` | 9 | ok |
| M16 | `test_material_candidate_index.py` | 7 | ok |
| **M16B** | `test_evaluator_hygiene.py` | 8 | ok |
| **M17** | `test_global_route.py` | 9 | ok |
| **M18** | `test_nonplanar_layers.py` | 16 | ok |

**Az M16B és M17 függőben hagyott motor-regressziója lezárva.** Mindkettő burkolója és a
pipeline/machine/learning csomag friss futása a mostani forráson OK. Ez lefedi az M16B
`collision.py` / `path_point_evaluator.py` változását a teljes machine- és learning-csomagban.

**MATH-fájlt külön nem futtattam újra:** a burkolók a regresszióban futottak. Az M18 16
tesztje egyszer futott közvetlenül (fejlesztés), egyszer a burkolóban.

**`NOT_RUN`, indoklással (nem PASS):**

- **`gui` és `render`:**
  - GUI/render-kód nem változott.
  - Az M18 új modul, élő importálója nincs.
  - A GUI által használt `reference_plane_slicing`, `reference_layer_sequence` és SliceCache
    bájtra változatlan.
  - Konkrét GUI-szerződést az M18 nem érint.
- **Régi benchmarkok és ütközéstérképek:** változatlan forrás mellett nem futottak újra.

### Manifestek és munkafa

- **Manifestek:**
  - [manifest_pre.txt](../../headless_results/task_math_18/manifest_pre.txt): 221 fájl, a G0
    után; a `task_math_18.py` ekkor már a váz helyére írt állapot-szkript.
  - [manifest_post.txt](../../headless_results/task_math_18/manifest_post.txt): 223 fájl, a
    regresszió előtt.
  - [manifest_final.txt](../../headless_results/task_math_18/manifest_final.txt): a
    regresszió és a riportok után; **bájtra azonos** a `post`-tal.
- **Eltérés `pre` → `post`:** csak a három M18-fájl. Új:
  `core/slicing/nonplanar_layers.py`, `tests/test_nonplanar_layers.py`; módosult:
  `scripts/task_math_18.py`. Más forrás, teszt vagy config nem változott.
- **`git diff --check`:** kilépési kód 0. Az új, nem követett fájlokban sincs sorvégi szóköz.
- **Munkafa:** a stage üres; nincs commit, tag, merge vagy push.
- **Kizárások:** a 52 kizárás és a `TASK-MATH-17/18_Codex.md` érintetlen.
- **Nem változott:**
  - a `config-v1.2` (`2247aacd…`);
  - a profil és a kinematika;
  - a `GEOM_BOUND_V2` / `motion_5d_bound`;
  - a történeti EVOLVE/PATH archívumok.

## Hash-ek (SHA-256)

| Fájl | SHA-256 |
|---|---|
| `versions/v2.0.12/source/core/slicing/nonplanar_layers.py` (új) | `4da6471709ded39c522a67cc6b60d38c2a8acc96acd0f48b2102d756957f08c7` |
| `tests/test_nonplanar_layers.py` (új) | `3cd779e7344d63d6d284057f45d5621244e1d97522ffcf8274529fb0a5cbcdde` |
| `scripts/task_math_18.py` (M, a váz helyett) | `960b2253f1b75eee82a7647a1cc5f3660ca9843abe5d404b11ae7f108fc9b739` |
| `headless_results/task_math_18/state_pre.txt` | `7d3a19131923a3bf11e4b1a4535d3bf50582eaeb28f479c14db1e8890f79b1a6` |
| `headless_results/task_math_18/audit.json` | `ed59b3665ca84cd22b5fb3ab61db92cd7fb12d410a5446a43f62f436e015ae4c` |
| `headless_results/task_math_18/evidence.json` | `424ae2ded32063ef12ecb8642056f430186e6103fcf4486bdb5d4d98cbe2a25b` |
| `headless_results/task_math_18/tests.log` | `8f02cb71464d300f4daed789950e147e433d5a5937f1f51dea8dd9348fa6f217` |
| `headless_results/task_math_18/regression.log` | `5d0cac54fd58ac9f06d1eb0a1a0f82682ee0a65ffe2e0f3f9008540dfa9d4e63` |
| `headless_results/task_math_18/regression_summary.json` | `24fadc167569c6a6320f2c28644d958aa0502257d24c1bc53ecec59af8be7a09` |
| `headless_results/task_math_18/regression_timing.txt` | `38358cd66440562ec21921979794e85640b9991714c500c51071831ace126dd8` |
| `headless_results/task_math_18/manifest_pre.txt` | `a0456bcb5177498f0bacbdfe10cdd14fc790713ad22025e6652f20369507529c` |
| `headless_results/task_math_18/manifest_post.txt` = `manifest_final.txt` | `4a816c2c9e9dd864eb2441ed4bac9f5f7319921e7892127b4a1c7ff11ac18f37` |
| `headless_results/task_02_07_06b_vis_01/models/demo_torus.stl` (változatlan) | `de01ad2f426baf92f6a2ef275c0c19b3a9511cdb4c16b1742eef14e431fcb794` |

## Korlátok és kockázatok

- **Egy felületcsalád.** Profil-mező, nem általános 2D magasságmező (TIN) vagy implicit
  felület.
  - A normális azimutja ±d.
  - Általánosabb család külön szerződés és bizonyítás lenne.
- **Fazettás közelítés.** A sima felületet nem metszi.
  - A felületi korlát bizonyított.
  - A metszet-korlát csak függőleges lapon bizonyított, máshol becslés.
- **Paramétertér.** Az M02, M05 és M07 XY-ban dolgozik.
  - A varrat- és sorrendtávolság, a terület és a tűrés paramétertérbeli.
  - A fizikai hossz és felület külön van jelentve.
- **Nincs infill, perimeter-inset, gyöngy-tartalmazás vagy támaszmetrika a felületen**
  (`PLANNED`).
- **Nincs anyag, utazás, ütközés, kinematika vagy G-kód.** Az M19/M20, az EXTRUSION-SYNC-01
  és a PATH-REVALIDATE-01 érintetlen.
- **A normálvastagság csúcsminta.** A bizonyított korlát `[Δ cos θ_max, Δ]`; állandó fizikai
  rétegvastagságot nem állítok.
- **Érintés:** konzervatív `UNRESOLVED`. A felhasználó eltolással elkerülheti.
- **Egyéb:**
  - Cache nincs.
  - Élő bekötés nincs; a PATH-BRIDGE planáris rétegnormálist vár.
- **Fizikai állapot:** `NOT_QUALIFIED`. Valós gépi validáció nem történt.

## Későbbi checkpointra szánt fájlok (M16B + M17 + M18)

| Csoport | Fájlok |
|---|---|
| Forrás | `versions/v2.0.12/source/core/machine/collision.py` (M), `core/machine/path_point_evaluator.py` (M), `core/learning/global_route.py` (új), `core/slicing/nonplanar_layers.py` (új) |
| Teszt | `tests/test_evaluator_hygiene.py`, `tests/test_global_route.py`, `tests/test_nonplanar_layers.py` (mind új) |
| Szkript | `scripts/task_math_16b.py` (új), `scripts/task_math_17.py` (M), `scripts/task_math_18.py` (M, a váz helyett) |
| Riport | `docs/reports/TASK-MATH-16B_REPORT.md` (új), `docs/reports/TASK-MATH-17_REPORT.md` (M), `docs/reports/TASK-MATH-18_REPORT.md` (M) |
| Gráf | `docs/reports/logics/check.md`, `check1.md` (M; az M01–M06 `VERSIONED` metaadat-javítással) |
| Bizonyíték | `headless_results/task_math_16b/` (3 fájl), `headless_results/task_math_17/` (5 fájl + `models/demo_four_towers.stl`), `headless_results/task_math_18/` (10 fájl) |
| Kizárva | `TASK-MATH-17_Codex.md`, `TASK-MATH-18_Codex.md` és a korábbi 52 kizárás |
