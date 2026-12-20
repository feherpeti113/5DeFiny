# STRAND-05 – S4_MULTILAYER: korlátozott, feltételes rétegközi szálsorrend (kísérlet)

**Állapot: PASS, LEZÁRVA (2026-12-19). Kísérleti, alapból kikapcsolt.** Minden kapu (GATE-0 … GATE-IV) teljesült, a teljes 6 csomagos regresszió tiszta. A tulajdonos 2026-12-19-én jóváhagyta a #72–74 regiszterbejegyzéseket és a commitot: commit `STRAND-05` + helyi tag `strand-05`, push nélkül (8.4).

Az S4_MULTILAYER (`MULTILAYER_STRAND_ORDER_V1`, `core/slicing/strand_multilayer.py`) az S3 rétegen belüli dinamikus sorrendjét bővíti. A globális réteghatárt (LAYER_BOUNDARY) helyileg és feltételesen lazítja:

- A következő szakasz az [f, f+W] rétegekből jöhet; f a legalsó befejezetlen réteg.
- Feltétel: a ténylegesen lerakott anyagon minden fizikai ellenőrzés COMPLIANT.
- Az előre épített anyag és a visszatérő fej szétválasztását egy új fejsöprés-bizonyítás igazolja.

| Eredmény | Érték |
|---|---|
| Új, rétegközi COMPLIANT S4-terv | **9 eset**: 6/18 a NORMAL kerettel, további 3 a nagyobb kerettel. Mind a közös `simulate` visszajátszásából. A NORMAL tervek 3 ismétlésben stabilak; a nagy keretű futás 1 ismétlés. |
| Gyorsabb a legjobb korábbi (S0–S3) tervnél | **7 eset**: −0,29 … −13,6 % W=1-gyel; W=2-vel a snakes_300 −16,9 % |
| Új, de nem gyorsabb | 2 eset: snakes_115 +0,01 %, snakes_122 +0,2 %. Oka a rangsor korlátja (8.1/1). |
| Teljes valós STL az asztaltól | **spiral-cap** (22 réteg, 102 elem, `FULL_MODEL_FROM_BED`): W=1-gyel rétegközi COMPLIANT terv, 9,086 s. Ez −0,29 % az S3-hoz és −2,66 % az S0-hoz képest. |
| Nem új (= S3) | snakes (L1–3), moling_L0. A W=0 minden esetben az S3 sorrendjét adta, ahol az S3 keresése talált. |
| Fizikai támaszhiány (a sorrend nem javít rajta) | floating, vase, spiral, moling 3–8 / 5–13, fülbevaló-sapka és -tű |
| molingov6 L8:D | Fizikai támaszhiány: más réteg anyaga sem támasztja. A 9–13. réteg csak olyan feltevéssel érhető el, amelyet a fizika elutasít (7.1). |
| S4 kikapcsolva | 15/15 STRAND-04-eset bitre azonos (T14) |
| Tesztek | 22 + 2 új teszt (T1–T14). Célzott futások: pipeline 123 + GUI 20 egyedi, 0 kihagyás. Teljes regresszió: 1930 egyedi, 0 kihagyás, exit 0 (5.4). |
| Tesztregiszter | #72–74 **APPROVED** (tulajdonosi jóváhagyás 2026-12-19; regiszter `13fc8122…`, 8.3–8.4) |

**Keretek:**

- Ág: `evolve-03`, bázis `7a09fdc` (STRAND-04 + a #69–71 jóváhagyása).
- Lezárás: commit `STRAND-05` + helyi annotált tag `strand-05` (8.4). **Nincs push.**
- Gép: Intel Mac (i5-6267U, 4 szál, 8 GB), macOS 12.7.6, Python 3.9.6. **Raspberry Pi 4-en semmi nincs mérve.**
- A gyártási státusz változatlan: `NOT_QUALIFIED`, a kísérlet `PREVIEW_ONLY`, a gyártási export `EXPORT_REFUSED`.
- Nincs G-kód és gépi parancs. A STRAND-05 nem ír az élő tudástárba (`geometry_knowledge`, `learning_db`).
- A gépprofil (config-v1.2) nem változott.
- A STRAND-06 **nem kezdődött el**.
- Bizonyítékok: `headless_results/strand_05/` (GATE-0, mérések, molingov6, tesztek, regresszió, `commands.sh`, hash-listák). Az útvonalak ehhez a mappához viszonyítva értendők, ha nem a repó gyökeréből indulnak.

---

## 1. Bázis, előfeltételek, geometriai állapotfelmérés (GATE-0)

### 1.1 Bázis és előfeltételek

- **Bázis:** ág `evolve-03`, HEAD `7a09fdc`.
  - Ez a STRAND-04 registry-jóváhagyási commitja; a `strand-04` tag a `26868b9`-re mutat.
  - Regiszter `1a793c62…`, #69–71 APPROVED.
  - A helyi állapot egyezett a feladatleírással: STRAND-04-zárás, 1906 egyedi teszt.
- **AGENTS.md / CLAUDE.md:** a repóban nincs.
- **A felhasználó elemei érintetlenek:**
  - a staged `geometry_knowledge.sqlite`;
  - a felhasználói törlések;
  - a GUI-exportok, köztük a futás közben keletkezett újak (`strand_03/gui_exports/20261218-18…`, `vis_03/gui_exports/20261218-103403`, `…-190741`);
  - a `headless_results/gui/config-v1.2/20261218-19…` futások;
  - `perf_02/.chain.sh`, `TASK-STRAND-05.md`.
- **S0–S3 referencia:** a STRAND-04 mérés digestjei (`headless_results/strand_04/bench/s3_normal/raw.jsonl`). Az S4 nélküli futás ezekkel bitre egyezik (T14, 5. fejezet).

### 1.2 Hol él a globális réteghatár (LAYER_BOUNDARY)

| Hely | Mit tesz | S4 |
|---|---|---|
| `adaptive_strand_scheduling.build_strategy` (S0–S2) | rétegenkénti ciklus, egy réteg minden eleme a következő előtt | változatlan |
| `strand_dynamic.DynamicSearch.allowed` (S3) | jelölt csak a legalsó befejezetlen ablakrétegből (`RULES: LAYER_BOUNDARY`) | változatlan; az S4 a saját `allowed`-jával [f, f+W] |
| `strand_graph` `CONVENTIONAL_LAYER_ORDER` (STRAND-01) | a hagyományos végrehajtási sorrend | változatlan |
| `strand_schedule` (STRAND-02) | CONVENTIONAL / REGIONAL / HYBRID LAYER-szabály; a CROSS_LAYER mód csak a `bead_scheduling` DAG-on, az adaptív motorhoz nem kötött | változatlan |
| `simulate` / `check_step` | sorrendfüggetlen fizika (a jelen lévő anyag); **a csúcssík csak réteghatár mellett elég** | az S4-tervezőn fejsöprés (3.3) |
| `Window.prior_layer_ids` | az ablak alatti réteg deklarált anyagként | diagnosztikai előtag jelölése (`scope_of`) |

### 1.3 Eltérések, amelyeket találtam (nem javítottam: nem S4-feladat)

1. **Nem igazolt rétegek az S0–S3-ban.** Az S0–S3 csendben kihagyja a nem igazolt rétegeket (nincs száluk), ezért szürke rétegű ablakon is lehet COMPLIANT. Az S4-nek kapuja van (`geometry_gate`): nem igazolt réteget soha nem lép át, és ott `GEOMETRY_NOT_PROVEN`. Az S0–S3 viselkedését nem változtattam (T14).
2. **Kétféle rétegállapot.** A rétegsorozat saját állapota (`GEOMETRY_OK`) és a szálmodell szakaszállapota (`UNRESOLVED`) eltér:
   - dna_small: 15/15 `GEOMETRY_OK` a sorozatban, de 13 réteg szakasza UNRESOLVED;
   - guinlet: 292 `GEOMETRY_OK`, 227 nem igazolt szakasz.

   Két különböző ellenőrzés. Az S4 a szakaszállapotot használja (szigorúbb).
3. **molingov6 (b) diagnosztika.** Ha a prefixből csak az L8:D-t veszem ki, az S3 ORDER_DEPENDENT-nek osztályoz. Ennek oka, hogy az elemek statikus ítéletét az ablak a teljes 8. réteggel számolta. A diagnosztika ezért külön végállapot-ítéletet is számol (7. fejezet).

### 1.4 Geometriai felmérés (fejlesztés nélkül)

**Beállítások:**

- robusztus geometria a GUI automatikus szakaszjavításaival, 0,2 mm, 0,4 mm, 20 % kitöltés, eredeti elhelyezés;
- snakes és molingov6 a STRAND-03/04 beállításával: S2 'model', molingov6-nál automatikus talp B01 180°;
- modellenként 900 s keret (+600 s türelmi idő);
- bizonyíték: `headless_results/strand_05/gate0_geometry/` (`summary.csv`, `<modell>.json/.log`).

**Mit mér a táblázat:**

- „szürke” = nem OK szakaszú réteg;
- pályalefedés = az OK rétegek közül azok, amelyeknek van szála;
- hiányzó támasz = szál, amelynek a **végállapotbeli** (a modell minden anyaga jelen) támasza REJECTED;
- blokkolt = tőle (támaszéleken át) függő szál;
- építhető = nem elutasított, nem blokkolt, nem bizonytalan szálak aránya.

| Modell | Rétegek (vizsgált) | Szürke | Kontúr % | Pálya % | Szál | Hiányzó támasz | Blokkolt | Építhető % | Első sikertelen lépés |
|---|---|---|---|---|---|---|---|---|---|
| SNAKES | 534 (534) | 0 | 100 | 100 | 12 581 | 69 | 10 378 | 17,0 | L100 hiányzó támasz (kerület, FLOATING_LOOP) |
| EiffelTower_fixed | 604 (**320**, keret) | 15 | 95,3 | 100 | 10 926 | 1 264 | 9 308 | 3,2 | L6 hiányzó támasz (kerület, BRIDGE_TOO_LONG) |
| guinlet_flat_bottom | 292 (292) | 227 | 22,3 | 100 | 835 | 69 | 743 | 2,6 | L0 geometria nem igazolt (UNRESOLVED) |
| Baby_Yoda (v2.24) | 449 (449) | 74 | 83,5 | 100 | 9 231 | 296 | 8 344 | 6,4 | L10 geometria nem igazolt |
| DNA-small | 15 (15) | 13 | 13,3 | **0** | 0 | 0 | 0 | 0 | L0 geometria nem igazolt; az OK rétegeken sincs szál |
| Hairy_Lion (small) | 259 (259) | 9 | 96,5 | 100 | 4 496 | 649 | 3 338 | 11,3 | L1 hiányzó támasz (BRIDGE_TOO_LONG) |
| molingov6 | 154 (154) | 0 | 100 | 100 | 901 | **1** (L8:D) | 285 | 68,3 | L8 hiányzó támasz (kerület, FLOATING_LOOP) |
| BE-body (kontroll) | 328 (**160**, keret) | 0 | 100 | 100 | 30 754 | 339 | 21 869 | 27,8 | L1 hiányzó támasz (BRIDGE_TOO_LONG) |
| sanding_stick (kontroll) | 49 (49) | 0 | 100 | 100 | 1 692 | 30 | 1 089 | 33,9 | L1 hiányzó támasz (kitöltés, BRIDGE_TOO_LONG) |
| art_vase_3 (kontroll) | 953 (**160**, keret) | 0 | 100 | 100 | 11 119 | 174 | 10 516 | 3,4 | L1 hiányzó támasz (FLOATING_LOOP) |

**Következtetések:**

- A vizsgált tíz modellből **egyik sem lehet teljes modellként COMPLIANT** a jelenlegi támaszmodellben. Vagy nem igazolt a geometria, vagy már az első rétegekben hiányzik a fizikai támasz.
- Ezt **sorrend nem javítja:** a végállapotban, minden anyag jelenlétében is REJECTED.
- A geometriailag hibás réteget nem kezelem sorrendi kudarcként; az S4 ott `GEOMETRY_NOT_PROVEN`.
- A három `PARTIAL` sor a keret miatt nem a teljes modell (vizsgált rétegek zárójelben). Ezekre nincs állítás a vizsgált részen túl.
- A **teljes, kezelhető valós STL-hez** külön próbával választottam modellt: rétegszám, elemszám, szigetek, minden szakasz OK (6. fejezet).

## 2. Modulok, adatszerkezetek, paraméterek

### 2.1 Új és módosított fájlok

| Fájl | Változás |
|---|---|
| `core/slicing/strand_multilayer.py` (**új**, 508 sor) | `MultilayerSearch` (az S3 `DynamicSearch` leszármazottja): rétegablak, csoportos előszűrés, két pontos levágási szabály, pontos állapotösszevonás, S4-osztályozás, összegzés/fallback; `scope_of`, `layer_profile`, `search` |
| `core/slicing/adaptive_strand_scheduling.py` | `S4`, `MultilayerParams`, `AdaptiveParams.multilayer` (alapból `None`), `with_multilayer`, `Strategy.multilayer`; `simulate` S4-ága (`_MultilayerTrack`, `multilayer_rules`, `geometry_gate`, megfelelőségi kulcsok); `multilayer_planner`, `run_multilayer`; a `run()` az S3 után futtatja; `multilayer_decisions.jsonl.gz`; `ML_METRICS`; a `_deposition_check` az S4-tervezőn a fejsöprést is alkalmazza |
| `core/slicing/strand_transitions.py` | `HeadSweep` (`HEAD_BODY_SWEEP_SEPARATION_V1`), `TransitionPlanner.enable_head_sweep`, `_target_rank(b, a)` = a két végpont rétegrangjának minimuma, `WORKPIECE_COLLISION` → REJECTED, `WORKPIECE_PROVEN`, `SWEEP_UNPROVEN`; S0–S3 tervezőn ki van kapcsolva |
| `core/slicing/strand_dynamic.py` | viselkedésazonos horgok: `_rejected`, `_root_cost`, `_signature`, `_decision_extra` (az S3 kimenete bitre azonos, T14) |
| `core/ui/adaptive_strand_view.py` | „S4 többrétegű sorrend (kísérlet)” jelölő + W mező (saját sorban), paraméterek, lépésenkénti K/L-keret, más rétegek anyaga, jelentésszöveg |
| `core/ui/gui_actions.py` | két új bejegyzés: `adaptive.s4_box`, `adaptive.s4_lookahead` |
| `batch_slice.py` | `--adaptive-s4 {off,on}`, `--adaptive-s4-lookahead W`, `--adaptive-s4-max-height-mm`, `--adaptive-s4-bounds C,B,D,K,E`; CSV-oszlopok csak S4-gyel |
| `core/slicing/test_strand_multilayer.py` (**új**, 22 teszt), `core/ui/test_main_window_multilayer.py` (**új**, 2 GUI-teszt), `tests/test_strand_05.py` (**új** wrapper) | tesztek (5. fejezet) |
| `scripts/test_id_registry.json` | #72–74, a lezáráskor **APPROVED** (8. fejezet) |
| `scripts/strand_05_geometry.py`, `strand_05_moling.py`, `strand_05_bench.py` (**új**) | GATE-0, §7.1, mérés |

### 2.2 Paraméterek

`MultilayerParams` (`MULTILAYER_STRAND_ORDER_V1`, fagyasztott adatosztály):

| Mező | Alap | Jelentés |
|---|---|---|
| `layer_lookahead` (W) | 1 | jelöltek az [f, f+W] rétegekből; 0 = az S3 réteghatára (kontroll); egész 0…8. **FELTÉTELEZETT mérési korlát**, nem fizikai határ, nem a gépprofil része |
| `max_height_mm` | nincs | opcionális: a jelölt teteje legfeljebb ennyivel lehet az f réteg teteje fölött (asztalkeret, z fel) |
| `search` | `DynamicParams()` | a STRAND-04 NORMAL korlátai: 5 jelölt, 3 állapot, 4 mélység, 3 visszalépés, 4000 kibontás, 20 000 élő állapot; `diagnostics` = ágankénti napló kapcsoló |

- `AdaptiveParams.multilayer = None` → a paraméterhash és minden digest változatlan (T14).
- `with_multilayer(p, True | W | MultilayerParams | False | None)`.
- CLI: `--adaptive-strand-scheduling --adaptive-s4 on --adaptive-s4-lookahead 1`; S4-opció `on` nélkül hiba.
- GUI: a W mező csak bekapcsolt S4 mellett aktív; egyik sem mentett beállítás (a 29 beállítás marad).

### 2.3 Eredményadatok

- Stratégianév: `S4_MULTILAYER[W1]`; diagnosztikai változat: `+PARTIAL` (a legjobb részsorrend, sosem teljes), `+GEOMETRY_PREFIX` (a nem igazolt réteg alatti rész).
- Lépésrekord: `state['multilayer']` = {K (globális lépésszám), L (rétegindex), frontier, frontier_after, top, open_layers, ahead, return_to_lower, island, segment}.
- `ML_METRICS`: crosses_layer_boundary, steps_ahead, returns_to_lower_layer, max_layers_ahead, max_open_layers, max_ahead_height_mm, sweep_proofs, min_sweep_gap_mm.
- Összegzés (`result.multilayer`): státusz, kategória, hatókör, kapu, lefedett rétegek, visszajátszás, `same_order_as`, `new_order`, `boundary_crossing_plan`, fallback (`counted_as_s4: False`), keresési számlálók, levágások szabályonként (`doomed_by`), fejsöprés-számlálók, cache-ek, döntésminta.

## 3. Szabályok, koordinátakeretek, cache-érvényesség

### 3.1 Rétegablak

- f = a legalsó ablakréteg, amelyben még van lerakandó elem. Üres és lezárt réteg nem tartja vissza.
- Jelölt csak az [f, f+W] rétegekből; opcionális magassági korlát.
- **Nem igazolt réteget (szakasz nem OK/EMPTY) a keresés soha nem lép át.** Alatta jelölt diagnosztikaként tervez, az S4 eredménye ott `GEOMETRY_NOT_PROVEN`.
- Kötelező függőségek (csak a globális rétegzárás lazul):
  - egy szál egyféle ábrázolásban;
  - egy hurok darabjai indexsorrendben;
  - a kitöltés a saját (azonos rétegbeli) szigete kerületei után. Más réteg szigete nem előfeltétel.
  - deklarált támaszélek;
  - körmentesség.
  - A visszajátszás (`multilayer_rules`) mindegyiket újra ellenőrzi: `LAYER_WINDOW_LIMIT`, `HEIGHT_LIMIT`, `CYCLIC_DEPENDENCY`, `DEPENDENCY_NOT_MET:<fajta>`.

### 3.2 Helyi támasz és fizikai ellenőrzés

Minden jelölt **ugyanazt** a `check_step`-et kapja, mint a `simulate`, abban az anyagállapotban, amelyben lerakódna:

- **Támasz:** a ténylegesen lerakott anyagon (`BuildState.present`). Még le nem rakott anyag soha nem támaszt. Felsőbb anyag alsót soha nem támaszt: a támaszmodell csak az alatta érintkező anyagot nézi.
- **Lerakási póz:** gépi burok, tanúsítványok.
- **Munkadarab:**
  - a csúcssík (`TIP_PLANE_SEPARATION_V1`);
  - előreépített anyagra a fejsöprés (`HEAD_BODY_SWEEP_SEPARATION_V1`), lásd 3.3.
- **E=0 átmenet:** tanúsított átmenet az utolsó kilépésből, aktuátorhatárokkal.
- **Bővítés:** csak COMPLIANT lépés bővül tovább; NOT_PROVEN vagy REJECTED lépés lezárja az ágat.
- **Visszajátszás:** a választott sorrendet végül a közös `simulate` játssza vissza a kezdőállapotból. A keresés ítélete nem bizonyíték.

### 3.3 Előreépített anyag és a fej (HEAD_BODY_SWEEP_SEPARATION_V1)

**Miért kell.** Egy réteggel magasabb anyag 0,15 mm-rel a csúcssík fölé ér (rétegvastagság 0,2 mm, csúcsrés 0,05 mm). Erre a csúcssík-szabály csak NOT_PROVEN-t ad.

**A bizonyítás.** Ha az asztal nem forog, minden lefedett fejtest csak eltolódik:

- a fej X/Y-ban;
- a gerenda Y-ban;
- a fúvóka a csúcsnál vágva, fűtőblokk, fejburkolat.

Az eltolási törvényt két állapoton ellenőrzi. Egy egyenes mozgás két végének AABB-je így tartalmazza a söprést. Ha ez minden kiálló gyöngydoboz AABB-jétől diszjunkt, a mozgás teljes hosszán szétválasztott.

**Mikor alkalmazza.** Csak ha minden kiálló anyag rétegrangja nagyobb a forrás- és célréteg rangjának minimumánál. Az S3 réteghatára alatt ilyen anyag nincs, ezért W=0 pontosan az S3 ellenőrzéseit kapja.

**A három lehetséges kimenet:**

| Helyzet | Eredmény |
|---|---|
| a söprés minden kiálló dobozt elkerül | SWEEP_SEPARATED |
| mintavételezett állapotban (u ∈ {0, .25, .5, .75, 1}) közös belső pont van a fejtest és egy gyöngydoboz között | `WORKPIECE_COLLISION` → REJECTED (bizonyított ütközés) |
| átfedés, de tanú nincs | NOT_PROVEN |

**Nem értékeli:** az anyag és a keret, kocsik, teleszkópok, asztal viszonyát. Ez nyitott pont (8. fejezet).

**Hézag:** a szétválasztás csak a numerikus 1e-7 mm-es határral (`MARGIN_MM`) számol a konzervatív AABB-burkok között. Fizikai minimális hézagot nem követel; a mért legkisebb hézag a tervekben szerepel (`min_sweep_gap_mm`). Nyitott pont: 8.1/3.

### 3.4 Pontos levágás és állapotösszevonás

Mindkét szabály csak olyan állapotot zár ki, amelyből nincs teljes COMPLIANT terv. Indok: az anyag soha nem tűnik el, a függő lerakás állapotai rögzítettek, a dobozok csak gyűlnek.

| Szabály | Mikor zár ki | Miért pontos |
|---|---|---|
| `DOOMED_BY_COLLISION_WITNESS` | előreépítő lépés után egy függő, alacsonyabb rétegű közeli elem lerakásának ütközési tanúja van | a tanú minden későbbi állapotban megmarad |
| `DOOMED_BY_UNPROVEN_SWEEP` | a függő lerakás söprése `CONTINUOUS_SEPARATION_UNPROVEN` | az átfedő dobozpár megmarad, a lerakás nem válhat igazolttá |

- A `NOTHING_PROTRUDES` eset szándékosan kimarad, mert nem monoton: később hozzáadott, szétválasztott előreépített anyag igazolttá tenné.
- A pontosságot a kis kimerítő példa ellenőrzi: az elfogadott halmaz = az összes sorrend független visszajátszása (T10).
- **Állapotösszevonás** csak azonos jövőjű állapotokra: azonos lerakott halmaz, utolsó elem és irány, nyitott extrudálási szakasz (`(done, last, run_mm)`). Az S3 a nyitott szakasz nélkül vonja össze.
- **Előszűrés csoportonként:**
  - a frontier-rétegen az S3 előszűrése: ugyanaz a C jelölt, ugyanabban a sorrendben;
  - utána legfeljebb C előreépítő jelölt.
  - Egy közös vágásnál a közeli előreépítő elemek kiszoríthatták az egyetlen járható frontier-elemet. Fejlesztés közben ez meg is történt a spiral-cap W=2 futásán: a kiszorított elem az L2:A1 volt, az eredmény NO_PLAN_BACKTRACK. A csoportos előszűréssel ugyanez a futás FOUND, ugyanabban a sorrendben, mint az S3.

### 3.5 Koordinátakeretek

| Keret | Konvenció | Ahol |
|---|---|---|
| asztal (munkadarab) | z fel, mm az asztal fölött; rétegmagasság, `max_height_mm`, gyöngydobozok | támasz, magassági korlát, profil |
| gép (világ) | Z1–Z2 = X, Z1→Z3 = Y, **Z lefelé**; a csúcssík és a fejtestek itt | csúcssík, söprés (`B` = asztalbázis) |
| rétegindex | a sorozat indexe (K/L-ben L) | ablak, frontier, jelentés |
| rétegrang | az ablakon belüli sorrend (`layer_rank`) | söprési rangszabály |

### 3.6 Cache-ek érvényessége

| Cache | Kulcs, érvényesség |
|---|---|
| támasz | (szálbejegyzés, a látható jelenlévő anyag bitmaszkja), pontos |
| gépi és FK | pontos állapotkulcsok; az S3-mal közös, de állapotfüggetlen |
| S4-tervező | külön `TransitionPlanner`-példány bekapcsolt söpréssel; az `identity_key`-ben szerepel, ezért nem keveredik az S0–S3 tervezőkkel; `multilayer_planner(window)` csak az ugyanahhoz az ablakhoz tartozót használja újra |
| keresési állapot | a gyerek a szülő állapotának másolata (`fork`) + a saját lerakása; más anyagállapotú szülőtől semmi nem öröklődik |

## 4. Példa: nem monoton K/L sorrend valós azonosítókkal

**Eset:** `full_spiral_cap`, vagyis a teljes `stl/SPIRAL GALAXY EARRING - 4633448/files/spiral-cap.stl` az asztaltól.

- Hatókör `FULL_MODEL_FROM_BED`: 22 réteg, mind OK; 102 elem; két sziget (A, B).
- Beállítás: robusztus geometria, S0_PLANAR_XY 0,2 mm, eredeti elhelyezés.
- Stratégia `S4_MULTILAYER[W1]`, NORMAL keret.
- A közös `simulate` visszajátszása COMPLIANT.

**Rétegfutások** (`↓` = visszatérés alacsonyabb rétegre):

`L0×21 L1×5 L2×6 L3×5 L4×6 L5×5 L6×3 L7×3 L8×1 L9×1 ↓L8×1 L9×1 L10×1 L11×1 ↓L10×1 L11×1 L12×1 L13×1 ↓L12×1 L13×1 L14×1 L15×1 ↓L14×1 L15×1 L16×2 L17×2 L18×1 L19×1 L20×1 L21×1`

**A visszajátszás lépései K = 54–62 között** (`bench/example_nonmonotone.json`):

| K | L | Elem | Szál | Szegmens | Frontier (előtte) | Nyitott rétegek (utána) | Lépés | Támasz | Munkadarab | Átmenet |
|---|---|---|---|---|---|---|---|---|---|---|
| 54 | 7 | L7:A2 | `str-3bb3f9527ce6ede4fc201b5b` | `seg-3e2b8a68b2af…` | 7 | – |  | ACCEPTED | SEPARATED | CONTINUATION 0,000 s |
| 55 | 8 | L8:B | `str-a38e4363791818e4a394cef0` | `seg-be37de040de4…` | 8 | [8] |  | ACCEPTED | SEPARATED | LAYER_CHANGE 0,129 s |
| 56 | 9 | L9:B | `str-0000d3c5ae0b5b75807b5617` | `seg-f7225a672fd7…` | 8 | [8, 9] | **előre** | ACCEPTED | SEPARATED | LAYER_CHANGE 0,121 s |
| 57 | 8 | L8:A | `str-a7f0a46399ed905b42c0262b` | `seg-71f8ccd6787c…` | 8 | [9] | **vissza** | ACCEPTED | **SWEEP_SEPARATED** | LAYER_CHANGE 0,138 s |
| 58 | 9 | L9:A | `str-86b9fd9605e1c0f51ab79bb4` | `seg-31064430d76d…` | 9 | – |  | ACCEPTED | SEPARATED | LAYER_CHANGE 0,121 s |
| 59 | 10 | L10:A | `str-1c1e5e9b6d7428fb8c52c6bd` | `seg-c97b70b1949e…` | 10 | [10] |  | ACCEPTED | SEPARATED | LAYER_CHANGE 0,126 s |
| 60 | 11 | L11:A | `str-c575e4a9f71f703031fda70a` | `seg-4224b6e02556…` | 10 | [10, 11] | **előre** | ACCEPTED | SEPARATED | LAYER_CHANGE 0,118 s |
| 61 | 10 | L10:B | `str-afcf16141a9ab8fbe519dacb` | `seg-1f7d3215f170…` | 10 | [11] | **vissza** | ACCEPTED | **SWEEP_SEPARATED** | LAYER_CHANGE 0,143 s |
| 62 | 11 | L11:B | `str-19b68daaf20fbd2243f36543` | `seg-65da43f7c7bd…` | 11 | – |  | ACCEPTED | SEPARATED | LAYER_CHANGE 0,118 s |

**Mi történik:**

- **K=55–56.** Az L8:B után a terv az L9:B-t rakja le, miközben az L8:A még függőben van (frontier 8, nyitott rétegek [8, 9]).
  - A W=1 ablak ezt megengedi.
  - Az L9:B a már lerakott L8:B-n áll: SUPPORTED_PREFERRED, támasztott arány 1,0.
- **K=57.** Visszatérés az L8:A-ra.
  - Az L9:B ekkor 0,15 mm-rel a csúcssík fölé ér, ezért a csúcssík-szabály egyedül nem bizonyít.
  - A fejsöprés bizonyít: 73 pózállapot, az L9:B 69 kiálló doboza, legkisebb hézag 0,416 mm, eredmény `SWEEP_SEPARATED`.
  - Az L8:A támasza a lerakott 7. rétegen ACCEPTED (BRIDGED, 0,96).
- **K=58.** Az L9:A után a 9. réteg zárul, a frontier 10.
- **K=60–61.** Ugyanez a minta a 10–11. rétegen. Az L11:A előre kerül, az L10:B-nél a söprés 50 dobozzal, 1,144 mm hézaggal bizonyít.

**Hatás:** a fej egy szigeten marad két rétegen át, és csak utána vált.

| Mutató | S3 | S4 |
|---|---|---|
| Szigetváltás | 10 | 2 |
| E=0 út | 78,5 mm | 70,3 mm |
| total_s | 9,113 s | 9,086 s |

- Ez −0,29 % az S3-hoz és −2,66 % az S0-hoz képest.
- Minden anyag pontosan egyszer szerepel; a lefedés 100 %.

**Döntési napló:**

- A teljes döntési napló: `bench/s4_normal/decisions/full_spiral_cap/multilayer_decisions.jsonl.gz`.
- Az első 40 döntés és a visszajátszás: `bench/decision_samples/full_spiral_cap_W1.json`.
- Minden döntés tartalmazza:
  - a jelölteket költséggel;
  - a választottat;
  - az elutasítottakat okkal, osztállyal és hiányzó szülőkkel;
  - az anyagállapot-azonosítót.
- Az elutasított rekordokban valós szálazonosítók (`str-…`) szerepelnek.

## 5. Tesztmátrix, GATE-eredmények, parancsok

### 5.1 GATE-eredmények

| Kapu | Tartalom | Eredmény | Bizonyíték |
|---|---|---|---|
| GATE-0 | Modul- és LAYER_BOUNDARY-térkép, S0–S3 referencia, eltérések, 10 modell geometriai állapota | **PASS** (1. fejezet) | `gate0_geometry/summary.csv`, `<modell>.json/.log` |
| GATE-I | W=0 kontroll = S3 | **PASS**. Lásd az **I** jegyzetet a táblázat alatt. | T1; `bench/s4_normal/summary.csv` (`w0_same_order_as`), `bench/s4_large/summary.csv` |
| GATE-II | W=1 kísérlet és W=2 összehasonlítás, teljes fizikai ellenőrzés, csak COMPLIANT lépés bővül, a négy státusz, fallback | **PASS**. Lásd a **II** jegyzetet. | `bench/comparison.csv`, `bench/summary.json`, `bench/decision_samples/` |
| GATE-III | CLI `--adaptive-strand-scheduling --adaptive-s4 on --adaptive-s4-lookahead 1`; GUI = headless; ha az S4 ki van kapcsolva, minden digest változatlan | **PASS**. Lásd a **III** jegyzetet. | T13, T14; `bench/off_identity/summary.csv` |
| GATE-IV | T1–T14, regiszter #72+ PENDING, valós esetek (köztük teljes STL az asztaltól), teljes 6 csomagos regresszió | **PASS**: T1–T14 zöld, #72–74 PENDING (a lezáráskor APPROVED, 8.4), valós és teljes STL-esetek (6. fejezet), teljes regresszió 1930 egyedi / 0 kihagyás / exit 0 | 5.3–5.4; `regression/` |

**I – a W=0 kontroll.** A W=0 az S3 sorrendjét adja minden olyan esetben, ahol az S3 keresése talált:

- 10 eset a NORMAL kerettel;
- 3 eset a nagyobb kerettel.

Ahol az S3 fallbackre szorult (`+FALLBACK`), ott a W=0 sem talált.

**II – a W=1/W=2 eredmények:**

- **9 új, rétegközi COMPLIANT terv**: 6 a NORMAL kerettel, 3 a nagyobb kerettel.
- Mind a közös `simulate` visszajátszásából.
- A NORMAL futás digestjei 3 ismétlésben stabilak; a nagy keretű futás 1 ismétlés.

**III – a CLI, a GUI és a kikapcsolt S4:**

- Az `off_identity` futásban mind a 15 STRAND-04-eset digestje azonos a STRAND-04 digestjével.
- Az S4-gyel futó S0–S3 digestje 18/18 esetben azonos a kikapcsolt S4-ű futáséval.

### 5.2 Parancsok

Mindegyik a repó gyökeréből fut; a teljes lista: `headless_results/strand_05/commands.sh`.

```sh
# GATE-0 (10 modell, modellenként 900 s keret)
.venv/bin/python -B scripts/strand_05_geometry.py run --budget-s 900 --grace-s 600
# célzott tesztek a futtatóval
.venv-dev/bin/python scripts/run_tests.py --suite pipeline --select tests/test_strand_05.py \
    --select tests/test_strand_04.py --select tests/test_adaptive_strand_scheduling.py \
    --select tests/test_perf_02.py --out headless_results/strand_05/tests/pipeline_select
.venv-dev/bin/python scripts/run_tests.py --suite gui \
    --select versions/v2.0.12/source/core/ui/test_main_window_multilayer.py \
    --select versions/v2.0.12/source/core/ui/test_main_window_dynamic.py \
    --select versions/v2.0.12/source/core/ui/test_main_window_adaptive_strand.py \
    --select versions/v2.0.12/source/core/ui/test_main_window_actions.py \
    --out headless_results/strand_05/tests/gui_select
# mérési lánc (off_identity, s4_normal, cold_w0/w2, s4_large, molingov6), majd az összesítők
zsh headless_results/strand_05/bench_chain.sh
.venv/bin/python -B scripts/strand_05_bench.py deliver
# teljes regresszió a végleges forrás pillanatképén
zsh headless_results/strand_05/regression_run.sh
# használat
.venv/bin/python batch_slice.py <stl> --adaptive-strand-scheduling --adaptive-s4 on \
    --adaptive-s4-lookahead 1
```

GUI-ban az S4 így kapcsolható be:

1. Fő oldal.
2. Oldalsáv: „Adaptív szálütemezés – kísérleti”.
3. Bekapcsolva, keresés S3, „S4 többrétegű sorrend (kísérlet)”, W.
4. Szimuláció.
5. Előnézet…

Az S4 bekapcsolása nem mentett beállítás.

### 5.3 Tesztmátrix (T1–T14)

Új tesztek: `core/slicing/test_strand_multilayer.py` (22; a `tests/test_strand_05.py` wrapper gyermekei) és `core/ui/test_main_window_multilayer.py` (2 GUI).

| T | Tartalom | Teszt |
|---|---|---|
| T1 | W=0 kontroll = az S3 sorrendje (azonos lépések, azonos visszajátszás) | `ModelTests.test_w0_is_the_s3_control` |
| T2 | két torony: az A felső rétege a B alsójának befejezése előtt, visszajátszva COMPLIANT, minden anyag pontosan egyszer | `test_two_towers_cross_the_layer_boundary` |
| T3 | részleges rétegek: nyitott rétegek, darabsorrend, kitöltés a saját kerületek után | `test_two_towers_…`, `RuleTests.test_piece_order_and_infill_after_own_perimeters` |
| T4 | három sziget és szigetenként több hurok (tubes) | `test_three_islands_and_several_loops` |
| T5 | elágazás és összefutás: minden támaszforrás előbb lerakva | `test_branching_and_merging` |
| T6 | lebegő kontroll: NO_PLAN, `MISSING_PHYSICAL_SUPPORT`, nincs virtuális támasz | `test_the_floating_control` |
| T7 | utólagos ütközés: az előreépített torony a visszatérő fejjel ütközik (tanú: fúvóka) → REJECTED; a távoli torony söprése szétválasztott; S3-tervező csak csúcssíkkal (NOT_PROVEN); levágások szabályonként; a tanú több anyaggal is megmarad | `test_late_collision_with_built_ahead_material` |
| T8 | kihagyás, duplikáció, rétegablak, darabsorrend, kör: elutasítva | `RuleTests` (4 teszt) |
| T9 | cache-ek, koordináták, tervező-szétválasztás, összevonási aláírás; determinizmus | `test_caches_coordinates_and_planner_separation`, `test_determinism` |
| T10 | pontos referencia: 2 sziget × 2 réteg, mind a 24 sorrend független `simulate`-tel; az elfogadott halmaz = a kimerítő S4 halmaza (6 támasz-konzisztens sorrend); elfogadott rétegközi (A3 A4 B3 B4) és elutasított (A4 elsőként: SUPPORT) sorrend; Pareto egyezik | `ExactEnumerationTests` (3) |
| T11 | paraméterek és korlátok; keresési korlátok → NO_PLAN_BUDGET / PARTIAL (nem bizonyíték), állapotkorlát, megszakítás | `test_parameters_and_bounds`, `test_search_limits_are_no_plan_and_no_proof` |
| T12 | hatókör (diagnosztikai előtag jelölve), geometriai kapu (UNRESOLVED szakasz → GEOMETRY_NOT_PROVEN, alatta tervez; EMPTY nem blokkol), magassági korlát; teljes modell az asztaltól (FULL_MODEL_FROM_BED) | `test_scope_geometry_gate_and_height_bound`, `test_a_model_from_the_bed` |
| T13 | `batch_slice.py` kapcsolók (`--adaptive-s4 on --adaptive-s4-lookahead 1`, hibás kombinációk) és GUI (alapból ki, nem mentett, GUI = headless digest, lépésenkénti K/L/frontier) | `test_batch_slice_flags`, `MultilayerWindowTest` (2) |
| T14 | S4 ki = STRAND-04 bitre: alapparaméter-sha `6cfa6411…`, S3-sha `0e5a4787…`, két torony digest `a8aa79c8…` | `test_s4_off_is_strand_04_bit_for_bit` |
| – | bizonyítékfájlok (`multilayer_decisions.jsonl.gz`, lépések) | `test_the_evidence_files` |

**Minden elfogadott tervnél** a `PlanChecks.assert_plan` ellenőrzi:

- 100 % lefedés, duplikáció nélkül;
- a referencia-térfogat a meglévő tűrésen belül;
- a visszajátszás COMPLIANT;
- minden lépés DEPOSITED.

### 5.4 Tesztfutások

| Futás | Mit futtat | Eredmény | Bizonyíték |
|---|---|---|---|
| Közvetlen unittest (fejlesztés közben) | `core.slicing.test_strand_multilayer` | 22 OK (208 s), az utolsó kódváltozás után | nincs: konzolfutás, a futtatós futások a bizonyíték |
| Célzott pipeline | `test_strand_05`, `test_strand_04`, `test_adaptive_strand_scheduling`, `test_perf_02` | **SUBSET_COMPLETED**, 4 wrapper, 123 egyedi teszt, 0 kihagyás, exit 0 | `tests/pipeline_select/run_manifest.json` |
| Célzott GUI | `test_main_window_multilayer` / `_dynamic` / `_adaptive_strand` / `_actions` | **SUBSET_COMPLETED**, 20 egyedi teszt, 0 kihagyás, exit 0 | `tests/gui_select/run_manifest.json` |
| Teljes regresszió (6 csomag) | pipeline, machine, learning, render, gui, harness | **COMPLETED**: 6 csomag, 1930 egyedi teszt (1011 felső szintű, 51 wrapper, 970 gyermek), 0 kihagyás, exit 0 | `regression/run_manifest.json`, `regression.console.log` |
| Jóváhagyás utáni ellenőrzés (8.4) | `--discover-only` 6 csomag; harness; `test_strand_05` | 6/6 csomag **DISCOVERED = regiszter**; harness **COMPLETED** 124 egyedi; `test_strand_05` **SUBSET_COMPLETED** 22 egyedi; 0 kihagyás, mind exit 0 | `approval/*/run_manifest.json` |

**A célzott futások részletei:**

- Időpont: 2026-12-18 23:38–23:48 UTC.
- Regiszter `ff5f34bf…`.
- A `tests/superseded/` alatti első futások elavultak: a végleges kód előtt készültek.

**A teljes regresszió:**

- 2026-12-19T02:09:23Z – 2026-12-19T02:46:35Z, regiszter `ff5f34bf…`, futtató `86885112…`.
- Csomagonként (a futtató összegzése):

  - `pipeline: COMPLETED · 173 top-level (51 wrappers, 122 plain) + 970 child = 1092 unique tests · 0 skips · MIXED_ACTIVE_AND_HISTORICAL`
  - `machine: COMPLETED · 345 top-level (0 wrappers, 345 plain) + 0 child = 345 unique tests · 0 skips · ACTIVE`
  - `learning: COMPLETED · 133 top-level (0 wrappers, 133 plain) + 0 child = 133 unique tests · 0 skips · ACTIVE_WITH_HISTORICAL_PARTS`
  - `render: COMPLETED · 6 top-level (0 wrappers, 6 plain) + 0 child = 6 unique tests · 0 skips · ACTIVE`
  - `gui: COMPLETED · 230 top-level (0 wrappers, 230 plain) + 0 child = 230 unique tests · 0 skips · ACTIVE`
  - `harness: COMPLETED · 124 top-level (0 wrappers, 124 plain) + 0 child = 124 unique tests · 0 skips · TEST_INFRASTRUCTURE`

- A várt szám: 1906 (STRAND-04) + 22 (#73 gyermek) + 2 (#74 GUI) = 1930; a mért 1930. Egyezik.
- A pipeline-ban a #72 wrapper új felső szintű teszt, de egyedi tesztként nem számít: a futtató a wrappert a gyermekeivel helyettesíti.

**Forrás-pillanatkép és hash-lista:**

- A regresszió a végleges forrás rsync-pillanatképén fut. A lista a `.py`, `.json` és `VERSION` fájlokat tartalmazza (594 fájl): `headless_results/strand_05/regression_snapshot_sources.sha256`.
- A mérési állapot listája (594 fájl): `headless_results/strand_05/source_hashes_bench.txt`.
- A két lista egyetlen fájlban tér el: `scripts/strand_05_bench.py`.
  - Mért állapot: `f40d0a24…`. Pillanatkép: `d6358c7f…`.
  - Oka a mérés közben javított `summarize` hiba: egyetlen W-vel futó futásnál `KeyError` lépett fel.
  - A mérési út nem változott; a két hideg futás összesítőjét újraszámoltam.

## 6. Mérések

### 6.1 Beállítás

**Gép:** Intel Mac (i5-6267U, 4 szál, 8 GB), macOS 12.7.6, Python 3.9.6 (`.venv`). **Raspberry Pi 4-en semmi nincs mérve.**

**Esetek (18):** a STRAND-04 15 esete (ugyanazok a hálók, ablakok, geometria, elhelyezés és kutatási kapcsolók), plusz 3 teljes valós STL az asztaltól.

| Csoport | Esetek |
|---|---|
| szintetikus (STRAND-03-ablakok) | two_towers, three_towers, tubes, branching, floating |
| SNAKES | snakes_115, snakes_122, snakes_300, snakes_480 (4 vagy 3 rétegű ablak); snakes (L1–3, GUI-export) |
| GUI-exportok | vase, spiral (L1–3) |
| molingov6 (a 2026-12-17-i GUI-beállítás) | moling_L0, moling_3_8, moling_5_13 |
| teljes STL (`FULL_MODEL_FROM_BED`) | full_spiral_cap (`spiral-cap.stl`, 22 réteg, 102 elem); full_earring_cap (`SpiralEarring_Cap.stl`, 24 réteg, 104 elem); full_earring_pin (`SpiralEarring_Pin.stl`, 9 réteg, 9 elem) |

- A teljes STL-ek beállítása: robusztus geometria, S0_PLANAR_XY 0,2 mm, eredeti elhelyezés.
- A modelleket külön próbával választottam: rétegszám, elemszám, szigetek, és minden szakasz OK.

**Futások:** egymás után, átfedés nélkül (2026-12-19 00:50–03:09, a GATE-0 után). Minden eset × ismétlés saját gyermekfolyamatban fut.

1. **`off_identity`:** S4 kikapcsolva, 1 ismétlés (T14).
2. **`s4_normal`:** S3 és S4 W=1 egy `asa.run`-ban, majd W=0 és W=2 ugyanazon az ablakon. NORMAL keret (5, 3, 4, 3, 4000), 3 ismétlés.
3. **`cold_w0` / `cold_w2`:** a W=0, illetve a W=2 a folyamat első S4-keresése (az S0–S3 után). 3 eset × 3 ismétlés.
4. **`s4_large`:** a `s4_normal` NO_PLAN_BUDGET és NO_PLAN_BACKTRACK esetei egy előre rögzített nagyobb kerettel (5, 3, 4, **12**, **16 000**: a visszalépés és a kibontás ×4). 1 ismétlés. A keret az S3-ra is vonatkozik.
5. **molingov6-diagnosztika** (7. fejezet).

**Mit mérnek a számok:**

- Két időadat van, külön oszlopban:
  - a becsült nyomtatási idő: a visszajátszás `total_s` értéke;
  - a számítási idő: keresés, illetve teljes futás.
- **Stabilitás:** mind a 18 esetben a 3 ismétlés digestje és döntései azonosak (`digest_stable`, `decisions_stable`).
- Az A és a D táblázat a 0. ismétlés értékeit mutatja.

**Jelölések a táblázatokban:**

- `↕` = rétegközi terv;
- `(= S3_DYNAMIC)` = ugyanaz a sorrend, mint egy korábbi stratégiáé (ez nem új találat);
- Δ legjobb = eltérés a legjobb COMPLIANT S0–S3 tervtől;
- „W=0 = S3”: a W=0 az S3 sorrendjét adta.

### 6.2 Táblázatok

#### A. Becsült nyomtatási idő (visszajátszott total_s, s; NORMAL, 3 ismétlés, rep 0 értékei – a digest stabil)

| Eset | elem | S0 | S3 | S4 W=1 | Δ S3 | Δ S0 | Δ legjobb | W=2 | Δ S3 | W=0 = S3 |
|---|---|---|---|---|---|---|---|---|---|---|
| two_towers | 36 | 5,906 | 5,294 | 5,154↕ | −2,6 % | −12,7 % | −2,6 % | 5,154↕ | −2,6 % | igen |
| three_towers | 54 | 9,687 | 9,056 | 7,825↕ | −13,6 % | −19,2 % | −13,6 % | 7,825↕ | −13,6 % | igen |
| tubes | 76 | 7,846 | 7,913 | 7,413↕ | −6,3 % | −5,5 % | −5,5 % | 7,413↕ | −6,3 % | igen |
| branching | 39 | 3,791 | 3,594 | 3,469↕ | −3,5 % | −8,5 % | −3,5 % | 3,469↕ | −3,5 % | igen |
| floating | 30 | REJECTED | REJECTED | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | NO_PLAN_BACKTRACK |
| snakes_115 | 141 | 45,760 | 46,221 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | NO_PLAN_BUDGET / SEARCH_LIMIT | – | igen |
| snakes_122 | 167 | 47,771 | 47,287 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | NO_PLAN_BUDGET / SEARCH_LIMIT | – | NO_PLAN_BUDGET |
| snakes_300 | 99 | 23,688 | 22,902 | 20,497↕ | −10,5 % | −13,5 % | −10,5 % | 19,032↕ | −16,9 % | igen |
| snakes_480 | 134 | 45,761 | 44,838 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | NO_PLAN_BUDGET / SEARCH_LIMIT | – | igen |
| snakes | 64 | 25,990 | 25,813 | 25,813 (= S3_DYNAMIC) | +0,0 % | −0,7 % | +0,0 % | 25,813 (= S3_DYNAMIC) | +0,0 % | igen |
| vase | 98 | REJECTED | REJECTED | PROVEN_INFEASIBLE / MISSING_PHYSICAL_SUPPORT | – | – | – | PROVEN_INFEASIBLE / MISSING_PHYSICAL_SUPPORT | – | PROVEN_INFEASIBLE |
| spiral | 2 | REJECTED | REJECTED | PROVEN_INFEASIBLE / MISSING_PHYSICAL_SUPPORT | – | – | – | PROVEN_INFEASIBLE / MISSING_PHYSICAL_SUPPORT | – | PROVEN_INFEASIBLE |
| moling_L0 | 14 | 0,902 | 0,929 | 0,929 (= S3_DYNAMIC) | +0,0 % | +2,9 % | +2,9 % | 0,929 (= S3_DYNAMIC) | +0,0 % | igen |
| moling_3_8 | 44 | REJECTED | REJECTED | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | NO_PLAN_BACKTRACK |
| moling_5_13 | 58 | REJECTED | REJECTED | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | NO_PLAN_BACKTRACK |
| full_spiral_cap | 102 | 9,335 | 9,113 | 9,086↕ | −0,3 % | −2,7 % | −0,3 % | 9,113 (= S3_DYNAMIC) | +0,0 % | igen |
| full_earring_cap | 104 | REJECTED | REJECTED | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | NO_PLAN_BACKTRACK |
| full_earring_pin | 9 | REJECTED | REJECTED | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | NO_PLAN_BACKTRACK |

#### B. Számítási idő és memória (s; medián [min–max], 3 ismétlés)

| Eset | teljes futás | S3 keresés | S4 W=1 keresés | W=2 keresés | W=0 keresés | W=0 elsőként | W=2 elsőként | W=1 kibontás | W=1 levágás | csúcs-RSS MB |
|---|---|---|---|---|---|---|---|---|---|---|
| two_towers | 15,1 [14,3–15,5] | 4,01 [4,01–4,08] | 6,56 [6,50–7,42] | 2,13 [2,11–2,46] | 0,45 [0,44–0,46] | 0,48 | 6,74 | 827 | 128 | 154 |
| three_towers | 37,0 [37,0–37,7] | 10,07 [9,90–10,09] | 13,89 [13,65–14,21] | 4,97 [4,97–5,72] | 1,03 [1,00–1,07] | – | – | 1672 | 249 | 199 |
| tubes | 49,8 [48,6–52,9] | 10,11 [10,04–11,56] | 34,03 [32,74–35,18] | 13,32 [13,22–14,38] | 1,44 [1,44–1,94] | – | – | 3319 | 533 | 265 |
| branching | 15,3 [15,0–16,2] | 4,45 [4,40–4,91] | 7,10 [6,98–7,51] | 1,39 [1,34–1,59] | 0,43 [0,41–0,45] | – | – | 817 | 209 | 133 |
| floating | 5,0 [5,0–5,1] | 0,26 [0,26–0,27] | 2,33 [2,32–2,51] | 1,19 [1,19–1,20] | 0,26 [0,25–0,26] | – | – | 1112 | 44 | 132 |
| snakes_115 | 77,9 [76,9–80,3] | 20,64 [20,38–21,45] | 46,23 [45,04–46,91] | 15,67 [14,94–15,70] | 3,92 [3,91–4,16] | 3,84 | 35,96 | 4000 | 1288 | 306 |
| snakes_122 | 93,6 [92,4–95,1] | 29,96 [29,69–30,24] | 48,19 [47,44–49,53] | 19,60 [19,36–19,79] | 4,27 [4,22–4,31] | – | – | 4000 | 924 | 324 |
| snakes_300 | 75,3 [75,1–77,0] | 17,77 [17,66–18,38] | 31,82 [31,70–32,12] | 26,50 [25,68–26,91] | 2,12 [2,05–2,15] | – | – | 3617 | 434 | 273 |
| snakes_480 | 68,0 [67,6–68,3] | 17,06 [16,83–17,78] | 38,06 [38,06–38,17] | 25,46 [25,32–27,96] | 3,34 [3,33–3,36] | – | – | 4000 | 571 | 279 |
| snakes | 24,1 [23,6–25,5] | 3,46 [3,23–3,89] | 14,79 [14,44–14,96] | 4,10 [4,07–4,25] | 1,31 [1,30–1,34] | – | – | 2026 | 406 | 211 |
| vase | 6,3 [6,2–6,5] | 0,03 [0,03–0,03] | 0,04 [0,04–0,05] | 0,04 [0,04–0,05] | 0,04 [0,03–0,04] | – | – | 4 | 0 | 563 |
| spiral | 73,5 [72,8–75,1] | 0,00 [0,00–0,00] | 0,00 [0,00–0,00] | 0,00 [0,00–0,00] | 0,00 [0,00–0,00] | – | – | 4 | 0 | 459 |
| moling_L0 | 2,5 [2,4–2,8] | 0,41 [0,34–0,42] | 0,21 [0,21–0,25] | 0,20 [0,20–0,20] | 0,24 [0,20–0,25] | – | – | 298 | 0 | 286 |
| moling_3_8 | 42,1 [41,7–43,8] | 3,07 [3,04–3,13] | 5,26 [5,26–5,45] | 1,74 [1,66–2,31] | 0,43 [0,42–0,46] | – | – | 795 | 153 | 286 |
| moling_5_13 | 178,3 [177,5–178,6] | 2,01 [2,00–2,01] | 18,59 [17,97–19,09] | 14,46 [14,37–15,22] | 0,30 [0,30–0,31] | – | – | 792 | 271 | 287 |
| full_spiral_cap | 82,4 [80,9–83,0] | 6,80 [6,48–6,80] | 25,47 [25,03–26,06] | 10,26 [10,02–10,68] | 1,42 [1,29–1,87] | 1,30 | 21,24 | 2719 | 884 | 294 |
| full_earring_cap | 137,1 [137,1–137,7] | 6,00 [5,94–6,27] | 53,43 [52,45–53,85] | 27,04 [26,28–27,45] | 1,11 [1,10–1,35] | – | – | 2492 | 986 | 305 |
| full_earring_pin | 6,3 [6,2–6,3] | 0,04 [0,04–0,06] | 0,08 [0,07–0,11] | 0,09 [0,09–0,13] | 0,04 [0,04–0,08] | – | – | 104 | 0 | 130 |

#### C. Nagyobb, előre rögzített keret (5,3,4,12,16000), 1 ismétlés

| Eset | S3 (ugyanazzal a kerettel) | W | státusz / kategória | total_s | Δ S3 | Δ S0 | Δ legjobb | keresés s | kibontás | levágás | első akadály |
|---|---|---|---|---|---|---|---|---|---|---|---|
| floating | S3_DYNAMIC+FALLBACK REJECTED 2,443 | 0 | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | – | 4,8 | 9733 | 0 | L10:B SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 1 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 17,0 | 16000 | 44 | L10:B SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 2 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 16,0 | 16000 | 44 | L10:B SUPPORT SUPPORT_FLOATING_LOOP |
| snakes_115 | S3_DYNAMIC COMPLIANT 46,221 | 0 | FOUND, COMPLIANT (= S3_DYNAMIC) | 46,221 | +0,0 % | +1,0 % | +1,0 % | 4,1 | 3779 | 0 | – |
|  |  | 1 | FOUND, COMPLIANT (↕ új) | 45,764 | −1,0 % | +0,0 % | +0,0 % | 70,8 | 7032 | 1677 | – |
|  |  | 2 | FOUND, COMPLIANT (↕ új) | 45,868 | −0,8 % | +0,2 % | +0,2 % | 27,4 | 7361 | 1314 | – |
| snakes_122 | S3_DYNAMIC COMPLIANT 47,037 | 0 | FOUND, COMPLIANT (= S3_DYNAMIC) | 47,037 | +0,0 % | −1,5 % | +0,0 % | 5,1 | 4260 | 0 | – |
|  |  | 1 | FOUND, COMPLIANT (↕ új) | 47,134 | +0,2 % | −1,3 % | +0,2 % | 176,0 | 9192 | 1754 | – |
|  |  | 2 | FOUND, COMPLIANT (↕ új) | 47,321 | +0,6 % | −0,9 % | +0,6 % | 59,9 | 8458 | 1117 | – |
| snakes_480 | S3_DYNAMIC COMPLIANT 44,838 | 0 | FOUND, COMPLIANT (= S3_DYNAMIC) | 44,838 | +0,0 % | −2,0 % | +0,0 % | 3,6 | 3455 | 0 | – |
|  |  | 1 | FOUND, COMPLIANT (↕ új) | 41,725 | −6,9 % | −8,8 % | −6,9 % | 92,5 | 6387 | 932 | – |
|  |  | 2 | FOUND, COMPLIANT (↕ új) | 41,167 | −8,2 % | −10,0 % | −8,2 % | 52,9 | 6929 | 859 | – |
| moling_3_8 | S3_DYNAMIC+FALLBACK REJECTED 4,141 | 0 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 13,0 | 16000 | 0 | L8:D SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 1 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 18,7 | 16000 | 232 | L8:D SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 2 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 15,2 | 16000 | 211 | L8:D SUPPORT SUPPORT_FLOATING_LOOP |
| moling_5_13 | S3_DYNAMIC+FALLBACK REJECTED 7,925 | 0 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 13,2 | 16000 | 0 | L8:D SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 1 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 596,4 | 16000 | 7946 | L8:D SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 2 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 552,1 | 16000 | 8956 | L8:D SUPPORT SUPPORT_FLOATING_LOOP |
| full_earring_cap | S3_DYNAMIC+FALLBACK REJECTED 10,313 | 0 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 18,1 | 16000 | 0 | L7:A SUPPORT SUPPORT_BRIDGE_TOO_LONG |
|  |  | 1 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 175,6 | 16000 | 5570 | L7:A SUPPORT SUPPORT_BRIDGE_TOO_LONG |
|  |  | 2 | NO_PLAN_BUDGET / SEARCH_LIMIT | – | – | – | – | 132,5 | 16000 | 4577 | L7:A SUPPORT SUPPORT_BRIDGE_TOO_LONG |
| full_earring_pin | S3_DYNAMIC+FALLBACK REJECTED 0,652 | 0 | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | – | 0,2 | 188 | 0 | L5:A SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 1 | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | – | 0,2 | 376 | 0 | L5:A SUPPORT SUPPORT_FLOATING_LOOP |
|  |  | 2 | NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT | – | – | – | – | 0,3 | 564 | 0 | L5:A SUPPORT SUPPORT_FLOATING_LOOP |

#### D. Egyéb mutatók (az új, COMPLIANT S4-tervek, rep 0)

| Eset | keret | W | E=0 út mm (S3 → S4) | szigetváltás (S3 → S4) | megszakítás (S3 → S4) | asztalmozgás s (S3 → S4) | előre lépések | visszatérések | max nyitott réteg | söprés-bizonyítás | min. söprési hézag mm |
|---|---|---|---|---|---|---|---|---|---|---|---|
| two_towers | NORMAL | 1 | 92,4 → 73,4 | 2 → 0 | 19 → 19 | 0,323 → 0,339 | 6 | 1 | 2 | 12 | 11,139 |
| three_towers | NORMAL | 1 | 240,7 → 113,6 | 6 → 0 | 29 → 29 | 0,743 → 0,565 | 12 | 2 | 2 | 24 | 9,850 |
| tubes | NORMAL | 1 | 180,1 → 130,5 | 4 → 1 | 43 → 43 | 0,533 → 0,444 | 12 | 1 | 2 | 25 | 10,357 |
| branching | NORMAL | 1 | 46,4 → 41,4 | 3 → 0 | 18 → 18 | 0,541 → 0,452 | 4 | 1 | 2 | 8 | 3,200 |
| snakes_300 | NORMAL | 1 | 736,5 → 482,9 | 10 → 3 | 62 → 62 | 1,276 → 0,993 | 15 | 2 | 2 | 32 | 24,401 |
| snakes_300 | NORMAL | 2 | 736,5 → 315,1 | 10 → 0 | 62 → 62 | 1,276 → 0,920 | 31 | 2 | 3 | 66 | 24,401 |
| full_spiral_cap | NORMAL | 1 | 78,5 → 70,3 | 10 → 2 | 70 → 70 | 3,423 → 3,487 | 4 | 4 | 2 | 12 | 0,416 |
| snakes_115 | nagy | 1 | 601,0 → 540,1 | 8 → 2 | 112 → 113 | 1,179 → 1,227 | 27 | 3 | 2 | 22 | 1,078 |
| snakes_115 | nagy | 2 | 601,0 → 552,3 | 8 → 2 | 112 → 113 | 1,179 → 1,227 | 27 | 3 | 2 | 22 | 1,078 |
| snakes_122 | nagy | 1 | 590,7 → 577,9 | 12 → 3 | 122 → 123 | 1,599 → 1,784 | 68 | 5 | 2 | 21 | 0,434 |
| snakes_122 | nagy | 2 | 590,7 → 595,6 | 12 → 1 | 122 → 123 | 1,599 → 1,816 | 67 | 5 | 3 | 57 | 0,250 |
| snakes_480 | nagy | 1 | 1035,9 → 680,7 | 9 → 1 | 97 → 97 | 1,171 → 1,009 | 46 | 3 | 2 | 51 | 36,172 |
| snakes_480 | nagy | 2 | 1035,9 → 612,4 | 9 → 1 | 97 → 97 | 1,171 → 1,025 | 46 | 2 | 3 | 96 | 36,065 |

### 6.3 Megfigyelések

**1. Új, rétegközi COMPLIANT tervek: 9 eset.**

- NORMAL kerettel 6 eset: two_towers, three_towers, tubes, branching, snakes_300, full_spiral_cap.
- A nagyobb kerettel további 3 eset: snakes_115, snakes_122, snakes_480.
- **7 eset gyorsabb a legjobb korábbi tervnél:**

  | Eset | Eltérés a legjobb korábbitól | Megjegyzés |
  |---|---|---|
  | three_towers | −13,6 % | |
  | snakes_300 | −10,5 % (W=1), −16,9 % (W=2) | |
  | snakes_480 | −6,9 % (W=1), −8,2 % (W=2) | nagy keret |
  | tubes | −5,5 % | az S0-hoz képest; az S3 itt lassabb volt az S0-nál |
  | branching | −3,5 % | |
  | two_towers | −2,6 % | |
  | full_spiral_cap | −0,29 % | |

- **Két eset nem gyorsabb:** snakes_115 (+0,01 %) és snakes_122 (+0,2 %). Ennek oka a rangsor (8.1/1).
- **Az S0-hoz képest:** a 7 gyorsabb eset −2,7 % (spiral-cap) és −19,7 % (snakes_300, W=2) között van. A két nem gyorsabb eset +0,01 % (snakes_115), illetve −1,3 % (snakes_122).

**2. Nincs új találat.**

- A snakes (L1–3) és a moling_L0 esetében az S4 = S3.
- A full_spiral_cap W=2 terve is az S3 sorrendje.

**3. A W=2 a W=1-hez képest:**

- A 2–3 rétegű szintetikus ablakokban ugyanazt a tervet adja.
- A snakes_300-ban jobb: 19,03 s, szemben 20,50 s-mal.
- A snakes_480-ban (nagy keret) jobb: 41,17 s, szemben 41,72 s-mal.
- A snakes_115/122-ben (nagy keret) rosszabb.
- A W=2 keresés rendszerint gyorsabb a W=1-nél, mert a W=1 után fut, és a gyorsítótárak melegek. Elsőként futva lassabb (B táblázat, „W=2 elsőként”).

**4. A tervek szerkezete (D táblázat):**

- Legfeljebb 1 réteg előre (W=2-nél 2), legfeljebb 2–3 nyitott réteg.
- Minden előreépítés utáni lerakást vagy átmenetet söprés bizonyít: tervenként 8–96 söprés-bizonyítás.
- Az E=0 út minden új tervben rövidebb, egyetlen kivétellel: snakes_122 W=2, +0,8 %.
- A szigetváltások száma csökken, például 6 → 0 és 10 → 0.
- Az extrudálás-megszakítások száma azonos, vagy 1-gyel nő (snakes_115/122).
- Az asztalmozgás ideje néhol nő: snakes_122 +0,19 s, spiral-cap +0,06 s.

**5. Nem talált terv:**

- **Fizikai támaszhiány.** Az első akadály minden W-nél ugyanaz, és ahol a nagyobb kerettel is futott, ott sem változott:

  | Eset | Első akadály |
  |---|---|
  | floating | L10:B FLOATING_LOOP |
  | vase | L1:A FLOATING_LOOP, PROVEN_INFEASIBLE |
  | spiral | L2:A FLOATING_LOOP, PROVEN_INFEASIBLE |
  | moling_3_8, moling_5_13 | L8:D FLOATING_LOOP |
  | full_earring_cap | L7:A BRIDGE_TOO_LONG |
  | full_earring_pin | L5:A FLOATING_LOOP |

- A nagyobb kerettel a floating W=1/W=2, a moling és az earring-cap kategóriája SEARCH_LIMIT lett (8.1/5).

**6. Számítási költség (B táblázat):**

- Az S4 W=1 keresése NORMAL kerettel 0–53 s; az S3 keresése 0–30 s. A nem triviális esetekben az arány 1,4–9,2×.
- Teljes futás esetenként: 2,5–178 s, mediánok.
- Csúcs-RSS: 130–563 MB. A vase (563 MB) és a spiral (459 MB) esetében az előkészítés, nem a keresés dominál.
- A nagy kerettel a W=1 keresése legfeljebb 596 s (moling 5–13).

## 7. molingov6 és SNAKES

### 7.1 molingov6 – L8:D (§7.1)

**Beállítás:** ugyanaz, mint a STRAND-04-ben:

- automatikus talp B01, 180°;
- S2 'model', 0°, 0,2 mm;
- robusztus geometria.

**Kiinduló helyzet a GATE-0 szerint:**

- a modell 154 rétege mind OK;
- 901 szálból **egyetlen** (L8:D) támasza REJECTED, ettől 285 szál függ.

**Szkript és bizonyíték:**

- Szkript: `scripts/strand_05_moling.py`.
- Bizonyíték: `headless_results/strand_05/moling/moling_l8d.json` / `.log`.
  - A végleges kóddal futott, a mérési lánc végén (2026-12-19 03:09).
- Az első futás a `moling/superseded/` alatt van. Két hiba miatt nem érvényes:
  - a (b) esetben a támasztott L8:D.r1 hurkot is ledobta;
  - a második levágási szabály még nem létezett.

**Mi az L8:D?**

- Egy 1,84 mm-es zárt kerülethurok a 8. réteg D szigetén.
- A szigetnek van egy másik hurka is, az L8:D.r1: 3,96 mm, BRIDGED, ACCEPTED, 3 alátámasztó elem.
- Alja 1,6 mm-en, teteje 1,8 mm-en van az asztal fölött.

| Kérdés | Válasz | Alap |
|---|---|---|
| 1. Támaszthatja-e más réteg eleme? | **Nem.** | Lásd **Q1** a táblázat alatt. |
| 2. Függőségei és átmenetei teljesíthetők? | **Igen, a támasz kivételével.** | Lásd **Q2**. |
| 3. A magasabb anyag a támaszterében van 3D-ben? | **Nem.** | Lásd **Q3**. |
| 4. Elérhetők a 9–13. rétegek? | **Csak egy olyan feltevéssel, amelyet a fizika elutasít.** | Két megjelölt `DIAGNOSTIC_ASSUMED_PREFIX` futás a 9–13 ablakon. Ezek nem teljes STL-bizonyítások. Részletek lent. |

**Q1 – más réteg eleme nem támaszt:**

- A végállapotbeli támasz (minden anyag jelen) REJECTED / FLOATING_LOOP, a támasztott arány 0. Ennél több anyag egyetlen sorrendben sem lehet jelen.
- 2 mm-en belül 24 alsó elem van (4–7. réteg, A sziget). Egyik sem érintkezik:
  - a legközelebbi az L4/L6:A kitöltés, 1,05 mm-re (XY);
  - az L7:A kitöltés azonos tetőmagasságú (dz = 0), 1,12 mm-re.
- 0,4 mm-es gyöngyszélességnél ez nem átfedés.

**Q2 – függőségek és átmenetek:**

- Statikus függősége nincs.
- Minden ≤ L8 anyaggal (L8:D nélkül) a `check_step` eredménye:
  - lerakás ACCEPTED (az asztal áll);
  - munkadarab SEPARATED;
  - átmenet L8:E-ből: ISLAND_SWITCH DIRECT ACCEPTED (0,125 s).
- Csak a SUPPORT bukik (FLOATING_LOOP).

**Q3 – a felső anyag nincs a támasztérben:**

- Mind a 28 felső elem (9–13. réteg, D/E/F/C/B/A sziget) alja ≥ 1,8 mm, vagyis legalább az L8:D tetejének magasságában van.
- Az L9:D és az L10:D szinte pontosan fölötte van (0,014 / 0,004 mm XY-eltérés), de **fölötte**.
- A felső anyag alulról nem támaszt (támaszmodell, gravitáció).
- Az S4 előre is építheti, de ez nem segít. A molingov6 5–13 S4 futásában az L8:D előtt már L9-anyag volt (`built_ahead_layers: [9]`), az akadály mégis ugyanaz maradt.
- Az azonos szintű 5 elem oldalszomszéd (köztük az L8:D.r1, 0,008 mm-re). Az oldalirányú érintkezés nem támasz.

**(a) változat: a 8. réteg egészében deklarálva, az L8:D-vel együtt**

- S0–S3: COMPLIANT.
- **S4 W=1: FOUND, rétegközi, visszajátszva COMPLIANT.**
  - Sorrend: `L9×4 L10×2 ↓L9×2 L10×3 L11×2 ↓L10×1 L11×3 L12×2 ↓L11×1 L12×2 L13×3 ↓L12×2 L13×3`.
  - 9 előrelépés, 4 visszatérés, legfeljebb 2 nyitott réteg, 18 söprés-bizonyítás.
- Időadatok:

  | Stratégia | total_s | E=0 út |
  |---|---|---|
  | S4 | 5,5866 s | 39,5 mm |
  | S3 | 5,5870 s | 45,0 mm |
  | S0 | 5,740 s | 59,3 mm |

  - Az S4 a teljes időben gyakorlatilag azonos az S3-mal (−0,5 ms), és −2,7 % az S0-hoz képest.
  - Az S4 E=0 útja 12 %-kal rövidebb az S3-énál.
- A keresés 1539 kibontás, 41,9 s.
- **A legkisebb söprési hézag 0,006 mm.** Formálisan bizonyított szétválasztás, de fizikai hézagkövetelmény nélkül (8.1/3).

**(b) változat: a 8. réteg az L8:D nélkül (ezt engedi a fizika)**

- Az L9:D elveszti a támaszát: a végállapotban, minden más anyag jelenlétében is REJECTED / FLOATING_LOOP.
- Minden S0–S4 stratégia REJECTED.
- Az S4 eredménye: NO_PLAN_BACKTRACK, 435 kibontás, kategória CROSS_LAYER_DEPENDENCY.
  - Első akadály: az L9:D (SUPPORT_FLOATING_LOOP).
  - Az L10:D-ből hiányzik az L9:D szülő.
  - Az L10:E/F lépéseket a fúvóka ütközési tanúja zárja ki az L9:D-nél (`DOOMED_BY_COLLISION_WITNESS`).
- **A 9–13. réteg nem érhető el.**
- Az S3 itt ORDER_DEPENDENT-et ad. Ennek oka, hogy az ablak statikus ítéletei a teljes 8. réteggel készültek (1.3/3). A döntő a végállapot-ítélet: az L9:D támasza az L8:D nélkül REJECTED.

**A mérés (3–8 és 5–13 ablak, minden W, 6. fejezet):**

| Keret | Eredmény | Első akadály |
|---|---|---|
| NORMAL | NO_PLAN_BACKTRACK, kategória **MISSING_PHYSICAL_SUPPORT** | L8:D SUPPORT_FLOATING_LOOP |
| Nagyobb (5,3,4,12,16000) | minden W-n NO_PLAN_BUDGET / SEARCH_LIMIT, mind a 16 000 kibontás elfogyott; az 5–13 ablak W=1 keresése 596 s | továbbra is az L8:D SUPPORT_FLOATING_LOOP |

- A nagyobb keret sem talál tervet. Csak annyi változik, hogy a keresést már nem a visszalépési korlát állítja le előbb.
- A SEARCH_LIMIT nem bizonyíték. A fizikai bizonyíték a Q1 végállapot-ellenőrzése.

**Következtetés:**

- A molingov6 akadálya **fizikai támaszhiány a 8. rétegen**, nem a sorrend. Ez megerősíti a STRAND-04 eredményét.
- Az L8:D-t egyetlen tervben sem ugrottam át, és virtuális támaszt sem adtam hozzá.
- Lehetséges megoldások:
  - tájolás vagy talp (a B01 helyett);
  - segédtámasz;
  - térbeli lerakás (STRAND-06).

### 7.2 SNAKES

**Teljes modell (GATE-0):**

- 534 réteg, mind OK.
- Az első sikertelen lépés az **L100**: kerület, FLOATING_LOOP.
- 69 szál elutasított, ezektől 10 378 függ; az építhető arány 17 %.
- A teljes SNAKES tehát a mostani támaszmodellben nem lehet COMPLIANT. Ez fizikai támaszhiány, a sorrend nem javítja.

**Ablakok (6. fejezet, A–D táblázat):**

- **snakes_300** (99 elem, 3 réteg): NORMAL kerettel új, rétegközi COMPLIANT terv.
  - W=1: −10,5 % az S3-hoz képest;
  - W=2: −16,9 % az S3-hoz, −19,7 % az S0-hoz képest.
  - A W=2 terv egyedül alkotja a Pareto-frontot.
- **snakes_115 / 122 / 480:** NORMAL kerettel elfogy a keret (4000 kibontás); fallbackként a meglévő S0- vagy S3-terv marad.
- **snakes_115 / 122 / 480 a nagyobb kerettel:** mindhárom esetben új, rétegközi COMPLIANT S4-terv született, W=1-en és W=2-n is.

  | Eset | W=1 vs S3 | W=1 vs S0 | W=2 vs S3 | W=2 vs S0 | Gyorsabb a legjobb korábbinál? |
  |---|---|---|---|---|---|
  | snakes_480 | −6,9 % | −8,8 % | −8,2 % | −10,0 % | igen |
  | snakes_115 | −1,0 % | +0,01 % | – | – | nem: a legjobb korábbi az S0 |
  | snakes_122 | +0,2 % | −1,3 % | +0,6 % | – | nem |

  - A snakes_122 esetén a nagyobb keret az S3-at is javította: 47,287 → 47,037 s, saját találat, már nem fallback.
- **snakes (L1–3):** az S4 sorrendje azonos az S3-éval, ez nem új találat.

**A nagyobb ablakok tanulsága:**

- Több réteg és elem mellett nő a rétegközi jelöltkör.
- Az ellenőrzés jelöltenként teljes (támasz, söprés, átmenet), ezért a keret hamarabb fogy:
  - a snakes_122 W=1 keresése a nagy kerettel 176 s;
  - ugyanott a W=0 keresése 5 s, az S3-é 40 s.
- Hol a W=1, hol a W=2 jobb:
  - snakes_300: W=2 jobb;
  - snakes_122: W=1 jobb.

## 8. Nyitott problémák, döntési pontok, regiszter

### 8.1 Nyitott problémák (ismert korlátok)

1. **A rangsor nem a visszajátszott `total_s`.**
   - A keresés az S3-tól örökölt kulccsal rangsorol. Elöl az E=0 idő és a gyorsítási többlet áll, utána az XY-út, a váltások és a megszakítások.
   - Az asztalmozgás és a csuklóvárakozás csak a visszajátszásban jelenik meg.
   - Ezért lehet egy új S4-terv rétegközi és COMPLIANT, mégsem gyorsabb a legjobb korábbinál:
     - snakes_115, nagy keret: +0,01 % az S0-hoz képest;
     - snakes_122, nagy keret: +0,2 % az S3-hoz képest, miközben az asztalmozgás 1,60 s-ról 1,78 s-ra nőtt.
   - Döntés: kerüljön-e a rangsorba asztal- és csuklóidő-becslés. Ez a keresés költségét növeli.
2. **A fejsöprés hatóköre.**
   - Csak a fúvókát (a csúcsnál vágva), a fűtőblokkot, a fejburkolatot és a gerendát nézi, és csak forgatás nélküli asztalnál.
   - Nem értékeli az anyag és a keret, a kocsik, a teleszkópok, az asztal viszonyát. Ezek a STRAND-04-ben sem voltak anyaggal szemben értékelve.
   - Dőlt asztalú (S2X/TILT) előreépítésre nincs bizonyítás, ott NOT_PROVEN marad.
3. **A söprés-bizonyítás nem követel fizikai hézagot.**
   - A szétválasztás csak a numerikus 1e-7 mm-es (`MARGIN_MM`) határral számol, az AABB-burkok között.
   - A burkok konzervatívak: a valódi hézag legalább akkora, mint a mért.
   - A legkisebb mért hézagok:
     - molingov6 (a): **0,006 mm**;
     - snakes_122 W=2: 0,250 mm;
     - spiral-cap: 0,416 mm;
     - a szintetikus esetekben 3–36 mm.
   - Ez a gépprofil konvenciója (a v1.2 hézagai 0). Valós gépen a pozicionálási és hőtágulási tűrés ennél nagyobb lehet.
   - Döntés: legyen-e minimális söprési hézag (pl. a 0,05 mm-es csúcsrés vagy egy profilérték). Egy pozitív hézag ritkítaná a bizonyított előreépítéseket.
4. **AABB-söprés konzervatív.**
   - Átfedés tanú nélkül NOT_PROVEN, és ilyenkor a `DOOMED_BY_UNPROVEN_SWEEP` le is vág.
   - Pontosabb söpréssel (pl. szeparáló sík vagy GJK) több előreépítés lenne igazolható. Ez a levágást is szűkítené, mert a szabály csak igazolatlan átfedésre vág.
5. **A keresési kimenet kategóriája attól függ, melyik korlát fogy el előbb.**
   - NORMAL kerettel a floating, a moling 3–8 / 5–13 és a fülbevaló-sapka NO_PLAN_BACKTRACK / MISSING_PHYSICAL_SUPPORT volt.
   - A nagyobb kerettel (12 visszalépés) ugyanezek NO_PLAN_BUDGET / SEARCH_LIMIT lettek, ugyanazzal az első akadállyal.
   - Ez a §7 szabálya szerint helyes: a kifogyott keret nem bizonyíték. A fizikai ok a végállapot-ellenőrzés (GATE-0, 7.1/Q1).
   - Lehetséges előszűrés: ha egy elem támasza a végállapotban is REJECTED, a terv eleve lehetetlen. Ez a támasz monotonitásának bizonyítását igényli, amelyet itt nem tekintek bizonyítottnak (feladatleírás §6).
6. **Számítási költség.**
   - Az S4 W=1 keresése a folyamat első S4-keresése. A NORMAL kerettel, a nem triviális esetekben az S3-keresés 1,4–9,2-szerese:
     - two_towers: 6,6 s, szemben 4,0 s-mal;
     - earring-cap: 53 s, szemben 6,0 s-mal;
     - moling 5–13: 18,6 s, szemben 2,0 s-mal.
   - A nagy kerettel az arány legfeljebb 41,6× (moling 5–13: 596 s, szemben 14,3 s-mal).
   - Az első S4-keresés építi fel az S4-tervező söprési gyorsítótárait. Ugyanaz a W=2 keresés:
     - elsőként: 6,7 / 36,0 / 21,2 s;
     - a W=1 után: 2,1 / 15,7 / 10,3 s
     (sorrendben two_towers / snakes_115 / spiral-cap).
   - GUI-ban a keresés háttérszálon fut és megszakítható (T11). Raspberry Pi 4-en nincs mérve.
7. **A W felső korlátja (8) és a NORMAL keret FELTÉTELEZETT mérési értékek.**
   - A 2–3 rétegű szintetikus ablakokban a W=2 ugyanazt adja, mint a W=1.
   - A snakes-ablakokban és a spiral-cap-en eltérnek (6. fejezet).
8. **A beam-keresés heurisztikus.** Az S4 nem garantálja, hogy legalább olyan jó, mint az S3.
   - Kezeli:
     - a fallback: egy meglévő COMPLIANT S0–S3 terv, amely nem számít S4-találatnak;
     - az S3 frontier-jelöltjei mindig vizsgálva (3.4);
     - a pontos levágások.
   - Általános dominancia nincs bizonyítva.
9. **`PROVEN_INFEASIBLE` csak a pontos szabályokkal és teljes jelöltkörrel.** A támasz monotonitását itt sem tekintem bizonyítottnak (feladatleírás §6).
10. **A valós modellek elsődleges akadálya a fizikai támasz, nem a sorrend.**
    - A GATE-0 tíz modelljéből egyik sem teljesen COMPLIANT, és a két fülbevaló-alkatrész sem.
    - Ehhez segédtámasz, más tájolás vagy térbeli lerakás kell (STRAND-06); a sorrend nem elég.
11. **GATE-0 eltérések** (1.3): az S0–S3 kihagyja a szürke rétegeket, és a sorozat és a szakasz állapota eltér. Ezek ADAPT-témák, nem javítottam.

### 8.2 Döntést igénylő pontok

1. Maradjon-e az S4 **kísérleti és alapból kikapcsolt**. Javaslat: igen; a W alapértéke 1.
2. Bekerüljön-e az asztal- és csuklóidő a keresési rangsorba (8.1/1).
3. Legyen-e **minimális fizikai söprési hézag** (8.1/3), és mekkora.
4. Kell-e pontosabb fejsöprés (8.1/4) a következő lépés előtt.
5. A NORMAL keret maradjon-e az alapértelmezés.
   - A nagyobb keret 3 snakes-ablakban új tervet talált, 1,5–3,7× W=1 keresési idővel.
   - A támaszhiányos eseteken csak a futásidőt növelte: a moling 5–13 W=1 keresése 18,6 s-ról 596 s-ra nőtt.
6. ~~A tesztregiszter #72–74 jóváhagyása (8.3).~~ Jóváhagyva 2026-12-19 (8.4).
7. ~~Commit és tag (pl. `strand-05`), külön döntéssel.~~ Megtörtént 2026-12-19: commit `STRAND-05` + tag `strand-05`, push nélkül (8.4).

### 8.3 Tesztregiszter (a lezáráskor APPROVED)

- A regiszter sha-ja a fejlesztés és a regresszió alatt `ff5f34bf…` (a `1a793c62…` után); a jóváhagyás után `13fc8122…` (8.4).
- A #69–71 és minden korábbi bejegyzés változatlan. Csak hozzáadás történt: a pipeline 172 → 173 felső szintű teszt, a gui 228 → 230.

| # | Hatókör | Tartalom | Állapot |
|---|---|---|---|
| 72 | suite:pipeline | `test_strand_05.ActiveStrand05Tests.test_active_strand_05` (child-protocol wrapper) | **APPROVED** (volt: PENDING) |
| 73 | child:tests/test_strand_05.py | a wrapper 22 gyermek-azonosítója (Rule 8, ExactEnumeration 3, Model 11) | **APPROVED** (volt: PENDING) |
| 74 | suite:gui | `test_main_window_multilayer` 2 tesztje | **APPROVED** (volt: PENDING) |

- A STRAND-04 2026-12-18-i jóváhagyása (#69–71) ezekre nem vonatkozik.
- A módosítás előtti regiszterről mentés készült: `scratchpad/registry_1a793c62_before_strand05.json`. Ez munkamenet-ideiglenes fájl.

### 8.4 Lezárás: regiszter-jóváhagyás és commit (2026-12-19)

A tulajdonos 2026-12-19-én jóváhagyta a #72–74 bejegyzéseket, a commitot és a `strand-05` taget („igen mindent jóváhagyok és commitold”).

- **Regiszter:** csak a három `reviewed` mező változott, előtaggal: `APPROVED: owner approval 2026-12-19 (STRAND-05 closeout, entries 72-74, original registry ff5f34bf); was: …`. Azonosítók, baseline és forráskód változatlan.
  - Regiszter sha: `ff5f34bf…` → **`13fc8122…`**.
  - A futtató a `reviewed` mezőből csak azt ellenőrzi, hogy nem üres; a tesztek futását a változás nem érinti.
- **Forrás:** a jóváhagyás előtt a munkafa egyezett a regressziós pillanatképpel (`shasum -c regression_snapshot_sources.sha256`: 594/594 OK). Azóta ebből csak a regiszter tér el.
- **Ellenőrzés a jóváhagyott regiszterrel** (`approval/`, 2026-12-19 16:24–16:33 UTC, futtató `86885112…`):
  - `--discover-only`, 6 csomag: mind DISCOVERED = regiszter (felső szintű tesztek: pipeline 173, machine 345, learning 133, render 6, gui 230, harness 124). Ez nem tesztfuttatás.
  - harness csomag: COMPLETED, 124 egyedi, 0 kihagyás, exit 0.
  - `--select tests/test_strand_05.py`: SUBSET_COMPLETED, 22 egyedi, 0 kihagyás, exit 0.
  - A 2 GUI-teszt (#74) nem futott újra: a regiszter-változás a futásukat nem érinti, és a teljes regresszióban (5.4) sikeresek voltak.
  - Az időtartamok nem mérések: a gépen közben a GUI is futott.
- **Commit:** `STRAND-05`, a jóváhagyással együtt egy commitban (mint a STRAND-03 és a PERF-02), helyi annotált tag `strand-05`. **Nincs push.**
  - Nincs benne: a staged `geometry_knowledge.sqlite`, a felhasználói törlések, a GUI-exportok, a `headless_results/gui/config-v1.2/20261218-19…` futások, a `perf_02/.chain.sh` és a `TASK-STRAND-05.md`.
- **Nyitva marad:** a 8.2 döntési pontjai 1–5. Az S4 kísérleti és alapból kikapcsolt marad.
- A gyártási státusz nem változik: **NOT_QUALIFIED**, `PREVIEW_ONLY`, `EXPORT_REFUSED`.
- **A STRAND-06 nem kezdődött el.**

## 9. A STRAND-06 előfeltételei (nem kezdtem el)

A STRAND-05 azt bizonyítja, hogy változatlan geometriai pályák több rétegen átívelően ütemezhetők. A STRAND-06 (eltérő, illetve térbeli lerakás) előtt ezek kellenek:

1. **Fej–anyag bizonyítás dőlt asztal mellett.**
   - A söprés most csak forgatás nélküli asztalra érvényes.
   - Térbeli lerakásnál az asztal forog, és az előreépített anyag a forgó keretben mozog.
   - Kell egy olyan szétválasztási tétel, amely a forgatást is lefedi (pl. intervallum-burok a pózpályán), fizikai minimális hézaggal (8.1/3).
2. **Az anyag ütközésvizsgálata a kerettel, a kocsikkal, a teleszkópokkal és az asztallal** (8.1/2).
3. **Támaszmodell nem sík lerakáshoz.**
   - A mostani `OVERLAP_RATIO_CAPSULE_V1` a rétegsík alatti érintkezést nézi.
   - Térbeli gyöngynél a támaszirány a szerszámtengelyhez kötött.
   - A kiindulópont a MATH-19 (`NONPLANAR_DEPOSITION_V1`) teljes alsó felületes támasza.
4. **A minősítetlen állapotok gépi és folyamat-minősítése:**
   - `DEVIATED_DEPOSITION_NOT_QUALIFIED` / `PLATE_MOVES_DURING_DEPOSITION` (S2X/TILT);
   - a MATH-20 szimultán lerakás (UNRESOLVED).

   Ezek nélkül egyetlen térbeli terv sem lehet COMPLIANT.
5. **A GATE-0 támaszhiányai** (1.4) a STRAND-06 valódi célpontjai: lebegő hurkok és túl hosszú hidak az első rétegekben. Itt a szerszámtengely dőlése vagy a tájolás segíthet, a sorrend nem.
6. **A rangsor** (8.1/1) asztal- és csuklóidővel, mert térbeli lerakásnál ezek dominálnak.
