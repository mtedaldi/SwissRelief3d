# Techniken

## Ablauf
1. Ausschnitt und Raster im Modellkoordinatensystem (mm) festlegen, nach LV95 drehen und skalieren.
2. Kacheln über die STAC-API von data.geo.admin.ch suchen, neuesten Jahrgang laden, zwischenspeichern.
3. Gelände bilinear abtasten (0,5-m-Daten bei Rasterabstand unter 2 m, sonst 2 m).
4. Gewässer: Seeflächen eben auf die Uferhöhe setzen und vertiefen, Fliessgewässer als Rinne ins Raster.
5. Gebäude: Flächen triangulieren und in die Höhenkarte "einbrennen" (höchster Wert gewinnt).
6. Pro Kachel einen Körper direkt als indiziertes Netz bauen (ohne Suche nach doppelten Ecken).
7. Bahn und Strassen als Vektorflächen aufsetzen: angehobene Geländekopie mit dem Umriss als Prisma schneiden und vereinigen. So bleiben die Kanten glatt.
8. Mit `manifold3d` gravieren, Ausrichthilfen anbringen, in Z schneiden, Verbinder setzen.

## Aufbau
`relief.py` ist nur der Startpunkt, der Code liegt im Paket `swissrelief/`:

| Modul | Inhalt |
|---|---|
| `cli.py` | Parameter und Ablauf: `plan()`, `load()`, `plan_cuts()`, `export()` |
| `geo.py` | Koordinaten, Masse, Drehung, Dateinamen |
| `data.py` | Suchen, Laden und Lesen der Geodaten |
| `layers.py` | Gebäude, Gewässer, Wald, Bahn, Strassen |
| `mesh.py` | Körper, Gravur, Schnitte, Verbinder |
| `output.py` | STL, 3MF, Farben |
| `progress.py` | Fortschritt und Zeiten |

`wizard.py` importiert das Paket.

## Tests
`pytest` mit künstlichen Geodaten, ohne Netz; GitHub Actions führt sie bei jedem Push auf `main` und bei Pull Requests aus. Änderungen an den Daten von swisstopo erkennen sie nicht.

## Verbinder
- Pro losem Teilstück 1, 2 oder 4 Stück je nach Fläche, möglichst weit auseinander.
- Die zulässige Zone ist der Querschnitt oberhalb der Lochtiefe, nach innen versetzt; flächenlose Splitter werden verworfen.
- Dübel: 1,75-mm-Filament plus Spiel, 5 mm tief je Seite. Zapfen: Kegelstumpf, 4 mm hoch.

## Ausrichthilfe
Trapeznasen rechts und hinten, Vertiefungen links und vorne, ohne Hinterschnitt. Nur an Innenkanten.

## Grenzen
Sehr kleine Teilstücke bleiben ohne Verbinder oder Beschriftung. Die Passung ist noch nicht durch Testdrucke belegt.

## KI-Unterstützung
Code und Dokumentation entstanden mit Unterstützung von Claude (Anthropic).
