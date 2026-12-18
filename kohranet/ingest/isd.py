"""Parse NOAA Integrated Surface Database (ISD / "Global Hourly") CSV files.

Source: AWS Open Data registry, bucket ``noaa-global-hourly-pds``
(one CSV per station per year: ``s3://noaa-global-hourly-pds/<year>/<station>.csv``).

The ISD mandatory fields are packed strings, e.g. ``VIS = "001200,1,9,9"``.
Field layouts follow the ISD Format Document (NOAA NCEI, "Federal Climate
Complex Data Documentation for Integrated Surface Data").

Output: one tidy row per station per UTC hour, using the latest valid report
in the window (H-35min, H]. Using only reports at or before H means a row
never contains information from after its timestamp (no look-ahead leakage).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ISD quality codes: 2/3 = suspect/erroneous, 6/7 = suspect/erroneous (data
# source flagged). Everything else (0,1,4,5,9,A,C,I,M,P,R,U) is usable.
BAD_QC = {"2", "3", "6", "7"}

VIS_MISSING = 999999
VIS_CAP_M = 10000  # METAR "9999" means >= 10 km; cap so stations are comparable
TMP_MISSING = 9999
WND_DIR_MISSING = 999
WND_SPD_MISSING = 9999
SLP_MISSING = 99999
CIG_MISSING = 99999
CIG_UNLIMITED = 22000

# Preference order when several reports fall into the same hour window.
REPORT_PRIORITY = {"FM-15": 0, "FM-16": 1, "FM-12": 2}
# The live feed (aviationweather.gov) only carries METAR/SPECI. Training on the
# same report types avoids train/serve skew (SYNOP-only hours would otherwise
# appear in training but never in production).
METAR_TYPES = ("FM-15", "FM-16")

WINDOW = pd.Timedelta(minutes=35)

OUTPUT_COLUMNS = [
    "station", "time", "vis_m", "temp_c", "dew_c", "rh", "wind_dir",
    "wind_spd", "calm", "slp_hpa", "cig_m", "wx_code", "report_type",
]


def _split(series: pd.Series, n: int) -> pd.DataFrame:
    parts = series.fillna("").astype(str).str.split(",", expand=True)
    for i in range(n):
        if i not in parts.columns:
            parts[i] = ""
    return parts[list(range(n))]


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def parse_vis(series: pd.Series) -> pd.Series:
    """Visibility in metres, NaN when missing or failed QC, capped at 10 km."""
    p = _split(series, 4)
    dist = _num(p[0])
    bad = (dist == VIS_MISSING) | p[1].isin(BAD_QC) | dist.isna() | (dist < 0)
    return dist.where(~bad).clip(upper=VIS_CAP_M).astype("float64")


def parse_temp(series: pd.Series) -> pd.Series:
    """Air or dew-point temperature in deg C (ISD stores tenths, signed)."""
    p = _split(series, 2)
    raw = _num(p[0].str.replace("+", "", regex=False))
    bad = (raw.abs() == TMP_MISSING) | p[1].isin(BAD_QC) | raw.isna()
    return (raw / 10.0).where(~bad).astype("float64")


def parse_wind(series: pd.Series) -> pd.DataFrame:
    """Wind direction (deg), speed (m/s) and a calm flag."""
    p = _split(series, 5)
    direction = _num(p[0])
    speed = _num(p[3])
    calm = p[2].eq("C")
    dir_bad = (direction == WND_DIR_MISSING) | p[1].isin(BAD_QC) | direction.isna()
    spd_bad = (speed == WND_SPD_MISSING) | p[4].isin(BAD_QC) | speed.isna()
    out = pd.DataFrame({
        "wind_dir": direction.where(~dir_bad),
        "wind_spd": (speed / 10.0).where(~spd_bad),
        "calm": calm.astype("int8"),
    })
    # A calm report has speed 0 and no meaningful direction.
    out.loc[calm, "wind_spd"] = 0.0
    out.loc[calm, "wind_dir"] = np.nan
    return out


def parse_pressure(series: pd.Series) -> pd.Series:
    p = _split(series, 2)
    raw = _num(p[0])
    bad = (raw == SLP_MISSING) | p[1].isin(BAD_QC) | raw.isna()
    return (raw / 10.0).where(~bad).astype("float64")


def parse_altimeter(series: pd.Series) -> pd.Series:
    """QNH altimeter setting (hPa) from the MA1 group, e.g. "10180,1,99999,9"."""
    p = _split(series, 4)
    raw = _num(p[0])
    bad = (raw == SLP_MISSING) | p[1].isin(BAD_QC) | raw.isna()
    return (raw / 10.0).where(~bad).astype("float64")


def parse_ceiling(series: pd.Series) -> pd.Series:
    """Cloud ceiling height in metres; 22000 means unlimited (no ceiling)."""
    p = _split(series, 4)
    raw = _num(p[0])
    bad = (raw == CIG_MISSING) | p[1].isin(BAD_QC) | raw.isna()
    return raw.where(~bad).astype("float64")


def parse_wx(series: pd.Series) -> pd.Series:
    """WMO present-weather code from the MW1 group (e.g. 45 = fog), or NaN."""
    p = _split(series, 2)
    return _num(p[0]).astype("float64")


def relative_humidity(temp_c: pd.Series, dew_c: pd.Series) -> pd.Series:
    """RH (%) from temperature and dew point using the Magnus formula."""
    a, b = 17.625, 243.04
    gamma_d = a * dew_c / (b + dew_c)
    gamma_t = a * temp_c / (b + temp_c)
    rh = 100.0 * np.exp(gamma_d - gamma_t)
    return rh.clip(upper=100.0)


def parse_isd_frame(raw: pd.DataFrame, report_types=METAR_TYPES) -> pd.DataFrame:
    """Turn a raw ISD CSV frame into tidy hourly rows."""
    if raw.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    df = pd.DataFrame({
        "station": raw["STATION"].astype(str).str.zfill(11),
        "obs_time": pd.to_datetime(raw["DATE"], utc=True, errors="coerce"),
        "report_type": raw["REPORT_TYPE"].astype(str).str.strip(),
    })
    df["vis_m"] = parse_vis(raw["VIS"])
    df["temp_c"] = parse_temp(raw["TMP"])
    df["dew_c"] = parse_temp(raw["DEW"])
    df = pd.concat([df, parse_wind(raw["WND"])], axis=1)
    # METARs carry QNH (MA1), SYNOPs carry sea-level pressure (SLP). Both are
    # reduced to sea level; prefer QNH and fall back to SLP.
    slp = parse_pressure(raw["SLP"]) if "SLP" in raw else pd.Series(np.nan, index=raw.index)
    qnh = parse_altimeter(raw["MA1"]) if "MA1" in raw else pd.Series(np.nan, index=raw.index)
    df["slp_hpa"] = qnh.fillna(slp)
    df["cig_m"] = parse_ceiling(raw["CIG"]) if "CIG" in raw else np.nan
    df["wx_code"] = parse_wx(raw["MW1"]) if "MW1" in raw else np.nan

    df = df[df["report_type"].isin(report_types)]
    df = df.dropna(subset=["obs_time"])
    # Dew point cannot exceed temperature; treat such pairs as bad dew point.
    df.loc[df["dew_c"] > df["temp_c"] + 0.5, "dew_c"] = np.nan

    # Label each report with the hour it serves: the first top-of-hour at or
    # after the report time. Keep it only if it is within WINDOW of that hour.
    df["time"] = df["obs_time"].dt.ceil("h")
    lag = df["time"] - df["obs_time"]
    df = df[lag < WINDOW].copy()
    df["lag"] = lag[lag < WINDOW]
    df["prio"] = df["report_type"].map(REPORT_PRIORITY)
    # A report without visibility is useless as a label source.
    df["has_vis"] = df["vis_m"].notna().astype(int)

    df = df.sort_values(["station", "time", "has_vis", "prio", "lag"],
                        ascending=[True, True, False, True, True])
    hourly = df.drop_duplicates(["station", "time"], keep="first").copy()
    hourly["rh"] = relative_humidity(hourly["temp_c"], hourly["dew_c"])
    return hourly[OUTPUT_COLUMNS].reset_index(drop=True)


def read_isd_csv(path, report_types=METAR_TYPES) -> pd.DataFrame:
    usecols = lambda c: c in {"STATION", "DATE", "REPORT_TYPE", "VIS", "TMP",
                              "DEW", "WND", "SLP", "MA1", "CIG", "MW1"}
    raw = pd.read_csv(path, usecols=usecols, dtype=str, low_memory=False)
    return parse_isd_frame(raw, report_types)
