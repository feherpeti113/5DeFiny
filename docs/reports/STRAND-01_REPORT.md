# STRAND-01 – Geometria-, orientáció- és szál-integráció

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `b2f4e15a` (tag `bead-scheduling-01`) + nem véglegesített munkafa · 2026-12-10
**Gépprofil:** `config-v1.2` (alapértelmezett). A validált gépgeometria (`fiveaxis_machine_geometry_v1_2.json`) **nem változott**.
**Előzmény:** [STRAND-00](STRAND-00_REPORT.md), ennek 6. fejezete javasolta a STRAND-01-et (A1–A7 elfogadási feltételek).
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a hivatkozások ehhez képest relatívak. A `tests/`, a `scripts/` és a `headless_results/` a repó gyökerében van.
**Fizikai státusz:** `NOT_QUALIFIED`. Gépi parancs, G-kód és export nem készült. Gyártásra **nem** kész.

## Eredmény

**Elkészült a szál-réteg (opt-in, élő hívó nélkül) a meglévő kernelek fölött.** A rétegek ezentúl csak geometriát írnak le. A régió, a réteg, a metszet, a sziget, a szál, az orientáció, a póz és a végrehajtás egymástól függetlenül, determinisztikus azonosítóval címezhető. A generálási sorrend csak attribútumként marad meg.

| Követelmény | Állapot | Bizonyíték |
|---|---|---|
| Determinisztikus REGION, SECTION, ISLAND, LAYER, STRAND, ORIENTATION, POSE, EXECUTION azonosítók | KÉSZ | 3. fejezet; `IdentityTests` (5 teszt) |
| S0/S1/S2 megtartása, egymástól függetlenül dőlő rétegek és szigetek | KÉSZ | 4. fejezet; `SectionTests` (5 teszt) |
| A dőléstérkép, az orientáció-mintavétel és a metszetdefiníciók újrahasznosítása | KÉSZ | 5. fejezet; `OrientationTests` (10 teszt) |
| Metszetenként, szigetenként és szálanként több megvalósítható orientáció-jelölt | KÉSZ | 5.1 |
| Tárolt mezők: dőlésszög, azimut, felületi normális, referenciamagasság, Z1/Z2/Z3, szabad távolság | KÉSZ | 5.2 |
| Az orientáció-azonosító nem függ az XY helytől, a rétegszámtól és a végrehajtási sorrendtől | KÉSZ | 3. fejezet; `test_orientation_identity_is_free_of_position_layer_and_order` |
| Változó orientáció térbeli szál mentén | KÉSZ, de az extrudálás közbeni pózváltás tiltott | 5.5; `SpatialTests` (4 teszt) |
| M17, M19, M20 és `bead_scheduling` újrahasznosítása | M17, M19, `bead_scheduling`: KÉSZ; M20: csak a szemantikája | 8. fejezet |
| Hagyományos rétegenkénti kompatibilitás | KÉSZ | 7. fejezet; bitazonos adapter, a hagyományos sorrend megengedett |
| Gépdinamika konfigurálható profilparaméterként, ideiglenes jelöléssel | KÉSZ (`PROVISIONAL`) | 6. fejezet; `DynamicsTests` (5 teszt) |
| Lerakási paraméterek (0,4 mm fúvóka, lekerekített keresztmetszet, 75/50 % átfedés, 0,5 / 5 mm, tiltott alátámasztatlan indítás) | KÉSZ (`PROVISIONAL`) | 9. fejezet; `SupportTests` (8 teszt) |
| Szál-függőségek ellenőrzése | KÉSZ; az építhetőség terjesztése nyitott (12.3) | 10. fejezet; `GraphTests` (4 teszt) |

**Tesztek:** 41 célzott teszt fut le helyben, mind sikeres. 36 a gyermekprotokollos csomagolón át (pipeline), 5 a machine csomagban. Kihagyás nincs. A tesztregiszterben 3 új változásbejegyzés van, mind `PENDING`, a tulajdonos jóváhagyására vár (11. fejezet).

**Próbafuttatás valós modelleken** (random-part, snakes; 12. fejezet):
- **Hagyományos kompatibilitás:** a PLANAR szál-modell összesítői (rétegek, rendben lévő és nem eldöntött rétegek, kerület, kitöltés, térfogat) mindkét modellen pontosan egyeznek a SLICE-TRIAL-02 PLANAR sorával.
- **Gráf:** mindkét gráf körmentes, és a hagyományos sorrend 0 sértéssel megengedett. A random-parton minden szál (8923) elfogadott. A snakes-en 124 szál elutasított: a 9 hiányzó metszet körül (20,2–23,4 mm) és a modell tetején (100,6–106,9 mm).
- **Egyezés a `bead_scheduling`-gel:** a SUPPORT élek egységszinten egyeznek, 3 tételesen indokolt kivétellel (a hiányzó rétegeken átívelő élek).
- **Fő tanulság:** a támaszítélet szálanként helyi. A snakes 10 329 elfogadott szála (a 23,6 mm fölötti modell egésze) tranzitívan egy elutasított szálra épül, ezért az építhetőséget (minden ős elfogadott) a STRAND-02-nek kell érvényesítenie.
- **Orientációk:** vízszintes rétegeknél minden metszet és sziget NOMINAL jelöltje megvalósítható. 10°-os S1/S2 rétegeknél a modell alsó részén (S1: 21 mm alatt) `ACTUATOR_LIMIT`.
- **M19 lánc:** változó orientáció a csomón át, `BLOCKED_TRANSITION`, állás-és-fordulás becslés 1,69 s.

**Mellékhatás nincs.** A változás előtt rögzített 135 fájlból 134 hash-e változatlan. Az egyetlen eltérés a `scripts/test_id_registry.json`, ez szándékos: csak bővült (13. fejezet).

**Nem történt:** GUI-változás, commit, teljes regresszió, STRAND-02, felhőfuttatás. Kézi STL-szeletelésre nem volt szükség, a headless lánc elég volt (14. fejezet).

## 1. Új és módosított fájlok

| Fájl | Típus | Tartalom |
|---|---|---|
| `slicing/strand_graph.py` | új, 1126 sor | Azonosítók, rekordok (Region/Layer/Section/Island/Strand), `build` (rétegcsaládokból szálak), `strands_from_m19` (M19 láncok), támasz-szabály, függőségi gráf, hagyományos végrehajtás, orientációk csatolása |
| `slicing/strand_orientation.py` | új, 669 sor | Orientáció- és pózazonosító, jelöltek (NOMINAL + GRID), `PoseEvaluator`, dőléstérkép-olvasó, állomásprofil (változó orientáció) és láncprofil |
| `machine/machine_dynamics.py` | új, 206 sor | `MachineDynamics`, `load_dynamics`, trapéz- és JOINT_LINEAR időbecslés |
| `../../config/machine_dynamics/config-v1.2.json` | új | A tulajdonos dinamikatáblázata, `PROVISIONAL`, a geometriai konfiguráció SHA-256-jához kötve |
| `slicing/test_strand_integration.py` | új, 36 teszt | Azonosító, metszet, orientáció, támasz, gráf, térbeli szál |
| `machine/test_machine_dynamics.py` | új, 5 teszt | Dinamikaprofil |
| `tests/test_strand_integration.py` | új | Gyermekprotokollos csomagoló (pipeline csomag) |
| `scripts/strand_01_trial.py` | új | Próbafuttatás valós STL-eken (headless) |
| `scripts/test_id_registry.json` | módosított | +5 machine, +1 pipeline azonosító, új gyermekbejegyzés 36 azonosítóval, 3 `PENDING` változás |

Meglévő forrásmodul nem változott. Az új modulokat semmi nem hívja a termékből (GUI, `fiveaxis_headless.py`).

## 2. Architektúra

```
mesh ── REGION ── LAYER (két határsík, tetszőleges dőlés) ── SECTION ── ISLAND ── STRAND
                                                                          │         │
                                                       ORIENTATION-jelöltek    ORIENTATION-jelöltek
                                                       (POSE-okkal)            (örökölt / állomásonként)
STRAND-ok ── függőségi gráf (SUPPORT / SHADOW / ANCHOR) ── EXECUTION (sorrend + varrat + irány + orientáció)
```

- **A réteg geometria, nem sorrend.** A réteg két határsíkja (magasság és meredekség a lemez koordináta-rendszerében) adja az azonosítóját. A rétegszám, a sorozatbeli `seq-…-L0007` név és a szál indexe csak a `source` attribútumban él.
- **Bármely síkcsalád bemehet:** az S0/S1/S2 referenciasorozat (`layers_from_sequence`), az `adaptive_layers` családjai vagy a `region_slicing` régiói, mindegyik a saját síkjaival.
- **A szálakat a meglévő generátor adja:** `layer_toolpath` (metszet → fél szélességű befelé tolás → lyuktudatos kitöltés; a varratot a MATH-07 adja). Térbeli szál M19 gyöngyrekordokból vagy normálisokkal adott polyline-ból.
- **A végrehajtás külön objektum.** A varratpont, az irány és az orientáció nem része a szál azonosítójának, hanem a végrehajtásé.

## 3. Azonosítók (`FIVEAXIS_STRAND_IDS_V1`)

Minden azonosító: előtag + egy kanonikus JSON-dokumentum SHA-256-jának első 24 hexa jegye. A lebegőpontos számok `float.hex` alakban kerülnek be (bitpontosan), a tömbök float64 bájtjaik SHA-256-jaként. Listapozíció, rétegszám és végrehajtási sorrend egyik azonosítóban sincs.

| Entitás | Előtag | Mi alkotja | Invariancia |
|---|---|---|---|
| REGION | `reg-` | mesh SHA-256 + a régió definíciója (teljes modell vagy `region_slicing` rekord) | |
| LAYER | `lay-` | mesh + régió + a két határsík (magasság, gx, gy) | rétegszámtól független |
| SECTION | `sec-` | réteg + vágási hely (share, level) + a gyűrűk kanonikus kivonatai, rendezve | a gyűrűk sorrendjétől és kezdőpontjától független |
| SECTION (sikertelen) | `sec-` | réteg + státusz + a próbálkozások listája | a hibás metszet is rögzül, nem esik ki |
| ISLAND | `isl-` | metszet + a sziget gyűrűi (külső gyűrű és lyukak), kanonikusan | |
| STRAND | `str-` | fajta, nyitott/zárt, kanonikus középvonal (gyöngytetők), vastagság, normálisok, szélesség, keresztmetszet-modell | zárt hurok: bármely varratból és bármely irányból ugyanaz; nyitott szál: mindkét végéből ugyanaz |
| ORIENTATION | `ori-` | konvenció (`BED_TILT_AZIMUTH_V1`) + (dőlés, azimut) 1e-9°-ra kerekítve; vízszintes ágynál az azimut 0 | helytől, rétegtől és sorrendtől független |
| POSE | `pos-` | gép-ujjlenyomat + orientáció-azonosító + Z1/Z2/Z3 1e-9 mm-re kerekítve | a fej XY helye nem része |
| EXECUTION | `exe-` | szabály + rendezett (szál, kezdőcsúcs, irány, orientáció) lista | ez az egyetlen sorrendfüggő azonosító |
| GRAPH | `grf-` | csomópontok + élek + a lerakási paraméterek SHA-256-ja | a bemeneti sorrendtől független |

Tesztelt tulajdonságok (`IdentityTests`):
- egy hurok azonosítója nem függ a varrattól és az iránytól, a normálisok és a vastagság pedig a saját szakaszukkal együtt fordulnak;
- a lépések sorrendjét megkeverve ugyanazok az azonosítók jönnek ki; egy máshová tett, egyébként azonos szál más azonosítót kap;
- az orientáció-azonosító a 360°-os átfordulásra és a vízszintes ágy azimutjára invariáns; a pózazonosító a gépre és a motorállásra érzékeny;
- a végrehajtás-, régió- és rétegazonosítók a fenti szabályokat követik.

## 4. Metszetek: S0/S1/S2 és egymástól független dőlés

- **S0/S1/S2 megmarad.** A `reference_layer_sequence` sorozat síkjai változatlanul lesznek rétegek (`layers_from_sequence`); a síknormális egyezik a referenciával. A szálak a saját dőlt síkjukon fekszenek (`test_strands_lie_on_their_tilted_planes`).
- **Bitazonos adapter.** A szálak pontjai, vastagsága és térfogata bitre egyezik a `layer_toolpath.layer_path` kimenetével (`test_strands_are_the_generated_beads_bit_for_bit`).
- **Egymástól független dőlésű szigetek.** Két torony, régiónként saját síkcsaláddal: a bal vízszintes, a jobb előbb vízszintes, majd 10°-ra dől (`Family`). A jobb régió szigetei saját orientációkat kapnak, amelyek a bal régióban nem fordulnak elő (`test_independently_tilted_islands`, `test_islands_have_their_own_orientations`).
- **A sikertelen metszet rögzül.** Ha egy régió adott síkján nincs anyag, a metszet státusszal és a próbálkozások listájával kerül be, nem tűnik el (`test_unclaimed_section_is_recorded_not_dropped`).

## 5. Orientációk és pózok

### 5.1 Jelöltek

| Fajta | Mi ez | Lerakási státusz |
|---|---|---|
| `NOMINAL` | Az orientáció, amelynél a szerszámtengely a felületi normális (EVOLVE-02B `solve_plate_orientation`, profil-IK, maradék ≤ 1e-9°) | `KERNEL_VALIDATED`: minden validált lerakási kernel (M06/M19/M20, PATH-BRIDGE) ezt feltételezi |
| `GRID` | A meglévő mintavételező (`orientation_range.AdaptiveOrientationSampler.angle_grid`; dőlés 2,5°, azimut 30°) azon csomópontjai, amelyek tengelye legfeljebb `max_deviation_deg` (5°, `PROVISIONAL`) szöget zár be a normálissal | `NOT_QUALIFIED_DEVIATED`: a gép tarthatja, de egyetlen kernel sem modellez nem merőleges szerszámot |

Jelöltszám: legfeljebb 13 (a NOMINAL + a legközelebbi rácspontok), profilparaméter (`OrientationPolicy.max_candidates`).

### 5.2 Tárolt mezők (jelöltenként)

`orientation_id`, `kind`, `tilt_deg`, `azimuth_deg`, `surface_normal`, `tool_axis`, `deviation_deg`, `reference_height_mm`, `status` és `reasons`, `poses` (pózazonosító, Z1/Z2/Z3, a lemez tetejének világ-Z-je), `z_range_mm` (Z1/Z2/Z3 tartomány), `xy_range_mm`, `plate_z_world_mm`, `clearance_mm` és `clearance_pair` (melyik gépalkatrész-pár a legszorosabb), `clearance_scope`, `tilt_map`, `deposition`, `max_round_trip_mm` (IK → FK visszaszámolás hibája).

A szabad távolság (clearance) érvényességi köre:

| `clearance_scope` | Mikor | Mit állít |
|---|---|---|
| `STATIC_WHOLE_ENTITY` | NOMINAL síkon: a lemez áll, csak a fej mozog | a teljes entitásra igaz (a fej bárhol a célpontok XY téglalapjában) |
| `EXTREME_POSES` | eltérített szerszám sík felületen: a motoroknak mozogniuk kell | csak a szélső pózokban számolt, közte nem bizonyíték |
| `INHERITED_FROM_CONTAINING_ENTITY` | sík szál, amely a sziget jelöltjeit örökli | a sziget korlátja; a szál saját pózai a `ContourMapper.map_point`-ból jönnek |

A pózok számítása a meglévő sémát követi (`adaptive_layers.LayerMachine.layer`): célpont = gyöngytető + csúcstávolság a tengely mentén; IK `apply_local_target` szerint; a szélső célpontok a `ContourMapper.map_point`-on (IK + független FK visszaszámolás) mennek át. Az örökölt pózok egyeznek a `map_point` eredményével (`test_inherited_poses_are_those_of_the_mapper`, 1e-6 mm).

### 5.3 Dőléstérkép (TASK-02.7.2) újrahasznosítása

- **Csak a saját gépére töltődik be.** A térkép rögzített gép-, világ- és regiszter-ujjlenyomata, valamint a konfigurációja egyezzen az aktív profiléval. Bármely azonosító-kulcs eltérése `IDENTITY_MISMATCH`; alkatrész-regiszter nélküli (legacy) profilnál `TILT_MAP_NO_IDENTITY`; hiányzó vagy csonka térkép `MISSING` / `INCOMPLETE` (`test_tilt_map_is_reused_only_for_its_own_machine`).
- **A nyers csomópontokat olvassa.** Egy jelöltnél a térképet a közrefogó rácspontokon (azimut, lemezmagasság) nézi. `VALID` csak akkor, ha minden közrefogó csomóponton a dőlés egy érvényes intervallumon belül van. A kerekítés és a pontatlan intervallumvég `UNKNOWN`-t ad (`test_tilt_map_reads_the_raw_nodes`: [0, hi] intervallum, hi/2-nél VALID, hi + 0,5-nél NOT_VALID, pontosan hi-nél UNKNOWN, 4 közrefogó csomópont, tartományon kívül OUT_OF_RANGE).
- **Csak burkoló, nem helyettesíti a számolt szabad távolságot.** A térkép „a fej bárhol” burkoló az ellenőrzött alkatrészekre. A `TILT_MAP_VALID` azt jelenti, hogy egyetlen ellenőrzött alkatrész sem sérti a szabad távolságát, bárhol is a fej. Ezt teszt rögzíti: `TILT_MAP_VALID` ⇒ számolt clearance ≥ 0 (`test_tilt_map_valid_never_contradicts_the_clearance`). A `NOT_VALID` viszont nem bizonyít ütközést a tényleges fejhelyzetre: a térkép konzervatív, ezért előfordul `NOT_VALID` megvalósítható jelöltnél. Azimut-csomópontok között nem bisszektál (02.7.5: ≤ 0,73 mm). A térkép ezért a számolt clearance **mellett** rögzül, nem helyette.

### 5.4 A gép elérése: alacsony lemezmagasságon a dőlés nem érhető el

A `config-v1.2` aktuátortartománya 7…300 mm, a dőléskorlát 30°. Egy 20 × 20 mm-es sík felület NOMINAL jelöltje dőlés és a felület magassága (lemezkoordináta) szerint, 30°-os azimuttal (`headless_results/strand_01/probe_feasibility/`):

| Dőlés | 3 mm | 10 mm | 20 mm | 30 mm | 40 mm | 60 mm | 100 mm |
|---|---|---|---|---|---|---|---|
| 0° | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 5° | ✓ (térkép: NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ | ✓ | ✓ | ✓ |
| 10° | ✗ clearance: lemez / fejburkolat (−1,23 mm) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ | ✓ |
| 15° | ✗ `ACTUATOR_LIMIT` | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ |
| 20° | ✗ `ACTUATOR_LIMIT` | ✗ `ACTUATOR_LIMIT` | ✗ clearance: lemez / CoreXY gerenda (−5 mm) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ (NOT_VALID) | ✓ |
| 25°, 30° | ✗ `ORIENTATION: TILT_OR_ACTUATOR_LIMIT…` | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |

✓ = `FEASIBLE`, ✗ = `NOT_FEASIBLE`; zárójelben a dőléstérkép ítélete, ahol az nem VALID.

- **Minél alacsonyabban van a felület, annál kisebb dőlés érhető el.** A modell alja közelében (néhány mm) csak 0–5° használható.
- **A dőléstérkép konzervatív:** sok megvalósítható jelöltnél (pozitív számolt clearance) `NOT_VALID`, mert a „fej bárhol” burkolót nézi. Ellentmondás (VALID, de negatív clearance) nincs.
- A 40°-os normális a 30°-os korlát miatt `ORIENTATION:` okkal `NOT_FEASIBLE` (`test_nominal_tool_axis_is_the_surface_normal`). A valós modellek magasság szerinti képét a 12. fejezet mutatja.

### 5.5 Változó orientáció térbeli szál mentén

- **Állomások.** Ha egy szál normálisa változik, egymást követő szakaszai állomásokra bomlanak: egy állomáson belül a normálisok legfeljebb `station_tolerance_deg` (0,5°) szögben térnek el. Minden állomásnak saját jelöltjei vannak (`station_profile`).
- **Átmenetek.** Két állomás között `normal_change_deg`, a közös megvalósítható orientációk listája és `extruding_transition = BLOCKED_TRANSITION` áll. Az extrudálás közbeni ágymozgatás nincs validálva (M19 `TRANSITION_UNVALIDATED`, M20 `BLOCKED_TRANSITION`). A `stop_and_turn` csak becslés: a két NOMINAL póz közti állás-és-fordulás ideje az ideiglenes dinamikával (`ESTIMATE_PROVISIONAL`).
- **M19 láncok.** Egy M19 útvonal a felület csomóinál (KNOT_TRANSITION) szálakra bomlik; a szálak sorrendje és M19 átmenetei egy `chain` rekordban maradnak (`strands_from_m19`). A `chain_profile` a láncon végig adja az állomásokat, a láncszem-átmeneteket pedig `CHAIN_LINK` fajtával és a hozzá tartozó M19 átmenettel. M19 műveletenkénti ítélete a szál `source.m19_statuses` mezőjében marad: ez külön tanúsítvány, a támaszítélet nem írja felül.
- **Tesztek:** `test_spatial_strand_identity_and_stations`, `test_orientation_varies_along_a_curved_strand` (40 mm-es ív), `test_m19_paths_become_chains_cut_at_the_knots`, `test_m19_support_agrees_with_the_strand_graph`.

## 6. Gépdinamika (`FIVEAXIS_MACHINE_DYNAMICS_V1`, `PROVISIONAL`)

Külön fájl: `versions/v2.0.12/config/machine_dynamics/config-v1.2.json`. A geometriai konfiguráció SHA-256-jához kötött (`2247aacd…c668`). Ha a geometria változik, betöltéskor `GEOMETRY_CONFIG_MISMATCH` hibát ad, ezért a dinamika nem kerülhet csendben egy másik gépre.

| Mennyiség | Érték | Státusz |
|---|---|---|
| XY névleges sebesség | 60–120 mm/s | PROVISIONAL |
| XY legnagyobb eredő sebesség | 120 mm/s | PROVISIONAL |
| X gyorsulás | 18 000 mm/s² | PROVISIONAL |
| Y gyorsulás | 12 000 mm/s² | PROVISIONAL |
| Z1/Z2/Z3 névleges sebesség | 10–25 mm/s | PROVISIONAL |
| Z1/Z2/Z3 legnagyobb sebesség | 25 mm/s tengelyenként | PROVISIONAL |
| Z1/Z2/Z3 gyorsulás | 2000 mm/s² tengelyenként | PROVISIONAL |
| Rántás, extruder térfogatáram, vezérlő időtörvénye | nincs megadva | UNKNOWN |

- **Időtörvény:** `TRAPEZOID_JOINT_LINEAR_PROVISIONAL_V1`. Tengelyenként zárt alakú trapézprofil; JOINT_LINEAR mozgásnál a leglassabb tengely határoz; XY-ban az eredő sebesség és a tengelyirányú gyorsulások korlátja együtt. A kimenet becslés, nem tanúsítvány.
- **Hibakódok:** `NO_DYNAMICS_FOR_PROFILE` (legacy profil), `MACHINE_PROFILE_MISMATCH`, `GEOMETRY_CONFIG_MISMATCH`, `CONTRACT_MISMATCH`, `UNKNOWN_FIELD`, `NOMINAL_ABOVE_MAXIMUM`, `INVALID_VALUE`.
- **Felülírás:** futásonként lehet (`overridden`), a felülírt mező státusza `OVERRIDDEN` lesz és rögzül.
- **Tesztek:** a tulajdonosi értékek betöltése; a geometriához kötés; validálás és felülírás; zárt alakú trapéz; JOINT_LINEAR, ahol a leglassabb tengely határoz (pl. XY (60, 80) mm: 1/1,2 + 1,2/150 s, az XY sebesség és az Y gyorsulás korlátozza).

## 7. Hagyományos rétegenkénti kompatibilitás

- A szál-modell rétegenként a meglévő generátort hívja, és bitre ugyanazt adja (4. fejezet).
- A hagyományos végrehajtás (rétegről rétegre, rétegen belül a generált sorrendben, a generált kezdőpontból) a `conventional_execution`. Ezt a gráf ellen az M17 `global_route.admissible` ellenőrzi: a tesztmodelleken megengedett, a fordított sorrend nem; véletlen permutációkon a gráf saját ellenőrzése és az M17 ugyanazt mondja (`test_conventional_order_is_admissible`).
- A valós modelleken a PLANAR szál-modell összesítőit a SLICE-TRIAL-02 PLANAR sorával hasonlítom össze (12. fejezet).

## 8. Újrahasznosított kernelek

| Kernel | Hogyan |
|---|---|
| M17 `global_route` | `StrandGraph.check_order` → `admissible`: bármely végrehajtás ellenőrzése a gráf ellen |
| M19 `nonplanar_deposition` | `strands_from_m19`: M19 műveletek → szálak és láncok; M19 ítéletei külön tanúsítványként megmaradnak. A M19 támaszítélete és a szál-gráf ugyanazt mondja (`test_m19_support_agrees_with_the_strand_graph`) |
| M20 `nonplanar_motion` | **Csak a szemantikája:** állomásonként rögzített póz, a pózváltás extrudálás közben `BLOCKED_TRANSITION`. A M20 kódját ez a feladat nem hívja; a mozgás-tanúsítvány (02.7.6B `Motion5DEngine`) későbbi feladat |
| `bead_scheduling` | A kontakt-tűrés (0,25 · rétegmagasság) és az „egy hurok tartja a vonal végét” szabály (`spans`) innen jön. Egységekre (réteg, sziget) összevonva a szál-gráf SUPPORT élei **pontosan** egyeznek a `bead_scheduling.dependencies` SUPPORT éleivel, a SHADOW élek pedig a `bead_scheduling` éleinek tranzitív lezártjából következnek (`test_unit_edges_agree_with_bead_scheduling`) |
| EVOLVE-02B, `orientation_range`, `adaptive_layers.LayerMachine`, `ContourMapper` | NOMINAL orientáció, rácsjelöltek, pózok és clearance |
| TASK-02.7.2 `boundary_search` | dőléstérkép és gépazonosság |
| M06 `extrusion_math` | `ROUNDED_RECTANGULAR_V1` keresztmetszet: térfogat |
| `profile_store` | szélesség és rétegmagasság az aktív szeletelési profilból |

## 9. Lerakási paraméterek és támasz-szabály (`OVERLAP_RATIO_CAPSULE_V1`)

| Paraméter | Érték | Forrás |
|---|---|---|
| Fúvóka | 0,4 mm | tulajdonos |
| Szélesség, rétegmagasság | az aktív szeletelési profilból (ha a profil nem tárol értéket: 0,4 / 0,2 mm program-alapérték, a forrás rögzítve) | `DepositionParams.from_slicing_profile` |
| Keresztmetszet | lekerekített (`ROUNDED_RECTANGULAR_V1`) | tulajdonos |
| Előnyös átfedés | 75 % | tulajdonos, PROVISIONAL |
| Legkisebb jelölt-átfedés | 50 % | tulajdonos, PROVISIONAL |
| Konzolkorlát | 0,5 mm | tulajdonos, PROVISIONAL |
| Hídkorlát | 5 mm | tulajdonos, PROVISIONAL |
| Alátámasztatlan indítás | tiltott (`PROHIBITED`; más érték `INVALID_PARAMETER`) | tulajdonos |
| Kontakt-tűrés | 0,25 · rétegmagasság | `bead_scheduling`, PROVISIONAL |
| Mintavétel | 0,1 mm; UNRESOLVED esetén egyszer 4× sűrűbben (0,025 mm) | PROVISIONAL |

**Szabály.** A szál mentén mintavételezve: a gyöngy alja (tető − vastagság a normális mentén) és a szélessége keresztben. Egy másik szál gyöngye akkor fedi, ha a teteje a kontakt-tűrésen belül halad az alj alatt. A fedett hossz a keresztirányú egyenes és a gyöngy lábnyomának (a középvonal körüli, fél szélességű kapszula a saját tetősíkjában) pontos metszete. A lemez azt fedi, ami rajta fekszik. Átfedési arány = fedett szélesség / szélesség. A minta alátámasztott, ha az arány ≥ 50 %, előnyös, ha ≥ 75 %.

**Ítéletek:**
- két alátámasztott hely közti alátámasztatlan szakasz **híd** (≤ 5 mm), szabad végen **konzol** (≤ 0,5 mm);
- alátámasztatlan helyről nem indulhat szál: ha egy nyitott szál mindkét vége alátámasztatlan és nincs lehorgonyozva, `UNSUPPORTED_INITIATION`; a sehol sem alátámasztott hurok `FLOATING_LOOP`;
- egy mintán belül a határhoz eső szakasz `UNRESOLVED` (`…_NEAR_LIMIT`), ezeket egyszer sűrűbben újra mintavételezi. **Helyesség:** `ACCEPTED` ⇒ a valódi szakasz ≤ korlát; `REJECTED` ⇒ a valódi szakasz > korlát; `UNRESOLVED` csak a korlát 2 · lépés/4 környezetében marad (a 4,9–5,1 mm-es és 0,4–0,6 mm-es söprés mindhárom ítéletet és a helyességet is ellenőrzi);
- **ANCHOR:** egy nyitott szál vége, amely a saját felületén egy hurok oldalának fut (MATH-05: a kitöltés a hurok szélességnyi távolságában áll meg), le van horgonyozva. Onnan indulhat, és a hurok előbb rakandó le. Ez a STRAND-00-beli `bead_scheduling.spans` szabály („ott is tartja”);
- a lemez a z ≤ tűrés részt támasztja. Ha egy gyöngy modellezett alja a tűrésnél mélyebbre ér a lemezbe, az `plate_penetration_mm` mezőben rögzül (a modellezett vastagság ott nem valós).

**Az ítélet helyi.** Csak azt nézi, van-e anyag a szál alatt vagy a végeinél, azt nem, hogy az az anyag elfogadott-e. Az építhetőség (minden SUPPORT/ANCHOR ős is elfogadott) a gráfból számolható, de ez a modul nem számolja ki; a hatását a 12.3 mutatja.

**Osztályok:** `ON_BED`, `SUPPORTED_PREFERRED`, `SUPPORTED_MIN`, `BRIDGED`, `REJECTED`. A `BRIDGED` azt jelenti, hogy a szálnak van alátámasztatlan szakasza. Hogy ez híd vagy konzol, azt a `bridges_mm` és a `cantilevers_mm` lista mondja meg (a STRAND-00 BRIDGE / FREE_END javaslata ezekben a listákban jelenik meg, nem külön osztályként).

**Tesztek (`SupportTests`):** a kapszula húrja pontos; az eltolt gyöngyök átfedési aránya (0 / 0,09 / 0,15 / 0,19 / 0,25 mm eltolás); híd- és konzolkorlát söpréssel; indítási tilalom; horgonyzás (4 mm-es oldal elfogadva ANCHOR-ral, 8 mm `BRIDGE_TOO_LONG`, horgonyzás nélkül `UNSUPPORTED_INITIATION`); lemez és lemezbe hatolás; a paraméterek validálása és betöltése egy ideiglenes profiltárból (szélesség 0,45, magasság 0,25).

## 10. Függőségi gráf

- **Élek:**
  - `SUPPORT`: minden szálból, amely egy másik alját érinti, a fedett területtel súlyozva;
  - `SHADOW`: a normális mentén legközelebbi anyagból minden olyan minta alatt, amelynek szélessége nincs teljesen fedve (ha később rakódna le, nem lenne elérhető); egyenlő távolságnál az alacsonyabb szakaszindex nyer;
  - `ANCHOR`: a hurokból, amely egy nyitott szál végét tartja.
- **Egyszerre épül az összes szálból**, sosem a generálási sorrendben. A gráf-azonosító a bemeneti sorrendtől független (`test_graph_is_acyclic_and_does_not_depend_on_the_order`).
- **Redundancia:** a szálszintű SHADOW élek mind következnek a SUPPORT + ANCHOR élek tranzitív lezártjából a tesztmodelleken; egységszinten a `bead_scheduling` élek lezártjából.
- **Hidak:** egy gerenda hídjai a hídkorlát szerint kapnak ítéletet; az elutasítottak oka `BRIDGE_TOO_LONG` (`test_bridges_of_a_beam`).
- **Gyorsítás:** a kereséshez egy XY (2 mm) × Z (1 mm) rács-index (`_Material`) készült a gyöngyszakaszokból. A kontakt csak a tűrésen belüli tetőket nézi; a legközelebbi alsó anyagot cellarétegenként lefelé keresi, amíg közelebbi már nem jöhet. **Ugyanazt adja, mint a teljes keresés:**
  - `test_support_index_misses_nothing`: egy S2 modellen a brute-force kereséssel az arányok bitre, a kontakt-területek 1e-9-re, az árnyék-élek pontosan egyeznek;
  - 5 szintetikus modell (4 mm-es és 8 mm-es híd, lépcső, S1 10°, S2 6°) és a random-part első 20 rétege (1207 szál, `grf-b81c5f13aa3ac44819304383`): élek, súlyok, támaszrekordok és gráf-azonosító azonosak a régi kóddal;
  - a random-part első 20 rétegén 125 s → 42 s.

## 11. Tesztek és tesztregiszter

**Futtatás (helyben, célzottan):**

```
.venv/bin/python scripts/run_tests.py --suite pipeline --suite machine \
  --select tests/test_strand_integration.py \
  --select versions/v2.0.12/source/core/machine/test_machine_dynamics.py \
  --out headless_results/strand_01/tests/run_targeted
```

| Csomag | Státusz | Tesztek | Kihagyás | Idő |
|---|---|---|---|---|
| pipeline (csomagoló + gyermek) | `SUBSET_COMPLETED` | 1 csomagoló + 36 gyermek = 36 egyedi | 0 | 51,5 s |
| machine | `SUBSET_COMPLETED` | 5 | 0 | 2,6 s |

A `SUBSET_COMPLETED` csak a kiválasztott fájlokra vonatkozik, nem csomageredmény. Teljes regresszió nem futott (a feladat kizárta), ezért más tesztről ez a riport nem állít semmit.

**Felderítés** (`headless_results/strand_01/tests/discover`): mind a hat csomag felderítése egyezik a regiszterrel (pipeline 163, machine 345, learning 133, render 6, gui 196, harness 124 azonosító). Ez felderítés, nem teszteredmény.

**Regiszter** (`scripts/test_id_registry.json`, SHA-256 `1817d972…` → `eb386fd5…`): csak hozzáadás.
- `suites.machine.ids`: +5 (`test_machine_dynamics.DynamicsTests.*`);
- `suites.pipeline.ids`: +1 (`test_strand_integration.ActiveStrandIntegrationTests.test_active_strand_integration`);
- `children["tests/test_strand_integration.py"]`: új, aktív forrás, `require_core`, szanitizált profil, 36 azonosító, `baseline_sha256` az üres alapé;
- `changes`: 3 új bejegyzés, `task: STRAND-01`, mind `reviewed: "PENDING: written by STRAND-01; ids = post-edit discovery; user review before any checkpoint"`.

**A tulajdonos jóváhagyása szükséges** ehhez a 3 bejegyzéshez, mielőtt bármely checkpoint felhasználja őket.

## 12. Próbafuttatás valós modelleken

**Futás:** `headless_results/strand_01/trial_20261210/` (`scripts/strand_01_trial.py`, napló: `trial.log`). Headless, aktív profil (`config-v1.2`), a dőléstérkép betöltve (`c69fab729cff2435e904`, azonosság egyezik). A modelleket a SLICE-TRIAL-01/02-vel azonos módon készíti elő (legjobb oldalára fektetve, `geometry_integration` ROBUST, robusztus metszetnormalizáló). Rétegmagasság 0,2 mm, szélesség 0,4 mm, `ROUNDED_RECTANGULAR_V1`, kitöltés 20 %. A `run.json` rögzíti a modulok SHA-256-ját; ezek egyeznek a riport idején lévő fájlokkal.

### 12.1 random-part.stl (262 lap, 38,10 mm)

**Hagyományos kompatibilitás (PLANAR, összevetés a SLICE-TRIAL-02 `beads_20261209_084522` PLANAR sorával):**

| Mennyiség | Szál-modell | SLICE-TRIAL-02 | Eltérés |
|---|---|---|---|
| Rétegek | 191 | 191 | 0 |
| Rendben lévő rétegek | 191 | 191 | 0 |
| Nem eldöntött rétegek | 0 | 0 | 0 |
| Kerület | 60 449,1017 mm | 60 449,1017 mm | 0 |
| Kitöltés | 285 070,7534 mm | 285 070,7534 mm | 0 |
| Térfogat | 24,6218 cm³ | 24,6218 cm³ | 0 |

191 sziget, 8923 szál (382 kerület, 8541 kitöltés). Építés: 23,3 s.

**Gráf** (`grf-b8302934611b2703081050f8`, 167,7 s):
- 8923 csomópont; élek: SUPPORT 144 693, SHADOW 8585, ANCHOR 12 529; **körmentes**.
- **Minden szál `ACCEPTED`.** Osztályok: `ON_BED` 288, `SUPPORTED_PREFERRED` 379, `BRIDGED` 8256. Finomítás nem kellett (0 UNRESOLVED), lemezbe hatolás nincs.
- **A `BRIDGED` a ritka kitöltés természetes képe:** a 20 %-os kitöltés vonalai 2 mm-re vannak egymástól, és rétegenként irányt váltanak. Egy kitöltővonal csak ott fekszik alsó vonalon, ahol keresztezi (a hossza kb. 20 %-án; medián 0,197), közte ~1,6 mm-es hidakat ível át (142 725 híd, medián 1,60 mm, legnagyobb 1,70 mm, mind 5 mm alatt). Konzol nincs. A kitöltővonalak mindegyike legalább egyik végén horgonyzott vagy alátámasztott; 3265 vonal mindkét végén egy hurokhoz horgonyzott.
- A kerületek 99 %-a `SUPPORTED_PREFERRED`; egyetlen kerület `BRIDGED` (4 híd: 2,79–4,59 mm, a 5 mm-es korlát alatt).
- **A hagyományos sorrend megengedett** (`exe-ef49b22dd3d461b7d6f4853f`, M17 `admissible`: 0 sértés, 0 hiányzó szál).
- **Egyezés a `bead_scheduling`-gel** (191 egység; a `bead_scheduling.dependencies` 3,08 s): SUPPORT élek 190 = 190, mind közös (0 csak az egyikben). A szál-gráf 193 egységszintű SHADOW éle mind következik a `bead_scheduling` élek lezártjából.

**Orientációk** (452 s, 5018 póz-kiértékelés):
- Mind a 191 metszet és mind a 191 sziget NOMINAL jelöltje (vízszintes ágy) `FEASIBLE`.
- Metszetenként 13 jelölt: a NOMINAL és 12 rácsjelölt (2,5° dőlés × 12 azimut). Az első rétegen (0,2 mm) ebből csak 5 megvalósítható, 1,8 mm-ig 8–12, 2,0 mm-től mind a 13.
- Dőléstérkép: a NOMINAL jelöltek mind `TILT_MAP_VALID` (382); a rácsjelöltek közül 3620 VALID, 912 NOT_VALID, 52 nem kiértékelt (megvalósíthatatlan jelölt, nincs póz).
- 115 999 örökölt szál-jelölt; 13 különböző megvalósítható orientáció.

**S0/S1/S2 a valós modellen** (`reference_layer_sequence`, 10°, 2. irány):

| Sorozat | Rétegek | Dőlések | rls geometriai státusz | Síknormális hibája | Szál síktól való eltérése | Szálak | Térfogat |
|---|---|---|---|---|---|---|---|
| S1 (fix 10°) | 231 (mind rendben) | 10° | `GEOMETRY_OK` (230/230 pár érvényes) | 1,1e-16 | 1,4e-14 mm | 9616 | 22,56 cm³ |
| S2 (rámpa 0→10°) | 220 (mind rendben), 235 sziget | 0°, 1°, …, 10° | `GEOMETRY_INVALID` (108/219 pár, 11 167 nem szomszédos sértés) | 1,1e-16 | 1,4e-14 mm | 9456 | 20,38 cm³ |

- **A szál-réteg a sorozatot változatlanul viszi át:** a síkok egyeznek, a szálak a síkjukon fekszenek. Az rls ítélete rétegenként a `LayerRecord.source.geometric_status` mezőben megmarad.
- **Az S2 `GEOMETRY_INVALID` nem a STRAND-01 hibája.** A meglévő rls rámpa (rétegenként 1°) ezen a 38 mm-es, széles modellen a síkokat az anyagon belül keresztezi. Ezt az rls saját δ-ellenőrzése mondja ki, és a szál-réteg nem rejti el. Ezért az S2 térfogata sem vethető össze a PLANAR-ral. Az S1/S2 gráfot ezen a futáson nem építettem; a dőlt rétegek gráfját a tesztek fedik (S1 10°, S2 6°).
- **Megvalósíthatóság magasság szerint (10°):**
  - S1: a metszetek NOMINAL jelöltje 125/231 esetben `ACTUATOR_LIMIT` miatt megvalósíthatatlan. A határ éles: 20,91 mm referenciamagasságig egyik sem, 21,11 mm-től mind megvalósítható. 88 metszetnek egyetlen megvalósítható jelöltje sincs (a rácsjelöltek sem segítenek).
  - S2: a rámpa első 10 rétege 1°-onként dől. 0–4° (0,2–1,0 mm) megvalósítható, 5–9° (1,2–2,0 mm) `ACTUATOR_LIMIT`. A 210 darab 10°-os rétegből 94 megvalósítható: 11,96 mm alatt egy sem, 30,03 mm fölött mind, közte a metszet kiterjedésétől függ (`ACTUATOR_LIMIT`, illetve 11 esetben `CLEARANCE: build_plate|head_cover`). 57 metszetnek egyetlen megvalósítható jelöltje sincs. 76 különböző megvalósítható orientáció.
  - Ez egyezik az 5.4 próbatáblával: a modell alsó részén 10° nem érhető el.

### 12.2 M19 lánc (gerinc, 60 mm)

Egy 30 × 30 × 70 mm-es hasáb, M18 profilmező (gerinc, meredekség 0,1). Egy M19 útvonal 60 mm körül keresztezi a gerinc csomóját.

- 2 szál, egy láncba fűzve. A csomónál M19 `KNOT_TRANSITION` van: `UNRESOLVED`, `TRANSITION_UNVALIDATED`, a normálisugrás 11,42°, ΔE = 0.
- **Változó orientáció a lánc mentén:** két állomás, mindkettő NOMINAL jelöltje 5,71°-os dőlés, az egyik 0°, a másik 180° azimuttal. Mindkét állomáson 13/13 megvalósítható jelölt, a NOMINAL `TILT_MAP_VALID`.
- **Közös megvalósítható orientáció: 0.** Az átmenet `CHAIN_LINK`, `extruding_transition = BLOCKED_TRANSITION`.
- **Állás-és-fordulás becslés:** 1,69 s (`ESTIMATE_PROVISIONAL`, a Z1 sebessége és gyorsulása határoz).

### 12.3 definy test snakes.stl

3228 lap, 106,95 mm.

**Hagyományos kompatibilitás (PLANAR, összevetés a SLICE-TRIAL-02 PLANAR sorával):**

| Mennyiség | Szál-modell | SLICE-TRIAL-02 | Eltérés |
|---|---|---|---|
| Rétegek | 535 | 535 | 0 |
| Rendben lévő rétegek | 526 | 526 | 0 |
| Nem eldöntött rétegek | 9 | 9 | 0 |
| Kerület | 73 743,3883 mm | 73 743,3883 mm | 0 |
| Kitöltés | 151 453,4698 mm | 151 453,4698 mm | 0 |
| Térfogat | 16,0825 cm³ | 16,0825 cm³ | 0 |

1357 sziget, 12 353 szál. Építés: 144,9 s. A 9 nem eldöntött metszet (`UNRESOLVED`) a 21,2–23,2 mm-es sávban van (21,2; 21,4; 21,6; 21,8; 22,0; 22,2; 22,8; 23,0; 23,2 mm). Ez a már ismert önmetszés (GEOMETRY-REPAIR-01/02). A metszet nem esik ki: státusszal és a próbálkozások listájával rögzül.

**Gráf** (`grf-829ac769fe11ada78badaad8`, 134,2 s):
- 12 353 csomópont; élek: SUPPORT 85 519, SHADOW 34 222, ANCHOR 11 005; **körmentes**.
- **Ítéletek:** 12 229 `ACCEPTED`, 124 `REJECTED` (118 `BRIDGE_TOO_LONG`, 6 `FLOATING_LOOP`). 5 szálat finomítani kellett, mindegyik eldőlt; `UNRESOLVED` szál nem maradt.
- **Osztályok:** `ON_BED` 81, `SUPPORTED_PREFERRED` 308, `SUPPORTED_MIN` 758, `BRIDGED` 11 200, `REJECTED` 6 (a lebegő hurkok; a többi elutasított szál `BRIDGED` osztályú, `REJECTED` ítélettel).
- **Hol vannak az elutasított szálak:**

| Sáv | Elutasított szál | Ok |
|---|---|---|
| 20,2 mm | 1 kerület | `FLOATING_LOOP` (2,6 mm-es hurok) |
| 22,4 és 23,4 mm | 50 kitöltés + 3 kerület | a hiányzó metszetek között és fölött nincs alattuk anyag: 5 mm-nél hosszabb hidak, a leghosszabb 36,7 mm (`BRIDGE_TOO_LONG`), 3 lebegő hurok |
| 100,6–106,9 mm | 70 kerület | a modell tetején a kerületek 5 mm-nél hosszabb hidat íveltek át (68), 2 kis lebegő hurok (106,9 mm) |
| 30–100 mm | 0 | 50–56 mm között is minden szál `ACCEPTED`, a leghosszabb híd 4,95 mm |

- **A hagyományos sorrend megengedett** (`exe-c61f86700b2597104ff09709`, M17: 0 sértés, 0 hiányzó). Ez csak a sorrendről szól: egy elutasított szál a sorrendben is ott van.
- **Egyezés a `bead_scheduling`-gel** (1357 egység; `dependencies` 3,13 s):
  - SUPPORT élek: 1353 közös, 3 csak a `bead_scheduling`-ben, 0 csak a szál-gráfban.
  - A szál-gráf mind a 4494 egységszintű SHADOW éle következik a `bead_scheduling` élek lezártjából; a szál-gráf SUPPORT és ANCHOR élei is mind (1353/1353).
  - **A 3 eltérés tételesen** (`snakes_unit_diff.json`): a `bead_scheduling` a hiányzó rétegeken **át** köt alátámasztást: 21,0 → 22,4 mm (1,4 mm-es rés), illetve 22,6 → 23,4 mm (0,8 mm-es rés, két sziget). A szál-gráf csak a kontakt-tűrésen (0,05 mm) belüli érintkezést fogadja el, ezért ott nincs él, és a felső szigetek szálai elutasítottak. **Ez szemantikai különbség, nem felbontásbeli:** a `bead_scheduling` a legközelebbi rendben lévő alsó réteget tekinti alátámasztásnak, a szál-gráf a tényleges anyagot.

**A lokális ítélet nem építhetőség.** A támaszítélet szálanként helyi: azt nézi, hogy a szál alatt (vagy a végeinél) van-e anyag, azt nem, hogy az az anyag maga elfogadott-e. A következmény ezen a modellen (`snakes_rejection_dependents.json`):
- **10 329 `ACCEPTED` szál** (9143 kitöltés, 1186 kerület) SUPPORT vagy ANCHOR élek mentén, tranzitívan egy `REJECTED` szálra épül; 487 közvetlenül.
- A 23,6 mm-től felfelé lévő **mind a 10 224** elfogadott szál ilyen (100 %): a 22,4 és 23,4 mm-es elutasított szálakon áll minden, ami fölöttük van. Ezen felül a 20,4–21,0 mm-es 97 elfogadott szálból 77 a 20,2 mm-es lebegő hurokra épül, és 28 szál a 22,4–22,6 mm-es rétegekben. A 20,4 mm alatti 1880 elfogadott szál nem érintett.
- 34 elfogadott kitöltővonalnak egyáltalán nincs alátámasztása (alátámasztott arány 0). Ezeket csak a két végük horgonya tartja (≤ 5 mm-es „híd”), és mind a 34 tranzitívan egy elutasított szálra épül. Példa: a 22,4 mm-es sziget egyetlen elfogadott kitöltővonala (4,92 mm) egy `FLOATING_LOOP` hurokhoz van horgonyozva.

Az építhetőség (a szál elfogadott **és** minden SUPPORT/ANCHOR őse építhető) a gráfból egyértelműen számolható. Ütemezésnél magától érvényesül: elutasított szál nem rakható le, így a gyermekei sem. A STRAND-02-nek ezt kell kötelezően alkalmaznia (16. fejezet, 7. pont). A random-parton nincs elutasított szál, ott a kérdés nem merül fel.

**Orientációk** (1410,8 s, 34 254 póz-kiértékelés): mind az 526 metszet és mind az 1357 sziget NOMINAL jelöltje (vízszintes ágy) `FEASIBLE`, `TILT_MAP_VALID`. Metszetenként 13 jelölt, a mintában már 0,2 mm-en is mind a 13 megvalósítható. A rácsjelöltekből 21 768 VALID, 828 NOT_VALID. 160 589 örökölt szál-jelölt; 13 különböző megvalósítható orientáció.

**Futásidők:**

| Modell | Szálak | Építés | Gráf | `bead_scheduling.dependencies` | Orientációk |
|---|---|---|---|---|---|
| random-part | 8923 | 23,3 s | 167,7 s | 3,08 s | 452,1 s |
| snakes | 12 353 | 144,9 s | 134,2 s | 3,13 s | 1410,8 s |

A szál-gráf ~43–54× lassabb az egységszintű gráfnál, cserébe szálanként és mintánként dönt (0,1 mm). Az orientációk ideje a pózszámítás (IK + FK visszaszámolás) miatt a legnagyobb tétel; gyorsítás nem volt feladat.

**Ismételhetőség:** a snakes modellt a diagnosztikához (`snakes_unit_diff.py`, `snakes_propagation.py`) kétszer újra felépítettem. Mindkétszer ugyanaz a gráf-azonosító jött ki, mint a próbafuttatásban (`grf-829ac769fe11ada78badaad8`).

### 12.4 A STRAND-00 elfogadási feltételei (A1–A7)

| # | Feltétel | Állapot | Bizonyíték / megjegyzés |
|---|---|---|---|
| A1 | Determinisztikus azonosító (két futás, megkevert bemenet) | TELJESÜL | tesztek: lépéssorrend-függetlenség, gráf-azonosító megfordított bemenettel; a snakes gráf-azonosítója három külön felépítésben azonos; a régi és az indexelt kód ugyanazt az azonosítót adja |
| A2 | Veszteségmentes adapterek | RÉSZBEN | `layer_toolpath` (pontok, vastagság, térfogat bitre azonos) és M19 adapter kész. A `path.py PathSegment` és a PATH-BRIDGE `ContourTraversal` adapter **nincs** megírva (a STRAND-01 feladatszöveg nem kérte; a STRAND-03 kiértékelő fogja igényelni) |
| A3 | Kompatibilitás: körmentes, a PLANAR sorrend topologikus (random-part, snakes) | TELJESÜL | mindkét modell: körmentes, M17 0 sértés; a hat összesítő 4 tizedesre egyezik |
| A4 | Egységszintű egyezés a `bead_scheduling`-gel | TELJESÜL, 3 tételes eltéréssel | random-part 190/190; snakes 1353 közös, 3 csak `bead_scheduling` (a hiányzó rétegeken átívelő élek, 12.3) |
| A5 | Teljes osztályozás; a snakes ismert alátámasztatlan szakaszai | TELJESÜL, eltéréssel | minden szál pontosan egy osztályt és ítéletet kap; a 100,6–106,9 mm-es kerületek `BRIDGE_TOO_LONG` (2 lebegő hurok). A STRAND-00-ban 52–54 mm-re várt szakasz ebben a PLANAR futásban **nem** jelenik meg (50–56 mm: mind elfogadott, legfeljebb 4,95 mm-es híd); a hiányzó metszetek miatti elutasítás 20,2–23,4 mm-en van |
| A6 | Mért futásidő, összevetve | TELJESÜL | 12.3 futásidő-tábla |
| A7 | Nincs mellékhatás | TELJESÜL | 13. fejezet |

## 13. Mellékhatás-ellenőrzés

- **Hash-ellenőrzés:** a változás előtt rögzített 135 fájl (`headless_results/strand_01/pre_change/SHA256SUMS`: a `core/machine` 56, a `core/slicing` 43, a `core/learning` 24 és a `core` gyökér 9 fájlja, a két gépgeometria-konfiguráció és a tesztregiszter) közül 134 változatlan. Az egyetlen eltérés a `scripts/test_id_registry.json` (szándékos bővítés, 11. fejezet).
- **git status:** a változás előtti állapothoz képest csak új, nem követett fájlok jöttek (1. fejezet), plusz ez a riport és a `headless_results/strand_01/` mappa.
- A validált gépgeometria, a gépprofilok, a dőléstérkép és a tudástár érintetlen.

## 14. Kézi STL-szeletelés

Nem volt rá szükség. A próbafuttatás headless módon, az aktív profillal, a SLICE-TRIAL-01/02 előkészítésével (`slice_trial_01_toolpaths.load`) futott; az STL-eket csak olvasta.

## 15. Ideiglenes (PROVISIONAL) feltevések

1. **Gépdinamika:** minden érték a tulajdonos táblázatából, nincs mérve; rántás, extruder-térfogatáram és vezérlő-időtörvény ismeretlen; a trapéz/JOINT_LINEAR időtörvény becslés.
2. **Lerakási korlátok:** 75 / 50 % átfedés, 0,5 mm konzol, 5 mm híd – fizikai kalibráció kell.
3. **Eltérési korlát:** a rácsjelölt legfeljebb 5°-kal térhet el a normálistól; ezek a jelöltek `NOT_QUALIFIED_DEVIATED`, mert egyetlen kernel sem modellez nem merőleges szerszámot.
4. **Horgonyzás:** egy vonal vége akkor van lehorgonyozva, ha a saját felületén egy hurok oldalának fut (fél szélesség + fél hurokszélesség + tűrés). Fizikailag nincs ellenőrizve, hogy egy ilyen vég valóban tart.
5. **Lemezbe hatolás:** csak rögzül, nem ítélet.
6. **Kontakt-tűrés:** 0,25 · rétegmagasság (a `bead_scheduling`-ből).
7. **Átfedés a teljes szélességen számolva**, nem a lekerekített keresztmetszet tényleges érintkezési szélességén.
8. **SHADOW** ott számít, ahol az arány < 1.
9. **Dőléstérkép:** csak burkoló, a számolt clearance mellett, nem helyette.
10. **Mintavétel:** 0,1 mm, UNRESOLVED esetén egyszer ×4 finomítás; ami utána is UNRESOLVED, az az marad.
11. **Állomás-tűrés:** 0,5° (térbeli szálak).
12. **Pózváltás extrudálás közben:** tiltott (`BLOCKED_TRANSITION`); az állás-és-fordulás idő becslés.

## 16. Tulajdonosi döntések

1. **A regiszter 3 `PENDING` bejegyzésének jóváhagyása** (11. fejezet).
2. **Támaszkorlátok kalibrációja:** a 75/50 %, 0,5 mm és 5 mm fizikai próbatesttel; addig minden ítélet `PROVISIONAL`.
3. **Gépdinamika mérése:** a Z1/Z2/Z3 sebesség és gyorsulás, valamint a rántás és az extruder-térfogatáram.
4. **Eltérített szerszám:** maradjon-e jelölt (5°), vagy csak a NOMINAL számítson, amíg nincs kernel, amely modellezi.
5. **Horgonyzási szabály:** elfogadható-e a STRAND-02 ütemező számára így.
6. **Alacsony lemezmagasság:** a dőlt orientációk ott nem érhetők el (5.4); ez a STRAND-02 orientáció-választását és a modell elhelyezését (lemezmagasság) érinti.
7. **Építhetőség terjesztése** (javaslat): a STRAND-02 ütemező csak olyan szálat tekintsen lerakhatónak, amely helyben elfogadott **és** minden SUPPORT/ANCHOR őse lerakható. Kérdés, hogy ez a gráf-modulba is bekerüljön-e külön státuszként (pl. `BLOCKED_BY_PARENT`), vagy csak az ütemező alkalmazza.
8. **Alátámasztás hiányzó rétegeken át:** a `bead_scheduling` a hiányzó rétegeken átívelve is köt alátámasztást, a szál-gráf nem (12.3). A javaslat a szál-gráf szigorúbb szemantikája; dönteni kell, hogy a `bead_scheduling` viselkedése változatlan maradjon-e.
9. **A snakes 9 hiányzó metszete** (21,2–23,2 mm): amíg ezek nem dőlnek el, a fölöttük lévő modell nem építhető. Ez a GEOMETRY-REPAIR lánc nyitott pontja, nem a STRAND-01-é.

## 17. Amit ez a feladat nem csinált

- Nincs GUI-változás, commit, teljes regresszió, STRAND-02 (ütemező), felhőfuttatás.
- Nincs mozgás-tanúsítvány a pózok között (02.7.6B `Motion5DEngine`), nincs extrudálás közbeni pózváltás, nincs export.
- Az új modulokat a termék nem hívja.

## 18. Bizonyítékok

| Hely | Tartalom |
|---|---|
| `headless_results/strand_01/pre_change/` | git status és 135 fájl SHA-256-ja a változás előtt |
| `headless_results/strand_01/tests/discover/` | felderítés, mind a hat csomag |
| `headless_results/strand_01/tests/run_targeted/` | célzott futás manifesztje és naplói |
| `headless_results/strand_01/probe_feasibility/` | NOMINAL megvalósíthatóság dőlés és magasság szerint (5.4), a futtatott szkripttel |
| `headless_results/strand_01/trial_20261210/` | próbafuttatás (12. fejezet): `run.json` (paraméterek, kódhash-ek), `trial.log`, `m19_chain.json`, modellenként `summary.json`, `ids_planar.jsonl.gz`, `strands_planar.jsonl.gz`, `orientations_*.jsonl.gz` |
| `headless_results/strand_01/trial_20261210/snakes_unit_diff.json` (+ `.py`) | a 3 csak `bead_scheduling`-ben lévő SUPPORT él tételesen |
| `headless_results/strand_01/trial_20261210/snakes_rejection_dependents.json` (+ `snakes_propagation.py`) | elutasított szálra épülő elfogadott szálak |
