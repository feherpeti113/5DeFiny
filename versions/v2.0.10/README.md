# FiveAxis Slicer v2.0.10 — gépszimulátor alap

Mechanikai validálási részletek: [MECHANICAL_VALIDATION.md](MECHANICAL_VALIDATION.md).
Teszt- és státuszjelentés: [KINEMATICS_VALIDATION_REPORT.md](KINEMATICS_VALIDATION_REPORT.md).

Ez az új fejlesztési ág a régi 100-as verzióktól függetlenül épül. A cél egy
CoreXY mozgórendszer és egy hárompontos, külön motorokkal szintezhető asztal
szimulációja, fölötte egy XY-ban mozgó, fejre állított kupa/kúpos fejjel.
A névleges fej-munkatér 40 × 40 mm, a merev asztallap 100 × 100 mm.
A három Z-motor az asztal súlypontjától számított `R=100 mm` sugarú körön,
120°-os elosztásban helyezkedik el.

## Gépelemek

- `CoreXYGantry`: az A/B szíjmotorokból számolja az X/Y kocsi mozgását;
- `TriPointBed`: három független Z-motorból számolja az asztal síkját és dőlését;
- `InvertedCupHead`: a fej pozíciója XY-ban, valamint a szerszámtengely két
  dőlési szöge; a vizualizáció egy fejre fordított kupa alakját rajzolja;
- `MachineSimulator`: a fenti elemek állapotát egyetlen, időfüggetlen
  szimulációs modellben tartja.

## Indítás

```bash
cd versions/v2.0.10/source
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

A felületben az X/Y pozíció, a fej dőlési- és forgásszöge, valamint az
asztal Z1/Z2/Z3 értékei táblázatban állíthatók. A három asztalszár közös
mozgatására egyetlen `Z ALL` csúszka szolgál.

A fej Z-koordinátája fixen `0 mm`. A szimuláció Z1/Z2/Z3 tartománya
`-50..300 mm`; nagyobb pozitív érték lefelé, negatív világ-Z irányba viszi az
asztalt. A fizikai Klipper-konfiguráció ettől változatlan marad.

Az `STL importálása` gomb betölti a modellt, az `STL méret` vezérlő pedig
aránytartóan méretezi. Az alsó pont az aktuális merev TriPointBed síkjára kerül,
és a modell az asztal dőlésével/forgásával együtt igazodik.

a dőlés- és forgásszög a merev asztal Z1/Z2/Z3 mechanizmusát vezérli; a fej
tengelye függőleges marad. A CAM-szög a fej tengelye és az asztal síkja közötti szög: 0° azt jelenti, hogy
a fej tengelye párhuzamos az asztallal, 90° pedig azt, hogy merőleges rá. A
felület külön kiírja az asztal normáljához mért eltérést is.

## Átvételi terv a 100-as verziókból

Későbbi, különálló lépésként érdemes átvenni:

1. a mesh-normalizálást és szeletelési adatmodellt a jelenlegi `core/slicer.py`
   és `core/path.py` modulokból;
2. a régi G-code renderelő rétegét, de a pozíciókat az új gépmodellre vetítve;
3. a nyomtatóparaméterek validációs mintáját a v1.0-ból;
4. a réteges útvonal-követést a v1.1-ből.

A v1.0 és v1.1 anyaga a `fiveaxis_work` archívum része, a `baseline-v2.0.10`
git tagben érhető el ([visszaállítás](../README.md#archivált-anyagok)).

Ezeket most nem másoljuk át vakon: a szimulátor a gépkinematikát rögzíti először,
így a későbbi slicer- és Klipper-kód ugyanazt a modellt használhatja.
