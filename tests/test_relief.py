import builtins

import manifold3d as mf
import numpy as np
import pytest

import relief
import wizard
from conftest import E, N

STL = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])


def check_watertight(path):
    """Jede Kante kommt genau einmal in jeder Richtung vor."""
    tris = np.fromfile(path, offset=84, dtype=STL)["v"]
    _, ids = np.unique(tris.reshape(-1, 3).round(3), axis=0, return_inverse=True)
    f = ids.reshape(-1, 3)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    edges = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    forward = np.unique(edges, axis=0, return_counts=True)
    backward = np.unique(edges[:, ::-1], axis=0, return_counts=True)
    assert np.array_equal(forward[0], backward[0]) and np.array_equal(forward[1], backward[1])


@pytest.mark.parametrize("text, expected", [("200", (200, 200)), ("200x300", (200, 300))])
def test_pair(text, expected):
    assert relief.pair(text) == expected


@pytest.mark.parametrize("text", ["47.386, 9.279", "47.386,9.279", "(47.386 9.279)"])
def test_coordinates_with_spaces(text):
    assert relief.center(text) == pytest.approx(relief.center("47.386,9.279"))


def test_dimensions():
    assert relief.dimensions(2000, None, (200, 100)) == (2000, (200, 100))
    assert relief.dimensions(2000, (400, 200), None) == (2000, (200, 100))
    with pytest.raises(SystemExit):
        relief.dimensions(2000, (400, 200), (200, 100))


@pytest.mark.parametrize("mode", ["auto", "low", "mid", "high"])
@pytest.mark.parametrize("height", [260, 300, 600])
def test_cut_planes_respect_max_z(mode, height):
    cuts, _ = relief.cut_planes(height, [(8, height)], 250, mode, 20)
    assert max(np.diff([0, *cuts, height])) <= 250 + 1e-9


def test_no_cut_below_max_z():
    assert relief.cut_planes(200, [(8, 200)], 250, "auto", 20)[0] == []


@pytest.mark.parametrize("kind", ["pins", "dowels"])
def test_connectors_stay_on_cut_face(kind):
    rng = np.random.default_rng(3)
    xs, ys = np.arange(0, 201, 2.0), np.arange(0, 121, 2.0)
    body = relief.to_body(*relief.solid_mesh(xs, ys, 10 + rng.uniform(0, 30, (len(ys), len(xs)))))
    used = relief.joints(body, [20], kind, 0.2)[0][3]
    assert used
    for i, (x, y, r) in enumerate(used):
        assert (mf.CrossSection.circle(r, 32).translate((x, y)) - body.slice(20)).area() < 1e-6
        assert all(np.hypot(x - a, y - b) > r + s for a, b, s in used[i + 1:])


@pytest.mark.parametrize("options", [
    "",
    "--water --rails --roads",
    "--water --rails --roads --bed 110 --max-z 40 --rotation 17 --text-front Test",
])
def test_export_is_watertight(fake_data, options):
    relief.main(f"--center {E},{N} --scale 1000 --print 200 --res 1 {options}".split())
    files = list((fake_data / "output").glob("*.stl"))
    assert files
    for path in files:
        check_watertight(path)


def test_wizard_back_and_help(fake_data, monkeypatch, capsys):
    answers = iter([f"{E},{N}", "?", "", "5000", "z", "2000", "120"] + [""] * 11 + ["n"])
    monkeypatch.setattr(builtins, "input", lambda question="": next(answers))
    wizard._model.clear()
    wizard.main()
    assert next(answers, None) is None
    assert "--print 120x120 --buildings" in capsys.readouterr().out


def test_all_parameters_documented():
    text = (relief.Path(__file__).resolve().parents[1] / "docs" / "PARAMETER.md").read_text(encoding="utf-8")
    for action in relief.build_parser()._actions:
        flag = action.option_strings[-1]
        assert flag == "--help" or f"`{flag}`" in text, flag


@pytest.mark.parametrize("kind, width", [
    ("6m Strasse", 6), ("10m strasse", 10), ("1m Wegfragment", 1), ("Autobahn", 11),
    ("Ausfahrt", 6), ("Raststätte", 6), ("Faehre", 0), ("Verbindung", 0), ("Neuartig", None),
])
def test_road_width(kind, width):
    assert relief.road_width(kind) == width
