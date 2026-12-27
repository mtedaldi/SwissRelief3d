# Techniken

## Ablauf
1. Ausschnitt und Raster im Modellkoordinatensystem (mm) festlegen, nach LV95 drehen und skalieren.
2. Kacheln über die STAC-API von data.geo.admin.ch suchen, neuesten Jahrgang laden, zwischenspeichern.
3. Gelände bilinear abtasten (0,5-m-Daten bei Rasterabstand unter 2 m, sonst 2 m).
4. Strassen: Linien nach Klassenbreite puffern (mind. 0,8 mm), Rasterpunkte anheben, Tunnel auslassen.
5. Gebäude: Flächen triangulieren und in die Höhenkarte "einbrennen" (höchster Wert gewinnt).
6. Pro Kachel einen Körper bauen: Deckfläche, Seitenwände, Bodenfächer.
7. Mit `manifold3d` gravieren, Ausrichthilfen anbringen, in Z schneiden, Verbinder setzen.

## Verbinder
- Pro losem Teilstück 1, 2 oder 4 Stück je nach Fläche, möglichst weit auseinander.
- Die zulässige Zone ist der Querschnitt oberhalb der Lochtiefe, nach innen versetzt.
- Dübel: 1,75-mm-Filament plus Spiel, 5 mm tief je Seite. Zapfen: Kegelstumpf, 4 mm hoch.

## Ausrichthilfe
Trapeznasen rechts und hinten, Vertiefungen links und vorne, ohne Hinterschnitt. Nur an Innenkanten.

## Grenzen
Sehr kleine Teilstücke bleiben ohne Verbinder oder Beschriftung. Die Passung ist noch nicht durch Testdrucke belegt.

## KI-Unterstützung
Code und Dokumentation entstanden mit Unterstützung von Claude (Anthropic).
