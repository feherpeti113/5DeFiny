# TASK-MATH-03 · Determinisztikus modellazonosság

## GATE-0 · Kiinduló működés és hibareprodukció

A vizsgálat az `evolve-03` aktuális v2.0.12 munkamappájából indult,
a TASK-MATH-01 és TASK-MATH-02 állapotával. A kiinduló HEAD `fa517ef`.
Az aktív forrás a `versions/v2.0.12/source/core`.

| Határ | Korábbi azonosság |
|---|---|
| STL-betöltés | A beolvasó ellenőrizte a véges koordinátákat, eltávolította a degenerált és duplikált lapokat, egyesítette az egyező csúcsokat és Z = 0-ra helyezte a modellt |
| Referenciasík-előnézet | A modell SHA-1-azonosítója az előkészített tömbökből származott, 12 hexadecimális karakterre rövidítve. A feldolgozott alapmodellt objektumazonosság és elemszám alapján használta újra |
| Rétegsorozat és SliceCache | A hívó által adott címke vagy a `mdl-unnamed` azonosító szerepelt a kulcsban |
| PATH-BRIDGE, élő rétegsorozat | A rétegsorozat befoglaló koordinátáit hasonlította össze a kapott hálóval |
| PATH-BRIDGE, opcionális STL | A fájl SHA-256 értékét és az abból előállított háló tartalmát már ellenőrizte. Ez a rétegsorozat eredetét nem kötötte a hálóhoz |
| EVOLVE-02B és PATH-POST bizonyítékok | Már tartalmaztak tartalmi hash-eket, kontúr- és kontextusazonosítókat. A régi hálóhash platform natív tömbábrázolásán alapult |

Az aktív kóddal egy 10 × 10 × 2 mm-es dobozt és egy 32 oldallapú,
10 mm átmérőjű, 2 mm magas hengert vizsgáltunk. A két AABB pontosan
egyezett, a meglévő teljes tömbhash-ek különböztek. Azonos hívói címkével
a rétegsorozat-azonosító mégis mindkét modellnél `seq-61a2c560668d` lett.
A közös cache a hengerhez a doboz mind a 9 rétegét visszaadta. Az első
kerület 40,0 mm volt a helyes 31,3654849055 mm helyett.

A doboz rétegsorozatát és a henger hálóját egyetlen PATH-BRIDGE hívásba
adtuk. A régi kód `GEOMETRY_RESOLVED` eredményt és 8 extrudáló műveletet
adott a doboz kontúrján, miközben a rekord modellhash-e a hengeré lett.
A GUI-ban egy csúcs helyben módosítása után az elemszámok azonossága
szintén megtartotta a módosítás előtti hálót és modellazonosítót.

**GATE-0 PASS.** A hibás cache-találat és a modellhez rosszul társított
extrudáló pálya a kiinduló forráson reprodukálható.

## GATE-1 · Ujjlenyomatok és szerializálás

| Azonosság | Számítás és rendeltetés |
|---|---|
| Forrásfájl | `SHA-256(fájl bájtjai)`, 1 MiB-os blokkokban. Azonos bájttartalom átnevezve is egyezik |
| Számítási reprezentáció | `FIVEAXIS_MESH_REPRESENTATION_V1`. A feldolgozott csúcs- és háromszögtömb teljes sorrendje, az indexek sorrendje, a winding és a multiplicitás része az ujjlenyomatnak. Az IEEE előjeles nulla bitje is megmarad |
| Orientált geometria | `FIVEAXIS_MESH_GEOMETRY_V1`. Lexikografikus koordinátasorrend és átindexelés, a két előjelű nulla egyező. Minden háromszög a lexikografikusan legkisebb ciklikus alakra fordul, a lapok sorait rendezzük és az ismétléseket megtartjuk. A lap megfordítása eltérő winding |
| Számítási kontextus | `FIVEAXIS_MODEL_CONTEXT_V1`. A reprezentáció SHA-256 értéke, a mértékegység, a transzformáció és a szükséges beállítások együtt szerepelnek |

A két hálóhash bájtsorozata ASCII verziójelből és NUL elválasztóból indul.
A csúcsok `<f8`, az indexek `<i8` típusúak. A verziójelet a két tömb
követi. Egy tömb fejrésze az ASCII dtype és NUL elválasztó, majd két
little-endian, előjel nélküli 64 bites dimenzió. Ezután a C-sorrendű
tömbbájtok következnek. A geometriai hash rendezett lapjait 8192 soros
blokkokban adjuk a hashhez, teljes második lapmásolat nélkül.

A kontextus tömör ASCII JSON. A felső szint rendezett tömb a verzióval,
reprezentációs hash-sel, egységgel, transzformációval és beállításokkal.
Az objektumkulcsok rendezve vannak. Az értéktípusok külön jelölést kapnak.
A float értékek véges, pontos float64 értékként `float.hex()` alakban
szerepelnek. A tömb és a sorozattá alakított lista vagy tuple azonos
szerkezetben kerül a hashbe. A számítás a `hashlib.sha256` függvényt
használja.

A feldolgozott hálóhash nem kerekíti a koordinátákat. Az érvénytelen
tömbalak, a hibás index, a NaN, a végtelen és a nem pontosan float64-re
alakítható koordináta hibát ad. Az üres laplista a már előkészített,
elfajuló metszeti reprezentációkban megkülönböztetett eset.

**GATE-1 PASS.** A célzott tesztekben az egy ULP-nyi csúcsmódosítás,
lapeltávolítás, duplikálás, megfordítás, eltolás, forgatás és skálázás
előírt azonosságot adott. A lapsorrend megváltoztatása a reprezentációs
hash-t módosította, az orientált geometriai hash-t megőrizte. Az endian,
dtype és memóriaelrendezési esetek, valamint két külön Python-folyamat
egyező eredményt adtak.

## GATE-2 · Rétegsorozat, cache és PATH-BRIDGE

A `MeshData` immutábilis bájtokból ad ki csak olvasható tömbnézeteket.
A határok és az élincidenciák a csúcsokból és indexekből származnak,
így azonos tömbhash-hez nem tartozhat eltérő származtatott geometria.
A reprezentációs hash a hálópillanatképen tárolható. Tíz réteg két
generálása ugyanazon pillanatképpel egyetlen hash-számítást végzett.
A preview alapmodell-cache a nyers tömbök tartalmával igazolja az
újrahasználatot.

A modellazonosító `mdl-` és a teljes reprezentációs SHA-256. A
rétegsorozat-azonosító `seq-` és a modellre, az aktív geometriai
beállításokra és az aktuális dőlési korlátra kötött teljes kontextushash.
A hívói címke nem vesz részt az azonosságban. A rétegsorozat és az egyes
metszetek is megőrzik a háló ujjlenyomatát. Rétegek cseréje esetén
a PATH-BRIDGE az eltérő metszetazonosságot is elutasítja. Hibás vagy
régi cache-adat esetén az aktív hálóról friss metszet készül.
A SliceCache síkparamétereinek kerekítése változatlan.

A PATH-BRIDGE a háló és a rétegsorozat egyezését a geometriai pályaépítés
előtt ellenőrzi. Régi utazási rekordnál a hiányzó verziózott ujjlenyomat
elutasítást ad még akkor is, ha a rekord szerkezete és checksumja helyes.
Az aktuális utazási rekordnak egyeznie kell a rétegsorozattal, a
kiválasztott rétegekkel, az elhelyezéssel és a gépazonossággal. Ezután
továbbra is ellenőrizzük az eredeti kontúrhash-eket és sorrendet.
Az opcionális STL útvonal továbbra is fájl- és feldolgozott hálóegyezést
igényel.

| Státusz | Jelentés |
|---|---|
| `MODEL_FINGERPRINT_MISMATCH` | Más sorrendérzékeny háló vagy idegen metszet |
| `MODEL_CONTEXT_MISMATCH` | Eltérő rétegsorozat, beállítás, elhelyezés vagy gépkontextus |
| `FILE_FINGERPRINT_MISMATCH` | A forrásfájl megváltozott az ellenőrzés közben |
| `LEGACY_UNVERIFIABLE` | Hiányzó vagy korábbi élő azonossági séma |

A `ModelIdentityError` tartalmazza a státuszt, az elvárt és a tényleges
értéket. Külön negatív tesztben a két modell befoglalója és kiválasztott
rétegének kontúrja is egyezett. A belső üreg elmozdítása miatt a korábbi
lerakási bizonyítékot az új modell mégis elutasította.

A GATE-0 doboz–henger próbájának megismétlésekor a hengernek 0 idegen
cache-találata volt. Az első kerülete 31,3654849055 mm lett. A vegyes
PATH-BRIDGE hívás `MODEL_FINGERPRINT_MISMATCH` hibát adott és mindkét
modell reprezentációs SHA-256 értékét visszaadta pályaépítés előtt.

A történeti szerkezeti olvasók továbbra is ellenőrzik az archivált
checksumokat. Az EVOLVE-02B mintarekord és mind a 40 archivált PATH-POST
fájl visszaolvasható. A `validate_deposition_record(..., require_current=False)`
kifejezetten az archív olvasási mód. Élő újrageneráláshoz az aktív
`prepare_mesh(load_stl(path))` eredményén kell új `generate_sequence()`
hívást végezni, majd az így előállított rétegsorozatot és ugyanazt a
hálót a `build_deposition_path(..., mesh_data=mesh, stl_path=path)`
függvényhez adni. A régi utazási bizonyíték helyett a jelenlegi
`build_layer_travel_problem()` kimenetéből készíthető új utazási rekord.

**GATE-2 PASS.** A fájlnév, ASCII/bináris STL, az azonos AABB-s
negatív esetek, a hiányzó azonosság és az archivált bizonyíték élő
újrafelhasználásának elutasítása tesztelve.

## GATE-3 · Regresszió és teljesítmény

| Ellenőrzés | Eredmény |
|---|---:|
| Új azonossági tesztek | 29/29 |
| TASK-MATH-01 | 14/14 |
| TASK-MATH-02 | 28/28 |
| Pipeline | 160/160 |
| Learning | 133/133 |
| GUI, offscreen Qt | 82/82 |

A három teljes csomag saját folyamata kilépési kódja 0, kihagyás nem volt.
A célzott tesztek egy-egy elkülönített pipeline-tesztesetből is
lefutnak. Külön offscreen próba ellenőrizte az azonos objektum változatlan
elemszámai melletti csúcsmódosítást. Az előnézet frissítette a hálót és az
azonosítót. Átnevezésnél a már igazoltan azonos hálót használta újra.

Futtatott parancsok

```sh
.venv-dev/bin/python -B tests/test_model_identity.py -v
.venv-dev/bin/python -B tests/test_planar_layer_height.py -v
.venv-dev/bin/python -B tests/test_planar_contour_topology.py -v
.venv-dev/bin/python scripts/run_tests.py --suite pipeline
.venv-dev/bin/python scripts/run_tests.py --suite learning
.venv-dev/bin/python scripts/run_tests.py --suite gui
git diff --check
```

A teljesítménymérés Intel macOS 12.7.6, CPython 3.9.6 és NumPy 1.26.4
környezetben készült. A médián 11 külön, cache nélküli hash-számításból
származik. Az STL olvasása és a háló előkészítése a mérés előtt történt.
A többletmemória külön futásban a `tracemalloc` által látott csúcs,
a már előkészített háló nélkül.

| STL | Csúcs / lap | Bemeneti tömbök (bájt) | Reprezentáció ms / többlet bájt | Geometria ms / többlet bájt |
|---|---:|---:|---:|---:|
| automatic_follow_cube.stl | 8 / 12 | 480 | 0,050 / 1 638 | 0,129 / 13 276 |
| demo_torus.stl | 1 024 / 2 048 | 73 728 | 0,331 / 50 328 | 1,036 / 155 796 |
| Bináris STL, 6-os felosztású ikozférából | 40 962 / 81 920 | 2 949 168 | 11,154 / 132 668 | 42,699 / 5 746 836 |

A reprezentációs hash ideje lineáris a tömbméretben. A normál
reprezentáció közvetlenül a tömbpufferből táplálja a hash-t. A kanonikus
geometriai hash rendezése `O(V log V + F log F)`, a rendezési és
átindexelési segédtömbök tárigénye `O(V + F)`. Az élő réteg- és
pályakötés csak a sorrendérzékeny reprezentációt igényli.

A v1.2 profil, a gépi forrás és a lefagyasztott bizonyítékfák 2626
ellenőrzött fájlja bájtra egyezett a kiinduló csomagban lévő
példánnyal. A TASK-MATH-01 és TASK-MATH-02 kódját a saját teljes célzott
tesztjeik ellenőrizték. A munkafában a Git HEAD `fa517ef`.

**GATE-3 PASS.** A három modell teljesítménymérése, a korábbi
matematikai fejlesztések tesztjei és az érintett regresszió sikeres.

| Kapu | Állapot |
|---|---|
| GATE-0 · Audit és hibareprodukció | PASS |
| GATE-1 · Determinisztikus és platformfüggetlen szerializálás | PASS |
| GATE-2 · STL, rétegsorozat és PATH-BRIDGE | PASS |
| GATE-3 · Regresszió, teljesítmény, korábbi feladatok | PASS |

## Módosított fájlok

- [mesh_identity.py](../../versions/v2.0.12/source/core/mesh_identity.py) ·
  A négy verziózott, illetve bájtszintű azonossági segéd.
- [reference_plane_slicing.py](../../versions/v2.0.12/source/core/slicing/reference_plane_slicing.py) és
  [reference_layer_sequence.py](../../versions/v2.0.12/source/core/slicing/reference_layer_sequence.py) ·
  Immutábilis háló, metszeteredet, cache- és rétegsorozat-azonosság.
- [deposition_path.py](../../versions/v2.0.12/source/core/slicing/deposition_path.py) ·
  Élő bemeneti és bizonyíték-azonossági ellenőrzések.
- [evolve_layer_travel.py](../../versions/v2.0.12/source/core/learning/evolve_layer_travel.py),
  [evolve_deposition.py](../../versions/v2.0.12/source/core/learning/evolve_deposition.py) és
  [path_post.py](../../versions/v2.0.12/source/core/slicing/path_post.py) ·
  A kapcsolódó azonosítómezők, közös hash-segéd és archív olvasó beállítása.
- [reference_plane_preview.py](../../versions/v2.0.12/source/core/ui/reference_plane_preview.py) ·
  Tartalmi modell-cache és előnézeti azonosító.
- [test_model_identity.py](../../tests/test_model_identity.py) ·
  Reprezentációs, STL-, cache- és PATH-BRIDGE regressziók.
- [Jelentés](TASK-MATH-03_REPORT.md) · Audit, mérés és kapuk.

## Fennmaradó korlátok

Az azonosság a feldolgozott ábrázolást méri. Az STL betöltése közben
eltávolított duplikált lapok a fájlhash-ben különböznek. A hálóhash
a feldolgozás után jelen lévő multiplicitást tartja meg. Ugyanígy a
betöltő Z = 0 normalizálása eltüntethet egy puszta forrásbeli Z-eltolást.
Az ASCII és bináris STL geometriája akkor egyezhet pontosan, ha a
dekódolt koordináták valóban azonosak.

A geometriai hash nem végez újratriangulálást és az egyező koordinátájú,
össze nem hegesztett csúcsokhoz sem keres gráfizomorfizmust. A stabil
sorrend a kötött indexeket megőrzi. A hash a tartalmi adatkeveredés és
véletlen módosítás ellenőrzése. A teljes bizonyíték külső hitelesítéséhez
külön aláírás vagy megbízható forrás szükséges. Az archív alakokból
hiányzó élő azonosságot újragenerálás adhatja meg.
