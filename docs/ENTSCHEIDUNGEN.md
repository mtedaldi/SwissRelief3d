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
| Dateinamen | `_z1` nur, wenn geschnitten wird | kurze Namen |

## Offene Ideen
- Terminal-Assistent `wizard.py`, der `relief.py` importiert
- `PARAMETER.md` mit ausführlichen Erklärungen
- Mehrfarbiges 3MF, Gewässer, Wald
- Grafisches Frontend (lokale Web-App mit Karte)
- Gebäudemodelle von geoportal.ch (Bezug noch ungeklärt)
