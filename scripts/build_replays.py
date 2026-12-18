"""Precompute demo replays of past fog nights (what KohraNet would have published, hour by hour).

Usage: python scripts/build_replays.py [--agents]   (--agents needs AWS credentials with Bedrock access)
"""
import json
import pathlib
import sys

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from kohranet import model as M, replay  # noqa: E402

EVENTS = [
    {"id": "fog-2024-01-16", "title": "16-17 Jan 2024: fog sweeps the plains overnight",
     "start": "2024-01-16T06:00Z", "end": "2024-01-17T06:00Z"},
]

OUT = pathlib.Path("data/replay")
hourly = pd.read_parquet("data/processed/hourly.parquet")
models = M.load(pathlib.Path("models"))
bulletin_fn = None
if "--agents" in sys.argv:
    from kohranet.agents import generate_bulletin
    bulletin_fn = generate_bulletin

index = {"events": []}
for ev in EVENTS:
    meta = replay.build_replay(hourly, models, ev["start"], ev["end"], OUT / ev["id"], ev["id"], ev["title"], bulletin_fn)
    index["events"].append(meta)
    print(ev["id"], len(meta["frames"]), "frames")
(OUT / "index.json").write_text(json.dumps(index, indent=1))
