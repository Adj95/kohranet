import numpy as np
import pandas as pd
import pytest

from kohranet import features as F

DEL, LKO = "42181099999", "42369099999"


def _hourly(station, start, vis, temp=10.0, dew=9.0):
    t = pd.date_range(start, periods=len(vis), freq="h", tz="UTC")
    return pd.DataFrame({
        "station": station, "time": t, "vis_m": vis, "temp_c": temp, "dew_c": dew,
        "rh": 93.0, "wind_dir": 270.0, "wind_spd": 1.0, "calm": 0, "slp_hpa": 1015.0,
        "cig_m": 22000.0, "wx_code": 10.0, "report_type": "FM-15",
    })


def test_regularise_fills_gaps_so_lags_are_in_hours():
    h = _hourly(DEL, "2024-01-01", [1000, 900, 800, 700])
    h = h.drop(index=1)  # 01:00 missing
    r = F.regularise(h)
    assert len(r) == 4
    assert r.loc[1, "vis_m"] != r.loc[1, "vis_m"]  # NaN at the gap


def test_lags_and_targets_align():
    vis = [5000, 4000, 3000, 2000, 1000, 500, 300, 200, 150, 100]
    df = F.build_features(_hourly(DEL, "2024-01-01", vis))
    df = df.sort_values("time").reset_index(drop=True)
    i = 3
    assert df.loc[i, "lvis"] == pytest.approx(np.log1p(2000))
    assert df.loc[i, "lvis_lag1"] == pytest.approx(np.log1p(3000))
    assert df.loc[i, "lvis_lag3"] == pytest.approx(np.log1p(5000))
    assert df.loc[i, "target_lvis_h1"] == pytest.approx(np.log1p(1000))
    assert df.loc[i, "target_lvis_h6"] == pytest.approx(np.log1p(100))  # index 3+6=9
    assert np.isnan(df.loc[9, "target_lvis_h1"])  # no future beyond data


def test_no_lookahead_features_unchanged_when_future_changes():
    vis = list(np.linspace(6000, 100, 30))
    a = pd.concat([_hourly(DEL, "2024-01-01", vis), _hourly(LKO, "2024-01-01", vis)])
    b = a.copy()
    cutoff = pd.Timestamp("2024-01-01T15:00Z")
    b.loc[b.time > cutoff, "vis_m"] = 9999.0
    b.loc[b.time > cutoff, "temp_c"] = 30.0
    fa = F.build_features(a).set_index(["station", "time"]).sort_index()
    fb = F.build_features(b).set_index(["station", "time"]).sort_index()
    past = fa.index.get_level_values("time") <= cutoff
    pd.testing.assert_frame_equal(fa.loc[past, F.FEATURES], fb.loc[past, F.FEATURES])


def test_spatial_neighbour_features_use_other_station_same_time():
    a = _hourly(DEL, "2024-01-01", [100, 100, 100])
    b = _hourly(LKO, "2024-01-01", [5000, 5000, 5000])
    df = F.build_features(pd.concat([a, b]))
    nb = F.neighbours()
    # Delhi and Lucknow are ~420 km apart: outside the 350 km radius
    assert LKO not in nb[DEL]
    assert df.regional_fog_frac.dropna().between(0, 1).all()
    assert (df.groupby("time").regional_fog_frac.first() == 0.5).all()


def test_winter_label():
    df = F.build_features(pd.concat([
        _hourly(DEL, "2023-12-31T22:00", [500] * 4),
    ]))
    assert set(df.winter) == {2023}


def test_log_roundtrip_and_clip():
    v = np.array([0, 50, 1000, 10000])
    assert np.allclose(F.inv_log_vis(F.log_vis(v)), v)
    assert F.inv_log_vis([20.0])[0] == 10000
