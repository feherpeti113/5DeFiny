# TASK-02.7.6A.1 – A folytonos geometriai korlát igazolása és az UNRESOLVED átmenetek javítása

- **Projekt:** FiveAxis Slicer v2.0.11
- **Gépprofil:** `config-v1.2`, gépazonosító `c69fab729cff2435e904`
- **Előzmény:** TASK-02.7.6A (`mtrun-df53c9ed31c06f63cb9e`), LOG-CODE-01
- **Újraminősítés futásazonosítója:** `mtq-955a72e14e1052aa4f2c`
- **Korlátverzió:** `GEOM_BOUND_V2` (a korábbi neve mostantól `GEOM_BOUND_V1`)
- **Dátum:** 2026-11-25
- **Minősítés:** **NOT_QUALIFIED.**
  - Minden állítás a modellezett gépre vonatkozik.
  - A `NO_DETECTED_VIOLATION` nem fizikai SAFE-minősítés.

## 0. Összefoglaló

- **Az 1,05-ös tényezőt bizonyított korlát váltotta fel.** Az új korlát az asztalsarkok sebességének intervallumaritmetikás felső burkát integrálja az élen, kifelé kerekítéssel.
  - A számítás a profil saját kinematikáján fut.
  - Ahol ez nem elég, egy második, szintén bizonyított eszköz zár: a **szeparálósík-igazolás**.
- **Mind a 331 korábbi UNRESOLVED átmenet újra lett értékelve:**
  - JOINT_LINEAR: 165;
  - POSE_LINEAR: 166.
- **Mind a 331 bizonyítottan `NO_DETECTED_VIOLATION` lett.** Mind a négy igazolás teljesül rájuk; részletek az 5. fejezetben, a módszer a 3.-ban.
- **A korábbi hibák mind megmaradtak, mindegyik ugyanazon az élen:**
  - JOINT_LINEAR: 10 hézagsértés;
  - POSE_LINEAR: 13 hézagsértés és 13 aktuátorhatár-sértés;
  - 73 numerikus döntetlen;
  - 8 G3-átmenet;
  - 14 résszonda-eset.
- **Megfelelőből nem lett sértés vagy feloldatlan.** Egyetlen korábban megfelelőnek minősített átmenetre sem lett az új eredmény sértés vagy feloldatlan.
  - Mind a 3 499 248 + 3 499 248, a V1 végpontkorláttal lezárt él igazolható a V2 korláttal is, a tárolt csomópontadatokból, újraszámolás nélkül.
  - `GEOM_V1_ONLY` (a V1 igazolta, a V2 nem): **0**.

| | JOINT_LINEAR előtte | JOINT_LINEAR utána | POSE_LINEAR előtte | POSE_LINEAR utána |
|---|---|---|---|---|
| `NO_DETECTED_VIOLATION` (mind a 4 igazolás) | 3 510 755 | **3 510 920** | 3 510 738 | **3 510 904** |
| `CLEARANCE_VIOLATION` | 10 | 10 | 13 | 13 |
| `ACTUATOR_LIMIT` | 0 | 0 | 13 | 13 |
| `UNRESOLVED` | 165 | **0** | 166 | **0** |
| `KINEMATIC_UNCHECKED` | 0 | 0 | 0 | 0 |
| GEOMETRY_OK alapja | V1 (empirikus) | **V2 (bizonyított)** | V1 (empirikus) | **V2 (bizonyított)** |

- **A régi adatállományok bitre változatlanok:** `transitions.sqlite`, `transitions.fxcb` és `validation.sqlite` (SHA-256-tal ellenőrizve, 7. fejezet).

## 1. Forrásfelmérés és alapállapot

A módosítás előtti állapot a `headless_results/task_02_07_06a_1/baseline_sha256.txt` fájlban van rögzítve.

| Fájl | SHA-256 (előtte) | Utána |
|---|---|---|
| `core/machine/motion_transition.py` | `d2b8e1512b2d61ca` | változatlan |
| `scripts/task_02_07_06a_transitions.py` | `c986f3cf5b862a01` | változatlan |
| `core/machine/head_position_search.py` | `af2ec92892d96f08` | változatlan |
| `core/machine/boundary_search.py` | `e9fa97af3b152e9a` | változatlan |
| `core/machine/kinematics.py` | `f5ff9a20fcb7a8e9` | változatlan |
| `core/machine/radial_geometry.py` | `ee9f328938f96b2a` | változatlan |
| `core/logcode/blockstore.py` | `28b943b340fee3b8` | változatlan |
| `core/logcode/codebook.py` | `7244917350058657` | `678e202c58b405bd` (csak hozzáfűzés, 7. fejezet) |
| `…/mtrun-df53c9ed31c06f63cb9e/transitions.sqlite` | `358996886ccf8d1c` | változatlan |
| `…/log_code_01/…/transitions.fxcb` | `d30984a031a7a759` | változatlan |
| `validation.sqlite` | `309cf268450f2aad` | változatlan |

- **Aktív gépprofil:** `config-v1.2`. A gépidentitás megegyezik a 02.7.6A ujjlenyomatával (`verify` fázis).
- **Tesztek alapállapota a módosítás előtt:** pipeline 104, machine 272, learning 74, render 6, gui 26. Minden csoport OK (`tests_baseline.log`).
- **A forrás-adatbázisok** kizárólag `mode=ro` módban nyílnak meg. Ezt egy teszt is ellenőrzi: írási kísérletre a megnyitott kapcsolat hibát ad.

## 2. Az eredeti korlát (V1) matematikai értékelése

A V1 képlete: `slack(u) ≥ (slackᵢ + slackⱼ − L)/2`, ahol `L = 1,05 · max_k |c_k(uⱼ) − c_k(uᵢ)|`. Ez két külön állítás.

**(a) Lipschitz-tulajdonság – bizonyított, mindkét szabályra érvényes.**
- Az asztal egyetlen merev doboz P; minden partneralkatrész rögzített konvex doboz.
- Merev mozgásnál (x ↦ Rx + t) az elmozdulásmező affin. A |Tx − x| függvény konvex, így maximuma a doboz egy csúcsán van.
- Ebből `d(TP, O) ≥ d(P, O) − max_k |Tc_k − c_k|`.
- A partnercsoport-hézag és minimumuk 1-Lipschitz a legnagyobb sarokelmozdulásban.
- Legyen A(u) a legnagyobb sarokelmozdulás a bal végtől, B(u) a jobbtól. Ekkor `slack(u) ≥ max(sᵢ − A, sⱼ − B) ≥ (sᵢ + sⱼ − (A + B))/2`.
- Ez **monotonitást sehol nem feltételez**: tetszőleges belső minimumra és nem monoton hézagra is érvényes.

**(b) `A(u) + B(u) ≤ 1,05 · húr` – nem bizonyított.** Pontonként:

1. **Merevtest-mozgás:** a sarokra redukálás helyes. A sarokpályák viszont görbék, a húr nem korlátja az útnak.
2. **JOINT_LINEAR:** az aktuátorok lineárisan mozognak, de a póz (dőlés, azimut, az asztal saját elfordulása, a referenciapont) a nemlineáris FK-ból jön. A sarokpálya görbületére a V1 nem adott korlátot.
3. **POSE_LINEAR:** a póz lineáris, de a radiális geometria miatt az asztal saját elfordulása és a középpont XY-helyzete nemlineáris.
4. **Szögelfordulás:** egy θ szöggel forgó pont ívének és húrjának aránya (θ/2)/sin(θ/2). Ennél súlyosabb, hogy A(u) és B(u) **más-más saroknál** lehet maximális. Ezért a helyes korlát nem egyetlen sarok ívhossza, hanem `∫ max_k |c_k'|`.
5. **Nem monoton elmozdulás:** egy sarok eltávolodhat, majd visszatérhet; ilyenkor a húr kicsi, az út nagy. Csak útkorlát érvényes.
6. **Köztes szélsőértékek:** a hézag belső minimumát az (a) rész kezeli. Az (a) rész viszont épp a (b) által adott L-re épül.
7. **Kerekítés:** a V1 a mintavételezett hézagra és a húrra nem alkalmazott ráhagyást.

**Az 1,05-ös tényező empirikus háttere:**
- a 02.7.6A kontrollmintáján 32 szakaszos törött vonallal mért maximum 1,0051 volt;
- a törött vonal az ívhossz *alsó* becslése, így ez a mérés eleve nem lehetett felső korlát.

**Most megmérve és igazolva** mind a 26 208 élalakra (6 típus: két szabály × három tengely):

| Szabály, tengely | Igazolt V2-út / húr: átlag | V2 / húr: max. | Mért (A+B)/húr, 64 szakasz: max. |
|---|---|---|---|
| JOINT, azimut | 1,0033 | 1,0151 | 1,0049 |
| JOINT, dőlés | 1,0012 | 1,0047 | 1,0001 |
| JOINT, z | 1 + 7·10⁻⁹ | 1 + 1,6·10⁻⁸ | 1 + 8·10⁻¹⁴ |
| POSE, azimut | 1,0054 | **1,0206** | 1,0076 |
| POSE, dőlés | 1,0012 | 1,0050 | 1,0002 |
| POSE, z | 1 + 10⁻¹² | 1 + 10⁻¹² | 1 |

**Következtetés:**
- A teljes élekre utólag kiderült, hogy az 1,05 elegendő lett volna: az igazolt V2-út sehol sem nagyobb 1,05 · húrnál.
- Ez azonban **most, a V2-vel igazolt** tény, nem a V1 érdeme.
- A finomítás rövid részintervallumaira és a nem rács menti élekre a V1 továbbra sem igazolt. Ezeket a V2 mind újraszámolta.

## 3. Az új korlát (GEOM_BOUND_V2): levezetés és érvényességi feltételek

**Fájl:** `versions/v2.0.11/source/core/machine/motion_bound.py` (új modul).

**A régi modul nem változott:** a `motion_transition.py`, a V1 korláttal együtt, a 02.7.6A futás reprodukálhatósága miatt maradt meg. A V2 egy alosztály, a `CertifiedMotionChecker`.
- Ugyanazt a pályát, mintavételt, finomítási szabályt és státuszrendszert használja.
- Csak az intervallum alsó korlátja más.

### 3.1 Igazolt sarokút (Lipschitz-ág)

**Tétel:**
- Legyen `V_p ≥ sup_{u∈p} max_k |c_k'(u)|` minden p darabra (az él 256 egyenlő darabja).
- Ekkor `A(u) + B(u) ≤ ∫_{uᵢ}^{uⱼ} max_k |c_k'| ≤ Σ_p V_p · |p ∩ [uᵢ, uⱼ]| =: L₂`.
- Mivel `A(u) ≤ ∫_{uᵢ}^{u} max_k|c_k'|`, `B(u) ≤ ∫_{u}^{uⱼ} max_k|c_k'|`, és a kettő együtt legfeljebb a teljes integrál.

**A V_p számítása:** intervallumaritmetika, előre irányuló deriválással (érték- és deriváltintervallum).
- Bemenet: `u ∈ [p/256, (p+1)/256]` (2-hatvány, tehát pontos végpontok). Az intervallumok a teljes láncon végigmennek:
  - JOINT_LINEAR: `m(u) = m₀ + u·Δm`, a csuklómagasság −m;
  - POSE_LINEAR: lineáris azimut és dőlés, `tan(t)·((P − P̄)·(cos a, sin a))` eltolás, majd az IK közös eltolása;
  - mindkettő után: radiális póz (normális, origó, testelfordulás), majd lemezpóz és sarkok.
- **Kerekítés:** minden alapművelet (+ − × ÷ √) után a végpontok egy ulp-pel kifelé tolódnak. Korrekten kerekített IEEE-műveletnél így a pontos valós eredmény a burkon belül van.
  - A sin, cos és tan eredményét 10⁻¹⁵ abszolút értékkel szélesíti a kód. Ez a libm ≤ 1 ulp hibáját fedi. Ez **dokumentált feltevés** a platform libm-jéről, nem bizonyítás.
- **A FK azonos képlete:**
  - A `solve_radial_pose` lépései a leghosszabb élre normálnak. Ez kiesik, mert minden mennyiség 0- vagy 1-edfokban homogén.
  - Az élvektorok síkbeli koordinátái helyett a velük matematikailag azonos alakot használja: `(|f|, 0)` és `(f·s/|f|, |f×s|/|f|)`.
  - Ez ugyanaz a függvény. Az egyezést 3 000 véletlen állapoton mértem: a lebegőpontos FK mindig a burkon belül van, a burok legfeljebb 3,8·10⁻¹¹ mm széles.
- **Z- és fejpozíció-függetlenség (bizonyított):**
  - A három csukló közös függőleges eltolása az asztalt tisztán eltolja: a radiális megoldás transzláció-ekvivariáns.
  - Az asztalsarkok sebessége így z-től és a fej XY-helyzetétől független.
  - Egy élalakhoz (szabály, tengely, ia, it) tartozó V-profil az összes z-re és mind a hat pozícióra érvényes.
  - Ez 2 × 13 104 profil, egyenként kb. 18 ms.
- **Maradéktag:**
  - JOINT_LINEAR alakprofilnál m₀ és Δm ±10⁻⁹ mm-rel szélesített.
  - Minden él tényleges végponti motorértékére ellenőrizve: (közös eltolás nélküli eltérés) ≤ 10⁻⁹ mm. Ha nagyobb lenne, az él adaptív újraellenőrzést kapna; ilyen nem volt.
- **Partnercsoportonkénti korlát:** a hézagot csoportonként számolja (fej, híd, keret):
  - `lb = min_G min((s_{G,i} + s_{G,j} − L₂)/2, s_{G,i}, s_{G,j})`;
  - ez legalább akkora, mint az összesített hézagra vett korlát.
- **Numerikus ráhagyás:** minden mintavételezett hézagból `ε = 10⁻⁹ mm` levonódik.
  - Ez a lebegőpontos FK és dobozdistancia hibáját fedi.
  - A FK mért hibája ≤ 3,8·10⁻¹¹ mm; a dobozdistancia hibája műveletszám alapján ~10⁻¹¹ mm.
  - **Mérnöki ráhagyás, nem bizonyítás.**

### 3.2 Szeparálósík-igazolás

**Tétel:** bármely egységvektor n és konvex P, O esetén `d(P, O) ≥ min_{j,k} n·(y_j − c_k)`, mert `|y − x| ≥ n·(y − x)`. A tétel n választásától függetlenül igaz.

**Jelöltek:** a szeparálótengely-teszt 15 iránya, mindkét előjellel:
- a lemez 3 tengelye (a mozgó radiális bázis oszlopai);
- a partnerdoboz 3 tengelye;
- ezek 9 normalizált keresztszorzata.

A párhuzamossá váló keresztszorzatokat (|n|² ≤ 10⁻¹²) kihagyja. A tengelyek csak szorossá teszik a korlátot: csúcs–lap és él–él érintkezésnél pontosak.

**Burkolás:** minden f = n(u)·(y_j − c_k(u)) függvényt 8 részdarabon a középérték-alak burkol, mindkét végpont körül: `f(u) ∈ f(u₀) + f'([u])·([u] − u₀)`.
- f(u₀) és f'([u]) intervallum-burok.
- Negatív deriváltburok egyszerűen csökkenti a korlátot; monotonitást ez sem feltételez.

**Mikor futtatja:** csak ha
- a Lipschitz-ág nem zár, **és**
- egy végponti hézag kisebb az út 1/16-ánál.

Ez költségszabály, a helyességet nem érinti.

**Ellenőrzés:** 600 véletlen állapot × az összes partnerdoboz.
- `korlát − pontos távolság` legfeljebb **0,0** (soha nem nagyobb a valódi távolságnál).
- Medián korlát/távolság arány 0,976; az esetek 24 %-ában a korlát 10⁻⁹-en belül pontos.

### 3.3 Érvényességi tartomány

**A bizonyítás feltételei:**
- a `config-v1.2` radiális kinematikája (három rögzített XY-ú Z-kocsi, test-rögzített sugarak);
- a lemez egyetlen merev doboz; a fej, a híd és a keret álló konvex dobozok (rögzített fej-XY);
- a két interpolációs szabály pontosan úgy, ahogy a `motion_transition.path` mintavételezi;
- ha egy osztó intervalluma tartalmazza a nullát (degenerált csuklósík, pólus közeli tan), `BoundError` keletkezik, és az átmenet **UNRESOLVED** marad. A teljes rácson ilyen nem fordult elő.

**Nem bizonyított, dokumentált feltevések:**
- a libm sin/cos/tan hibája ≤ 10⁻¹⁵;
- az ε = 10⁻⁹ mm ráhagyás elegendő a mintaértékek lebegőpontos hibájára.

**A korlát az egész érvényességi tartományra értelmezett**, nem csak a mért kontrollmintákra:
- minden él minden darabjára számolódik;
- a mérések (A fázis) csak ellenőrzik, nem helyettesítik.

### 3.4 Kinematikai igazolások – változatlan rendszer, intervallumos keresztellenőrzéssel

**A négyes rendszer megmaradt:** GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED.
- Csak a GEOMETRY_OK alapja új (V2). Ezt a `requalification.sqlite` meta tábla `geometry_basis` mezője rögzíti.

**Kinematika az adaptívan újraellenőrzött éleken:** a kód közvetlenül intervallum-burokkal számolja.
- Z1–Z3 burok 256 darabon, középérték-alakkal.
- A határt átlépő darabnál az FK-minta dönt.
- Teleszkópsugár: alsó burok > 10⁻⁹ mm.
- Dőlés: a nagyobbik végponti dőlés a felső korlát (POSE: lineáris; JOINT: affin gradiens, konvex norma).

**Végpontkorláttal zárt éleken:** a 02.7.6A tanúsított bitjei öröklődnek. Két keresztellenőrzés futott:
- **POSE azimut- és dőlésélek ACTUATOR_OK bitje:** az élalak intervallumos aktuátorburkával ellenőrizve. Meg nem erősített: **0**.
  - A régi alap 128 intervallum és egy 2×-es görbületi tényező volt, ami numerikus becslés.
- **MECHANICS_OK:** a teleszkópsugár igazolt alsó korlátja minden élalakon legalább 117,69 mm.

### 3.5 A bizonyítás lépései, tételszerűen

**Jelölések:**
- u ∈ [0, 1] a mozgás paramétere, és [uᵢ, uⱼ] egy finomítási intervallum.
- c_k(u) (k = 1…8) az asztaldoboz csúcsai a modell koordinátarendszerében.
- O_p a p-edik partnerdoboz; álló és konvex.
- r_p a p partner előírt hézaga (5 mm).
- d_p(u) = d(P(u), O_p).
- s_G(u) = min_{p∈G} d_p(u) − r_G, ahol G egy partnercsoport (fej, híd, keret) és r_G = max_{p∈G} r_p.

**L1 (merev elmozdulás).** Legyen T = T_u ∘ T_v⁻¹. Ekkor sup_{x∈P(v)} |Tx − x| = max_k |c_k(u) − c_k(v)|.
- *Indoklás:* x ↦ Tx − x affin, a norma konvex. Konvex függvény maximuma politópon csúcsban van, és a dobozt a csúcsai feszítik ki.

**L2 (Lipschitz).** |d_p(u) − d_p(v)| ≤ max_k |c_k(u) − c_k(v)|, és ugyanez igaz s_G-re.
- *Indoklás:* a távolság 1-Lipschitz a halmaz Hausdorff-elmozdulásában; ez L1 szerint a legnagyobb csúcselmozdulás. Lipschitz-függvények minimuma is Lipschitz.

**L3 (út).** Ha c_k abszolút folytonos, akkor
- A(u) := max_k |c_k(u) − c_k(uᵢ)| ≤ ∫_{uᵢ}^{u} max_k |c_k'|;
- B(u) := max_k |c_k(uⱼ) − c_k(u)| ≤ ∫_{u}^{uⱼ} max_k |c_k'|;
- tehát A(u) + B(u) ≤ L₂ := ∫_{uᵢ}^{uⱼ} max_k |c_k'| ≤ Σ_p V_p · |p ∩ [uᵢ, uⱼ]|.
- *Indoklás:* a FK sima, amíg a 3.3 osztói nem nullák, és ezt maga az intervallumszámítás ellenőrzi.

**T1 (Lipschitz-ág).** Minden u ∈ [uᵢ, uⱼ] esetén s_G(u) ≥ max(s_G(uᵢ) − A(u), s_G(uⱼ) − B(u)) ≥ (s_G(uᵢ) + s_G(uⱼ) − L₂)/2.
- A kód ebből a mintánkénti ε levonása után a min(·, s_G(uᵢ) − ε, s_G(uⱼ) − ε) értéket használja.

**L4 (szeparálás).** Bármely |n| = 1 esetén d(P, O) ≥ min_{j,k} n·(y_j − c_k).
- *Indoklás:* x ∈ P és y ∈ O esetén |y − x| ≥ n·(y − x). A lineáris függvény a két politópon csúcsban veszi fel szélsőértékét.

**T2 (szeparálóág).** Legyen f(u) = n(u)·(y_j − c_k(u)), és u₀ egy [a, b] darab bármelyik vége. Ekkor f(u) ∈ f(u₀) + f'([a, b])·(u − u₀) (középértéktétel).
- Ha F₀ ⊇ f(u₀) és D ⊇ f'([a, b]) intervallum-burkok, akkor min_{[a,b]} f ≥ max(F₀(a).lo + min(0, D.lo·h), F₀(b).lo − max(0, D.hi·h)).
- Így s_G(u) ≥ min_{darab} max_{n} min_{j,k}(…) − r_G − ε.

**T3 (burkok).** Ha minden alapműveletet egy ulp-pel kifelé kerekített végpontokkal számolunk, és a trigonometrikus eredményt 10⁻¹⁵-tel szélesítjük, a kapott intervallum tartalmazza a pontos valós értéket.
- Ennek feltétele, hogy a libm hibája ≤ 10⁻¹⁵ legyen; ez **feltevés**.
- Ugyanez igaz a deriváltintervallumra: előre irányuló deriválási szabályok, minden tényező intervallum.

**Következmény.**
- Egy intervallum **lezárt**, ha min_G max(T1, T2) ≥ −10⁻⁶ mm. Ekkor az egész intervallumon s(u) ≥ −10⁻⁶ mm.
- Egy átmenet akkor GEOMETRY_OK, ha minden intervalluma lezárt, és egyetlen minta sem sért.
- A NO_DETECTED_VIOLATION státuszhoz ezen felül ACTUATOR_OK, MECHANICS_OK és INTERPOLATION_CHECKED is kell.

### 3.6 A régi 1,05-ös tényező szerepe a V2-ben

**Döntési szerepe nincs.**
- A `CertifiedMotionChecker` saját `check()` metódussal felülírja a V1 döntési útját.
- A V2 döntési kódban az `arc_safety`, `interval_lower_bound` és `bound_factor` név egyszer sem fordul elő. Ezt a záróaudit gépi forrásellenőrzéssel igazolja (`audit.json → empirical_factor`), a vizsgált kód:
  - `CertifiedMotionChecker`, `group_lower_bound`, `travel_bound`, `speed_profile`, `SeparationContext`;
  - a script `endpoint_v2`, `_full_run`, `certify_edge` és `edge_kinematics` függvénye.
- A `test_bound_is_independent_of_the_empirical_factor` teszt mutatja, hogy `arc_safety` = 1,0 és 3,0 mellett az eredmény bitre azonos.

**Történeti konfigurációként megmarad:**
- `TransitionSettings.arc_safety = 1.05` a változatlan `motion_transition.py` része. A futás ujjlenyomatába a beállításokkal együtt bekerül, de csak V1-előzményként.
- A `meta.geometry_basis` mező `GEOM_BOUND_V1` leírásában is szerepel.
- A régi V1-korlát (`old_bound_lb`) csak összehasonlító oszlop az FXCB-ben.

## 4. A fokozatos ellenőrzés eredményei

| Fázis | Tartalom | Eredmény |
|---|---|---|
| verify | SHA-256, identitás, a v2 kódszótár bővíti a v1-et, a régi FXCB ép (7 029 060 sor) | sikeres |
| A – math | 3 000 FK-állapot a burkon belül; 20 000 intervallum-művelet pontos racionális értékkel ellenőrizve; 139 él × 1 024 FK-lépés; speciális állapotok; 600 szeparálási eset | sikeres |
| B – known | 95 eset × 2 szabály; 13 aktuátorzseb | 190/190; 13/13 |
| C – unresolved | 165 + 166 átmenet | 331/331 újraértékelve |
| D – control | 1 044 rétegzett él | 1 044 konzisztens |
| profiles | 26 208 élalak | 26 208 sikeres |
| E – full | 7 021 860 él | lásd 0. fejezet |
| store | `transitions_v2.fxcb` visszaolvasása | 7 021 860 sor; 600 szúrópróba-keresésből 0 eltérés |

**A fázis részletei (`math_checks` tábla):**
- **Sebességkorlát:**
  - a mért átlagos lépéssebesség legfeljebb 1,4·10⁻¹¹ mm/u-val haladja meg a korlátot;
  - a megengedett mérési hiba ennél sokkal nagyobb (7,9·10⁻⁸ mm/u): 2 · 1 024 · a burok szélessége, mert a mért sarkok maguk is lebegőpontosak;
  - a törött vonalas A+B mindenhol ≤ L₂.
- **Speciális állapotok:**
  - azimutmozgás 0°-os dőlésen: L₂ < 10⁻¹² (az asztal nem mozdul);
  - z-él: L₂ = 2,000000000002 mm (tiszta eltolás);
  - 29,5° → 30° élek is szerepeltek a mintában.

**D – rétegzett kontroll:** mindkét szabály, mind a hat pozíció, mindhárom tengely.
- **Rétegek:** 12 véletlen és 12 határközeli végpontkorlátos él, valamint 12 nem monoton él (`INTERIOR_DIP` vagy `ACT_NONMONOTONIC`).
- **Mit ellenőrzött:**
  - egyik V2-végpontzárt élen sem talált teljes adaptív mintavétel sértést;
  - egyetlen korábbi sértés sem tűnt el;
  - korábbi NDV-n nem lett új sértés.
- **Állapotváltozások:**
  - JOINT: 499 NDV→NDV, 5 CLEARANCE→CLEARANCE;
  - POSE: 536 NDV→NDV, 4 CLEARANCE→CLEARANCE.

## 5. A 165 + 166 feloldatlan átmenet előtte és utána

Átmenetenként a `requalification.sqlite → unresolved_review` tábla tárolja (331 sor):
- kezdő- és célállapot: azonosító, póz, motorértékek;
- fejpozíció és szabály;
- a régi státusz és jelölők;
- legkisebb számított hézag, igazolt alsó korlát, numerikus ráhagyás;
- legrosszabb köztes állapot (u, motorok, póz);
- módszer és indoklás.

A mintákat a `samples` tábla tárolja.

| Csoport | Darab | Előtte | Utána | Igazolt alsó korlát | Módszer | Minta (átl./max.) |
|---|---|---|---|---|---|---|
| JOINT, dőlés 0→0,5°, Z −5 mm (pozíciónként 33; C: 0) | 165 | UNRESOLVED (TIE, UNBOUNDED) | **NDV** | −1,0002·10⁻⁹ mm | szeparálósík | 6,0 / 16 |
| POSE, dőlés 0→0,5°, Z −5 mm | 165 | UNRESOLVED | **NDV** | −1,0015·10⁻⁹ … −1,0009·10⁻⁹ mm | szeparálósík | 6,0 / 16 |
| POSE, N, azimut 270→275°, 11,5°, 35 mm | 1 | UNRESOLVED (BUDGET, 336 minta) | **NDV** | **+1,11·10⁻⁶ mm** | szeparálósík (él–él) | 13 |

**Döntetlenről induló élek:**
- **A kiindulás:** a kezdőállapot hézaga 5 − 1,8·10⁻¹⁵ mm (sík fej–lemez lapérintkezés).
- **Miért nem zárt korábban:** a Lipschitz-korlát elvileg nem zárhat. Bármilyen elmozdulás levonódik a ~0 hézagból, akkor is, ha a mozgás távolít.
- **Mit bizonyít az új igazolás:** a lemez normálisa mentén a fejdoboz minden csúcsa és a lemez síkja közötti távolság a mozgás egészén nem csökken 5 − 10⁻⁹ mm alá.
  - Ennek oka, hogy a fej a lejtő süllyedő oldalán van: a normális menti távolság deriváltjának burka pozitív.
- **A −10⁻⁹-es korlát** az ε-ráhagyás: a mozgás 5 − 1,0·10⁻⁹ mm-nél közelebb nem kerül.
  - Ez a rendszerszintű 10⁻⁶ mm-es tűrésszabály (d ≥ 5 − 10⁻⁶) szerint megfelelő.
  - A szigorú d ≥ 5,000 nem igazolt; a kezdőállapot maga is döntetlen (`TIE` jelölés megmarad).

**N azimutél:**
- A legkisebb hézag (5,00014 mm) a lemez éle és a fejdoboz alsó éle között van (él–él érintkezés). Ezt sem a lemez normálisa, sem a fej tengelyei nem választják el pontosan.
- A lemez- és fejtengely keresztszorzata viszont pontos irány. 13 mintával zár, +1,1·10⁻⁶ mm igazolt tartalékkal.

**Nem kényszerített besorolás:**
- Egyik átmenet sem kapott státuszt egyedi döntéssel.
- Ha egy intervallum egyik igazolással sem zárt volna, az átmenet UNRESOLVED maradt volna. Ilyen a teljes rácson nem maradt.

## 6. Megőrzött hibás átmenetek

### 6.1 Hézagsértések (`CLEARANCE_VIOLATION`)

| Él (azimut, dőlés, Z) | Pozíció | JOINT_LINEAR legkisebb hézagtöbblet | POSE_LINEAR | Pár |
|---|---|---|---|---|
| 215→220°, 25°, 73 mm (43:50:48) | N, NW | **−0,682 mm**, u = 0,574 | −0,728 | híd |
| 290→295°, 28°, 85 mm (58:56:54) | N | −0,488 | −0,531 | fej |
| 270→275°, 26,5°, 79 mm (54:53:51) | NW | −0,202 | −0,155 | fej |
| 315→320°, 22,5°, 63 mm (63:45:43) | N, NE | −0,123 | −0,186 | híd |
| 265→270°, 26°, 77 mm (53:52:50) | NE | −0,122 | −0,076 | fej |
| 240→245°, 29°, 85 mm (48:58:54) | N | −0,074 | −0,098 | fej |
| 255°, 26→26,5°, 81 mm (51:52:52, dőlés) | N | −0,058 | −0,057 | fej |
| 285°, 26,5→27°, 83 mm (57:53:53, dőlés) | N | −0,038 | −0,036 | fej |
| 245→250°, 27,5°, 79 mm (49:55:53) | N | NDV | −0,026 | fej |
| 220→225°, 22,5°, 63 mm (44:45:43) | N, NW | NDV | −0,023 | híd |
| **Összesen** | | **10** | **13** | |

- Mindegyik a 02.7.5 résszondájának ismert éle.
- A V2 legkisebb értékei 0,001 mm-en belül egyeznek a 02.7.6A értékeivel. A mintapontok száma eltérhet, mert a finomítás más korláttal fut.
- A sértést maga a minta igazolja (`SAMPLE_VIOLATION`), korláttól függetlenül.

### 6.2 Aktuátorhatár-sértések (POSE_LINEAR, 13 átmenet)

| Él | Aktuátor | Régi érték (u) | V2 intervallum-burok a zsebben | FK-minta | JOINT_LINEAR burok minimuma | Pozíciók |
|---|---|---|---|---|---|---|
| 40→45°, 18°, 85 mm | Z1 | 6,98692 (0,461) | [6,98687; 6,98697], u ∈ [0,457; 0,461] | OUT_OF_LIMITS | 7,0763 | C, N, NE, NW, SE, SW |
| 270→275°, 13,5°, 25 mm | Z3 | 6,97517 (0,602) | [6,97515; 6,97518], u ∈ [0,602; 0,605] | OUT_OF_LIMITS | 7,0016 | C, SE, SW |
| 270→275°, 26,5°, 75 mm | Z3 | 6,99652 (0,359) | [6,99646; 6,99658], u ∈ [0,355; 0,359] | OUT_OF_LIMITS | 7,0643 | C, NE, SE, SW |

**A zsebek ellenőrzése (`pocket_regression` tábla, 13/13):**
- **POSE_LINEAR alatt:** a burok felső vége a 7 mm-es határ alatt van, tehát a sértés **bizonyított**; az FK-minta is határon kívüli.
- **JOINT_LINEAR alatt:** ugyanazon az élen a burok alsó vége a határ felett van, és nincs sértés.
- **Egyik sem lett NDV.**

**Függetlenség:** a geometriai és a kinematikai besorolás független maradt.
- A 13 élből 11-nél a geometriai V2 státusz NDV, a végső státusz ACTUATOR_LIMIT.
- A maradék 2-nél (NE és SW, adaptív él) a geometriai mintavétel maga is zsebbe eső mintát talált; a mintakód ott `ACTUATOR_LIMIT`.

### 6.3 Döntetlenek, G3 és résszonda

- 73/73 numerikus döntetlen: CLEARANCE_VIOLATION és TIE, mindkét szabállyal.
- 8/8 G3-átmenet: CLEARANCE_VIOLATION.
- 14/14 résszonda-eset:
  - JOINT: 10 CLEARANCE és 4 NDV;
  - POSE: 13 CLEARANCE és 1 ACTUATOR_LIMIT.
- Mind egyezik a 02.7.6A esetstátuszával (`case_results`).

## 7. Adatkimenet

**Könyvtár:** `headless_results/task_02_07_06a_1/c69fab729cff2435e904/mtq-955a72e14e1052aa4f2c/`

| Fájl | Méret | SHA-256 | Tartalom |
|---|---|---|---|
| `transitions_v2.fxcb` | 41,5 MB | `56290c123b3d926f` | mind a 7 021 860 él V2-eredménye, LOG-CODE-01 formátumban, kódszótár v2 |
| `requalification.sqlite` | 22,3 MB | `fdaa70484e6bdf1d` | meta, fázisok, kódok, élalakok, adaptív V2 részletek, 331 UNRESOLVED-áttekintés, esetek, zsebek, kontroll, változások, minták |
| `requalification_summary.json` | 15 KB | – | összesítés |

> **Záróaudit (12. fejezet):** az eredeti `requalification_summary.json` a `requalification.sqlite` hash-ét még a `report` fázis saját utolsó commitja előtt rögzítette (`22cef57e…`). A fájl tényleges értéke `fdaa7048…`. Az ellenőrzött végleges értékek a 12. fejezetben és az export manifestjében vannak.

**A `transitions_v2.fxcb` oszlopai:** kulcs (run_key, tengely, ia, it, iz), kezdő- és célállapot, V2 státusz és jelölők, V2 geometriai státusz és jelölők, `geo_method`, `reason`, igazolt korlát, sarokút, valamint a régi státusz, jelölők, geometriai státusz, korlát és eredet.
- **Visszakeresés:** kulcs szerint, pl. `lookup('grid_transitions_v2', (44, 0, 54, 23, 29))`, kb. 140 µs.
- **Részletek:** a nem végponttal igazolt éleknél a `requalification.sqlite` `edge_results` tábla ugyanazzal a kulccsal.
- **`run_key`:** azonos a 02.7.6A `runs` táblájával, így a régi adatbázis közvetlenül csatolható.

**Kódszótár v2** (`core/logcode/codebook.py`, csak hozzáfűzés; a v1 összes kódja változatlan):
- **Új jelzőbitek** a `t0276a.flag` névtérben: `32768 SEPARATION_CERTIFICATE`, `65536 GEOM_V1_ONLY`.
- **Új névterek:**
  - `t02761.geo_method` (4700): NONE, ENDPOINT_SPEED_V2, ADAPTIVE_SPEED_V2, ADAPTIVE_SEPARATION_V2, SAMPLE_VIOLATION;
  - `t02761.reason` (4800);
  - `t02761.stratum` (4900).
- **Bővítés-ellenőrzés:** `Codebook.extends` igaz a régi FXCB-be mentett v1-re.
- **Jövőbeli bitek:** az ismeretlen 20-as bit továbbra is `UNKNOWN_BIT_20`.

**Módszerek megoszlása:**

| | ENDPOINT_SPEED_V2 | ADAPTIVE_SPEED_V2 | ADAPTIVE_SEPARATION_V2 | SAMPLE_VIOLATION |
|---|---|---|---|---|
| JOINT_LINEAR | 3 499 248 | 10 965 | 707 | 10 |
| POSE_LINEAR | 3 499 248 | 10 950 | 717 | 15 |

**Végpontkorlátos élek:**
- A legkisebb V2 alsó korlát −4,2·10⁻⁹ mm (JOINT) és −1,0·10⁻⁹ mm (POSE). Ezek a döntetlen csomópontba futó z-élek, a V1-ben is így zártak.
- A V2 korlát mediánja 0,051 mm-rel nagyobb a V1-énél. Ennek oka a csoportonkénti korlát és a kisebb L.

**Nem írt fájlok:** a régi `transitions.sqlite`, `transitions.fxcb` és `validation.sqlite` nem íródott. SHA-256-tuk a futás után is a kiinduló értékkel egyezik.

## 8. Teljesítmény és memória

4 dolgozófolyamat, MacBook Pro (Darwin 21.6).

| Fázis | Falióra | Megjegyzés |
|---|---|---|
| verify | 4 s | hash-ek: 557 MB + 67 MB + 292 MB |
| A – math | 1 076 s | ebből 139 él × 1 025 FK-minta és 600 × 15 szeparálás |
| B – known | 24 s | 190 eset és 13 zseb |
| C – unresolved | 45 s | 331 él |
| profiles | 469 s (1 680 CPU-s) | 26 208 élalak, egyenként kb. 64 ms CPU (sebesség-, aktuátor- és sugárburok) |
| D – control | 73 s | 1 044 él |
| E – full | 924 s (kb. 2 860 CPU-s) | 2 × 3 499 248 végponti újraminősítés vektorosan (pozíciónként 25–40 s), valamint 2 × 11 682 adaptív él |
| store | 221 s | 7 021 860 sor FXCB-be írása és visszaellenőrzése |
| report | 11 s | – |

**Adaptív V2:**
- átlag 5,6 minta élenként (V1: 7,0);
- JOINT legfeljebb 256, POSE legfeljebb 100 minta;
- átlag 0,12–0,14 s CPU élenként (geometria és intervallumos kinematika);
- szeparálás kb. 6 % az adaptív élek között.

**Memória:** csúcs a fő folyamatban 601 MB (egy pozíció csomópont- és éltömbjei), a dolgozókban kb. 36 MB.

**Köztes fájlok:** a pozíciónkénti végponttömbök (12 × 75–84 MB `.npy`) a sikeres FXCB-ellenőrzés után törlődnek; minden soruk az FXCB-ben van.

**Megszakítás:** SIGINT/SIGTERM esetén a fázis a jelenlegi köteg után 130-as kóddal kilép.
- A `progress` tábla pozíciónként rögzíti a kész lépéseket.
- Az adaptív élek tárolt eredménye újrafuttatáskor átugródik.

## 9. Tesztek

### 9.1 Végső regresszió – a végleges, változatlan forrásállapoton

**Futtatás:** `scripts/task_02_07_06a_1_export.py tests`.
- Minden csoport külön folyamat: `run_tests.py --suite X`.
- Minden csoportnak saját naplója és saját kilépési kódja van.
- A forrásfa-kivonat a futás előtt és után: `632b8290a19f6236…` (109 `.py` fájl), változatlan.
- Gépi összesítés: `headless_results/task_02_07_06a_1/final_tests/test_exit_codes.json`.

| Csoport | Alapállapot (a feladat előtt) | Végső futás | Kilépési kód | Napló |
|---|---|---|---|---|
| pipeline | 104 | **116** (+6 `test_requalify_study.py`, +6 `test_requalify_export.py`) | **0** | `final_tests/tests_pipeline.log` |
| machine | 272 | **282** (+10 `test_motion_bound.py`) | **0** | `final_tests/tests_machine.log` |
| learning | 74 | 74 | **0** | `final_tests/tests_learning.log` |
| render | 6 | 6 | **0** | `final_tests/tests_render.log` |
| gui | 26 | 26 | **0** | `final_tests/tests_gui.log` |

Sikertelen, kihagyott vagy blokkolt teszt: nincs.

### 9.2 A korábbi pipeline-hiba oka és javítása

- **Mi történt:** az első teljes futásban (`tests_final.log`) a pipeline csoport 1 hibát adott: `tests/test_logcode.py → test_meanings_equal_the_engine_constants`.
- **Ok:**
  - A teszt a `t0276a.flag` névtér összes ≥ 1024 bitjét a 02.7.6A `CERT_FLAGS` szótárral (1024…16384) vetette össze.
  - A kódszótár v2 két új bitet fűzött hozzá: 32768 `SEPARATION_CERTIFICATE` és 65536 `GEOM_V1_ONLY`.
  - Ezek a régi tesztfeltevés szerint ismeretlen többletnek számítottak.
  - Kódjelentés nem változott, a hibát a teszt túl tág tartománya okozta.
- **Javítás:**
  - a tanúsítványbitek összevetése most az 1024 ≤ bit < 32768 tartományra szól;
  - egy új állítás ellenőrzi, hogy a ≥ 32768 bitek pontosan a `motion_bound.FLAGS_V2` szótárral egyeznek.
- **Igazolás:**
  - a javítás után a pipeline csoport külön futtatva 110/110 OK volt (`tests_final_pipeline.log`);
  - a végső futásban 116/116 OK, 0-s kilépési kóddal.
- **Nem végleges futások** (az `aborted_runs/` könyvtárban, nem számítanak bele az eredménybe):
  - Egy futás (pipeline 114/114 OK) le lett állítva, mert a ChatGPT-csomag miatt a forrás még változott.
  - Egy teljes futás (0-s kódok, 115 pipeline-teszt) után az export hibát talált a saját forrásellenőrzésében:
    - a JSON-ból visszaolvasott kivonat lista volt, a frissen számolt tuple, ezért mindig eltérést jelzett;
    - javítás: listaként vet össze; új teszt: `test_source_digest_survives_a_json_round_trip`;
    - a javítás forrásmódosítás, ezért a végső futás megismétlődött.

**Új tesztek:**
- **`core/machine/test_motion_bound.py` (10):**
  - az intervallum-alapműveletek tartalmazzák a pontos racionális értéket;
  - a trigonometrikus burok helyes, nullát tartalmazó osztónál hiba keletkezik;
  - a FK-burok tartalmazza a lebegőpontos FK-t;
  - a sebességkorlát minden mért lépéssebességnél nagyobb, és A+B ≤ L₂;
  - speciális állapotok: 0°-os azimutél, z-eltolás, 30° közelében;
  - a szeparálás sosem nagyobb a pontos távolságnál;
  - a döntetlenről induló él szeparálással zár, TIE jelöléssel;
  - az N budget-él zár, a NW résél továbbra is sért;
  - az NE aktuátorzseb POSE alatt bizonyított, JOINT alatt nincs;
  - az eredmény független a régi `arc_safety` értékétől, és nincs SAFE státusz.
- **`tests/test_requalify_study.py` (6):**
  - a négyes igazolás kombinálása;
  - a tanúsítványbitek;
  - az ok- és módszerkódok;
  - a kódszótár v2 csak hozzáfűzés;
  - a vektoros végpontkorlát egyezik a képlettel, és a motormaradék nyitva hagyja az élt;
  - a régi adatbázis csak olvasható.
- **`tests/test_requalify_export.py` (6, záróaudit):**
  - a késői commit előtti hash bitre visszaállítható;
  - a pillanatkép lezárt és soronként azonos;
  - a hátramaradt journal nem minősül lezártnak;
  - a manifest észleli a módosított, hiányzó és nem listázott fájlt;
  - a V2 döntési kód nem használja az 1,05-öt;
  - a forrásfa-kivonat JSON-körút után is egyezik;
  - a rácsindexekből helyes póz számolódik a ChatGPT-csomaghoz.

## 10. Módosított és új fájlok

| Fájl | Állapot | SHA-256 |
|---|---|---|
| `versions/v2.0.11/source/core/machine/motion_bound.py` | új – GEOM_BOUND_V2, intervallumaritmetika, `CertifiedMotionChecker` | `a786321d551154dd24f707b1d0254265ca858ddb37b937e460b8daff94518d39` |
| `versions/v2.0.11/source/core/machine/test_motion_bound.py` | új, 10 teszt (machine) | `9a05aa49e2bd603812981a54d86904e10ec57f036a72a7ca3efc593412b20af2` |
| `versions/v2.0.11/source/core/logcode/codebook.py` | bővítve v1 → v2 (csak hozzáfűzés) | `678e202c58b405bd3986e809b5ce5349c3332e53ec6bdd1d9bb2458de7431c03` |
| `scripts/task_02_07_06a_1_requalify.py` | új – fázisok verify…report; záróaudit után: a `report` fázis commit+lezárás után hash-el | `2ed9bfe9f1ba650dec25750a19da3dcac113ac6517dbdbbbfbc6f7cbe6a1aea0` |
| `scripts/task_02_07_06a_1_export.py` | új – végső tesztfutás, záróaudit, pillanatkép, ChatGPT-csomag, archívum | `c883015492f3462c2485b667af611c7e500f94c86fcec43a19f3bb84ee941ef4` |
| `tests/test_requalify_study.py` | új, 6 teszt (pipeline) | `01e74604156a9e5801479f2e02f7073b0281ebfb5950d5686759cd6960074db0` |
| `tests/test_requalify_export.py` | új, 6 teszt (pipeline) | `d191c559dadbf4be68b929afa26bf60d35514e5d1b2abd975ce78eccfc98bab0` |
| `tests/test_logcode.py` | 1 teszt pontosítva (v2 jelzőbitek) | `2fdb1fa7be369360c0a2bb63c3efdf6e4d3ca84dd99d165628e246d049ad9363` |
| `versions/v2.0.11/source/core/machine/motion_transition.py` | változatlan (V1, történeti) | `d2b8e1512b2d61ca2e45121e9c3c408e19cfc1f9469e069af67e8ccddb8bd45c` |
| `versions/v2.0.11/source/core/machine/radial_geometry.py` | változatlan (a bizonyítás által tükrözött FK) | `ee9f328938f96b2a7864ce008b66f4aaf53f7022bfe03e4f8c83c6c2288980ca` |
| `versions/v2.0.11/source/core/machine/kinematics.py` | változatlan | `f5ff9a20fcb7a8e92ea6d60424a51c45fa487be222145c38b79891e5b39abe65` |
| `TASK-02_07_06A_1_REPORT.md` | új | – (a jelentés maga; hash-e az export manifestjében) |

**A korlát modul-hash-e:**
- a `motion_bound.module_sha256()` értéke beépül a futásazonosítóba (`mtq-955a72e14e1052aa4f2c`);
- a régi `motion_transition.module_sha256()` változatlan, így a 02.7.6A futásazonosító is érvényes.

**Változatlan maradt:**
- a gépgeometria, a kinematika, a v1.2 gépprofil, az aktuátorhatárok és a két interpolációs szabály;
- a gépvezérlés (`klipper.py`);
- a `motion_transition.py`, `boundary_search.py` és `head_position_search.py`.

**A munka során:**
- genetikus optimalizálás nem indult;
- Git-commit nem készült.

## 11. A TASK-02.7.6B-hez szükséges korlátok és interfészek

1. **Mozgó fej és híd.** A 02.7.6B-ben a partnerdobozok is mozognak.
   - A Lipschitz-ágban a relatív elmozdulás kell: `L ≥ ∫ (max_k|c_k'| + max_j|y_j'|)`.
   - A szeparálásban `y_j(u)` is dual szám lesz.
   - Mindkettő ugyanazzal az intervallumos géppel számolható: a `PathSpec` kap egy fej-XY pályát, és a `SeparationContext` mozgó partnersarkokat.
2. **Az élalak-invariancia megszűnik.**
   - Az asztal sebességprofilja továbbra is z- és pozíciófüggetlen, a fej–asztal relatív mozgás viszont nem.
   - Ezért a végponti újraminősítés csak a fejmozgás nélküli részre használható. A többi élre élenkénti profil kell (kb. 20 ms).
3. **Interfészek** (`motion_bound`):
   - `BedModel.from_checker`, `PathSpec`, `path_spec`;
   - `plate_frame` / `path_state` / `corners` (intervallum-dual póz, motorok, sugarak);
   - `speed_profile` / `travel_bound` (igazolt út);
   - `kinematic_enclosure` (aktuátor- és teleszkópburok);
   - `SeparationContext` / `separation_lower_bound`;
   - `CertifiedMotionChecker.check` (V2 státusz, `bound_version`, `travel_mm`, `separation_intervals`).
4. **Pontosan 5,000 mm-es állapotok.** Ezek a 10⁻⁶ mm-es tűrésszabály miatt megfelelők, de fizikai tartalékuk nincs. A slicer és a 02.7.6B kerülje őket, vagy kapjanak üzemi ráhagyást.
5. **Ugyanaz a szabály mindenhol.** A slicernek és a vezérlőnek ugyanazt az interpolációs szabályt kell használnia, amellyel az igazolás futott. POSE_LINEAR-lépésekre bontva a 13 aktuátorzseb valós.
6. **Nyitott feltevések** (a teljes igazoláshoz):
   - a libm trigonometria pontossága (10⁻¹⁵);
   - az ε = 10⁻⁹ mm ráhagyás a mintaértékekre.

   Mindkettő kiváltható lenne helyesen kerekített (pl. MPFR-alapú) kiértékeléssel.
7. **A fizikai minősítés továbbra is NOT_QUALIFIED.** A vázoszlopok, a Z-kocsik és a teleszkópok geometriája hiányzik vagy ki van zárva.

## 12. Záróaudit és végleges export

Ez a fejezet a `mtq-955a72e14e1052aa4f2c` futás lezárását írja le. A számítás nem futott újra; a futáskönyvtárban semmi sem íródott.

### 12.1 Az SHA-256 eltérés oka

| | Érték |
|---|---|
| A `requalification.sqlite` tényleges SHA-256-ja | `fdaa70484e6bdf1dac3cf1dc1b9a790140dd58688c40d1a8c3bc7c400e08fad4` |
| A `requalification_summary.json` által rögzített érték | `22cef57e27b0ededaec54de149b5c055667c89771881d492064cdf876910a634` |

**Ok:**
- A `report` fázis előbb kiszámolta a fájlok hash-ét és megírta az összesítőt, **utána** rögzítette a `progress` táblában a saját `report` sorát (`self.mark`).
- Ez a commit:
  - megnövelte a fejléc fájlváltozás-számlálóját (4090 → 4091);
  - módosított két lapot: a `progress` levéllapját (3938) és indexét (5).
- A fájlméret (22 343 680 bájt) és a módosítási idő másodpercre azonos maradt, ezért az eltérés nem volt szembetűnő.

**Bizonyíték (bitre pontos rekonstrukció):** egy másolaton a futás állapotából
- törölve a `report` sort,
- visszaállítva a számlálót 4090-re,
- kinullázva a két érintett lap fel nem osztott területét (ahogy a beszúrás előtt volt),

a kapott SHA-256 **pontosan** `22cef57e…0a634` lett.
- Más írás tehát nem történt az összesítő óta.
- Nem volt félbemaradt tranzakció, és adatvesztés sincs.
- A rekonstrukció módszerét a `test_rebuild_reproduces_the_hash_before_a_late_commit` teszt is ellenőrzi.

**Lezártság:**
- `journal_mode = delete`;
- nincs `-journal`, `-wal` vagy `-shm` fájl;
- `PRAGMA integrity_check = ok`;
- a fejléc változásszámlálója egyezik a „version-valid-for” mezővel;
- a fájlt egyetlen folyamat sem tartja nyitva;
- az export előtt és után a hash-e azonos.

**Javítás:**
- **Script:** a `phase_report` most előbb commitol és lezárja a kapcsolatot, csak utána számol hash-t (`files_hashed_after_final_commit`).
- **A futás saját összesítője:** szándékosan változatlan, történeti állomány.
- **Az exportban:**
  - helyesbített összesítő: `data/requalification_summary.json`, a pillanatkép valódi hash-ével és a `report` fázissal;
  - mellette a változatlan eredeti: `requalification_summary.original.json`.

### 12.2 Lezárt pillanatkép

- **Hogyan készül:** az SQLite online backup API-val, csak olvasható forráskapcsolatból.
  - A pillanatkép `journal_mode = delete` módú, `integrity_check = ok`, írásvédett (0444).
- **Ellenőrzés:** minden tábla sorszáma és soronkénti SHA-256-ja, valamint a séma megegyezik a forráséval (`audit.json → snapshot.tables_equal`).
- **Hash:** a pillanatkép hash-e eltérhet a futás fájljáétól, mert a backup új fájlfejlécet ír. Ezért a pillanatkép saját, újraszámolt hash-e szerepel a manifestben és a helyesbített összesítőben.
- **Változatlan:** az FXCB bitre azonos a futás fájljával (`56290c123b3d926f…`).

### 12.3 Az eredmények ellenőrzése az exportból

**Pillanatkép és FXCB (`audit.json → results`):**
- `unresolved_review`: 331 rekord (JOINT 165, POSE 166).
  - Mindegyik NDV, a geometriai státusz is NDV.
  - Mindegyikben benne van a négy tanúsítványbit, és egyikben sincs KINEMATIC_UNCHECKED.
- Az FXCB-ben pontosan ez a 331 él volt korábban UNRESOLVED, és mind a 331 most NDV.
- JOINT_LINEAR: 10 CLEARANCE_VIOLATION, 0 ACTUATOR_LIMIT, 0 UNRESOLVED.
- POSE_LINEAR: 13 CLEARANCE_VIOLATION, 13 ACTUATOR_LIMIT, 0 UNRESOLVED.
- A sértő élek kulcshalmaza azonos a 02.7.6A-belivel, mindkét státuszra.

**Az 1,05-ös tényező:** `audit.json → empirical_factor`.
- A tiltott nevek egyike sem fordul elő a V2 döntési kódban.
- A `check()` felül van írva.
- `TransitionSettings.arc_safety = 1.05` csak történeti beállítás.

### 12.4 A futás óta módosított scriptrészek

A `scripts/task_02_07_06a_1_requalify.py` hash-e a futás óta megváltozott (`2ed9bfe9…`). A változások:
- a `store` fázis visszaolvasó összevetése (a `lookup` tuple-t ad);
- a köztes `.npy` fájlok törlése a sikeres FXCB-ellenőrzés után;
- a `report` fázis sorrendje.

**A döntési függvények** (`combine`, `cert_flags`, `certify_edge`, `edge_kinematics`, `endpoint_v2`, `_full_run`) és a `motion_bound.py` (a futásazonosítóba épülő modul-hash) **nem változtak**.

### 12.5 Végleges export

**Könyvtár:** `headless_results/task_02_07_06a_1/final_export/mtq-955a72e14e1052aa4f2c_<UTC>/`. Új könyvtár, semmi korábbi nem íródik felül. Tartalma:

| Elem | Tartalom |
|---|---|
| `bundle/data/` | SQLite-pillanatkép, `transitions_v2.fxcb`, helyesbített és eredeti összesítő |
| `bundle/source/` | a bizonyítás forrásai: `motion_bound.py`, `motion_transition.py`, `radial_geometry.py`, `kinematics.py`, `codebook.py`, `blockstore.py`, `task_02_07_06a_1_requalify.py`, `task_02_07_06a_1_export.py` |
| `bundle/tests/` | a releváns egységtesztek: `test_motion_bound.py`, `test_motion_transition.py`, `test_requalify_study.py`, `test_requalify_export.py`, `test_logcode.py` |
| `bundle/logs/` | alapállapot, első teljes futás a pipeline-hibával, javító futás, a fázisok naplói, végső csoportonkénti naplók és `test_exit_codes.json` |
| `bundle/chatgpt/` | dekódolt, önmagát leíró kivonat nyelvi modellnek: `README_CHATGPT.md`, `results_summary.json`, CSV-k nevekkel (sértések, a 331, zsebek, esetek, kontroll, élalakok, pozíciónkénti státuszok), `codebook.json` |
| `bundle/` | `TASK-02_07_06A_1_REPORT.md`, `audit.json`, `manifest.json` (minden fájl tényleges SHA-256-ja és mérete) |
| `TASK-02_07_06A_1_export_….tar.gz` + `.sha256` | a teljes `bundle/` |
| `TASK-02_07_06A_1_chatgpt.zip` + `.sha256` | önállóan feltölthető ChatGPT-csomag, saját manifesttel |
| `EXPORT_VERIFICATION.json` | ellenőrzés: az archívumot újra kibontva minden fájl hash-e egyezik a manifesttel, nincs hiányzó vagy nem listázott fájl; ugyanez a ChatGPT-zipre |

**PASS-feltétel** (`EXPORT_VERIFICATION.json → passed`): sikeres audit, a manifest és a kibontott archívum egyezik, és minden végső tesztcsoport kilépési kódja 0.

### 12.6 Rövid záróaudit forráskóddal (a TASK-02.7.6B előtt)

**Miért kellett:** a 12.5 exportjának ChatGPT-zipje nem tartalmazta a jelentést és a forrásokat. A fő archívum 8 forrásfájlja pedig nem fedte le a bizonyítás teljes futásidejű függőségét. Ezért készült egy külön, önállóan átadható csomag:
- **Csomag:** `headless_results/task_02_07_06a_1/closing_audit/<UTC>/TASK-02_07_06A_1_closing_audit.zip`.
- **Tartalma:**
  - az önálló matematikai zárójelentés: `TASK-02_07_06A_1_MATH_PROOF.md`;
  - a rövid záróaudit: `TASK-02_07_06A_1_CLOSING_AUDIT.md`;
  - a bizonyítás és az újraminősítés **teljes futásidejű forrása** (29 modul és script, a profil JSON, 6 tesztfájl) az eredeti útvonalakon;
  - a gépkonstansok és a bizonyítékok.

**Ellenőrzés:**
- A csomagot a repótól függetlenül kibontva a bizonyítási egységtesztek ott is lefutnak (`CLOSING_AUDIT_VERIFICATION.json`).
- A végső regresszió a végleges forráson újra lefutott, ezúttal a záróaudit-scripttel és annak tesztjével együtt.
