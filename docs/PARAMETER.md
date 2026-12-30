# Parameter

`python relief.py --center 47.249,9.343 --scale 2000 --print 200 --buildings`

Am einfachsten geht es mit `python wizard.py` (`?` erklärt, `z` geht zurück). Grössen sind `BxH`; eine einzelne Zahl ergibt ein Quadrat.

## Ausschnitt

| Parameter | Standard | Bedeutung |
|---|---|---|
| `--center` | Pflicht | Mittelpunkt, GPS `47.249, 9.343` (wie aus Google Maps) oder LV95 `E, N` |
| `--scale` | | Massstabszahl: bei 2000 ist 1 mm im Modell 2 m in der Natur |
| `--real` | | Ausschnitt in Metern |
| `--max-print` | | Grösste Modellgrösse in mm; `--print` ist ein Alias. Mit `--real` wird das Gebiet eingepasst, mit `--scale` die Fläche gefüllt |
| `--rotation` | 0 | Kompassrichtung der Modell-Oberkante: 0 = Norden, 90 = Osten |

Von `--scale`, `--real` und `--max-print` gibst du genau zwei an.

## Höhe und Feinheit

| Parameter | Standard | Bedeutung |
|---|---|---|
| `--zfactor` | 1 | Überhöhung des Geländes; Gebäude behalten ihre Proportionen |
| `--base` | 3 | Sockel in mm unter dem tiefsten Punkt |
| `--res` | 0.3 | Rasterabstand im Druck in mm. Halbiert: rund viermal so viele Dreiecke |

## Inhalt

| Parameter | Standard | Bedeutung |
|---|---|---|
| `--buildings` | aus | Gebäude (swissBUILDINGS3D); Dachüberstände werden ausgefüllt |
| `--roads` | aus | Strassen und Wege, Breite nach Klasse (Autobahn 11 m je Fahrbahn, mind. 0,8 mm), ohne Tunnel und Fähren |
| `--road-height` | 0.3 | Höhe der Strassen über dem Gelände in mm |
| `--rails` | aus | Bahnlinien; ab ca. 0,9 mm Spurweite zwei Schienen, sonst ein Band |
| `--rail-height` | 0.3 | Höhe der Schienen in mm |
| `--water` | aus | Seen eben auf Uferhöhe, Fliessgewässer als Rinne |
| `--water-depth` | 0.4 | Vertiefung der Gewässer in mm |

Strassen, Bahn und Gewässer brauchen swissTLM3D: einmalig ca. 5 GB Download, entpackt ca. 8 GB.

## Kacheln (X/Y)

Ist das Modell grösser als das Druckbett, wird es in gleich grosse Kacheln geteilt. `x` zählt von links, `y` von unten.

| Parameter | Standard | Bedeutung |
|---|---|---|
| `--bed` | 220x220 | Nutzbare Druckfläche in mm |
| `--xy-key` | trapez | Trapeznasen im Sockel zum Ausrichten; `none` schaltet sie ab |

Soll der Slicer das Teilen übernehmen, gib ein riesiges Bett an: `--bed 10000`. Die Gravur unten erscheint dann nur einmal, ohne Kachelnummern.

## Z-Schnitt

Kacheln bis `--max-z` bleiben ganz. Höhere werden auf gemeinsamer Höhe waagrecht geteilt.

| Parameter | Standard | Bedeutung |
|---|---|---|
| `--max-z` | 250 | Maximale Druckhöhe in mm |
| `--z-mode` | auto | `low` so tief, `mid` in der Mitte, `high` so hoch wie möglich; `auto` nimmt `low` bei rechteckigen Schnittflächen, sonst `mid` |
| `--z-joint` | dowels | `dowels` (Löcher für 1,75-mm-Filament), `pins` (angedruckte Zapfen), `none` |
| `--clearance` | 0.2 | Spiel der Verbinder in mm, auch für `--xy-key` |

## Gravur und Dateien

| Parameter | Standard | Bedeutung |
|---|---|---|
| `--text-front` | | Gravur vorne; Sockel wird auf mind. 8 mm erhöht |
| `--text-bottom` | | Gravur unten, zusätzlich zu `© swisstopo` |
| `--format` | stl | `stl` einfarbig, `3mf` mehrfarbig für AMS/MMU |
| `--colors` | 4 | Wählt automatisch 3MF. Filamente: 1 Gelände, 2 Wasser (mit `--water`), 3 Gebäude und Verkehrswege, 4 Wald |
| `--simplify` | 0.05 | Netz vereinfachen: erlaubte Abweichung in mm, `0` schaltet ab |
| `--name` | Ortschaft | Anfang des Dateinamens: `name_1-2000[_r30][_x1_y1][_z1].stl` |
| `--out` | output | Ausgabeordner |
| `--cache` | cache | Ordner für heruntergeladene Geodaten |
| `--version` | | Version anzeigen |
