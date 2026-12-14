# TASK-MATH · részletes gráfos ellenőrzési pont

Ez a fájl a `flowchart TD1` alapján készült részletes matematikai
ellenőrzési pont. A gráfban a nyíl közvetlen előfeltételt jelent. Egy feladat
csak akkor zárható le, ha minden közvetlen előfeltétele lezárt, és a saját
ellenőrzése is bizonyítékot kapott.

## Aktuális munkapont

- **Utolsó feladat:** `M20` · Szimultán öttengelyes szeletelés (`TASK-MATH-20`), előtte `M19` · Többrétegű anyaglerakás, `M18` · Görbült rétegek, `M17` · Globális pályaoptimalizálás és `M16B` · Kiértékelő-higiénia
- **Állapot:** `M20` opt-in adapter szűkített `VERIFIED`, integráció `PARTIAL` (G0–G3, 2026-11-29, [riport](../TASK-MATH-20_REPORT.md)): `NONPLANAR_MOTION_BRIDGE_V1` az M19-rekordokat a valós config-v1.2 IK/FK-n, a változatlan 02.7.6B gépi tanúsítványon és a munkadarab-ellenőrzésen át vezeti; fix orientációjú lerakás igazolt, szimultán utazás gépi szinten tanúsított (anyag mellett munkadarab `UNRESOLVED`), szimultán lerakás és időtörvény `UNRESOLVED`/`PLANNED`; végső motor-regresszió pipeline 179 / machine 325 / learning 133 OK, mind a 22 MATH-burkoló `ok`. **A sorozat M20-hoz érése nem kész vagy nyomtatható szeletelő.** `M19` szűkített `VERIFIED` modell-részhalmaz (G0–G3 scoped, 2026-11-29, [riport](../TASK-MATH-19_REPORT.md)): opt-in `NONPLANAR_DEPOSITION_V1` időrendi többrétegű lerakási modell az M18 rétegein (rétegsáv ≠ középvonal-távolság ≠ normálvastagság, szál/tető/TCP, M06 anyag, teljes alsólap-lefedés, csomó-átmenet blokkolva); 21 új teszt, teljes regresszió `NOT_RUN` (M20); élő bekötés, felületi pálya és mozgás `PLANNED`. `M18` szűkített `VERIFIED` (G0–G3, 2026-11-29, [riport](../TASK-MATH-18_REPORT.md)): opt-in `NONPLANAR_HEIGHT_FIELD_V1` nemsík referencia-rétegsorozat a változatlan STL-en; élő bekötés `PLANNED`; a nagy motor-regresszió (pipeline 177 / machine 325 / learning 133 OK) az `M16B`/`M17` függő regresszióját is lezárta. `M17` szűkített `VERIFIED` (G0–G3, 2026-11-29, [riport](../TASK-MATH-17_REPORT.md)): opt-in `GLOBAL_ROUTE_V1` (sorrend + varrat, E=0 XY utazás), élő EVOLVE-03/PATH-BRIDGE validálóval; alapértelmezett bekötés `PLANNED`. `M16B` szűkített `VERIFIED` ([riport](../TASK-MATH-16B_REPORT.md)). Egyik sem `VERSIONED`; fizikai állapot `NOT_QUALIFIED`
- **Előző:** TASK-CHECKPOINT-03: `M09`–`M16` + `M11B` `VERSIONED` (`math-01-16` → `a964bdf`), tag-objektum `2eb9d1e4…` (ellenőrizve a tényleges commitból). `M07`/`M08` `VERSIONED` (`math-01-08` → `866fd3f`) változatlan
- **Stabilizálás:** `TASK-STABILIZE-01` (2026-11-30, [riport](../TASK-STABILIZE-01_REPORT.md)).
  - Friss motor-regresszió a fagyasztott forráson: pipeline 179 / machine 325 / learning 133 OK.
  - Mind a 22 MATH-gyermek egyszer közvetlenül is lefutott, a burkolóval azonos módon:
    M01 14, M02 28, M03 29, M04 18, M05 22, M06 14, M07 14, M08 14, M09 16, M10 16, M11 16,
    M11B 10, M12 12, M13 12, M14 9, M15 9, M16 7, M16B 8, M17 9, M18 16, M19 21, M20 13.
    Összesen 327 teszt, 0 kihagyás, mind kilépés 0.
  - A korábbi „teljes regresszió elhalasztva” megjegyzések (M10–M15) történetiek; ezeket a
    friss futás lefedi. Állapotváltozást nem jelent.
  - A burkolók közül csak az M18–M20 ellenőrzi a gyermek-darabszámot; kihagyást egyik sem.
  - Az M07/M08 `VERSIONED` jelölése a tag tartalmából igazolva.
- **Következő:** `TASK-CHECKPOINT-04` (M16B + M17 + M18 + M19 + M20 + STABILIZE-01), csak
  jóváhagyással. Fizikai nyomtatás nem. Az M12–M15 és az M17–M20 élő (alapértelmezett)
  bekötése `PLANNED`
- **Következő lépés:** implementáció → célzott teszt → integrációs ellenőrzés → riport
- **Futtatás:** csak külön utasításra

### Graph-ready és aktuális munkapont

A gráf alapján több feladatnak már teljesülnek a közvetlen előfeltételei:
`M07`, `M10`, `M12` és `M14`. A projekt kijelölt sorrendje azonban jelenleg
`M07`-tel kezdődik; ezért a többi feladat `WAITING`, nem pedig `NEXT`.

## Állapotjelölések

| Jelölés | Jelentés |
|---|---|
| `DONE` | A feladat és a szükséges bizonyítékok lezárva |
| `VERIFIED` | Friss tesztbizonyítékkal ellenőrzött; `VERSIONED` (commit + tag) függőben |
| `NEXT` | A kijelölt következő munkapont |
| `WAITING` | Előfeltétel vagy tudatos munkasorrend miatt várakozik |

## Forrásgráf

```mermaid
flowchart TD
    M01[01 Rétegmagasság és extrúzió]
    M02[02 Kontúrtopológia]
    M03[03 Modellazonosság]

    M03 --> M04[04 Geometriai cache]
    M02 --> M05[05 Lyukhelyes infill]
    M01 --> M06[06 Extrúziós keresztmetszet]
    M05 --> M06

    M02 --> M07[07 Determinisztikus varratpont]
    M04 --> M08[08 Háromszögek indexelése]
    M08 --> M09[09 Páronkénti pontkeresés leváltása]
    M02 --> M10[10 Perimeter offset]
    M10 --> M11[11 Rétegeltolási heurisztika]

    M06 --> M12[12 Adaptív numerikus integrálás]
    M12 --> M13[13 Adaptív pályafelbontás]

    K[Gépkinematikai modell] --> M14[14 Analitikus Jacobi-mátrix]
    M14 --> M15[15 Folytonos orientációinterpoláció]
    M09 --> M16[16 Geometriai és ütközési kernelek]
    M13 --> M16

    M07 --> M17[17 Globális pályaoptimalizálás]
    M15 --> M17
    M16 --> M16B[16B Kiértékelő-higiénia]
    M16B --> M17

    M11 --> M11B[11B Geometria-megőrző igazítás]
    M11B --> M18[18 Görbült rétegek]
    M15 --> M18
    M18 --> M19[19 Többrétegű anyaglerakás]
    M12 --> M19

    M17 --> M20[20 Szimultán öttengelyes szeletelés]
    M19 --> M20
    M16 --> M20

    classDef done fill:#d5efdf,stroke:#299764,color:#14532d
    classDef next fill:#fdf0be,stroke:#d6a11e,color:#795400
    classDef waiting fill:#e8eaed,stroke:#9299a3,color:#404650
    classDef partial fill:#dce9fc,stroke:#4684d4,color:#194780

    class M01,M02,M03,M04,M05,M06,M07,M09,M10,M11,M11B,M12,M13,M14,M15,M16,M16B,M17,M18,M19,K done
    class M08,M20 partial
```

## Közvetlen függőségi mátrix

| Feladat | Közvetlen előfeltételek | Forrási státusz | Ellenőrzési értelmezés |
|---|---|---|---|
| `M01` | – | `DONE`; `VERSIONED` (`math-01-06` → `be68b55`) | Alapfeladat lezárva |
| `M02` | – | `DONE`; `VERSIONED` (`math-01-06` → `be68b55`) | Alapfeladat lezárva |
| `M03` | – | `DONE`; `VERSIONED` (`math-01-06` → `be68b55`) | Alapfeladat lezárva |
| `M04` | `M03` | `DONE`; `VERSIONED` (`math-01-06` → `be68b55`) | Modellazonosság után engedélyezett |
| `M05` | `M02` | `DONE`; `VERSIONED` (`math-01-06` → `be68b55`) | Kontúrtopológia után engedélyezett |
| `M06` | `M01`, `M05` | `DONE`; `VERSIONED` (`math-01-06` → `be68b55`) | Réteg- és infill-matematika után engedélyezett |
| `M07` | `M02` | `DONE` (planáris `VERIFIED`; EVOLVE/VIS integráció `PARTIAL`, `SEAM-SYNC-01` `PLANNED`); `VERSIONED` (`math-01-08` → `866fd3f`; a tag tartalma ellenőrizve, STABILIZE-01) | Közvetlen topológiai függés: `M02`; végrehajtási alap: igazolt és verziózott `M01`–`M06` (a vázlat `PREREQUISITES` értéke ezt tükrözi) |
| `M08` | `M04` | `PARTIAL`; `VERSIONED` (`math-01-08` → `866fd3f`; a tag tartalma ellenőrizve, STABILIZE-01) | Helyesség `VERIFIED` (bitazonos kimenet, pontos jelöltkészlet); teljesítménycél nem teljesült (zajon belül) |
| `M09` | `M08` | `VERIFIED` (motor-G3 lezárva 2026-11-29, `M16` regresszió); `VERSIONED` (`math-01-16` → `a964bdf`) | Helyesség `VERIFIED` (bitazonos orákulum 49/49, 16 teszt, szubnormális `r²` javítva); teljesítmény a célzott terhelésen; G3: az M01–08 célzott fájlok és a pipeline/machine/learning csomag friss futása a mostani forráson (pipeline 174 / machine 325 / learning 133 OK, 0 kihagyás, 852 s); GUI/render `NOT_RUN` (audit: nem érintett) |
| `M10` | `M02` | szűkített `VERIFIED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Opt-in `HALF_WIDTH_INSET_V1` (`w/2`, miter ≤ 2d, pozitív körüljárási unió); alapértelmezés bitre változatlan; M10 16/16, pipeline 15/15, M06 generátor 5/5; teljes regresszió elhalasztva |
| `M11` | `M10` | szűkített `VERIFIED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Jelöltpontozás tömbökön + közös támaszindex + egzakt 1,0-s megállás + vektorizált szerszámtengely; bázis 32/32 bitazonos, orákulum 28/28, M11 16/16; inset-eltolás audit; célfüggvény-korlátok nyitottak; teljes regresszió elhalasztva |
| `M11B` | `M11` | szűkített `VERIFIED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Alapértelmezés `GEOMETRY_PRESERVING_V1`: XY minden rétegben/pályafajtában változatlan (18/18 eset), inset 0,2 mm minden rétegben; legacy explicit, M11-gyel bitazonos (18/18); új szakasz-lefedettségi támaszmetrika; M11B 10/10; teljes regresszió elhalasztva |
| `M12` | `M06` | szűkített `VERIFIED` (kernel); bekötés `PLANNED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Önálló `ADAPTIVE_SIMPSON_V1`: analitikus referenciák (sima esetek ≤ 1,8e-12 relatív hiba `rel_tol = 1e-10`-nél), szigorodó tűrés, fail-closed kódok, állandó `A`/egyenes szakasz ≤ 1 ulp az M06-tal; aktív hívó nincs; M12 12/12 + burkoló 1/1, G0 gép/tanuló planáris esetek 4/4; teljes regresszió elhalasztva |
| `M13` | `M12` | szűkített `VERIFIED` (kernel); bekötés `PLANNED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Önálló `CERTIFIED_CHORD_SUBDIVISION_V1`: `M·h²/8` + csúcs-kerekítés ≤ tűrés egzakt racionális teszttel; körív (szagitta-referencia), parabola (szoros korlát), köbös Bézier (adaptív ≤ globális egyenletes húrszám), adverzális szinusz (csak-középpont elfogadás hibás), fail-closed kódok; egyenes szakaszon az élő densify bitre reprodukálva (2 valós háló, 2477 + 10755 pont); 12 új teszt; orientációs tűrés (`M15`) és ütközés (`M16`) nincs benne |
| `M14` | `K` · gépkinematikai modell | szűkített `VERIFIED` (kernel); bekötés `PLANNED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Önálló `TRIPOINT_5AXIS_JACOBIAN_V1`: `∂q/∂(p, g)` és `∂q/∂(p, θ, φ)` (5×5), ágy-IK 3×3, explicit előre-Jacobi; az élő `apply_local_target` / `inverse_kinematics` / `forward_kinematics` centrális differenciáival ≤ 1,2e-8 / 2,5e-10 / 6e-11 (lépés-söprés), kompozíció ≤ 5e-14, `Zᵢ − Zⱼ` identitás egzakt, 0° dőlés `POLAR_DEGENERATE`, fail-closed kódok; 9 új teszt; a `GEOM_BOUND_V2` tanúsított korlát változatlan |
| `M15` | `M14` | szűkített `VERIFIED` (kernel); bekötés `PLANNED`; `VERSIONED` (`math-01-16` → `a964bdf`) | Önálló `SLOPE_LINEAR_ORIENTATION_V1`: lejtés-lineáris interpoláció = a végrehajtott `JOINT_LINEAR` orientációja (≤ 4,2e-17); egzakt végpontok, egységnormálisok, a kisebb főkör-ív nyomvonala (≤ 1,1e-16), monoton szög a kezdőponttól, `θ(u) ≤ max(θ0, θ1)`; 359°→1° rövid úton, ellentétes azimutok a vízszintesen át; független referenciák; M14 láncszabály-ráta = centrális differencia (~1e-9 mm/u); fail-closed kódok; 9 új teszt; Z-datum `CONSISTENT` |
| `M16` | `M09`, `M13` | `VERIFIED` + élő integráció; `VERSIONED` (`math-01-16` → `a964bdf`) | `MATERIAL_CANDIDATE_INDEX_V1`: vektorizált jelöltszűrés δ-korláttal (2⁻⁴⁶·skála), a jelöltekre a változatlan referencia-cella és -bucket-teszt → azonos eredmény (7 új teszt, 2 profil, kiértékelő bitazonos, 1,2–2× gyorsabb); tanúsított mozgáskorlátok érintetlenek; az `M13` feltételei (körív libm, `CONDITIONAL` hívói korlát) változatlanok, az M12–M15 nincs bekötve |
| `M16B` | `M16` | szűkített `VERIFIED` (élő hibajavítás); nem `VERSIONED` | F2 kifejezett kernel a privát másolaton; F3 atomikus cache-invalidálás hibás hozzáfűzés után; F4 nem véges fej → `ValueError`, kiértékelő `UNREACHABLE`; 8 új + 67 érintett teszt OK; motor-regresszió lezárva az M18-nál (pipeline 177 / machine 325 / learning 133 OK, 0 kihagyás; GUI/render `NOT_RUN`) |
| `M17` | `M07`, `M15`, `M16` (+ `M16B`) | szűkített `VERIFIED`; alapértelmezett bekötés `PLANNED`; nem `VERSIONED` | Opt-in `GLOBAL_ROUTE_V1`: független szigetek sorrendje + varrat, `M17_E0_TRAVEL_XY_V1`; egzakt felsorolás (bitre = brute force) vagy `NOT_PROVEN` lokális keresés; élő validáló (EVOLVE-03 + PATH-BRIDGE, friss tanúsítvány, időrendi újraértékelés); valós STL 3/3 `IMPROVED`; M15 nem kell (orientáció rögzített); motor-regresszió lezárva az M18-nál (pipeline 177 / machine 325 / learning 133 OK, 0 kihagyás; GUI/render `NOT_RUN`) |
| `M18` | `M11B`, `M15` | szűkített `VERIFIED`; élő bekötés `PLANNED`; nem `VERSIONED` | `NONPLANAR_HEIGHT_FIELD_V1`: darabonként affin profil-magasságmező (`z = φ(d·(x, y)) + s_k`, explicit csomóvonalak, ugró normális jelentve); lapfelosztás + egzakt lineáris metszés; M01 ütemezés, M02/M05/M07 a paramétertérben, M13 tanúsított sima közelítés, M12/M15 diagnosztika, M11B szabály (nincs eltolás); analitikus doboz 0,0, orákulum ≤ 1,1e-14 mm, determinisztikus, S0/S1 redukció; 16 új teszt; nagy regresszió OK |
| `M19` | `M18`, `M12` | szűkített `VERIFIED` (modell-részhalmaz); élő bekötés `PLANNED`; nem `VERSIONED` | `NONPLANAR_DEPOSITION_V1`: M18 rétegsáv-tábla (M01, közös float-határ), részleges sáv és eltérő középvonal-távolság, foltonkénti `h_n = h_k/√(1+m²)`, völgy-csomó távolság-ellenpélda; szál = téglalap-prizma (`BeadSegment`), tető, TCP; M06 `V = A·L` (3D), `ΔE = V/A_fil`, utazás 0 (példa 0,7155417528, eltérés 7e-14); időrendi alátámasztás, anyagütközés, TCP-behatolás külön tengelyen; csomó-átmenet blokkolva; sík redukció = PATH-BRIDGE; tórusz 12/218 elfogadva (`PARTIAL`); az M12 nem kell (állandó integrandus); 21 új teszt; teljes regresszió `NOT_RUN` (M20) |
| `M20` | `M17`, `M19`, `M16` | adapter szűkített `VERIFIED`; integráció `PARTIAL`; nem `VERSIONED` | `NONPLANAR_MOTION_BRIDGE_V1`: M19 szakasz → TCP → `ContourMapper` (IK + FK) → `_fixed_pose_contour` (rögzített motorok, bizonyított pozíciókorlát) → `Motion5DEngine` (4 tanúsítvány) → munkadarab (`WorkpieceModel` / `TIP_PLANE_SEPARATION_V1`, csak álló/eltolódó lemez); vízszintes 2 rétegű terv az asztalról elfogadva; lejtős folt feltételes; szimultán utazás gépi NDV (anyag mellett `UNRESOLVED`); szimultán lerakás `UNRESOLVED`/`PLANNED`; `TIME_LAW_UNRESOLVED`; az M17 nincs bekötve (opt-in marad); 13 új teszt; végső regresszió 179/325/133 OK |

## Ágankénti ellenőrzés

### Alap- és térgeometriai ág

- [x] `M01` · Rétegmagasság és extrúzió
- [x] `M02` · Kontúrtopológia
- [x] `M03` · Modellazonosság
- [x] `M04` · Geometriai cache
- [x] `M05` · Lyukhelyes infill
- [x] `M06` · Extrúziós keresztmetszet

### Alapág állapota (TASK-CHECKPOINT-01)

`M01`–`M06`: `DONE` · `VERIFIED`, `VERSIONED` (`math-01-06` → `be68b55`); a tag és a commit tartalma ellenőrizve (TASK-MATH-18 G0). Riportok:
[01](../TASK-MATH-01_REPORT.md) · [02](../TASK-MATH-02_REPORT.md) ·
[03](../TASK-MATH-03_REPORT.md) · [04](../TASK-MATH-04_REPORT.md) ·
[05](../TASK-MATH-05_REPORT.md) · [06](../TASK-MATH-06_REPORT.md).

### Aktív ág

`M07` követelményei: a 02B `START_VERTEX_RULE`, a `ContourAnchor` és a 03
`SeamProblem` auditja és újrahasznosítása (nincs párhuzamos varratkernel);
geometriai sorrendinvariancia; a meglévő célfüggvény és korlátok megőrzése.
Lezárva (2026-11-28): közös kernel `core/slicing/seam_selection.py`; a 02B/03 bájtra
változatlan (hash-kötött archívum), `tie_break='index'` móddal egyenértékű. Lásd [check.md](check.md#task-checkpoint-01-rögzítések).


- [x] `M07` · Determinisztikus varratpont
  - [x] Reprodukció
  - [x] Matematikai invariánsok
  - [x] Implementáció
  - [x] Célzott teszt
  - [x] Integrációs/regressziós ellenőrzés
  - [x] Riportfrissítés

### Indexelési és geometriai kernel ág

- [x] `M08` · Háromszögek indexelése · helyesség `VERIFIED`, teljesítmény `PARTIAL`
- [x] `M09` · Páronkénti pontkeresés leváltása · `VERIFIED`; motor-G3 lezárva az `M16` regressziójával (GUI/render `NOT_RUN`); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M16` · Geometriai és ütközési kernelek · `VERIFIED`, `MATERIAL_CANDIDATE_INDEX_V1` élő (referencia elérhető); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M16B` · Kiértékelő-higiénia (F2–F4) · szűkített `VERIFIED`; nem `VERSIONED`

**Kapufeltétel:** `M16` csak `M09` és `M13` lezárása után zárható.

### Offset- és rétegág

- [x] `M10` · Perimeter offset · szűkített `VERIFIED` (opt-in; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M11` · Rétegeltolási heurisztika · szűkített `VERIFIED` (célfüggvény-korlátok nyitottak; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M11B` · Geometria-megőrző rétegigazítás · szűkített `VERIFIED` (új alapértelmezés; legacy explicit; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M18` · Görbült rétegek · szűkített `VERIFIED` (opt-in; élő bekötés `PLANNED`; nem `VERSIONED`)
- [x] `M19` · Többrétegű anyaglerakás · szűkített `VERIFIED` (opt-in modell; élő bekötés, felületi pálya, mozgás `PLANNED`; nem `VERSIONED`)

**Kapufeltétel:** `M18`-hoz `M11B` (és így `M11`) és `M15`, `M19`-hez `M18` és `M12` kell.

### Integrálási és pályafelbontási ág

- [x] `M12` · Adaptív numerikus integrálás · kernel szűkített `VERIFIED` (aktív bekötés `PLANNED`; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M13` · Adaptív pályafelbontás · kernel szűkített `VERIFIED` (aktív bekötés `PLANNED`; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)

**Kapufeltétel:** `M13` csak `M12` lezárása után zárható.

### Kinematikai orientációág

- [x] `K` · Gépkinematikai modell
- [x] `M14` · Analitikus Jacobi-mátrix · kernel szűkített `VERIFIED` (aktív bekötés `PLANNED`; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)
- [x] `M15` · Folytonos orientációinterpoláció · kernel szűkített `VERIFIED` (aktív bekötés `PLANNED`; teljes regresszió elhalasztva); `VERSIONED` (`math-01-16` → `a964bdf`)

**Kapufeltétel:** `M15` csak `M14` lezárása után zárható.

### Végső pályaág

- [x] `M17` · Globális pályaoptimalizálás · szűkített `VERIFIED` (opt-in; alapértelmezett bekötés `PLANNED`; nem `VERSIONED`)
- [x] `M20` · Szimultán öttengelyes szeletelés · adapter szűkített `VERIFIED`, integráció `PARTIAL` (szimultán lerakás, időtörvény, élő bekötés nyitott; nem `VERSIONED`)

**Kapufeltétel:** `M17`-hez `M07`, `M15`, `M16`; `M20`-hoz `M17`, `M19`,
`M16` szükséges.

## Fájl- és riportkapcsolatok

| Feladat | Előkészítő script | Riport |
|---|---|---|
| `M07` | [task_math_07.py](../../../scripts/task_math_07.py) | [TASK-MATH-07_REPORT.md](../TASK-MATH-07_REPORT.md) |
| `M08` | [task_math_08.py](../../../scripts/task_math_08.py) | [TASK-MATH-08_REPORT.md](../TASK-MATH-08_REPORT.md) |
| `M09` | [task_math_09.py](../../../scripts/task_math_09.py) | [TASK-MATH-09_REPORT.md](../TASK-MATH-09_REPORT.md) |
| `M10` | [task_math_10.py](../../../scripts/task_math_10.py) | [TASK-MATH-10_REPORT.md](../TASK-MATH-10_REPORT.md) |
| `M11` | [task_math_11.py](../../../scripts/task_math_11.py) | [TASK-MATH-11_REPORT.md](../TASK-MATH-11_REPORT.md) |
| `M11B` | [task_math_11b.py](../../../scripts/task_math_11b.py) | [TASK-MATH-11B_REPORT.md](../TASK-MATH-11B_REPORT.md) |
| `M12` | [task_math_12.py](../../../scripts/task_math_12.py) | [TASK-MATH-12_REPORT.md](../TASK-MATH-12_REPORT.md) |
| `M13` | [task_math_13.py](../../../scripts/task_math_13.py) | [TASK-MATH-13_REPORT.md](../TASK-MATH-13_REPORT.md) |
| `M14` | [task_math_14.py](../../../scripts/task_math_14.py) | [TASK-MATH-14_REPORT.md](../TASK-MATH-14_REPORT.md) |
| `M15` | [task_math_15.py](../../../scripts/task_math_15.py) | [TASK-MATH-15_REPORT.md](../TASK-MATH-15_REPORT.md) |
| `M16` | [task_math_16.py](../../../scripts/task_math_16.py) | [TASK-MATH-16_REPORT.md](../TASK-MATH-16_REPORT.md) |
| `M16B` | [task_math_16b.py](../../../scripts/task_math_16b.py) | [TASK-MATH-16B_REPORT.md](../TASK-MATH-16B_REPORT.md) |
| `M17` | [task_math_17.py](../../../scripts/task_math_17.py) | [TASK-MATH-17_REPORT.md](../TASK-MATH-17_REPORT.md) |
| `M18` | [task_math_18.py](../../../scripts/task_math_18.py) | [TASK-MATH-18_REPORT.md](../TASK-MATH-18_REPORT.md) |
| `M19` | [task_math_19.py](../../../scripts/task_math_19.py) | [TASK-MATH-19_REPORT.md](../TASK-MATH-19_REPORT.md) |
| `M20` | [task_math_20.py](../../../scripts/task_math_20.py) | [TASK-MATH-20_REPORT.md](../TASK-MATH-20_REPORT.md) |

## Lezárási szabály

Egy MATH-feladat akkor váltható `DONE` állapotra, ha:

- minden közvetlen előfeltétele `DONE`;
- a reprodukció és a matematikai szerződés dokumentált;
- a célzott teszt sikeres;
- az érintett regressziók ellenőrzöttek;
- a riport és a mérési eredmények frissültek.

Az állapotjelölés önmagában nem indít futtatást. A futtatás minden esetben
külön utasításra történik.

## Ellenőrzési napló

| Dátum | Csomópont | Művelet | Eredmény | Megjegyzés |
|---|---|---|---|---|
| 2026-11-30 | `M16B` modul (TASK-04 kiértékelő) | TASK-SOURCE-FIX-01: egzakt gyorsítótár-identitás (`EVAL_CACHE_KEY_EXACT_F64_V2`), nem véges kérés elutasítása kulcs nélkül, régi kulcs-névtér elutasítása | hamis `SAFE` a kerekített kulcson megszűnt (legacy és config-v1.2); célzott regresszió 219 teszt OK | [Riport](../TASK-SOURCE-FIX-01_REPORT.md); az M16B állapota nem változott; ujjlenyomatok változatlanok; nem `VERSIONED`; `NOT_QUALIFIED` |
| 2026-11-30 | `M01`–`M20`, `M11B`, `M16B` | TASK-STABILIZE-01: pillanatkép- és szerződésaudit, friss motor-regresszió egyszer, 22 MATH-gyermek közvetlenül, config-v1.2 részhalmaz (P1/P2), smoke-mátrix | pipeline 179 / machine 325 / learning 133 OK; gyermekek 327 teszt, 0 kihagyás; próbák 25/25; smoke 6/6 | [Riport](../TASK-STABILIZE-01_REPORT.md); forrásmódosítás 0; állapotok változatlanok; M07/M08 `VERSIONED` tag-identitással igazolva; GUI/render `NOT_RUN`; `NOT_QUALIFIED` |
| 2026-11-29 | `M20` | `NONPLANAR_MOTION_BRIDGE_V1`: M19-rekordok a valós 5 tengelyes láncon (IK/FK, fix pózú szakasz, 02.7.6B gépi tanúsítvány, munkadarab), szimultán utazás, negatív és tórusz-esetek; végső motor-regresszió | adapter szűkített `VERIFIED`, integráció `PARTIAL`; pipeline 179 / machine 325 / learning 133 OK | [Riport](../TASK-MATH-20_REPORT.md); szimultán lerakás és időtörvény `UNRESOLVED`, élő bekötés `PLANNED`, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | `M19` | `NONPLANAR_DEPOSITION_V1`: időrendi többrétegű lerakási modell nemsík rétegeken, analitikus döntött/sík fixture-ök, anyagtörténet, csomó-fixture, tórusz-adapter | szűkített `VERIFIED` (modell) | [Riport](../TASK-MATH-19_REPORT.md); 21 új teszt (discovery-burkoló, kilépés 0), érintett meglévő teszt nincs, teljes regresszió `NOT_RUN` (M20), élő bekötés `PLANNED`, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | `M18` | `NONPLANAR_HEIGHT_FIELD_V1`: nemsík referencia-rétegek, független orákulum, S0/S1 redukció, M13 sima közelítés, nagy motor-regresszió | szűkített `VERIFIED` | [Riport](../TASK-MATH-18_REPORT.md); pipeline 177 / machine 325 / learning 133 OK; tórusz 41/41 `VALID` (24 nemsík); bekötés `PLANNED` |
| 2026-11-29 | `M01`–`M06` | `math-01-06` tag ellenőrizve | `VERSIONED` (`math-01-06` → `be68b55`) | TASK-MATH-18 G0 gráf-metaadat-javítás |
| 2026-11-29 | `M17` | `GLOBAL_ROUTE_V1`: sorrend + varrat, egzakt / lokális keresés, élő EVOLVE-03/PATH-BRIDGE validáló | szűkített `VERIFIED` | [Riport](../TASK-MATH-17_REPORT.md); két torony 60 → 40, tórusz 4,290 → 4,061, négy torony 178,64 → 120,00 mm; bekötés `PLANNED` |
| 2026-11-29 | `M16B` | F2–F4 reprodukció, javítás, célzott tesztek | szűkített `VERIFIED` | [Riport](../TASK-MATH-16B_REPORT.md); 8 új + 67 érintett teszt OK |
| 2026-11-29 | `M09`–`M16`, `M11B` | TASK-CHECKPOINT-03 commit + annotált tag | `VERSIONED` (`math-01-16` → `a964bdf`) | tag-objektum `2eb9d1e4…`; PARTIAL/PLANNED változatlan |
| 2026-11-29 | `M10` | Perimeter-eltolás kernel + opt-in bekötés, analitikus és valós STL orákulum | szűkített `VERIFIED` | [Riport](../TASK-MATH-10_REPORT.md); teljes regresszió elhalasztva, nem `VERSIONED` |
| 2026-11-29 | `M11` | Második réteg igazítása: olcsóbb, bitazonos kiértékelés; inset-eltolás audit; független kimerítő orákulum | szűkített `VERIFIED` | [Riport](../TASK-MATH-11_REPORT.md); célfüggvény-korlátok nyitottak, teljes regresszió elhalasztva, nem `VERSIONED` |
| 2026-11-29 | `M11B` | Geometria-megőrző alapértelmezés, explicit legacy, ívhossz-alapú szakasz-támaszmetrika | szűkített `VERIFIED` | [Riport](../TASK-MATH-11B_REPORT.md); alapértelmezés-váltás (planáris igazítás), teljes regresszió elhalasztva, nem `VERSIONED` |
| 2026-11-29 | `M12` | Adaptív Simpson-kernel (`ADAPTIVE_SIMPSON_V1`), pályahossz/térfogat/E, analitikus és egyenletes összevetés, fail-closed szerződés | kernel szűkített `VERIFIED`, bekötés `PLANNED` | [Riport](../TASK-MATH-12_REPORT.md); nincs aktív hívó, teljes regresszió elhalasztva, nem `VERSIONED` |
| 2026-11-29 | `M13` | Tanúsított húrfelbontás (`CERTIFIED_CHORD_SUBDIVISION_V1`): egyenes / Bézier / körív / hívói korlát, töréspontok, fail-closed szerződés; élő densify audit és bitazonos reprodukció | kernel szűkített `VERIFIED`, bekötés `PLANNED` | [Riport](../TASK-MATH-13_REPORT.md); nincs aktív hívó, az élő kimenet változatlan, teljes regresszió elhalasztva, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | `M14` | Analitikus 5-tengelyes Jacobi (`TRIPOINT_5AXIS_JACOBIAN_V1`): `g`- és pózalak, ágy-IK, explicit inverz, két profil, véges differenciás lépés-söprés, polár degeneráció, fail-closed szerződés | kernel szűkített `VERIFIED`, bekötés `PLANNED` | [Riport](../TASK-MATH-14_REPORT.md); nincs aktív hívó, élő kód változatlan, teljes regresszió elhalasztva, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | `M15` | Lejtés-lineáris orientációinterpoláció (`SLOPE_LINEAR_ORIENTATION_V1`), `JOINT_LINEAR`-egyezés két profilon, főkör-nyomvonal és sebességtörvény (SLERP / nlerp / polár), Z-datum audit, fail-closed szerződés | kernel szűkített `VERIFIED`, bekötés `PLANNED` | [Riport](../TASK-MATH-15_REPORT.md); nincs aktív hívó, élő kód változatlan, teljes regresszió elhalasztva (`M16`), nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | `M16` | Anyag broad phase: `MATERIAL_CANDIDATE_INDEX_V1` (bizonyítottan azonos a referenciával), audit, nagy motor-regresszió egyszer | `VERIFIED`, élő integráció; pipeline 174 / machine 325 / learning 133 OK, 0 kihagyás, 852 s | [Riport](../TASK-MATH-16_REPORT.md); GUI/render `NOT_RUN`, nem `VERSIONED`, `NOT_QUALIFIED` |
| 2026-11-29 | `M09` | G3 motor-regresszió az `M16` mérföldkőnél (M01–08 célzott fájlok + pipeline/machine/learning, friss) | `PARTIAL` → `VERIFIED` (motor) | GUI/render `NOT_RUN`; a régi benchmark nem futott újra |
| 2026-11-29 | `M09` | FINAL CHECK: szubnormális `r²` hiba javítva, 2 célzott teszt | M09 16/16, igazítás 3/3; `PARTIAL` marad | Teljes regresszió elhalasztva |
| 2026-11-29 | `M09` | Rácsos fix sugarú támasztókeresés, orákulum 49/49, benchmark | helyesség `VERIFIED`, G3 függőben → `PARTIAL` | [Riport](../TASK-MATH-09_REPORT.md); regresszió felhasználói döntéssel kihagyva |
| 2026-11-28 | `M07` | GATE-0…3 PASS, planáris varratkernel | `VERIFIED` (planáris) | EVOLVE/VIS: `SEAM-SYNC-01` `PLANNED` |
| 2026-11-28 | `M07`, `M08` | TASK-CHECKPOINT-02 commit + annotált tag | `VERSIONED` (`math-01-08` → `866fd3f`) | PARTIAL állapotok változatlanok |
| 2026-11-28 | `M08` | Z-intervallum-index, orákulum 40/40, regresszió | helyesség `VERIFIED`, teljesítmény `PARTIAL` | [Riport](../TASK-MATH-08_REPORT.md) |
| 2026-11-27 | `M07` | `check1.md` előkészítve | `READY` | Futtatás külön utasításra |
| 2026-11-27 | `M01`–`M07` | TASK-CHECKPOINT-01 G1: `VERIFIED` jelölés, M07 előfeltétel-értelmezés | lásd riport | [Riport](../TASK-CHECKPOINT-01_REPORT.md) |
