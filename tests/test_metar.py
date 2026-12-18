import pathlib
import re

import numpy as np
import pandas as pd
import pytest

from kohranet.ingest import isd
from kohranet.ingest.metar import metars_to_hourly, parse_metar

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_parse_typical_indian_fog_metar():
    r = parse_metar("METAR VIDP 010000Z 26004KT 1200 R27/2000 R29L/2000 BR NSC 12/10 Q1018 NOSIG=")
    assert r["icao"] == "VIDP"
    assert r["vis_m"] == 1200
    assert r["wind_dir"] == 270 - 10 and r["wind_spd"] == pytest.approx(2.1)
    assert (r["temp_c"], r["dew_c"]) == (12, 10)
    assert r["slp_hpa"] == 1018
    assert r["wx_code"] == 10.0 and r["cig_m"] == 22000


def test_dense_fog_vertical_visibility_and_negative_temps():
    r = parse_metar("METAR VIAR 150130Z 00000KT 0050 FG VV001 M01/M01 Q1022 BECMG 0800 BR=")
    assert r["vis_m"] == 50  # trend group "0800" must be ignored
    assert r["calm"] == 1 and r["wind_spd"] == 0 and np.isnan(r["wind_dir"])
    assert r["wx_code"] == 45.0
    assert r["cig_m"] == pytest.approx(30, abs=1)
    assert r["temp_c"] == -1 and r["dew_c"] == -1


def test_cavok_and_variable_wind():
    r = parse_metar("METAR VILK 101200Z VRB02KT CAVOK 22/08 Q1013 NOSIG=")
    assert r["vis_m"] == 10000 and np.isnan(r["wind_dir"]) and r["wind_spd"] == pytest.approx(1.0)


def test_metars_to_hourly_schema_and_window():
    reps = pd.DataFrame({
        "obs_time": ["2024-01-01T00:30:00Z", "2024-01-01T01:00:00Z"],
        "raw": ["METAR VIDP 010030Z 26004KT 0800 FG NSC 10/10 Q1018=",
                "METAR VIDP 010100Z 26004KT 0300 FG NSC 10/10 Q1018="],
    })
    out = metars_to_hourly(reps, {"VIDP": "42181099999"})
    assert list(out.columns) == isd.OUTPUT_COLUMNS
    assert out.vis_m.tolist() == [300.0]  # 01:00 report wins for the 01:00 slot


@pytest.mark.parametrize("year,station", [(2024, "42181099999"), (2023, "42369099999"), (2024, "42071099999")])
def test_parser_agrees_with_noaa_isd_decoding(year, station):
    """Our METAR parser vs NOAA's own decoded fields for the same reports."""
    p = ROOT / f"data/raw/{year}/{station}.csv"
    if not p.exists():
        pytest.skip("raw data not downloaded")
    raw = pd.read_csv(p, dtype=str, usecols=["DATE", "REPORT_TYPE", "VIS", "TMP", "DEW", "WND", "MA1", "REM"])
    raw = raw[raw.REPORT_TYPE.eq("FM-15") & raw.REM.str.contains("METAR", na=False)]
    raw["metar"] = raw.REM.str.extract(r"(METAR .*?=)", expand=False)
    raw = raw.dropna(subset=["metar"]).sample(min(3000, len(raw)), random_state=0)
    ours = pd.DataFrame([parse_metar(m) for m in raw.metar], index=raw.index)
    ref_vis = isd.parse_vis(raw.VIS)
    ref_t = isd.parse_temp(raw.TMP)
    ref_spd = isd.parse_wind(raw.WND)["wind_spd"]

    def agree(a, b, tol):
        m = a.notna() & b.notna()
        return float((abs(a[m] - b[m]) <= tol).mean()), int(m.sum())

    vis_ok, n = agree(ours.vis_m, ref_vis, 1)
    t_ok, _ = agree(ours.temp_c, ref_t, 0.6)  # METAR temps are whole degrees
    spd_ok, _ = agree(ours.wind_spd, ref_spd, 0.6)
    assert n > 1000
    assert vis_ok > 0.99, vis_ok
    assert t_ok > 0.99, t_ok
    assert spd_ok > 0.98, spd_ok


def test_awc_record_normalisation():
    from kohranet.ingest.live import awc_records_to_reports
    recs = [
        {"icaoId": "VIDP", "obsTime": 1704067200, "rawOb": "VIDP 010000Z 26004KT 0400 FG NSC 10/10 Q1018 NOSIG"},
        {"icaoId": "VILK", "reportTime": "2024-01-01T00:00:00.000Z", "rawOb": "METAR VILK 010000Z 00000KT 0100 FG VV001 09/09 Q1019"},
        {"icaoId": "VIAR"},  # no time, no report -> dropped
    ]
    rep = awc_records_to_reports(recs)
    assert len(rep) == 2
    assert rep.raw.str.startswith("METAR").all()
    out = metars_to_hourly(rep, {"VIDP": "42181099999", "VILK": "42369099999"})
    assert sorted(out.vis_m.tolist()) == [100.0, 400.0]
    assert (out.time == pd.Timestamp("2024-01-01T00:00Z")).all()
