"""Koordinaten, Masse und Drehung."""
from pyproj import Transformer
import math
import re
import requests
import sys
import unicodedata


TO_WGS = Transformer.from_crs(2056, 4326, always_xy=True)


TO_LV95 = Transformer.from_crs(4326, 2056, always_xy=True)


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
