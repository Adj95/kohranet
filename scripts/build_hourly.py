"""Parse all downloaded ISD files into one hourly parquet and print a data-density report."""
import pathlib
import sys

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from kohranet.ingest.isd import read_isd_csv  # noqa: E402
from kohranet.stations import BY_ID  # noqa: E402

RAW = pathlib.Path("data/raw")
OUT = pathlib.Path("data/processed/hourly.parquet")

frames = []
for f in sorted(RAW.glob("*/*.csv")):
    if f.stem not in BY_ID or f.stat().st_size == 0:
        continue
    frames.append(read_isd_csv(f))
df = pd.concat(frames, ignore_index=True)
df = df.drop_duplicates(["station", "time"]).sort_values(["station", "time"]).reset_index(drop=True)
df["icao"] = df.station.map(lambda s: BY_ID[s].icao)
df.to_parquet(OUT, index=False)

# Density in fog season (Dec, Jan) per winter: share of hours with a valid visibility.
w = df[df.time.dt.month.isin([12, 1])].copy()
w["winter"] = w.time.dt.year.where(w.time.dt.month == 12, w.time.dt.year - 1)
cnt = w.dropna(subset=["vis_m"]).groupby(["icao", "winter"]).size().unstack()
print("Share of Dec+Jan hours with valid visibility (1.0 = every hour):")
print((cnt / (62 * 24)).round(2).to_string())
fog = w.dropna(subset=["vis_m"]).assign(dense=lambda d: d.vis_m < 200, fog=lambda d: d.vis_m < 1000)
print("\nFog hours (vis<1000 m) and dense fog hours (vis<200 m), Dec+Jan all winters:")
print(fog.groupby("icao")[["fog", "dense"]].sum().astype(int).to_string())
print("rows", len(df))
