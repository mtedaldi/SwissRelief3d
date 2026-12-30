# Änderungsprotokoll

Format nach [Keep a Changelog](https://keepachangelog.com/de/), Versionen nach [Semantic Versioning](https://semver.org/lang/de/).

## [0.5.1] – 2026-12-30

### Geändert
- Code in das Paket `swissrelief/` aufgeteilt, Verhalten unverändert

## [0.5.0] – 2026-12-29

### Geändert
- `--max-print` als Bounding Box, `--print` ist ein Alias
- Code mit `ruff` geprüft


## [0.4.2] - 2026-12-28

### Geändert
- Gelände und Gewässer schneller, Zeitübersicht am Schluss (0.4.2)


## [0.4.1] – 2026-12-28

### Hinzugefügt
- `--simplify` vereinfacht das Netz (Standard 0,05 mm)

### Geändert
- `--colors` wählt automatisch 3MF


## [0.4.0] – 2026-12-27

### Hinzugefügt
- Mehrfarbige 3MF-Ausgabe (`--format 3mf`, `--colors 2|3|4`), auch im Assistenten

## [0.3.2] – 2026-12-27

### Behoben
- Autobahnen, Autostrassen und Anschlüsse haben passende Breiten
- Fähren, Autozüge, virtuelle Verbindungen und markierte Spuren werden nicht mehr gezeichnet

### Geändert
- Dokumentation und Projektseite nachgeführt
- Tests laufen automatisch mit GitHub Actions
![Mühlehorn am Walensee, 1:1000 (Daten: © swisstopo)](docs/muehlehorn.jpg)

## [0.3.1] - 2026-12-27

### Hinzugefügt
- Alle Parameter: [docs/PARAMETER.md](docs/PARAMETER.md) 
- Tests: `pytest -q`

### Geändert
- Fix: jetzt sollten wirklich keine Verbinder mehr ausserhalb der Schnittflächen liegen

## [0.3.0] – 2026-12-27

### Hinzugefügt
- Gewässer (`--water`, `--water-depth`): ebene Seen, Flussrinnen
- Bahnlinien (`--rails`, `--rail-height`)
- Beide auch im Assistenten
- Bahnlinien und Strassen haben glatte Kanten (Vektorkörper statt Raster)
- Im Assistenten: `?` für Erklärungen, `z` für eine Frage zurück
- Fortschrittsanzeige mit Zeitangaben

## [0.2.0] – 2026-12-27

### Hinzugefügt
- Terminal-Assistent `wizard.py`

### Geändert
- `relief.py` in wiederverwendbare Funktionen aufgeteilt

### Geändert
- `relief.py` in wiederverwendbare Funktionen aufgeteilt, Verhalten unverändert

## [0.1.0] – 2026-12-27

Erste Version. Im Slicer geprüft, noch nicht gedruckt.

### Hinzugefügt
- STL-Reliefs aus swissALTI3D, swissBUILDINGS3D 3.0 (CityGML) und swissTLM3D (Strassen und Wege)
- Rotation, Massstab, reale Grösse, Druckgrösse, Überhöhung, Sockel, Raster
- Automatische Kacheln in X/Y, Z-Schnitt mit `--z-mode` (`auto`, `low`, `mid`, `high`)
- Verbinder zwischen Schichten (`--z-joint`: Dübel, Zapfen), Ausrichthilfe zwischen Kacheln (`--xy-key`), `--clearance`
- Gravur: `--text-front`, `--text-bottom`, `© swisstopo`, Kachel- und Schichtnummer auch auf oberen Teilen
- Dateinamen mit Ortschaft, Massstab und Drehung, `--name`
- `--version`

### Geändert
- Koordinaten dürfen Leerzeichen enthalten (wie aus Google Maps kopiert)
- Das swissTLM3D-ZIP wird nach dem Entpacken gelöscht

### Behoben
- Höchstens vier Verbinder pro losem Teilstück, mit Mindestabstand; bei Platzmangel Dübel statt Zapfen
