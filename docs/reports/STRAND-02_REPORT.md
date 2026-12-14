# STRAND-02 – Szál-ütemezés és generációs optimalizálás

**Bázis:** FiveAxis Slicer `2.0.12` · ág `evolve-03` · HEAD `9e222db1` (tag `strand-01`) + nem véglegesített munkafa · 2026-12-12
**Lezárás:** STRAND-02-CLOSE, 2026-12-12 – tulajdonosi jóváhagyás, regiszter #47–48 `APPROVED`, külön commit és `strand-02` tag (16. fejezet).
**Gépprofil:** `config-v1.2` (alapértelmezett). A validált gépgeometria **nem változott**. A gépdinamika, a lerakási korlátok és a vastagságtartomány `PROVISIONAL`.
**Előzmény:** [STRAND-00](STRAND-00_REPORT.md) (audit, 5.3: ütemezési módok), [STRAND-01](STRAND-01_REPORT.md) (azonosítók, orientációk, támasz-gráf).
**Útvonalak:** a forrásfájlok a `versions/v2.0.12/source/core/` alatt vannak, a hivatkozások ehhez képest relatívak. A `tests/`, a `scripts/` és a `headless_results/` a repó gyökerében van.
**Fizikai státusz:** `NOT_QUALIFIED`. Gépi parancs, G-kód és export nem készült. Gyártásra **nem** kész.

## Eredmény

**Elkészült a szál-ütemező (opt-in, élő hívó nélkül) a STRAND-01 rétegei fölött.** Négy ütemezési módot tud. A helyi támaszt, a tranzitív építhetőséget és a végrehajtási készenlétet külön kezeli. Korlátos, determinisztikus generációs keresést végez a V01–V10 változókon, és több nem dominált megoldást megtart.

| Követelmény | Állapot | Bizonyíték |
|---|---|---|
| Hagyományos, regionális, rétegeken átnyúló és hibrid ütemezés | KÉSZ | 3. fejezet; `ModeTests`; 8. fejezet |
| Helyi támasz, tranzitív építhetőség és végrehajtási készenlét külön | KÉSZ | 2. fejezet; `BuildabilityTests` |
| `BLOCKED_BY_PARENT` terjesztése a kötelező függőségeken, gyökérokkal | KÉSZ | 2. fejezet; snakes: 10 286 blokkolt szál, 122 gyökér |
| Alternatív támasz újraértékelése a lerakható anyaggal | KÉSZ | 2. fejezet; teszt: 62,5 %; snakes: 23 szál |
| Nincs feltételezett támasz hiányzó metszeten át | KÉSZ | `test_no_support_across_missing_material` |
| Egymástól függetlenül dőlő rétegek, metszetek, szigetek megőrzése | KÉSZ | 4. fejezet; két tornyos modell: 7 orientáció (8.4) |
| Csak minősített NOMINAL orientáció; a GRID jelöltek kutatásra megmaradnak | KÉSZ | 4. fejezet; GRID sosem választott |
| A nem validált extrudáló orientációváltás `BLOCKED` | KÉSZ | `BLOCKED_TRANSITION` teszt |
| Determinisztikus alternatívák jelöltenként 1–3 mutációval | KÉSZ | 5. fejezet; bitre azonos ismételt futás |
| A szülő geometriájának, gráfjának és statikus orientáció-gyorsítótárának újrahasznosítása | KÉSZ | 5. fejezet; a STRAND-01 orientáció-gyorsítótára ellenőrzötten átvéve (8.1); találati arány 0,76 / 0,79 |
| A végrehajtásfüggő feltételek újraértékelése | KÉSZ | inkrementális = teljes értékelés (teszt + mindkét modell, eltérés 0) |
| Rangsor idő, aktuátorút, orientációváltás, XY-út és extrudálási folytonosság szerint; több nem dominált megoldás | KÉSZ | 5. fejezet; front |
| Nincs kimerítő keresés, nincs duplikált jelölt | KÉSZ | 5. fejezet; `steps_id` |
| Hagyományos kompatibilitás | KÉSZ | B1: random-part és snakes PLANAR XY-út eltérése 0,0 mm (8.2, 8.3) |
| V09/V10 (asztaldőlés/azimut) | megvalósítva, a valós modelleken **nem alkalmazható** | a minősített tartomány szálanként egyelemű (4. fejezet, tulajdonosi döntés) |

**Tesztek:** 14 célzott teszt fut le helyben a gyermekprotokollos csomagolón át (pipeline), mind sikeres, kihagyás nélkül. A tesztregiszter 2 új változásbejegyzését (#47, #48) a lezáráskor a tulajdonos jóváhagyta (`APPROVED`); a jóváhagyott regiszterrel a 14 teszt és a STRAND-01 41 tesztje újra sikeres (7. és 16. fejezet).

**Próbafuttatás valós modelleken** (random-part, snakes; 8. fejezet):
- **Hagyományos kompatibilitás (B1):** a teljes hagyományos sorrend XY-útja mindkét modellen pontosan egyezik a SLICE-TRIAL-02 PLANAR értékével: 42 583,4638 és 123 798,2198 mm. A random-parton ez az ütemező saját `CONVENTIONAL` végrehajtása.
- **Snakes, építhetőség:** 12 353 szálból csak 1943 ütemezhető. A 124 helyben elutasított szál miatt (főleg `BRIDGE_TOO_LONG`: 20,2–23,4 mm-en a 9 nem eldöntött metszet körül, 100–107 mm-en a modell tetején) 10 286 szál `BLOCKED_BY_PARENT`. 23 szál alternatív támaszt kap (20,6–21,0 mm). Az ütemezett rész a modell 21,0 mm alatti része; 20,2 mm fölött már csak az a rész, amely nem az elutasított szálakon áll. Ez a STRAND-01 előrejelzése: az építhetőség érvényesítése után a snakes jelenlegi geometriával nem építhető meg.
- **A négy mód:** mindkét valós modellen azonos eredményt ad. Mindkettőben rétegenként egyetlen sziget és egyetlen régió van (191, illetve 105 egység), így a módok közötti különbségnek nincs tere. A különbség a dőlt, két tornyos tesztmodellen látszik (8.4): `CONVENTIONAL` 13 orientációváltás, `CROSS_LAYER` 6, a legjobb gyermek mind az öt célban jobb a hagyományosnál.
- **Generációk:** 6 × 8 gyermek. Javulás a gyökérhez képest: random-part −50,05 mm XY-út, −0,41 s; snakes −16,90 mm, −0,13 s. A front 2, illetve 1 jelölt; a random-parton egy jelölt elutasítva (`AHEAD`), a snakes-en egy sem. Futásidő 56 s, illetve 6 s.
- **Orientáció:** sík rétegeken minden szál egyetlen NOMINAL orientációt kap (`ori-ecb5842a20b4b500b6b4dfda`, 0°/0°), orientációváltás nincs. A GRID jelöltek (103 498, illetve 148 236) csak a rekordban vannak.

**Mellékhatás nincs.** A követett fájlok közül csak a tesztregiszter változott (13. fejezet). A STRAND-01 modulok hash-e egyezik a STRAND-01 futásával.

**Nem történt:** GUI-változás, teljes regresszió, STRAND-03, felhőfuttatás, geometriajavítás. Kézi STL-szeletelésre nem volt szükség (12. fejezet). Commit csak a lezáráskor készült, kizárólag a STRAND-02 fájljaival (16. fejezet).

## 1. Új és módosított fájlok

| Fájl | Állapot | Tartalom |
|---|---|---|
| `core/slicing/strand_schedule.py` | új (opt-in, élő hívó nélkül) | építhetőség, statikus gyorsítótár, egységterv és régiók, a négy ütemezési mód, értékelő (inkrementális), M17-validálás, V01–V10 mutációk, generációs motor, Pareto-front |
| `core/slicing/test_strand_schedule.py` | új | 14 célzott teszt (`BuildabilityTests` 3, `ModeTests` 6, `GenerationTests` 5) |
| `tests/test_strand_schedule.py` | új | gyermekprotokollos csomagoló (a STRAND-01 mintájára) |
| `scripts/strand_02_trial.py` | új | próbafuttatás valós modelleken (8. fejezet) |
| `scripts/test_id_registry.json` | bővült | 2 új változásbejegyzés (#47, #48; a lezáráskor `APPROVED`), 1 új gyermek-bejegyzés (7. és 16. fejezet) |
| `docs/reports/STRAND-02_REPORT.md` | új | ez a riport |

A STRAND-01 moduljai (`strand_graph`, `strand_orientation`, `machine_dynamics`), a `bead_scheduling`, a `layer_toolpath`, az M17 (`global_route`) és a gépprofilok **nem változtak** (a SHA-256-juk egyezik a STRAND-01 futáséval, 8.1). A GUI nem változott.

## 2. Három külön szint: helyi támasz, tranzitív építhetőség, végrehajtási készenlét

| Szint | Hol | Kérdés | Értékek |
|---|---|---|---|
| Helyi (STRAND-01, változatlan) | `strand_graph.build_graph` | Az összes többi szálhoz képest alá van-e támasztva? | `ACCEPTED`, `REJECTED`, `UNRESOLVED` |
| Tranzitív építhetőség | `strand_schedule.buildability` | Lerakható-e mindaz, amin áll? | `BUILDABLE`, `BUILDABLE_ALTERNATIVE_SUPPORT`, `BLOCKED_BY_PARENT`, `NOT_BUILDABLE_LOCAL_REJECTED`, `NOT_BUILDABLE_LOCAL_UNRESOLVED`, `NOT_BUILDABLE_SUPPORT_CYCLE` |
| Végrehajtási készenlét | `StaticCache` + `ExecutionEvaluator` | Ebben a végrehajtásban, ezen a helyen lerakható-e? | szálanként: `NO_ORIENTATION_CANDIDATES`, `NO_QUALIFIED_ORIENTATION`, `THICKNESS_OUT_OF_RANGE`, `BLOCKED_TRANSITION` (→ `NOT_EXECUTABLE`); végrehajtásonként: `ORDER`, `POLICY`, `AHEAD`, `NOZZLE_REACH`, `HEAD_REACH`, `MISSING` |

**Tranzitív építhetőség.** A gráf topologikus sorrendjében egy szál akkor `BUILDABLE`, ha helyben elfogadott, és minden SUPPORT/ANCHOR szülője lerakható. Ha egy szülő kiesik, a szál támaszát a STRAND-01 kerneleivel (`coverage`, `anchors`, `classify`, ugyanaz a finomítás) újra kiértékeli. Ilyenkor csak az az anyag számít, amely ténylegesen lerakható: a kiesett szálak az indexben „saját” anyagnak számítanak, így semmit sem tartanak. Ha a szál így is elfogadott, `BUILDABLE_ALTERNATIVE_SUPPORT` lesz. Ekkor az új tényleges szülői éllé válnak, vagyis a végrehajtásban a szál előtt kell lerakni őket („már lerakott anyag”). Ha nem elfogadott, `BLOCKED_BY_PARENT` lesz: rögzül a hiányzó szülők listája (`blocked_by`) és a kiváltó okok, azaz a helyben elutasított, eldöntetlen, ciklusban lévő vagy nem végrehajtható gyökérszálak (`roots`). A SHADOW él sorrendet jelent, nem támaszt: egy hiányzó SHADOW-szülő semmit nem blokkol.

Utána egy ellenőrző kör minden alternatívát újra megnéz a végső kiesett halmazzal szemben. Ha egy alternatíva elbukik, az is blokkolt lesz, és a kör ismétlődik (legfeljebb 8-szor). Hiányzó metszeten át soha nem feltételez támaszt: csak az az anyag tart, amely a kontakt-tűrésen belül érinti a szál alját. A `bead_scheduling` ORDER-élei a nem eldöntött metszetek körül itt nincsenek.

**Végrehajtási szint.** Előbb a szálanként nem végrehajtható szálak esnek ki. Ilyen a minősített orientáció nélküli szál, a 0,05–0,30 mm-en kívüli vastagság, és a szálon belüli extrudáló orientációváltás (`BLOCKED_TRANSITION`). Utána az építhetőség ezek nélkül fut le újra (`StaticCache.executable`): ami rajtuk áll, a végrehajtás szempontjából `BLOCKED_BY_PARENT`. Az ütemezés csak a `BUILDABLE` és a `BUILDABLE_ALTERNATIVE_SUPPORT` szálakkal dolgozik.

**Támaszkör.** Ha a STRAND-01 gráfja nem körmentes, a kör tagjai (Tarjan-féle SCC) `NOT_BUILDABLE_SUPPORT_CYCLE` státuszt kapnak, mert kölcsönös támaszra nincs sorrend; a rájuk épülő szálak blokkoltak. Kör dőlt ékrétegeknél ténylegesen előfordul: a STRAND-01 tesztmodelljén (12×12×3 mm-es hasáb, 3°-os S1-rétegek, 0,2 mm) 2 szál kölcsönösen támasztja egymást, a dőlt „két tornyos” teszten (`towers_case`) szintén 2. A STRAND-01 riport valós modelljein (sík rétegek) a gráf körmentes.

## 3. Ütemezési módok

Mind a négy mód a hatékony DAG-ra épül, és mindegyik saját policy-t ír a rekordba (STRAND-00 5.3). A policy párok formájában is ellenőrizhető (`policy_constraints`).

| Mód | Generálás | Policy (független ellenőrzéshez párokként kiírva) |
|---|---|---|
| `CONVENTIONAL` | a `strand_graph.conventional_execution` (a síkszeletelő sorrendje) a nem ütemezhető szálak nélkül | a lépéssorrend szerinti rétegfront + szigeten belül kerület a kitöltés előtt |
| `REGIONAL` | `bead_scheduling.Scheduler` (változatlan `advance`/`commit`, `Reach`), előny a régión maradásnak, utána a régiósorrend; `ahead` = a `BeadPolicy` legnagyobb értéke (40 mm) | régión belül rétegenként |
| `CROSS_LAYER` | `bead_scheduling.dry_runs` + `Scheduler.run` változatlanul, a szál-gráfból számolt egységfüggőségeken | csak a DAG és az `ahead` |
| `HYBRID` | régiónként szabály: a tárgyasztalon álló régiók `LAYER` szabályt kapnak (közös rétegfront lépéssorrendben: `LAYER`-egység csak akkor jöhet, ha nincs korábbi lépés `LAYER`-egysége hátra), a többi `REGION` szabályt (mint a `REGIONAL`) | `LAYER`-régiók: közös rétegfront; `REGION`-régiók: régiónként rétegenként |

**Régiók** (`UnitPlan`): szigetláncok. Egy egység (réteg, sziget) akkor folytatja szülője régióját, ha egyetlen SUPPORT-egységszülője van, és ő ennek a szülőnek az egyetlen SUPPORT-egységgyereke. Ez a `region_slicing` SPLIT szabálya a szál-gráf szigeteire. A régióazonosító `sg.region_id(mesh, {'kind': 'ISLAND_CHAIN_V1', 'islands': …})`. A régiósorrend a régióélek topologikus sorrendje, holtversenynél a legalacsonyabb tető dönt.

**Validálás** (`validate`): M17 `admissible` a (hatékony DAG a feloldott ANCHOR-élek nélkül) ∪ (policy-párok) halmazon. Ellenőrzi azt is, hogy minden ütemezhető szál pontosan egyszer szerepel. Ez független attól a kódtól, amely a sorrendet előállította.

**Hagyományos kompatibilitás.** A `CONVENTIONAL` gyökér végrehajtás azonos a STRAND-01 `conventional_execution`-nel, ha minden szál ütemezhető. Ezt az `equals_strand_01_conventional` és a STRAND-01 végrehajtás-azonosító rögzíti. Ha nem mind ütemezhető, ugyanaz a sorrend a nem ütemezhető szálak nélkül. A teszt ezen felül a pályahosszt, a lerakási időt és az extrudált hosszt is ellenőrzi, a szálpontokból újraszámolva. A B1 ellenőrzés a valós modelleken a 8. fejezetben van.

## 4. Orientációk

- **Csak minősített jelölt választható:** `kind = NOMINAL` (szerszámtengely = felületi normális), `deposition = KERNEL_VALIDATED`, `status = FEASIBLE` (`qualified`). A GRID jelöltek (`NOT_QUALIFIED_DEVIATED`) kutatási célra megmaradnak a rekordban (`research_candidates`), választani nem lehet őket. Ezt a `test_tilted_islands_keep_their_own_orientation` és a `test_orientation_variables_select_only_qualified_candidates` ellenőrzi.
- **Rangsor:** a szál saját jelöltjei, ha nincsenek, a szigetéi, ha azok sincsenek, a metszetéi (`_candidate_rows`). A STRAND-01 `attach_orientations` a sík szálaknak a szigetük jelöltjeit örökíti. A próbafuttatás a sziget szintjén veszi át őket. Ez helyes: a jelölt orientáció rögzített, a motorértékek a pontok affin függvényei, a sziget gyűrűi tartalmazzák a konvex burok csúcsait, így a sziget megvalósíthatósága lefedi a belsejében futó szálakat.
- **Egymástól függetlenül dőlő rétegek, metszetek és szigetek megmaradnak:** minden szál a saját szigete NOMINAL orientációját kapja. A két tornyos tesztmodellen (bal torony vízszintes, a jobb 0,6 → 1,6 mm között 2,0°-ra fordul) 7 különböző orientáció van. A bal torony minden szála 0°, a jobb toronyé 0–2,0045°, mind 180°-os azimuttal.
- **V09/V10 (asztaldőlés és azimut):** a művelet csak minősített jelöltek között választ. Mivel egy entitásnak egyetlen NOMINAL jelöltje van, a minősített tartomány szálanként **egyelemű**: a V09/V10 a valós modelleken nem alkalmazható (`qualified_alternatives = 0`). Egy mesterségesen bővített tartományon (két további NOMINAL rekord: 1°/0° és 1°/90°) a művelet működik, és csak ezek közül választ (teszt). A tartomány bővítése tulajdonosi döntés (11. fejezet).
- **Szálon belüli orientációváltás:** tiltott. A több állomásos térbeli szál `BLOCKED_TRANSITION`, nem végrehajtható (teszt: 5 pontos ív, 1,5°-os lépések).
- **Szálak közötti orientációváltás:** E = 0 mellett, megállással és fordulással; az időt az ideiglenes dinamika becsüli. Mozgás-tanúsítvány nincs (STRAND-03).

## 5. Generációs optimalizálás

**Változók.** Aktív: V01–V10. V11–V32 változatlanul, `INACTIVE_PRESERVED` jelöléssel kerül minden jelölt rekordjába. A repóban nincs V11–V32 katalógus (az EXMATH-00 más génneveket használ), a nevük tulajdonosi bemenet.

| Változó | Művelet | Mit enged |
|---|---|---|
| V01 `STRAND_ORDER` | `MOVE_STRAND` | egy szál áthelyezése a DAG és a policy által megengedett ablakon belül |
| V02 `TRAVERSAL_DIRECTION` | `FLIP_DIRECTION` | hurok: mindig; nyitott szál: csak ha a másik vége is megengedett indulópont (`admissible_starts`, a horgonyzott vég is) |
| V03 `SEAM` | `NEAREST_SEAM` / `SHIFT_SEAM` | csak alátámasztott csúcsra: a csúcs mindkét szomszédos mintája alátámasztott (bármelyik irányban indulhat) |
| V04 `ISLAND_ORDER` | `SWAP_ISLANDS` | ugyanazon metszet két szigetblokkjának cseréje |
| V05 `SECTION_ORDER` | `SWAP_SECTIONS` | két szomszédos metszetblokk cseréje |
| V06 `REGION_ORDER` | `SWAP_REGIONS` | két szomszédos régióblokk cseréje |
| V07 `GROUPING` | `MERGE_UNIT_VISIT` / `SPLIT_UNIT_VISIT` | egy egység szétszórt látogatásainak összevonása, illetve egy látogatás kettévágása |
| V08 `SUPPORT_ALTERNATIVE` | `RELEASE_ANCHOR_AND_MOVE` | egy ANCHOR-él feloldása, ha a vég alulról alátámasztott, vagy egy másik, megmaradó hurok tartja; utána áthelyezés |
| V09 `TABLE_TILT` / V10 `TABLE_AZIMUTH` | `SELECT_QUALIFIED_ORIENTATION` | csak minősített jelölt (4. fejezet) |

Minden mutáció után a DAG (a feloldott élek nélkül) és a policy ellenőrzése következik (`_valid`); ami sért, az nem jön létre.

**Motor** (`optimise`):
- **G0:** módonként egy végrehajtás. Ha két mód lépései azonosak, a rekordban ez `same_steps_as` alakban jelenik meg.
- **Későbbi generációk:** `generations × children` gyermek. A szülőket a nem dominált halmazból veszi, módonként körbe; ha egy módnak nincs tagja a frontban, a legjobbját.
- **Mutáció:** gyermekenként 1–3, a számot a PCG64 sorsolja. A mag a `sha256(seed | szülő-azonosító | generáció | gyermek | próba)`, így a futás determinisztikus.
- **Duplikátum:** az a jelölt, amelynek fizikai lépései (`steps_id`) már szerepeltek. Nem értékeli újra, csak megszámolja.
- **Keresés:** nincs kimerítő keresés.

**Öröklés.** A gyermek hivatkozással kapja meg a geometriát, a gráfot, az orientációkat és a frame-/végpont-/magasság-gyorsítótárakat (`inherited: graph_id, mesh_sha256, static_cache = shared by reference`), és a szülő pozíciónkénti eredményeit is. Csak az első és az utolsó megváltozott pozíció közti ablakot (és az utána következő lábat) értékeli újra. Ez pontos, mert az ablakon kívül a lerakott halmaz azonos. A sorrend, a policy és az `ahead` a teljes végrehajtáson, vektorizáltan fut. Az egyezést teszt ellenőrzi (`test_incremental_evaluation_equals_full`: minden tömb bitre azonos), és a próbafuttatás is.

**Célok** (mind minimalizált, becslés, `PROVISIONAL`):
1. becsült idő (s);
2. aktuátorút (|ΔZ1| + |ΔZ2| + |ΔZ3|, mm);
3. orientációváltások száma;
4. E = 0 XY-út (mm);
5. extrudálás-megszakítások száma (2 × szélességnél hosszabb ugrás, emelés vagy orientációváltás).

Minden nem dominált jelölt megmarad. A fronton belüli sorrend lexikografikus, a fenti sorrendben.

**Az értékelés részletei:**
- **Láb (exit → entry):** a gép állapota (X, Y, Z1, Z2, Z3) a `PoseEvaluator.inherited` törvénye szerint; ideje a `joint_linear_time_s`.
- **Emelés:** ha a fejfolyosóban (a `Reach.head_mm` dobozzal bővítve) olyan lerakott szál áll, amely mindkét végpontnál magasabb. Mérete a legmagasabb ilyen szál teteje − a magasabb végpont + 1,0 mm; függőlegesen fel, át, le.
- **Elérés (NOZZLE/HEAD):** a `bead_scheduling.Reach` korlátai szálanként, a lerakott szálak befoglaló dobozaival szemben.
- **Magasságok:** a lerakandó szál szerszámtengelye mentén mérve. Függőleges tengelynél ez a lemez Z-je, így sík rétegeknél pontosan a `bead_scheduling` ellenőrzése fut. A vízszintes távolság dőlt tengelynél is lemez-XY doboz (közelítés).
- **Lerakás:** trapéz-időtörvény a dinamika nominális minimumával (60 mm/s, gyorsulás min(18000, 12000)).

## 6. Paraméterek

| Paraméter (tulajdonos) | Érték | Hol | Státusz |
|---|---|---|---|
| XY sebesség, eredő max. | 60–120 mm/s, 120 | `machine_dynamics` (STRAND-01), lerakás 60 mm/s | `PROVISIONAL` |
| X / Y gyorsulás | 18000 / 12000 mm/s² | `machine_dynamics` | `PROVISIONAL` |
| Z1/Z2/Z3 sebesség, gyorsulás | 10–25 mm/s, 2000 mm/s² | `machine_dynamics` | `PROVISIONAL` |
| Fúvóka | 0,4 mm | `DepositionParams` | `PROVISIONAL` |
| Helyi réteg-/szálvastagság | 0,05–0,30 mm | `ScheduleParams.thickness_*` → `THICKNESS_OUT_OF_RANGE` | `PROVISIONAL` |
| Szálszélesség | az aktív szeletelőprofilból (0,4 mm) | `DepositionParams.width_mm` | profil |
| Támasz-átfedés | 75 % ajánlott, 50 % minimum | STRAND-01 kernel | `PROVISIONAL` |
| Konzol / híd | 0,5 / 5 mm | STRAND-01 kernel | `PROVISIONAL` |
| Alátámasztatlan indítás | tiltott | `PROHIBITED`, V02/V03 csak alátámasztott ponton indít | szabály |
| Folytonossági rés | 2 × szélesség | `ScheduleParams.continuity_gap_ratio` | `ASSUMED` |
| Emelési ráhagyás | 1,0 mm (`BeadPolicy.margin_mm`) | `ScheduleParams.lift_margin_mm` | `ASSUMED` |
| Költségvetés | 6 generáció × 8 gyermek, mag 20261211 | `ScheduleParams` | futási beállítás |

A gépgeometria és a gépprofil érintetlen.

## 7. Tesztek és tesztregiszter

**Futtatás (helyben, célzottan):**

```
.venv/bin/python scripts/run_tests.py --suite pipeline --select tests/test_strand_schedule.py \
  --out headless_results/strand_02/tests/run_targeted_2
```

| Csomag | Státusz | Tesztek | Kihagyás | Idő |
|---|---|---|---|---|
| pipeline (csomagoló + gyermek) | `SUBSET_COMPLETED` | 1 csomagoló + 14 gyermek = 14 egyedi | 0 | 24 s (párhuzamosan futó próbafuttatás mellett) |

| Teszt | Mit és mihez képest |
|---|---|
| `BuildabilityTests.test_local_transitive_and_execution_levels_are_separate` | kézzel épített eltolt szálak: Q' egyedül (0,4 − 0,15)/0,4 = 62,5 %-ban tartja C-t → alternatív támasz; D és E blokkolt, gyökér R; Q' kizárásakor C és F is blokkolt |
| `BuildabilityTests.test_no_support_across_missing_material` | hiányzó réteg (0,2 → 0,6 mm): nincs SUPPORT él, a felső szál elutasított, a fölötte lévő blokkolt |
| `BuildabilityTests.test_support_cycle_members_are_not_buildable` | beírt kör; a kör tagjai = az önmagukat elérő csúcsok (független tranzitív lezárás) |
| `ModeTests.test_conventional_is_the_strand_01_execution` | sorrend és azonosító = `conventional_execution`; út, lerakási idő, extrudált hossz a szálpontokból és a `trapezoid_time_s`-ből |
| `ModeTests.test_every_mode_is_admissible` | mind a négy mód: `StrandGraph.check_order` 0 sértés, M17-validálás, CONVENTIONAL/REGIONAL rétegsorrend; csupa `LAYER`-régiónál HYBRID = CONVENTIONAL |
| `ModeTests.test_cross_layer_is_bead_scheduling` | a CROSS_LAYER egységsorrend = a `bead_scheduling` saját láncáé (`units_of` + `dependencies` + `dry_runs` + `Scheduler.run`) a lépcső- és a két tornyos modellen; a `bead_scheduling` SUPPORT-élei részhalmaz |
| `ModeTests.test_tilted_islands_keep_their_own_orientation` | minden szál a saját szigete NOMINAL-ja, tengely = szálnormális (< 1e-6°), bal torony 0°, jobb 0 → atan(0,035); GRID sosem; a régiós módok kevesebb váltással |
| `ModeTests.test_unvalidated_transition_and_out_of_range_thickness_are_not_executable` | ív (4 állomás) `BLOCKED_TRANSITION`; 0,04 és 0,31 mm `THICKNESS_OUT_OF_RANGE`; 0,05 és 0,30 mm végrehajtható; helyben mind elfogadott |
| `ModeTests.test_parameters_catalogue_and_status` | tulajdonosi értékek, `PROVISIONAL`, hibás paraméterek elutasítva, V01–V10 nevek, V11–V32 inaktív |
| `GenerationTests.test_generations_are_deterministic_bounded_and_distinct` | két futás bitre azonos rekordot ad, más mag mást; 1–3 mutáció; a szülő korábbi generáció; nincs duplikátum; végrehajtható jelölt M17-tel |
| `GenerationTests.test_incremental_evaluation_equals_full` | minden jelölt: minden pozíciónkénti tömb és cél azonos a teljes értékeléssel |
| `GenerationTests.test_front_is_non_dominated_and_complete` | front = pontosan a nem dominált végrehajtható jelöltek |
| `GenerationTests.test_starts_and_seams_only_where_supported` | két oldalán túllógó hurok: a varrat-jelzők = független 2D kapszula-számítás; V03 csak ilyen csúcsra; V02 a konzolos szálat nem fordítja meg |
| `GenerationTests.test_orientation_variables_select_only_qualified_candidates` | V09/V10 csak minősített jelöltet választ; a valódi (egyelemű) tartományon nem alkalmazható |

A `SUBSET_COMPLETED` csak a kiválasztott fájlra vonatkozik, nem csomageredmény. Teljes regresszió nem futott (a feladat kizárta), ezért más tesztről ez a riport nem állít semmit. A STRAND-01 tesztjeit a feladat közben nem futtattam újra, mert a STRAND-01 moduljai nem változtak; a lezáráskor igen (16. fejezet, 41/41 sikeres).

**Felderítés** (`headless_results/strand_02/tests/discover`): mind a hat csomag felderítése egyezik a regiszterrel (pipeline 164, machine 345, learning 133, render 6, gui 196, harness 124). Ez felderítés, nem teszteredmény.

**Regiszter** (`scripts/test_id_registry.json`, SHA-256 `ba6d8b30…` → `27da53f6…`, a lezáráskor → `69e8e246…`): csak hozzáadás; a `child_protocol.load_registry` visszajátszása rendben.
- `suites.pipeline.ids`: +1 (`test_strand_schedule.ActiveStrandScheduleTests.test_active_strand_schedule`);
- `children["tests/test_strand_schedule.py"]`: új, aktív forrás, `require_core`, szanitizált profil, 14 azonosító, `baseline_sha256` az üres alapé;
- `changes`: 2 új bejegyzés (#47 `suite:pipeline`, #48 `child:tests/test_strand_schedule.py`), `task: STRAND-02`. A feladat végén mindkettő `reviewed: "PENDING: written by STRAND-02; ids = post-edit discovery; user review before any checkpoint"` volt.

**Jóváhagyva** a STRAND-02-CLOSE lezáráskor (2026-12-12): mindkét bejegyzés `reviewed` mezője `APPROVED: …; was: PENDING: …` lett. Más mező nem változott (16. fejezet).

## 8. Próbafuttatás valós modelleken

**Futás:** `headless_results/strand_02/trial_20261212/` (`scripts/strand_02_trial.py`, napló: `../trial_20261212.log`, kilépési kód 0, 0 hiba). Headless, aktív profil (`config-v1.2`). Az előkészítés azonos a SLICE-TRIAL-01/02-vel és a STRAND-01-gyel; rétegmagasság 0,2 mm, szélesség 0,4 mm. A `run.json` rögzíti a modulok SHA-256-ját; a `strand_schedule.py` hash-e (`f899145a…`) egyezik a riport idején lévő fájléval.

Egy első futást a snakes statikus gyorsítótáránál leállítottam (9.6), a kimenetét töröltem; a random-part eredményei a két futásban azonosak voltak.

### 8.1 Statikus orientáció-gyorsítótár (STRAND-01 → STRAND-02)

| Ellenőrzés | random-part | snakes |
|---|---|---|
| profil, orientációs politika, dőléstérkép, dinamika SHA-256, 5 modul kódja | mind egyezik | mind egyezik |
| bemeneti STL SHA-256 | egyezik (`8ea38aa5…`) | egyezik (`a0262842…`) |
| entitások (metszet + sziget) | 382 / 382, hiány 0, többlet 0 | 1883 / 1883, hiány 0, többlet 0 |
| szúrópróba (6 sziget + metszetük újraszámolva) | 6/6 bitre azonos | 6/6 bitre azonos |
| betöltés | 10,9 s (STRAND-01-ben a számítás 452 s volt) | 18,2 s (STRAND-01: 1411 s) |

### 8.2 random-part.stl (262 lap, 38,10 mm)

- **Szálak és gráf:** 8923 szál, mind `BUILDABLE`; a gráf azonosítója változatlan (`grf-b8302934611b2703081050f8`). 191 egység, 1 régió (`LAYER`), 383 egységél.
- **Időigény:** szálak 19,1 s, gráf 149,0 s, statikus gyorsítótár 4,4 s, a négy mód 10,9 s, generációk 55,9 s.

| Mód | Generáció-azonosító (G0) | Végrehajtás-azonosító | Becsült idő s | ebből lerakás / mozgás | Aktuátorút mm | Orientációváltás | XY-út mm | Megszakítás | `ahead` mm | Címkék |
|---|---|---|---|---|---|---|---|---|---|---|
| CONVENTIONAL | `gen-4dbccceb8ee208be06cac935` | `exe-e70468e0db80ab2c7cdeccb6` | 6231,627 | 5803,279 / 428,347 | 113,7 | 0 | 42 583,4638 | 8587 | – | – |
| REGIONAL | `gen-718400417d4a75595532724f` | `exe-2c07b2ce95234b5c9f10accb` | 6231,627 | ugyanaz | 113,7 | 0 | 42 583,4638 | 8587 | 40 | KEEP 190 |
| CROSS_LAYER | `gen-d4c48e3ecdbfc6551d45a451` | `exe-1abf4de5a2fe21f020360f2c` | 6231,627 | ugyanaz | 113,7 | 0 | 42 583,4638 | 8587 | 0 (`dry_runs`) | KEEP 190 |
| HYBRID | `gen-23c6658d6ad9d1a91417a52c` | `exe-2adae649ffe34471f36b771e` | 6231,627 | ugyanaz | 113,7 | 0 | 42 583,4638 | 8587 | 40 | KEEP 190 |

A négy mód fizikailag azonos lépéseket ad. A `same_steps_as` a CONVENTIONAL G0-ra mutat; a végrehajtás-azonosítók a policy miatt különböznek. Mind a négy M17-validált, és a `CONVENTIONAL` azonos a STRAND-01 hagyományos végrehajtásával (`equals_strand_01_conventional = true`).

**B1:** `CONVENTIONAL` XY-út 42 583,4638 mm = SLICE-TRIAL-02 PLANAR 42 583,4638 mm (eltérés 0,0). A SLICE-TRIAL-02 BEADS sora 23 685,77 mm: az a gyöngyöket rétegen belül is átrendezte. Az ütemező gyökérmódjai rétegen belül a síkszeletelő sorrendjét tartják, ezt csak a V01/V03 mutációk módosítják.

**Generációk** (52 jelölt: 51 végrehajtható, 1 elutasított; duplikátum 0; front 2; találati arány 0,759):

| G | Jelölt | Végrehajtható | Idő s (összes) | Újrahasznált pozíciók aránya | Legjobb jelölt (mód, szülő, mutációk) | Idő s | XY-út mm |
|---|---|---|---|---|---|---|---|
| 0 | 4 | 4 | 2,32 | – | `gen-4dbccceb…` CONVENTIONAL | 6231,627 | 42 583,46 |
| 1 | 8 | 8 | 7,56 | 0,61 | `gen-c0b9633b…` CROSS_LAYER ← `gen-d4c48e3e…`; V03 ×2 | 6231,836 | 42 607,98 |
| 2 | 8 | 8 | 3,16 | 0,74 | `gen-d5c91ee9…` REGIONAL ← `gen-71840041…`; V03:NEAREST_SEAM | 6231,280 | 42 541,82 |
| 3 | 8 | 8 | 3,20 | 0,73 | `gen-e66435fe…` REGIONAL ← `gen-d5c91ee9…`; V03:NEAREST_SEAM | **6231,218** | **42 533,41** |
| 4 | 8 | 7 | 4,31 | 0,49 | `gen-4aeca8d0…` HYBRID ← `gen-23c6658d…`; V08, V01, V03 | 6231,698 | 42 591,20 |
| 5 | 8 | 8 | 9,35 | 0,65 | `gen-19d22bbc…` HYBRID ← `gen-23c6658d…`; V01 | 6232,390 | 42 675,87 |
| 6 | 8 | 8 | 26,01 | 0,59 | `gen-4311e18b…` CROSS_LAYER ← `gen-d4c48e3e…`; V03:SHIFT_SEAM | 6231,795 | 42 603,14 |

**Front:**
1. `gen-e66435fedbdf8f28ddf19578` (REGIONAL, G3, szülő `gen-d5c91ee9e131b7dbcefb7332`, V03:NEAREST_SEAM): 6231,218 s, 113,7 mm, 0 váltás, 42 533,41 mm, 8586 megszakítás.
2. `gen-cd20798cd7b12f068d06587c` (REGIONAL, G5, szülő az előző, V08 + V03:SHIFT_SEAM + V08): 6233,881 s, 42 851,47 mm, de csak 8585 megszakítás.

**Egyéb:**
- **Javulás a gyökérhez képest:** −0,41 s, −50,05 mm, −1 megszakítás.
- **Mutációk száma** (gyermekenként 1 / 2 / 3): 14 / 15 / 19.
- **Alkalmazott műveletek:** V08 28, V01 23, V02 21, V03 29.
- **Nem alkalmazható:** V04/V05/V06/V07 (rétegenként egy sziget, egy régió), V09/V10 (egyelemű tartomány).
- **Elutasított jelölt:** `gen-1db5eb53e3bb45f229fd3cf1` (CROSS_LAYER, G4, V02 + V08): `AHEAD` 18, `NOZZLE_REACH` 1. Az `ahead` = 0 mód frontja mögé tett szálat az értékelő elkapta.
- **Öröklés** (példa): `graph_id`, `mesh_sha256`, `static_cache: shared by reference`, `from_parent`, `positions_reused` 6233, ablak [1210, 3899].
- **Inkrementális és teljes értékelés** a fronton és a G0-n: 6 jelölt, legnagyobb eltérés 0,0.
- **Orientáció:** egyetlen, `ori-ecb5842a20b4b500b6b4dfda` (0°/0°), 8923 szálon; azimut [0,0].

### 8.3 definy test snakes.stl (3228 lap, 106,95 mm)

**Szálak és gráf:** 12 353 szál; a gráf azonosítója változatlan (`grf-829ac769fe11ada78badaad8`); helyben 12 229 elfogadott, 124 elutasított.

**Időigény:**
- szálak 218,8 s, gráf 260,3 s;
- statikus gyorsítótár 58,2 s, ebből építhetőség 52,5 s, 10 332 újraértékelés, 1 kör;
- a négy mód 1,4 s, generációk 6,4 s.

| Státusz (tranzitív = végrehajtási, kizárt szál nincs) | Szálak | Magasság mm |
|---|---|---|
| `BUILDABLE` | 1920 | 0,2 – 21,0 (a bead teteje) |
| `BUILDABLE_ALTERNATIVE_SUPPORT` | 23 (20 kitöltés, 3 kerület) | 20,6 – 21,0 |
| `NOT_BUILDABLE_LOCAL_REJECTED` | 124 (`BRIDGE_TOO_LONG` 113, `FLOATING_LOOP` 6, híd határon + túl hosszú 5) | 20,2 – 106,9 (főleg 22–23 és 102–106) |
| `BLOCKED_BY_PARENT` | 10 286 (9103 kitöltés, 1183 kerület) | 20,4 – 106,9 |

**Blokkolás:**
- 122 különböző gyökér.
- A leggyakoribb gyökerek a 23,4 mm-es elutasított szálak: mindegyikük 6740 blokkolt szál gyökerei között szerepel. A `blocked_strands.jsonl.gz` szálanként tartalmazza a `blocked_by`-t, a `roots`-ot és a helyi okot.
- 20 mm alatt egyetlen szál sem blokkolt.

| Mód | G0 | Végrehajtás | Szál | Becsült idő s | Aktuátorút mm | Váltás | XY-út mm | Megszakítás |
|---|---|---|---|---|---|---|---|---|
| CONVENTIONAL | `gen-94a1e5d3b1141263986caf74` | `exe-386d32774a71c208dd6f9eac` | 1943 | 968,836 | 62,4 | 0 | 9795,622 | 1842 |
| REGIONAL | `gen-7b5ba8945e33dc6a5d191c93` | `exe-dc4d151517a7c608b48425c8` | 1943 | 968,836 | 62,4 | 0 | 9795,622 | 1842 |
| CROSS_LAYER | `gen-468a96b8a00df40891671dec` | `exe-e6a5aa508b5a4334865eef7d` | 1943 | 968,836 | 62,4 | 0 | 9795,622 | 1842 |
| HYBRID | `gen-2e7663c35ba94de701b0b3a3` | `exe-eeb2c4c91b6dbd4158a1c57e` | 1943 | 968,836 | 62,4 | 0 | 9795,622 | 1842 |

**Mi az ütemezett rész:** 105 egység, 1 régió (`LAYER`), 274 egységél; a négy mód lépései azonosak.

**A STRAND-01 hagyományos sorrendje és a B1:**
- A `CONVENTIONAL` itt a STRAND-01 hagyományos sorrendje a nem ütemezhető szálak nélkül (`equals_strand_01_conventional = false`, mert hiányzik a blokkolt rész).
- **B1 a teljes sorrendre** (`trial_20261212/b1_snakes/`): a modellt újraépítve, minden szállal együtt a hagyományos sorrend XY-útja 123 798,2198 mm = SLICE-TRIAL-02 PLANAR (eltérés 0,0). A random-parton ugyanez a független összeg 42 583,4638 mm, megegyezik az ütemező értékével.

**Generációk** (52 jelölt, mind végrehajtható, front 1, találati arány 0,795):
- **Legjobb:** `gen-338a98963a741cf3ada1aef3` (CONVENTIONAL, G5, szülő `gen-94a1e5d3b1141263986caf74`, V03:NEAREST_SEAM): 968,703 s, 62,4 mm, 0 váltás, 9778,72 mm, 1841 megszakítás. Javulás: −0,13 s, −16,90 mm, −1 megszakítás.
- **Mutációk** (1 / 2 / 3): 14 / 14 / 20. Alkalmazott műveletek: V01 35, V02 30, V03 22, V08 15 (7 nem alkalmazható). V04–V07, V09, V10 nem alkalmazható.
- **Inkrementális és teljes értékelés:** 5 jelölt, eltérés 0,0.
- **Orientáció:** `ori-ecb5842a20b4b500b6b4dfda` (0°/0°) mind az 1943 szálon.

### 8.4 Dőlt tesztmodell (a négy mód különbsége)

A valós modellek sík rétegein rétegenként egy sziget van, ezért a módok nem különböznek. A különbséget a teszt két tornyos modellje (`lean_case`) mutatja, ez nem valós alkatrész:
- bal torony vízszintes, a jobb 0,6–1,6 mm között 2,0°-ra fordul (180° azimut);
- 150 szál, 2 régió, 7 minősített orientáció.

Futás: `headless_results/strand_02/lean_fixture/` (6 × 8 gyermek, 13 s).

| Mód | Becsült idő s | Aktuátorút mm | Orientációváltás | XY-út mm | Megszakítás | Emelés |
|---|---|---|---|---|---|---|
| CONVENTIONAL | 38,795 | 319,5 | 13 | 553,6 | 110 | 31 |
| REGIONAL | 48,875 | 1088,9 | 7 | 353,7 | 117 | 72 |
| CROSS_LAYER | 39,867 | 451,8 | 6 | 356,7 | 113 | 49 |
| HYBRID (= CONVENTIONAL, mindkét régió a tárgyasztalon áll) | 38,795 | 319,5 | 13 | 553,6 | 110 | 31 |
| legjobb: `gen-3fc6af08296bdb98337b7ccc` (CROSS_LAYER, G6, ← `gen-809e3128…`; V06:SWAP_REGIONS, V02, V05:SWAP_SECTIONS) | **37,017** | **258,7** | **6** | 392,7 | **91** | – |

**Értékelés:**
- A régióhoz kötött módok felére csökkentik az orientációváltásokat, és kb. 36 %-kal az XY-utat.
- A REGIONAL viszont sokat emel: a már felépült torony a fejfolyosóban van.
- A front 5 jelölt (3 CROSS_LAYER, 2 REGIONAL).
- Inkrementális és teljes értékelés eltérése 0,0.

### 8.5 Futásidő és gyorsítótár

| | random-part | snakes |
|---|---|---|
| teljes (az STL betöltése után) | 4 min 18 s | 9 min 25 s |
| ebből szálmodell + gráf (STRAND-01 kód) | 168 s | 479 s |
| statikus gyorsítótár + egységterv | 4,4 s | 58,2 s |
| négy mód (ütemezés + értékelés) | 10,9 s | 1,4 s |
| 6 generáció × 8 gyermek | 55,9 s | 6,4 s |
| találati arány (pozíció, végpont, frame, magasság, támasz, orientáció) | 0,759 | 0,795 |

## 9. Munka közben talált és javított hibák (saját, új kód)

1. **Varrat-jelzők túl engedékenyek voltak.** Egy hurokcsúcsot akkor jelölt alátámasztottnak, ha bármelyik szomszédos szakaszának bármelyik mintája alátámasztott volt; hosszú oldalon így túllógó sarokra is kerülhetett varrat. Most a csúcs melletti két mintának kell alátámasztottnak lennie. Teszt: független 2D kapszula-számítás.
2. **Hamis `NOZZLE_REACH` dőlt rétegen.** A lemez-Z-ben mért magasság miatt egy dőlt réteg korábbi szála akár 0,28 mm-rel „magasabbnak” látszott, mint ugyanannak a rétegnek egy későbbi szála, így a négy mód mind a 36 jobb tornyos szálat elutasította. Most a magasság a lerakandó szál szerszámtengelye mentén számít; függőleges tengelynél ez változatlanul a lemez-Z. Az emelés ugyanígy.
3. **HYBRID policy-eltérés.** A `LAYER`-régiók rétegfrontját a generáló a szálak tetőmagassága szerint, a validáló a lépéssorrend szerint értelmezte, így eltérő rétegcsaládok mellett a HYBRID nem validált. Most mindkettő a lépéssorrendet használja (`allow` és `fallback` a vezérlőben).
4. **Támaszkör.** Kör esetén a topologikus rendezés hibát dobott; most a kör tagjai külön státuszt kapnak (2. fejezet).
5. **Üres végrehajtás.** Ha minden szál blokkolt, a mutáció üres sorrendből sorsolt; most azonnal visszatér.
6. **Lassú újraértékelés a snakes-en.**
   - **Ok:** a STRAND-01 `coverage` minden laza mintára lefelé keresi az árnyékoló anyagot (`_shadow_below`), cellarétegenként egészen a legalsó rétegig. Ha alatta minden ki van véve (a snakes kb. 10 000 blokkolt szála fölött kb. 80 mm), ez szálanként a teljes magasságon végigmegy.
   - **Tünet:** az első próbafuttatás a statikus gyorsítótárban 11 perc után sem végzett, ezért leállítottam.
   - **Javítás:** az ítélet csak az átfedési arányoktól függ, ezért a nézet ehhez árnyékkeresés nélkül fut (`_View.of(k, shadows=False)`): a `near` az eredeti index saját legalsó rétegét használja, a keresés azonnal megáll. Ha a szál elfogadott, a teljes kereséssel még egyszer lefut, hogy az alternatíva SHADOW-szülői is meglegyenek. A STRAND-01 modul nem változott.
   - **Ellenőrzés:** az eredmény a régivel azonos (státusz, élek, `blocked_by`, gyökerek, alternatívák, újraértékelések száma) a kézi, az S1 3°-os és a tornyos modellen. A tornyos modellen 2,17 s → 0,20 s. A teszt a két nézet arányait is összeveti.

## 10. Ismert korlátok

- **Mozgás nincs tanúsítva.** A lábak ideje a `joint_linear_time_s` becslése, az emelés a lemez Z-jében közelítés, és nincs 02.7.6B `Motion5DEngine` tanúsítvány a pózok között. Ez a STRAND-03 feladata.
- **Ütközésmodell.** A fúvóka és a fej ellenőrzése a `bead_scheduling.Reach` dobozkorlátja, szálanként befoglaló dobozokkal, nem a gép geometriájával. Dőlt tengelynél a vízszintes távolság közelítés.
- **Időbecslés.** Trapéz és JOINT_LINEAR, rántás és extruder-térfogatáram nélkül. Az orientációváltás állás-és-fordulás.
- **V09/V10.** Egyelemű minősített tartomány a valós modelleken (4. fejezet).
- **Régiók.** Csak szigetláncok. A `region_slicing` régióit (dőlésrámpa, regionális szeletelés) ez a feladat nem kötötte be: a próbafuttatás sík rétegeket használ, mint a STRAND-01.
- **Költségvetés.** 6 × 8 gyermek: a front a lehetséges sorrendek elhanyagolható részét járja be; ez nem optimum, hanem korlátos javítás.
- **Rétegen belüli sorrend.** A gyökérmódok rétegen belül a síkszeletelő sorrendjét tartják, ezt csak a véletlen V01/V03 mutációk módosítják. Ezért a valós modelleken a nyereség kicsi: random-part −50 mm, szemben a SLICE-TRIAL-02 BEADS sorának 42 583 → 23 686 mm-ével, amely a gyöngyöket rétegen belül is átrendezte. Egy determinisztikus legközelebbi-szomszéd vagy gyöngycsoport-mag (a `bead_scheduling` gyöngyszintű sorrendje szálakra) a következő lépés lehet. Ebben a feladatban nem készült el.
- **Valós modellek és a módok.** A két valós modellen rétegenként egy sziget van, ezért a négy mód ott azonos; a módok közti különbséget csak a teszt dőlt modellje mutatja (8.4). Többszigetes valós modell (pl. a snakes ágai, ha a hiányzó metszetek eldőlnek) még nem futott.
- **Hiányzó geometria nincs javítva.** A snakes nem eldöntött metszetei fölött a modell blokkolt marad (8.3).

## 11. Tulajdonosi döntések

1. ~~A regiszter 2 `PENDING` bejegyzésének jóváhagyása~~ – **eldöntve:** a STRAND-02-CLOSE lezáráskor jóváhagyva (16. fejezet).
2. **V09/V10 tartománya:** maradjon-e csak a NOMINAL minősített (ekkor a V09/V10 valós modellen nem hat), vagy legyen kernel eltérített szerszámra (a GRID jelöltek minősítése).
3. **V11–V32 nevei és jelentése:** a repóban nincs katalógus; addig `INACTIVE_PRESERVED`.
4. **Vastagságtartomány és dőlt rétegek:** a 0,05–0,30 mm szabály minden ékalakú átmeneti réteget kizár (S1 3°: 28 szál; a STRAND-01 tornyos tesztje: 8), és ezzel mindent, ami rajtuk áll. Az átmeneti rétegek tervezése (lassú, ≤ 0,035-ös meredekség-lépések) a rétegtervező dolga, nem az ütemezőé.
5. **Támaszkörök dőlt rétegeknél:** a STRAND-01 gráfja dőlt ékeknél kölcsönös támaszt talál (2 szál). Kérdés, hogy a támasz-szabály szigorodjon-e (pl. normális menti irányítottság), vagy maradjon kizárás.
6. **A célok súlya:** a front most lexikografikus (idő elöl). A választás a frontból tulajdonosi preferencia (idő vagy orientációváltás vagy aktuátorút).
7. **A folytonossági rés (2 × szélesség) és az emelési ráhagyás (1 mm):** feltevés.

## 12. Kézi STL-szeletelés

Nem volt rá szükség. A próbafuttatás headless módon, az aktív profillal futott, a SLICE-TRIAL-01/02 és a STRAND-01 előkészítésével (`slice_trial_01_toolpaths.load`). Az STL-eket csak olvasta.

## 13. Mellékhatás-ellenőrzés

- **git:** a `strand-01` commithoz (`9e222db1`) képest a követett fájlok közül csak a `scripts/test_id_registry.json` változott (szándékos bővítés, 7. fejezet). A gyökér 5 STL-jének törlése a STRAND-02 előtt is fennállt (munkafa-állapot, nem e feladaté). Minden más új, nem követett fájl (1. fejezet), plusz a `headless_results/strand_02/`.
- A STRAND-01 moduljainak, a `bead_scheduling`-nek és a `layer_toolpath`-nak a SHA-256-ja egyezik a STRAND-01 futás `run.json`-jában rögzítettel (8.1).
- A validált gépgeometria, a gépprofilok, a dőléstérkép és a tudástár érintetlen.
- **Lezáráskor újraellenőrizve** (16. fejezet): a `versions/`, `tests/`, `core/` és `main.py` alatt a `9e222db1`-hez képest nincs követett változás. A `strand_graph`, `strand_orientation`, `machine_dynamics`, `bead_scheduling` és `test_strand_integration` bájtra egyezik a `9e222db1` tartalmával.

## 14. Amit ez a feladat nem csinált

- Nincs GUI-változás, teljes regresszió, STRAND-03, felhőfuttatás. A commit és a tag csak a lezáráskor készült (16. fejezet); távoli push nincs.
- Nincs mozgás-tanúsítvány, nincs extrudálás közbeni pózváltás, nincs export.
- Hiányzó geometria nincs javítva; gyártási alkalmasságot a riport nem állít.
- Az új modult a termék nem hívja.

## 15. Bizonyítékok

| Hely | Tartalom |
|---|---|
| `headless_results/strand_02/tests/discover/` | felderítés, mind a hat csomag |
| `headless_results/strand_02/tests/run_targeted_2/` | célzott futás manifesztje, gyermeknapló és ítélet (a 9.6 javítás után; az előtte futott, szintén 14/14 sikeres első futást töröltem, mert elavult) |
| `headless_results/strand_02/lean_fixture/` | a két tornyos, dőlt tesztmodell négy módja és generációi (`lean_fixture.py`, `lean_fixture.json`) |
| `headless_results/strand_02/trial_20261212/` | próbafuttatás: `run.json` (paraméterek, kódhash-ek, az orientáció-gyorsítótár azonossága), `modes.csv`, `generations.csv`, modellenként `summary.json`, `candidates.jsonl.gz` (minden jelölt teljes rekordja), `blocked_strands.jsonl.gz` |
| `headless_results/strand_02/trial_20261212/b1_snakes/` | B1 a teljes hagyományos sorrendre, mindkét modellen (`b1_full_order.py`, `b1_full_order.json`) |
| `headless_results/strand_02/trial_20261212.log` | a próbafuttatás naplója |
| `headless_results/strand_02/close_20261212/` | lezárás: `approvals.json`, `test_id_registry.pre_approval.json`, `structural_check.txt`, `compat_check.txt`, `run_targeted/`, `strand01_compat/`, `discover/` és a futások naplói (16. fejezet) |

## 16. Lezárás (STRAND-02-CLOSE, 2026-12-12)

**Utasítás:** a tulajdonos engedélyezte a STRAND-02 lezárását ("Owner authorization granted for STRAND-02 closure"), és ellenőrzés után mindkét bejegyzés jóváhagyását kérte. Algoritmus, gépprofil, GUI nem változott. G-kód nem készült, teljes regresszió nem futott.

**Jóváhagyott regiszter-bejegyzések** (`changes`, 1-től számozva):

| # | Hatókör | Azonosítók |
|---|---|---|
| 47 | `suite:pipeline` (add) | `test_strand_schedule.ActiveStrandScheduleTests.test_active_strand_schedule` |
| 48 | `child:tests/test_strand_schedule.py` (add) | a 7. fejezet 14 tesztje (`BuildabilityTests` 3, `ModeTests` 6, `GenerationTests` 5) |

**Ellenőrzés a jóváhagyás előtt:**
- A #48 azonosítói = a gyermek-bejegyzés azonosítói = a `core/slicing/test_strand_schedule.py` felderítése (14). A #47 azonosítója = a gyermek-bejegyzés `wrapper_ids` mezője, és benne van a `suites.pipeline.ids`-ben.
- A gyermek-bejegyzés az azonosítókon kívül mezőről mezőre azonos a `tests/test_strand_integration.py` (STRAND-01) bejegyzésével: aktív forrás, `require_core`, szanitizált profil, üres alap `baseline_sha256`.
- A `9e222db1`-hez képest a regiszterben csak ez változott: a #47–48 bejegyzés, a pipeline +1 azonosító és az új gyermek-bejegyzés. Az első 46 változás, a többi csomag és gyermek, valamint a `contract`, `version`, `baseline` és `*_decisions` változatlan.
- A tesztforrások hash-e változatlan a `run_targeted_2` óta. A `strand_schedule.py` `f899145a…`, egyezik a próbafuttatás `run.json`-jával.

**Jóváhagyás:** csak a két `reviewed` mező változott, `APPROVED: … ; was: PENDING: …` formában, a STRAND-01 lezárásának mintájára. A szerkezeti ellenőrzés (`structural_check.txt`) szerint a regiszter e két mezőn kívül azonos a jóváhagyás előttivel. Nincs több `PENDING` változás (48 összesen), a `pending_decisions` üres, a `child_protocol.load_registry` rendben.

**Regiszter SHA-256:** `27da53f669c6110db8608f90bbc72ad8e69389df7a3998def250c692b7c3570c` → `69e8e2464ff6624fb07c7e0cc3a9d33ef3170591f404b343598bead943d55569`. A regiszter hash-ét követett kód nem rögzíti, így máshol nem kellett frissíteni. Az új hash-t a lenti három futás manifesztje rögzíti.

**Tesztek a jóváhagyott regiszterrel** (helyben, célzottan; mindhárom kilépési kód 0):

| Futás | Parancs (`scripts/run_tests.py`) | Eredmény |
|---|---|---|
| `run_targeted/` | `--suite pipeline --select tests/test_strand_schedule.py` | `SUBSET_COMPLETED`: 1 csomagoló + 14 gyermek = 14 egyedi, 0 kihagyás, 27 s |
| `strand01_compat/` | `--suite pipeline --suite machine --select tests/test_strand_integration.py --select versions/v2.0.12/source/core/machine/test_machine_dynamics.py` | `SUBSET_COMPLETED`: pipeline 1 csomagoló + 36 gyermek, machine 5; 41 egyedi, 0 kihagyás |
| `discover/` | `--discover-only` | mind a hat csomag = regiszter (pipeline 164, machine 345, learning 133, render 6, gui 196, harness 124; összesen 968), és azonos a STRAND-02 jóváhagyás előtti felderítésével. Felderítés, nem teszteredmény. |

**STRAND-01 kompatibilitás:**
- A STRAND-01 41 célzott tesztje a jóváhagyott regiszterrel sikeres (lásd fent).
- A `strand_graph`, `strand_orientation`, `machine_dynamics`, `bead_scheduling` és `test_strand_integration` bájtra egyezik a `9e222db1` (tag `strand-01`) tartalmával. A `versions/`, `tests/`, `core/` és `main.py` alatt nincs követett változás.
- A STRAND-02 a STRAND-01 hagyományos végrehajtását változatlanul adja vissza (`test_conventional_is_the_strand_01_execution`). A B1 szerint a teljes hagyományos sorrend XY-útja mindkét valós modellen pontosan a SLICE-TRIAL-02 PLANAR értéke (8.2, 8.3).

**Commit:** csak a STRAND-02 fájljai kerültek be: `strand_schedule.py`, `test_strand_schedule.py`, `tests/test_strand_schedule.py`, `scripts/strand_02_trial.py`, `scripts/test_id_registry.json` és ez a riport. A `headless_results/` bizonyítékai helyben maradnak, nem követettek (a korábbi lezárások gyakorlata). A munkafa többi változása érintetlen: a gyökér 5 STL-jének törlése és a nem követett fájlok. Ezt a riportot a lezáró commit tartalmazza, ezért a saját commit-hash-e nem szerepelhet benne; a commitot a `strand-02` annotált tag jelöli. Távoli push nincs.

**Megmaradó korlátok** (a lezárás nem oldja fel őket):
- A 10. fejezet minden pontja: nincs mozgás-tanúsítvány, az ütközésmodell dobozkorlát, az időbecslés rántás nélküli, a V09/V10 a valós modelleken egyelemű, a régiók csak szigetláncok, a keresés korlátos, a rétegen belüli nyereség kicsi, és a négy mód a valós modelleken azonos.
- A snakes a jelenlegi geometriával nem építhető meg: 12 353 szálból 1943 ütemezhető, a hiányzó metszetek nincsenek javítva.
- A 11. fejezet 2–7. tulajdonosi döntése nyitott: V09/V10 tartománya, V11–V32, vastagságtartomány dőlt rétegeknél, támaszkörök, célsúlyok, folytonossági rés és emelési ráhagyás.
- A gépdinamika, a lerakási korlátok és a vastagságtartomány `PROVISIONAL`. A modulnak nincs élő hívója a termékben.

**Lezárási státusz:** STRAND-02 **LEZÁRVA** (`CLOSED`). Gyártási státusz: **`NOT_QUALIFIED`**, gyártásra nem kész. A STRAND-03 nem kezdődött el.
