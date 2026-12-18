"""Make the evaluation figures for the README from models/metrics.json and the test winters."""
import json
import pathlib
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from kohranet import model as M  # noqa: E402

MODEL_C, PERSIST_C = "#257de0", "#f47230"   # categorical slots 1 and 2
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
OUT = pathlib.Path("docs/img")
plt.rcParams.update({"font.size": 11, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.spines.left": False})

met = json.loads(pathlib.Path("models/metrics.json").read_text())
hs = [1, 3, 6]

# Figure 1: CSI by horizon, fog and dense fog, model vs persistence (small multiples, one shared y scale).
fig, axes = plt.subplots(1, 2, figsize=(10, 4), sharey=True)
for ax, (name, title) in zip(axes, [("fog", "Fog (visibility < 1 km)"), ("dense", "Dense fog (< 200 m)")]):
    x = np.arange(len(hs)); w = 0.36
    m = [met[f"h{h}"]["test"][name]["model"]["csi"] for h in hs]
    p = [met[f"h{h}"]["test"][name]["persistence"]["csi"] for h in hs]
    b1 = ax.bar(x - w / 2 - 0.01, m, w, color=MODEL_C, label="KohraNet")
    b2 = ax.bar(x + w / 2 + 0.01, p, w, color=PERSIST_C, label="Persistence (fog now = fog later)")
    for bars in (b1, b2):
        for r in bars:
            ax.text(r.get_x() + r.get_width() / 2, r.get_height() + 0.015, f"{r.get_height():.2f}",
                    ha="center", va="bottom", fontsize=9, color=TEXT)
    ax.set_xticks(x, [f"+{h} h" for h in hs]); ax.set_title(title, color=TEXT, loc="left", fontsize=12)
    ax.yaxis.grid(True, color=GRID); ax.set_axisbelow(True); ax.set_ylim(0, 1)
axes[0].set_ylabel("Critical Success Index (higher is better)")
axes[0].legend(frameon=False, loc="upper right", fontsize=9)
fig.suptitle("Held-out winters 2023-24 and 2024-25, all airports with data", color=MUTED, fontsize=10, x=0.01, ha="left")
fig.tight_layout(); fig.savefig(OUT / "csi_by_horizon.png", dpi=160); plt.close(fig)

# Figure 2: per-airport CSI at +6 h (dumbbell), from the test winters.
df = pd.read_parquet("data/processed/features.parquet")
mod = M.load(pathlib.Path("models"))[6]
d = df[df.lvis.notna() & df.target_lvis_h6.notna() & df.winter.isin(M.TEST_WINTERS)]
pr = M.predict(mod, d)
y = np.expm1(d.target_lvis_h6) < 1000; now = np.expm1(d.lvis) < 1000
rows = []
for icao, idx in d.groupby("icao").groups.items():
    if y.loc[idx].sum() < 30:
        continue  # too few fog hours to score
    rows.append((icao, M.contingency(pr.loc[idx, "is_fog"].values, y.loc[idx].values)["csi"],
                 M.contingency(now.loc[idx].values, y.loc[idx].values)["csi"], int(y.loc[idx].sum())))
r = pd.DataFrame(rows, columns=["icao", "model", "persist", "fog_hours"]).sort_values("model")
fig, ax = plt.subplots(figsize=(7, 0.42 * len(r) + 1.2))
yy = np.arange(len(r))
ax.hlines(yy, r.persist, r.model, color=GRID, lw=2)
ax.plot(r.persist, yy, "o", ms=8, color=PERSIST_C, mec="white", mew=2, label="Persistence")
ax.plot(r.model, yy, "o", ms=8, color=MODEL_C, mec="white", mew=2, label="KohraNet")
ax.set_yticks(yy, r.icao); ax.set_xlim(0, 1); ax.xaxis.grid(True, color=GRID); ax.set_axisbelow(True)
ax.set_xlabel("CSI for fog 6 hours ahead (higher is better)")
ax.set_title("Every airport improves over persistence (airports with 30+ fog hours in the test winters)", color=TEXT, loc="left", fontsize=10)
ax.legend(frameon=False, loc="lower right", fontsize=9)
fig.tight_layout(); fig.savefig(OUT / "csi_by_airport_h6.png", dpi=160); plt.close(fig)
print(r.to_string(index=False))
