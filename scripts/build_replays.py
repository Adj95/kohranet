"""Precompute demo replays of past fog nights (what KohraNet would have published, hour by hour).

Usage: python scripts/build_replays.py [--agents]   (--agents needs AWS credentials with Bedrock access)
"""
import json
import pathlib
import sys

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from kohranet import model as M, replay  # noqa: E402

# Only nights from the held-out test winters (2023-24, 2024-25): the model never trained on them.
# Picked by how many airports saw dense fog (< 200 m) that night, not by how well the model did.
EVENTS = [
    {"id": "fog-2024-01-16", "title": "16-17 Jan 2024: fog sweeps the plains overnight",
     "start": "2024-01-16T06:00Z", "end": "2024-01-17T06:00Z"},
    {"id": "fog-2023-12-28", "title": "28-29 Dec 2023: dense fog at 10 airports",
     "start": "2023-12-28T06:00Z", "end": "2023-12-29T06:00Z"},
    {"id": "fog-2024-01-24", "title": "24-25 Jan 2024: clear evening, dense fog by night",
     "start": "2024-01-24T06:00Z", "end": "2024-01-25T06:00Z"},
    {"id": "fog-2025-01-02", "title": "2-3 Jan 2025: worst night of the 2024-25 winter",
     "start": "2025-01-02T06:00Z", "end": "2025-01-03T06:00Z"},
    {"id": "fog-2025-01-04", "title": "4-5 Jan 2025: fog returns over the east",
     "start": "2025-01-04T06:00Z", "end": "2025-01-05T06:00Z"},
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
    meta["score"] = replay.score_event(OUT / ev["id"], meta["frames"])
    print(ev["id"], len(meta["frames"]), "frames", meta["score"])
(OUT / "index.json").write_text(json.dumps(index, indent=1))
