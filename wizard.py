#!/usr/bin/env python3
"""Assistent für SwissRelief3D: fragt die Parameter ab, zeigt den Befehl und führt ihn aus."""
import shlex
import sys

import relief

DEFAULTS = {a.dest: a.default for a in relief.build_parser()._actions}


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
    relief.center(text)
    return ",".join(relief.re.split(r"[,;\s]+", relief.re.sub(r"['’]", "", text).strip(" ()")))


def rotation(text):
    return float(text.replace(",", ".")) % 360


def ask(question, default=None, convert=str):
    hint = f" [{default}]" if default not in (None, "") else ""
    while True:
        text = input(f"{question}{hint}: ").strip() or ("" if default is None else str(default))
        if not text:
            print("  Hier brauche ich eine Angabe.")
            continue
        try:
            return convert(text)
        except (ValueError, SystemExit) as error:
            print(f"  Das habe ich nicht verstanden. {error}")


def optional(question):
    return input(f"{question} (leer = keine): ").strip()


def yes(question, default=True):
    text = input(f"{question} [{'J/n' if default else 'j/N'}]: ").strip().lower()
    return default if not text else text.startswith(("j", "y"))


def choose(question, options, default):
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

    return ask("Auswahl", default, pick)


def to_argv(values):
    """Nur Abweichungen vom Standard, damit der Befehl kurz bleibt."""
    argv = []
    for key, value in values.items():
        flag = "--" + ("print" if key == "prnt" else key.replace("_", "-"))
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


def ask_extent():
    way = choose("\nWie willst du den Ausschnitt festlegen?", {
        "massstab": "Massstab und Druckgrösse",
        "gebiet": "Gebiet in Metern und Druckgrösse",
        "real": "Massstab und Gebiet in Metern"}, "massstab")
    values = {}
    if way != "gebiet":
        values["scale"] = ask("Massstab 1:", 2000, positive)
    if way != "massstab":
        values["real"] = ask("Gebiet in Metern (BxH)", "400x400", size)
    if way != "real":
        values["prnt"] = ask("Druckgrösse in mm (BxH)", "200x200", size)
    return values


def main():
    print(f"SwissRelief3D {relief.__version__} – Enter übernimmt den Wert in [Klammern].\n")
    v = {"center": ask("Mittelpunkt (aus Google Maps kopieren geht)", convert=coordinates)}

    while True:                               # Masse, bis die Kachelung passt
        extent = ask_extent()
        v.update({"scale": None, "real": None, "prnt": None} | extent)
        v["rotation"] = ask("Drehung in Grad (0 = Norden oben)", 0, rotation)
        v["bed"] = ask("Druckbett in mm (gross = Slicer kachelt)", "220x220", size)
        try:
            pl = relief.plan(relief.build_parser().parse_args(to_argv(v)))
        except SystemExit as error:
            print(f"  {error}")
            continue
        print(f"→ Massstab 1:{pl.scale:.0f}, {pl.w:.0f} x {pl.h:.0f} mm, {pl.nx} x {pl.ny} Kachel(n)")
        if yes("Passt das?"):
            break

    v["buildings"] = yes("\nGebäude?")
    v["roads"] = yes("Strassen und Wege? (beim ersten Mal mehrere GB Download)", False)
    v["zfactor"] = ask("Überhöhung des Geländes", 1.0, positive)
    v["max_z"] = ask("Maximale Druckhöhe in mm", 250.0, positive)
    v["text_front"] = optional("Text auf der Vorderseite")
    v["text_bottom"] = optional("Text auf der Unterseite")
    if pl.nx * pl.ny > 1:
        v["xy_key"] = "trapez" if yes("Ausrichthilfe zwischen den Kacheln?") else "none"
    if yes("Feineinstellungen (Raster, Sockel, Spiel, Dateiname)?", False):
        v["res"] = ask("Raster in mm (kleiner = feiner, grössere Dateien)", 0.3, positive)
        v["base"] = ask("Sockel in mm", 3.0, positive)
        v["clearance"] = ask("Spiel der Verbinder in mm", 0.2, number)
        if v["roads"]:
            v["road_height"] = ask("Strassen erhöhen um mm", 0.3, number)
        v["name"] = optional("Dateiname statt Ortsname")

    print("\nIch lade jetzt die Geodaten, um die Höhe zu kennen.")
    args = relief.build_parser().parse_args(to_argv(v))
    pl = relief.plan(args)
    height = relief.load(args, pl)
    print(f"→ Modellhöhe {height.max():.0f} mm")

    if relief.plan_cuts(args, pl, height).cuts:
        print("\nDas ist höher als die Druckhöhe, es braucht einen Z-Schnitt.")
        v["z_joint"] = choose("Verbindung der Teile:", {
            "dowels": "Löcher für 1,75-mm-Filament", "pins": "angedruckte Zapfen",
            "none": "keine"}, "dowels")
        options = {}
        for mode, text in (("auto", "Empfehlung"), ("low", "so tief wie möglich"),
                           ("mid", "Mitte"), ("high", "so hoch wie möglich")):
            trial = relief.build_parser().parse_args(to_argv(v | {"z_mode": mode}))
            cuts = relief.plan_cuts(trial, pl, height).cuts
            options[mode] = f"{text}: Schnitt bei " + ", ".join(f"{c:.0f}" for c in cuts) + " mm"
        v["z_mode"] = choose("Lage des Schnitts:", options, "auto")

    argv = to_argv(v)
    print("\nDein Befehl (zum Kopieren):\n")
    print("  python relief.py " + shlex.join(argv) + "\n")
    if yes("Jetzt ausführen?"):
        args = relief.build_parser().parse_args(argv)
        relief.export(args, pl, height, relief.plan_cuts(args, pl, height))
        print("Datenquelle: Bundesamt für Landestopografie swisstopo")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nAbgebrochen.")
