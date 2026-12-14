# GEOMETRY-REPAIR-02 – Általános geometriai robusztusság (opt-in)

**Állapot:** lefutott (2026-12-06, 08:37–10:14 UTC). Minden próba izolált környezetben futott.
- **Új modulok** (nem követett fájlok), mind opt-in; alapértelmezésben egyik sem fut:
  - `core/slicing/geometry_arrangement.py`: egzakt síkbeli elrendezés, kanyarodási szám, páros-páratlan / nemnulla / pozitív értelmezés;
  - `core/slicing/geometry_preprocess.py`: közös előfeldolgozó API, 5 új szabály;
  - `core/slicing/geometry_knowledge.py`: külön, csak bővülő SQLite tudástár.
- **Módosult:**
  - `core/slicer.py`, követett fájl: +16/−4 sor a GR-01 végállapothoz képest. Egy horog, amely a metszetszabálynak átadja a vágások forráslapjait.
  - `core/slicing/geometry_normalization.py`, nem követett GR-01 fájl: csak a véges bemenet ellenőrzése. A 8 szabály, a katalógus és a policy-hash változatlan.
  - `batch_slice.py`, a felhasználó saját nem követett fájlja: új opt-in kapcsoló, `--robust-geometry`.
- **Tesztek:**
  - új modul: `core/slicing/test_geometry_robustness.py` (32 teszt);
  - új tükör-wrapper: `tests/test_geometry_repair.py`;
  - a teszt-ID registryben 1 új pipeline-ID és 47 gyermek-ID. A változásbejegyzések átnézése **PENDING**.
- **Változatlan maradt:**
  - a négy `core/ui` módosítás;
  - a FUNCTIONAL-DEMO-03 és a GR-01 rögzített fájljai;
  - minden korábbi bizonyíték.
- **Ami nem történt:** nem volt teljes regresszió, G-code vagy commit, és a tanulási adatbázisba (`learning_db/`) sem írtunk.

**Minősítés:** csak geometriai előfeldolgozás és osztályozás. Az eredmény `SLICED_GEOMETRY_ONLY`, a fizikai státusz `NOT_QUALIFIED`, gyártásra `NOT_READY`.

- **Futáskönyvtár:** `headless_results/geometry_repair_02/run_20261206T0837Z_robustness/`, a továbbiakban `RUN/`.
- **Gépi összesítők:**
  - `RUN/summary.json`;
  - `RUN/runs.csv` (12 futás, ebből 2 felváltott);
  - `RUN/compare/comparison.json` és `RUN/compare/verdicts.csv`;
  - `RUN/knowledge/`;
  - `RUN/cost.csv`;
  - `RUN/checksums.sha256` (243 fájl).

## 0. Röviden

**A GR-02 egy opt-in, közös előfeldolgozó réteg.**
- Szerkezete:
  - véges koordináták ellenőrzése;
  - a 8 GR-01 szabály változatlanul;
  - topológiai tanúsítvány és rekordfüggetlen eltérés-audit, amelyek a teljes hálójavítást egészben fogadják el vagy vetik el;
  - a planáris metszeteken kanyarodási konszenzus és egzakt síkbeli elrendezés.
- Alapértelmezésben semmi nem változik:
  - az alapmód bitre azonos a GR-01 és a korábbi felhasználói futás eredményével;
  - a GR-01 mód bitre azonos a GR-01 normalizált eredményével.

**Négy megállapítás:**
1. **Az alapértelmezett planáris szeletelő implicit páros-páratlan értelmezést használ.**
   - A gyűrűket beágyazás szerint irányítja, a háló lapjainak irányát nem nézi. Ezért elfogad két olyan metszetet, amelyet a háló iránya cáfol: azonos irányú egymásba ágyazás, fordított lyuk.
   - A robusztus mód ezeket `WINDING_CONSENSUS` kóddal elutasítja.
   - A valódi STL-ekben ilyen nem fordult elő: a snakes 526 elfogadott metszete mind konzisztens.
2. **Valódi keresztezés soha nem fogadható el.** Egy keresztezés körül mindig van w ≥ 2 vagy w ≤ −1 régió, vagyis az EO, a NZ és a POS értelmezés különbözik.
   - A snakes 9 önmetsző rétegén (105–110., 113–115.) rétegenként egy keresztezés és egy w = 2 lebeny van.
   - A kétértelmű terület ≤ 6,3e-5 mm², a NZ és a POS itt egyezik.
   - Ennek ellenére elutasítva, nincs kikényszerítve. A modell a 105. rétegen áll meg, ugyanott, ahol GR-01 módban.
3. **A GR-02 saját hibát talált és javított az elrendezésben.** A sugárvető kihagyott éle tükrözött gyűrűknél rossz volt. A `mirror_reversed` fixture-ök fedték fel; regressziós teszt készült rá.
4. **A referenciasík-szeletelés az önmetsző metszeteket használhatónak jelöli** (`VISIBLE_SLICE` / `MULTI_CONTOUR_SLICE`). Ugyanezen a 9 szinten a planáris robusztus mód elutasít, a nemplanáris `UNRESOLVED`. Nyitott kockázat, nem javítottuk.

| Terület | Eredmény |
|---|---|
| Fixture-ök (`RUN/fixtures/`) | 26 fixture, 181 elrendezés-sor, 165/165 elvárás teljesül, 0 hibás. A slicer-úton 26/26 elvárás. A robusztus mód 4 esetet rekonstruál (3 érintkezés, 1 fél-τ rés), 2 iránysértő esetet elutasít. |
| Közös API (`RUN/shared_api_c/`) | 57 szint, a referenciasík és a nemplanáris ág 48/48 érvényes szinten egyezik a planárissal |
| Golden (`RUN/golden_b/`) | 5 modell × 3 mód, minden GR-01 összevetés igaz. A robusztus mód a 4 érvényes modellen bitre azonos az alapmóddal. Snakes: hálójavítás `ACCEPTED` (Hausdorff ≤ 0,0314 mm, zárt, irányított sokaság, genus 0), 9 réteg `AMBIGUOUS_MATERIAL`. |
| `batch_slice.py` | Alap: 4 OK, snakes a 46. rétegen hibás (mint korábban). `--robust-geometry`: 4 OK (bitre = alap), snakes a 105. rétegen hibás. |
| Tudástár (`RUN/knowledge/`) | 13 szabály, 100 megfigyelés, idempotens, `COMPUTED_GEOMETRY` / `NOT_QUALIFIED`; a `learning_db/`-t egyik futás sem nyitotta meg |
| Tesztek | Új modul: 47/47. Célzott tesztek utána: 19 wrapper, 331 egyedi teszt, 0 hiba, 0 kihagyás (`SUBSET_COMPLETED`). Felfedezés: 155 = registry. |
| Összevetés (`RUN/compare/`) | 21/21 ellenőrzés igaz |
| Állapot | Előtte és utána PASS (18/18). A UI-drift, a korábbi bizonyítékok, a gyökér-STL-ek és a tanulási DB változatlan; csak a tervezett fájlok változtak. Nincs commit. |

## 1. Feladat, keretek

A kérés: „Execute GEOMETRY-REPAIR-02 — General geometric robustness.”

| Kérés | Megvalósítás | Fejezet |
|---|---|---|
| A 8 meglévő javítószabály megőrzése | Policy-hash `5919927b…` és katalógus-hash `3d32c5ae…` változatlan. A GR-01 szintetikus próba időzítések nélkül bájtra azonos, golden módban is azonos. | 3, 8 |
| Topológia-megőrzés, véges koordináták, javítási eltéréskorlát | 3 hálókapu: `FINITE_COORDINATE_VALIDATION_V1`, `TOPOLOGY_CERTIFICATE_V1`, `REPAIR_DEVIATION_AUDIT_V1`. Bármelyik sérülése a teljes hálónormalizálást elveti. | 4 |
| Opt-in önmetszés-osztályozás és síkbeli elrendezés-rekonstrukció | `SECTION_ARRANGEMENT_V1` és `WINDING_CONSENSUS_AUDIT_V1` | 4, 5 |
| Páros-páratlan és nemnulla értelmezés összevetése | Mindhárom szabály (EO, NZ, POS) területe minden fixture-sorban | 5, 6 |
| Kétértelmű anyagrégiók elutasítása; egy STL sem kényszeríthető át | Csak a w ∈ {0,1} régiók fogadhatók el. A snakes 9 rétege elutasítva marad. | 5, 8 |
| Paraméterezett fixture-ök: keresztező kontúrok, átfedések, lyukak, érintkezés, vékony részek | 26 fixture, 181 elrendezés-sor, 26 slicer-sor | 6 |
| Közös előfeldolgozó API: planáris, referenciasík, nemplanáris | `prepare_geometry` / `prepare_stl` → `PreparedGeometry` | 7 |
| A tanulási tároló átvizsgálása, strukturált tudás megőrzése | Külön tudástár, a `LearningDatabase` érintetlen | 2, 9 |
| Az új tesztek regisztrációja | registry `b2f904b9…` → `d08c9a95…` | 10 |
| Célzott tesztek és az összes gyökérkönyvtári STL | `tests_pre`/`tests_post`, golden, két batch-futás | 8, 10 |
| UI-változások és történeti bizonyítékok megőrzése | Állapotfelvétel előtte és utána | 12 |
| Nincs teljes regresszió, G-code, commit | betartva | – |

## 2. Meglévő API-k és tárolók (átvizsgálás)

- **Planáris szeletelő** (`core/slicer.py` → `_slice_contours` → `planar_contours.connect_segments`).
  - A `preserve_order=False` mód a gyűrűket beágyazás szerint irányítja (külső CCW, lyuk CW). A háló lapjainak irányát nem nézi.
  - Ez **implicit páros-páratlan értelmezés.** Elfogad két olyan metszetet is, amelyben a háló iránya ellentmond a beágyazásnak:
    - két azonos irányú, egymásba ágyazott gyűrű (`overlap_nested_same_orientation`);
    - fordított irányú lyuk és külső gyűrű (`hole_reversed_nesting`).
  - A keresztezést, átfedést, duplikált és elágazó élt hibakóddal elutasítja: `SELF_INTERSECTION`, `INTERSECTING_CONTOURS`, `OVERLAPPING_EDGE`, `DUPLICATE_EDGE`, `BRANCHED_GRAPH`.
  - Ha a keresztezések egy hegesztési csomópontba esnek, az `BRANCHED_GRAPH`, nem `SELF_INTERSECTION`.
- **Referenciasík-szeletelés** (`reference_plane_slicing.slice_mesh`, saját `SliceCache`).
  - Saját láncépítése és státuszai vannak: `VISIBLE_SLICE`, `MULTI_CONTOUR_SLICE` stb.
  - A snakes 9 önmetsző rétegét **használhatónak** jelöli (7. fejezet).
- **Nemplanáris ág** (`nonplanar_layers.build_sequence`, M18). A szakaszokat saját validátorral ellenőrzi; a snakes 9 rétegén `UNRESOLVED`.
- **GR-01** (`geometry_normalization`):
  - 8 szabály: 5 háló- és 3 metszetszabály (a `NEAR_DEGENERATE_EDGE_V1` csak jelent, a `SELF_INTERSECTION_V1` csak elutasít);
  - `normalize_mesh`, `SectionNormalizer`;
  - policy `5919927b…`.
- **Tanulási tároló** (EVOLVE-01, `core.learning.database.LearningDatabase`, `learning_db/fiveaxis_learning.sqlite`).
  - Gépi tesztesetenként egy sor (pont × orientáció × gépállapot × geometria-konfiguráció).
  - A `status` értéke csak SAFE / COLLISION / UNREACHABLE / UNKNOWN lehet. Egy trigger a SAFE-et csak fizikai validálással engedi.
  - Egy javítószabály vagy javítási megfigyelés se nem gépi minta, se nem biztonsági ítélet. Ha oda kerülne, az ellenőrzött séma oszlopait használnánk félre.
  - **Döntés:** külön tudástár (9. fejezet). A `learning_db/`-t egyik futás sem nyitotta meg; a stat-értékei változatlanok.

## 3. A nyolc GR-01 szabály megőrzése

- A `geometry_preprocess` a GR-01 szabályokat **változatlanul hívja**: `normalize_mesh` a GR-01 policyvel, majd `SectionNormalizer`. A GR-02 kapuk ezek köré épülnek.
- `RobustSectionNormalizer`: a GR-01 metszetszabályok, utána a két új metszetkapu.
- A `geometry_normalization.py` egyetlen változása a véges bemenet ellenőrzése (+23/−4 sor):
  - a `normalize_mesh` és a `contour_tolerance` `ValueError`-t dob nem véges koordinátára vagy kiterjedésre, nem számol vele tovább;
  - a metszetszabályok a nem véges vágáspontokat érintetlenül továbbadják a `connect_segments`-nek, amely `INVALID_ENDPOINT` hibát ad. Korábban a hegesztőrácsban szálltak el.
- **Bizonyítékok:**
  - `PreservationTests` (2 teszt): policy-hash `5919927b…` és katalógus-hash `3d32c5ae…` változatlan; a robusztus normalizáló a GR-01 metszeteseményeit bájtra azonosan adja.
  - `RUN/synthetic_gr01/`: a GR-01 szintetikus próbája változatlanul az új forráson: 28/28 elvárás, a kimenet időzítések nélkül azonos a GR-01-ével (`compare`: `gr01_synthetic_identical_without_timings` = igaz).
  - golden: a `gr01` mód minden modellen azonos a GR-01 `normalized` eredményével, a hálórekordok is (8. fejezet).

## 4. Új szabályok és tűrések

Jelölés:
- τ = max(1e-7 · legnagyobb kiterjedés, 1e-8) mm, a `generate_planar_segments` kifejezése;
- 0,1τ a pontesemény-felbontás.

A policy `RobustnessPolicy` (`GEOMETRY_ROBUSTNESS_POLICY_V1`), sha256 `17a4ce9c087dc7da060416044419806214f3ad65373beb875c908e00ed6f6215`.

| # | Szabály | Szint | Hatás | Elfogad, ha | Elutasít / kód | Tűrés |
|---|---|---|---|---|---|---|
| 1 | `FINITE_COORDINATE_VALIDATION_V1` | háló | ellenőrzés | minden koordináta és kiterjedés véges; az indexek egészek, tartományon belül; kiterjedés > 0; ulp(max\|x\|) ≤ 0,1τ / 16 | `NONFINITE_COORDINATE`, `NONFINITE_EXTENT`, `INVALID_FACE_INDEX`, `EMPTY_MESH`, `INVALID_ARRAY`, `DEGENERATE_EXTENT`, `COORDINATE_PRECISION_INSUFFICIENT`. Ilyenkor `GeometryPreprocessError`, semmi sem szeletelődik. | `min_ulps_per_resolution` = 16 |
| 2–9 | a 8 GR-01 szabály | háló/metszet | változatlan | – | – | GR-01 policy |
| 10 | `TOPOLOGY_CERTIFICATE_V1` | háló | kapu | Előtte/utána nem romlik: nem sokaságú él, csípett csúcs, azonos irányú élhasználat, duplikált/elfajult lap, peremél; zárt komponens nem fogy; a komponensszám nem nő; zárt, irányított sokaság zárt marad; genus változatlan. A lap-, csúcs- és élszám pontosan úgy változik, ahogy a javítási rekord állítja. | bármely sérült invariáns → a teljes hálónormalizálás elvetve, az eredeti háló megy tovább | egzakt (kombinatorikus) |
| 11 | `REPAIR_DEVIATION_AUDIT_V1` | háló | kapu | A rekordtól független kétoldali Hausdorff-korlát ≤ `max_mesh_deviation_mm`: minden javított csúcs eredeti koordináta; minden javított lap egy eredeti lap képe; minden eltávolított lap egy megmaradt élen lóg. | `NEW_COORDINATE`, `NEW_FACE`, `UNBOUNDED_REMOVAL`, `DEVIATION_ABOVE_LIMIT` → a teljes normalizálás elvetve | 0,05 mm |
| 12 | `WINDING_CONSENSUS_AUDIT_V1` | metszet | kapu | minden elfogadott metszetben minden vágás a lap normálisa szerint irányítva a saját gyűrűje mentén fut (w ∈ {0,1}: EO = NZ = POS) | `INVERTED_RING`, `MIXED_ORIENTATION`, `UNMATCHED_SEGMENT`, `UNORIENTED_SEGMENT` → réteg elutasítva, kód `WINDING_CONSENSUS` | τ (csúcskeresés) |
| 13 | `SECTION_ARRANGEMENT_V1` | metszet | osztályoz / rekonstruál | csak az `ARRANGEMENT_CODES` hibáira fut; minden régió w ∈ {0,1}, nincs csípett határcsúcs, és a rekonstruált gyűrűk átmennek a változatlan `connect_segments`-en | `AMBIGUOUS_MATERIAL`, `TOUCHING_AT_POINT`, `OPEN_ORIENTED_CHAIN`, `AMBIGUOUS_VERTEX`, `UNORIENTED_SEGMENT`, `BUDGET_EXCEEDED`, `ARRANGEMENT_INCONSISTENT`, `NOT_VALIDATED` → az eredeti hiba marad, az osztályozás hozzácsatolva (`ARRANGEMENT_*` kód) | τ (hegesztés), egzakt predikátumok |

- **Kapulogika.** A hálókapuk (10, 11) **egészben** döntenek: elfogadják vagy elvetik a GR-01 hálójavítást, részleges javítás nincs. Ha elvetik, az eredeti háló szeletelődik, és ha hibás, hibával megáll.
- **Döntések** (`PreparedGeometry.record['decision']`):
  - `UNCHANGED`: nem volt javítás;
  - `ACCEPTED`: javítás, minden kapu átment;
  - `REJECTED`: van javítás, de valamelyik kapu elvetette.
- **Eltéréskorlát.** A hálószint auditált Hausdorff-korlátja és a metszetszintű, elfogadott eltérés (`max_accepted_deviation_mm`) külön rögzítve.
  - A rekonstrukció eltérése a float64 kerekítés (az új csúcsoké) és az eldobott pontesemények (≤ τ).

## 5. Önmetszés-osztályozás és elrendezés (EO / NZ / POS)

A `geometry_arrangement.analyse` egy metszet irányított szakaszaiból dolgozik. Az irány a háló lapjának normálisából jön: az anyag balra esik, a külső gyűrű CCW, a lyuk CW.
1. **Csomópontok.** Tűréses hegesztés a `planar_contours` klaszterezésével, vagyis ugyanazok a csomópontok, mint a `connect_segments`-ben.
2. **Egzakt geometria.** `Fraction` koordináták és metszéspontok.
3. **Érintkezési osztályok:**
   - `PROPER_CROSSING`;
   - `T_CONTACT`;
   - `COLLINEAR_OVERLAP`;
   - `DUPLICATE_SAME_DIRECTION` és `DUPLICATE_OPPOSITE_DIRECTION`;
   - `BRANCH_NODE`.
4. **Lapciklusok és kanyarodási szám.** Lapciklusok egzakt szögsorrendből. Régiónként egzakt kanyarodási szám, sugárvetéssel, félig nyitott szabállyal.
5. **Anyagterület mindhárom értelmezés szerint:**
   - páros-páratlan (EO): w páratlan;
   - nemnulla (NZ): w ≠ 0;
   - pozitív (POS): w > 0, a háló iránya.

**Konszenzus-szabály:** egy metszet csak akkor egyértelmű, ha minden régióban w ∈ {0, 1}. Ekkor EO = NZ = POS.
- Az EO és NZ összevetése önmagában **nem elég**: w = −1 esetén mindkettő anyagnak veszi a régiót, a háló iránya szerint viszont üreg. Példa: `hole_reversed_nesting`, EO = NZ = 12, POS = 0.
- **Valódi keresztezés soha nem fogadható el.** Két irányított görbe keresztezése körül a négy szektor értéke w, w+a, w+b, w+a+b (a, b = ±1). Ezek között mindig van páros nemnulla vagy negatív érték, tehát a metszet kétértelmű. Az ilyen metszetet az elrendezés osztályozza és elutasítja.
- **Rekonstruálható:** érintkezés keresztezés nélkül.
  - Az ellentétes irányú, kollineáris közös határszakaszok (nulla vastagságú fal) kioltódnak, a maradék határ elfogadható.
  - Feltétel: minden régió 0/1, és nincs csípett csúcs. Csípett csúcs: két anyagrégió egy pontban találkozik; ez `TOUCHING_AT_POINT`, elutasítva.
- **A végső gyűrűk sosem hiteles önmagukban.** A változatlan `connect_segments` újra validálja őket.

**Talált és javított hiba** (a `mirror_reversed` fixture-ök fedték fel):
- A sugárvetőnek (`_RayCaster`) átadott float-élek a belső élsorrendben álltak, nem a gyűrűk bejárási sorrendjében.
- A „nem érintett gyűrű saját első élének kihagyása” így tükrözött vagy átrendezett gyűrűknél rossz élt hagyott ki, és rossz kanyarodási számot adott.
- Javítás: a float-élek a `rings_in` bejárási sorrendjében állnak.
- Regressziós teszt: `test_unaffected_ring_cast_skips_its_own_first_edge`.

## 6. Fixture-mátrix (26 fixture)

- **Forrás:** `FIXTURES` a `test_geometry_robustness.py`-ban.
- **Próba:** `RUN/fixtures/`. Kimenet: `fixture_matrix.json`/`.csv` és `pipeline.csv`.
- **Tűrés:** τ = 1e-6 mm (10 mm-es befoglaló).

**Elrendezés-sorok: 181.**
- Összetétel:
  - 26 fixture × 6 változat (`identity`, `translate`, `rotate90`, `mirror_reversed`, `scale8`, `all_reversed`);
  - plusz az 5 keresztező fixture 5 forgatási szögben (0°, 17°, 30°, 45°, 71°), eltolással.
- **165 sorhoz van rögzített elvárás, és mind teljesül; hibás elvárás nincs.**
- A maradék 16 sor a nem elfogadó fixture-ök `all_reversed` változata. Ezekhez nincs elvárás, csak rögzítjük őket. A 10 elfogadó fixture megfordítva sosem fogadható el, és nem is lett elfogadva (`NOT_ACCEPTING`, mind a 10 teljesül).
- Verdiktek: `AMBIGUOUS_MATERIAL` 109, `CONSISTENT` 31, `RECONSTRUCTED` 20, `TOUCHING_AT_POINT` 15, `ZERO_LENGTH_SEGMENT` 6.
- Legnagyobb hegesztési eltérés: 4,0e-6 mm, a `thin_gap_half_tau` `scale8` változatában. Itt a τ is nyolcszoros (8e-6 mm), így ez a fél-τ rés. Kerekítési eltérés 0.

**Identitás-változat** (EO, NZ, POS: anyagterület mm²-ben; „kétért.”: az EO ≠ NZ vagy POS terület; w: kanyarodási szám → régiók száma):

| Fixture | Kategória | Verdikt | EO | NZ | POS | Kétért. | w-hisztogram | Érintkezés |
|---|---|---|---|---|---|---|---|---|
| `cross_two_squares` | keresztezés | AMBIGUOUS_MATERIAL | 4,25 | 6,125 | 6,125 | 1,875 | 0:1, 1:2, 2:1 | PROPER_CROSSING 2 |
| `cross_bowtie` | keresztezés | AMBIGUOUS_MATERIAL | 2 | 2 | 1 | 1 | −1:1, 0:1, 1:1 | PROPER_CROSSING 1 |
| `cross_plus` | keresztezés | AMBIGUOUS_MATERIAL | 4 | 5 | 5 | 1 | 0:1, 1:4, 2:1 | PROPER_CROSSING 4 |
| `cross_curl_inward` | keresztezés | AMBIGUOUS_MATERIAL | 13 | 14 | 14 | 1 | 0:1, 1:1, 2:1 | PROPER_CROSSING 1 |
| `cross_twist_outward` | keresztezés | AMBIGUOUS_MATERIAL | 18 | 18 | 17 | 1 | −1:1, 0:1, 1:1 | PROPER_CROSSING 1 |
| `overlap_nested_same_orientation` | átfedés | AMBIGUOUS_MATERIAL | 15 | 16 | 16 | 1 | 1:1, 2:1 | – |
| `overlap_duplicate_ring` | átfedés | AMBIGUOUS_MATERIAL | 0 | 1 | 1 | 1 | 0:1, 2:1 | DUPLICATE_SAME 4, BRANCH 4 |
| `overlap_shared_side_same_direction` | átfedés | AMBIGUOUS_MATERIAL | 2 | 4 | 4 | 2 | 0:1, 1:1, 2:1 | T 2, COLLINEAR 2, DUP_SAME 1, BRANCH 2 |
| `overlap_shifted` | átfedés | AMBIGUOUS_MATERIAL | 4 | 6 | 6 | 2 | 0:1, 1:2, 2:1 | T 4, COLLINEAR 2 |
| `hole_simple` | lyuk | CONSISTENT | 12 | 12 | 12 | 0 | 0:1, 1:1 | – |
| `hole_island_in_hole` | lyuk | CONSISTENT | 24 | 24 | 24 | 0 | 0:1, 1:2 | – |
| `hole_reversed_nesting` | lyuk | AMBIGUOUS_MATERIAL | 12 | 12 | 0 | 12 | −1:1, 0:1 | – |
| `hole_crossing_outer` | lyuk | AMBIGUOUS_MATERIAL | 16 | 16 | 15 | 1 | −1:1, 0:2, 1:1 | PROPER_CROSSING 2 |
| `hole_touching_edge` | lyuk | RECONSTRUCTED | 15 | 15 | 15 | 0 | 0:1, 1:1 | T 2, COLLINEAR 1 |
| `hole_touching_point` | lyuk | TOUCHING_AT_POINT | 15,5 | 15,5 | 15,5 | 0 | 0:2, 1:1 | T 2 |
| `touch_shared_edge` | érintkezés | RECONSTRUCTED | 2 | 2 | 2 | 0 | 0:1, 1:1 | DUP_OPPOSITE 1, BRANCH 2 |
| `touch_partial_edge` | érintkezés | RECONSTRUCTED | 8 | 8 | 8 | 0 | 0:1, 1:1 | T 2, COLLINEAR 1 |
| `touch_corner` | érintkezés | TOUCHING_AT_POINT | 2 | 2 | 2 | 0 | 0:1, 1:2 | BRANCH 1 |
| `touch_vertex_on_edge` | érintkezés | TOUCHING_AT_POINT | 5 | 5 | 5 | 0 | 0:1, 1:2 | T 2 |
| `touch_reversed_neighbour` | érintkezés | AMBIGUOUS_MATERIAL | 2 | 2 | 1 | 1 | −1:1, 0:1, 1:1 | DUP_SAME 1, BRANCH 2 |
| `thin_slot_3tau` | vékony | CONSISTENT | 15,999994 | = | = | 0 | 0:1, 1:1 | – |
| `thin_wall_3tau` | vékony | CONSISTENT | 12,000006 | = | = | 0 | 0:2, 1:1 | – |
| `thin_neck_3tau` | vékony | CONSISTENT | 2,000003 | = | = | 0 | 1:1 | – |
| `thin_gap_3tau` | vékony | CONSISTENT | 2 | 2 | 2 | 0 | 1:2 | – |
| `thin_gap_half_tau` | vékony | RECONSTRUCTED | 2,0000005 | = | = | 0 | 0:1, 1:1 | DUP_OPPOSITE 1, BRANCH 2 |
| `thin_sliver_half_tau` | vékony | ZERO_LENGTH_SEGMENT | – | – | – | – | – | – |

**A teljes slicer-útvonalon** (prizmafalak → `slicer._slice_contours`, három módban; `RUN/fixtures/pipeline.csv`) mind a 26 elvárás teljesül:

| Mód | Gyűrűk (elfogadva) | Hiba |
|---|---|---|
| alap (nincs opció) | 8 | 18 |
| GR-01 (`SectionNormalizer`) | 8 | 18 |
| GR-02 (`RobustSectionNormalizer`) | 10 | 16 |

- **Csak a GR-02 fogadja el** (rekonstrukció, w ∈ {0,1}, nincs csípés):
  - `hole_touching_edge`;
  - `touch_shared_edge`;
  - `touch_partial_edge`;
  - `thin_gap_half_tau`.
- **Az alapmód elfogadja, a GR-02 elutasítja** (`WINDING_CONSENSUS`), mert a háló iránya ellentmond a beágyazásnak:
  - `overlap_nested_same_orientation`;
  - `hole_reversed_nesting`.
- **Minden keresztezés, átfedés és pont-érintés hiba marad.** Az eredeti kód mellé `ARRANGEMENT_AMBIGUOUS_MATERIAL` vagy `ARRANGEMENT_TOUCHING_AT_POINT` kerül.
- A `thin_sliver_half_tau` mindhárom módban `ZERO_LENGTH_EDGE`, `OPEN_CHAIN`, `DUPLICATE_EDGE`. Az elrendezés nem fut rá, mert a `ZERO_LENGTH_EDGE` nem tartozik az `ARRANGEMENT_CODES` közé.

## 7. Közös előfeldolgozó API

```python
prepared = geometry_preprocess.prepare_geometry(mesh)      # vagy prepare_stl(path)
slicer.generate_planar_segments(prepared.mesh, ..., **prepared.planar_kwargs())
reference_plane_slicing.slice_mesh(prepared.mesh_data(), plane)
nonplanar_layers.build_sequence(prepared.mesh_data(), profile, ...)
```

- Egy belépési pont, egy rekord (`GEOMETRY_PREPROCESS_RECORD_V1`). A rekord tartalma:
  - forrásfájl-azonosító;
  - validálás;
  - topológiai tanúsítvány előtte és utána;
  - auditált eltérés;
  - döntés;
  - eredeti és előkészített geometria-hash.
- **Mindhárom szeletelő ugyanazt a javított hálót kapja** (`test_repaired_mesh_is_what_every_slicer_receives`, `test_one_preparation_feeds_all_three_slicers`).
- **Metszetszabályok csak a planáris ágon.** A referenciasík és a nemplanáris ág saját, változatlan metszetvalidátorát használja.
- **Változatlan maradt:** a `load_stl`, a planáris alapmód, a `reference_plane_slicing.prepare_mesh` és a `nonplanar_layers.build_sequence`.

**Összevetés** (`RUN/shared_api_c/`; 5 modell, 57 szint: a snakes 37 szintje = 32 hibás réteg + 5 arányos szint, a többi modellen 5 arányos szint):

| | Szint |
|---|---|
| planáris, eredeti háló, alapmód: érvényes | 25 |
| planáris, előkészített háló, metszetszabály nélkül: érvényes | 47 |
| planáris, előkészített háló + `RobustSectionNormalizer`: érvényes | 48 |
| referenciasík egyezik a planárissal (\|terület\| multihalmaz) | 48/48 |
| nemplanáris egyezik | 48/48 |
| nemplanáris `UNRESOLVED` | 9 |

- A 9 nem érvényes szint a snakes önmetsző rétegei (105–110., 113–115.). Itt a robusztus planáris eredmény `ARRANGEMENT_AMBIGUOUS_MATERIAL`, a nemplanáris `UNRESOLVED`.
- **Kockázat:** a referenciasík-szeletelő ugyanezt a 9 szintet `VISIBLE_SLICE` (6) vagy `MULTI_CONTOUR_SLICE` (3) státusszal **használhatónak jelöli.** Saját láncépítése az önmetszést nem ismeri fel. Ezt nem javítottuk (a referenciasík-ág érintetlen); nyitott pont (15. fejezet).
- Az első két változat (`shared_api`, `shared_api_b`) felváltva. Az előjeles, majd az abszolút területösszeg nem anyagterület a referenciasík-láncok saját irányítása és a lyukas metszetek miatt, és a `shared_api_b` egyik oszlopa rossz hálón futott. A v3 a \|terület\| multihalmazt veti össze, és egyértelmű oszlopneveket használ.

## 8. Gyökérkönyvtári STL-ek

### 8.1 Golden-próba (`RUN/golden_b/`)

Az összes gyökérkönyvtári STL a `batch_slice.py` beállításaival:
- h 0,2, w 0,4, 20 %;
- `ROUNDED_RECTANGULAR_V1`, `HALF_WIDTH_INSET_V1`;
- dőlés 0, mozgás bekapcsolva.

Három út a `generate_planar_segments`-en át:
- `default`: nincs opció;
- `gr01`: `normalize_mesh` + `SectionNormalizer`;
- `robust`: `prepare_geometry` + `planar_kwargs()`.

Minden eredmény össze van vetve a GR-01 `golden_post`-tal. Kanonikus szakaszdigest: `GR01_SEGMENT_DIGEST_V1`, minden PathPoint float64 bitje.

| Modell | Előfeldolgozás | Alap | GR-01 mód | Robusztus | Robusztus = alap (bitre) | Idő (s) |
|---|---|---|---|---|---|---|
| `definy test snakes.stl` | `ACCEPTED` (10 lebegő lap, 0,0314 mm) | ERROR | ERROR | ERROR (105. réteg, `SELF_INTERSECTION` + `ARRANGEMENT_AMBIGUOUS_MATERIAL`) | – | 302,8 |
| `definy test.stl` | `UNCHANGED` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | igen | 254,4 |
| `modell.stl` | `UNCHANGED` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | igen | 7,7 |
| `modellsphere.stl` | `UNCHANGED` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | igen | 723,8 |
| `test.stl` | `UNCHANGED` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | igen | 7,5 |

**Összevetés a GR-01-gyel (`RUN/golden_b/comparison.json`) – mind az 5 modellen igaz:**
- a fájl-, reprezentáció- és geometria-hash azonos;
- az alapmód egyezik a GR-01 `default` eredményével: digest, illetve hibaszöveg és diagnosztikai kódok;
- a `gr01` mód egyezik a GR-01 `normalized` eredményével, és a hálórekord is azonos;
- a snakes alapmódú és GR-01 módú rétegpásztázása is azonos. Az alapmódban 32 hibás réteg van: `BRANCHED_GRAPH` 29, `SELF_INTERSECTION` 9, `ZERO_LENGTH_EDGE` 1. A GR-01 módban 9: `SELF_INTERSECTION`.

**Snakes, robusztus mód:**
- **Hálókapuk:**
  - Validálás: `VALID`. τ = 1,0695e-5 mm, max\|x\| = 106,95 mm.
  - Tanúsítvány előtte: 1626 csúcs / 3238 lap / 4862 él, 20 peremél, 10 nem sokaságú él, 0 zárt komponens.
  - Tanúsítvány utána: 1616 / 3228 / 4842, 0 peremél, 0 nem sokaságú él, 1 zárt, irányított sokaság. Genus 0, χ = 2, előjeles térfogat 70 877,97 mm³.
  - A változás pontosan a rekord szerinti: −10 lap, −10 csúcs, −20 él, −20 peremél, −10 nem sokaságú él. Tanúsítvány-sértés nincs.
  - Eltérés-audit: Hausdorff-korlát 0,03139 mm (határ 0,05). 10 eltávolított lap, egyik sem korlátlan. Új koordináta 0, új lap 0, csúcselmozdulás 0.
  - Döntés: `ACCEPTED`.
- **Metszetkapuk:**
  - Kanyarodási konszenzus: 526 elfogadott metszet, mind konzisztens.
  - GR-01 metszetszabály: `SUB_TOLERANCE_SECTION_SEGMENT_V1` 2 esemény (ez a 46. réteg), legnagyobb eltérés 9,73e-6 mm.
  - Elrendezés: 9 kísérlet, 9 `AMBIGUOUS_MATERIAL`, rekonstrukció 0.
- **Rétegpásztázás:** pontosan 9 hibás réteg (105–110., 113–115.), ugyanaz, mint a GR-01 módban.
  - Minden hibás réteg kódjai: `SELF_INTERSECTION` + `ARRANGEMENT_AMBIGUOUS_MATERIAL`.
  - Az 526 jó rétegen 1362 gyűrű van. A `HALF_WIDTH_INSET_V1` eltolás mindegyiken hibátlan.

**A snakes 9 önmetsző rétege, elrendezés szerint:**
- Rétegenként 1 valódi keresztezés (`PROPER_CROSSING`) van, és egy w = 2 (többszörösen fedett) régió.
- A kétértelmű terület (EO ≠ NZ) kicsi:

| Réteg | z (mm) | EO (mm²) | NZ = POS (mm²) | Kétértelmű (mm²) |
|---|---|---|---|---|
| 105 | 21,1 | 919,402043 | 919,402074 | 3,1e-5 |
| 106 | 21,3 | 920,134174 | 920,134237 | 6,3e-5 |
| 107 | 21,5 | 920,553367 | 920,553426 | 6,0e-5 |
| 108 | 21,7 | 920,567018 | 920,567040 | 2,2e-5 |
| 109 | 21,9 | 920,381625 | 920,381625 | 1,6e-9 |
| 110 | 22,1 | 920,100272 | 920,100272 | 1,6e-10 |
| 113 | 22,7 | 919,024955 | 919,024955 | 3,0e-9 |
| 114 | 22,9 | 918,899546 | 918,899546 | 1,0e-8 |
| 115 | 23,1 | 918,784559 | 918,784559 | 1,4e-9 |

- A háló iránya szerinti pozitív értelmezés és a nemnulla értelmezés itt megegyezik. A páros-páratlan értelmezés a w = 2 lebenyt üregnek venné.
- A kétértelmű lebeny legfeljebb 6,3e-5 mm². A konszenzus-szabály mégis elutasítja: a feladat szerint kétértelmű anyagrégió nem fogadható el, és egy STL sem kényszeríthető át.
- A NZ/POS kitöltés mint explicit szabály felhasználói döntés (15. fejezet).

### 8.2 `batch_slice.py` (`RUN/batch_default/`, `RUN/batch_robust/`)

Mindkét futás egymás után ment, a `script-root` futásfajtával (munkakönyvtár: a repó gyökere). Az 1-es kilépési kód várt: a `batch_slice.py` 1-gyel lép ki, ha bármelyik modell hibás.

| Modell | Alap (`batch_default`) | Robusztus (`--robust-geometry`) | Előfeldolg. | Hálójavítás | Metszetesemény | Elrendezés: elutasítva | Max. eltérés háló / metszet (mm) | Szeletelés alap / robusztus (s) |
|---|---|---|---|---|---|---|---|---|
| `definy test snakes.stl` | ERROR, 46. réteg, `ZERO_LENGTH_EDGE` | ERROR, 105. réteg, `SELF_INTERSECTION` (+ `ARRANGEMENT_AMBIGUOUS_MATERIAL`) | ACCEPTED | 10 | 2 | 1 | 0,03139 / 9,73e-6 | – |
| `definy test.stl` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | UNCHANGED | 0 | 0 | 0 | 0 / 0 | 82,4 / 80,1 |
| `modell.stl` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | UNCHANGED | 0 | 0 | 0 | 0 / 0 | 2,9 / 3,0 |
| `modellsphere.stl` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | UNCHANGED | 0 | 0 | 0 | 0 / 0 | 227,2 / 221,4 |
| `test.stl` | SLICED_GEOMETRY_ONLY | SLICED_GEOMETRY_ONLY | UNCHANGED | 0 | 0 | 0 | 0 / 0 | 3,4 / 3,2 |

- **Az alapmód reprodukálja a korábbi eredményeket.** A `batch_default` mezőre egyezik a felhasználó korábbi futásával (`headless_results/batch_slice/run_20261205_230711_223685/`) és a GR-01 `batch_default`-tal; a `slice_seconds` mező nincs az összevetésben.
  - A `layers.csv` mindhárom futásban azonos, a `summary.json` időzítés nélkül azonos.
- **A robusztus mód a 4 érvényes modellen egyezik az alapmóddal:** a mezők egyeznek, a `layers.csv` azonos, a döntés `UNCHANGED`, rekonstrukció 0.
  - A geometria-hash azonos, vagyis ugyanaz a háló ment tovább.
- **A snakes minden módban hibás:**
  - alapmód: 46. réteg;
  - GR-01 normalizált mód: 105. réteg;
  - robusztus mód: 105. réteg.
  - A robusztus mód első hibája egyezik a GR-01 normalizált móddal (`SELF_INTERSECTION`, 105. réteg, 1. komponens, 21 csúcs). Az elrendezés ezt kétértelműnek osztályozta.
  - Az „elutasítva: 1” azért 1, mert a `generate_planar_segments` az első hibás rétegnél megáll. A teljes pásztázás 9 réteget talál (8.1).
- Összes ellenőrzés: `RUN/compare/comparison.json` → `pass` = true (21/21 ellenőrzés).

## 9. Strukturált tudás

- **Modul:** `core.slicing.geometry_knowledge.GeometryKnowledgeStore`. Külön, csak bővülő SQLite (`GEOMETRY_REPAIR_KNOWLEDGE_V1`, séma v1).
- **Próba:** `RUN/knowledge/`. Kimenet: `geometry_repair_knowledge.sqlite`, `knowledge_export.json`, `knowledge_summary.json`.
- **Szabályok:** megváltoztathatatlanok. Egy azonosító egyszer regisztrálható; ugyanaz az azonosító más tartalommal elutasítva, a változott szabály új azonosítót kap (`_V2`).
- **Megfigyelések:** a kanonikus tartalom sha256-ja azonosítja őket, ezért ugyanaz a bizonyíték kétszer nem kerül be.
  - Minden megfigyelés `COMPUTED_GEOMETRY` bizonyíték, `NOT_QUALIFIED` fizikai státusszal. Ezt CHECK-megkötés kényszeríti ki.
- **Tartalom:**
  - 13 szabály: a 8 GR-01 szabály változatlan katalógussal, és az 5 GR-02 szabály;
  - 100 megfigyelés:
    - 36 a GR-01 `knowledge_records.json`-ból (csak olvasva);
    - 38 a golden_b robusztus rekordjaiból;
    - 26 a fixture-ök identitás-változatából.

| Szabály | Kimenet | Megfigyelés | Legnagyobb eltérés (mm) |
|---|---|---|---|
| `FINITE_COORDINATE_VALIDATION_V1` | VALID | 5 | – |
| `TOPOLOGY_CERTIFICATE_V1` | ACCEPTED | 1 | – |
| `REPAIR_DEVIATION_AUDIT_V1` | ACCEPTED | 1 | 0,03139 |
| `WINDING_CONSENSUS_AUDIT_V1` | CONSISTENT | 5 | – |
| `SECTION_ARRANGEMENT_V1` | AMBIGUOUS_MATERIAL / CONSISTENT / RECONSTRUCTED / TOUCHING_AT_POINT / ZERO_LENGTH_SEGMENT | 21 / 6 / 4 / 3 / 1 | 0 / 0 / 5,0e-7 / 0 / 5,0e-7 |
| `DANGLING_FLAP_FACE_V1` (GR-01) | APPLIED | 11 | 0,03139 |
| `SUB_TOLERANCE_SECTION_SEGMENT_V1` (GR-01) | ACCEPTED | 3 | 9,73e-6 |
| `SELF_INTERSECTION_V1` (GR-01) | REJECTED | 1 | 0 |
| – (modell- és esetszintű) | SLICED_GEOMETRY_ONLY / ERROR / EXPECTATION_MET | 8 / 2 / 28 | – |

- **Ellenőrzések:**
  - a második, teljes betöltés semmit nem ad hozzá;
  - az újranyitott fájl export-digestje azonos (`314ec5fb…`);
  - a bizonyítékszint csak `COMPUTED_GEOMETRY`, a fizikai státusz csak `NOT_QUALIFIED`;
  - a `learning_db/`-t egyik futás sem nyitotta meg.
- Az áthozatal az EVOLVE-01 tanulási adatbázisba továbbra is külön, explicit döntés.

## 10. Tesztek és registry

- **Új tesztmodul.** `core/slicing/test_geometry_robustness.py`, 32 teszt, 6 osztály:
  - `ArrangementFixtureTests` (10);
  - `SectionPipelineTests` (6);
  - `MeshGateTests` (8);
  - `SharedPreprocessTests` (4);
  - `KnowledgeStoreTests` (2);
  - `PreservationTests` (2).
- **A GR-01 modul** (`test_geometry_normalization.py`, 15 teszt) rögzítve van, nem változott.
- **Fixture-tábla.** A `FIXTURES` 26 bejegyzése: kategória, gyűrűk, verdikt, kanyarodási hisztogram, területek (EO, NZ, POS), gyűrűk utána, slicer-elvárás.
- **Transzformációk:** `identity`, `translate`, `rotate90`, `mirror_reversed`, `scale8`. Mindegyik egzaktságtartó.
- **Kizárt eszköz:** `numpy.testing` nincs, mert `lscpu` alfolyamatot indít, és az izolált driver blokkolja.

| Futás | Mit | Eredmény |
|---|---|---|
| `RUN/unit/` (izolált) | `test_geometry_normalization` + `test_geometry_robustness` | 47/47 OK, 0 kihagyás, 3,56 s |
| `RUN/wrapper_check/` | csak `tests/test_geometry_repair.py` | 1 wrapper + 47 gyermek, OK |
| `RUN/tests_pre/` | 18 célzott wrapper (`probes/test_select_pre.txt`) | 284 egyedi teszt, 0 hiba / 0 kihagyás, 116,7 s |
| `RUN/tests_post/` | ugyanaz + `tests/test_geometry_repair.py` (`probes/test_select_post.txt`) | 331 egyedi teszt (284 + 47), 0 hiba / 0 kihagyás, 121,6 s |
| `RUN/discover_pre/`, `discover_post/` | `--discover-only --suite pipeline` | 154 = registry → 155 = registry |

- **Előtte és utána:** a 18 korábbi wrapper gyermek-ID-hash-e és eredménye azonos, mind OK. Új gyermek a `test_geometry_repair`: 47 teszt, ID-hash `97f29e24…`, 4,45 s. Ez a futás a `test_geometry_robustness.py` jelenlegi tartalmát futtatta (`b1c696aa…`).
- **A 18 célzott wrapper:**
  - `planar_contour_topology`, `stl_import_regression`, `slice_cache_identity`;
  - `perimeter_offset`, `planar_infill`, `seam_selection`;
  - `extrusion_math`, `triangle_index`, `planar_layer_height`;
  - `layer_alignment`, `geometry_preserving_alignment`, `csv_pipeline`;
  - `model_identity`, `point_grid`, `path_topology`, `nonplanar_layers`;
  - `reference_plane_slicing_active`, `reference_layer_sequence_active`.
- Az eredmény `SUBSET_COMPLETED`, nem teljes regresszió. A GUI-tesztek nem futottak.

**Registry** (`scripts/test_id_registry.json`, követett fájl; `RUN/registry/`):
- Hash: `b2f904b9…` → `d08c9a95aa563b858b39e5c4c105cde9a2b1d93ecef15ab4c389e53573305d7a`, +130/−0 sor.
- `suite:pipeline`: 154 → 155 ID, a rendezés megmaradt, az alap-hash (`d411b320…`) változatlan. Új ID: `test_geometry_repair.ActiveGeometryRepairTests.test_active_geometry_repair`.
- Új gyermek-bejegyzés: `tests/test_geometry_repair.py`, 47 ID, `ids_sha256` `97f29e24…`, alap `e3b0c442…` (üres alap), aktív, `sanitized`. Osztályonként:
  - `MeshRuleCaseTests` 10;
  - `SectionRuleCaseTests` 5;
  - `ArrangementFixtureTests` 10;
  - `SectionPipelineTests` 6;
  - `MeshGateTests` 8;
  - `SharedPreprocessTests` 4;
  - `KnowledgeStoreTests` 2;
  - `PreservationTests` 2.
- 2 új változásbejegyzés (összesen 17), mindkettő `reviewed`: „PENDING: written by GEOMETRY-REPAIR-02; user review before any checkpoint”.
- Validálás: a `load_registry` minden scope-ot visszajátszik a befagyasztott alapjára; a gyermek-specifikáció rendben.
- A wrapper (`tests/test_geometry_repair.py`) a `test_path_bridge_01b` mintáját követő tükör-wrapper: `cp.verify_child(self, __file__, timeout=900)`.

## 11. Forrásváltozás

Az összes delta a GR-01 végállapotához képest készült.
- A GR-01 `slicer.py` állapotát a HEAD-ből és a GR-01 `source_change/slicer.diff`-ből rekonstruáltuk. A sha256 egyezik a feladat előtt rögzített `38f595d1…` értékkel.
- A `geometry_normalization.py` és a `batch_slice.py` alapja a GR-01 pillanatképe; mindkettő sha256-ja ellenőrizve.
- Részletek: `RUN/source_change/record.json`, diffek és pillanatképek.

| Fájl | Követett? | Változás | Sor (+/−) |
|---|---|---|---|
| `core/slicer.py` | igen | Ha a metszetszabály kéri (`wants_segment_faces`), a `_slice_contours` gyűjti a megmaradt vágások forráslap-indexét, és a `triangles`-szel együtt átadja; két docstring-bővítés. Alapértelmezésben (`section_normalization=None`) a viselkedés változatlan, a kimenet bitre azonos (8.1). | +16/−4 (a HEAD-hez képest összesen +36/−5) |
| `core/slicing/geometry_normalization.py` | nem (GR-01) | csak a véges bemenet ellenőrzése (3. fejezet) | +23/−4 |
| `batch_slice.py` | nem (a felhasználóé) | `--robust-geometry` (kizárja a `--normalize-geometry`-t); modellenként `geometry_preprocess.json`; 13 új `models.csv`-oszlop. Kapcsoló nélkül a kimenet változatlan (8.2). | +54/−1 |
| `scripts/test_id_registry.json` | igen | test-registráció (10. fejezet) | +130/−0 |
| `core/slicing/geometry_arrangement.py` | új | egzakt elrendezés, konszenzus-audit, irányítás a lapok alapján | 702 sor (`83616603…`) |
| `core/slicing/geometry_preprocess.py` | új | közös API, 5 szabály, kapuk, `RobustSectionNormalizer` | 763 sor (`ece07ba3…`) |
| `core/slicing/geometry_knowledge.py` | új | tudástár | 320 sor (`4a7ce1d8…`) |
| `core/slicing/test_geometry_robustness.py` | új | 32 teszt | 700 sor (`b1c696aa…`) |
| `tests/test_geometry_repair.py` | új | tükör-wrapper | 100 sor (`7ab97d9b…`) |

- **Változatlan:**
  - `reference_plane_slicing`, `nonplanar_layers`, `planar_contours`, `mesh_io`;
  - a `core/ui` fájlok;
  - `deposition_process.py`, `test_deposition_support.py`, `test_geometry_normalization.py`;
  - a GR-01 riport.
- **Hash-ek:**
  - `RobustnessPolicy`: `17a4ce9c…`;
  - GR-01 `NormalizationPolicy`: `5919927b…`, változatlan;
  - a golden_b-ben betöltött modulok: `slicer.py` `7a2a245a…`, `geometry_preprocess.py` `ece07ba3…`.

## 12. Kiindulás, izoláció, állapot

- **Kiindulás:**
  - HEAD `46831e66` (`evolve-03`), tag `math-01-20`;
  - üres index.
- **Ismert, korábbi eltérések** (változatlanok, teljes sha256-tal rögzítve):
  - a 4 `core/ui` fájl;
  - a FUNCTIONAL-DEMO-03 `deposition_process.py` (`969e47df…`) és `test_deposition_support.py` (`052f29f9…`);
  - a GR-01 `test_geometry_normalization.py` (`e6323579…`) és riportja (`9ab1b30e…`).
- **Állapotfelvételek:** `RUN/preflight/state_pre.json` és `state_post.json`. Mindkét felvétel PASS, 18/18 ellenőrzés (`RUN/summary.json` → `state`). Utána:
  - HEAD, ág, tag, üres index változatlan;
  - követett módosítás: a korábbi 6 (4 `core/ui`, `deposition_process.py`, a GR-01 óta módosított `slicer.py`) és a `scripts/test_id_registry.json`;
  - változatlan: a rögzített fájlok, a UI-drift, a történeti bizonyítékfák (GR-01 187, FD-01 226, FD-02 125, FD-03 178, `batch_slice` 11 fájl, fájlonkénti hash), a gyökér-STL-ek, a tanulási DB stat-értékei és a `config-v1.2`;
  - új nem követett fájl csak a 6 tervezett: 5 forrás- és tesztfájl, valamint ez a riport;
  - megváltozott nem követett fájl csak a `batch_slice.py` és a `geometry_normalization.py`;
  - pycache nincs.
- **Betöltött forrás.** A futások által betöltött első féltől származó forrás (36 fájl) a HEAD-del azonos, kivéve a 7 engedélyezettet: `slicer.py`, a 3 új modul, `geometry_normalization.py`, `test_geometry_normalization.py`, `test_geometry_robustness.py`. A `core.ui` nem töltődött be.
- **Izoláció:**
  - Minden szkript-futás driveren ment. A `probes/run_script.py` a FUNCTIONAL-DEMO-01–03 és a GR-01 driverének bájtazonos másolata; a `probes/run.sh` a GR-01 indítója, csak a fejléce más.
  - Írás csak a futás saját könyvtárába és a rendszer temp-könyvtárába; alfolyamat nem indulhat, a csak olvasó git kivételével.
  - Környezet: `FIVEAXIS_MACHINE_PROFILE` és `PYTHONPATH` törölve, `-I -B`.
  - A `batch_slice.py` a `script-root` fajtával futott (munkakönyvtár: a repó gyökere).
  - A tesztfutások (`scripts/run_tests.py`) nem a driveren mentek, hanem a megszokott módon: `-I -B`, a profil törölve.
- **Felváltott és megszakított futások:**
  - `shared_api` és `shared_api_b` felváltva (7. fejezet);
  - a `golden` megszakadt (15. fejezet, 10. pont).

## 13. Számítási költség

| Futás | Fal-idő (s) | Megjegyzés |
|---|---|---|
| `registry` | 6,5 | registry-javaslat + validálás |
| `unit` | 7,8 | 47 teszt (3,56 s) |
| `fixtures` | 8,1 | 181 elrendezés-sor + 26 × 3 slicer-sor |
| `synthetic_gr01` | 5,9 | GR-01 szintetikus próba, 28 eset |
| `shared_api` / `_b` / `_c` | 47,8 / 27,8 / 62,7 | az első kettő felváltva |
| `golden` | – | ~24,7 perc után kívülről leállítva, kimenet nincs |
| `golden_b` | 1296,9 | modellenként: snakes 302,8, `definy test` 254,4, `modell` 7,7, `modellsphere` 723,8, `test` 7,5 |
| `knowledge` | 0,9 | – |
| `batch_default` | 345,4 | szeletelés: 82,4 + 2,9 + 227,2 + 3,4 s (snakes: hiba) |
| `batch_robust` | 346,4 | szeletelés: 80,1 + 3,0 + 221,4 + 3,2 s (snakes: hiba) |
| `compare` | 0,04 | – |
| `tests_pre` / `tests_post` | 116,7 / 121,6 | a suite saját mérése (unittest-összesítő: 114,5 / 119,3 s) |

**A golden_b módjainak ideje (s): alap / GR-01 / robusztus.**
- `definy test`: 85,9 / 82,9 / 83,1;
- `modellsphere`: 240,1 / 235,7 / 234,0;
- `modell`: 2,8 / 2,3 / 2,5;
- `test`: 2,8 / 2,3 / 2,3.

**Értelmezés:**
- Az érvényes modelleken a robusztus mód többletköltsége nem mérhető. A különbségek a zajon belül vannak, a robusztus mód többször gyorsabb is.
  - Ugyanez a batch-ben: `modellsphere` 227,2 / 221,4 s.
  - Célzott, ismételt költségmérés nem készült.
- A snakes idejei nem összemérhetők: a módok más-más rétegig jutnak. A 302,8 s-os modellidő túlnyomórészt a próba saját rétegpásztázása (3 pásztázás, valamint `HALF_WIDTH_INSET_V1` eltolás minden elfogadott rétegen).
- Az első, megszakított `golden` lassabb volt (snakes 599,6 s, `definy test` 410,8 s), mert vele párhuzamosan futott több másik próba is (loadavg 86-ig). A `golden_b` egyedül futott.

## 14. Futások és pontos parancsok (a repó gyökeréből)

```zsh
RUN=headless_results/geometry_repair_02/run_20261206T0837Z_robustness
ENV="env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0"
# állapot előtte
$ENV .venv-dev/bin/python -I -B $RUN/probes/state.py pre $RUN/preflight/state_pre.json
# célzott tesztek és felfedezés előtte (18 wrapper)
$ENV .venv-dev/bin/python -I -B scripts/run_tests.py $(cat $RUN/probes/test_select_pre.txt) --out $RUN/tests_pre
$ENV .venv-dev/bin/python -I -B scripts/run_tests.py --discover-only --suite pipeline --out $RUN/discover_pre
# --- forrásmódosítás: geometry_arrangement/preprocess/knowledge.py, test_geometry_robustness.py,
#     geometry_normalization.py (véges bemenet), slicer.py (horog), batch_slice.py (--robust-geometry) ---
$RUN/probes/run.sh script registry   $RUN/probes/registry_update.py $RUN/registry     # + tests/test_geometry_repair.py
$ENV .venv-dev/bin/python -I -B scripts/run_tests.py --select tests/test_geometry_repair.py --out $RUN/wrapper_check
$RUN/probes/run.sh script unit       $RUN/probes/run_unit.py $RUN/unit core.slicing.test_geometry_normalization core.slicing.test_geometry_robustness
$RUN/probes/run.sh script fixtures   $RUN/probes/fixtures.py $RUN/fixtures
$RUN/probes/run.sh script synthetic_gr01 headless_results/geometry_repair_01/run_20261205T2236Z_normalization/probes/synthetic.py $RUN/synthetic_gr01
$RUN/probes/run.sh script shared_api   $RUN/probes/shared_api.py $RUN/shared_api     # felváltva
$RUN/probes/run.sh script shared_api_b $RUN/probes/shared_api.py $RUN/shared_api_b   # felváltva
$RUN/probes/run.sh script shared_api_c $RUN/probes/shared_api.py $RUN/shared_api_c
$RUN/probes/run.sh script golden     $RUN/probes/golden.py $RUN/golden               # kívülről leállítva, kimenet nélkül
$RUN/probes/run.sh script golden_b   $RUN/probes/golden.py $RUN/golden_b
$RUN/probes/run.sh script knowledge  $RUN/probes/knowledge.py $RUN/knowledge
$RUN/probes/run.sh script-root batch_default batch_slice.py --out-root $RUN/batch_default
$RUN/probes/run.sh script-root batch_robust  batch_slice.py --robust-geometry --out-root $RUN/batch_robust
$RUN/probes/run.sh script compare    $RUN/probes/compare.py $RUN/compare
# célzott tesztek és felfedezés utána (19 wrapper)
$ENV .venv-dev/bin/python -I -B scripts/run_tests.py $(cat $RUN/probes/test_select_post.txt) --out $RUN/tests_post
$ENV .venv-dev/bin/python -I -B scripts/run_tests.py --discover-only --suite pipeline --out $RUN/discover_post
# állapot utána, összesítés
$ENV .venv-dev/bin/python -I -B $RUN/probes/state.py post $RUN/preflight/state_post.json
.venv-dev/bin/python -I -B $RUN/probes/finalize.py
```

Használat a saját gépen: `.venv-dev/bin/python -I -B batch_slice.py --robust-geometry`. Kimenet: `headless_results/batch_slice/run_*/`, modellenként `geometry_preprocess.json`. A kapcsoló kizárja a `--normalize-geometry`-t.

## 15. Korlátok, kockázatok, nyitott döntések

1. **A snakes 9 önmetsző rétege (105–110., 113–115.).**
   - A modell a robusztus előfeldolgozással sem szeletelhető. Ez szándékos, a feladat szerint egy STL sem kényszeríthető át.
   - Minden rétegen egyetlen valódi keresztezés és egy w = 2 lebeny van. A kétértelmű terület legfeljebb 6,3e-5 mm²; a NZ és a POS itt egyezik.
   - Lehetőségek, mindegyik a felhasználó döntése:
     - (a) a forrás-STL javítása CAD-ben (egyesítés, újrahálózás);
     - (b) egy explicit, opt-in kitöltési szabály új azonosítóval (pl. NZ = POS esetén, korlátos kétértelmű területtel). Ez rögzítené a jelenleg elutasított értelmezést;
     - (c) 3D-s egyesítés (mesh boolean) a szeletelés előtt.
2. **A referenciasík-szeletelés használhatónak jelöli az önmetsző metszeteket.**
   - A snakes 9 rétegét `VISIBLE_SLICE` (6) és `MULTI_CONTOUR_SLICE` (3) státusszal adja vissza. Ugyanezen a szinten a planáris robusztus mód elutasít, a nemplanáris `UNRESOLVED`.
   - A referenciasík-ágat a feladat nem módosította. Ha ott is kell elrendezés-ellenőrzés, az a `SLICE_ALGORITHM_VERSION` emelésével jár (TASK-MATH-04).
3. **Katalógushiány.**
   - A `SECTION_ARRANGEMENT_V1` katalógusbejegyzés `reject_if` listájából hiányzik a `ZERO_LENGTH_SEGMENT`.
   - A működés zárt: az elrendezés ilyenkor `ZERO_LENGTH_SEGMENT` verdiktet ad, a metszet `ARRANGEMENT_ZERO_LENGTH_SEGMENT` kóddal elutasítva marad (`thin_sliver_half_tau`). Hiányos tehát csak a katalógus szövege.
   - Nem javítottuk, mert a lefutott bizonyítékok ezzel a modulváltozattal készültek. A tudástárban a szabályok megváltoztathatatlanok: a javítás új azonosítót (`SECTION_ARRANGEMENT_V2`) igényel, vagy egy döntést arról, hogy a tartós importálás előtt a V1 még módosítható.
4. **Az alapmód implicit páros-páratlan értelmezése.**
   - Az alapértelmezett planáris szeletelő elfogad két olyan metszetet, amelyet a háló iránya cáfol: az azonos irányú egymásba ágyazást és a fordított beágyazást.
   - Ezeket csak a robusztus mód utasítja el (`WINDING_CONSENSUS`). A valódi STL-ek között ilyen nem fordult elő (526/526 konzisztens a snakes-en; a többi modell `UNCHANGED`, bitre azonos).
   - Dönteni kell, legyen-e a robusztus mód az alapértelmezés.
5. **Registry-áttekintés.** A `scripts/test_id_registry.json` két új változásbejegyzése „PENDING: written by GEOMETRY-REPAIR-02; user review before any checkpoint”. Checkpoint előtt át kell nézni.
6. **Bekapcsolás a termékben.**
   - A `load_stl`, a GUI és a headless panel nem használja az előfeldolgozást. Csak a `batch_slice.py --robust-geometry` és a közvetlen API-hívás.
   - A nemplanáris és a referenciasík-ág csak a `mesh_data()`-t kapja meg, a saját metszetvalidátorával.
7. **Policy-paraméterek.** Mindegyik abszolút vagy rögzített, és döntést igényel, hogy így maradjon-e, vagy a vonalszélességből, illetve a τ-ból származzon:
   - `max_mesh_deviation_mm` = 0,05 mm;
   - a GR-01 `max_flap_height_mm` = 0,05 mm;
   - `min_ulps_per_resolution` = 16;
   - elrendezési keret: 50 000 él, 10 000 érintkezés.
8. **Költség.**
   - Az egzakt (`Fraction`) elrendezés csak a hibás metszeteken fut (a snakes-en 9-szer). A keretet egyetlen valós modell sem érte el.
   - Nagy, sok keresztezést tartalmazó metszetekre nem mértünk költséget.
9. **Tudástár.**
   - A `geometry_repair_knowledge.sqlite` csak a `RUN/knowledge/` alatt létezik.
   - Tartós helye (pl. a `learning_db/` mellett) és az EVOLVE-01 adatbázisba való áthozatal külön döntés; az utóbbit a SAFE-only szabály korlátozza.
10. **Megszakított futás.**
    - Az első golden-futás (`golden`) 2026-12-06 09:29:54Z-kor kívülről leállt, mert a munkamenet megszakadt. Addig 3/5 modell volt a konzolnaplóban, kimenet nem készült.
    - A `golden_b` ugyanazzal a változatlan `golden.py`-jal ismételte meg. A két futás közös modelljein (snakes, `definy test`, `modell`) a státusz és a döntés azonos.
11. **A tesztmodul fájlideje.**
    - A `test_geometry_robustness.py` módosítási ideje 09:29:38Z, a `unit` futás (09:05Z) utáni. Ugyanekkor szakadt meg a munkamenet.
    - A futás előtti tartalom-hash nincs rögzítve, ezért nem igazolható, hogy a tartalom azonos.
    - A tesztek száma (32) változatlan. A `tests_post` a jelenlegi tartalmat futtatta, és a 47 gyermekteszt mind átment (10. fejezet). A jelenlegi tartalom pillanatképe és sha256-ja: `RUN/source_change/`.
12. **Nincs gépi minősítés.** Csak geometriai előfeldolgozás és szeletelés futott. Ütközés-, mozgás- és extrudálás-ellenőrzés nem; G-code nem készült.

## 16. Kimenetek (`RUN/`)

| Útvonal | Tartalom |
|---|---|
| `probes/` | `run.sh`, `run_script.py` (driver), `state.py`, `registry_update.py`, `run_unit.py`, `fixtures.py`, `shared_api.py`, `golden.py`, `knowledge.py`, `compare.py`, `finalize.py`, `test_select_pre.txt`, `test_select_post.txt` |
| `preflight/state_pre.json`, `state_post.json` | állapotfelvételek |
| `tests_pre/`, `tests_post/`, `discover_pre/`, `discover_post/`, `wrapper_check/` | célzott tesztfutások és felfedezés |
| `registry/` | registry-javaslat, gyermek-ID-k, validálás |
| `unit/` | az új és a GR-01 tesztmodul |
| `fixtures/` | `fixture_matrix.json`/`.csv`, `pipeline.csv` |
| `synthetic_gr01/` | GR-01 szintetikus próba az új forráson |
| `shared_api/`, `shared_api_b/` (felváltva), `shared_api_c/` | közös API összevetés |
| `golden/` (üres, megszakítva), `golden_b/` | referencia-szeletelés 3 módban, rétegpásztázás |
| `knowledge/` | `geometry_repair_knowledge.sqlite`, export, összesítő |
| `batch_default/`, `batch_robust/` | `batch_slice.py` futások |
| `compare/` | `comparison.json`, `verdicts.csv` |
| `source_change/` | diffek a GR-01 végállapotához és a HEAD-hez, pillanatképek, `record.json` |
| `runs.csv`, `cost.csv`, `summary.json`, `checksums.sha256` | összesítők |
| `*.console.log` | konzolnaplók futásonként |
