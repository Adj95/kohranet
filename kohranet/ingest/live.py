"""Fetch the latest METARs for the KohraNet stations from NOAA's Aviation Weather Center."""
from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from kohranet.ingest.metar import metars_to_hourly
from kohranet.stations import STATIONS

AWC_URL = "https://aviationweather.gov/api/data/metar"
USER_AGENT = "KohraNet/0.1 (fog nowcast research)"


def awc_records_to_reports(records: list[dict]) -> pd.DataFrame:
    """Normalise AWC JSON records to columns obs_time (UTC) and raw."""
    rows = []
    for r in records:
        raw = r.get("rawOb")
        t = r.get("obsTime")
        if t is not None:
            ts = pd.to_datetime(int(t), unit="s", utc=True)
        elif r.get("reportTime"):
            ts = pd.to_datetime(r["reportTime"], utc=True)
        else:
            continue
        if raw:
            rows.append({"obs_time": ts, "raw": raw if raw.startswith(("METAR", "SPECI")) else f"METAR {raw}"})
    return pd.DataFrame(rows, columns=["obs_time", "raw"])


def fetch_awc(hours: int = 30, timeout: int = 20) -> list[dict]:
    ids = ",".join(s.icao for s in STATIONS)
    url = f"{AWC_URL}?{urllib.parse.urlencode({'ids': ids, 'hours': hours, 'format': 'json'})}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = None
    for attempt in range(4):  # the AWC API sometimes drops the connection mid-body
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
            return json.loads(body) if body.strip() else []
        except (http.client.IncompleteRead, urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def latest_hourly(hours: int = 30) -> pd.DataFrame:
    icao_map = {s.icao: s.isd_id for s in STATIONS}
    return metars_to_hourly(awc_records_to_reports(fetch_awc(hours)), icao_map)
