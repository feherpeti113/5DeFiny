# TASK-02.7.6A.1 – Matematikai zárójelentés: a GEOM_BOUND_V2 geometriai korlát

- **Projekt:** FiveAxis Slicer v2.0.11
- **Gépprofil:** `config-v1.2`, gépazonosító `c69fab729cff2435e904`
- **Futás:** `mtq-955a72e14e1052aa4f2c`
- **Korlátverzió:** `GEOM_BOUND_V2`
- **Minősítés:** NOT_QUALIFIED (csak a modellezett gépre)

Ez a dokumentum önállóan olvasható: a modell, az állítások, a bizonyítások, a numerikus ráhagyások és az érvényességi tartomány. A forrásfüggvények megfeleltetése a 12. fejezetben van, a tényleges gépkonstansok a csomag `constants/bed_model.json` fájljában.

**Jelölés:**
- B = bizonyított állítás (a modellen, valós aritmetikában);
- F = dokumentált feltevés, nem bizonyított;
- E = empirikus ellenőrzés, nem bizonyítás.

---

## 1. A modell

**M1 – Kocsicsuklók.** Három Z-kocsi rögzített XY-ponton áll:
- P₁ = (0, 0), P₂ = (400, 0), P₃ = (200, 360) mm.
- Az aktuátorértékek m = (m₁, m₂, m₃): lefelé pozitívak, mm-ben.
- A csuklók: J_i = (P_i, −m_i).
- A lökettartomány: 7 ≤ m_i ≤ 300 mm.

**M2 – Radiális póz** (`radial_geometry.solve_radial_pose`). A lemez a J₁J₂J₃ síkban fekszik.
- A test-rögzített egységsugarak r_i (szögek: −135°, −47,86°, 93,81°).
- A testorigó O az a síkbeli pont, amelyből J_i az r_i sugáron, pozitív ρ_i távolságra látszik.
- A testbázis: R = [x', y', n].
  - n: a sík felfelé mutató egységnormálisa.
  - x', y': úgy forgatva, hogy J₁ − O az r₁ irányba essen.
- A megoldás az O-ra (két kör második metszéspontjaként) és R-re egyértelmű, ha:
  - a sugarak körülfogják az origót (a kód ellenőrzi);
  - és a 3. fejezet osztói nem nullák.

**M3 – Lemezdoboz.** A lemez egyetlen merev doboz (400 × 400 × 5 mm) a radiális keretben.
- A sarkai q_k (k = 1…8), a referenciapont q_ref = (0, 0, 20).
- Világbeli sarkok: c_k = O + R q_k.

**M4 – Partnerek.** Fejburkolat, fűtőblokk, híd és 12 vázdoboz: mind rögzített, konvex téglatest (O_p), előírt hézaggal r_p = 5 mm.
- A fej XY-helyzete egy mozgás alatt rögzített; hat pozíció van.

**M5 – Interpolációs szabályok** egy rácsélre, u ∈ [0, 1]:
- **JOINT_LINEAR:** m(u) = m⁰ + u·Δm (a vezérlő által végrehajtott mozgás).
- **POSE_LINEAR:**
  - az azimut a(u), a dőlés t(u) és a Z(u) lineáris (az azimut a rövidebb íven);
  - m(u) = IK(a, t, Z);
  - IK: az eltolások o_i = tan t · ((P_i − P̄)·(cos a, sin a)), majd egy közös eltolás, amely a referenciapontot Z-re teszi.

**M6 – Követelmény.** s(u) := min_p (d(P(u), O_p) − r_p) ≥ −τ minden u-ra.
- Itt τ = 10⁻⁶ mm (a regiszter tűrése), P(u) a lemezdoboz.
- „Sértés”: egy minta s < −τ.
- „Megfelelés” (GEOMETRY_OK): s(u) ≥ −τ **minden** u ∈ [0, 1] esetén, bizonyítottan.

---

## 2. Merev elmozdulás és Lipschitz-tulajdonság

**L1 (B).** Legyen T(x) = Ax + b egy merev mozgás és D egy doboz a c_k csúcsokkal. Ekkor sup_{x∈D} |T(x) − x| = max_k |T(c_k) − c_k|.

*Bizonyítás:*
- g(x) = |(A − I)x + b| affin leképezés normája, ezért konvex.
- Konvex függvény maximuma egy politópon valamelyik csúcsban van.
- A doboz a csúcsainak konvex burka. ∎

**L2 (B).** Legyen O konvex, D, D' = T(D) dobozok, és δ = max_k |T(c_k) − c_k|. Ekkor |d(D', O) − d(D, O)| ≤ δ.

*Bizonyítás:*
- Legyen x ∈ D és y ∈ O a d(D, O)-t elérő pár.
- Ekkor T(x) ∈ D', és d(D', O) ≤ |T(x) − y| ≤ |T(x) − x| + |x − y| ≤ δ + d(D, O) (L1).
- Fordítva ugyanígy, T⁻¹-gyel; T⁻¹ elmozdulása ugyanazokon a csúcsokon ugyanakkora. ∎

**Következmény.** Partnercsoportokra s_G = min_{p∈G} d_p − r_G, ahol r_G = max_{p∈G} r_p. Ekkor s ≥ min_G s_G, és minden s_G 1-Lipschitz a legnagyobb csúcselmozdulásban (Lipschitz-függvények minimuma Lipschitz).

---

## 3. Sarokút és a Lipschitz-korlát

**L3 (B).** Legyen c_k abszolút folytonos [uᵢ, uⱼ]-n. Ha u ∈ [uᵢ, uⱼ], és
- A(u) = max_k |c_k(u) − c_k(uᵢ)|,
- B(u) = max_k |c_k(uⱼ) − c_k(u)|,

akkor A(u) + B(u) ≤ L := ∫_{uᵢ}^{uⱼ} max_k |c_k'(σ)| dσ.

*Bizonyítás:*
- |c_k(u) − c_k(uᵢ)| ≤ ∫_{uᵢ}^{u} |c_k'| ≤ ∫_{uᵢ}^{u} max_k|c_k'|; maximumot véve A(u) ≤ ∫_{uᵢ}^{u} max_k|c_k'|.
- Hasonlóan B(u) ≤ ∫_{u}^{uⱼ} max_k|c_k'|.
- Összeadva kapjuk az állítást. ∎

**T1 (B, Lipschitz-ág).** Minden u ∈ [uᵢ, uⱼ] és G csoport esetén s_G(u) ≥ ½(s_G(uᵢ) + s_G(uⱼ) − L).

*Bizonyítás:*
- L2 szerint s_G(u) ≥ s_G(uᵢ) − A(u) és s_G(u) ≥ s_G(uⱼ) − B(u).
- A két becslés maximuma legalább az átlaguk, és L3 szerint A + B ≤ L. ∎

**Megjegyzések:**
- A tétel sem a hézag, sem az elmozdulás monotonitását nem feltételezi.
- Belső minimumra és visszaforduló sarokpályára is érvényes.

**A V1 hiányossága:** az L ≤ 1,05 · max_k |c_k(uⱼ) − c_k(uᵢ)| becslés nem bizonyított.
- Ívhossz és húr különbözik.
- A és B más-más saroknál lehet maximális.
- A sarok vissza is fordulhat.
- Az 1,05 csak mérés volt (E).

**Darabonkénti sebességkorlát.** Ha V_p ≥ sup_{u∈p} max_k |c_k'(u)| a [0, 1] 256 egyenlő darabjára, akkor L ≤ Σ_p V_p · |p ∩ [uᵢ, uⱼ]|.
- A kód ezt a sebességkorlát szerinti utat (L₂) felfelé kerekítve, 10⁻¹² relatív ráhagyással használja.

---

## 4. A sebességkorlát V_p számítása – intervallumaritmetika

**L4 (B, befoglalási izotonitás).** Egy elemi kifejezés természetes intervallumkiterjesztése tartalmazza a kifejezés értékkészletét az argumentumintervallumokon.
- Ez igaz minden olyan összetételre, amelyben az osztó intervalluma nem tartalmazza a nullát, és a gyök argumentuma nemnegatív.
- *Indoklás:* indukció a kifejezésfa szerint (klasszikus eredmény, Moore).

**L5 (B, kifelé kerekítés).** Korrekten kerekített IEEE 754 műveletnél (+, −, ×, ÷, √) az x pontos eredmény és a kerekített r(x) között a valós x mindig a [pred(r(x)), succ(r(x))] intervallumban van.
- A kód minden művelet után az alsó végpontot pred-re, a felsőt succ-ra tolja (`np.nextafter`).
- Így a lebegőpontos intervallum tartalmazza a valós intervallumművelet eredményét.

**F1 – trigonometria.** A platform libm `sin`, `cos` és `tan` függvényének abszolút hibája legfeljebb 10⁻¹⁵ (|érték| ≤ 1, illetve a tan legfeljebb 0,6 a 30,5°-ig terjedő tartományban).
- A kód 10⁻¹⁵-tel szélesít, a szélsőérték-helyeket pedig külön kezeli.
- **Ez feltevés:** az IEEE 754 nem írja elő a trigonometria korrekt kerekítését.

**L6 (B, előre irányuló deriválás intervallumokkal).** Minden mennyiséghez párt számolunk: (v, d), ahol v ⊇ értékkészlet és d ⊇ a derivált értékkészlete.
- A szabályok a deriválási szabályok intervallumkiterjesztései:
  - (fg)' = f'g + fg';
  - (f/g)' = (f' − (f/g)g')/g;
  - (√f)' = f'/(2√f);
  - cos' = −sin, sin' = cos, tan' = 1 + tan².
- A deriváltkifejezés minden tényezője a megfelelő v vagy d burokból jön, így L4 szerint d tartalmazza a derivált értékkészletét.

**L7 (B, a FK azonos átírása).** Legyen f = J₂ − J₁, s = J₃ − J₁, n = (f × s)/|f × s|, x' = f/|f|, y' = n × x'. Ekkor:
- f síkbeli koordinátái (|f|, 0);
- s síkbeli koordinátái (f·s/|f|, |f × s|/|f|).

*Bizonyítás:*
- f·x' = |f| és f·y' = 0 (y' ⟂ f).
- s·x' = f·s/|f|.
- s·y' = s·(n × x') = n·(x' × s) = n·(f × s)/|f| = |f × s|/|f|.
- A kód normálása a leghosszabb élre kiesik, mert minden ezt követő mennyiség 0-ad vagy 1-ed fokban homogén a hosszakban. ∎

A V_p kiszámítása:
- bemenet: u ∈ [p/256, (p+1)/256], (v, d) = ([u], 1);
- lánc: m(u) vagy IK, majd J_i, O, R, végül c_k;
- V_p = max_k sqrt(Σ_c max(|d_{k,c}.lo|, |d_{k,c}.hi|)²), felfelé kerekítve.

L4–L7 és F1 együtt adja: V_p ≥ sup_{u∈p} max_k |c_k'(u)|.

---

## 5. Z- és fejpozíció-függetlenség (alakprofilok)

**L8 (B).** Közös aktuátoreltolás (m → m + κ·1) esetén O → O − κe_z és R → R.

*Bizonyítás:*
- J_i → J_i − κe_z: minden csukló ugyanannyit mozdul függőlegesen.
- Az M2-ben szereplő minden konstrukció (sík, normális, körök, metszéspont) eltolás-ekvivariáns.
- Az egyértelmű megoldás ezért ugyanannyit tolódik, a forgatás nem változik. ∎

**Következmények:**
- **Azimut- és dőlésélek** (Z állandó):
  - JOINT esetén m(u) = F(u) + κ·1, POSE esetén az IK közös eltolása Z-től függ;
  - a c_k'(u) így független Z-től és a fej XY-helyzetétől;
  - egy élalak (szabály, tengely, ia, it) V-profilja minden Z-re és mind a hat pozícióra érvényes.
- **Z-élek:** tiszta eltolás, |c_k'| = |ΔZ| = 2 mm.
- **JOINT alakprofil maradéka:** m⁰ és Δm ±δ-val szélesítve, δ = 10⁻⁹ mm.
  - Minden él tényleges végponti motorértékére ellenőrizve: az eltérés a közös eltolástól ≤ δ.
  - Ha ez egy élen nem teljesülne, az él adaptív újraellenőrzést kapna; ilyen nem volt.

---

## 6. Szeparálósík-igazolás

**L9 (B).** Bármely |n| = 1 egységvektorra és P, O konvex politópokra d(P, O) ≥ min_{j,k} n·(y_j − c_k), ahol y_j az O, c_k a P csúcsai.

*Bizonyítás:*
- Minden x ∈ P és y ∈ O esetén |y − x| ≥ n·(y − x).
- A jobb oldal minimuma a két politópon csúcspárban vétetik fel (lineáris függvény).
- Infimumot véve kapjuk az állítást. ∎

**T2 (B, középérték-alak).** Legyen f(u) = n(u)·(y_j − c_k(u)) folytonosan differenciálható [a, b]-n, h = b − a, és tegyük fel, hogy F_a ∋ f(a), F_b ∋ f(b), D ⊇ f'([a, b]). Ekkor
min_{[a,b]} f ≥ max(F_a.lo + min(0, D.lo·h), F_b.lo − max(0, D.hi·h)).

*Bizonyítás:* a középértéktételből f(u) = f(a) + f'(ξ)(u − a), ahol u − a ∈ [0, h]; ugyanígy b körül. ∎

**Jelölt irányok** (mindkét előjellel):
- a lemez 3 tengelye: a mozgó R oszlopai, ezek is dual intervallumok;
- a partnerdoboz 3 tengelye;
- ezek 9 keresztszorzata, normálva; a |·|² ≤ 10⁻¹² irányok kimaradnak.

L9 bármely egységvektorra igaz, az irány választása tehát csak a korlát szorosságát befolyásolja, a helyességét nem.
- A fix partnertengelyek egységnyisége lebegőpontos (1 ± 10⁻¹⁵), ezért a pozitív korlát (1 − 10⁻¹⁴)-gyel szorzódik.

**Felhasználás:** s_G(u) ≥ min_{darab} max_{irány} min_{j,k}(T2) − r_G − ε, 8 részdarabon.
- Csak akkor fut, ha a T1 nem zár, és a végponti hézag kisebb az út 1/16-ánál. Ez költségszabály, a helyességet nem érinti.

---

## 7. Döntési szabály és algoritmus

1. **Mintavétel:** u = 0, ¼, ½, ¾, 1. Minden minta lebegőpontos FK, majd pontos dobozdistancia.
2. **Intervallumonkénti alsó korlát:**
   - lb = min_G max(T1_G − ε, T2_G);
   - T1_G-ben mindkét végponti hézagból ε = 10⁻⁹ mm levonva;
   - a T1-ág min(·, s_G(uᵢ) − ε, s_G(uⱼ) − ε)-vel van korlátozva.
3. **Lezárás:** ha lb ≥ −τ, az intervallum lezárt.
4. **Finomítás:** ha nem zárt, felezés a 2⁻¹⁷ hosszig és legfeljebb 400 mintáig.
   - Ha ez sem elég: a státusz UNRESOLVED (flag `UNBOUNDED` vagy `BUDGET`). Kényszerített besorolás nincs.
5. **Sértés:** egy s < −τ minta CLEARANCE_VIOLATION, d ≤ 10⁻⁹ esetén INTERSECTION. Ezt maga a minta bizonyítja.
6. **Végponti újraminősítés:** a teljes élre ([0, 1]) T1 a tárolt csomópontadatokból, az alakprofil L-jével; nincs újraszámolás.
   - Feltételek: mindkét csomópont érvényes, a JOINT motormaradék ≤ δ, és lb ≥ −τ.
   - Ha nem teljesül, az él adaptív V2 ellenőrzést kap.
   - A V1-nél adaptív élek mind teljes V2 ellenőrzést kaptak.

**T3 (B, a GEOMETRY_OK helyessége).** Ha egy átmenet minden intervalluma lezárt, és egyetlen minta sem sért, akkor s(u) ≥ −τ minden u ∈ [0, 1] esetén.
- Feltételek: F1, F2 (8. fejezet), és M1–M5 a valós géppel azonos.
- *Bizonyítás:* az intervallumok lefedik a [0, 1]-et; mindegyiken T1 vagy T2 (L4–L9) alsó korlátja ≥ −τ. ∎

---

## 8. Numerikus ráhagyások

| Jel | Érték | Mit fed | Típus |
|---|---|---|---|
| ulp-kerekítés | minden alapművelet | IEEE-kerekítés az intervallumokban | B (L5) |
| szélesítés | 10⁻¹⁵ (abszolút) | libm sin/cos/tan hibája | **F1** |
| π/180 | ±2 ulp | a fok–radián konstans | B |
| ε | 10⁻⁹ mm mintánként | a lebegőpontos FK és dobozdistancia hibája a mintahézagban | **F2** – mérnöki ráhagyás |
| δ | 10⁻⁹ mm | a JOINT alakprofil motormaradéka | B (élenként ellenőrizve) |
| L₂ | ×(1 + 10⁻¹²), felfelé | a sebességösszeg kerekítése | B |
| τ | 10⁻⁶ mm | a regiszter tűrése: a megfelelés definíciója | definíció |

**F2 indoklása (E):**
- A lebegőpontos FK sarkok 3 000 véletlen állapotban mind a bizonyított intervallum-burkon belül voltak, a burok legfeljebb 3,8·10⁻¹¹ mm széles. Így a FK hibája ≤ 3,8·10⁻¹¹ mm.
- A dobozdistancia hibája a műveletszám alapján ~10⁻¹¹ mm.
- A 10⁻⁹ mm ennek kb. 25-szöröse, de **nem bizonyított** felső korlát.

---

## 9. Kinematikai igazolások (a geometriától függetlenül)

- **ACTUATOR_OK:**
  - JOINT esetén B: m(u) a végpontok konvex kombinációja, tehát a lökettartományban marad, ha a végpontok benne vannak.
  - POSE esetén B: intervallum-burok 256 darabon (T2-alak); OK, ha a burok [7 + 10⁻⁹, 300 − 10⁻⁹] mm-en belül van.
  - Sértésnél a burok felső vége a határ alatt van, és az FK-minta is határon kívüli.
- **MECHANICS_OK, dőlés:**
  - POSE: lineáris, tehát t(u) ≤ max(t₀, t₁) (B).
  - JOINT (B): a csuklósík z = αx + βy + γ, ahol (α, β, γ) lineáris m-ben, m pedig affin u-ban.
    - |(α, β)| egy affin vektorfüggvény normája, tehát konvex u-ban.
    - tan t = |(α, β)|, és az arctan növekvő; így t(u) ≤ max(t₀, t₁) ≤ 30°.
- **MECHANICS_OK, teleszkóp:** a sugár alsó intervallum-burka > 10⁻⁹ mm (B); a mért minimum 117,69 mm.
- **INTERPOLATION_CHECKED:** a futás szabályának saját pályáját értékeltük ki.
- **NO_DETECTED_VIOLATION:** csak ha GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED.

---

## 10. Érvényességi tartomány – mire NEM vonatkozik

- **A modellezett gép.** A vázoszlopoknak nincs geometriája; a Z-kocsik és a teleszkópok ki vannak zárva az ütközésvizsgálatból.
- **Rögzített fej-XY.** A 02.7.6B (mozgó fej és híd) esetén a partnerek mozognak: L-be bele kell számítani a partnersebességet, T2-ben y_j(u) is dual szám lesz.
- **Csak a két interpolációs szabály.** Más pályára (pl. körív, gyorsítási profil) a tétel nem vonatkozik.
- **Degenerált geometria.** Ha bármely osztó intervalluma tartalmazza a nullát, `BoundError` keletkezik, és az átmenet UNRESOLVED. A teljes rácson ilyen nem fordult elő.
- **Pontosan 5,000 mm-es kezdőállapotú élek.** Ilyen kezdőállapot 330 élen fordul elő: a korlát d ≥ 5 − 1,0·10⁻⁹ mm.
  - Ez a τ = 10⁻⁶ szerint megfelelő.
  - A szigorú d ≥ 5,000 **nem** igazolt.

---

## 11. A régi 1,05-ös tényező

- **Döntési szerepe nincs:** a V2 döntési kódjában (12. fejezet) az `arc_safety`, `interval_lower_bound` és `bound_factor` nevek nem szerepelnek. Ezt gépi forrásellenőrzés igazolja: `audit.json → empirical_factor`.
- **Teszt:** `arc_safety = 1,0` és `3,0` mellett az eredmény bitre azonos.
- **Történeti szerep:** `TransitionSettings.arc_safety = 1.05` a változatlan V1 modul része.
- **Utólagos mérés (E):** a bizonyított L₂ / húr arány minden élalakon ≤ 1,0206.

---

## 12. Megfeleltetés a forráskóddal

Minden fájl teljes terjedelmében benne van a csomag `source/` könyvtárában, az eredeti útvonalán. Az SHA-256 értékek a `manifest.json` fájlban vannak.

| Állítás | Forrás |
|---|---|
| M1–M3, L7 | `core/machine/kinematics.py` (`TriPointBed`), `core/machine/radial_geometry.py` (`solve_radial_pose`), `core/machine/motion_bound.py` (`BedModel`, `radial_pose`) |
| M4, dobozdistancia | `core/machine/boundary_search.py` (`box_distance`, `Box`), `core/machine/motion_transition.py` (`box_distance_fast`, `BoxData`), `core/machine/head_position_search.py` (partnerek) |
| M5 | `core/machine/motion_transition.py` (`MotionChecker.path`), `core/machine/motion_bound.py` (`PathSpec`, `plate_frame`, `path_state`) |
| L4–L6, F1 | `core/machine/motion_bound.py` (`Iv`, `Dv`, `iv_cos`, `iv_sin`, `iv_tan`, `d_*`) |
| L3, T1 | `core/machine/motion_bound.py` (`speed_bounds`, `speed_profile`, `travel_bound`, `group_lower_bound`) |
| L9, T2 | `core/machine/motion_bound.py` (`_mv_lower`, `_mv_upper`, `SeparationContext`) |
| 7. fejezet | `core/machine/motion_bound.py` (`CertifiedMotionChecker.check`, `interval_bound`) |
| L8, végponti újraminősítés | `scripts/task_02_07_06a_1_requalify.py` (`_shape_job`, `endpoint_v2`, `_full_run`) |
| 9. fejezet | `core/machine/motion_bound.py` (`kinematic_enclosure`), `scripts/task_02_07_06a_1_requalify.py` (`edge_kinematics`, `combine`, `cert_flags`) |
| Profiladat | `versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json` |
| Ellenőrzés | `core/machine/test_motion_bound.py`, `tests/test_requalify_study.py`, `tests/test_requalify_export.py` |

**A csomag forrásainak teljessége:** gépileg ellenőrzött.
- A csomagolóscript betölti a bizonyítás és az újraminősítés kódját, majd felsorolja a ténylegesen betöltött repófájlokat és megnyitott adatfájlokat.
- Ezeket a kibontott csomagból, a repótól függetlenül, a bizonyítási egységtesztek futtatásával ellenőrzi (`CLOSING_AUDIT_VERIFICATION.json`).

---

## 13. Eredmény

| Szabály | Teljesen igazolt NDV | CLEARANCE_VIOLATION | ACTUATOR_LIMIT | UNRESOLVED |
|---|---|---|---|---|
| JOINT_LINEAR | 3 510 920 | 10 | 0 | 0 |
| POSE_LINEAR | 3 510 904 | 13 | 13 | 0 |

- **A korábbi 331 UNRESOLVED átmenet:** 330 T2-vel (döntetlenről induló élek) és 1 T2-vel (él–él érintkezés, +1,1·10⁻⁶ mm) igazolva.
- **Sértések:** mind a korábbi éleken maradtak.
- **Minden állítás feltételes:** F1-en, F2-n és a modell M1–M5 hűségén alapul.
