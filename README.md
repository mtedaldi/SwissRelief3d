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

## Verwendung

Am einfachsten mit dem Assistenten:

    python wizard.py

Oder direkt:

    # Dorf mit Gebäuden und Verkehrswegen
    python relief.py --center 47.115,9.188 --real 400 --max-print 200 --buildings --roads --rails --water

    # Mehrfarbig als 3MF
    python relief.py --center 47.115,9.188 --real 400 --max-print 200 --buildings --water --colors 4

Alle Parameter, Kacheln, Z-Schnitt und Dateinamen: [docs/PARAMETER.md](docs/PARAMETER.md)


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
