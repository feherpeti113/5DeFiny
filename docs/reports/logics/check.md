# FiveAxis Slicer · gráfos logikai ellenőrzési pont

Ez a fájl a megadott `flowchart TD.md` alapján készült központi ellenőrzési
pont. A nyilak előfeltételi kapcsolatot jelentenek: egy csomópont csak akkor
engedhető tovább, ha a hozzá vezető korábbi csomópontok ellenőrzése megtörtént.

## Aktuális munkapont

- **Fő ág:** Matematikai motor (`B`)
- **Aktív szakasz:** `E` · MATH-20 (opt-in `NONPLANAR_MOTION_BRIDGE_V1` szűkített `VERIFIED`; integráció `PARTIAL`: szimultán lerakás és időtörvény `UNRESOLVED`/`PLANNED`; végső motor-regresszió 179/325/133 OK); `B5` · MATH-19 (szűkített `VERIFIED` modell-részhalmaz; élő bekötés, felületi pálya, mozgás `PLANNED`); `B4` · MATH-18 (szűkített `VERIFIED`, nagy motor-regresszió OK); `B3` · MATH-17 (szűkített `VERIFIED`); `B2` · MATH-07–16 + 11B `VERSIONED` (`math-01-16` → `a964bdf`); `B1` · MATH-01–06 `VERSIONED` (`math-01-06` → `be68b55`)
- **Stabilizálás (2026-11-30):** `TASK-STABILIZE-01` G0–G3 ([riport](../TASK-STABILIZE-01_REPORT.md)) a fagyasztott pillanatképen (`a964bdf` + nem commitolt M16B/M17–M20, forrásmanifest = M20 `manifest_final`). Friss motor-regresszió: pipeline 179 / machine 325 / learning 133 OK, 0 kihagyás, kilépés 0, 1144 s. A 22 MATH-gyermek egyszer, közvetlenül is lefutott: 327 teszt, 0 kihagyás. 25/25 szerződés-próba és 6/6 smoke-eset OK. Forrásmódosítás: 0. Az állapotok nem emelkedtek; a fizikai állapot `NOT_QUALIFIED`, a vezérlő `NOT_ESTABLISHED`
- **Forrásjavítás (2026-11-30):** `TASK-SOURCE-FIX-01` ([riport](../TASK-SOURCE-FIX-01_REPORT.md)). A TASK-04 kiértékelő gyorsítótár-kulcsa egzakt float64 lett (`EVAL_CACHE_KEY_EXACT_F64_V2`). A régi, 1e-6 mm-re kerekített kulcs igazoltan hamis `SAFE`-et adott: a kerekítési rekeszen belül egy elérhetetlen vagy ütköző pont a gyorsítótárból `SAFE`-et kapott. A nem véges előző állapot most `INVALID_INPUT`. Célzott regresszió: 14 futás, 219 teszt OK. Nem verziózott; az állapotok nem változtak
- **Következő konkrét feladat:** `TEST-STALE-01` → `TEST-HARDEN-01` → egy teljes motor-regresszió → `TASK-CHECKPOINT-04`, új manifestekkel. A STABILIZE-01 120 útvonalas staging-javaslata történeti; a forrásjavítás után nem érvényes manifest. Indítás csak felhasználói jóváhagyással. Fizikai nyomtatás nem; a MATH-sorozat vége nem kész szeletelő
- **Következő lépés:** implementáció → célzott ellenőrzés → riport → integráció
- **Futtatás:** csak külön utasításra

## Állapotjelölések

| Jelölés | Jelentés |
|---|---|
| `DONE` | Ellenőrzött és lezárt csomópont |
| `NEXT` | A következő kidolgozási szakasz |
| `PARTIAL` | Részben elkészült, további ellenőrzést igényel |
| `WAITING` | Függőség vagy ütemezés miatt várakozik |
| `BLOCKED` | Külső vagy fizikai validációs akadály miatt blokkolt |
| `VERIFIED` | Friss tesztbizonyítékkal ellenőrzött, de még nem verziózott (nincs commit/tag) |
| `VERSIONED` | Ellenőrzött és commit + tag alatt rögzített |
| `PLANNED` | Tervezett kiegészítő csomópont, még nem része a gráfnak (CHECK-ARCH-01) |

## Forrásgráf

```mermaid
flowchart TD
    ROOT[FiveAxis v2.0.12]

    ROOT --> A[Gépkinematika]
    ROOT --> B[Matematikai motor]
    ROOT --> C[Tanulási rendszer]
    ROOT --> D[Vizualizáció]

    A --> A1[config-v1.2]
    A1 --> A2[meshpointLIMITS]
    A2 --> A3[Ütközési tér G0–G3]
    A3 --> A4[Fejpozíció szerinti határkeresés]
    A4 --> A5[Folytonos mozgás ellenőrzése]
    A5 --> A6[Teljes fizikai gépmodell]

    B --> B1[MATH-01–06]
    B1 --> B2[MATH-07–16]
    B2 --> B3[MATH-17 Globális optimalizálás]
    B2 --> B4[MATH-18 Görbült rétegek]
    B4 --> B5[MATH-19 Többrétegű lerakás]

    C --> C1[EVOLVE-01 Adatbázis]
    C1 --> C2[EVOLVE-02]
    C2 --> C3[EVOLVE-03 Varratoptimalizálás]
    C3 --> C4[EVOLVE-04 További optimalizálás]
    C4 --> C5[EVOLVE-05 Integráció]

    D --> D1[VIS-01 Referenciasíkok]
    D1 --> D2[VIS-02 Négymezős nézet]
    D2 --> D3[VIS-03 Rétegsorozatok]

    A5 --> P[PATH-BRIDGE]
    B1 --> P
    P --> P1[PATH-BRIDGE-01C]
    P1 --> C3
    P1 --> P2[PATH-POST-01]

    B3 --> E[MATH-20 Szimultán 5 tengely]
    B5 --> E
    C5 --> E
    D3 -.-> E
    A5 --> E

    E --> F[Teljes pályavalidálás]
    P2 --> F
    XS[EXTRUSION-SYNC-01]
    PR[PATH-REVALIDATE-01]
    B1 --> XS
    P --> XS
    XS --> PR
    P1 --> PR
    XS --> F
    PR --> F
    F --> G[Posztprocesszor és G-code]
    A6 --> H[Valós gépi validáció]
    G --> H
    H --> I[Működő 5 tengelyes nyomtatás]

    classDef done fill:#d5efdf,stroke:#299764,color:#14532d
    classDef next fill:#fdf0be,stroke:#d6a11e,color:#795400
    classDef partial fill:#dce9fc,stroke:#4684d4,color:#194780
    classDef waiting fill:#e8eaed,stroke:#9299a3,color:#404650
    classDef blocked fill:#f9dada,stroke:#cf4747,color:#8c2020
    classDef planned fill:#ffffff,stroke:#9299a3,stroke-dasharray:4 3,color:#404650

    class A1,A3,A4,B1,C1,C3,D1,D2,P1 done
    class XS,PR planned
    class B2 done
    class A2,A5,C2,P,P2,D3 partial
    class C4,C5,F,G,I waiting
    class B3,B4,B5,E partial
    class A6,H blocked
```

## Állapotellenőrzés

### A · Gépkinematika

| Csomópont | Tartalom | Állapot | Továbbhaladási feltétel |
|---|---|---|---|
| `A1` | `config-v1.2` | `DONE` | Profil és alapparaméterek rögzítve |
| `A2` | `meshpointLIMITS` | `PARTIAL` | Határpontok teljes ellenőrzése |
| `A3` | Ütközési tér G0–G3 | `DONE` | Ütközési tér ellenőrzése megvan |
| `A4` | Fejpozíció szerinti határkeresés | `DONE` | Határkeresési eredmény rögzítve |
| `A5` | Folytonos mozgás ellenőrzése | `PARTIAL` | Folytonos pálya teljes validálása; `A2`+`A5` a teljes `E` integráció kapuja |
| `A6` | Teljes fizikai gépmodell | `BLOCKED` | Fizikai gépi validációs feltételek; fizikai minősítés nincs (`NOT_QUALIFIED`) |

### B · Matematikai motor

| Csomópont | Tartalom | Állapot | Továbbhaladási feltétel |
|---|---|---|---|
| `B1` | MATH-01–06 | `DONE` · `VERIFIED` · `VERSIONED` (`math-01-06` → `be68b55`); a tag és a commit tartalma ellenőrizve (TASK-MATH-18 G0) | Riportok: [01](../TASK-MATH-01_REPORT.md) · [02](../TASK-MATH-02_REPORT.md) · [03](../TASK-MATH-03_REPORT.md) · [04](../TASK-MATH-04_REPORT.md) · [05](../TASK-MATH-05_REPORT.md) · [06](../TASK-MATH-06_REPORT.md) |
| `B2` | MATH-07–16 + 11B | `VERIFIED` · `VERSIONED` (`math-01-16` → `a964bdf`); részállapotok: M07 EVOLVE/VIS `PARTIAL`, M08 teljesítmény `PARTIAL`, M12–M15 bekötés `PLANNED`; M16B hibajavítás `VERIFIED`, nem `VERSIONED` | Lásd a matematikai feladatsor táblát |
| `B3` | MATH-17 · Globális optimalizálás | szűkített `VERIFIED` (opt-in kernel + élő validáló; alapértelmezett bekötés `PLANNED`) | Élő bekötés és többrétegű ablak külön feladatban |
| `B4` | MATH-18 · Görbült rétegek | szűkített `VERIFIED` (opt-in `NONPLANAR_HEIGHT_FIELD_V1` referencia-rétegsorozat; élő/alapértelmezett bekötés `PLANNED`; nagy motor-regresszió OK) | Élő bekötés (szakaszonkénti normális a PATH-BRIDGE-ben), felületi infill/perimeter külön feladatban; lerakási modell: `B5` (MATH-19) |
| `B5` | MATH-19 · Többrétegű lerakás | szűkített `VERIFIED` (opt-in `NONPLANAR_DEPOSITION_V1` modell: rétegsáv/normálvastagság, szál-tető-TCP, M06 anyag, időrendi alátámasztás, csomó-átmenet blokkolva); élő bekötés `PLANNED` | Felületi perimeter/infill, folytonos csomó-átmenet, gépmozgás és fejütközés (`E` · MATH-20), `EXTRUSION-SYNC-01` |
| `E` | MATH-20 · Szimultán 5 tengely | adapter szűkített `VERIFIED`; integráció `PARTIAL` (fix orientációjú lerakás + gépi tanúsítvány; szimultán utazás gépi szinten tanúsított, anyag mellett munkadarab `UNRESOLVED`; szimultán lerakás `UNRESOLVED`/`PLANNED`; `TIME_LAW_UNRESOLVED`); végső motor-regresszió OK | `B3`, `B5`, `C5`, `D3`, `A5`; nyitott: folytonos csomó-átmenet, forgó lemez munkadarab-korlátja, időtörvény/vezérlő, élő bekötés, `F` |

### C · Tanulási rendszer

| Csomópont | Tartalom | Állapot |
|---|---|---|
| `C1` | EVOLVE-01 adatbázis | `DONE` |
| `C2` | EVOLVE-02 | `PARTIAL` |
| `C3` | EVOLVE-03 varratoptimalizálás | `DONE` |
| `C4` | EVOLVE-04 további optimalizálás | `WAITING` |
| `C5` | EVOLVE-05 integráció | `WAITING` |

### D · Vizualizáció

| Csomópont | Tartalom | Állapot |
|---|---|---|
| `D1` | VIS-01 referenciasíkok | `DONE` |
| `D2` | VIS-02 négymezős nézet | `DONE` |
| `D3` | VIS-03 rétegsorozatok | `PARTIAL` · rétegsorozat és GUI implementálva; teljes végponttól végpontig integráció nem igazolt |

## Matematikai feladatsor ellenőrzőpontja

| Feladat | Állapot | Ellenőrzési pont |
|---|---|---|
| MATH-01–06 | `DONE` · `VERIFIED` · `VERSIONED` (`math-01-06` → `be68b55`) | Riportok a `B1` sorban; annotált tag `c5edfaa3…`, a HEAD őse (TASK-MATH-18 G0) |
| MATH-07 | `DONE` · planáris `VERIFIED` (GATE-0…3 PASS, 2026-11-28); EVOLVE/VIS varratintegráció `PARTIAL` → `SEAM-SYNC-01` `PLANNED`; `VERSIONED` (`math-01-08` → `866fd3f`) | [task_math_07.py](../../../scripts/task_math_07.py) · [riport](../TASK-MATH-07_REPORT.md) |
| MATH-08 | helyesség `VERIFIED`, teljesítmény `PARTIAL` (2026-11-28); `VERSIONED` (`math-01-08` → `866fd3f`) | [task_math_08.py](../../../scripts/task_math_08.py) · [riport](../TASK-MATH-08_REPORT.md) |
| MATH-09 | `VERIFIED` (motor-G3 lezárva 2026-11-29 az `M16` nagy regressziójával): helyesség (bitazonos orákulum 49/49, 16 teszt, szubnormális `r²` javítás, explicit legacy/`exhaustive` visszaesés), teljesítmény a célzott terhelésen; friss futás a mostani forráson: M01–08 célzott fájlok a pipeline burkolóin át, pipeline 174 / machine 325 / learning 133 OK, 0 kihagyás, 852 s; GUI/render `NOT_RUN` (audit: nem érintett); a régi benchmark nem futott újra; `VERSIONED` (`math-01-16` → `a964bdf`) | [task_math_09.py](../../../scripts/task_math_09.py) · [riport](../TASK-MATH-09_REPORT.md) |
| MATH-10 | szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): opt-in `HALF_WIDTH_INSET_V1` perimeter-eltolás (`w/2`, miter ≤ 2d), alapértelmezés bitre változatlan; teljes regresszió elhalasztva (nem PASS); `VERSIONED` (`math-01-16` → `a964bdf`) | [task_math_10.py](../../../scripts/task_math_10.py) · [riport](../TASK-MATH-10_REPORT.md) |
| MATH-11 | szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): második réteg igazítása tömbökön, egy támaszindexszel, egzakt 1,0-s megállással és vektorizált szerszámtengellyel; alapértelmezés és mindkét perimeter-mód bitre azonos (32/32), orákulum 28/28; inset-eltolás konfliktus explicit metaadatban; heurisztika-célfüggvény korlátai nyitottak (nem javítva); teljes regresszió elhalasztva (nem PASS); `VERSIONED` (`math-01-16` → `a964bdf`) | [task_math_11.py](../../../scripts/task_math_11.py) · [riport](../TASK-MATH-11_REPORT.md) |
| MATH-11B | szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): planáris alapértelmezés `GEOMETRY_PRESERVING_V1` (nincs modellkeretbeli rétegeltolás; XY 18/18 eset érintetlen, inset 0,2 mm minden rétegben); `LEGACY_VERTEX_SHIFT_V0` explicit, az M11-gyel bitazonos (18/18), nem geometria-tanúsított; új `ARC_LENGTH_SEGMENT_COVERAGE_V1` támaszdiagnosztika (közelítő geometriai proxy); teljes regresszió elhalasztva (nem PASS); `VERSIONED` (`math-01-16` → `a964bdf`) | [task_math_11b.py](../../../scripts/task_math_11b.py) · [riport](../TASK-MATH-11B_REPORT.md) |
| MATH-12 | kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): önálló `ADAPTIVE_SIMPSON_V1` (`core/slicing/adaptive_integration.py`), skalár és pálya (hossz, térfogat, E = V / A_filament) szerződés, fail-closed hibakódok; aktív bekötés `PLANNED` (nincs valós változó integrandusú fogyasztó; élő alapértelmezés bitre változatlan); hibabecslés heurisztika, nem korlát; teljes regresszió elhalasztva (nem PASS); `VERSIONED` (`math-01-16` → `a964bdf`) | [task_math_12.py](../../../scripts/task_math_12.py) · [riport](../TASK-MATH-12_REPORT.md) |
| MATH-13 | kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): önálló `CERTIFIED_CHORD_SUBDIVISION_V1` (`core/slicing/path_subdivision.py`): darabonként `M·h²/8 + δ ≤ tűrés` egzakt racionális teszttel (`M ≥ sup‖p″‖`, δ a csúcs-kerekítés); egyenes (`EXACT_LINE`), Bézier n ≤ 7 (hodográf-burok, egzakt) és körív (libm-feltevéssel) `CERTIFIED`, hívói korlát csak `CONDITIONAL`, korlát nélkül `UNRESOLVED`; kötelező töréspontok, fail-closed kódok; a termelési pálya csak töröttvonal, az élő `_densify_segments` bitre változatlan, a kernel két valós hálón bitre reprodukálja (2477 + 10755 pont); az M12 becslés nem elfogadási feltétel; orientációs tűrés (`MATH-15`) és ütközés (`MATH-16`) kívül; aktív bekötés `PLANNED`; teljes regresszió elhalasztva; `VERSIONED` (`math-01-16` → `a964bdf`); `NOT_QUALIFIED` | [task_math_13.py](../../../scripts/task_math_13.py) · [riport](../TASK-MATH-13_REPORT.md) |
| MATH-14 | kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): önálló `TRIPOINT_5AXIS_JACOBIAN_V1` (`core/machine/kinematic_jacobian.py`): `q = (X, Y, Z1, Z2, Z3)` (Z lefelé pozitív) az `apply_local_target` (`p`, dőlés, irány, rögzített fúvóka-Z) és a `TriPointBed.inverse_kinematics` leképezésből; `Z = D g + s·1`, `g = tan θ (cos φ, sin φ)`; a lemezkeret `g`-deriváltja a változatlan `motion_bound` intervallum-duálisaiból (burokszélesség ≤ 1e-11); `g`-alak mindig reguláris, explicit inverz (kompozíció ≤ 5e-14); pózalak 0° dőlésnél `POLAR_DEGENERATE`, kondíció ∝ 1/θ; két profil; centrális differencia ≤ 1,2e-8; nincs numerikus deriváltfogyasztó → aktív bekötés `PLANNED`; a `GEOM_BOUND_V2` tanúsított korlátot nem váltja ki; teljes regresszió elhalasztva; `VERSIONED` (`math-01-16` → `a964bdf`); `NOT_QUALIFIED` | [task_math_14.py](../../../scripts/task_math_14.py) · [riport](../TASK-MATH-14_REPORT.md) |
| MATH-15 | kernel szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): önálló `SLOPE_LINEAR_ORIENTATION_V1` (`core/machine/orientation_interpolation.py`): felfelé néző lemeznormális (2 szabadsági fok, nincs yaw-állítás) lejtéstérben, `g(u) = (1 − u) g0 + u g1`; ez pontosan a végrehajtott `JOINT_LINEAR(_5D)` orientációja (`g = P Z`, eltérés ≤ 4,2e-17, két profil); nincs azimut-körbefordulás, 0°-nál nincs azimutfüggés, ±180° determinisztikusan a vízszintesen át; nyomvonal = kisebb főkör-ív (SLERP, nlerp azonos nyomvonal, eltérő sebesség; a polár `POSE_LINEAR` más görbe); `n_z ≤ 0`, nulla, nem véges, `u ∉ [0, 1]` elutasítva, nincs clamp; `config-v1.2` Z-datum (+7 mm csukló = −13 mm lemezfelső + 20 mm) `CONSISTENT`, profil változatlan; aktív bekötés `PLANNED`; teljes regresszió elhalasztva; `VERSIONED` (`math-01-16` → `a964bdf`); `NOT_QUALIFIED` | [task_math_15.py](../../../scripts/task_math_15.py) · [riport](../TASK-MATH-15_REPORT.md) |
| MATH-16 | `VERIFIED` + élő integráció (G0–G3, 2026-11-29): `MATERIAL_CANDIDATE_INDEX_V1` (`core/machine/collision.py`) a lerakott anyag broad phase-ére: a pózonkénti teljes újraépítés helyett vektorizált jelöltszűrés (δ = 2⁻⁴⁶·skála kerekítési korlát), a jelöltekre a változatlan referencia-cella és bucket-teszt → bizonyítottan azonos cellák, értékek, sorrend; élő alapértelmezés, a `SPATIAL_HASH_V0` referencia elérhető; `world_fingerprint` és kiértékelő-cache változatlan; kiértékelő bitazonos (2 profil), 1,2–2× gyorsabb; `GEOM_BOUND_V2` / `motion_5d_bound` érintetlen; `check_motion` továbbra is mintavételezett (nem tanúsított); M12–M15 nincs bekötve; nagy regresszió: pipeline 174 / machine 325 / learning 133 OK, 0 kihagyás, 852 s; GUI/render `NOT_RUN`; `VERSIONED` (`math-01-16` → `a964bdf`); `NOT_QUALIFIED` | [task_math_16.py](../../../scripts/task_math_16.py) · [riport](../TASK-MATH-16_REPORT.md) |
| MATH-16B | szűkített `VERIFIED`, élő hibajavítás (2026-11-29): F2 a kiértékelő privát világmásolata megtartja a kifejezett `material_index_kernel`-t (`private_copy()`); F3 hibás anyag-hozzáfűzés után atomikus cache-törlés (nincs duplikált előtag, nincs elavult index; csak-hozzáfűzéses szerződés, `reset_material_cache()`); F4 nem véges fejpozíció → `ValueError` minden döntés előtt (a kiértékelő `UNREACHABLE`, soha nem `SAFE`/`CLEAR`); 8 új + 67 érintett teszt OK; fingerprint, referenciaindex, tanúsítványok változatlanok; motor-regresszió lezárva az M18-nál (pipeline 177 / machine 325 / learning 133 OK, 0 kihagyás; GUI/render `NOT_RUN`); nem `VERSIONED`; `NOT_QUALIFIED` | [task_math_16b.py](../../../scripts/task_math_16b.py) · [riport](../TASK-MATH-16B_REPORT.md) |
| MATH-17 | szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): opt-in `GLOBAL_ROUTE_V1` (`core/learning/global_route.py`): kontúrsorrend (független szigetek; szigeten belül és rétegek között eredeti sorrend) + varrat; cél `M17_E0_TRAVEL_XY_V1` (E=0 utazás, síklap-XY mm); egzakt felsorolás + varrat-DP (bitre = brute force) vagy determinisztikus lokális keresés (`NOT_PROVEN`); élő validáló: EVOLVE-03 `SeamProblem` + PATH-BRIDGE újraszekvenálás friss tanúsítvánnyal és időrendi újraértékeléssel; valós STL: két torony 60 → 40, tórusz 4,290 → 4,061, négy torony (generált) 178,64 → 120,00 mm; a két tornyon a tanúsított hézag 1,50 → 0,25 mm (jelentve, nem súlyozva); alapértelmezett bekötés `PLANNED`; motor-regresszió lezárva az M18-nál (pipeline 177 / machine 325 / learning 133 OK, 0 kihagyás; GUI/render `NOT_RUN`); nem `VERSIONED`; `NOT_QUALIFIED` | [task_math_17.py](../../../scripts/task_math_17.py) · [riport](../TASK-MATH-17_REPORT.md) |
| MATH-18 | szűkített `VERIFIED` (G0–G3, 2026-11-29): opt-in `NONPLANAR_HEIGHT_FIELD_V1` (`core/slicing/nonplanar_layers.py`): `z = φ(d·(x, y)) + s_k`, φ folytonos darabonként affin profil explicit csomóvonalakkal (folthatáron a normális ugrik, jelentve); a lapok felosztása a csomóvonalaknál, egzakt lineáris metszés, élidentitásos láncolás; M02 topológia, M05 régió/sziget, M07 sorrend/varrat a paramétertérben; M01 rétegközép-ütemezés; a függőleges szintköz ≠ normálvastagság (`[Δ cos θ_max, Δ]`, bizonyítottan nem metsződő rétegek); sima profil az M13 tanúsítványával (felületi korlát bizonyított, metszet-korlát függőleges lapon bizonyított, máshol `CONDITIONAL`); M12/M15 csak diagnosztika; analitikus doboz 0,0 eltérés, független orákulum ≤ 1,1e-14 mm, permutáció/körüljárás-invariáns, S0/S1 redukció ≤ 3e-14 mm, tórusz 41/41 `VALID` (24 nemsík); degenerációk `UNRESOLVED`; nagy regresszió: pipeline 177 / machine 325 / learning 133 OK, 0 kihagyás (M16B/M17 motor-regressziója is lezárva); GUI/render `NOT_RUN`; bekötés `PLANNED`; nem `VERSIONED`; `NOT_QUALIFIED` | [task_math_18.py](../../../scripts/task_math_18.py) · [riport](../TASK-MATH-18_REPORT.md) |
| MATH-19 | szűkített `VERIFIED` (G0–G3 scoped, 2026-11-29): opt-in `NONPLANAR_DEPOSITION_V1` (`core/slicing/nonplanar_deposition.py`) az M18 `M01_MID_SLAB` rétegein: rétegsáv `[b_k, b_(k+1)]` (közös float-határ), középvonal-távolság `(h_k + h_(k+1))/2`, foltonkénti normálvastagság `h_k/√(1+m²)`, a legközelebbi felület távolsága külön (völgy-csomó ellenpélda); szál = téglalap-prizma (rétegsáv-közép középvonal, `h_n` a foltnormális mentén, tető, TCP = tető + clearance·n, PATH-BRIDGE `BeadSegment`); M06 `V = A·L` (3D hossz), `ΔE = V/A_fil`, utazás/átmenet 0 (példa `V = 0,7155417528`, eltérés 7e-14); időrendi történet (`FULL_BOTTOM_FACE_COVER_V1`, M16 index, nincs jövőbeli/saját támasz, nincs visszaállítás); `TIP_PENETRATION` ≠ `DEPOSITION_CONTACT`; csomó: kötelező darabhatár, egyoldali normális, `TRANSITION_UNVALIDATED` blokkol; sík redukció = PATH-BRIDGE (rel. ≤ 1,7e-16); tórusz 218 szálból 12 elfogadva, `PARTIAL`; 21 új teszt (discovery-burkolóval); érintett meglévő teszt nincs; teljes regresszió `NOT_RUN` (M20); élő bekötés `PLANNED`; nem `VERSIONED`; `NOT_QUALIFIED` | [task_math_19.py](../../../scripts/task_math_19.py) · [riport](../TASK-MATH-19_REPORT.md) |
| MATH-20 | adapter szűkített `VERIFIED`, integráció `PARTIAL` (G0–G3, 2026-11-29): opt-in `NONPLANAR_MOTION_BRIDGE_V1` (`core/slicing/nonplanar_motion.py`): M19 szakasz → TCP (tető + clearance·n) → `ContourMapper` (valós IK + FK, 1e-9 mm) → PATH-BRIDGE `_fixed_pose_contour` (rögzített motorok, `JOINT_LINEAR_5D`, egész szakaszra bizonyított pozíciókorlát ~3e-12 mm) → `Motion5DEngine` (02.7.6B, 4 tanúsítvány, változatlan) → munkadarab: `WorkpieceModel` vagy új `TIP_PLANE_SEPARATION_V1` (álló/eltolódó lemez); vízszintes 2 rétegű fixture az asztalról `MODEL_AND_MACHINE_ACCEPTED` (analitikus adatpont ≤ 3,6e-15 mm, PATH-BRIDGE V/E egyezik); lejtős folt 11,31° `CONDITIONAL_ON_DECLARED_PRIOR`; szimultán utazás (mind az 5 tengely, változó orientáció) gépi NDV, M15 lejtés-törvény 5,6e-17, TCP a húrtól 4,21 mm, anyag mellett munkadarab `UNRESOLVED`; szimultán lerakás `UNRESOLVED`/`PLANNED`; `TIME_LAW_UNRESOLVED`; tórusz 218 → 12 elfogadott, 206 modell-blokkolt (128 kinematikailag is elérhetetlen), 32 átmenet blokkolt, `PARTIAL`; 13 új teszt; végső regresszió pipeline 179 / machine 325 / learning 133 OK, 0 kihagyás, 879 s; GUI/render `NOT_RUN`; élő bekötés `PLANNED`; nem `VERSIONED`; `NOT_QUALIFIED` | [task_math_20.py](../../../scripts/task_math_20.py) · [riport](../TASK-MATH-20_REPORT.md) |

### Egy MATH-feladat lezárási feltételei

- [ ] A kiinduló probléma vagy hiány reprodukálva van.
- [ ] A matematikai szerződés és az invariánsok rögzítve vannak.
- [ ] A célzott implementáció és a hozzá tartozó teszt elkészült.
- [ ] A közvetlen integrációs/regressziós ellenőrzés sikeres.
- [ ] A riport frissült mérési adatokkal és maradó korlátokkal.
- [ ] A következő MATH-feladat csak ezután válik aktívvá.

## Keresztágak és végső kapuk

| Kapu | Bejövő függőségek | Állapot |
|---|---|---|
| `P` · PATH-BRIDGE | `A5`, `B1` | `PARTIAL` |
| `P1` · PATH-BRIDGE-01C | `P` | `DONE` (történeti PASS); élő újrafelhasználás `LEGACY_UNVERIFIABLE` (MATH-03 óta) |
| `P2` · PATH-POST-01 | `P1` | `PARTIAL` |
| `XS` · EXTRUSION-SYNC-01 | `B1`, `P` | `PLANNED` |
| `PR` · PATH-REVALIDATE-01 | `XS`, `P1` | `PLANNED` · élő bizonyíték újragenerálása az azonossági/szerződésváltozások után; archívumok megőrizve |
| `F` · Teljes pályavalidálás | `E`, `P2`, `XS`, `PR` | `WAITING` |
| `G` · Posztprocesszor és G-code | `F` | `WAITING` |
| `H` · Valós gépi validáció | `A6`, `G` | `BLOCKED` |
| `I` · Működő 5 tengelyes nyomtatás | `H` | `WAITING` |

## Részletes MATH-gráf

A második, részletes függőségi gráf (`M01`–`M20`, `K`) a
[check1.md](check1.md) fájlban és a `flowchart TD1` forrásban van,
változatlanul. Ez a fájl nem másolja; a két gráf együtt érvényes.

## ARCHITECTURAL_INVARIANTS

Forrás: [ARCHITECTURAL_INVARIANTS.md](../../ARCHITECTURAL_INVARIANTS.md).
Állapot: elfogadott tervezési irány; az implementáció és a teljesítmény még nem
igazolt. Ez dokumentációs rögzítés, nem implementációs PASS.

| Elv | Tartalom | Érintett csomópontok | Jelenlegi forrásállapot (CHECK-ARCH-01) |
|---|---|---|---|
| `AI-01` | Egyetlen elsődleges pályareprezentáció: középvonal, helyi orientáció/rétegnormális, szélesség, magasság, művelettípus. A TCP és a szál-középvonal viszonya explicit. | `B2`, `B4`, `P`, `E`, `F` | Eltérés: a PATH-BRIDGE pontjai a szál **tetejét** írják le (a fúvókacsúcs `tip_clearance_mm`-mel a normális mentén). A planáris szeletelő `z` értéke a réteg **középsíkja**, a jelentése (TCP vagy szál-középvonal) nincs kimondva. MATH-13: az élő középvonal töröttvonal; görbe forráshoz önálló tanúsított húrfelbontás (`CERTIFIED_CHORD_SUBDIVISION_V1`, bekötés `PLANNED`). MATH-18: nemsík referencia-kontúr = a réteg középfelületének középvonala (`SECTION_BOUNDARY`), szakaszonkénti foltnormális, függőleges szeletvastagság; TCP / szál teteje **nincs definiálva** (nincs lerakás). MATH-20 (opt-in): a TCP (tető + clearance·n) a valós config-v1.2 IK/FK-val leképezve, rögzített orientációjú szakasz `JOINT_LINEAR_5D`-vel, bizonyított pozíciókorláttal; változó orientációnál a TCP nem lineáris `u`-ban (4,21 mm húreltérés). MATH-19 (opt-in modell): szál-középvonal = rétegsáv közepe (az M18 referenciafelülete), magasság `h_n` a foltnormális mentén, tető = közép + `ν_hi`·n, TCP = tető + `tip_clearance`·n (PATH-BRIDGE-konvenció); a csomóvonalon egyoldali normálisok; élő pályareprezentáció változatlan. |
| `AI-02` | Számítási szintek: LOD-0 középvonal, LOD-1 szélességi szakasz, LOD-2 konzervatív befoglaló, LOD-3 lokális pontosítás. A szűrés nem hagyhat ki ütközést; a vizualizáció nem előfeltétel. | `M08`, `M09`, `M16`, `A5`, `E` | Részben meglévő elemek (lásd a riportot), egységes LOD-szerződés nincs. MATH-16: az anyag broad phase-e bizonyítottan nem hagy ki cellát (`MATERIAL_CANDIDATE_INDEX_V1`, a referenciával azonos eredmény). |
| `AI-03` | Anyagszámítás a megjelenítéstől függetlenül; a MATH-06 lekerekített képlete `0 < h ≤ w` tartományban; változó keresztmetszetnél integrálás; travel anyaga 0; a `RECTANGULAR_BEAD_V1` történeti szerződése megőrzendő. | `M06`, `M12`, `M19`, `P`, `P2`, `EXTRUSION-SYNC-01`, `PATH-REVALIDATE-01` | A MATH-06 képlete megvan (opcionális modell; az élő alapértelmezés `RECTANGULAR_V1`). A PATH-BRIDGE/POST `RECTANGULAR_BEAD_V1`. Változó keresztmetszet menti integrálás: önálló `ADAPTIVE_SIMPSON_V1` kernel (MATH-12, `V = ∫ A·|p′| dt`, `E = V / A_filament`); aktív hívó nincs (`PLANNED`), az egyenes, állandó szakaszok egzakt úton maradnak. MATH-19: M06 `CrossSection` `h = h_n`-nel, `V = A·L` a valódi 3D hosszal, utazás és csomó-átmenet `ΔE = 0`; az M12 nem kell (egyenes darab, állandó `A`); `EXTRUSION-SYNC-01` nyitott. |
| `AI-04` | A MATH és az EVOLVE közös algoritmikus alapja; a MATH-07 előtt az EVOLVE-03 varratlogikájának auditja; az érvényesség, a determinisztikus alapválasztás és a célfüggvény külön felelősség. | `M07`, `C3`, `M17` | Három varratforrás létezik (EVOLVE-02B, EVOLVE-03, planáris szeletelő), lásd a riportot. |
| `AI-05` | Minden MATH-07–20 feladatnál: egyszerűbb reprezentáció, újrahasznosítás, lokális pontosítás; a gyorsulás és a memória mérve; a modellazonosság, a verziózás, a determinizmus, a regresszió és a biztonsági kapuk megőrzése; a config-v1.2 változatlan; fizikailag NOT_QUALIFIED. | `B2`–`E` | Folyamatszabály; a MATH-01–06 riportjai ennek megfelelő mérésekkel zárultak. |

### Tervezett kiegészítő csomópontok

Egyik gráfban sem szerepelnek. Az elhelyezésük javaslat, a gráfok
változtatása külön döntés.

| Csomópont | Állapot | Tartalom | Javasolt előfeltétel / kimenet | Hivatkozás |
|---|---|---|---|---|
| `EXTRUSION-SYNC-01` | `PLANNED` | A planáris `extrusion_math` (MATH-06) és a PATH-BRIDGE/POST `RECTANGULAR_BEAD_V1` élő szerződéseinek összehangolása, a történeti szerződés megőrzésével | `B1` (MATH-06), `P` → `P2`, `F` | [`AI-03`](#architectural_invariants), [`AI-01`](#architectural_invariants) |
| `PATH-REVALIDATE-01` | `PLANNED` | A MATH-03 óta élő újrafelhasználásra `LEGACY_UNVERIFIABLE` PATH-BRIDGE/POST bizonyítékok újragenerálása a végleges élő szerződésekkel | `EXTRUSION-SYNC-01` → `P1`/`P2`, `F` | [`AI-03`](#architectural_invariants) |
| `TASK-CHECKPOINT-01` | `DONE` · `VERSIONED` (`math-01-06` → `be68b55`) (ellenőrizve: TASK-MATH-18 G0) | A MATH-01–06 és a CHECK-ARCH-01 állapotának lezárása | – → `TASK-MATH-07` | CHECK-ARCH-01 riport |

### TASK-CHECKPOINT-01 rögzítések

- **Koordinátaszerződés (eltérés, nem most feloldva).** A planáris szeletelő
  pontjai a réteg középsíkján vannak, a PATH-BRIDGE pontjai a szál tetején. A
  megkülönböztetendő fogalmak: szál-középvonal, szál teteje, fúvóka TCP
  (PATH-BRIDGE: a szál teteje + `tip_clearance_mm` a normális mentén), helyi
  keret (rétegnormális, haladási irány, keresztirány). Feloldás: `EXTRUSION-SYNC-01`.
- **Élő alapértelmezések változatlanok.** Planáris: `RECTANGULAR_V1`; PATH-BRIDGE/POST:
  `RECTANGULAR_BEAD_V1`; `ROUNDED_RECTANGULAR_V1` csak explicit választással.
  Az analitikus térfogat (AI-03) elkülönül a LOD-geometriától (AI-02); csendes
  modellkonverzió nincs.
- **M07 előfeltételei.** Közvetlen topológiai függés: `M02`. Végrehajtási alap: az
  igazolt és verziózott `M01`–`M06`. Kötelező audit és újrahasznosítás: 02B
  `START_VERTEX_RULE`, `ContourAnchor`, 03 `SeamProblem`; párhuzamos varratkernel
  nem keletkezhet. Követelmény: geometriai sorrendinvariancia (a háromszög- és
  kontúrsorrendtől független varrat), a meglévő célfüggvény és korlátok
  megőrzésével. Implementáció most nincs.
- **Kapuk.** `A2` és `A5` a teljes `E` integráció kapuja; `A6` és `H` `BLOCKED`,
  fizikai minősítés nincs.


1. **Két gráf.** A feladat két gráfról beszél a `check.md`-ben, de a `check.md`
   egy gráfot tartalmaz; a második a `check1.md`-ben van.
2. **D3 állapota.** A `D3` (VIS-03 rétegsorozatok) itt `WAITING`, holott a
   rétegsorozat-modul és GUI-ja a forrásban működik, és a MATH-04 GUI-tesztjei
   használják.
3. **MATH-07 előfeltételei.** A `check1.md` szerint `M07 ← M02`; a
   `scripts/task_math_07.py` vázlat `PREREQUISITES` értéke MATH-01–06.
4. **TCP vagy középvonal.** A TCP és a szál-középvonal viszonya a PATH-BRIDGE és
   a planáris szeletelő között eltér (`AI-01`).
5. **P1 státusza.** A `P1` `DONE`, de a bizonyítékai a MATH-03 óta élő
   újrafelhasználásra `LEGACY_UNVERIFIABLE` minősítésűek (történeti olvasásra
   érvényesek).

### TASK-STABILIZE-01 rögzítések (2026-11-30)

Tömör, tényleges állapotmátrix. A részletek a [riportban](../TASK-STABILIZE-01_REPORT.md), a
[függőségi/blokkoló-leltárban](../../../headless_results/task_stabilize_01/dependency_blockers.md)
és a [teszt-/szerződésmátrixban](../../../headless_results/task_stabilize_01/test_contract_matrix.md)
vannak. Az állapotjelölések nem változtak; a `VERSIONED` csak tag-identitással igazolt helyen áll.

| Feladat | Bekötés (importgráf) | Állapot | Friss bizonyíték (2026-11-30) |
|---|---|---|---|
| M01–M06 | élő; M06 `ROUNDED` opt-in | `VERSIONED` (`math-01-06` → `be68b55`) | gyermekek 14/28/29/18/22/14 OK; smoke: planáris doboz 9/9 |
| M07, M08 | élő (planáris) | M07 `VERIFIED` + EVOLVE/VIS `PARTIAL`; M08 teljesítmény `PARTIAL`; `VERSIONED` (`math-01-08` → `866fd3f`) | gyermekek 14/14 OK |
| M09–M11, M11B, M16 | élő (M10, M11 csak kifejezett választással) | `VERSIONED` (`math-01-16` → `a964bdf`) | gyermekek 16/16/16/10/7 OK |
| M12 | önálló, nincs hívó | kernel `VERIFIED`, bekötés `PLANNED`, `VERSIONED` | gyermek 12 OK; becslés ≠ korlát (P5) |
| M13–M15 | opt-in/diagnosztika (M18–M20) | kernel `VERIFIED`, bekötés `PLANNED`, `VERSIONED` | gyermekek 12/9/9 OK; az M14-et a tanúsítványút nem importálja (P5) |
| M16B | élő javítás (a GUI kiértékelője is) | szűkített `VERIFIED`, nem `VERSIONED` | gyermek 8 OK; P6 OK; GUI `NOT_RUN` |
| M17 | önálló opt-in, nincs hívó | szűkített `VERIFIED`, nem `VERSIONED` | gyermek 9 OK (0 kihagyás); hézag-kompromisszum 1,50 → 0,25 mm nyitott döntés |
| M18, M19 | opt-in (M18 → M19 → M20) | szűkített `VERIFIED`, nem `VERSIONED` | gyermekek 16/21 OK; smoke: tórusz 41/41 `VALID`, M19 tartalom-hash bitazonos |
| M20 | önálló opt-in, nincs hívó | adapter szűkített `VERIFIED`, integráció `PARTIAL`, nem `VERSIONED` | gyermek 13 OK; smoke: vízszintes, szimultán, negatív, tórusz 39/39 ellenőrzés OK |

**Megállapítások (javítás nélkül):**

- A 22 MATH-burkolóból 19 csak a kilépési kódot nézi, 3 (M18–M20) a pontos darabszámot is,
  és egyik sem a gyermek kihagyásait. Az M20 riport „a burkoló ellenőrzi a darabszámot”
  állítása tehát csak 3 burkolóra igaz. A friss közvetlen gyermekfutás mind a 22-re igazolja
  a darabszámot, és azt, hogy nincs kihagyás.
- A `tests/test_reference_layer_sequence.py` (19 teszt) és a `tests/test_reference_plane_slicing.py`
  (9 teszt) a v2.0.11 másolatot teszteli, nem az aktív v2.0.12 modult. Ez elavult lefedettség.
- A meglévő tesztkészlet főleg legacy/alapértelmezett geometrián fut; nem teljes config-v1.2
  regresszió. A célzott v1.2-részhalmaz (P1/P2) OK.
- A config-v1.2 bemenet `TRUNCATED`, a `collision_policy` hiányzik. Hiányzó geometria:
  `frame_posts`, `z_carriage_1…3`, `telescope_1…3`.
- `PATH-REVALIDATE-01` és `EXTRUSION-SYNC-01` továbbra is `PLANNED`; friss bizonyíték nem oldja fel őket.

## Ellenőrzési napló

| Dátum | Csomópont/feladat | Művelet | Eredmény | Megjegyzés |
|---|---|---|---|---|
| 2026-11-30 | TASK-SOURCE-FIX-01 | EVAL-CACHE-01: egzakt float64 gyorsítótár-kulcs, nem véges kérés elutasítása kulcs nélkül, verziózott perzisztens névtér; előtte/utána reprodukció döntési határon | 2 megerősített hiba javítva (hamis `SAFE` a kerekített kulcson; nem véges előző állapot rossz besorolása); célzott regresszió 14 futás / 219 teszt OK, 0 kihagyás; az új teszt a régi forráson 10/13 hibát ad | [Riport](../TASK-SOURCE-FIX-01_REPORT.md); csak `path_point_evaluator.py` és egy új teszt; teljes regresszió `NOT_RUN` (TEST-STALE/HARDEN után); nem `VERSIONED`; `NOT_QUALIFIED` |
| 2026-11-30 | TASK-STABILIZE-01 | A teljes MATH-01–20 rendszer auditja (pillanatkép, import, szerződések, tesztrendszer), friss motor-regresszió egyszer, 22 MATH-gyermek közvetlenül, config-v1.2 részhalmaz, smoke-mátrix, gráffrissítés | pipeline 179 / machine 325 / learning 133 OK, 1144 s; gyermekek 327/0 kihagyás; próbák 25/25; smoke 6/6 | [Riport](../TASK-STABILIZE-01_REPORT.md); forrásmódosítás 0; állapotok nem emelkedtek; CHECKPOINT-04 javaslat kész (staging nincs); GUI/render `NOT_RUN`; `NOT_QUALIFIED` |
| 2026-11-27 | MATH-07–20 | Vázlatok és riport-sablonok létrehozva | `READY` | Futtatás külön utasításra |
| 2026-11-27 | CHECK-ARCH-01 | `ARCHITECTURAL_INVARIANTS` fejezet, tervezett csomópontok, ellentmondások | `DOC PASS` | Csak dokumentáció; nem implementációs PASS. [Riport](../CHECK-ARCH-01_REPORT.md) |
| 2026-11-29 | TASK-MATH-20 | Szimultán öttengelyes ág, korlátos integráció: `NONPLANAR_MOTION_BRIDGE_V1` (M19 → IK/FK → fix pózú szakasz → 02.7.6B gépi tanúsítvány → munkadarab `WorkpieceModel` / `TIP_PLANE_SEPARATION_V1`), vízszintes, lejtős, szimultán-utazás, negatív és tórusz-esetek | adapter szűkített `VERIFIED`, integráció `PARTIAL`; 13 új teszt; végső regresszió pipeline 179 / machine 325 / learning 133 OK, 0 kihagyás, 879 s; mind a 22 MATH-burkoló `ok` | [Riport](../TASK-MATH-20_REPORT.md); szimultán lerakás és időtörvény `UNRESOLVED`, élő bekötés `PLANNED`, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | TASK-MATH-19 | Többrétegű lerakás nemsík rétegeken: `NONPLANAR_DEPOSITION_V1` opt-in modell (M18 rétegsáv-tábla, szál/tető/TCP, M06 anyag, időrendi teljes alsólap-lefedés, anyagütközés, TCP-behatolás, csomó-átmenet blokkolva, M10-adapter valós STL-hez) | szűkített `VERIFIED`: 21 új teszt (1 discovery-burkoló, várt 21 > 0, kilépés 0); érintett meglévő teszt nincs (manifest: csak 2 új + a váz); tórusz 12/218 elfogadva, `PARTIAL` | [Riport](../TASK-MATH-19_REPORT.md); teljes regresszió `NOT_RUN` (M20), élő bekötés `PLANNED`, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | TASK-MATH-18 | Görbült rétegek: `NONPLANAR_HEIGHT_FIELD_V1` opt-in kernel (darabonként affin profil-magasságmező, lapfelosztás + egzakt lineáris metszés, M01/M02/M05/M07/M13 újrahasznosítva, M12/M15 diagnosztika), nagy motor-regresszió egyszer a végleges forráson | szűkített `VERIFIED`: 16 új teszt OK; pipeline 177 / machine 325 / learning 133 OK, 0 kihagyás, 1718 s; tórusz 41/41 `VALID` | [Riport](../TASK-MATH-18_REPORT.md); bekötés `PLANNED`; GUI/render `NOT_RUN`; `NOT_QUALIFIED` |
| 2026-11-29 | MATH-01–06 | Gráf-metaadat: `math-01-06` annotált tag (`c5edfaa3…` → `be68b55`) ellenőrizve (őse a HEAD-nek, a 6 riport a commitban) | `VERSIONED` (`math-01-06` → `be68b55`) | TASK-MATH-18 G0; az M07/M08 `PARTIAL` és a `PLANNED` állapotok változatlanok |
| 2026-11-29 | TASK-MATH-17 | Globális pályaoptimalizálás: `GLOBAL_ROUTE_V1` opt-in kernel (sorrend + varrat, E=0 XY utazás), egzakt felsorolás / determinisztikus lokális keresés, élő EVOLVE-03/PATH-BRIDGE validáló friss tanúsítvánnyal | szűkített `VERIFIED`: 9 új teszt OK; valós STL 3/3 `IMPROVED` (élő `FEASIBLE`); alapértelmezett bekötés `PLANNED` | [Riport](../TASK-MATH-17_REPORT.md); nincs GUI/render, nincs teljes regresszió; `NOT_QUALIFIED` |
| 2026-11-29 | TASK-MATH-16B | Kiértékelő-higiénia: F2 kernel a privát másolaton, F3 atomikus cache-invalidálás, F4 nem véges fej elutasítása | szűkített `VERIFIED`: 8 új + 67 érintett teszt OK; előtte/utána reprodukció | [Riport](../TASK-MATH-16B_REPORT.md) |
| 2026-11-29 | TASK-CHECKPOINT-03 | M09–M16 + M11B pillanatkép commit + annotált tag (85 útvonal) | `VERSIONED` (`math-01-16` → `a964bdf`) | `a964bdf53374491d0c3baadadefc3285d404700e`, tag-objektum `2eb9d1e4…`; a PARTIAL/PLANNED állapotok változatlanok; ellenőrizve az M17 pre-flightban |
| 2026-11-29 | TASK-MATH-10 | Perimeter-középvonal eltolása (`perimeter_offset.py`), opt-in bekötés a planáris szeletelőbe | szűkített `VERIFIED`: M10 16/16, pipeline 15/15, M06 generátor 5/5, alapértelmezés 5/5 bitazonos, geometria ALL_OK | [Riport](../TASK-MATH-10_REPORT.md); teljes regresszió elhalasztva |
| 2026-11-29 | TASK-MATH-11 | Rétegeltolási heurisztika: jelöltpontozás tömbökön, közös támaszindex, egzakt megállás, vektorizált szerszámtengely; inset-eltolás audit | szűkített `VERIFIED`: M11 16/16 + burkoló 1/1, pipeline 15/15, M09 integráció 3/3, M10 integráció 4/4, M06 generátor 5/5; bázis 32/32 bitazonos, orákulum 28/28 | [Riport](../TASK-MATH-11_REPORT.md); teljes regresszió elhalasztva |
| 2026-11-29 | TASK-MATH-11B | Geometria-megőrző rétegigazítás: új alapértelmezés, explicit legacy, szakasz-alapú támaszmetrika | szűkített `VERIFIED`: M11B 10/10 + burkoló 1/1, M11 16/16, pipeline 15/15, M09 integráció 3/3, M10 integráció 4/4, M06 generátor 5/5; legacy 18/18 bitazonos, geometria ALL_OK 18/18 | [Riport](../TASK-MATH-11B_REPORT.md); alapértelmezés-váltás, teljes regresszió elhalasztva |
| 2026-11-29 | TASK-MATH-12 | Adaptív numerikus integrálás: önálló `ADAPTIVE_SIMPSON_V1` kernel, pályahossz/térfogat/E, analitikus referenciák, egyenletes összevetés, fail-closed szerződés | kernel szűkített `VERIFIED`: M12 12/12 + burkoló 1/1; G0 gép/tanuló planáris esetek 4/4 az M11B alapértelmezés után; aktív bekötés `PLANNED` | [Riport](../TASK-MATH-12_REPORT.md); teljes regresszió elhalasztva |
| 2026-11-29 | TASK-MATH-13 | Adaptív pályafelbontás: önálló `CERTIFIED_CHORD_SUBDIVISION_V1` kernel (egyenes / Bézier / körív / hívói korlát), kötelező töréspontok, fail-closed szerződés; élő densify audit és bitazonos reprodukció | kernel szűkített `VERIFIED`: M13 12/12 + burkoló 1/1; meglévő teszt nem érintett (élő kód változatlan); bekötés `PLANNED`; teljes regresszió elhalasztva, nem `VERSIONED`, `NOT_QUALIFIED` | [Riport](../TASK-MATH-13_REPORT.md) |
| 2026-11-29 | TASK-MATH-14 | Analitikus Jacobi-mátrix: önálló `TRIPOINT_5AXIS_JACOBIAN_V1` (5-tengelyes és ágy-IK, `g`- és pózalak, explicit inverz), két profil, centrális differenciás lépés-söprés, polár degeneráció, fail-closed szerződés | kernel szűkített `VERIFIED`: M14 9/9 + burkoló 1/1; meglévő teszt nem érintett (élő kód változatlan); bekötés `PLANNED`; teljes regresszió elhalasztva (`M16`-ig), nem `VERSIONED`, `NOT_QUALIFIED` | [Riport](../TASK-MATH-14_REPORT.md) |
| 2026-11-29 | TASK-MATH-15 | Folytonos orientációinterpoláció: önálló `SLOPE_LINEAR_ORIENTATION_V1`, `JOINT_LINEAR`-egyezés két profilon, főkör-nyomvonal, sebességtörvény-összevetés, M14 láncszabály-ráta, `config-v1.2` Z-datum audit | kernel szűkített `VERIFIED`: M15 9/9 (burkoló nem futott újra); meglévő teszt nem érintett (élő kód változatlan); bekötés `PLANNED`; teljes regresszió elhalasztva (`M16`), nem `VERSIONED`, `NOT_QUALIFIED` | [Riport](../TASK-MATH-15_REPORT.md) |
| 2026-11-29 | TASK-MATH-16 | Geometriai és ütközési kernelek: audit, `MATERIAL_CANDIDATE_INDEX_V1` (élő, referenciával azonos), nagy motor-regresszió egyszer a végleges forráson | `VERIFIED` + élő integráció: M16 7/7; pipeline 174 / machine 325 / learning 133 OK, 0 kihagyás, 852 s; M09 motor-G3 lezárva; GUI/render `NOT_RUN` | [Riport](../TASK-MATH-16_REPORT.md); nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | TASK-MATH-09 FINAL CHECK | Szubnormális `r²` kernelhiba reprodukálva és javítva (`r² < float64.tiny` → teljes keresés), 2 célzott teszt | M09 16/16, igazítási tesztek 3/3; `PARTIAL` marad | Szeletelőből nem elérhető (`r ≥ 1e-6`); benchmark-bizonyíték változatlan; teljes regresszió elhalasztva |
| 2026-11-29 | TASK-MATH-09 | Fix sugarú rácsos támasztókeresés (`point_grid.py`), `_point_coverage_xy` bekötés | helyesség `PASS`, teljesítmény `PASS` (célzott), G3 függőben → `PARTIAL` | [Riport](../TASK-MATH-09_REPORT.md); regresszió felhasználói döntéssel kihagyva |
| 2026-11-28 | TASK-CHECKPOINT-02 | M07/M08 pillanatkép commit + annotált tag | `VERSIONED` | `866fd3fd81e9b8947b146dcf46b1f9134dfa8c0e`, tag `math-01-08`; a PARTIAL állapotok változatlanok |
| 2026-11-28 | TASK-MATH-08 | Kötegelt Z-intervallum-index (`triangle_index.py`), planáris + raszter bekötés | helyesség `PASS`, teljesítmény `PARTIAL` | [Riport](../TASK-MATH-08_REPORT.md); `SEAM-SYNC-01` `PLANNED` |
| 2026-11-28 | TASK-MATH-07 | Geometriai varratkernel (`seam_selection.py`), planáris szeletelő bekötése; 02B/03 változatlan | `PASS` | [Riport](../TASK-MATH-07_REPORT.md); commit/tag jóváhagyásra vár |
| 2026-11-27 | TASK-CHECKPOINT-01 | G0–G2: állapotok, tervezett csomópontok a gráfban, rögzítések | lásd riport | [Riport](../TASK-CHECKPOINT-01_REPORT.md); commit/tag jóváhagyásra vár |

## Működési szabály

Ez a fájl az állapot- és függőségellenőrzés helye. Egy csomópont állapotát
csak friss bizonyíték alapján szabad `DONE` értékre váltani; a tényleges
futtatás nem következik automatikusan a jelölőnégyzetek módosításából.
