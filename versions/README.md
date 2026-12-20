# Megőrzött fejlesztési verziók

A gyökérben lévő `VERSION` jelöli a `main.py` által betöltött forrást.
A v2.0.11 és a korábbi verziók visszaállítási pontként elérhetők. A v2.0.12 a `v2.0.12`
git taggel is visszaállítható (`git checkout v2.0.12`).

| Verzió | Állapot | Fő cél |
|---|---|---|
| [v2.0.12](./v2.0.12/) | Aktív | Négynézetes szeletelő (1 + 3), jobb oldali vezérlősáv, önálló forrás; régi síkszeletelés és pályakövetés eltávolítva |
| [v2.0.11](./v2.0.11/) | Előző állapot | Radiális asztalkinematika, 5D mozgásellenőrzés, VIS-01–03, EVOLVE-02A/02B, napló-visszajátszás |
| [v2.0.10](./v2.0.10/) | Előző állapot | Többrétegű vizualizációs előnézet, kinematikai validálás, generációs optimalizálás |
| [v2.0.9](./v2.0.9/) | Előző állapot | Többrétegű vizualizációs előnézet, teljes pályakövetés, kinematikai validálás |
| [v2.0.8](./v2.0.8/) | Korábbi állapot | Többrétegű vizualizációs előnézet, kinematikai validálás, generációs optimalizálás |
| [v2.0.7](./v2.0.7/) | Korábbi állapot | STL-import, többrétegű követés, generációs átfedésoptimalizálás |
| [v2.0.6](./v2.0.6/) | Korábbi állapot | CoreXY + hárompontos asztal + STL/szeletelés |

Az ennél régebbi prototípus- és köztes verziók eltávolításra kerültek a
projekt méretének csökkentéséhez. A történeti teljesítményjegyzetek a
gyökérben található dokumentumokban maradtak.

## Archivált anyagok

A takarítás előtti teljes állapotot a `baseline-v2.0.10` git tag őrzi. Ebben
érhető el a korábbi `fiveaxis_work` munkamappa (v0.1–v2.0.1 prototípusok, a
v2.0.3 szimulátor belépési pontja, korabeli útvonal-, G-code- és
gépmodellmodulok), valamint a törölt `main_window.py.bak` mentések. A
verzió-README-k v1.0-ra és v1.1-re hivatkozó átvételi tervei is ezt az
archívumot jelentik.

```bash
# Egy archivált fájl megtekintése
git show baseline-v2.0.10:fiveaxis_work/versions/v1.0/README.md

# Kibontás külön mappába, a repó módosítása nélkül
mkdir -p ~/fiveaxis_archiv
git archive baseline-v2.0.10 fiveaxis_work | tar -x -C ~/fiveaxis_archiv

# Visszahelyezés a munkakönyvtárba
git checkout baseline-v2.0.10 -- fiveaxis_work
```
