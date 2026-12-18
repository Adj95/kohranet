"""Parse raw METAR reports (live feed) into the same tidy schema as the ISD parser.

Live source: NOAA Aviation Weather Center data API,
``https://aviationweather.gov/api/data/metar?ids=VIDP,...&hours=30&format=json``.
We parse the raw report text (``rawOb``) ourselves because India reports
visibility in metres, while the API's decoded ``visib`` field is in statute
miles and loses the precision that matters for fog.

The parser is validated against NOAA's own decoding of the same reports in
the ISD archive (see tests/test_metar.py).
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from kohranet.ingest.isd import OUTPUT_COLUMNS, VIS_CAP_M, WINDOW, relative_humidity

KT_TO_MS = 0.514444
FT_TO_M = 0.3048
NO_CEILING_M = 22000.0

_WIND = re.compile(r"^(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?(KT|MPS)$")
_VIS = re.compile(r"^(\d{4})(NDV)?$")
_TEMP = re.compile(r"^(M?\d{2})/(M?\d{2})?$")
_QNH = re.compile(r"^Q(\d{4})$")
_ALT = re.compile(r"^A(\d{4})$")
_CLOUD = re.compile(r"^(FEW|SCT|BKN|OVC|VV)(\d{3}|///)")
_WX = re.compile(r"^(\+|-|VC)?(MI|BC|PR|DR|BL|SH|TS|FZ)?((?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS)+)$")
_TREND = {"RMK", "NOSIG", "TEMPO", "BECMG"}

# Map the dominant obscuration to a WMO present-weather code (as in ISD MW1).
_WX_CODES = [("FG", 45.0), ("BR", 10.0), ("HZ", 5.0), ("FU", 4.0), ("DU", 6.0)]


def _t(s: str) -> float:
    return -float(s[1:]) if s.startswith("M") else float(s)


def parse_metar(text: str) -> dict:
    """Return vis_m, temp_c, dew_c, wind_dir, wind_spd, calm, slp_hpa, cig_m, wx_code."""
    out = {"vis_m": np.nan, "temp_c": np.nan, "dew_c": np.nan, "wind_dir": np.nan,
           "wind_spd": np.nan, "calm": 0, "slp_hpa": np.nan, "cig_m": np.nan, "wx_code": np.nan,
           "icao": None}
    if not isinstance(text, str):
        return out
    toks = text.replace("=", " ").split()
    # Skip leading report type ("METAR"/"SPECI") and modifiers
    i = 0
    while i < len(toks) and toks[i] in {"METAR", "SPECI", "COR", "AUTO"}:
        i += 1
    if i < len(toks) and re.fullmatch(r"[A-Z]{4}", toks[i]):
        out["icao"] = toks[i]
        i += 1
    ceiling = None
    saw_cloud_info = False
    for tok in toks[i:]:
        if tok in _TREND:
            break  # trend/remark groups describe the future or extras, not the observation
        if tok in {"COR", "AUTO"} or re.fullmatch(r"\d{6}Z", tok) or tok.startswith("R") and "/" in tok and not _TEMP.match(tok):
            continue
        if (m := _WIND.match(tok)):
            spd = float(m.group(2)) * (KT_TO_MS if m.group(3) == "KT" else 1.0)
            out["wind_spd"] = round(spd, 1)
            if spd == 0:
                out["calm"] = 1
            elif m.group(1) != "VRB":
                out["wind_dir"] = float(m.group(1))
            continue
        if tok == "CAVOK":
            out["vis_m"] = float(VIS_CAP_M)
            saw_cloud_info = True
            continue
        if np.isnan(out["vis_m"]) and (m := _VIS.match(tok)):
            v = float(m.group(1))
            out["vis_m"] = float(VIS_CAP_M) if v >= 9999 else v
            continue
        if (m := _TEMP.match(tok)):
            out["temp_c"] = _t(m.group(1))
            if m.group(2):
                out["dew_c"] = _t(m.group(2))
            continue
        if (m := _QNH.match(tok)):
            out["slp_hpa"] = float(m.group(1))
            continue
        if (m := _ALT.match(tok)):
            out["slp_hpa"] = round(float(m.group(1)) / 100 * 33.8639, 1)
            continue
        if tok in {"NSC", "SKC", "CLR", "NCD"}:
            saw_cloud_info = True
            continue
        if (m := _CLOUD.match(tok)):
            saw_cloud_info = True
            if m.group(1) in {"BKN", "OVC", "VV"} and m.group(2) != "///":
                h = float(m.group(2)) * 100 * FT_TO_M
                ceiling = h if ceiling is None else min(ceiling, h)
            continue
        if (m := _WX.match(tok)) and np.isnan(out["wx_code"]):
            for code, val in _WX_CODES:
                if code in m.group(3):
                    out["wx_code"] = val
                    break
    if ceiling is not None:
        out["cig_m"] = round(ceiling)
    elif saw_cloud_info:
        out["cig_m"] = NO_CEILING_M
    return out


def metars_to_hourly(reports: pd.DataFrame, icao_to_station: dict[str, str]) -> pd.DataFrame:
    """reports: columns ``obs_time`` (UTC) and ``raw`` (METAR text). Same hourly rule as ISD."""
    if reports.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    parsed = pd.DataFrame([parse_metar(r) for r in reports["raw"]], index=reports.index)
    df = pd.concat([reports[["obs_time"]].reset_index(drop=True), parsed.reset_index(drop=True)], axis=1)
    df["obs_time"] = pd.to_datetime(df["obs_time"], utc=True)
    df = df[df["icao"].isin(icao_to_station)].copy()
    df["station"] = df["icao"].map(icao_to_station)
    df["report_type"] = "FM-15"
    df.loc[df["dew_c"] > df["temp_c"] + 0.5, "dew_c"] = np.nan
    df["time"] = df["obs_time"].dt.ceil("h")
    df["lag"] = df["time"] - df["obs_time"]
    df = df[df["lag"] < WINDOW]
    df["has_vis"] = df["vis_m"].notna().astype(int)
    df = df.sort_values(["station", "time", "has_vis", "lag"], ascending=[True, True, False, True])
    hourly = df.drop_duplicates(["station", "time"], keep="first").copy()
    hourly["rh"] = relative_humidity(hourly["temp_c"], hourly["dew_c"])
    return hourly[OUTPUT_COLUMNS].reset_index(drop=True)
