"""Produce one nowcast snapshot: station forecasts, regional fog map and corridor risks.

This is the function the AWS Lambda runs every hour, and the same function the
replay/demo mode runs on historical data, so what the demo shows is exactly
what production computes.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from kohranet import corridors as C
from kohranet import features as F
from kohranet import grid as G
from kohranet import model as M
from kohranet.stations import BY_ID

MAX_OBS_AGE_H = 2  # a station whose last report is older than this is left out


def _r(x, nd=3):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), nd)


def _grid_to_lists(a: np.ndarray, nd=3):
    out = np.round(a.astype(float), nd)
    return [[None if not np.isfinite(v) else float(v) for v in row] for row in out]


def station_forecasts(hourly_recent: pd.DataFrame, models: dict[int, M.HorizonModel],
                      at: pd.Timestamp) -> pd.DataFrame:
    """One row per station: latest usable observation at or before `at` + forecasts per horizon."""
    hist = hourly_recent[hourly_recent.time <= at]
    feats = F.build_features(hist)
    feats = feats[feats.lvis.notna() & (feats.time > at - pd.Timedelta(hours=MAX_OBS_AGE_H + 1e-6))]
    latest = feats.sort_values("time").groupby("station").tail(1).set_index("station")
    if latest.empty:
        return latest
    for h, m in models.items():
        p = M.predict(m, latest)
        for c in ("lvis", "vis_m", "p_fog", "p_dense", "is_fog", "is_dense"):
            latest[f"h{h}_{c}"] = p[c].values
    return latest


def build_snapshot(hourly_recent: pd.DataFrame, models: dict[int, M.HorizonModel],
                   at: pd.Timestamp | None = None, grid: G.Grid | None = None) -> dict:
    at = pd.Timestamp(at if at is not None else hourly_recent.time.max())
    if at.tzinfo is None:
        at = at.tz_localize("UTC")
    grid = grid or G.make_grid()
    st = station_forecasts(hourly_recent, models, at)
    horizons = sorted(models)

    stations = []
    for sid, r in st.iterrows():
        meta = BY_ID[sid]
        stations.append({
            "icao": meta.icao, "name": meta.name, "lat": meta.lat, "lon": meta.lon,
            "obs_time": r.time.isoformat(), "obs_vis_m": _r(r.vis_m, 0),
            "obs_temp_c": _r(r.temp_c, 1), "obs_rh": _r(r.rh, 0), "obs_wind_ms": _r(r.wind_spd, 1),
            "forecast": {f"h{h}": {
                "valid_time": (r.time + pd.Timedelta(hours=h)).isoformat(),
                "vis_m": _r(r[f"h{h}_vis_m"], 0), "p_fog": _r(r[f"h{h}_p_fog"]),
                "p_dense": _r(r[f"h{h}_p_dense"]), "is_fog": bool(r[f"h{h}_is_fog"]),
                "is_dense": bool(r[f"h{h}_is_dense"]),
            } for h in horizons},
        })

    snap = {
        "issued_at": at.isoformat(), "horizons": horizons, "stations": stations,
        "grid": {"lats": grid.lats.tolist(), "lons": grid.lons.tolist(), "max_km": G.MAX_KM},
        "roads": {}, "rail": {},
        "model": {"thresholds": {f"h{h}": models[h].thresholds for h in horizons}},
    }
    if st.empty:
        return snap

    fc_base = pd.DataFrame({"lat": [BY_ID[s].lat for s in st.index], "lon": [BY_ID[s].lon for s in st.index]})
    for h in horizons:
        fc = fc_base.assign(p_fog=st[f"h{h}_p_fog"].values, p_dense=st[f"h{h}_p_dense"].values,
                            lvis=st[f"h{h}_lvis"].values)
        fields = G.fields_from_station_forecast(grid, fc)
        snap["grid"][f"h{h}"] = {k: _grid_to_lists(fields[k], 0 if k == "vis_m" else 3)
                                 for k in ("p_fog", "p_dense", "vis_m")}
        if "nearest_km" not in snap["grid"]:
            snap["grid"]["nearest_km"] = _grid_to_lists(fields["nearest_km"], 0)
        for group, routes in (("roads", C.ROADS), ("rail", C.RAIL)):
            for rid, route in routes.items():
                wps, names = C.waypoints(route)
                risk = G.corridor_risk(grid, fields, wps, names)
                snap[group].setdefault(rid, {"name": route["name"], "stops": names, "path": [list(w) for w in wps]})[f"h{h}"] = {
                    k: (_r(v) if isinstance(v, float) else v) for k, v in risk.items()}
    return snap
