"""STL und 3MF schreiben, Farben zuordnen."""
import numpy as np
import shapely
import zipfile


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
