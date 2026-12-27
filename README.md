# SwissRelief3D

Druckbare 3D-Geländemodelle der Schweiz mit Gebäuden und Strassen, erzeugt aus swisstopo-Daten: swissALTI3D (Gelände), swissBUILDINGS3D 3.0 (Gebäude, CityGML) und swissTLM3D (Strassen und Wege).

## Seiten
Projektseite: https://mtedaldi.github.io/SwissRelief3d/
Quellcode: https://github.com/mtedaldi/SwissRelief3d

## Installation

    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt

## Beispiel

    python relief.py --center 47.386,9.279 --real 400x400 --print 200x200 --buildings

## Dateinamen und Kacheln

`ort_1-2000[_r30][_x1_y1][_z1].stl`: Ortschaft am Mittelpunkt, Massstab, Drehung, Kachel und Schicht. `x` zählt von links, `y` von unten, `z` von unten nach oben. Gekachelt wird automatisch, wenn die Druckgrösse das Bett oder die Höhe `--max-z` übersteigt.

## Parameter

| Parameter | Bedeutung |
|---|---|
| `--center` | Mittelpunkt, WGS84 `lat,lon` oder LV95 `E,N` |
| `--rotation` | Kompassrichtung der Oberkante (0 = Norden, 90 = Osten) |
| `--scale`, `--real`, `--print` | genau zwei davon angeben |
| `--bed` | Druckbett in mm (Standard 220x220), Kachelung automatisch |
| `--max-z` | maximale Druckhöhe in mm (Standard 250), darüber wird waagrecht geschnitten |
| `--name` | Dateiname statt Ortsname |
| `--out` | Ausgabeordner (Standard `output`) |
| `--text-front` | Gravur auf der Vorderseite (Sockel wird auf mind. 8 mm erhöht) |
| `--text-bottom` | Gravur auf der Unterseite; `© swisstopo` (und Kachelnummer) steht immer dort |
| `--zfactor` | Überhöhung des Geländes; Gebäude behalten ihre Proportionen |
| `--base`, `--res` | Sockel und Raster in mm |
| `--buildings`, `--roads` | Zusatzdaten |
| `--road-height` | Erhöhung der Strassen in mm |
| `--z-mode` | Schnitt über `--max-z`: `auto` (Standard), `low`, `mid`, `high` |
| `--z-joint` | `dowels` (Standard, 1,75-mm-Filament), `pins`, `none` |
| `--xy-key` | Ausrichthilfe im Sockel: `trapez` (Standard), `none` |
| `--clearance` | Spiel der Verbinder in mm (Standard 0,2) |

### Z-Schnitt
Kacheln bis `--max-z` bleiben ganz. Höhere werden auf gemeinsamer Höhe
geschnitten. `auto` wählt `low`, wenn die Schnittflächen Rechtecke sind,
sonst `mid`.

## Grenzen

- Höhenkartenmodell: Dachüberstände werden bis zum Boden ausgefüllt.
- `--roads` lädt beim ersten Mal das landesweite swissTLM3D (ca. 5 GB, entpackt ca. 8 GB).
- Brücken liegen auf dem Gelände.
- 3MF (mehrfarbig) folgt später.

## Lizenz und Daten

Code: MIT. Geodaten: © swisstopo, es gelten deren [Nutzungsbedingungen](https://www.swisstopo.admin.ch/ogd-conditions).
Wer erzeugte Modelle weitergibt, nennt die Quelle. Kein offizielles Angebot von swisstopo.

## Hinweis zur KI-Unterstützung

Code und Dokumentation wurden mit Unterstützung von Claude (Anthropic) erstellt. Gelände, Gebäude und Strassen wurden mit echten swisstopo-Daten erprobt; Z-Schnitt und Ortsnamen bisher nur mit künstlichen Daten.
