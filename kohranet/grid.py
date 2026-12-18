"""Turn station forecasts into a regional fog map and corridor risks.

Interpolation is inverse-distance weighting (IDW) with a hard radius: grid
cells farther than MAX_KM from every station are left empty rather than
filled with a guess. Each cell also carries the distance to its nearest
station so the map can show where the estimate is weaker.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from kohranet.features import haversine_km

# Indo-Gangetic Plain bounding box (Punjab to West Bengal), padded so the 250 km station radius is not clipped.
LAT_MIN, LAT_MAX = 21.0, 33.5
LON_MIN, LON_MAX = 72.5, 90.5
STEP_DEG = 0.25
MAX_KM = 250.0
IDW_POWER = 2.0


@dataclass(frozen=True)
class Grid:
    lats: np.ndarray  # (ny,)
    lons: np.ndarray  # (nx,)

    @property
    def shape(self):
        return (len(self.lats), len(self.lons))


def make_grid(step: float = STEP_DEG) -> Grid:
    lats = np.round(np.arange(LAT_MIN, LAT_MAX + 1e-9, step), 4)
    lons = np.round(np.arange(LON_MIN, LON_MAX + 1e-9, step), 4)
    return Grid(lats, lons)


def idw(grid: Grid, st_lat, st_lon, values, max_km=MAX_KM, power=IDW_POWER):
    """Return (field, nearest_km) arrays of grid.shape. NaN where no station within max_km."""
    st_lat, st_lon, values = map(np.asarray, (st_lat, st_lon, values))
    ok = ~np.isnan(values)
    st_lat, st_lon, values = st_lat[ok], st_lon[ok], values[ok]
    LA, LO = np.meshgrid(grid.lats, grid.lons, indexing="ij")
    if len(values) == 0:
        nan = np.full(grid.shape, np.nan)
        return nan, nan.copy()
    d = haversine_km(LA[..., None], LO[..., None], st_lat[None, None, :], st_lon[None, None, :])
    nearest = d.min(axis=-1)
    w = 1.0 / np.maximum(d, 1.0) ** power
    w = np.where(d <= max_km, w, 0.0)
    wsum = w.sum(axis=-1)
    field = np.where(wsum > 0, (w * values).sum(axis=-1) / np.where(wsum > 0, wsum, 1), np.nan)
    return field, nearest


def sample_path(waypoints, every_km: float = 10.0) -> np.ndarray:
    """Densify a polyline of (lat, lon) waypoints to points ~every_km apart."""
    pts = [waypoints[0]]
    for (a_lat, a_lon), (b_lat, b_lon) in zip(waypoints[:-1], waypoints[1:]):
        dist = float(haversine_km(a_lat, a_lon, b_lat, b_lon))
        n = max(1, int(np.ceil(dist / every_km)))
        for i in range(1, n + 1):
            f = i / n
            pts.append((a_lat + f * (b_lat - a_lat), a_lon + f * (b_lon - a_lon)))
    return np.array(pts)


def lookup(grid: Grid, field: np.ndarray, lat, lon):
    """Nearest-cell value for each (lat, lon)."""
    iy = np.clip(np.rint((np.asarray(lat) - grid.lats[0]) / (grid.lats[1] - grid.lats[0])), 0, len(grid.lats) - 1).astype(int)
    ix = np.clip(np.rint((np.asarray(lon) - grid.lons[0]) / (grid.lons[1] - grid.lons[0])), 0, len(grid.lons) - 1).astype(int)
    return field[iy, ix]


def corridor_risk(grid: Grid, fields: dict[str, np.ndarray], waypoints, names=None) -> dict:
    """Summarise fog risk along a route: worst point, share of route in fog, and where."""
    pts = sample_path(waypoints)
    p_fog = lookup(grid, fields["p_fog"], pts[:, 0], pts[:, 1])
    p_dense = lookup(grid, fields["p_dense"], pts[:, 0], pts[:, 1])
    vis = lookup(grid, fields["vis_m"], pts[:, 0], pts[:, 1])
    covered = ~np.isnan(p_fog)
    if not covered.any():
        return {"coverage": 0.0}
    i = int(np.nanargmax(p_dense)) if np.isfinite(p_dense).any() else int(np.nanargmax(p_fog))
    out = {
        "coverage": float(covered.mean()),
        "max_p_fog": float(np.nanmax(p_fog)),
        "max_p_dense": float(np.nanmax(p_dense)),
        "min_vis_m": float(np.nanmin(vis)),
        "share_fog": float(np.nanmean(p_fog >= 0.5)),
        "share_dense": float(np.nanmean(p_dense >= 0.5)),
        "worst_point": [float(pts[i, 0]), float(pts[i, 1])],
    }
    if names:
        # Nearest named waypoint to the worst point, for human-readable advisories.
        wp = np.array(waypoints)
        j = int(np.argmin(haversine_km(pts[i, 0], pts[i, 1], wp[:, 0], wp[:, 1])))
        out["worst_near"] = names[j]
    return out


def fields_from_station_forecast(grid: Grid, fc: pd.DataFrame) -> dict[str, np.ndarray]:
    """fc: one row per station with lat, lon, p_fog, p_dense, lvis."""
    p_fog, nearest = idw(grid, fc.lat, fc.lon, fc.p_fog)
    p_dense, _ = idw(grid, fc.lat, fc.lon, fc.p_dense)
    lvis, _ = idw(grid, fc.lat, fc.lon, fc.lvis)  # interpolate in log space
    return {"p_fog": p_fog, "p_dense": p_dense, "vis_m": np.expm1(lvis), "nearest_km": nearest}
