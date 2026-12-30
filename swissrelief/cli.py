"""Kommandozeile und Ablauf: planen, laden, exportieren."""
from pathlib import Path
from types import SimpleNamespace
import argparse
import math
import numpy as np
import shapely
import sys

from . import data, geo, layers, mesh, output, progress
from .version import __version__


def build_parser():
    """Alle Parameter samt Standardwerten; auch für Assistenten und Oberflächen."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=f"SwissRelief3D {__version__}")
    p.add_argument("--center", required=True, nargs="+", help="'47.386,9.279' oder '2738000,1250000'")
    p.add_argument("--rotation", type=float, default=0, help="Grad, Richtung der Oberkante")
    p.add_argument("--scale", type=float, help="Massstabszahl, z. B. 2000")
    p.add_argument("--real", type=geo.pair, help="Ausschnitt in Metern, BxH oder eine Zahl (Quadrat)")
    p.add_argument("--print", "--max-print", dest="prnt", type=geo.pair,
                   help="maximale Druckgrösse in mm, BxH oder eine Zahl (Quadrat)")
    p.add_argument("--bed", type=geo.pair, default=(220, 220), help="Druckbett in mm, BxH oder eine Zahl (Quadrat)")
    p.add_argument("--max-z", type=float, default=250, help="max. Druckhöhe in mm")
    p.add_argument("--z-mode", choices=["auto", "low", "mid", "high"], default="auto",
                   help="Lage des waagrechten Schnitts")
    p.add_argument("--z-joint", choices=["dowels", "pins", "none"], default="dowels",
                   help="Verbindung gestapelter Teile")
    p.add_argument("--xy-key", choices=["trapez", "none"], default="trapez",
                   help="Ausrichthilfe zwischen Kacheln")
    p.add_argument("--clearance", type=float, default=0.2, help="Spiel der Verbinder in mm")
    p.add_argument("--name", help="Dateiname statt Ortsname")
    p.add_argument("--text-front", help="Gravur auf der Vorderseite")
    p.add_argument("--text-bottom", help="Gravur auf der Unterseite (zusätzlich zu © swisstopo)")
    p.add_argument("--zfactor", type=float, default=1.0)
    p.add_argument("--base", type=float, default=3.0, help="Sockel in mm")
    p.add_argument("--res", type=float, default=0.3, help="Raster in mm")
    p.add_argument("--buildings", action="store_true")
    p.add_argument("--roads", action="store_true")
    p.add_argument("--road-height", type=float, default=0.3)
    p.add_argument("--water", action="store_true", help="Seen eben, Flüsse als Rinne")
    p.add_argument("--water-depth", type=float, default=0.4)
    p.add_argument("--rails", action="store_true", help="Bahnlinien")
    p.add_argument("--rail-height", type=float, default=0.3)
    p.add_argument("--format", choices=["stl", "3mf"], help="Standard: stl, mit --colors 3mf")
    p.add_argument("--colors", type=int, choices=[2, 3, 4], help="Filamente, wählt 3mf (Standard 4)")
    p.add_argument("--simplify", type=float, default=0.05,
                   help="Netz vereinfachen: erlaubte Abweichung in mm, 0 = aus")
    p.add_argument("--cache", type=Path, default=Path("cache"))
    p.add_argument("--out", type=Path, default=Path("output"))
    return p


def plan(a):
    """Masse, Raster und Kacheln berechnen. Ohne Netz- und Dateizugriff, a bleibt unverändert."""
    if a.format == "stl" and a.colors:
        sys.exit("STL kennt keine Farben: --format stl weglassen oder --colors entfernen.")
    scale, (w, h) = geo.dimensions(a.scale, a.real, a.prnt)
    nx, ny = math.ceil(w / a.bed[0] - 1e-9), math.ceil(h / a.bed[1] - 1e-9)
    if a.xy_key != "none":                  # Nasen brauchen Platz auf dem Druckbett
        if nx > 1:
            nx = math.ceil(w / (a.bed[0] - mesh.KEY_LEN) - 1e-9)
        if ny > 1:
            ny = math.ceil(h / (a.bed[1] - mesh.KEY_LEN) - 1e-9)
    step_x, step_y = math.ceil(w / nx / a.res), math.ceil(h / ny / a.res)
    return SimpleNamespace(
        format=a.format or ("3mf" if a.colors else "stl"), colors=a.colors or 4,
        scale=scale, w=w, h=h, nx=nx, ny=ny, step_x=step_x, step_y=step_y,
        xs=np.linspace(-w / 2, w / 2, nx * step_x + 1),
        ys=np.linspace(-h / 2, h / 2, ny * step_y + 1),
        base=max(a.base, 8) if a.text_front else a.base,
        frame=geo.Frame(geo.center(" ".join(a.center)), a.rotation, scale))


def load(a, pl):
    """Geodaten laden und die Höhenkarte aufbauen."""
    progress.restart_clock()                        # Wartezeit im Assistenten nicht mitzählen
    a.cache.mkdir(parents=True, exist_ok=True)
    e, n = pl.frame.world(*np.meshgrid(pl.xs, pl.ys))
    bbox = (e.min(), n.min(), e.max(), n.max())
    progress.step("Gelände laden")
    ground = data.terrain(e, n, a.res * pl.scale / 1000, a.cache)
    zmin = ground.min()
    height = pl.base + (ground - zmin) * 1000 / pl.scale * a.zfactor
    pl.water = np.zeros(height.shape, bool)
    if a.water:
        progress.step("Gewässer")
        pl.water = layers.add_water(height, ground, pl.xs, pl.ys, pl.frame, bbox, a.cache, a.water_depth,
                  zmin, pl.base, a.zfactor, pl.scale)
    # Bahn und Strassen bleiben Vektoren und werden erst beim Export aufgesetzt
    pl.surface, pl.overlays = height.copy(), []
    if pl.format == "3mf":
        pl.floor = output.surface_floor(pl.surface)
        pl.forest = np.zeros(height.shape, bool)
        if pl.colors >= 4:
            progress.step("Wald")
            pl.forest = layers.forest_cells(pl.xs, pl.ys, pl.frame, bbox, a.cache)
    if a.rails:
        progress.step("Bahnlinien lesen")
        pl.overlays.append((layers.rail_shapes(pl.frame, bbox, a.cache), a.rail_height))
    if a.roads:
        progress.step("Strassen lesen")
        pl.overlays.append((layers.road_shapes(pl.frame, bbox, a.cache), a.road_height))
    if a.buildings:
        progress.step("Gebäude einbauen")
        layers.add_buildings(height, ground, pl.xs, pl.ys, pl.frame, data.buildings(bbox, a.cache),
                      zmin, pl.base, a.zfactor, pl.scale)
    pl.houses = height > pl.surface + 1e-6
    return height


def plan_cuts(a, pl, height):
    """Z-Schnitt bestimmen. Schnell genug, um verschiedene Einstellungen auszuprobieren."""
    limit = a.max_z - (mesh.PIN_H if a.z_joint == "pins" else 0)
    tiles = []
    for ty in range(pl.ny):
        for tx in range(pl.nx):
            part = height[ty * pl.step_y:(ty + 1) * pl.step_y + 1,
                          tx * pl.step_x:(tx + 1) * pl.step_x + 1]
            tiles.append((part.min(), part.max()))
    cuts, mode = mesh.cut_planes(height.max(), tiles, limit, a.z_mode, max(20, pl.base + 2))
    tall = [bool(cuts) and hi > limit for _, hi in tiles]
    return SimpleNamespace(cuts=cuts, mode=mode, tall=tall)


def export(a, pl, height, zc):
    """Körper bauen und als STL schreiben. Gibt die Dateipfade zurück."""
    progress.restart_clock()                        # Wartezeit im Assistenten nicht mitzählen
    a.out.mkdir(parents=True, exist_ok=True)
    name = geo.slug(a.name or geo.place_name(pl.frame.c)) + f"_1-{pl.scale:.0f}"
    if a.rotation % 360:
        name += f"_r{a.rotation % 360:.0f}"
    xs, ys, nx, ny = pl.xs, pl.ys, pl.nx, pl.ny
    written = []
    for ty in range(ny):
        for tx in range(nx):
            i, j = tx * pl.step_x, ty * pl.step_y
            width, depth = xs[i + pl.step_x] - xs[i], ys[j + pl.step_y] - ys[j]
            tile = mesh.solid_mesh(xs[i:i + pl.step_x + 1], ys[j:j + pl.step_y + 1],
                         height[j:j + pl.step_y + 1, i:i + pl.step_x + 1])
            front = None
            if a.text_front and ty == 0:       # Text läuft über die ganze Modellbreite
                front = (a.text_front, 7, pl.w * 0.9, pl.base - 2)
            tile_cuts = zc.cuts if zc.tall[ty * nx + tx] else []
            suffix = f"_x{tx + 1}_y{ty + 1}" if nx * ny > 1 else ""
            tag = suffix[1:] + "_" if suffix else ""
            number = f"  {tag}z1" if tile_cuts else f"  {suffix[1:]}" if suffix else ""
            label = f"Kachel {ty * nx + tx + 1}/{nx * ny}: "
            progress.step(label + "Körper bauen")
            body = mesh.to_body(*tile)
            if pl.overlays:
                progress.step(label + "Bahn/Strassen aufsetzen")
            layers = {}                        # gleiche Höhe: nur einmal aufsetzen
            for shape, raise_mm in pl.overlays:
                layers.setdefault(raise_mm, []).append(shape)
            for raise_mm, shapes in layers.items():
                body = mesh.drape(body, xs[i:i + pl.step_x + 1], ys[j:j + pl.step_y + 1],
                             pl.surface[j:j + pl.step_y + 1, i:i + pl.step_x + 1],
                             shapely.union_all(shapes), raise_mm)
                body.num_tri()      # manifold rechnet sonst erst später; so stimmt die Zeitangabe
            progress.step(label + "Gravur und Verbinder")
            body = mesh.engrave(body, width, depth, front, a.text_bottom, pl.base,
                           pl.w / 2 - (xs[i] - xs[0]), number)
            connectors = mesh.joints(body, tile_cuts, a.z_joint, a.clearance)
            if a.xy_key != "none":
                body = mesh.xy_keys(body, width, depth, pl.base, a.clearance,
                               tx > 0, tx < nx - 1, ty > 0, ty < ny - 1)
            progress.step(label + pl.format.upper() + " schreiben")
            for k, part in enumerate(mesh.z_slices(body, tile_cuts, connectors, tag, a.simplify)):
                if part is None:
                    continue
                layer = f"_z{k + 1}" if tile_cuts else ""
                path = a.out / f"{name}{suffix}{layer}.{pl.format}"
                verts, faces = part
                if pl.format == "3mf":
                    offset = (xs[i], ys[j], [0, *tile_cuts][k])
                    output.write_3mf(path, verts, faces, output.classify(verts, faces, offset, pl, pl.colors))
                else:
                    output.write_stl(path, verts[faces])
                print("Geschrieben:", path)
                written.append(path)
    return written


def main(argv=None):
    a = build_parser().parse_args(argv)
    pl = plan(a)
    print(f"Massstab 1:{pl.scale:.0f}, {pl.w:.0f} x {pl.h:.0f} mm, {pl.nx} x {pl.ny} Kachel(n)")
    if a.colors and not a.format:
        print("Farben verlangt: Ausgabe als 3MF.")
    if pl.base > a.base:
        print("Sockel für die Frontgravur auf 8 mm erhöht.")
    height = load(a, pl)
    zc = plan_cuts(a, pl, height)
    info = f", Schnitt ({zc.mode}) bei " + ", ".join(f"{c:.0f}" for c in zc.cuts) + " mm" if zc.cuts else ""
    print(f"Höhe {height.max():.0f} mm{info}")
    export(a, pl, height, zc)
    progress.summary()
    print("Datenquelle: Bundesamt für Landestopografie swisstopo")
