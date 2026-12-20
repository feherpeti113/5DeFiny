# GEOMETRY-INTEGRATION-01 – A GR-01/GR-02 geometria beépítése a GUI-, headless- és batch-folyamatba

**Állapot:** lefutott (2026-12-06, 13:46–14:30 UTC körül).

- **Új geometria-mód** a GUI-ban, a `fiveaxis_headless.py`-ban és a `batch_slice.py`-ban. Három értéke van, mindenhol `legacy` az alapértelmezés:
  - `legacy` – az eddigi működés, előfeldolgozás nélkül;
  - `normalized` – GR-01;
  - `robust` – GR-02.
- **Egységes metszet-érvényesség** (`SECTION_VALIDITY_V1`) a planáris, a referenciasík- és a nemplanáris szeletelőre. A kétértelmű anyag minden validált módban elutasítva marad.
- **Külön, tartós geometriai tudástár** (schema 2):
  - helye: `geometry_knowledge/geometry_knowledge.sqlite`;
  - a tanulási adatbázist (`learning_db/`) nem érinti.
- **Registry:**
  - a két GR-02 bejegyzést átnéztem (ügynöki átnézés, nem felhasználói jóváhagyás);
  - felvettem az FD03-, az integrációs és az új GUI-teszteket.

Nem volt teljes regresszió, G-code vagy commit. A tesztfutások részhalmazok (`SUBSET_COMPLETED`), nem PASS.

**Minősítés:** csak geometriai előkészítés és osztályozás. Az eredmény `SLICED_GEOMETRY_ONLY`, a fizikai státusz `NOT_QUALIFIED`, gyártásra `NOT_READY`.

- **Futáskönyvtár:** `headless_results/geometry_integration_01/run_20261206T1346Z_integration/`, a továbbiakban `RUN/`.
- **Gépi összesítők:**
  - `RUN/summary.json`;
  - `RUN/runs.csv`;
  - `RUN/compare_b/compare.json`;
  - `RUN/knowledge_b/`;
  - `RUN/knowledge_install.json`;
  - `RUN/registry/registry_update.json`;
  - `RUN/checksums.sha256`.

## 0. Röviden

**1. A három mód mindhárom munkafolyamatban ugyanazon a közös API-n fut.** Ez a `core/slicing/geometry_integration.py`.
- A `legacy` kimenet bitre változatlan:
  - **batch:** a 3 olcsó modellen a `models.csv` 13 közös oszlopa egyezik a GR-02 `batch_default` futással, a `layers.csv` bitre azonos;
  - **headless:** a CSV bitre azonos a feladat előtti szkript futásával.
- A `normalized` és a `robust` batch-kimenet a közös oszlopokban, a `layers.csv`-ben és a `normalization.json` / `geometry_preprocess.json`-ban bitre azonos a GR-01, illetve a GR-02 bizonyítékkal. Ezeket nem kellett újrafuttatni.

**2. Az egységes érvényesség a snakes 37 vizsgált szintjén egységes ítéletet ad** (`RUN/knowledge_b/snakes_levels.csv`).
- `normalized` és `robust` módban mind a 37 szinten ugyanaz az ítélet (VALID/REJECTED) a három szeletelőnél:
  - 28 szint VALID;
  - a 9 önmetsző szint (105–110., 113–115.) REJECTED.
- `robust` módban az elutasítás oka a planáris és a referenciasík-ágon `AMBIGUOUS_MATERIAL`.
- **Megoldott GR-02 nyitott kockázat:** a referenciasík-szeletelő ezeket a metszeteket natívan használhatónak jelölte. Validált módban most elutasítja őket; egy 5°-os dőlt síkon ugyanígy működik.
- `legacy` módban a natív eltérések megmaradnak. Ez szándékos és dokumentált (8 szinten eltér a három ítélet).

**3. Tudástár:**
- **Tartalma:** 14 szabály, 2 paraméterkészlet, 484 megfigyelés, 34 gyűjtés, 520 eredetkapcsolat.
- **Eredet megőrzése:** a GR-02 v1-tár csak olvasva lett importálva, és a sha256-ja változatlan.
- **Nincs dupla bizonyíték:** egy második, azonos gyűjtési menet 0 új megfigyelést adott.
- **Lekérdezés:** geometria-azonosító, fájl, szabály, paraméter (policy-hash vagy policy-dict), eredmény, mód és feladat szerint. A GUI betöltéskor csak olvasva kérdezi le.

**4. Tesztek:**
- **pipeline részhalmaz:** 383 egyedi teszt, 0 kihagyás;
- **GUI részhalmaz:** 88 teszt, 0 kihagyás;
- **felfedezés:** pipeline 157 és gui 88 azonosító, mindkettő egyezik a registryvel;
- az új GUI-füstteszt 2 tesztet tartalmaz.

| Terület | Eredmény |
|---|---|
| Legacy batch (`RUN/batch_legacy/`) vs GR-02 `batch_default` | 3/3 modell, 13 közös oszlop egyezik, `layers.csv` bitre azonos, `summary.json` csak időzítésben tér el, a `run.json`-ban nincs új kulcs |
| Normalized batch vs GR-01 `batch_normalized` | 21 közös oszlop egyezik, `layers.csv` és `normalization.json` bitre azonos, +5 oszlop, +2 fájl modellenként |
| Robust batch vs GR-02 `batch_robust` | 26 közös oszlop egyezik, `layers.csv` és `geometry_preprocess.json` bitre azonos |
| Headless (`RUN/headless_*`) | CSV bitre azonos 4 futásban (feladat előtti szkript, legacy, `--project`, robust). A legacy összesítő csak időzítésben tér el. |
| Snakes, 37 szint × 3 mód × 3 szeletelő | A planáris ítélet 37/37-ben egyezik a meglévő bizonyítékkal mindhárom módban. Egységes ítélet: legacy 29/37, normalized 37/37, robust 37/37. |
| Tartós tudástár | 484 megfigyelés, 2. menet +0, `integrity_check` ok, sha256 `429bd242…` |
| Tesztek | pipeline 383/0 skip, GUI 88/0 skip, felfedezés = registry |
| Állapot (`RUN/preflight/state_post.json`) | lásd 9. pont |

## 1. Feladat, keretek

**A feladat:**
- a GR-01/GR-02 előfeldolgozás és ellenőrzés beépítése a GUI, a headless és a batch folyamatba, választható `legacy` / `normalized` / `robust` móddal;
- egységes metszet-érvényesség a planáris, a referenciasík- és a nemplanáris szeletelésre, a kétértelmű anyag szigorú elutasításával;
- külön, tartós `GeometryKnowledgeStore` explicit gyűjtéssel és lekérdezéssel, eredetmegőrzéssel és duplikátumvédelemmel, a tanulási adatbázis érintése nélkül;
- a registry új bejegyzéseinek átnézése és az FD03-tesztek felvétele;
- célzott tesztek és egy kis GUI-füstteszt, a drága golden-futások helyett a meglévő bizonyítékok felhasználásával.

**Megőrzendő:** a korábbi UI-módosítások és minden korábbi bizonyíték.

**Futtatási feltételek:**
- a próbák a GR-02 izolációs szkriptjével (`RUN/probes/run.sh` + `run_script.py`, bájtra azonos másolat) futottak;
- csak a saját kimeneti mappájukba és a rendszer temp-könyvtárába írhattak;
- `FIVEAXIS_MACHINE_PROFILE` és `PYTHONPATH` törölve, `-I -B` kapcsolókkal.

## 2. Geometria-módok

`geometry_integration.prepare(mesh, mode, source=…, policy=…)` egy `GeometryPreparation`-t ad vissza. Mezői:
- `mode`;
- `mesh` – ezt kapják a szeletelők;
- `original`;
- `record`;
- `policy`;
- `section_normalizer()` – minden hívásra új példány;
- `planar_kwargs()`;
- `mesh_data()`;
- `identity()`;
- `reference_plane_validator()`;
- `summary_text()`.

| Mód | Háló | Metszetszabály | Rekord |
|---|---|---|---|
| `legacy` | az eredeti objektum, érintetlenül | a szeletelők sajátja | `decision = NOT_APPLIED`; policy nem adható meg |
| `normalized` | GR-01 `normalize_mesh` | GR-01 `SectionNormalizer` | `CHANGED` / `UNCHANGED` + `mesh_normalization` |
| `robust` | GR-02 `prepare_geometry` | GR-02 `RobustSectionNormalizer` | a GR-02 `preprocess` rekord. Érvénytelen bemenetnél kivételt dob, nincs kimenet. |

**Hol választható:**
- **GUI:**
  - a „Modell és referenciasík” csoportban új `Geometria` választó (`objectName = geometry_mode`), értékei: Eredeti (legacy), Normalizált (GR-01), Robusztus (GR-02);
  - a következő STL-betöltésre vonatkozik. Ha már van betöltött STL, váltáskor újratölti a kiválasztott módban;
  - betöltés közben a választó tiltva van;
  - a kalibrációs kocka és minden más modell nem kap előkészítést;
  - a betöltés után a státuszsorban megjelenik a mód, a döntés, az eltérés, és a tudástárban talált korábbi megfigyelések száma;
  - a headless STL-futás a GUI módját kapja meg (`--geometry-mode`, csak ha nem legacy).
- **`fiveaxis_headless.py`:**
  - új kapcsolók: `--geometry-mode {legacy,normalized,robust}` (alap legacy) és `--knowledge-store PATH`. Mindkettő csak `--stl` mellett használható, egyébként ValueError;
  - nem legacy módban a fájl `geometry_preparation.json` rekordot ír (`HEADLESS_GEOMETRY_PREPARATION_V1`), az összesítőbe `geometry_preparation` kulcs kerül;
  - hibás geometria esetén a futás kimenet nélkül hibával áll le;
  - **A csúcs–STL ütközésvizsgálat szándékosan az EREDETI STL-t használja.** Ez konzervatív akadály, mert a javítás csak lapot távolít el vagy von össze, auditált korláton belül.
- **`batch_slice.py`** (a felhasználó nem követett fájlja):
  - új kapcsolók: `--geometry-mode`, a régi `--normalize-geometry` / `--robust-geometry` ennek álnevei (ellentmondó megadás esetén `ap.error`), és `--knowledge-store PATH`;
  - nem legacy módban modellenként új oszlopok: `geometry_mode`, `section_validity`, `section_reason`, `section_layer`, `section_codes`, valamint `section_validity.json`;
  - tárral modellenként `knowledge.json`, futásonként `knowledge_store.json` készül;
  - a `run.json`-ba csak nem legacy módban, vagy ha tár meg van adva, kerül új kulcs.

## 3. Egységes metszet-érvényesség (`SECTION_VALIDITY_V1`)

**Egy rekord minden szeletelő minden metszetére** (`SECTION_VALIDITY_RECORD_V1`).
- **Mezői:**
  - `slicer`, `mode`;
  - `native_status` – változatlanul megtartva;
  - `verdict` – VALID / EMPTY / REJECTED;
  - `reason`, `codes`, `checks`, `usable`, `level`, `details`;
  - `physical_status` = `NOT_QUALIFIED`.
- **Okok elsőbbségi sorrendben:** `AMBIGUOUS_MATERIAL` > `WINDING_CONSENSUS` > `INVALID_TOPOLOGY` > `DEGENERATE` > `UNRESOLVED`.
- **Két alapszabály:**
  - natív elutasítást soha nem minősít fel;
  - az egységes ellenőrzés csak elutasíthat.

**Planáris szeletelő:** a szeletelő maga, a mód `planar_kwargs()`-ával. Hiba esetén `ContourTopologyError`. A `generate_planar_segments` az első hibás rétegnél megáll, a rekord ezt a réteget nevezi meg.

**Referenciasík:**
- **Validált módban két feltételnek kell teljesülnie:**
  - a natív státusz megfelelő;
  - a mód planáris metszet-csővezetéke elfogadja a metszetet.
- **A csővezeték futtatása:**
  - eszköz: `slicer._slice_contours` a mód normalizálójával, `preserve_order=False`, a modell τ-jával;
  - bemenet: a háló a sík saját keretében (u, v, előjeles távolság), ugyanazokkal a kifejezésekkel, mint az `rps.slice_mesh` (`to_plane_coords`, `signed_distance`);
  - a keret jobbsodrású, ezért a lapirány, a pontesemények és a kanyarodási szabályok pontosan átvihetők;
  - jelölt háromszögek: `w.min ≤ 0.1τ` és `w.max ≥ −0.1τ`.
- **Elutasított metszet esetén:**
  - új `SliceResult` készül `usable=False` értékkel és egy magyar figyelmeztetéssel;
  - a gyorsítótárban tárolt natív eredmény nem módosul.
- **Rétegsorozatban** (`apply_to_layer_sequence`):
  - a réteg `SECTION_<ok>` jelzőt kap;
  - a `GEOMETRY_OK` állapotból `UNRESOLVED` lesz, a `GEOMETRY_INVALID` marad.

**Nemplanáris (M18):**
- **Natív státusz:** az M18 a metszeteket az XY paramétertérben a változatlan `connect_segments`-szel köti össze, ezért keresztezést soha nem fogad el.
- **Robust módban** ehhez jön a gyűrűk kanyarodási konszenzusa:
  - minden gyűrűél a forráslapja szerint, a helyi felületfolt normálisához (m = (−s·dx, −s·dy, 1)) képest irányítva;
  - az előjel float számítással, kétes esetben egzakt Fraction-tartalékkal;
  - a kiértékelést a GR-02 `ring_orientation_audit` végzi.
- **Új modellszintű rekord** (`nonplanar_model_validity`): ha az M18 a modellt egészében elutasítja (`NonplanarError`), az minden szintre REJECTED.
  - Az `UNSUPPORTED_MESH` kódot az M18 kizárólag akkor dobja, ha a háló nem zárt 2-sokaság; ez `INVALID_TOPOLOGY` okot kap.
  - Költségkorlát és hibás paraméter esetén az ok `UNRESOLVED`.

**Legacy:** a natív státuszt ugyanebben a szókészletben adja vissza, ellenőrzést nem tesz hozzá. A referenciasík-láncépítő ezért legacy módban továbbra is használhatónak jelöli a keresztező metszetet; ez a dokumentált korábbi viselkedés.

## 4. Snakes-szintek (`RUN/knowledge_b/`)

**Szintek:** a GR-02 `shared_api_c` CSV mind a 37 snakes-szintje (5 magasság-arány és a 32 hibás GR-01 alapréteg), csak olvasva.
- Módonként egyetlen előkészítés.
- Szintenként a három rekord: planáris; referenciasík (1. irány, 0°); nemplanáris (lapos profil).

**Elvárt értékek, a meglévő bizonyítékból:**
- legacy planáris ⇔ GR-02 `planar_original`;
- normalized planáris ⇔ GR-01 `golden_post` `sweep_mesh_and_section_rules` hibás rétegei;
- robust planáris ⇔ GR-02 `planar_robust`;
- robust referenciasík és nemplanáris natív státusz ⇔ GR-02.

| Mód | Planáris | Referenciasík | Nemplanáris | Egységes ítélet |
|---|---|---|---|---|
| legacy | 5 VALID, 32 REJECTED/INVALID_TOPOLOGY | 8 VALID, 29 REJECTED/DEGENERATE (natív `DEGENERATE_SLICE`) | 37 REJECTED/INVALID_TOPOLOGY (modell-elutasítás: az eredeti háló nem zárt, 30 él nem két lapon) | 29/37 |
| normalized | 28 VALID, 9 REJECTED/INVALID_TOPOLOGY (`SELF_INTERSECTION`) | 28 VALID, 9 REJECTED/INVALID_TOPOLOGY | 28 VALID, 9 REJECTED/INVALID_TOPOLOGY | 37/37 |
| robust | 28 VALID, 9 REJECTED/AMBIGUOUS_MATERIAL | 28 VALID, 9 REJECTED/AMBIGUOUS_MATERIAL | 28 VALID, 9 REJECTED/INVALID_TOPOLOGY (natív `UNRESOLVED`, `SELF_INTERSECTION`) | 37/37 |

**Részletek:**
- **Planáris ítélet:** mindhárom módban 37/37 egyezik a bizonyítékkal.
- **Robust natív státusz:** a referenciasík és a nemplanáris ág 37/37-ben egyezik a GR-02 eredménnyel.
- **Robust mód, 105–110. és 113–115. szint:** a referenciasík natívan használhatónak jelölte, az egységes rekord elutasítja.
- **Legacy eltérések** (szándékos):
  - 8 szinten tér el a három ítélet;
  - az 5 arány-szinten a planáris és a referenciasík VALID, a nemplanáris modell-elutasítás;
  - a 46., 110. és 115. szinten a referenciasík natívan VALID, a planáris elutasít.
- **Dőlt kontroll** (robust, 5°, 1. irány, a 9 önmetsző magasság):
  - 105., 106., 107., 110. és 113.: REJECTED/AMBIGUOUS_MATERIAL;
  - 108., 109., 114. és 115.: VALID. A dőlt sík más geometriát metsz, ezért itt nem eleve elvárt az elutasítás. A kontroll csak azt mutatja, hogy az ellenőrzés dőlt síkon is hat.
- **Költség:** az előkészítés 0,24–1,25 s volt, a 37 szint × 3 szeletelő 3,4 s (legacy), 7,0 s (normalized), 9,1 s (robust). Robust módban ez szintenként kb. 0,25 s.

**Első kísérlet** (`RUN/knowledge`, felváltva): az első próbaverzió nem kezelte az M18 modellszintű elutasítását (`NonplanarError: UNSUPPORTED_MESH` a legacy hálón). Ennek nyomán készült a `nonplanar_model_validity` és a hozzá tartozó tesztállítás.

**Saját hibám:** a sikertelen futás konzolnaplóját véletlenül töröltem. A teljes, 3 soros tartalmat a rögzített konzolkimenetből szó szerint visszaállítottam; a megjegyzés: `RUN/knowledge.RESTORED_NOTE.txt`.

## 5. Munkafolyamatok és összevetés (`RUN/compare_b/compare.json`)

**Batch** a 3 olcsó modellen: `definy test snakes.stl`, `modell.stl`, `test.stl`. A drága `definy test.stl` és `modellsphere.stl` nem futott újra.

- **`batch_legacy`** (19,7 s), összevetve a GR-02 `batch_default` futással:
  - 13 közös oszlop egyezik (a `slice_seconds` kivételével);
  - a `layers.csv` bitre azonos;
  - a `summary.json` csak időzítésben tér el;
  - nincs új oszlop, új fájl vagy új `run.json`-kulcs.
- **`batch_normalized`** (30,6 s), összevetve a GR-01 `batch_normalized` futással:
  - 21 közös oszlop egyezik;
  - a `layers.csv` és a `normalization.json` bitre azonos;
  - a snakes modell `section_validity.json`-ja: REJECTED/INVALID_TOPOLOGY, [`SELF_INTERSECTION`], 105. réteg, z = 21,1 mm;
  - a GR-01 futás `run.json`-jában a `slicer_sha256` más (`38f595d1…`, a GR-02 horog előtti `slicer.py`), a kimenet ennek ellenére azonos.
- **`batch_robust`** (33,5 s), összevetve a GR-02 `batch_robust` futással:
  - 26 közös oszlop egyezik;
  - a `layers.csv` és a `geometry_preprocess.json` bitre azonos;
  - a snakes modell: REJECTED/AMBIGUOUS_MATERIAL, [`ARRANGEMENT_AMBIGUOUS_MATERIAL`, `SELF_INTERSECTION`], 105. réteg.
- **Batch tárak:** a futásonkénti tárak (`RUN/batch_*/knowledge.sqlite`) csak próbák. Tartalmuk: normalized 18 megfigyelés / 3 gyűjtés, robust 27 / 3.
- **Kilépési kód:** mindhárom batch 1-gyel lépett ki, mert a snakes modell várt hibával áll meg.

**Headless** (`test.stl`, `--generate 5 --collision none`, `config-v1.2`):
- **A futások:**
  - a feladat előtti szkript (`RUN/preflight/snapshots/fiveaxis_headless.py`, `--project`);
  - az új szkript legacy módban, `--project` nélkül és `--project`-tel;
  - az új szkript robust módban, tárral.
- **CSV:** mind a négy bitre azonos.
- **Összesítő:** a legacy és a feladat előtti csak a `completed_utc`, `elapsed_seconds` és `samples_per_second` kulcsban tér el. A robust összesítőben az egyetlen új kulcs a `geometry_preparation`.
- **Robust rekord:** `UNCHANGED`, `ORIGINAL_STL`, `NOT_QUALIFIED`. A tárba 2 megfigyelés került.

**GUI:** lásd 7. pont (füstteszt).

**Felváltott összevetés:** az első összevetés (`RUN/compare`) két ellenőrzése csak azért volt hamis, mert hiányos volt az időbélyeg-kulcsok listája. A `compare_b` mind a 14 ellenőrzésen igaz.

## 6. Geometriai tudástár (schema 2)

**Modul:** `core/slicing/geometry_knowledge.py` (GR-02 nem követett fájl, átírva). Az alapértelmezett hely: `<projekt>/geometry_knowledge/geometry_knowledge.sqlite`.

**Táblák:** `knowledge_meta`, `rules`, `parameter_sets`, `observations`, `collections`, `observation_provenance`. Mindegyikre csak-bővülő (append-only) trigger vonatkozik.

**Megfigyelések:**
- tartalomcímzettek: az azonosító nem tartalmazza a feladatot és a forrást, így ugyanaz a bizonyíték csak egyszer kerül be;
- az eredet a `collections` és az `observation_provenance` táblában van;
- a `parameter_sets` kulcsa a policy saját sha256-ja.

**Védelmek:**
- a v1-tárat a konstruktor nem nyitja meg, és nem is módosítja; az `import_v1_store` csak olvasva (`mode=ro`) importál;
- az `open_readonly` soha nem hoz létre fájlt;
- a `learning_db/` alatti és a `fiveaxis_learning*` nevű utakat elutasítja.

**Gyűjtés és lekérdezés:**
- **gyűjtés:** `gi.collect(store, preparation, task, source_ref, tool, validity=…, code=…)`;
- **lekérdezés:** `store.find(geometry_sha256, file_sha256, rule_id, outcome, mode, policy_sha256, parameters, task, limit)`, valamint `geometry_summary`, `parameter_matches`, `provenance`, `export`;
- **a GUI csak olvas** (`gi.lookup`): ha nincs tár vagy nincs megfigyelés, None-t ad, és soha nem hoz létre fájlt.

**A tartós tár felépítése** (`RUN/knowledge_b/knowledge_build.json`, telepítés: `RUN/knowledge_install.json`):
- **GR-02 v1-import:** 13 szabály, 100 megfigyelés. A v1 fájl sha256-ja előtte és utána `e2419c70…`.
- **GR-01 `knowledge_records.json`:** 0 új megfigyelés, mert mind a 36 már a v1-tárban volt. Az eredetük mégis megmaradt: GR-01 közvetlenül 36 kapcsolat, a v1-importon át 36 kapcsolat.
- **GI-01:** az 5 gyökér-STL × 3 mód előkészítése, a snakes modellnél az összes szint-rekorddal. Ez 384 megfigyelés.
- **Második, azonos menet:** 0 új megfigyelés.
- **Összesen:** 14 szabály, 2 paraméterkészlet, 484 megfigyelés, 34 gyűjtés, 520 kapcsolat.
- **Lekérdezés a snakes geometriára:** 398 megfigyelés 3 feladatból. Ebből 23 robust `REJECTED_AMBIGUOUS_MATERIAL` (9 planáris, 9 referenciasík, 5 dőlt).
- **Telepítés:** ellenőrzött másolat. Csak nem létező célba írható, a sha256 azonos (`429bd242…`), `integrity_check` = ok, a számok egyeznek a felépítéskor mértekkel.

**`learning_db/`:** az állapotpróba szerint (csak `stat`, mert a DB 21 GB) változatlan.

## 7. Tesztek és registry

**Új tesztek:**
- **`core/slicing/test_geometry_integration.py`** (17 teszt):
  - módok;
  - a legacy háló érintetlen, a szeletelés bitre azonos;
  - a validált módok egyeznek a GR-01/GR-02 úttal;
  - hibás bemenetnél zárt hibával leáll;
  - egységes ítélet a 3 szeletelőn, dőlt síkon és felületfolton is;
  - natív elutasítás nem minősül fel;
  - a validátor nem módosít;
  - rétegsorozat-jelzők;
  - okosztályok és modellszintű nemplanáris elutasítás;
  - tudástár: append-only, eredet, duplikátum, csak olvasás, `learning_db`-tiltás, lekérdezés, v1-import;
  - headless és batch munkafolyamat.
- **`core/ui/test_main_window_geometry_mode.py`** (2 GUI-füstteszt, offscreen):
  - a választó alapértéke legacy és a helye;
  - robust betöltésnél a referenciasík-nézet `REJECTED (AMBIGUOUS_MATERIAL)` és `usable = nem`;
  - a rétegsorozat jelzői;
  - a headless STL-futás megkapja a módot;
  - legacy-re váltáskor újratölt a natív ítélettel;
  - a kalibrációs kocka nem kap előkészítést;
  - megjelenik a tudástár-találat;
  - minden ideiglenes könyvtárban fut.
- **Csomagolók** (child protocol, tükörosztályok):
  - `tests/test_geometry_integration.py`;
  - `tests/test_deposition_support.py` – az FD03 11 tesztje; a `test_deposition_support.py` változatlan.

**Registry** (`scripts/test_id_registry.json`, `d08c9a95…` → `4d5145f4…`, `RUN/registry/`):
- **A GR-02 két bejegyzése** (pipeline-wrapper 1 ID, child 47 ID):
  - az ID-k egyeznek a jelenlegi felfedezéssel; a scope, a kind és az indoklás konzisztens; a baseline visszajátszható;
  - a `reviewed` mező új értéke `AGENT-REVIEWED: …`, ez ügynöki átnézés, nem felhasználói jóváhagyás;
  - az eredeti `PENDING` szöveg megmaradt.
- **Új változások** (mind `PENDING: … user review before any checkpoint`):
  - `suite:pipeline` +2 wrapper-ID (155 → 157);
  - `child:tests/test_geometry_integration.py` +17;
  - `child:tests/test_deposition_support.py` +11;
  - `suite:gui` +2 (86 → 88);
  - gyermek-scope-ok: 33 → 35, változások: 17 → 21.
- **Ellenőrzés:** a jelölt `cp.load_registry` + `child_spec` ellenőrzés után került a helyére, csak azzal a feltétellel, hogy a fájl még a feladat előtti hash-sel egyezett.

**Futások** (`RUN/`, mind `SUBSET_COMPLETED`, nem teljes regresszió):

| Futás | Tartalom | Eredmény |
|---|---|---|
| `gui_pre` | 7 GUI-fájl, a módosítás előtt | 86 teszt, 0 skip, 96 s |
| `tests_post` | a GR-02 19 fájlja + 2 új wrapper + `test_headless_profiles` + `test_profile_consistency` (mindkettő betölti a `fiveaxis_headless.py`-t) | 383 egyedi (22 wrapper, 8 sima, 375 child), 0 skip, 213 s. A child-ok: geometry_repair 47 (a GR-02 tudástár-tesztek schema 2-n), geometry_integration 17, deposition_support 11, profile_consistency 16. |
| `gui_post` | a 7 fájl + az új füstteszt | 88 teszt, 0 skip, 156 s |
| `discover_post` | teljes felfedezés: pipeline + gui | pipeline 157 = registry, gui 88 = registry; nem futott semmi |

## 8. Forrásváltozás

| Fájl | Állapot | Változás (a feladat előtti pillanatképhez képest) |
|---|---|---|
| `core/slicing/geometry_integration.py` | új, nem követett | 605 sor |
| `core/slicing/geometry_knowledge.py` | nem követett (GR-02) | schema 2: +392 / −70 sor (egységes diff); a GR-01/GR-02 importálók szó szerint megmaradtak |
| `core/slicing/geometry_preprocess.py` | nem követett (GR-02) | változatlan |
| `core/ui/main_window.py` | követett, korábbi UI-módosítással | csak beszúrás: +86 sor; a 40 módosított sorból egyet sem érintettem, minden blokk megvan |
| `core/ui/reference_plane_preview.py` | követett, korábbi UI-módosítással | csak beszúrás: +22 sor; 6 módosított sor érintetlen |
| `core/ui/headless_panel.py` | követett, korábbi UI-módosítással | +14 / −4 sor (aláírás, docstring, return, `start`); 8 módosított sor érintetlen |
| `core/ui/model_jobs.py` | követett | +8 / −1 sor |
| `core/ui/test_headless_panel.py` | követett, korábbi UI-módosítással | bájtra változatlan |
| `fiveaxis_headless.py` | követett | csak beszúrás: +62 sor |
| `batch_slice.py` | a felhasználó nem követett fájlja | +72 / −9 sor |
| `scripts/test_id_registry.json` | követett | +134 / −2 sor a feladat előtti állapothoz képest, lásd 7. pont |
| `core/slicer.py`, `geometry_normalization.py`, `geometry_arrangement.py`, `deposition_process.py`, a GR/FD tesztek és wrapper, `child_protocol.py`, `run_tests.py`, a GR-01/GR-02 riport | rögzített | bájtra változatlan (állapotpróba) |

## 9. Kiindulás, izoláció, állapot

**Kiindulás** (`RUN/preflight/state_pre.json`, PASS):
- HEAD `46831e66`, ág `evolve-03`, tag `math-01-20`;
- a 4 UI-módosítás, a `deposition_process.py` és a `slicer.py` ismert eltérésként szerepelt;
- 9 bizonyítékfa fájlhash-sel rögzítve.

**Záró állapot** (`RUN/preflight/state_post.json`):
- ellenőrzi a rögzített fájlokat, a UI-módosítás megmaradását, az elvárt új és módosított utakat, a 9 bizonyítékfa változatlanságát, a `learning_db` stat-adatait és a pycache hiányát;
- az előzetes futás (`state_post_draft.json`) egyetlen hibás pontja az volt, hogy ez a riport még nem létezett.

**Izoláció:**
- a próbák zártan futottak, letiltott írás egyikben sem volt;
- a zárt futások betöltött első féltől származó forrásai közül csak engedélyezett fájl tér el a HEAD-től (nem követett GR/GI-modulok és a `slicer.py`), lásd `RUN/summary.json`;
- a registry-frissítés, a tár telepítése és a tesztfutások nem a zárt szkripttel futottak. Ezek írásai az `unconfined_steps` mezőben vannak felsorolva, és az állapotpróba ellenőrzi őket;
- a `headless_results/gui` bizonyítékfába a GUI-tesztek nem írtak, mert a kimeneti gyökér ideiglenes.

## 10. Számítási költség

| Lépés | Idő |
|---|---|
| snakes-szintek + tudástár (`knowledge_b`) | 24,5 s |
| batch legacy / normalized / robust (3 modell) | 19,7 / 30,6 / 33,5 s |
| headless (4 futás) | 2,0–2,4 s futásonként |
| összevetés | 0,08 s |
| pipeline részhalmaz / GUI részhalmaz / felfedezés | 213 s / 156 s / kb. 20 s |

A golden-futásokat nem ismételtem meg; ezeknél a GR-01/GR-02 bizonyítékra támaszkodtam.

## 11. Futások és pontos parancsok (a repó gyökeréből)

```
R=headless_results/geometry_integration_01/run_20261206T1346Z_integration
# állapot előtte, GUI-alap
.venv-dev/bin/python -I -B $R/probes/state.py pre $R/preflight/state_pre.json
.venv-dev/bin/python -I -B scripts/run_tests.py $(cat $R/probes/gui_select_pre.txt) --out $R/gui_pre
# --- forrásmódosítás (8. pont) ---
.venv-dev/bin/python -I -B $R/probes/registry_update.py            # dry run
.venv-dev/bin/python -I -B $R/probes/registry_update.py --apply
$R/probes/run.sh script knowledge   $R/probes/knowledge_build.py $R/knowledge     # felváltva
$R/probes/run.sh script knowledge_b $R/probes/knowledge_build.py $R/knowledge_b
$R/probes/run.sh script-root batch_legacy     batch_slice.py "definy test snakes.stl" modell.stl test.stl --out-root $R/batch_legacy
$R/probes/run.sh script-root batch_normalized batch_slice.py "definy test snakes.stl" modell.stl test.stl --geometry-mode normalized --knowledge-store $R/batch_normalized/knowledge.sqlite --out-root $R/batch_normalized
$R/probes/run.sh script-root batch_robust     batch_slice.py "definy test snakes.stl" modell.stl test.stl --geometry-mode robust --knowledge-store $R/batch_robust/knowledge.sqlite --out-root $R/batch_robust
$R/probes/run.sh script headless_legacy      fiveaxis_headless.py --generate 5 --collision none --stl $PWD/test.stl --out $PWD/$R/headless_legacy/out
$R/probes/run.sh script headless_robust      fiveaxis_headless.py --generate 5 --collision none --stl $PWD/test.stl --geometry-mode robust --knowledge-store $PWD/$R/headless_robust/knowledge.sqlite --out $PWD/$R/headless_robust/out
$R/probes/run.sh script headless_legacy_pre  $R/preflight/snapshots/fiveaxis_headless.py --project $PWD --generate 5 --collision none --stl $PWD/test.stl --out $PWD/$R/headless_legacy_pre/out
$R/probes/run.sh script headless_legacy_proj fiveaxis_headless.py --project $PWD --generate 5 --collision none --stl $PWD/test.stl --out $PWD/$R/headless_legacy_proj/out
$R/probes/run.sh script compare   $R/probes/compare.py $R/compare                 # felváltva
$R/probes/run.sh script compare_b $R/probes/compare.py $R/compare_b
.venv-dev/bin/python -I -B $R/probes/knowledge_install.py
.venv-dev/bin/python -I -B scripts/run_tests.py $(cat $R/probes/pipeline_select_post.txt) --out $R/tests_post
.venv-dev/bin/python -I -B scripts/run_tests.py $(cat $R/probes/gui_select_post.txt) --out $R/gui_post
.venv-dev/bin/python -I -B scripts/run_tests.py --discover-only --suite pipeline --suite gui --out $R/discover_post
.venv-dev/bin/python -I -B $R/probes/state.py post $R/preflight/state_post.json
```
Minden parancs ezzel az előtaggal futott: `env -u FIVEAXIS_MACHINE_PROFILE -u PYTHONPATH GIT_OPTIONAL_LOCKS=0`. A `run.sh` ezt magától beállítja.

## 12. Korlátok, kockázatok, nyitott döntések

1. **A legacy referenciasík-rés megmaradt.** Legacy módban a keresztező metszet továbbra is használhatónak látszik a referenciasík-nézetben, mert ez a korábbi viselkedés. A validált módok zárják le.
2. **Nemplanáris okosztály:** az M18 által `UNRESOLVED`-ként elutasított metszet oka `INVALID_TOPOLOGY`, nem `AMBIGUOUS_MATERIAL`. Az M18 az elutasított metszet irányított szakaszait nem őrzi meg, így az elrendezés nem futtatható rá. Az ítélet (REJECTED) helyes, csak az ok kevésbé specifikus.
3. **Nemplanáris `normalized` mód:** csak a natív státusz ellenőrződik. A kanyarodási konszenzus csak `robust` módban fut.
4. **Headless akadály:** a csúcs–STL vizsgálat az eredeti STL-t használja. Ez szándékos és konzervatív, de az előkészített háló így csak rekordban jelenik meg.
5. **Batch:** a planáris rekord csak az első hibás réteget nevezi meg, mert a szeletelő ott megáll.
6. **GUI-költség:** validált módban minden referenciasík-frissítés lefuttatja a planáris csővezetéket a síkkeretben. A snakes modellen ez kb. 0,25 s szintenként. GUI-ban nem mértem külön.
7. **Gyűjtés:** a GUI csak olvas a tárból. Gyűjtés explicit módon történik: CLI-n `--knowledge-store` kapcsolóval, vagy API-n `gi.collect`. A headless gyűjtés `source_ref`-je abszolút helyi út.
8. **A tartós tár** (`geometry_knowledge/`) nem követett, és nincs commitolva.
9. **Döntés kell:**
   - a 4 új és a 2 átnézett registry-bejegyzés felhasználói jóváhagyása;
   - a változások commitja;
   - legyen-e GUI-oldali gyűjtés.
10. **Teszt-lefedettség:** nem volt teljes regresszió, csak célzott részhalmazok. A GUI-füstteszt kicsi, vizuális ellenőrzés nem volt.

## 13. Kimenetek (`RUN/`)

- `preflight/`: `state_pre.json`, `state_post.json`, `state_post_draft.json`, `snapshots/`.
- `probes/`:
  - `run.sh`, `run_script.py`, `state.py`;
  - `registry_update.py`, `knowledge_build.py`, `compare.py`, `knowledge_install.py`;
  - `*_select_*.txt`.
- `registry/`: a jelölt registry, `registry_update_dry_run.json`, `registry_update.json`.
- `knowledge/` (felváltva) és `knowledge.RESTORED_NOTE.txt`; `knowledge_b/`: `snakes_levels.csv`, `snakes_levels.json`, `knowledge_build.json`, `geometry_knowledge.sqlite`.
- `knowledge_install.json`.
- Batch: `batch_legacy/`, `batch_normalized/`, `batch_robust/`.
- Headless: `headless_legacy/`, `headless_legacy_pre/`, `headless_legacy_proj/`, `headless_robust/`.
- Összevetés: `compare/` (felváltva), `compare_b/`.
- Tesztek: `gui_pre/`, `tests_post/`, `gui_post/`, `discover_post/`, a hozzájuk tartozó `*.console.log` fájlokkal.
- `source_change/`: diff a feladat előtti pillanatképhez képest minden módosított fájlra, az új fájlok pillanatképei, `record.json`.
- `runs.csv` (11 zárt futás, ebből 2 felváltott; az izolálatlan lépések a `summary.json` `unconfined_steps` mezőjében), `summary.json`, `checksums.sha256`.
