"""Geodaten suchen, laden und lesen."""
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
import hashlib
import json
import numpy as np
import os
import re
import requests
import shapely
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

from . import geo, progress


STAC = "https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.{}/items"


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
    w, s = geo.TO_WGS.transform(bbox[0], bbox[1])
    e, n = geo.TO_WGS.transform(bbox[2], bbox[3])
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
                        progress.counter(f"{got * 100 // total} %" if total else f"{got >> 20} MB")
            if not quiet:
                progress.counter("Download fertig", True)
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
            progress.counter(f"{done}/{len(jobs)} Geländekacheln", done == len(jobs))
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
