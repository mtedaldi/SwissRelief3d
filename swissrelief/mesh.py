"""Körper bauen, gravieren, schneiden und verbinden."""
import math
import numpy as np
import shapely
import sys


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
