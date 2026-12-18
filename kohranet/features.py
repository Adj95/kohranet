"""Feature engineering for the visibility nowcast.

Every feature for a row at time t uses only observations at or before t.
Targets are visibility at t + h for each forecast horizon h.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from kohranet.stations import BY_ID, STATIONS

HORIZONS = (1, 3, 6)
FOG_M = 1000.0      # WMO fog definition: visibility below 1 km
DENSE_FOG_M = 200.0  # IMD "dense fog" threshold
FOG_SEASON_MONTHS = (11, 12, 1, 2)
IST = "Asia/Kolkata"
NEIGHBOUR_RADIUS_KM = 350.0

LAGS = (1, 2, 3, 6, 12, 24)


def log_vis(v):
    """Log-visibility, the scale the model learns on (fog errors matter more)."""
    return np.log1p(np.asarray(v, dtype="float64"))


def inv_log_vis(x):
    return np.clip(np.expm1(np.asarray(x, dtype="float64")), 0.0, 10000.0)


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def neighbours(radius_km: float = NEIGHBOUR_RADIUS_KM) -> dict[str, list[str]]:
    out = {}
    for s in STATIONS:
        out[s.isd_id] = [
            o.isd_id for o in STATIONS
            if o.isd_id != s.isd_id and haversine_km(s.lat, s.lon, o.lat, o.lon) <= radius_km
        ]
    return out


def regularise(hourly: pd.DataFrame) -> pd.DataFrame:
    """Reindex each station onto a complete hourly time axis (missing hours -> NaN).

    This makes shift(k) mean "k hours ago" rather than "k rows ago".
    """
    parts = []
    for st, g in hourly.groupby("station", sort=True):
        g = g.set_index("time").sort_index()
        idx = pd.date_range(g.index.min(), g.index.max(), freq="h", tz="UTC")
        g = g.reindex(idx)
        g.index.name = "time"
        g["station"] = st
        parts.append(g.reset_index())
    return pd.concat(parts, ignore_index=True)


def _station_features(g: pd.DataFrame) -> pd.DataFrame:
    g = g.sort_values("time").copy()
    lv = log_vis(g["vis_m"])
    g["lvis"] = lv
    for k in LAGS:
        g[f"lvis_lag{k}"] = g["lvis"].shift(k)
    g["lvis_d1"] = g["lvis"] - g["lvis_lag1"]
    g["lvis_d3"] = g["lvis"] - g["lvis_lag3"]
    g["lvis_min6"] = g["lvis"].rolling(6, min_periods=1).min()
    g["spread"] = g["temp_c"] - g["dew_c"]
    g["spread_d3"] = g["spread"] - g["spread"].shift(3)
    g["temp_d1"] = g["temp_c"] - g["temp_c"].shift(1)
    g["temp_d3"] = g["temp_c"] - g["temp_c"].shift(3)
    g["rh_d3"] = g["rh"] - g["rh"].shift(3)
    g["slp_d3"] = g["slp_hpa"] - g["slp_hpa"].shift(3)
    g["wind_u"] = -g["wind_spd"] * np.sin(np.radians(g["wind_dir"]))
    g["wind_v"] = -g["wind_spd"] * np.cos(np.radians(g["wind_dir"]))
    # Calm air has no direction but zero wind vector.
    g.loc[g["calm"] == 1, ["wind_u", "wind_v"]] = 0.0
    g["wind_spd_mean3"] = g["wind_spd"].rolling(3, min_periods=1).mean()
    g["fog_wx"] = g["wx_code"].between(40, 49).astype("float64").where(g["wx_code"].notna())
    g["mist_wx"] = g["wx_code"].eq(10).astype("float64").where(g["wx_code"].notna())
    # Hours since the last fog report (capped), a persistence-of-event signal.
    fog_now = (g["vis_m"] < FOG_M).astype(float).where(g["vis_m"].notna())
    last = g["time"].where(fog_now == 1).ffill()
    g["hrs_since_fog"] = ((g["time"] - last).dt.total_seconds() / 3600).clip(upper=72).fillna(72)
    for h in HORIZONS:
        g[f"target_lvis_h{h}"] = g["lvis"].shift(-h)
    return g


def _time_features(df: pd.DataFrame) -> pd.DataFrame:
    local = df["time"].dt.tz_convert(IST)
    hour = local.dt.hour + local.dt.minute / 60
    doy = local.dt.day_of_year
    df["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    df["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    df["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    df["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    df["hour_local"] = hour
    return df


def _spatial_features(df: pd.DataFrame) -> pd.DataFrame:
    """Neighbour visibility at the same time t (no future information)."""
    wide = df.pivot_table(index="time", columns="station", values="lvis")
    wide_d3 = df.pivot_table(index="time", columns="station", values="lvis_d3")
    nb = neighbours()
    regional_fog = (wide < np.log1p(FOG_M)).sum(axis=1) / wide.notna().sum(axis=1).replace(0, np.nan)
    rows = []
    for st, ids in nb.items():
        ids = [i for i in ids if i in wide.columns]
        if st not in wide.columns:
            continue
        sub = pd.DataFrame(index=wide.index)
        if ids:
            sub["nb_lvis_mean"] = wide[ids].mean(axis=1)
            sub["nb_lvis_min"] = wide[ids].min(axis=1)
            sub["nb_lvis_d3_mean"] = wide_d3[[i for i in ids if i in wide_d3.columns]].mean(axis=1)
            sub["nb_count"] = wide[ids].notna().sum(axis=1)
            # Westerly upstream neighbours: fog and moisture in the IGP often advect eastward.
            me = BY_ID[st]
            west = [i for i in ids if BY_ID[i].lon < me.lon]
            sub["nb_west_lvis_mean"] = wide[west].mean(axis=1) if west else np.nan
        else:
            for c in ("nb_lvis_mean", "nb_lvis_min", "nb_lvis_d3_mean", "nb_west_lvis_mean"):
                sub[c] = np.nan
            sub["nb_count"] = 0
        sub["regional_fog_frac"] = regional_fog
        sub["station"] = st
        rows.append(sub.reset_index())
    sp = pd.concat(rows, ignore_index=True)
    return df.merge(sp, on=["station", "time"], how="left")


STATIC_COLS = ["lat", "lon", "elev_m"]


def build_features(hourly: pd.DataFrame) -> pd.DataFrame:
    df = regularise(hourly)
    df = pd.concat([_station_features(g) for _, g in df.groupby("station")], ignore_index=True)
    df = _time_features(df)
    df = _spatial_features(df)
    df["lat"] = df["station"].map(lambda s: BY_ID[s].lat)
    df["lon"] = df["station"].map(lambda s: BY_ID[s].lon)
    df["elev_m"] = df["station"].map(lambda s: BY_ID[s].elev_m)
    df["icao"] = df["station"].map(lambda s: BY_ID[s].icao)
    # Winter label: Nov-Dec belong to that year's winter, Jan-Feb to the previous year's.
    m = df["time"].dt.month
    df["winter"] = df["time"].dt.year.where(m >= 7, df["time"].dt.year - 1)
    return df


FEATURES = (
    ["lvis"] + [f"lvis_lag{k}" for k in LAGS]
    + ["lvis_d1", "lvis_d3", "lvis_min6", "temp_c", "dew_c", "rh", "spread", "spread_d3",
       "temp_d1", "temp_d3", "rh_d3", "slp_hpa", "slp_d3", "wind_spd", "wind_u", "wind_v",
       "wind_spd_mean3", "calm", "cig_m", "fog_wx", "mist_wx", "hrs_since_fog",
       "hour_sin", "hour_cos", "doy_sin", "doy_cos",
       "nb_lvis_mean", "nb_lvis_min", "nb_lvis_d3_mean", "nb_count", "nb_west_lvis_mean",
       "regional_fog_frac"]
    + STATIC_COLS
)
