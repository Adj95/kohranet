import json
import pathlib

import numpy as np
import pandas as pd
import pytest

from kohranet import grid as G
from kohranet.features import haversine_km

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_idw_exact_at_station_bounded_and_empty_far_away():
    g = G.make_grid()
    lat, lon, val = [28.5, 26.75], [77.0, 81.0], [0.9, 0.1]
    f, near = G.idw(g, lat, lon, val)
    assert G.lookup(g, f, 28.5, 77.0) == pytest.approx(0.9, abs=0.02)
    assert np.nanmin(f) >= 0.1 - 1e-9 and np.nanmax(f) <= 0.9 + 1e-9
    # Kolkata corner is >250 km from both stations -> no estimate
    assert np.isnan(G.lookup(g, f, 22.5, 88.5))
    assert G.lookup(g, near, 22.5, 88.5) > G.MAX_KM


def test_idw_ignores_nan_stations():
    g = G.make_grid()
    f, _ = G.idw(g, [28.5, 28.6], [77.0, 77.2], [0.5, np.nan])
    assert G.lookup(g, f, 28.5, 77.0) == pytest.approx(0.5)


def test_sample_path_spacing():
    pts = G.sample_path([(28.0, 77.0), (28.0, 78.0)], every_km=10)
    d = haversine_km(pts[:-1, 0], pts[:-1, 1], pts[1:, 0], pts[1:, 1])
    assert d.max() <= 10.01
    assert tuple(pts[-1]) == (28.0, 78.0)


def test_corridor_risk_finds_worst_point():
    g = G.make_grid()
    p = np.zeros(g.shape)
    iy = int(np.argmin(abs(g.lats - 27.5))); ix = int(np.argmin(abs(g.lons - 77.75)))
    p[iy, ix] = 0.95
    fields = {"p_fog": p, "p_dense": p, "vis_m": np.full(g.shape, 5000.0)}
    r = G.corridor_risk(g, fields, [(27.5, 77.0), (27.5, 78.5)], ["A", "B"])
    assert r["max_p_dense"] == pytest.approx(0.95)
    assert abs(r["worst_point"][1] - 77.75) < 0.2
    assert r["coverage"] == 1.0


@pytest.mark.skipif(not (ROOT / "models/meta.json").exists()
                    or not (ROOT / "data/processed/hourly.parquet").exists(), reason="needs trained model + data")
def test_snapshot_on_real_data_is_consistent_and_serialisable():
    from kohranet import model as M
    from kohranet import nowcast as N
    models = M.load(ROOT / "models")
    hourly = pd.read_parquet(ROOT / "data/processed/hourly.parquet")
    at = pd.Timestamp("2024-12-28T00:00Z")
    recent = hourly[(hourly.time > at - pd.Timedelta(hours=30)) & (hourly.time <= at + pd.Timedelta(hours=12))]
    snap = N.build_snapshot(recent, models, at)
    s = json.dumps(snap)  # must be valid JSON (no NaN)
    assert "NaN" not in s
    assert len(snap["stations"]) >= 8
    # No station may use an observation from after `at`
    assert all(pd.Timestamp(x["obs_time"]) <= at for x in snap["stations"])
    for x in snap["stations"]:
        for h in ("h1", "h3", "h6"):
            f = x["forecast"][h]
            assert 0 <= f["p_dense"] <= 1 and 0 <= f["p_fog"] <= 1 and 0 <= f["vis_m"] <= 10000
    # Grid value right at Delhi ~ Delhi's station forecast
    g = G.Grid(np.array(snap["grid"]["lats"]), np.array(snap["grid"]["lons"]))
    pf = np.array(snap["grid"]["h3"]["p_fog"], dtype=float)
    vidp = next(x for x in snap["stations"] if x["icao"] == "VIDP")
    assert abs(G.lookup(g, pf, vidp["lat"], vidp["lon"]) - vidp["forecast"]["h3"]["p_fog"]) < 0.15
    assert set(snap["roads"]) and set(snap["rail"])


def test_snapshot_drops_stale_stations():
    from kohranet import model as M
    from kohranet import nowcast as N
    if not (ROOT / "models/meta.json").exists():
        pytest.skip("needs model")
    models = M.load(ROOT / "models")
    t = pd.date_range("2024-01-01T00:00Z", periods=10, freq="h")
    base = dict(temp_c=10.0, dew_c=9.0, rh=93.0, wind_dir=270.0, wind_spd=1.0, calm=0,
                slp_hpa=1015.0, cig_m=22000.0, wx_code=10.0, report_type="FM-15")
    fresh = pd.DataFrame({"station": "42181099999", "time": t, "vis_m": 800.0, **base})
    stale = pd.DataFrame({"station": "42369099999", "time": t[:5], "vis_m": 800.0, **base})
    snap = N.build_snapshot(pd.concat([fresh, stale]), models, t[-1])
    assert [s["icao"] for s in snap["stations"]] == ["VIDP"]
