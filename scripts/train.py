"""Train all horizons, evaluate on held-out test winters, save models + metrics."""
import json
import pathlib
import sys

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from kohranet import features as F, model as M  # noqa: E402

df = pd.read_parquet("data/processed/features.parquet")
models, metrics = {}, {}
for h in F.HORIZONS:
    m = M.train_horizon(df, h)
    models[h] = m
    metrics[f"h{h}"] = {"val": M.evaluate(df, m, M.VAL_WINTERS), "test": M.evaluate(df, m, M.TEST_WINTERS)}
    t = metrics[f"h{h}"]["test"]
    print(f"--- h={h}  n={t['n']}  iters reg={m.reg.best_iteration} thr={m.thresholds}")
    print("  MAE(log):", {k: round(v, 3) for k, v in t["mae_log"].items()})
    for name in M.THRESHOLDS:
        r = t[name]
        print(f"  {name}: base={r['base_rate']:.3f} CSI model={r['model']['csi']:.3f} persist={r['persistence']['csi']:.3f}"
              f" | POD {r['model']['pod']:.2f}/{r['persistence']['pod']:.2f} FAR {r['model']['far']:.2f}/{r['persistence']['far']:.2f}"
              f" | BSS vs clim={r['brier_skill_vs_clim']:.3f} | onset n={r['onset_events']} POD={r['onset_model']['pod']:.2f} CSI={r['onset_model']['csi']:.3f}")
M.save(models, pathlib.Path("models"), metrics)
print("saved")
