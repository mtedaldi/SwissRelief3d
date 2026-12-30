#!/usr/bin/env python3
"""SwissRelief3D: druckbare STL-Reliefs aus swisstopo-Daten."""
import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import requests
import shapely
from pyproj import Transformer

__version__ = "0.5.0"

STAC = "https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.{}/items"
TO_WGS = Transformer.from_crs(2056, 4326, always_xy=True)
TO_LV95 = Transformer.from_crs(4326, 2056, always_xy=True)


_start = time.monotonic()


_log = []                                   # (Phase, Schritt, Zeitpunkt)


def restart_clock():
    global _start
    _start = time.monotonic()


def step(text):
    """Arbeitsschritt mit verstrichener Zeit (min:s) melden."""
    m, sec = divmod(int(time.monotonic() - _start), 60)
    print(f"[{m:02d}:{sec:02d}] {text}", flush=True)
    _log.append((_start, text, time.monotonic()))


def summary():
    """Dauer je Schritt, über alle Kacheln addiert."""
    now, total = time.monotonic(), {}
    for k, (phase, text, begin) in enumerate(_log):
        follows = k + 1 < len(_log) and _log[k + 1][0] == phase
        end = _log[k + 1][2] if follows else (_log[k + 1][0] if k + 1 < len(_log) else now)
        name = re.sub(r"^Kachel \d+/\d+: ", "", text)
        total[name] = total.get(name, 0) + end - begin
    print("\nZeiten:")
    for name, seconds in total.items():
        print(f"  {seconds:8.1f} s  {name}")
    print(f"  {sum(total.values()):8.1f} s  Total")
    _log.clear()


def counter(text, done=False):
    """Laufende Zeile überschreiben, nur in einem echten Terminal."""
    if sys.stdout.isatty():
        print(f"\r        {text}   ", end="\n" if done else "", flush=True)


def pair(text):
    """'BxH'; eine einzelne Zahl ergibt ein Quadrat."""
    parts = text.lower().split("x")
    a, b = parts * 2 if len(parts) == 1 else parts
    return float(a), float(b)


def center(text):
    parts = re.split(r"[,;\s]+", re.sub(r"['’]", "", text).strip(" ()"))
    if len(parts) != 2:
        sys.exit("--center erwartet zwei Zahlen, z. B. 47.386, 9.279")
    a, b = map(float, parts)
    if a > 1_000_000:                     # LV95: E,N
        return a, b
    return TO_LV95.transform(b, a)        # WGS84: lat,lon


def dimensions(scale, real, box):
    """Massstabszahl und Druckgrösse in mm aus zwei von drei Angaben.
    Mit Massstab wird die Box ausgefüllt, mit Gebiet wird dieses in die Box eingepasst."""
    if sum(v is not None for v in (scale, real, box)) != 2:
        sys.exit("Genau zwei von --scale, --real, --max-print angeben.")
    if scale is None:
        scale = max(real[0] * 1000 / box[0], real[1] * 1000 / box[1])
        box = None                          # Seitenverhältnis kommt vom Gebiet
    if box is None:
        box = (real[0] * 1000 / scale, real[1] * 1000 / scale)
    return scale, box


class Frame:
    """Modell (u, v in mm) <-> LV95. Rotation = Kompassrichtung der Modell-Oberkante."""
    def __init__(self, c, rot, scale):
        self.c, self.m = c, scale / 1000
        self.cos, self.sin = math.cos(math.radians(rot)), math.sin(math.radians(rot))

    def world(self, u, v):
        return (self.c[0] + self.m * (u * self.cos + v * self.sin),
                self.c[1] + self.m * (-u * self.sin + v * self.cos))

    def model(self, e, n):
        x, y = (e - self.c[0]) / self.m, (n - self.c[1]) / self.m
        return x * self.cos - y * self.sin, x * self.sin + y * self.cos


def place_name(c):
    """Ortschaft am Mittelpunkt, sonst gekürzte LV95-Koordinaten."""
    e, n = c
    try:
        r = requests.get("https://api3.geo.admin.ch/rest/services/api/MapServer/identify", timeout=30, params={
            "geometry": f"{e},{n}", "geometryType": "esriGeometryPoint", "sr": 2056,
            "layers": "all:ch.swisstopo-vd.ortschaftenverzeichnis_plz", "tolerance": 0,
            "returnGeometry": "false", "mapExtent": f"{e-100},{n-100},{e+100},{n+100}",
            "imageDisplay": "100,100,96"})
        r.raise_for_status()
        hit = r.json()["results"][0]
        return (hit.get("attributes") or hit["properties"])["langtext"]
    except (requests.RequestException, KeyError, IndexError, ValueError):
        return f"{e / 1000:.0f}-{n / 1000:.0f}"


def slug(text):
    text = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"}))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "relief"


def to_body(verts, faces):
    """Ecken und Dreiecke direkt übernehmen; doppelte Ecken suchen wäre sehr langsam."""
    import manifold3d as mf
    body = mf.Manifold(mf.Mesh(vert_properties=verts.astype(np.float32), tri_verts=faces.astype(np.uint32)))
    if body.is_empty():
        sys.exit(f"Körper ist nicht wasserdicht: {body.status()}")
    return body


def to_mesh(body, tolerance=0):
    """(Ecken, Dreiecke) eines Körpers, auf Wunsch mit vereinfachtem Netz."""
    if tolerance > 0:
        body = body.simplify(tolerance)
    mesh = body.to_mesh()
    return np.asarray(mesh.vert_properties)[:, :3].astype(float), np.asarray(mesh.tri_verts)


def lettering(text, size, max_w, max_h):
    """Text als 2D-Fläche, um den Nullpunkt zentriert und auf max_w x max_h begrenzt."""
    import manifold3d as mf
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    path = TextPath((0, 0), text, size=size, prop=FontProperties(family="DejaVu Sans", weight="bold"),
                    usetex=False)
    rings = [ring for ring in path.to_polygons() if len(ring) > 3]
    if not rings:
        return None
    cs = mf.CrossSection()
    for ring in rings:                          # gerade/ungerade: Löcher in o, e, a usw.
        x, y = ring[:, 0], ring[:, 1]
        if np.dot(x, np.roll(y, -1)) < np.dot(y, np.roll(x, -1)):
            ring = ring[::-1]                   # manifold erwartet Gegenuhrzeigersinn
        part = mf.CrossSection([ring])
        cs = (cs - part) + (part - cs)
    x0, y0, x1, y1 = cs.bounds()
    k = min(1, max_w / (x1 - x0), max_h / (y1 - y0))
    if size * k < 3.5:
        print(f"Warnung: '{text}' wird sehr klein und ist vielleicht nicht lesbar.")
    return cs.translate((-(x0 + x1) / 2, -(y0 + y1) / 2)).scale((k, k))


def engrave(body, width, depth_y, front, bottom, base, front_at, number):
    """Gravur: Unterseite (gespiegelt) und optional Vorderseite. front_at = x der Modellmitte."""
    deep = 0.6
    lines = [t for t in (bottom, "© swisstopo" + number) if t]
    for k, text in enumerate(lines):
        cs = lettering(text, 7, min(width * 0.9, width - 14), 8)
        if cs:
            y = depth_y / 2 + (len(lines) - 1) * 5 - k * 10
            cs = cs.mirror((1, 0)).translate((width / 2, y))
            body -= cs.extrude(deep + 0.1).translate((0, 0, -0.1))
    if front:
        cs = lettering(*front)
        if cs:
            cut = cs.extrude(deep + 0.1).rotate((90, 0, 0))
            body -= cut.translate((front_at, deep, base / 2))
    return body


def cut_planes(height, tiles, max_z, mode, min_part):
    """Gemeinsame Schnitthöhen für alle Kacheln. tiles = [(tiefster, höchster Punkt), ...]."""
    tall = [(lo, hi) for lo, hi in tiles if hi > max_z]
    if not tall:
        return [], mode
    n = math.ceil(height / max_z)
    first = max(height - (n - 1) * max_z, min_part)
    low = [first + k * max_z for k in range(n - 1)]
    if mode == "auto":                  # Rechteck: Schnitt unter dem Gelände aller Schnittkacheln
        mode = "low" if n == 2 and low[0] <= min(lo for lo, _ in tall) else "mid"
    if mode == "low":
        return low, mode
    if mode == "mid":
        return [height * k / n for k in range(1, n)], mode
    high = [k * max_z for k in range(1, n)]
    above = min(hi for _, hi in tall if hi > high[-1])      # keine Krümel als Oberteil
    high[-1] = max(min(high[-1], above - min_part), height - (n - 1) * max_z)
    return high, mode


PIN_R, PIN_TIP, PIN_H = 3.0, 2.0, 4.0          # angedruckter Kegelstumpf
DOWEL_D, DOWEL_DEPTH = 1.75, 5.0               # Dübel aus 1,75-mm-Filament
KEY_WIDE, KEY_TIP, KEY_LEN = 16.0, 10.0, 4.0   # Ausricht-Nasen im Sockel


def spread(points, count, min_dist, taken):
    """Bis zu count möglichst weit auseinanderliegende Punkte mit Mindestabstand."""
    chosen = []
    while len(chosen) < count:
        others = chosen + taken
        if others:
            dist = np.min([np.linalg.norm(points - o, axis=1) for o in others], axis=0)
        else:
            dist = points.sum(axis=1) - points.sum(axis=1).min() + min_dist
        k = int(np.argmax(dist))
        if dist[k] < min_dist:
            break
        chosen.append(points[k])
    return chosen


def joint_positions(body, z, kind, clearance):
    """(x, y, Art) pro Verbinder. Jedes lose Teilstück bekommt höchstens vier;
    passt kein Zapfen, wird auf einen Dübel ausgewichen."""
    import manifold3d as mf
    options = {"pins": (PIN_R + clearance, PIN_H + 0.5), "dowels": (DOWEL_D / 2 + clearance, DOWEL_DEPTH)}
    kinds = ["pins", "dowels"] if kind == "pins" else ["dowels"]
    found, taken, bare = [], [], 0
    for piece in body.slice(z + 0.01).decompose():
        area = piece.area()
        count = 1 if area < 400 else 2 if area < 2500 else 4
        for option in kinds:
            radius, depth = options[option]
            safe = (body.slice(z + depth + 1.5) ^ piece).offset(-(radius + 1.5), mf.JoinType.Round)
            # flächenlose Splitter aus dem Versatz verwerfen, sonst landen Verbinder daneben
            solid_parts = [part for part in safe.decompose() if part.area() > 0.5]
            if not solid_parts:
                continue
            points = np.vstack([ring for part in solid_parts for ring in part.to_polygons()])
            chosen = spread(points, count, 4 * radius + 4, taken)
            if chosen:
                taken += chosen
                found += [(q[0], q[1], option) for q in chosen]
                break
        else:
            bare += 1
    if bare:
        print(f"Hinweis: Schnitt bei {z:.0f} mm: {bare} kleine(s) Teilstück(e) ohne Verbinder.")
    return found


def joints(body, cuts, kind, clearance):
    """Pro Schnitt: Zapfen für unten, Löcher unten, Aussparungen oben, belegte Stellen."""
    import manifold3d as mf
    result = []
    for z in cuts:
        add, low, up, used = [], [], [], []
        spots = joint_positions(body, z, kind, clearance) if kind != "none" else []
        for x, y, option in spots:
            if option == "dowels":
                r = DOWEL_D / 2 + clearance
                hole = mf.Manifold.cylinder(2 * DOWEL_DEPTH + 1, r, r, 24)
                hole = hole.translate((x, y, z - DOWEL_DEPTH - 0.5))
                low.append(hole)
                up.append(hole)
            else:
                r = PIN_R + clearance
                pin = mf.Manifold.cylinder(PIN_H + 0.1, PIN_R, PIN_TIP, 32)
                add.append(pin.translate((x, y, z - 0.1)))
                socket = mf.Manifold.cylinder(PIN_H + 0.6, r, PIN_TIP + clearance, 32)
                up.append(socket.translate((x, y, z - 0.1)))
            used.append((x, y, r))
        result.append((add, low, up, used))
    return result


def label_underside(part, z, text, used):
    """Jedes lose Stück unten beschriften, neben den Verbindern und gespiegelt."""
    import manifold3d as mf
    free = part.slice(z + 2)
    for x, y, r in used:
        free -= mf.CrossSection.circle(r + 1, 24).translate((x, y))
    skipped = 0
    for island in part.slice(z + 0.01).decompose():
        area = (free ^ island).offset(-1, mf.JoinType.Round)
        if area.is_empty():
            skipped += 1
            continue
        x0, y0, x1, y1 = area.bounds()
        middle = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
        grid = [np.array([x, y]) for x in np.linspace(x0, x1, 15) for y in np.linspace(y0, y1, 15)]
        grid.sort(key=lambda q: np.linalg.norm(q - middle))
        for size, angle in ((6, 0), (6, 90), (4.5, 0), (4.5, 90), (3.5, 0), (3.5, 90)):
            cs = lettering(text, size, 80, size)
            cs = cs.mirror((1, 0)).rotate(angle)
            bx0, by0, bx1, by1 = cs.bounds()
            box = mf.CrossSection.square((bx1 - bx0, by1 - by0), True)
            spot = next((q for q in grid if (box.translate(tuple(q)) - area).area() < 1e-3), None)
            if spot is not None:
                part -= cs.translate(tuple(spot)).extrude(0.7).translate((0, 0, z - 0.1))
                break
        else:
            skipped += 1
    if skipped:
        print(f"Hinweis: '{text}': {skipped} Stück(e) zu klein für die Beschriftung.")
    return part


def xy_keys(body, width, depth, base, clearance, left, right, front, back):
    """Trapez-Nasen rechts/hinten, Vertiefungen links/vorne; nur an Innenkanten."""
    import manifold3d as mf
    height = max(base - 1.0, 1.5)

    def key(grow):
        shape = mf.CrossSection([[(-0.1, -KEY_WIDE / 2), (KEY_LEN, -KEY_TIP / 2),
                                  (KEY_LEN, KEY_TIP / 2), (-0.1, KEY_WIDE / 2)]])
        return shape.offset(grow, mf.JoinType.Miter) if grow else shape

    def spots(length):
        return [length / 4, 3 * length / 4] if length >= 80 else [length / 2]

    for y in spots(depth):
        if right:
            body += key(0).extrude(height).translate((width, y, 0))
        if left:
            body -= key(clearance).extrude(height + 0.4).translate((0, y, -0.1))
    for x in spots(width):
        if back:
            body += key(0).rotate(90).extrude(height).translate((x, depth, 0))
        if front:
            body -= key(clearance).rotate(90).extrude(height + 0.4).translate((x, 0, -0.1))
    return body


def z_slices(body, cuts, connectors, tag, tolerance=0):
    """Körper an den Schnitthöhen teilen, Verbinder anbringen, jeden Teil auf z = 0 setzen."""
    if not cuts:
        yield to_mesh(body, tolerance)
        return
    edges = [0, *cuts, math.inf]
    for k, (z0, z1) in enumerate(zip(edges, edges[1:])):
        part = body.trim_by_plane((0, 0, 1), z0)
        if z1 < math.inf:
            part = part.trim_by_plane((0, 0, -1), -z1)
        if part.is_empty():
            yield None
            continue
        if k > 0:                              # Unterseite: Löcher zum Teil darunter
            for hole in connectors[k - 1][2]:
                part -= hole
            part = label_underside(part, z0, f"{tag}z{k + 1}", connectors[k - 1][3])
        if k < len(cuts):                      # Oberseite: Löcher oder Zapfen
            add, low = connectors[k][:2]
            for hole in low:
                part -= hole
            for pin in add:
                part += pin
        yield to_mesh(part.translate((0, 0, -z0)), tolerance)


def stac_assets(collection, bbox, cache):
    """Wie stac_query, eine Woche lang zwischengespeichert."""
    key = hashlib.md5(f"{collection} {[round(float(v)) for v in bbox]}".encode()).hexdigest()[:12]
    path = cache / f"stac_{collection}_{key}.json"
    if path.exists() and time.time() - path.stat().st_mtime < 7 * 86400:
        return json.loads(path.read_text())
    assets = list(stac_query(collection, bbox))
    path.write_text(json.dumps(assets))
    return assets


def stac_query(collection, bbox):
    w, s = TO_WGS.transform(bbox[0], bbox[1])
    e, n = TO_WGS.transform(bbox[2], bbox[3])
    url, params = STAC.format(collection), {"bbox": f"{w},{s},{e},{n}", "limit": 100}
    while url:
        r = requests.get(url, params=params, timeout=60)
        r.raise_for_status()
        data = r.json()
        for item in data["features"]:
            for name, asset in item["assets"].items():
                yield name, asset["href"]
        url = next((link["href"] for link in data.get("links", []) if link["rel"] == "next"), None)
        params = None


def newest(assets, pattern):
    """Pro Kachel nur den neuesten Jahrgang behalten. Gruppen: (Jahr, Kachel)."""
    best = {}
    for name, href in assets:
        m = re.search(pattern, name)
        if m and m[1] >= best.get(m[2], ("",))[0]:
            best[m[2]] = (m[1], href)
    return [href for _, href in best.values()]


def download(url, cache, quiet=False):
    path = cache / url.rsplit("/", 1)[1]
    if not path.exists():
        if not quiet:
            print("Lade", path.name)
        tmp = path.with_suffix(path.suffix + ".part")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            total, got = int(r.headers.get("content-length", 0)), 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    got += len(chunk)
                    if not quiet:
                        counter(f"{got * 100 // total} %" if total else f"{got >> 20} MB")
            if not quiet:
                counter("Download fertig", True)
        tmp.rename(path)
    return path


def unzip(path):
    out = path.with_suffix("")
    if not out.exists():
        with zipfile.ZipFile(path) as z:
            tmp = out.with_name(out.name + ".part")
            z.extractall(tmp)
        tmp.rename(out)
    return out


def sample(path, e, n, spacing):
    """Höhen an den Punkten (e, n) aus einer Kachel, bilinear."""
    import rasterio
    from affine import Affine
    with rasterio.open(path) as src:
        h, w = src.height, src.width
        if spacing > 8:                     # grobes Raster: verkleinert lesen reicht
            factor = src.res[0] / (spacing / 2)
            h, w = max(int(h * factor), 1), max(int(w * factor), 1)
        a = src.read(1, out_shape=(h, w)).astype(float)
        a[a == src.nodata] = np.nan
        transform = src.transform * Affine.scale(src.width / w, src.height / h)
    col, row = ~transform * (e, n)
    col, row = np.clip(col - 0.5, 0, w - 1), np.clip(row - 0.5, 0, h - 1)
    c0, r0 = col.astype(int), row.astype(int)
    c1, r1 = np.minimum(c0 + 1, w - 1), np.minimum(r0 + 1, h - 1)
    fc, fr = col - c0, row - r0
    return ((a[r0, c0] * (1 - fc) + a[r0, c1] * fc) * (1 - fr)
            + (a[r1, c0] * (1 - fc) + a[r1, c1] * fc) * fr)


def terrain(e, n, spacing, cache):
    res = "0.5" if spacing < 2 else "2"
    bbox = (e.min(), n.min(), e.max(), n.max())
    urls = newest(stac_assets("swissalti3d", bbox, cache),
                  rf"_(\d{{4}})_(\d{{4}}-\d{{4}})_{re.escape(res)}_2056_\d+\.tif$")
    # Punkte einmal nach Kilometerkachel sortieren, statt je Kachel alle zu prüfen
    ee, nn = e.ravel(), n.ravel()
    key = (ee // 1000).astype(np.int64) * 10000 + (nn // 1000).astype(np.int64)
    order = np.argsort(key, kind="stable")
    ordered = key[order]
    jobs = []
    for url in urls:
        m = re.search(r"_(\d{4})-(\d{4})_", url.rsplit("/", 1)[1])
        k = int(m[1]) * 10000 + int(m[2])
        lo, hi = np.searchsorted(ordered, [k, k + 1])
        if hi > lo:                         # Kacheln ohne Messpunkt gar nicht laden
            jobs.append((url, order[lo:hi]))
    z = np.full(ee.shape, np.nan)

    def work(url, idx):
        z[idx] = sample(download(url, cache, quiet=True), ee[idx], nn[idx], spacing)

    with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
        running = [pool.submit(work, *job) for job in jobs]
        for done, future in enumerate(as_completed(running), 1):
            future.result()
            counter(f"{done}/{len(jobs)} Geländekacheln", done == len(jobs))
    if np.isnan(z).all():
        sys.exit("Keine Geländedaten gefunden. Liegt der Ausschnitt in der Schweiz?")
    z[np.isnan(z)] = np.nanmin(z)
    return z.reshape(e.shape)


def citygml_polygons(stream):
    """Liefert pro Gebäude eine Liste von Ringen (N x 3, LV95)."""
    for _, el in ET.iterparse(stream):
        if el.tag.endswith("}Building"):
            rings = []
            for poly in el.iter():
                if not poly.tag.endswith("}Polygon"):
                    continue
                ext = next((c for c in poly if c.tag.endswith("}exterior")), None)
                if ext is None:
                    continue
                nums = []
                for p in ext.iter():
                    if p.tag.endswith(("}posList", "}pos")):
                        nums += p.text.split()
                if len(nums) >= 9:
                    rings.append(np.array(nums, float).reshape(-1, 3))
            if rings:
                yield rings
            el.clear()


def buildings(bbox, cache):
    urls = newest(stac_assets("swissbuildings3d_3_0", bbox, cache),
                  r"_(\d{4})_(\d{4}-\d{2})_.*citygml\.zip$")
    if not urls:
        print("Warnung: keine CityGML-Gebäude für diesen Ausschnitt gefunden.")
    for url in urls:
        with zipfile.ZipFile(download(url, cache)) as z:
            for name in z.namelist():
                if name.lower().endswith((".gml", ".xml")):
                    with z.open(name) as f:
                        yield from citygml_polygons(f)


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
            counter(f"{count} Gebäude")
        zg = ground[j, i].min()                 # Geländepunkt unter dem Gebäude
        foot = base + (zg - zmin) * s * zf      # nur das Gelände wird überhöht
        for ring in rings:
            ru, rv = frame.model(ring[:, 0], ring[:, 1])
            xy = np.column_stack([ru, rv])
            tris = earcut.triangulate_float64(xy, np.array([len(xy)], np.uint32))
            p = np.column_stack([xy, foot + (ring[:, 2] - zg) * s])
            for t in tris.reshape(-1, 3):
                burn(height, xs, ys, p[t])
    counter(f"{count} Gebäude", True)


def tlm_gpkg(bbox, cache):
    """Pfad zum landesweiten swissTLM3D-GeoPackage, bei Bedarf herunterladen."""
    urls = newest(stac_assets("swisstlm3d", bbox, cache), r"_(\d{4}-\d{2})(.*)\.gpkg\.zip$")
    if not urls:
        sys.exit("swissTLM3D-GeoPackage nicht gefunden.")
    url = sorted(urls)[-1]
    folder = cache / url.rsplit("/", 1)[1].removesuffix(".zip")
    if not folder.exists():                 # entpackt vorhanden: nicht neu laden
        archive = download(url, cache)
        unzip(archive)
        archive.unlink()                    # spart mehrere GB
    return next(folder.rglob("*.gpkg"))


def tlm_features(bbox, cache, layer_part):
    """(Geometrie, Attribute) aller Objekte einer Ebene im Ausschnitt."""
    import pyogrio
    gpkg = tlm_gpkg(bbox, cache)
    layers = [n for n, _ in pyogrio.list_layers(gpkg) if layer_part in n.lower()]
    if not layers:
        sys.exit(f"Ebene '{layer_part}' fehlt im swissTLM3D.")
    meta, _, geoms, data = pyogrio.raw.read(gpkg, layer=layers[0], bbox=bbox)
    names = [name.lower() for name in meta["fields"]]
    for k, geom in enumerate(shapely.from_wkb(geoms)):
        yield geom, {name: str(col[k]).lower() for name, col in zip(names, data)}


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
    for geom, f in tlm_features(bbox, cache, "bodenbedeckung"):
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
    for geom, f in tlm_features(bbox, cache, "fliessgewaesser"):
        if any("unterirdisch" in value for value in f.values()):
            continue
        streams.append(to_model(geom, frame).buffer(0.4))
    stream_cells = cells(streams, xs, ys) & ~lake_cells
    height[stream_cells] -= depth
    return lake_cells | stream_cells


def forest_cells(xs, ys, frame, bbox, cache):
    shapes = [to_model(geom, frame) for geom, f in tlm_features(bbox, cache, "bodenbedeckung")
              if "wald" in f.get("objektart", "")]
    return cells(shapes, xs, ys)


GAUGES = {"normalspur": 1.435, "0": 1.435, "4": 1.435, "kleinbahn": 0.6, "5": 0.6}   # sonst Meterspur


def rail_shapes(frame, bbox, cache):
    """Zwei Schienen, wenn die Spur breit genug zum Drucken ist, sonst ein Band."""
    shapes = []
    for geom, f in tlm_features(bbox, cache, "eisenbahn"):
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
    for geom, f in tlm_features(bbox, cache, "strassen_strasse"):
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


def drape(body, xs, ys, surface, shape, raise_mm):
    """Flächen mit glatten Kanten dem Gelände folgend um raise_mm aufsetzen."""
    import manifold3d as mf
    from shapely.geometry.polygon import orient
    area = shapely.intersection(shape, shapely.box(xs[0], ys[0], xs[-1], ys[-1]))
    area = shapely.simplify(area, 0.02)
    rings = []
    for part in shapely.get_parts(area):
        if part.geom_type == "Polygon" and part.area > 0.01:
            part = orient(part, 1.0)
            for ring in [part.exterior, *part.interiors]:
                rings.append(np.asarray(ring.coords)[:-1] - (xs[0], ys[0]))
    if not rings:
        return body
    low = max(surface.min() - 0.5, 0.5)
    prism = mf.CrossSection(rings).extrude(surface.max() + raise_mm + 1 - low).translate((0, 0, low))
    return body + (to_body(*solid_mesh(xs, ys, surface + raise_mm)) ^ prism)


def solid_mesh(xs, ys, h):
    """Wasserdichter Körper aus Höhenkarte h[j, i] als (Ecken, Dreiecke); Boden bei z = 0."""
    gx, gy = np.meshgrid(xs - xs[0], ys - ys[0])
    top = np.stack([gx, gy, h], axis=-1).reshape(-1, 3)
    ids = np.arange(h.size).reshape(h.shape)
    a, b = ids[:-1, :-1].ravel(), ids[:-1, 1:].ravel()
    c, d = ids[1:, 1:].ravel(), ids[1:, :-1].ravel()
    rim = np.concatenate([ids[0, :-1], ids[:-1, -1], ids[-1, :0:-1], ids[:0:-1, 0]])
    nxt = np.roll(rim, -1)
    low = h.size + np.arange(len(rim))          # Randecken auf dem Boden
    low_nxt = np.roll(low, -1)
    mid = np.full(len(rim), h.size + len(rim))  # Mitte des Bodens
    verts = np.vstack([top, top[rim] * [1, 1, 0], [gx[0, -1] / 2, gy[-1, 0] / 2, 0]])
    faces = [(a, b, c), (a, c, d), (low, low_nxt, nxt), (low, nxt, rim), (mid, low_nxt, low)]
    return verts, np.concatenate([np.stack(f, axis=1) for f in faces])


PAINT = {2: "8", 3: "0C", 4: "1C"}      # Filament -> Code der Slicer; 1 bleibt unbemalt


def surface_floor(surface):
    """Tiefster Wert der 3x3-Nachbarschaft: ab hier zählt ein Dreieck zur Oberfläche."""
    pad = np.pad(surface, 1, mode="edge")
    return np.min([pad[j:j + surface.shape[0], i:i + surface.shape[1]]
                   for j in range(3) for i in range(3)], axis=0)


def classify(verts, faces, offset, pl, colors):
    """Filament je Dreieck: 1 Gelände, 2 Wasser, 3 Gebäude und Verkehrswege, 4 Wald.
    Wände, Schnittflächen und Unterseite unter der Oberfläche bleiben bei 1."""
    p = verts[faces] + offset
    c = p.mean(axis=1)
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    up = n[:, 2] > 0.02 * np.linalg.norm(n, axis=1)
    i = np.clip(np.rint((c[:, 0] - pl.xs[0]) / (pl.xs[1] - pl.xs[0])).astype(int), 0, len(pl.xs) - 1)
    j = np.clip(np.rint((c[:, 1] - pl.ys[0]) / (pl.ys[1] - pl.ys[0])).astype(int), 0, len(pl.ys) - 1)
    near = c[:, 2] >= pl.floor[j, i] - 0.05
    slot = np.ones(len(faces), np.uint8)
    if colors >= 4:
        slot[up & near & pl.forest[j, i]] = 4
    slot[up & near & pl.water[j, i]] = 2
    if colors >= 3:
        for shape, _ in pl.overlays:
            area = shape.buffer(0.03)
            shapely.prepare(area)
            pick = np.flatnonzero(near)
            slot[pick[shapely.contains_xy(area, c[pick, 0], c[pick, 1])]] = 3
        slot[pl.houses[j, i] & (c[:, 2] > pl.surface[j, i] + 0.05)] = 3
    return slot


def write_3mf(path, verts, faces, slot):
    """3MF mit Farbzuordnung je Dreieck für OrcaSlicer und PrusaSlicer."""
    types = ('<?xml version="1.0" encoding="UTF-8"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rel0" Target="/3D/3dmodel.model" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    attr = {k: f' paint_color="{v}" slic3rpe:mmu_segmentation="{v}"' for k, v in PAINT.items()} | {1: ""}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        with z.open("3D/3dmodel.model", "w", force_zip64=True) as f:
            f.write(b'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" '
                    b'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
                    b'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06">'
                    b'<metadata name="slic3rpe:MmPaintingVersion">1</metadata>'
                    b'<resources><object id="1" type="model"><mesh><vertices>')
            for k in range(0, len(verts), 100_000):
                f.write("".join('<vertex x="%.4f" y="%.4f" z="%.4f"/>' % tuple(v)
                                for v in verts[k:k + 100_000].tolist()).encode())
            f.write(b"</vertices><triangles>")
            for k in range(0, len(faces), 100_000):
                f.write("".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{attr[s]}/>' for (a, b, c), s in
                                zip(faces[k:k + 100_000].tolist(), slot[k:k + 100_000].tolist())).encode())
            f.write(b'</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')


def write_stl(path, tris):
    rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    rec["n"] = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec["v"] = tris
    with open(path, "wb") as f:
        f.write(bytes(80) + np.uint32(len(tris)).tobytes() + rec.tobytes())


def build_parser():
    """Alle Parameter samt Standardwerten; auch für Assistenten und Oberflächen."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=f"SwissRelief3D {__version__}")
    p.add_argument("--center", required=True, nargs="+", help="'47.386,9.279' oder '2738000,1250000'")
    p.add_argument("--rotation", type=float, default=0, help="Grad, Richtung der Oberkante")
    p.add_argument("--scale", type=float, help="Massstabszahl, z. B. 2000")
    p.add_argument("--real", type=pair, help="Ausschnitt in Metern, BxH oder eine Zahl (Quadrat)")
    p.add_argument("--print", "--max-print", dest="prnt", type=pair,
                   help="maximale Druckgrösse in mm, BxH oder eine Zahl (Quadrat)")
    p.add_argument("--bed", type=pair, default=(220, 220), help="Druckbett in mm, BxH oder eine Zahl (Quadrat)")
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
    scale, (w, h) = dimensions(a.scale, a.real, a.prnt)
    nx, ny = math.ceil(w / a.bed[0] - 1e-9), math.ceil(h / a.bed[1] - 1e-9)
    if a.xy_key != "none":                  # Nasen brauchen Platz auf dem Druckbett
        if nx > 1:
            nx = math.ceil(w / (a.bed[0] - KEY_LEN) - 1e-9)
        if ny > 1:
            ny = math.ceil(h / (a.bed[1] - KEY_LEN) - 1e-9)
    step_x, step_y = math.ceil(w / nx / a.res), math.ceil(h / ny / a.res)
    return SimpleNamespace(
        format=a.format or ("3mf" if a.colors else "stl"), colors=a.colors or 4,
        scale=scale, w=w, h=h, nx=nx, ny=ny, step_x=step_x, step_y=step_y,
        xs=np.linspace(-w / 2, w / 2, nx * step_x + 1),
        ys=np.linspace(-h / 2, h / 2, ny * step_y + 1),
        base=max(a.base, 8) if a.text_front else a.base,
        frame=Frame(center(" ".join(a.center)), a.rotation, scale))


def load(a, pl):
    """Geodaten laden und die Höhenkarte aufbauen."""
    restart_clock()                        # Wartezeit im Assistenten nicht mitzählen
    a.cache.mkdir(parents=True, exist_ok=True)
    e, n = pl.frame.world(*np.meshgrid(pl.xs, pl.ys))
    bbox = (e.min(), n.min(), e.max(), n.max())
    step("Gelände laden")
    ground = terrain(e, n, a.res * pl.scale / 1000, a.cache)
    zmin = ground.min()
    height = pl.base + (ground - zmin) * 1000 / pl.scale * a.zfactor
    pl.water = np.zeros(height.shape, bool)
    if a.water:
        step("Gewässer")
        pl.water = add_water(height, ground, pl.xs, pl.ys, pl.frame, bbox, a.cache, a.water_depth,
                  zmin, pl.base, a.zfactor, pl.scale)
    # Bahn und Strassen bleiben Vektoren und werden erst beim Export aufgesetzt
    pl.surface, pl.overlays = height.copy(), []
    if pl.format == "3mf":
        pl.floor = surface_floor(pl.surface)
        pl.forest = np.zeros(height.shape, bool)
        if pl.colors >= 4:
            step("Wald")
            pl.forest = forest_cells(pl.xs, pl.ys, pl.frame, bbox, a.cache)
    if a.rails:
        step("Bahnlinien lesen")
        pl.overlays.append((rail_shapes(pl.frame, bbox, a.cache), a.rail_height))
    if a.roads:
        step("Strassen lesen")
        pl.overlays.append((road_shapes(pl.frame, bbox, a.cache), a.road_height))
    if a.buildings:
        step("Gebäude einbauen")
        add_buildings(height, ground, pl.xs, pl.ys, pl.frame, buildings(bbox, a.cache),
                      zmin, pl.base, a.zfactor, pl.scale)
    pl.houses = height > pl.surface + 1e-6
    return height


def plan_cuts(a, pl, height):
    """Z-Schnitt bestimmen. Schnell genug, um verschiedene Einstellungen auszuprobieren."""
    limit = a.max_z - (PIN_H if a.z_joint == "pins" else 0)
    tiles = []
    for ty in range(pl.ny):
        for tx in range(pl.nx):
            part = height[ty * pl.step_y:(ty + 1) * pl.step_y + 1,
                          tx * pl.step_x:(tx + 1) * pl.step_x + 1]
            tiles.append((part.min(), part.max()))
    cuts, mode = cut_planes(height.max(), tiles, limit, a.z_mode, max(20, pl.base + 2))
    tall = [bool(cuts) and hi > limit for _, hi in tiles]
    return SimpleNamespace(cuts=cuts, mode=mode, tall=tall)


def export(a, pl, height, zc):
    """Körper bauen und als STL schreiben. Gibt die Dateipfade zurück."""
    restart_clock()                        # Wartezeit im Assistenten nicht mitzählen
    a.out.mkdir(parents=True, exist_ok=True)
    name = slug(a.name or place_name(pl.frame.c)) + f"_1-{pl.scale:.0f}"
    if a.rotation % 360:
        name += f"_r{a.rotation % 360:.0f}"
    xs, ys, nx, ny = pl.xs, pl.ys, pl.nx, pl.ny
    written = []
    for ty in range(ny):
        for tx in range(nx):
            i, j = tx * pl.step_x, ty * pl.step_y
            width, depth = xs[i + pl.step_x] - xs[i], ys[j + pl.step_y] - ys[j]
            tile = solid_mesh(xs[i:i + pl.step_x + 1], ys[j:j + pl.step_y + 1],
                         height[j:j + pl.step_y + 1, i:i + pl.step_x + 1])
            front = None
            if a.text_front and ty == 0:       # Text läuft über die ganze Modellbreite
                front = (a.text_front, 7, pl.w * 0.9, pl.base - 2)
            tile_cuts = zc.cuts if zc.tall[ty * nx + tx] else []
            suffix = f"_x{tx + 1}_y{ty + 1}" if nx * ny > 1 else ""
            tag = suffix[1:] + "_" if suffix else ""
            number = f"  {tag}z1" if tile_cuts else f"  {suffix[1:]}" if suffix else ""
            label = f"Kachel {ty * nx + tx + 1}/{nx * ny}: "
            step(label + "Körper bauen")
            body = to_body(*tile)
            if pl.overlays:
                step(label + "Bahn/Strassen aufsetzen")
            layers = {}                        # gleiche Höhe: nur einmal aufsetzen
            for shape, raise_mm in pl.overlays:
                layers.setdefault(raise_mm, []).append(shape)
            for raise_mm, shapes in layers.items():
                body = drape(body, xs[i:i + pl.step_x + 1], ys[j:j + pl.step_y + 1],
                             pl.surface[j:j + pl.step_y + 1, i:i + pl.step_x + 1],
                             shapely.union_all(shapes), raise_mm)
                body.num_tri()      # manifold rechnet sonst erst später; so stimmt die Zeitangabe
            step(label + "Gravur und Verbinder")
            body = engrave(body, width, depth, front, a.text_bottom, pl.base,
                           pl.w / 2 - (xs[i] - xs[0]), number)
            connectors = joints(body, tile_cuts, a.z_joint, a.clearance)
            if a.xy_key != "none":
                body = xy_keys(body, width, depth, pl.base, a.clearance,
                               tx > 0, tx < nx - 1, ty > 0, ty < ny - 1)
            step(label + pl.format.upper() + " schreiben")
            for k, part in enumerate(z_slices(body, tile_cuts, connectors, tag, a.simplify)):
                if part is None:
                    continue
                layer = f"_z{k + 1}" if tile_cuts else ""
                path = a.out / f"{name}{suffix}{layer}.{pl.format}"
                verts, faces = part
                if pl.format == "3mf":
                    offset = (xs[i], ys[j], [0, *tile_cuts][k])
                    write_3mf(path, verts, faces, classify(verts, faces, offset, pl, pl.colors))
                else:
                    write_stl(path, verts[faces])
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
    summary()
    print("Datenquelle: Bundesamt für Landestopografie swisstopo")


if __name__ == "__main__":
    main()
