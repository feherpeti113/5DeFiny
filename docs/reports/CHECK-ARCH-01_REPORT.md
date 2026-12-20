# CHECK-ARCH-01 · Architekturális invariánsok dokumentációs integrációja

**Minősítés: dokumentációs PASS. Ez nem implementációs PASS.** Forráskód,
gépprofil, korábbi bizonyíték, commit, tag, G-code és gépmozgás nem változott,
MATH-07 nem indult. A munkafa meglévő módosításai érintetlenek.

## 1. Módosított dokumentumok

| Fájl | Változás |
|---|---|
| [check.md](logics/check.md) | Csak hozzáadás, törölt sor nincs. Új `PLANNED` állapotjelölés; „Részletes MATH-gráf” hivatkozás a `check1.md`-re; `ARCHITECTURAL_INVARIANTS` fejezet (AI-01–05, érintett csomópontok, forrásállapot); tervezett csomópontok (`EXTRUSION-SYNC-01`, `PATH-REVALIDATE-01`, `TASK-CHECKPOINT-01`); nyitott ellentmondások; naplósor |
| [CHECK-ARCH-01_REPORT.md](CHECK-ARCH-01_REPORT.md) | Új, ez a jelentés |

Változatlan maradt:

- a `check.md` gráfja (mermaid-blokk bájtra egyezik a módosítás előttivel);
- a `check1.md` és a `flowchart TD1`;
- minden meglévő állapot, a MATH-sorrend és az `ARCHITECTURAL_INVARIANTS.md`.

## 2. Ellenőrzött szerződések a forrásban

| Szerződés | Forrás | Megállapítás |
|---|---|---|
| MATH-06 kernel | `core/slicing/extrusion_math.py` | `ROUNDED_RECTANGULAR_V1`: `A = h(w − h) + πh²/4`, `0 < h ≤ w`, a z-kerekítési ráhagyással. Az AI-03 `(w − h)·h + πh²/4` képletével azonos. Élő alapértelmezés: `RECTANGULAR_V1`; a lekerekített modell explicit választás. Travel: `E = 0`, `extruding = False`. |
| PATH-BRIDGE | `core/slicing/deposition_process.py` | `RECTANGULAR_BEAD_V1`, `V = w · h_közép · L`, ahol `h_közép` a kezdő és záró támaszmagasság átlaga (lineáris h esetén pontos integrál). `π(d/2)²`. A végpontok a szál **tetejét** jelölik; a fúvókacsúcs `tip_clearance_mm`-mel feljebb van a normális mentén. |
| PATH-POST | `core/slicing/path_post.py:895` | `π d²/4` filamentterület; a PATH-BRIDGE szerződéséhez kötött ellenőrzés. |
| EVOLVE-02B | `core/learning/evolve_layer_travel.py` (`START_VERTEX_RULE`) | Determinisztikus alapválasztás. Az ablak első kontúrja a 0. csúcs (VIS-03 lánckezdet). Minden további kontúr a leképezett csúcsok közül az előző horgonyhoz legközelebbi (plate-keret, euklideszi), egyenlőségnél a legkisebb index. |
| EVOLVE-03 | `core/learning/evolve_deposition.py` (`SeamProblem`) | Optimalizálás a varrat-csúcsindexek felett. Az érvényességet a `seams_valid` és a 02B PathIR biztosítja; a célfüggvény az utazási hossz; az operátorok `seam_shift`, `seam_jump`, `seam_nearest`, `crossover`. Ez az AI-04 három felelősségét már szétválasztja. |
| Planáris szeletelő | `core/slicer.py` | Nincs varratválasztás. A kerület kezdőpontja a hálóháromszögek forrássorrendjéből adódik (`connect_segments(preserve_order=True)`). A MATH-03 reprezentációhoz képest determinisztikus, de geometriailag nem. A pontok `z` értéke a réteg középsíkja. |

## 3. Meglévő, újrahasznosítható algoritmusok

Az elvek szerinti besorolás ebben a feladatban **nem igazolt**: azt jelzi, hol
érdemes kezdeni, nem azt, hogy a szint szerződését teljesíti.

| Elv / szint | Meglévő elem | Megjegyzés |
|---|---|---|
| AI-04, MATH-07 | EVOLVE-02B `START_VERTEX_RULE` és a `ContourAnchor`; az EVOLVE-03 `SeamProblem.seams_valid` | Determinisztikus alapválasztás és érvényesség már létezik; a MATH-07 ezekre építhet |
| LOD-0 | MATH-02 validált kontúrgyűrűk és nesting; MATH-05 `ScanRegion` | Középvonal és topológia |
| LOD-1 | MATH-05 kapszula-kivonás (pontos euklideszi távolság a középvonaltól) | Egyenesenként, 2D-ben |
| LOD-2 | `collision.py` egységes térbeli hash, `deposition_geometry` AABB-index | Konzervatív szűrés |
| LOD-2 köztes állapotok | `machine/motion_bound.py` GEOM_BOUND_V2, `motion_5d` folytonos ellenőrző | A szakasz köztes állapotait is lefedi (korábbi riportok szerint) |
| LOD-3 | `deposition_geometry` OBB-prizma és középvonal-tanú, MATH-02 egzakt racionális orientáció | Lokális pontosítás |
| AI-03 | `extrusion_math.CrossSection` és `CrossSectionCache` | Állandó keresztmetszet; integrálás nincs |
| AI-05 | MATH-03 `mesh_identity`, MATH-04 `SliceCacheKey` | Modellazonosság és verziózott cache |

## 4. Eltérések és ellentmondások (nem feloldva)

1. **Két gráf.** A feladat a `check.md` két gráfjáról beszél, de a `check.md`
   egyet tartalmaz; a második a `check1.md`-ben és a `flowchart TD1`-ben van.
   Mindkettőt megőriztem, és a `check.md`-ből hivatkozom a másodikra.
2. **TCP vagy középvonal (AI-01).** A PATH-BRIDGE pontjai a szál tetejét, a
   planáris szeletelő pontjai a réteg középsíkját írják le; az utóbbi jelentése
   nincs kimondva. A koordinátaszerződés a két rendszer között eltér.
3. **Két élő extrúziós szerződés (AI-03).** A planáris ág `extrusion_math`
   (alapértelmezés `RECTANGULAR_V1`), a PATH-BRIDGE/POST `RECTANGULAR_BEAD_V1`. Az
   AI-03 nem rögzíti, melyik modell legyen az élő alapértelmezés; ez az
   `EXTRUSION-SYNC-01` döntése.
4. **D3 állapota.** A `check.md` a VIS-03-at `WAITING`-nek jelöli, holott a
   rétegsorozat-modul és GUI-ja működik. Az állapotot nem változtattam.
5. **MATH-07 előfeltételei.** A `check1.md` szerint `M07 ← M02`, a
   `scripts/task_math_07.py` vázlat `PREREQUISITES` értéke MATH-01–06.
6. **P1 `DONE`.** A PATH-BRIDGE-01C bizonyítékai a MATH-03 óta élő
   újrafelhasználásra `LEGACY_UNVERIFIABLE` minősítésűek. Történeti olvasásra
   érvényesek; élő használathoz `PATH-REVALIDATE-01` kell.
7. **Három varratforrás (AI-04).** EVOLVE-02B, EVOLVE-03 és az implicit planáris
   kezdőpont. A planáris kezdőpont geometriailag nem determinisztikus (a
   háromszögsorrendtől függ).

Korrekció: egy korábbi szóbeli áttekintésben a `scripts/task_math_07.py`
hiányzását feltételeztem. A fájl létezik (nem futtatható vázlat).

## 5. Hiányzó funkciók

- Egységes, explicit pályareprezentáció (AI-01): középvonal, normális, w, h,
  művelettípus és a TCP-eltolás egy adatszerkezetben.
- Formális LOD-szerződés és annak tesztje, hogy a szűrés nem hagy ki ütközést
  (AI-02).
- Változó keresztmetszet menti integrálás a kernelben (AI-03; MATH-12/19).
- `EXTRUSION-SYNC-01` és `PATH-REVALIDATE-01` feladatleírás és gráfcsomópont.
- Geometriailag determinisztikus planáris varratválasztás (MATH-07).

## 6. Érintett feladatok

| Feladat | Érintettség |
|---|---|
| `TASK-CHECKPOINT-01` | A MATH-01–06 és a CHECK-ARCH-01 lezárása; az ellentmondások döntése |
| `TASK-MATH-07` | AI-04: a 02B/03 varratlogika újrahasznosítása; előfeltétel-ellentmondás (5. pont) |
| `TASK-MATH-08`, `09`, `16` | AI-02 LOD-szintek, meglévő hash/AABB/OBB elemek |
| `TASK-MATH-12`, `13`, `19` | AI-03 változó keresztmetszet és integrálás |
| `TASK-MATH-14`, `15`, `17`, `20` | AI-01 orientáció és TCP, AI-05 mérés |
| `EXTRUSION-SYNC-01`, `PATH-REVALIDATE-01` | Új, tervezett feladatok (AI-03) |
| `P`, `P1`, `P2`, `F` | Bizonyítékok élő érvényessége |
| `D3` | Állapot-ellentmondás |

## 7. Nem igazolt állítások

- Az AI-01–05 elfogadott tervezési irány; az implementáció és a teljesítmény
  nincs igazolva.
- A 3. pont LOD-besorolása értelmezés, nem mért vagy tesztelt megfelelés.
- A `PATH-REVALIDATE-01` szükségessége a MATH-03 riport állításán alapul (az
  archivált bizonyíték élő újrafelhasználása `LEGACY_UNVERIFIABLE`); ebben a
  feladatban nem futtattam újra.
- A tervezett csomópontok előfeltételei javaslatok; a gráfokba nem kerültek be.
- A fizikai `NOT_QUALIFIED` állapot és a config-v1.2 változatlan.

## 8. Megállás

A CHECK-ARCH-01 itt véget ér. Következő: `TASK-CHECKPOINT-01`, majd jóváhagyott
lezárás után `TASK-MATH-07`.
