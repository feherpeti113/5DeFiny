# FiveAxis Slicer v2.0.11

Kiadás dátuma 2026. november 19.

- A gépmodell a három fix XY-helyű Z-kocsiból számolja a radiális asztal teljes
  pózát. Az aktív gépprofil XY munkatere 400 × 400 mm, a szimulált Z-aktuátorok
  tartománya −50…300 mm. [Mechanikai határok](MECHANICAL_VALIDATION.md)
- A kalibráció és az STL-pálya az aktív gépmodell közös transzformációját
  használja. A diagnosztikában külön láthatók a kinematikai hibák és az
  ütközésvizsgálat eredményei. [Korábbi kinematikai eredmények](../v2.0.10/KINEMATICS_VALIDATION_REPORT.md)
- A `fiveaxis_headless.py` az aktív `VERSION` szerint választ gépmodellt. A
  napló-visszajátszás CSV és JSON kimenetet ad, a `--generate` önálló X/Y/Z1/Z2/Z3
  állapotokat mintáz. [Kiadási headless jelentés](../../headless_results/v2.0.11/README.md)
- A teljes projektexport magában foglalja a futási naplókat, a modelleket, a
  tesztadatokat, a diagnosztikát és a headless eredményeket. [Exportálás](../../README.md#teljes-projekt-zip)

Az alkalmazás a projekt gyökeréből a `python main.py` paranccsal indul.
A névleges geometria fizikai minősítése `NOT_VALIDATED`. A még szükséges
méréseket az [FA-08 hibajegy](FA-08-RAIL-REFERENCE-FRAME.md) sorolja fel.

A generációs optimalizáló és a külön parancssori kísérleti felület kikerült az
aktív programból. Az alábbi tesztszámok a korábbi állapotból származó kiadási
napló adatai, ezért még tartalmazzák az eltávolított optimalizáló tesztjeit.

## Ellenőrzés

| Tesztcsoport | Sikeres | Sikertelen |
| --- | ---: | ---: |
| STL, szeletelő, optimalizáló, naplózás és export | 51 | 0 |
| Gépmodell, transzformáció és ütközés | 49 | 0 |
| Renderelési geometria | 5 | 0 |
| GUI offscreen | 10 | 7 |

A hét GUI-teszthiba a verzióléptetés előtti munkafában is megjelent. Az
offscreen indítás, a v2.0.11 ablakcím, a szabályos kilépés és a futási napló
írása sikeres volt. [Tesztnapló](../../headless_results/v2.0.11/tests.log) ·
[Indítási napló](../../headless_results/v2.0.11/startup.log)
