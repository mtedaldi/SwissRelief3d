#!/usr/bin/env python3
"""SwissRelief3D: druckbare STL-Reliefs aus swisstopo-Daten."""
import argparse, math, re, sys, unicodedata, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
import requests
import shapely
from pyproj import Transformer

STAC = "https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.{}/items"
TO_WGS = Transformer.from_crs(2056, 4326, always_xy=True)
TO_LV95 = Transformer.from_crs(4326, 2056, always_xy=True)


def pair(text):
    a, b = text.lower().split("x")
    return float(a), float(b)


def center(text):
    parts = re.split(r"[,;\s]+", re.sub(r"['’]", "", text).strip(" ()"))
    if len(parts) != 2:
        sys.exit("--center erwartet zwei Zahlen, z. B. 47.386, 9.279")
    a, b = map(float, parts)
    if a > 1_000_000:                     # LV95: E,N
        return a, b
    return TO_LV95.transform(b, a)        # WGS84: lat,lon


def dimensions(scale, real, prnt):
    """Aus zwei von drei Angaben: Massstabszahl und Druckgrösse in mm."""
    if sum(v is not None for v in (scale, real, prnt)) != 2:
        sys.exit("Genau zwei von --scale, --real, --print angeben.")
    if scale is None:
        scale = real[0] * 1000 / prnt[0]
        if abs(real[1] * 1000 / prnt[1] - scale) > 0.01 * scale:
            sys.exit("--real und --print haben verschiedene Seitenverhältnisse.")
    if prnt is None:
        prnt = (real[0] * 1000 / scale, real[1] * 1000 / scale)
    return scale, prnt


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


def to_body(tris):
    import manifold3d as mf
    verts, idx = np.unique(tris.reshape(-1, 3).astype(np.float32), axis=0, return_inverse=True)
    body = mf.Manifold(mf.Mesh(vert_properties=verts, tri_verts=idx.reshape(-1, 3).astype(np.uint32)))
    if body.is_empty():
        sys.exit(f"Körper ist nicht wasserdicht: {body.status()}")
    return body


def to_tris(body):
    mesh = body.to_mesh()
    return np.asarray(mesh.vert_properties)[:, :3][np.asarray(mesh.tri_verts)].astype(float)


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


def joint_positions(body, z, radius, depth):
    """Bis zu vier weit auseinanderliegende Punkte pro Schnittfläche, mit genug Material rundum."""
    import manifold3d as mf
    safe = body.slice(z + depth + 1.5).offset(-(radius + 1.5), mf.JoinType.Round)
    found = []
    for island in safe.decompose():
        pts = np.vstack(island.to_polygons())
        chosen = []
        for direction in ((1, 1), (-1, -1), (1, -1), (-1, 1)):
            q = pts[np.argmax(pts @ direction)]
            if all(np.linalg.norm(q - o) > 4 * radius + 2 for o in chosen):
                chosen.append(q)
        found += chosen
    missing = len(body.slice(z + 0.01).decompose()) - len(safe.decompose())
    if missing > 0 or len(found) < 2:
        print(f"Hinweis: Schnitt bei {z:.0f} mm: nur {len(found)} Verbinder, "
              "kleine Stücke von Hand ausrichten.")
    return found


def joints(body, cuts, kind, clearance):
    """Pro Schnitt: (Zapfen für unten, Aussparung unten, Aussparung oben)."""
    import manifold3d as mf
    result = []
    for z in cuts:
        add, low, up = [], [], []
        if kind == "dowels":
            r = DOWEL_D / 2 + clearance
            for x, y in joint_positions(body, z, r, DOWEL_DEPTH):
                hole = mf.Manifold.cylinder(2 * DOWEL_DEPTH + 1, r, r, 24)
                hole = hole.translate((x, y, z - DOWEL_DEPTH - 0.5))
                low.append(hole)
                up.append(hole)
        elif kind == "pins":
            for x, y in joint_positions(body, z, PIN_R + clearance, PIN_H + 0.5):
                pin = mf.Manifold.cylinder(PIN_H + 0.1, PIN_R, PIN_TIP, 32)
                add.append(pin.translate((x, y, z - 0.1)))
                socket = mf.Manifold.cylinder(PIN_H + 0.6, PIN_R + clearance, PIN_TIP + clearance, 32)
                up.append(socket.translate((x, y, z - 0.1)))
        result.append((add, low, up))
    return result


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


def z_slices(body, cuts, connectors):
    """Körper an den Schnitthöhen teilen, Verbinder anbringen, jeden Teil auf z = 0 setzen."""
    if not cuts:
        yield to_tris(body)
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
        if k < len(cuts):                      # Oberseite: Löcher oder Zapfen
            add, low, _ = connectors[k]
            for hole in low:
                part -= hole
            for pin in add:
                part += pin
        yield to_tris(part.translate((0, 0, -z0)))


def stac_assets(collection, bbox):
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
        url = next((l["href"] for l in data.get("links", []) if l["rel"] == "next"), None)
        params = None


def newest(assets, pattern):
    """Pro Kachel nur den neuesten Jahrgang behalten. Gruppen: (Jahr, Kachel)."""
    best = {}
    for name, href in assets:
        m = re.search(pattern, name)
        if m and m[1] >= best.get(m[2], ("",))[0]:
            best[m[2]] = (m[1], href)
    return [href for _, href in best.values()]


def download(url, cache):
    path = cache / url.rsplit("/", 1)[1]
    if not path.exists():
        print("Lade", path.name)
        tmp = path.with_suffix(path.suffix + ".part")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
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


def terrain(e, n, spacing, cache):
    import rasterio
    res = "0.5" if spacing < 2 else "2"
    bbox = (e.min(), n.min(), e.max(), n.max())
    urls = newest(stac_assets("swissalti3d", bbox),
                  rf"_(\d{{4}})_(\d{{4}}-\d{{4}})_{re.escape(res)}_2056_\d+\.tif$")
    z = np.full(e.shape, np.nan)
    for url in urls:
        with rasterio.open(download(url, cache)) as src:
            b = src.bounds
            inside = (e >= b.left) & (e <= b.right) & (n >= b.bottom) & (n <= b.top)
            if not inside.any():
                continue
            a = src.read(1).astype(float)
            a[a == src.nodata] = np.nan
            col, row = ~src.transform * (e[inside], n[inside])
            col = np.clip(col - 0.5, 0, src.width - 1)
            row = np.clip(row - 0.5, 0, src.height - 1)
            c0, r0 = col.astype(int), row.astype(int)
            c1, r1 = np.minimum(c0 + 1, src.width - 1), np.minimum(r0 + 1, src.height - 1)
            fc, fr = col - c0, row - r0
            z[inside] = ((a[r0, c0] * (1 - fc) + a[r0, c1] * fc) * (1 - fr)
                         + (a[r1, c0] * (1 - fc) + a[r1, c1] * fc) * fr)
    if np.isnan(z).all():
        sys.exit("Keine Geländedaten gefunden. Liegt der Ausschnitt in der Schweiz?")
    z[np.isnan(z)] = np.nanmin(z)
    return z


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
    urls = newest(stac_assets("swissbuildings3d_3_0", bbox),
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
    for rings in blist:
        pts = np.vstack(rings)
        u, v = frame.model(pts[:, 0], pts[:, 1])
        if u.max() < xs[0] or u.min() > xs[-1] or v.max() < ys[0] or v.min() > ys[-1]:
            continue
        i = np.clip(np.searchsorted(xs, u), 0, len(xs) - 1)
        j = np.clip(np.searchsorted(ys, v), 0, len(ys) - 1)
        zg = ground[j, i].min()                 # Geländepunkt unter dem Gebäude
        foot = base + (zg - zmin) * s * zf      # nur das Gelände wird überhöht
        for ring in rings:
            ru, rv = frame.model(ring[:, 0], ring[:, 1])
            xy = np.column_stack([ru, rv])
            tris = earcut.triangulate_float64(xy, np.array([len(xy)], np.uint32))
            p = np.column_stack([xy, foot + (ring[:, 2] - zg) * s])
            for t in tris.reshape(-1, 3):
                burn(height, xs, ys, p[t])


def add_roads(height, xs, ys, frame, bbox, cache, raise_mm):
    import pyogrio
    urls = newest(stac_assets("swisstlm3d", bbox), r"_(\d{4}-\d{2})(.*)\.gpkg\.zip$")
    if not urls:
        sys.exit("swissTLM3D-GeoPackage nicht gefunden.")
    url = sorted(urls)[-1]
    folder = cache / url.rsplit("/", 1)[1].removesuffix(".zip")
    if not folder.exists():                 # entpackt vorhanden: nicht neu laden
        archive = download(url, cache)
        unzip(archive)
        archive.unlink()                    # spart mehrere GB
    gpkg = next(folder.rglob("*.gpkg"))
    layer = next(n for n, _ in pyogrio.list_layers(gpkg) if "strassen_strasse" in n.lower())
    meta, _, geoms, data = pyogrio.raw.read(gpkg, layer=layer, bbox=bbox)
    fields = {name.lower(): col for name, col in zip(meta["fields"], data)}
    parts = []
    for k, line in enumerate(shapely.from_wkb(geoms)):
        if "tunnel" in str(fields.get("kunstbaute", [""] * len(geoms))[k]).lower():
            continue
        m = re.match(r"(\d+)m", str(fields["objektart"][k]))
        width = max(float(m[1] if m else 4) * 1000 / (frame.m * 1000), 0.8)
        model = shapely.transform(shapely.force_2d(line),
                                  lambda c: np.column_stack(frame.model(c[:, 0], c[:, 1])))
        parts.append(model.buffer(width / 2))
    if parts:
        roads = shapely.union_all(parts)
        shapely.prepare(roads)
        height[shapely.contains_xy(roads, *np.meshgrid(xs, ys))] += raise_mm


def solid(xs, ys, h):
    """Wasserdichter Körper aus Höhenkarte h[j, i]; Boden bei z = 0."""
    gx, gy = np.meshgrid(xs - xs[0], ys - ys[0])
    top = np.stack([gx, gy, h], axis=-1)
    a, b = top[:-1, :-1].reshape(-1, 3), top[:-1, 1:].reshape(-1, 3)
    c, d = top[1:, 1:].reshape(-1, 3), top[1:, :-1].reshape(-1, 3)
    rim = np.concatenate([top[0, :-1], top[:-1, -1], top[-1, :0:-1], top[:0:-1, 0]])
    nxt = np.roll(rim, -1, axis=0)
    low, low_nxt = rim * [1, 1, 0], nxt * [1, 1, 0]
    mid = np.broadcast_to([gx[0, -1] / 2, gy[-1, 0] / 2, 0], rim.shape)
    faces = [(a, b, c), (a, c, d), (low, low_nxt, nxt), (low, nxt, rim), (mid, low_nxt, low)]
    return np.concatenate([np.stack(f, axis=1) for f in faces])


def write_stl(path, tris):
    rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    rec["n"] = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec["v"] = tris
    with open(path, "wb") as f:
        f.write(bytes(80) + np.uint32(len(tris)).tobytes() + rec.tobytes())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--center", required=True, nargs="+", help="'47.386,9.279' oder '2738000,1250000'")
    p.add_argument("--rotation", type=float, default=0, help="Grad, Richtung der Oberkante")
    p.add_argument("--scale", type=float, help="Massstabszahl, z. B. 2000")
    p.add_argument("--real", type=pair, help="Ausschnitt in Metern, BxH")
    p.add_argument("--print", dest="prnt", type=pair, help="Druckgrösse in mm, BxH")
    p.add_argument("--bed", type=pair, default=(220, 220), help="Druckbett in mm, BxH")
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
    p.add_argument("--cache", type=Path, default=Path("cache"))
    p.add_argument("--out", type=Path, default=Path("output"))
    a = p.parse_args()

    scale, (w, h) = dimensions(a.scale, a.real, a.prnt)
    nx, ny = math.ceil(w / a.bed[0] - 1e-9), math.ceil(h / a.bed[1] - 1e-9)
    if a.xy_key != "none":
        if nx > 1:
            nx = math.ceil(w / (a.bed[0] - KEY_LEN) - 1e-9)
        if ny > 1:
            ny = math.ceil(h / (a.bed[1] - KEY_LEN) - 1e-9)
    step_x, step_y = math.ceil(w / nx / a.res), math.ceil(h / ny / a.res)
    xs, ys = np.linspace(-w / 2, w / 2, nx * step_x + 1), np.linspace(-h / 2, h / 2, ny * step_y + 1)
    print(f"Massstab 1:{scale:.0f}, {w:.0f} x {h:.0f} mm, {nx} x {ny} Kachel(n)")
    if a.text_front and a.base < 8:
        a.base = 8
        print("Sockel für die Frontgravur auf 8 mm erhöht.")
    a.cache.mkdir(exist_ok=True)
    a.out.mkdir(exist_ok=True)

    frame = Frame(center(" ".join(a.center)), a.rotation, scale)
    e, n = frame.world(*np.meshgrid(xs, ys))
    bbox = (e.min(), n.min(), e.max(), n.max())
    ground = terrain(e, n, a.res * scale / 1000, a.cache)
    zmin = ground.min()
    height = a.base + (ground - zmin) * 1000 / scale * a.zfactor
    if a.roads:
        add_roads(height, xs, ys, frame, bbox, a.cache, a.road_height)
    if a.buildings:
        add_buildings(height, ground, xs, ys, frame, buildings(bbox, a.cache),
                      zmin, a.base, a.zfactor, scale)

    name = slug(a.name or place_name(frame.c)) + f"_1-{scale:.0f}"
    if a.rotation % 360:
        name += f"_r{a.rotation % 360:.0f}"
    tiles = []
    for ty in range(ny):
        for tx in range(nx):
            part = height[ty * step_y:(ty + 1) * step_y + 1, tx * step_x:(tx + 1) * step_x + 1]
            tiles.append((part.min(), part.max()))
    cuts, mode = cut_planes(height.max(), tiles, a.max_z - (PIN_H if a.z_joint == "pins" else 0), a.z_mode, max(20, a.base + 2))
    info = f", Schnitt ({mode}) bei " + ", ".join(f"{c:.0f}" for c in cuts) + " mm" if cuts else ""
    print(f"Höhe {height.max():.0f} mm{info}")

    for ty in range(ny):
        for tx in range(nx):
            i, j = tx * step_x, ty * step_y
            tile = solid(xs[i:i + step_x + 1], ys[j:j + step_y + 1],
                         height[j:j + step_y + 1, i:i + step_x + 1])
            front = None
            if a.text_front and ty == 0:       # Text läuft über die ganze Modellbreite
                front = (a.text_front, 7, w * 0.9, a.base - 2)
            number = f"  x{tx + 1}_y{ty + 1}" if nx * ny > 1 else ""
            body = engrave(to_body(tile), xs[i + step_x] - xs[i], ys[j + step_y] - ys[j],
                           front, a.text_bottom, a.base, w / 2 - (xs[i] - xs[0]), number)
            tile_cuts = cuts if tiles[ty * nx + tx][1] > a.max_z - (PIN_H if a.z_joint == "pins" else 0) else []
            connectors = joints(body, tile_cuts, a.z_joint, a.clearance)
            if a.xy_key != "none":
                body = xy_keys(body, xs[i + step_x] - xs[i], ys[j + step_y] - ys[j], a.base,
                               a.clearance, tx > 0, tx < nx - 1, ty > 0, ty < ny - 1)
            for k, part in enumerate(z_slices(body, tile_cuts, connectors)):
                if part is None:
                    continue
                suffix = f"_x{tx + 1}_y{ty + 1}" if nx * ny > 1 else ""
                suffix += f"_z{k + 1}" if tile_cuts else ""
                path = a.out / f"{name}{suffix}.stl"
                write_stl(path, part)
                print("Geschrieben:", path)
    print("Datenquelle: Bundesamt für Landestopografie swisstopo")


if __name__ == "__main__":
    main()
