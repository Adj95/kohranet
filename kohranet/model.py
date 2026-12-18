"""Train, evaluate and run the KohraNet visibility nowcast.

Per forecast horizon h (1, 3, 6 hours) we train three LightGBM models on
leak-free features at time t:
  * a regressor for log-visibility at t+h,
  * a classifier for P(fog: visibility < 1000 m at t+h),
  * a classifier for P(dense fog: visibility < 200 m at t+h).

Data is split by winter, never by random row, so test winters are fully unseen.
"""
from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field

import lightgbm as lgb
import numpy as np
import pandas as pd

from kohranet import features as F

TRAIN_WINTERS = tuple(range(2014, 2022))   # 2014-15 .. 2021-22
VAL_WINTERS = (2022,)                       # 2022-23: early stopping + thresholds
TEST_WINTERS = (2023, 2024)                 # 2023-24, 2024-25: untouched until final eval

THRESHOLDS = {"fog": F.FOG_M, "dense": F.DENSE_FOG_M}

REG_PARAMS = dict(objective="regression", learning_rate=0.05, num_leaves=63,
                  min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8,
                  bagging_freq=1, lambda_l2=1.0, verbose=-1, seed=7)
CLF_PARAMS = dict(REG_PARAMS, objective="binary")


def split(df: pd.DataFrame, h: int):
    tgt = f"target_lvis_h{h}"
    d = df[df["lvis"].notna() & df[tgt].notna()]
    return (d[d.winter.isin(TRAIN_WINTERS)], d[d.winter.isin(VAL_WINTERS)],
            d[d.winter.isin(TEST_WINTERS)])


# ---------------------------------------------------------------- baselines
def climatology_table(train: pd.DataFrame, h: int) -> pd.DataFrame:
    """Per station, month and local hour of the *target* time: median log-vis and fog rates."""
    tgt = f"target_lvis_h{h}"
    t = train.assign(
        month=train.time.dt.month,
        thour=((train.hour_local + h) % 24).astype(int),
        y=train[tgt],
    )
    v = np.expm1(t.y)
    t = t.assign(fog=(v < F.FOG_M).astype(float), dense=(v < F.DENSE_FOG_M).astype(float))
    return t.groupby(["station", "month", "thour"]).agg(
        clim_lvis=("y", "median"), clim_fog=("fog", "mean"), clim_dense=("dense", "mean"))


def apply_climatology(d: pd.DataFrame, clim: pd.DataFrame, h: int) -> pd.DataFrame:
    key = pd.DataFrame({"station": d.station.values, "month": d.time.dt.month.values,
                        "thour": ((d.hour_local.values + h) % 24).astype(int)})
    out = key.merge(clim.reset_index(), on=["station", "month", "thour"], how="left")
    # Fallback to the station's overall winter mean where a cell is empty.
    for c in ("clim_lvis", "clim_fog", "clim_dense"):
        out[c] = out[c].fillna(out.groupby("station")[c].transform("mean")).fillna(clim[c].mean())
    out.index = d.index
    return out[["clim_lvis", "clim_fog", "clim_dense"]]


# ---------------------------------------------------------------- metrics
def contingency(pred: np.ndarray, obs: np.ndarray) -> dict:
    pred, obs = pred.astype(bool), obs.astype(bool)
    hits = int((pred & obs).sum()); misses = int((~pred & obs).sum())
    fa = int((pred & ~obs).sum())
    pod = hits / (hits + misses) if hits + misses else float("nan")
    far = fa / (hits + fa) if hits + fa else float("nan")
    csi = hits / (hits + misses + fa) if hits + misses + fa else float("nan")
    return {"pod": pod, "far": far, "csi": csi, "hits": hits, "misses": misses, "false_alarms": fa}


def brier(p, y):
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


def best_threshold(p: np.ndarray, y: np.ndarray) -> float:
    """Probability cut-off that maximises CSI on the validation winter."""
    grid = np.linspace(0.05, 0.95, 91)
    scores = [contingency(p >= t, y)["csi"] for t in grid]
    return float(grid[int(np.nanargmax(scores))])


# ---------------------------------------------------------------- training
@dataclass
class HorizonModel:
    h: int
    reg: lgb.Booster
    clf: dict  # name -> Booster
    thresholds: dict = field(default_factory=dict)  # name -> prob cut-off


def _fit(params, Xtr, ytr, Xva, yva, rounds=3000):
    dtr = lgb.Dataset(Xtr, ytr, free_raw_data=False)
    dva = lgb.Dataset(Xva, yva, reference=dtr)
    return lgb.train(params, dtr, rounds, valid_sets=[dva],
                     callbacks=[lgb.early_stopping(100, verbose=False)])


def train_horizon(df: pd.DataFrame, h: int) -> HorizonModel:
    tr, va, _ = split(df, h)
    tgt = f"target_lvis_h{h}"
    X, Xv = tr[F.FEATURES], va[F.FEATURES]
    reg = _fit(REG_PARAMS, X, tr[tgt], Xv, va[tgt])
    clf, thr = {}, {}
    for name, cut in THRESHOLDS.items():
        y, yv = (np.expm1(tr[tgt]) < cut).astype(int), (np.expm1(va[tgt]) < cut).astype(int)
        clf[name] = _fit(CLF_PARAMS, X, y, Xv, yv)
        thr[name] = best_threshold(clf[name].predict(Xv, num_iteration=clf[name].best_iteration), yv.values)
    return HorizonModel(h, reg, clf, thr)


def predict(m: HorizonModel, X: pd.DataFrame) -> pd.DataFrame:
    X = X[F.FEATURES]
    out = pd.DataFrame(index=X.index)
    out["lvis"] = m.reg.predict(X, num_iteration=m.reg.best_iteration)
    out["vis_m"] = F.inv_log_vis(out["lvis"])
    for name, b in m.clf.items():
        out[f"p_{name}"] = b.predict(X, num_iteration=b.best_iteration)
        out[f"is_{name}"] = out[f"p_{name}"] >= m.thresholds[name]
    return out


def evaluate(df: pd.DataFrame, m: HorizonModel, winters=TEST_WINTERS) -> dict:
    tr, _, _ = split(df, m.h)
    tgt = f"target_lvis_h{m.h}"
    d = df[df["lvis"].notna() & df[tgt].notna() & df.winter.isin(winters)]
    clim = apply_climatology(d, climatology_table(tr, m.h), m.h)
    pr = predict(m, d)
    obs_v = np.expm1(d[tgt].values); now_v = np.expm1(d["lvis"].values)
    res = {"horizon_h": m.h, "n": int(len(d)), "winters": list(winters)}
    res["mae_log"] = {
        "model": float(np.mean(np.abs(pr.lvis - d[tgt]))),
        "persistence": float(np.mean(np.abs(d["lvis"] - d[tgt]))),
        "climatology": float(np.mean(np.abs(clim.clim_lvis - d[tgt]))),
    }
    for name, cut in THRESHOLDS.items():
        y = obs_v < cut
        onset = (now_v >= cut) & y          # clear now, fog at t+h
        clear_now = now_v >= cut
        res[name] = {
            "base_rate": float(y.mean()),
            "model": contingency(pr[f"is_{name}"].values, y),
            "persistence": contingency(now_v < cut, y),
            "brier_model": brier(pr[f"p_{name}"], y),
            "brier_climatology": brier(clim[f"clim_{name}"], y),
            "onset_events": int(onset.sum()),
            # Among hours that are clear now, how many fog onsets does each method catch?
            "onset_model": contingency(pr[f"is_{name}"].values[clear_now], y[clear_now]),
            "onset_persistence": contingency(np.zeros(clear_now.sum(), bool), y[clear_now]),
        }
        res[name]["brier_skill_vs_clim"] = 1 - res[name]["brier_model"] / res[name]["brier_climatology"]
    return res


# ---------------------------------------------------------------- persistence
def save(models: dict[int, HorizonModel], outdir: pathlib.Path, metrics: dict | None = None):
    outdir.mkdir(parents=True, exist_ok=True)
    meta = {"features": F.FEATURES, "horizons": {}, "train_winters": TRAIN_WINTERS,
            "val_winters": VAL_WINTERS, "test_winters": TEST_WINTERS}
    for h, m in models.items():
        m.reg.save_model(outdir / f"reg_h{h}.txt", num_iteration=m.reg.best_iteration)
        for name, b in m.clf.items():
            b.save_model(outdir / f"clf_{name}_h{h}.txt", num_iteration=b.best_iteration)
        meta["horizons"][str(h)] = {"thresholds": m.thresholds}
    (outdir / "meta.json").write_text(json.dumps(meta, indent=2))
    if metrics is not None:
        (outdir / "metrics.json").write_text(json.dumps(metrics, indent=2))


def load(outdir: pathlib.Path) -> dict[int, HorizonModel]:
    meta = json.loads((outdir / "meta.json").read_text())
    if meta["features"] != F.FEATURES:
        raise ValueError("Saved model feature list does not match code; retrain.")
    models = {}
    for hs, info in meta["horizons"].items():
        h = int(hs)
        reg = lgb.Booster(model_file=str(outdir / f"reg_h{h}.txt"))
        clf = {n: lgb.Booster(model_file=str(outdir / f"clf_{n}_h{h}.txt")) for n in THRESHOLDS}
        models[h] = HorizonModel(h, reg, clf, info["thresholds"])
    return models
