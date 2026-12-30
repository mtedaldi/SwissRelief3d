"""Ebenen auf das Raster oder als Flächen abbilden."""
import numpy as np
import re
import shapely

from . import data, progress


def burn(height, xs, ys, tri):
    """Dreieck (3x3: u, v, Höhe) in die Höhenkarte schreiben, höchster Wert gewinnt."""
    (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = tri
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(det) < 1e-9:                                   # senkrechte Wand
        return
    i0, i1 = np.searchsorted(xs, min(x0, x1, x2)), np.searchsorted(xs, max(x0, x1, x2), "right")
    j0, j1 = np.searchsorted(ys, min(y0, y1, y2)), np.searchsorted(ys, max(y0, y1, y2), "right")
    if i0 >= i1 or j0 >= j1:
        return
    x, y = np.meshgrid(xs[i0:i1], ys[j0:j1])
    a = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / det
    b = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / det
    c = 1 - a - b
    hit = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
    win = height[j0:j1, i0:i1]
    win[hit] = np.maximum(win[hit], (a * z0 + b * z1 + c * z2)[hit])


def add_buildings(height, ground, xs, ys, frame, blist, zmin, base, zf, scale):
    import mapbox_earcut as earcut
    s = 1000 / scale
    count = 0
    for rings in blist:
        pts = np.vstack(rings)
        u, v = frame.model(pts[:, 0], pts[:, 1])
        if u.max() < xs[0] or u.min() > xs[-1] or v.max() < ys[0] or v.min() > ys[-1]:
            continue
        i = np.clip(np.searchsorted(xs, u), 0, len(xs) - 1)
        j = np.clip(np.searchsorted(ys, v), 0, len(ys) - 1)
        count += 1
        if count % 50 == 0:
            progress.counter(f"{count} Gebäude")
        zg = ground[j, i].min()                 # Geländepunkt unter dem Gebäude
        foot = base + (zg - zmin) * s * zf      # nur das Gelände wird überhöht
        for ring in rings:
            ru, rv = frame.model(ring[:, 0], ring[:, 1])
            xy = np.column_stack([ru, rv])
            tris = earcut.triangulate_float64(xy, np.array([len(xy)], np.uint32))
            p = np.column_stack([xy, foot + (ring[:, 2] - zg) * s])
            for t in tris.reshape(-1, 3):
                burn(height, xs, ys, p[t])
    progress.counter(f"{count} Gebäude", True)


def to_model(geom, frame):
    return shapely.transform(shapely.force_2d(geom),
                             lambda c: np.column_stack(frame.model(c[:, 0], c[:, 1])))


def cells(shapes, xs, ys):
    """Rasterpunkte, die in einer der Flächen liegen; rechnet nur in deren Umgebung."""
    from affine import Affine
    from rasterio.features import rasterize
    mask = np.zeros((len(ys), len(xs)), bool)
    shapes = [shape for shape in shapes if not shape.is_empty]
    if not shapes:
        return mask
    x0, y0, x1, y1 = shapely.total_bounds(shapes)
    i0, i1 = np.searchsorted(xs, x0), np.searchsorted(xs, x1, "right")
    j0, j1 = np.searchsorted(ys, y0), np.searchsorted(ys, y1, "right")
    if i0 >= i1 or j0 >= j1:
        return mask
    dx, dy = xs[1] - xs[0], ys[1] - ys[0]
    transform = Affine(dx, 0, xs[i0] - dx / 2, 0, dy, ys[j0] - dy / 2)
    mask[j0:j1, i0:i1] = rasterize(shapes, out_shape=(j1 - j0, i1 - i0), transform=transform,
                                   dtype="uint8").astype(bool)
    return mask


def add_water(height, ground, xs, ys, frame, bbox, cache, depth, zmin, base, zf, scale):
    """Seen eben auf Uferhöhe (leicht vertieft), Fliessgewässer als flache Rinne."""
    lake_cells = np.zeros(height.shape, bool)
    for geom, f in data.tlm_features(bbox, cache, "bodenbedeckung"):
        if not ("stehend" in f.get("objektart", "") or f.get("objektart") == "10"):
            continue
        inside = cells([to_model(geom, frame)], xs, ys)
        if not inside.any():
            continue
        z = shapely.get_coordinates(geom, include_z=True)[:, 2]
        level = np.median(z) if np.isfinite(z).all() else np.median(ground[inside])
        height[inside] = max(base + (level - zmin) * 1000 / scale * zf - depth, 1.0)
        lake_cells |= inside
    streams = []
    for geom, f in data.tlm_features(bbox, cache, "fliessgewaesser"):
        if any("unterirdisch" in value for value in f.values()):
            continue
        streams.append(to_model(geom, frame).buffer(0.4))
    stream_cells = cells(streams, xs, ys) & ~lake_cells
    height[stream_cells] -= depth
    return lake_cells | stream_cells


def forest_cells(xs, ys, frame, bbox, cache):
    shapes = [to_model(geom, frame) for geom, f in data.tlm_features(bbox, cache, "bodenbedeckung")
              if "wald" in f.get("objektart", "")]
    return cells(shapes, xs, ys)


GAUGES = {"normalspur": 1.435, "0": 1.435, "4": 1.435, "kleinbahn": 0.6, "5": 0.6}   # sonst Meterspur


def rail_shapes(frame, bbox, cache):
    """Zwei Schienen, wenn die Spur breit genug zum Drucken ist, sonst ein Band."""
    shapes = []
    for geom, f in data.tlm_features(bbox, cache, "eisenbahn"):
        if "tunnel" in f.get("kunstbaute", ""):
            continue
        kind = f.get("objektart", "")
        gauge = next((v for k, v in GAUGES.items() if kind == k or (len(k) > 1 and kind.startswith(k))), 1.0)
        width = gauge / frame.m                 # Spurweite in mm im Modell
        line = to_model(geom, frame)
        if width >= 0.9:
            for side in (width / 2, -width / 2):
                shapes.append(line.offset_curve(side).buffer(0.2))
        else:
            shapes.append(line.buffer(0.4))
    return shapely.union_all(shapes)


# Breiten in m für Klassen ohne Zahl im Namen (Richtwerte je Fahrbahn); 0 = nicht zeichnen
ROAD_WIDTHS = {
    "autobahn": 11, "autostrasse": 10, "ausfahrt": 6, "einfahrt": 6, "zufahrt": 7,
    "raststaette": 6, "dienstzufahrt": 3, "platz": 4, "klettersteig": 1,
    "verbindung": 0,         # virtuelle Verbindung im Netz
    "autozug": 0, "faehre": 0, "markierte spur": 0,      # keine sichtbare Strasse
}


def road_width(kind):
    """Breite in m zur Objektart, None falls unbekannt."""
    kind = kind.lower().replace("ä", "ae").replace("_", " ")
    number = re.match(r"(\d+)m", kind)
    return float(number[1]) if number else ROAD_WIDTHS.get(kind)


def road_shapes(frame, bbox, cache):
    parts, unknown = [], set()
    for geom, f in data.tlm_features(bbox, cache, "strassen_strasse"):
        if "tunnel" in f.get("kunstbaute", ""):
            continue
        width = road_width(f["objektart"])
        if width is None:
            unknown.add(f["objektart"])
            width = 4
        if width:
            parts.append(to_model(geom, frame).buffer(max(width / frame.m, 0.8) / 2))
    if unknown:
        print("Hinweis: unbekannte Strassenklassen (4 m angenommen):", ", ".join(sorted(unknown)))
    return shapely.union_all(parts)
