"""Künstliche Geodaten: Die Tests brauchen kein Netz und keine Downloads."""
import sys
from pathlib import Path

import numpy as np
import pyogrio
import pytest
import shapely
from shapely.geometry import LineString, Polygon

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swissrelief import data, geo  # noqa: E402

E, N = 2_738_000, 1_250_000


@pytest.fixture
def fake_data(tmp_path, monkeypatch):
    """Geneigtes Gelände, kein Gebäude, ein kleines swissTLM3D. Gibt den Arbeitsordner zurück."""
    gpkg = tmp_path / "tlm.gpkg"

    def layer(name, geom, kind):
        pyogrio.raw.write(gpkg, np.array(shapely.to_wkb([geom], output_dimension=3), object),
                          [np.array([kind], object), np.array([""], object)], ["objektart", "kunstbaute"],
                          layer=name, driver="GPKG", geometry_type="Unknown", crs="EPSG:2056",
                          append=gpkg.exists())

    layer("tlm_strassen_strasse", LineString([(E - 200, N + 50, 720), (E + 200, N + 50, 720)]), "6m Strasse")
    layer("tlm_bb_bodenbedeckung", Polygon([(E - 80, N - 80, 712), (E, N - 80, 712), (E, N, 712),
                                            (E - 80, N, 712)]), "Stehende Gewaesser")
    layer("tlm_bb_bodenbedeckung", Polygon([(E + 20, N + 60, 0), (E + 90, N + 60, 0), (E + 90, N + 90, 0),
                                            (E + 20, N + 90, 0)]), "Wald")
    layer("tlm_gewaesser_fliessgewaesser", LineString([(E + 60, N - 100, 0), (E + 60, N + 100, 0)]), "Bach")
    layer("tlm_oev_eisenbahn", LineString([(E - 200, N - 40, 720), (E + 200, N - 20, 720)]), "Schmalspur")

    monkeypatch.setattr(data, "terrain", lambda e, n, s, c: 700 + (e - e.min()) * 0.3)
    monkeypatch.setattr(data, "buildings", lambda bbox, cache: iter([]))
    monkeypatch.setattr(data, "tlm_gpkg", lambda bbox, cache: gpkg)
    monkeypatch.setattr(geo, "place_name", lambda c: "Testdorf")
    monkeypatch.chdir(tmp_path)
    return tmp_path
