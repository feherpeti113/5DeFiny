# FiveAxis Slicer v2.0.4 – render teljesítményjelentés

## Mérési környezet

A mérések a v2.0.4 régi viewportja és az optimalizált v2.0.4/v2.0.5 viewport
között készültek, `QT_QPA_PLATFORM=offscreen` módban, a projekt `.venv`
környezetében. A CSV 198 sort tartalmazott. A nagy mesh egy memóriában
generált, 5120 háromszöges icosphere volt.

## Diagnosztika

Az eredeti v2.0.4 képkocka minden frissítésnél:

- `ax.clear()`-t hívott;
- új `Poly3DCollection`, scatter és `ax.plot()` objektumokat készített;
- pályaszakaszonként külön vonalat hozott létre;
- `ax.legend()`-et újraépített;
- `plot_surface()`-t nem használt.

Az új viewportban nincs `ax.clear()`, `figure.clear()`, `plot_surface()` vagy
animációs `ax.plot()`. Az állandó artistok `Line3DCollection` és
`Poly3DCollection` példányok; a legend egyszer készül. A gépállapot és a CSV
koordinátái minden pontnál teljes pontosságúak maradnak.

## Átlag / P95 mérési eredmények

Az értékek `átlag / P95` formában, millisekundumban értendők.

| Művelet | Régi v2.0.4 | Új, STL nélkül | Új, kis STL | Új, nagy STL |
|---|---:|---:|---:|---:|
| QTimer CSV callback | 77,17 / 133,25 | 1,33 / 4,74 | 1,33 / 4,74 | 1,33 / 4,74 |
| `update_scene` | 58,71 / 93,05 | 0,22 / 0,34 | 0,23 / 0,28 | 0,23 / 0,26 |
| CSV/UI callback | 42,02 / 66,10 | 1,92 / 6,96 | 0,46 / 0,69 | 0,42 / 0,60 |
| viewport render, STL nélkül | 172,09 / 203,08 | 103,64 / 121,28 | — | — |
| viewport render, kis STL | 175,95 / 211,75 | — | 86,70 / 119,44 | — |
| viewport render, `test.stl` | 184,06 / 221,95 | — | 94,87 / 103,56 | — |
| viewport render, nagy mesh, gyors | 537,58 / 666,34 | — | — | 111,94 / 131,54 |
| viewport render, nagy mesh, részletes | — | — | — | 153,37 / 184,84 |

A QLabel-szöveg frissítése önmagában kb. `0,0025 ms` átlag volt 3 címkénél,
ezért a fő költséget az eredeti artist- és Axes-újraépítés adta.

Az optimalizált Matplotlib fallback időalapú CSV-mozgással külön futtatva
`8,2 FPS` tényleges frissítést és `92–101 ms` körüli renderidőt adott; ez
igazolta, hogy a 66 ms-os küszöb után GPU viewport szükséges. A normál asztali
indítás ezért PyQtGraph/OpenGL-t választ. A fejlesztői headless Qt környezetben
az OpenGL widget nem támogatott, ott a Matplotlib fallback futott, így a helyi
GPU-paint P95 értéke ebben a környezetben nem állítható hitelesen.

## Bevezetett optimalizálások

- `Könnyített mód`, alapértelmezésben bekapcsolva;
- `Gyors megjelenítés` / `Részletes megjelenítés` választó;
- STL preview: legfeljebb 100 / 300 háromszög;
- pálya preview: legfeljebb 600 / 1500 pont típusonként;
- a teljes STL és a teljes slicer/pályaadat változatlanul a modellben marad;
- a tárgyasztal, Z-lábak, 8 oldalú fej, fúvókatengely és aktív pont csak
  koordinátával frissül;
- a CSV- és pályaszámítás időzítése külön fut a 20–30 FPS célú render-timertől;
- a render célüteme 30 FPS, a renderkérés coalescinggel működik;
- CSV lejátszásnál a szimulált index az út/F előtolásból számolt idővonal és
  monoton óra alapján zárkózik fel, ezért a renderelés nem lassítja a pálya idejét;
- opcionális teljesítményprofil mér tényleges FPS-t, render- és GUI-tick átlagot/P95-öt,
  kihagyott frame-et és artist-object darabszámot, valamint másodpercenként konzolra logol;
- a „Fej közelről” nézet kiválasztáskor 70 mm-es rögzített munkateret használ;
- normál grafikus Qt-környezetben a `viewport_gl.py` PyQtGraph/OpenGL backendje
  tölti be a jelenetet; headless tesztben automatikus Matplotlib fallback van;
- fix kamera-határok és zoom, a felhasználó által választott orientáció
  újrarajzoláskor megmarad;
- a Qt rajzolás a főszálon marad; a nehéz számítási rész a cache és az állandó
  artistok miatt ezredmásodperces nagyságrendű.

## Ellenőrzések

- CSV minták: 0/198, 100/198, 198/198 – canvas `704 px`, oldalsáv `410 px`;
- X/Y/Z limitek és box aspect mindhárom mintánál állandó;
- kameraorientáció mozgás közben megmarad;
- régi/új öt aktuátor-sor összehasonlítás: maximális eltérés `0.0 mm`, 198 sor;
- kis STL és nagyobb STL renderelése sikeres;
- szeletelőtesztek: 12/12;
- mechanikai/pályakövető tesztek: 13/13;
- v2.0.4 render-geometria tesztek: 4/4;
- v2.0.5 render-geometria tesztek: 4/4;
- Pylance hibák: nincs.

Az aktuátorhatár-kezelés atomikus lett: a `0..200 mm` tartományon kívüli Z1/Z2/Z3
érték nem módosítja részlegesen a gépállapotot. A CSV-lejátszó visszaállítja az
előző érvényes fej- és asztalállapotot, leállítja a lejátszást, és a konkrét
aktuátorértéket kiírja hibaüzenetként.

Az ütközésvizsgálat és a radiális sín–csúszka valós kinematikai
megvalósíthatósága továbbra sincs validálva.
