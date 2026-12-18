"""Historical replays: run the production nowcast hour by hour over a past fog event.

Each replay frame is exactly what the live system would have published at that
hour (only data up to that hour is used), plus the visibility that was actually
observed later, so the demo can show forecast vs. reality side by side.
"""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from kohranet import advisory as A
from kohranet import nowcast as N
from kohranet.stations import BY_ID


def _verification(hourly: pd.DataFrame, snap: dict) -> None:
    obs = hourly.set_index(["station", "time"])["vis_m"]
    icao_to_id = {v.icao: k for k, v in BY_ID.items()}
    for s in snap["stations"]:
        sid = icao_to_id[s["icao"]]
        for f in s["forecast"].values():
            t = pd.Timestamp(f["valid_time"])
            v = obs.get((sid, t))
            f["observed_vis_m"] = None if v is None or pd.isna(v) else float(v)


def records_from_isd_rem(raw_csv_paths, start, end) -> list[dict]:
    """Rebuild AWC-style METAR records from the METAR text NOAA keeps in ISD REM fields.

    Lets the live code path (raw METAR text -> parser -> nowcast) be exercised on real past reports.
    """
    recs = []
    for p in raw_csv_paths:
        df = pd.read_csv(p, dtype=str, usecols=["DATE", "REPORT_TYPE", "REM"])
        df = df[df.REPORT_TYPE.isin(["FM-15", "FM-16"])]
        df["t"] = pd.to_datetime(df.DATE, utc=True)
        df = df[(df.t > pd.Timestamp(start)) & (df.t <= pd.Timestamp(end))]
        txt = df.REM.str.extract(r"((?:METAR|SPECI) .*?=)", expand=False)
        for t, m in zip(df.t, txt):
            if isinstance(m, str):
                recs.append({"obsTime": int(t.timestamp()), "rawOb": m.removeprefix("METAR ").removeprefix("SPECI ")})
    return recs


def build_replay(hourly: pd.DataFrame, models, start, end, outdir: pathlib.Path, event_id: str,
                 title: str, bulletin_fn=None) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    frames = []
    for at in pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="h"):
        window = hourly[(hourly.time > at - pd.Timedelta(hours=30)) & (hourly.time <= at)]
        snap = N.build_snapshot(window, models, at)
        snap["source"] = f"replay:{event_id}"
        _verification(hourly, snap)
        t = at.strftime("%Y%m%dT%H")
        (outdir / f"{t}.json").write_text(json.dumps(snap, ensure_ascii=False))
        if bulletin_fn is None:
            rules = A.rule_based_bulletin(snap)
            bulletin = {"issued_at": snap["issued_at"],
                        "sectors": {k: {"items": v, "source": "rules"} for k, v in rules["sectors"].items()}}
        else:
            bulletin = bulletin_fn(snap)
        (outdir / f"bulletin_{t}.json").write_text(json.dumps(bulletin, ensure_ascii=False))
        frames.append(t)
    meta = {"id": event_id, "title": title, "frames": frames}
    (outdir / "index.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    return meta
