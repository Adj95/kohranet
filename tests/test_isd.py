import numpy as np
import pandas as pd
import pytest

from kohranet.ingest import isd


def _raw(rows):
    cols = ["STATION", "DATE", "REPORT_TYPE", "VIS", "TMP", "DEW", "WND", "SLP", "CIG", "MW1"]
    return pd.DataFrame(rows, columns=cols)


def row(date, vis="001200,1,9,9", rt="FM-15", tmp="+0120,1", dew="+0100,1",
        wnd="260,1,N,0021,1", slp="99999,9", cig="22000,1,9,N", mw1="10,1"):
    return ["42181099999", date, rt, vis, tmp, dew, wnd, slp, cig, mw1]


def test_parse_vis_missing_qc_and_cap():
    s = pd.Series(["001200,1,9,9", "999999,9,9,9", "000500,3,9,9", "016000,1,9,9", None])
    out = isd.parse_vis(s)
    assert out.iloc[0] == 1200
    assert np.isnan(out.iloc[1])  # missing sentinel
    assert np.isnan(out.iloc[2])  # QC code 3 = erroneous
    assert out.iloc[3] == 10000   # capped
    assert np.isnan(out.iloc[4])


def test_parse_temp_sign_and_missing():
    out = isd.parse_temp(pd.Series(["+0122,1", "-0035,1", "+9999,9", "+0100,2"]))
    assert out.iloc[0] == pytest.approx(12.2)
    assert out.iloc[1] == pytest.approx(-3.5)
    assert np.isnan(out.iloc[2])
    assert np.isnan(out.iloc[3])


def test_parse_wind_calm_and_missing():
    out = isd.parse_wind(pd.Series(["270,1,N,0021,1", "999,9,C,0000,1", "999,9,9,9999,9"]))
    assert out.loc[0, "wind_dir"] == 270 and out.loc[0, "wind_spd"] == pytest.approx(2.1)
    assert out.loc[1, "calm"] == 1 and out.loc[1, "wind_spd"] == 0 and np.isnan(out.loc[1, "wind_dir"])
    assert np.isnan(out.loc[2, "wind_spd"])


def test_rh_saturated_and_dry():
    rh = isd.relative_humidity(pd.Series([10.0, 20.0]), pd.Series([10.0, 0.0]))
    assert rh.iloc[0] == pytest.approx(100.0)
    assert 20 < rh.iloc[1] < 30  # ~26% at 20C / 0C dew point


def test_hourly_uses_latest_report_at_or_before_hour_no_lookahead():
    raw = _raw([
        row("2024-01-01T00:30:00", vis="000800,1,9,9"),   # serves 01:00 (lag 30m)
        row("2024-01-01T01:00:00", vis="000300,1,9,9"),   # serves 01:00 (lag 0) -> wins
        row("2024-01-01T01:30:00", vis="000100,1,9,9"),   # serves 02:00, never 01:00
    ])
    out = isd.parse_isd_frame(raw)
    h1 = out[out.time == pd.Timestamp("2024-01-01T01:00:00Z")]
    assert h1.vis_m.item() == 300
    h2 = out[out.time == pd.Timestamp("2024-01-01T02:00:00Z")]
    assert h2.vis_m.item() == 100


def test_hourly_prefers_metar_and_rows_with_visibility():
    raw = _raw([
        row("2024-01-01T03:00:00", vis="000700,1,9,9", rt="FM-12"),
        row("2024-01-01T03:00:00", vis="999999,9,9,9", rt="FM-15"),  # METAR but no vis
        row("2024-01-01T06:00:00", vis="000900,1,9,9", rt="FM-12"),
        row("2024-01-01T06:00:00", vis="000400,1,9,9", rt="FM-15"),
    ])
    out = isd.parse_isd_frame(raw, report_types=("FM-15", "FM-16", "FM-12")).set_index("time")
    assert out.loc[pd.Timestamp("2024-01-01T03:00:00Z"), "vis_m"] == 700
    assert out.loc[pd.Timestamp("2024-01-01T06:00:00Z"), "vis_m"] == 400
    assert out.loc[pd.Timestamp("2024-01-01T06:00:00Z"), "report_type"] == "FM-15"


def test_default_is_metar_only_to_match_live_feed():
    raw = _raw([row("2024-01-01T03:00:00", rt="FM-12"), row("2024-01-01T04:00:00", rt="FM-15")])
    out = isd.parse_isd_frame(raw)
    assert out.report_type.tolist() == ["FM-15"]


def test_reports_far_from_hour_dropped_and_other_types_ignored():
    raw = _raw([
        row("2024-01-01T04:10:00"),           # 50 min before 05:00 -> dropped
        row("2024-01-01T07:00:00", rt="SOD"),  # unsupported type
    ])
    assert isd.parse_isd_frame(raw).empty


def test_pressure_prefers_metar_qnh_then_synop_slp():
    raw = _raw([row("2024-01-01T00:00:00", slp="10194,1")])
    raw["MA1"] = ["10180,1,99999,9"]
    assert isd.parse_isd_frame(raw).slp_hpa.item() == pytest.approx(1018.0)
    raw["MA1"] = [None]
    assert isd.parse_isd_frame(raw).slp_hpa.item() == pytest.approx(1019.4)


def test_dew_above_temp_is_rejected():
    out = isd.parse_isd_frame(_raw([row("2024-01-01T00:00:00", tmp="+0050,1", dew="+0100,1")]))
    assert np.isnan(out.dew_c.item()) and np.isnan(out.rh.item())


def test_one_row_per_station_hour_on_real_file_sample():
    import pathlib
    p = pathlib.Path(__file__).parent.parent / "data/raw/2024/42181099999.csv"
    if not p.exists():
        pytest.skip("raw data not downloaded")
    out = isd.read_isd_csv(p)
    assert not out.duplicated(["station", "time"]).any()
    assert out.vis_m.between(0, 10000).all() or out.vis_m.isna().any()
    assert out.time.dt.minute.eq(0).all()
    # Delhi 2024: expect most hours of the year present
    assert len(out) > 8000
