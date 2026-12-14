# ARCHITECTURAL_INVARIANTS — Középvonal-alapú pályareprezentáció

Állapot: elfogadott tervezési irány, implementáció és teljesítmény még nem igazolt.

## AI-01 — Egyetlen elsődleges pályareprezentáció

A pályát középvonal, helyi orientáció/rétegnormális, szélesség, magasság és művelettípus írja le. Az irány, hossz és keresztirány származtatható; felesleges duplikáció kerülendő. Változó orientáció és keresztmetszet kezelhető legyen. A fúvóka TCP és a szál geometriai középvonala közötti viszony explicit legyen; ne változzon meg hallgatólagosan a meglévő koordinátaszerződés.

## AI-02 — Számítási rétegek szétválasztása

| Szint | Reprezentáció | Alkalmazás |
|---|---|---|
| LOD-0 | Középvonal | Pályahossz, varratpont, sorrend, travel optimalizálás |
| LOD-1 | Középvonal + merőleges szélességi szakasz | Közelség és előzetes rés/átfedés |
| LOD-2 | Konzervatív térbeli befoglaló | Broad-phase szűrés |
| LOD-3 | Lokális pontosított keresztmetszet vagy analitikus geometria | Kritikus találkozás, közeli párhuzamos szakasz, érintkezés |

A pontosítás csak szükség esetén történjen, de a szűrés nem hagyhat ki lehetséges ütközést. A befoglaló térfogatnak az orientációváltozást és a szakasz köztes állapotait is le kell fednie, vagy az eredmény maradjon bizonytalan. A pontosság szükségességét a vizsgált teljes szakasz alapján kell eldönteni, nem pusztán a vonalak metszéspontjai alapján. A vizualizáció ne legyen a számítás előfeltétele; részletességének változtatása nem módosíthatja az eredményt.

## AI-03 — Anyagszámítás független a térbeli megjelenítéstől

A MATH-06 analitikus keresztmetszeti képletét meg kell őrizni: `A = (w-h)*h + pi*h*h/4` az érvényes `0 < h <= w` tartományban. Állandó keresztmetszetnél `V = A*L`; változó keresztmetszetnél a pályahossz szerinti integrálás szükséges. Travel esetén anyaglerakás nincs. A `RECTANGULAR_BEAD_V1` történeti szerződés és bizonyítékai változatlanul megőrzendők. Az élő szerződések összehangolása az EXTRUSION-SYNC-01 feladata; a korábbi PATH-bizonyítékok újragenerálása a PATH-REVALIDATE-01 feladata, a végleges élő szerződésekhez igazítva.

## AI-04 — MATH és EVOLVE közös algoritmikus alap

MATH-07 előtt auditálandó az EVOLVE-03 varratlogikája. A geometriai érvényesség, determinisztikus alapválasztás és optimalizálási célfüggvény külön felelősség; meglévő algoritmus újrahasznosítása előnyben. Párhuzamos, azonos funkciójú kernel ne keletkezzen indoklás nélkül.

## AI-05 — Ellenőrzés és teljesítmény

MATH-07–20 minden feladatánál vizsgálandó az egyszerűbb reprezentáció, az újrahasznosítás és a lokális pontosítás lehetősége. A gyorsulást és a memóriamegtakarítást méréssel kell igazolni. A modellazonosság, verziózott szerződés, determinizmus, regresszió és a gépi biztonsági kapuk megőrzendők. Az elfogadott config-v1.2 változatlan; a fizikai NOT_QUALIFIED állapot nem változik ettől a dokumentációtól.
