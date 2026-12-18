"""Build the model feature table from hourly observations and run sanity checks."""
import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from kohranet import features as F  # noqa: E402

hourly = pd.read_parquet("data/processed/hourly.parquet")
df = F.build_features(hourly)
df = df[df.time.dt.month.isin(F.FOG_SEASON_MONTHS)].reset_index(drop=True)
df.to_parquet("data/processed/features.parquet", index=False)

print("rows:", len(df), "winters:", sorted(df.winter.unique()))
print("rows with h1 target:", int(df.target_lvis_h1.notna().sum()))
nulls = df[F.FEATURES].isna().mean().sort_values(ascending=False)
print("null share (top 10):\n", nulls.head(10).round(3).to_string())
# Sanity: physical ranges
assert df.rh.dropna().between(0, 100).all()
assert df.vis_m.dropna().between(0, 10000).all()
assert df.temp_c.dropna().between(-15, 45).all(), df.temp_c.describe()
assert df.slp_hpa.dropna().between(970, 1050).all(), df.slp_hpa.describe()
assert df.regional_fog_frac.dropna().between(0, 1).all()
assert not df.duplicated(["station", "time"]).any()
print("sanity checks passed")
