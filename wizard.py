#!/usr/bin/env python3
"""Assistent für SwissRelief3D: fragt die Parameter ab, zeigt den Befehl und führt ihn aus."""
import re
import shlex
import sys

import requests

import swissrelief as relief

DEFAULTS = {a.dest: a.default for a in relief.build_parser()._actions}
DEFAULTS["format"] = "stl"


def number(text):
    value = float(text.replace(",", ".").replace("'", "").replace("’", "").removeprefix("1:"))
    if value < 0:
        raise ValueError("Bitte keine negative Zahl.")
    return value


def positive(text):
    value = number(text)
    if value == 0:
        raise ValueError("Muss grösser als 0 sein.")
    return value


def size(text):
    w, h = relief.pair(text.replace(" ", ""))
    if w <= 0 or h <= 0:
        raise ValueError("Beide Werte müssen grösser als 0 sein.")
    return f"{w:g}x{h:g}"


def coordinates(text):
    """Prüft die Eingabe und entfernt Leerzeichen, z. B. aus Google Maps."""
    e, n = relief.center(text)
    if not (2_480_000 <= e <= 2_840_000 and 1_070_000 <= n <= 1_300_000):
        raise ValueError("Das liegt nicht in der Schweiz. Vertippt oder Breite und Länge vertauscht?")
    return ",".join(re.split(r"[,;\s]+", re.sub(r"['’]", "", text).strip(" ()")))


def color_count(text):
    if text not in ("2", "3", "4"):
        raise ValueError("Bitte 2, 3 oder 4.")
    return int(text)


def rotation(text):
    return float(text.replace(",", ".")) % 360


class Back(Exception):
    """Der Benutzer will eine Frage zurück."""


HELP = {
    "center": "Mitte des Ausschnitts: GPS (47.249, 9.343, wie aus Google Maps) oder LV95 (E, N).",
    "retry": "GPS (47.249, 9.343) oder LV95 (E, N). Deine übrigen Angaben bleiben erhalten.",
    "way": "Aus zwei der drei Grössen Massstab, Gebiet und Druckgrösse ergibt sich die dritte.",
    "scale": "1:2000 heisst: 1 mm im Modell sind 2 m in der Natur.",
    "real": "Breite x Höhe des Ausschnitts in Metern. Eine Zahl = Quadrat.",
    "prnt": "Grösste Breite x Höhe in mm. Mit Gebiet wird dieses eingepasst, mit Massstab die Fläche gefüllt.",
    "rotation": "Kompassrichtung, die am Modell 'oben' ist: 0 = Norden, 90 = Osten.",
    "bed": "Nutzbare Fläche deines Druckers. Ist das Modell grösser, teilt das Tool es in Kacheln.\n"
           "Soll der Slicer das Teilen übernehmen, gib ein riesiges Bett an (z. B. 10000x10000).",
    "buildings": "Gebäude aus swissBUILDINGS3D 3.0. Dachüberstände werden bis unten ausgefüllt.",
    "roads": "Strassen und Wege aus swissTLM3D, leicht erhöht. Erster Download ca. 5 GB.",
    "water": "Seen werden eben und leicht vertieft, Flüsse zu flachen Rinnen (swissTLM3D).",
    "rails": "Ab ca. 0,9 mm Spurweite im Modell zwei Schienen, sonst ein Band.",
    "zfactor": "1 = naturgetreu, 2 = Gelände doppelt so hoch. Gebäude behalten ihre Proportionen.",
    "max_z": "Höchste Druckhöhe deines Druckers. Höhere Modelle werden waagrecht geschnitten.",
    "text_front": "Wird in die Vorderseite graviert. Der Sockel wird dafür mind. 8 mm hoch.",
    "text_bottom": "Wird unten graviert, zusätzlich zu © swisstopo.",
    "xy_key": "Trapeznasen im Sockel, damit sich Kacheln sauber zusammenschieben lassen.",
    "format": "stl: einfarbig. 3mf: farbig für AMS oder MMU (OrcaSlicer ab neueren Versionen, PrusaSlicer mit MMU-Profil).",
    "colors": "1 Gelände, 2 Wasser, 3 Gebäude und Verkehrswege, 4 Wald. Weniger Farben = weniger Spülabfall.",
    "fine": "Raster, Sockel, Spiel und Dateiname. Die Standardwerte sind meist gut.",
    "res": "Abstand der Messpunkte im Druck. Halb so gross = rund viermal so viele Dreiecke.",
    "base": "Höhe unter dem tiefsten Geländepunkt.",
    "clearance": "Luft zwischen Zapfen oder Nase und Aussparung. Klemmt es: grösser wählen.",
    "road_height": "So weit stehen Strassen über das Gelände vor.",
    "name": "Anfang des Dateinamens. Leer = Ortschaft am Mittelpunkt.",
    "z_joint": "Dübel: Filamentstücke in beide Teile. Zapfen: am unteren Teil angedruckt.",
    "z_mode": "auto: tief, falls die Schnittflächen rechteckig werden, sonst in der Mitte.",
    "run": "Schreibt die STL-Dateien. 'n' beendet nur den Assistenten.",
}


def ask(key, question, default=None, convert=str, empty=False, choices=None):
    if isinstance(default, float):
        default = f"{default:g}"
    extra = "?" if key == "center" else "?/z"     # ganz am Anfang gibt es kein Zurück
    if choices:                                   # der Standardwert ist gross geschrieben
        hint = f" [{choices}/{extra}]"
    else:
        hint = f" [{default}]" if default not in (None, "") else ""
        hint += f" ({extra})"
    while True:
        text = input(f"{question}{hint}: ").strip()
        if text == "?":
            print("  " + HELP[key].replace("\n", "\n  "))
            continue
        if text.lower() == "z":
            raise Back
        text = text or ("" if default is None else str(default))
        if not text and not empty:
            print("  Hier brauche ich eine Angabe.")
            continue
        try:
            return convert(text)
        except (ValueError, SystemExit) as error:
            print(f"  Das habe ich nicht verstanden. {error}")


def yes(key, question, default=True):
    def parse(text):
        if text[:1].lower() in ("j", "y", "n"):
            return text[:1].lower() != "n"
        raise ValueError("Bitte j oder n.")
    return ask(key, question, "j" if default else "n", parse, choices="J/n" if default else "j/N")


def optional(key, question, default):
    note = "- = löschen" if default else "leer = keine Angabe"
    text = ask(key, f"{question} ({note})", default, empty=True)
    return "" if text == "-" else text


def choose(key, question, options, default):
    """options: {Wert: Erklärung}"""
    print(question)
    for k, (value, text) in enumerate(options.items(), 1):
        print(f"  {k}) {value:8} {text}")
    keys = list(options)

    def pick(text):
        if text in options:
            return text
        if text.isdigit() and 0 < int(text) <= len(keys):
            return keys[int(text) - 1]
        raise ValueError(f"Bitte 1 bis {len(keys)} wählen.")

    return ask(key, "Auswahl", default, pick)


def to_argv(values):
    """Nur Abweichungen vom Standard, damit der Befehl kurz bleibt."""
    argv = []
    for key, value in values.items():
        flag = "--" + ("max-print" if key == "prnt" else key.replace("_", "-"))
        if value is True:
            argv.append(flag)
        elif value not in (False, None, ""):
            default = DEFAULTS.get(key)
            if isinstance(default, tuple):
                default = f"{default[0]:g}x{default[1]:g}"
            if value != default:
                argv.append(f"{flag}={value}" if str(value).startswith("-") else flag)
                if not str(value).startswith("-"):
                    argv.append(f"{value:g}" if isinstance(value, float) else str(value))
    return argv


def parse(values):
    return relief.build_parser().parse_args(to_argv(settings(values)))


_model = {}


def model(values):
    """Geodaten nur neu laden, wenn sich etwas geändert hat, das die Höhe beeinflusst."""
    values = settings(values)
    later = ("z_mode", "z_joint", "max_z", "text_bottom", "clearance", "name")
    key = tuple(to_argv({k: v for k, v in values.items() if k not in later}))
    if _model.get("key") != key:
        print("\nIch lade jetzt die Geodaten, um die Höhe zu kennen.")
        args = parse(values)
        pl = relief.plan(args)
        _model.update(key=key, plan=pl, height=relief.load(args, pl))
        print(f"→ Modellhöhe {_model['height'].max():.0f} mm")
    return _model["plan"], _model["height"]


def cuts(values):
    pl, height = model(values)
    return relief.plan_cuts(parse(values), pl, height).cuts


def cut_options(values):
    options = {}
    for mode, text in (("auto", "Empfehlung"), ("low", "so tief wie möglich"),
                       ("mid", "Mitte"), ("high", "so hoch wie möglich")):
        where = ", ".join(f"{c:.0f}" for c in cuts(values | {"z_mode": mode}))
        options[mode] = f"{text}: Schnitt bei {where} mm"
    return options


def tiles(values):
    return relief.plan(parse(values))


def always(v):
    return True


def fine(v):
    return v.get("fine", False)


# (Schlüssel, Bedingung, Frage(Antworten, bisheriger Wert))
STEPS = [
    ("center", always, lambda v, d: ask("center", "Mittelpunkt (aus Google Maps kopieren geht)", d, coordinates)),
    ("way", always, lambda v, d: choose("way", "\nWie willst du den Ausschnitt festlegen?", {
        "massstab": "Massstab und Druckgrösse", "gebiet": "Gebiet in Metern und Druckgrösse",
        "real": "Massstab und Gebiet in Metern"}, d or "massstab")),
    ("scale", lambda v: v["way"] != "gebiet", lambda v, d: ask("scale", "Massstab 1:", d or 2000, positive)),
    ("real", lambda v: v["way"] != "massstab", lambda v, d: ask("real", "Gebiet in Metern (BxH)", d or "400x400", size)),
    ("prnt", lambda v: v["way"] != "real", lambda v, d: ask("prnt", "Maximale Druckgrösse in mm (BxH)", d or "200x200", size)),
    ("rotation", always, lambda v, d: ask("rotation", "Drehung in Grad (0 = Norden oben)", d or 0, rotation)),
    ("bed", always, lambda v, d: ask("bed", "Druckbett in mm (ist das Modell grösser, wird gekachelt)", d or "220x220", size)),
    ("buildings", always, lambda v, d: yes("buildings", "\nGebäude?", d is not False)),
    ("roads", always, lambda v, d: yes("roads", "Strassen und Wege? (Strassen, Gewässer, Bahn: einmalig mehrere GB)", bool(d))),
    ("water", always, lambda v, d: yes("water", "Gewässer?", bool(d))),
    ("rails", always, lambda v, d: yes("rails", "Bahnlinien?", bool(d))),
    ("zfactor", always, lambda v, d: ask("zfactor", "Überhöhung des Geländes", d or 1.0, positive)),
    ("max_z", always, lambda v, d: ask("max_z", "Maximale Druckhöhe in mm", d or 250.0, positive)),
    ("text_front", always, lambda v, d: optional("text_front", "Text auf der Vorderseite", d)),
    ("text_bottom", always, lambda v, d: optional("text_bottom", "Text auf der Unterseite", d)),
    ("xy_key", lambda v: tiles(v).nx * tiles(v).ny > 1,
     lambda v, d: "trapez" if yes("xy_key", "Ausrichthilfe zwischen den Kacheln?", d != "none") else "none"),
    ("format", always, lambda v, d: choose("format", "Ausgabeformat:", {
        "stl": "einfarbig", "3mf": "mehrfarbig (AMS/MMU)"}, d or "stl")),
    ("colors", lambda v: v["format"] == "3mf",
     lambda v, d: int(ask("colors", "Anzahl Farben (2-4)", d or 4, color_count))),
    ("fine", always, lambda v, d: yes("fine", "Feineinstellungen?", bool(d))),
    ("res", fine, lambda v, d: ask("res", "Raster in mm", d or 0.3, positive)),
    ("base", fine, lambda v, d: ask("base", "Sockel in mm", d or 3.0, positive)),
    ("clearance", fine, lambda v, d: ask("clearance", "Spiel der Verbinder in mm", 0.2 if d is None else d, number)),
    ("road_height", lambda v: fine(v) and v["roads"],
     lambda v, d: ask("road_height", "Strassen erhöhen um mm", 0.3 if d is None else d, number)),
    ("name", fine, lambda v, d: optional("name", "Dateiname statt Ortsname", d)),
    ("z_joint", lambda v: bool(cuts(v)), lambda v, d: choose("z_joint", "\nEs braucht einen Z-Schnitt. Verbindung der Teile:", {
        "dowels": "Löcher für 1,75-mm-Filament", "pins": "angedruckte Zapfen", "none": "keine"}, d or "dowels")),
    ("z_mode", lambda v: bool(cuts(v)),
     lambda v, d: choose("z_mode", "Lage des Schnitts:", cut_options(v), d or "auto")),
]


def settings(values):
    return {k: x for k, x in values.items() if k not in ("way", "fine", "run")}


def step_run(v, d):
    model(settings(v))
    print("\nDein Befehl (zum Kopieren):\n")
    print("  python relief.py " + shlex.join(to_argv(settings(v))) + "\n")
    return yes("run", "Jetzt ausführen?")


def interview():
    answers, history, i = {}, [], 0
    steps = STEPS + [("run", always, step_run)]
    while i < len(steps):
        key, condition, question = steps[i]
        try:
            # nur Antworten früherer, aktuell gültiger Fragen verwenden
            values = {}
            for k, cond, _ in steps[:i]:
                if k in answers and cond(settings(values) | values):
                    values[k] = answers[k]
            context = settings(values) | {k: values[k] for k in ("way", "fine", "format") if k in values}
            if not condition(context):
                i += 1
                continue
            answers[key] = question(values if key == "run" else context, answers.get(key))
        except Back:
            if history:
                i = history.pop()
            else:
                print("  Weiter zurück geht es nicht.")
            continue
        except (SystemExit, requests.RequestException, OSError) as error:
            # Laden fehlgeschlagen: nur die Koordinaten neu fragen, alles andere bleibt
            print(f"\n  Das hat nicht geklappt: {error}")
            try:
                answers["center"] = ask("retry", "Neuer Mittelpunkt (Enter = nochmals versuchen)",
                                        answers["center"], coordinates)
            except Back:
                i = history.pop()
            continue
        if key == "bed":
            try:
                pl = tiles(settings(values | {key: answers[key]}))
            except SystemExit as error:
                print(f"  {error}")
                i = 1                                # zurück zur Wahl der Grössen
                history = [0]
                continue
            print(f"→ Massstab 1:{pl.scale:.0f}, {pl.w:.0f} x {pl.h:.0f} mm, {pl.nx} x {pl.ny} Kachel(n)")
        history.append(i)
        i += 1
    return settings(values), answers["run"]


def main():
    print(f"SwissRelief3D {relief.__version__}")
    print("Enter = Wert in [Klammern], ? = Erklärung, z = zurück\n")
    values, run = interview()
    if run:
        args = parse(values)
        pl, height = model(values)
        relief.export(args, pl, height, relief.plan_cuts(args, pl, height))
        relief.summary()
        print("Datenquelle: Bundesamt für Landestopografie swisstopo")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nAbgebrochen.")
