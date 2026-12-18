import numpy as np
import pandas as pd
import pytest

from kohranet import features as F
from kohranet import model as M


def test_contingency_counts():
    pred = np.array([1, 1, 0, 0, 1], bool)
    obs = np.array([1, 0, 1, 0, 1], bool)
    c = M.contingency(pred, obs)
    assert (c["hits"], c["misses"], c["false_alarms"]) == (2, 1, 1)
    assert c["pod"] == pytest.approx(2 / 3)
    assert c["far"] == pytest.approx(1 / 3)
    assert c["csi"] == pytest.approx(0.5)


def test_best_threshold_finds_separating_cut():
    p = np.array([0.1, 0.2, 0.3, 0.7, 0.8, 0.9])
    y = np.array([0, 0, 0, 1, 1, 1])
    t = M.best_threshold(p, y)
    assert 0.3 < t <= 0.7


def _synthetic_hourly(seed=0):
    """Fog that forms in the cold, humid early morning: a learnable signal."""
    rng = np.random.default_rng(seed)
    frames = []
    for st in ("42181099999", "42182099999"):
        t = pd.date_range("2019-11-01", "2024-02-28", freq="h", tz="UTC")
        t = t[t.month.isin([11, 12, 1, 2])]
        hour_ist = (t.hour + 5.5) % 24
        night = np.cos(2 * np.pi * (hour_ist - 6) / 24)  # peaks ~06 IST
        spread = np.clip(3 - 3 * night + rng.normal(0, 1, len(t)), 0, None)
        vis = np.clip(150 + 1200 * spread + rng.normal(0, 200, len(t)), 30, 10000)
        frames.append(pd.DataFrame({
            "station": st, "time": t, "vis_m": vis, "temp_c": 12 + spread, "dew_c": 12.0,
            "rh": 90.0, "wind_dir": 270.0, "wind_spd": 1.0, "calm": 0, "slp_hpa": 1015.0,
            "cig_m": 22000.0, "wx_code": 10.0, "report_type": "FM-15",
        }))
    return pd.concat(frames, ignore_index=True)


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    df = F.build_features(_synthetic_hourly())
    mp = pytest.MonkeyPatch()
    mp.setattr(M, "TRAIN_WINTERS", (2019, 2020, 2021))
    mp.setattr(M, "VAL_WINTERS", (2022,))
    mp.setattr(M, "TEST_WINTERS", (2023,))
    m = M.train_horizon(df, 3)
    yield df, m, tmp_path_factory.mktemp("models")
    mp.undo()


def test_model_beats_persistence_on_learnable_signal(trained):
    df, m, _ = trained
    r = M.evaluate(df, m, (2023,))
    assert r["mae_log"]["model"] < r["mae_log"]["persistence"]
    assert r["fog"]["model"]["csi"] > r["fog"]["persistence"]["csi"]


def test_save_load_roundtrip_gives_identical_predictions(trained):
    df, m, out = trained
    M.save({3: m}, out)
    loaded = M.load(out)[3]
    X = df[df.lvis.notna()].head(500)
    a, b = M.predict(m, X), M.predict(loaded, X)
    np.testing.assert_allclose(a.lvis, b.lvis, rtol=1e-9)
    np.testing.assert_allclose(a.p_fog, b.p_fog, rtol=1e-9)
    assert loaded.thresholds == m.thresholds


def test_splits_are_disjoint_by_winter():
    assert not set(M.TRAIN_WINTERS) & set(M.VAL_WINTERS)
    assert not set(M.TRAIN_WINTERS) & set(M.TEST_WINTERS)
    assert not set(M.VAL_WINTERS) & set(M.TEST_WINTERS)
