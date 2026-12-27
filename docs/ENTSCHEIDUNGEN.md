# Ideen und Entscheidungen

## Idee
Druckbare Reliefs wie bei Web-Generatoren, aber mit den genaueren Daten von swisstopo, besonders den Gebäudemodellen.

## Entscheidungen

| Thema | Entscheidung | Grund |
|---|---|---|
| Sprache | Python | reifes Ökosystem für Geodaten |
| Projektsprache | Deutsch | Daten und Zielpublikum aus der Schweiz |
| Lizenz | MIT für den Code | Geodaten werden nicht mitgeliefert |
| Modell | Höhenkarte | robust wasserdicht, keine Stützen; Dachüberstände werden ausgefüllt |
| Überhöhung | nur Gelände | Gebäude behalten ihre Proportionen |
| Z-Schnitt | keiner bis `--max-z`; `auto` nimmt `low` bei rechteckigen Flächen, sonst `mid` | ausgewogene Drucke |
| Z-Verbinder | Dübel als Standard | flache Schnittflächen, schadet nicht, wenn ungenutzt |
| X/Y | nur Ausrichthilfe, keine Verbinder | Teile lassen sich einfach zusammenschieben |
| Gravur | vertieft statt erhaben | Kacheln bleiben bündig |
| Bahn und Strassen | Vektorkörper statt Raster | glatte Kanten |
| Schienen | zwei ab ca. 0,9 mm Spurweite, sonst ein Band | druckbar mit 0,4-mm-Düse |
| Gewässer | Seen eben, 0,4 mm vertieft | das Geländemodell ist auf Seen nicht ganz eben |
| Assistent | importiert `relief.py` | keine doppelte Logik |
| Dateinamen | `_z1` nur, wenn geschnitten wird | kurze Namen |

## Offene Ideen
- Mehrfarbiges 3MF
- Grafisches Frontend (lokale Web-App mit Karte)
- Brücken und Tunnelportale (`KUNSTBAUTE` in swissTLM3D)
- Antennen und Türme (Luftfahrthindernisdaten des BAZL)
- Wald
- Vorschaubild vor dem Export
- Gebäudemodelle von geoportal.ch (Bezug noch ungeklärt)
