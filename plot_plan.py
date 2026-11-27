"""Draw the best AP pair from model.py on the Dreame map -> output/ap_recommendations.png
Run after model.py. Uses config.json for current AP/device positions."""
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

from config import load

_MC = load()["map_calibration"]
OX, OY = _MC["origin_px"]
K = _MC["px_per_mm"]

here = Path(__file__).parent
CFG = load()
img = Image.open(here / "data" / "dreame_map.png").convert("RGBA")
dm = json.load(open(here / "data" / "dreame_map.json"))
best = next(csv.DictReader(open(here / "output" / "ap_candidates.csv")))  # top-ranked pair


def mm(x, y):
    return OX + K * x, OY - K * y


fig, ax = plt.subplots(figsize=(10, 14))
ax.imshow(np.asarray(img))
for r in dm["rooms"].values():
    if not r["name"].startswith("Room"):
        ax.annotate(r["name"], mm(r["x"], r["y"]), ha="center", fontsize=8, color="#333", alpha=.8)


def mark(x, y, label, color, shape, size=13, dx=8, dy=-8, fs=9):
    px, py = mm(x, y)
    ax.plot(px, py, shape, color=color, ms=size, mec="k", mew=1.2, zorder=5)
    ax.annotate(label, (px, py), xytext=(dx, dy), textcoords="offset points", fontsize=fs, weight="bold",
                color=color, bbox=dict(fc="white", ec=color, alpha=.85, pad=1.5), zorder=6)


for ap in CFG["aps"].values():
    mark(*ap["position_mm"], f"{ap['name']} (now)", "#555", "s")
mark(float(best["a_x_mm"]), float(best["a_y_mm"]), "suggested spot A", "#d62728", "*", 22, 10, -4)
mark(float(best["b_x_mm"]), float(best["b_y_mm"]), "suggested spot B", "#1f77b4", "*", 22, 10, -4)
mark(*CFG["closet_mm"], "switch closet", "k", "s", 9, 8, 4, 8)
for name, ((x, y), *_r) in ((k, (v["position_mm"],)) for k, v in CFG["devices"].items()):
    px, py = mm(x, y)
    ax.plot(px, py, "o", mfc="none", mec="#2ca02c", ms=10, mew=2)
    ax.annotate(name, (px, py), xytext=(-8, 10), textcoords="offset points", fontsize=8, color="#2ca02c", weight="bold")
for name, (p0, p1) in CFG.get("plot_extra_mm", {}).items():
    (x0, y0), (x1, y1) = mm(*p0), mm(*p1)
    ax.plot([x0, x1], [y0, y1], color="#9467bd", lw=5, alpha=.8, zorder=4)
    ax.annotate(name, ((x0 + x1) / 2, y0), xytext=(0, 10), textcoords="offset points", ha="center", fontsize=8, color="#9467bd")
xs = [mm(*v["position_mm"])[0] for v in CFG["devices"].values()] + [mm(*a["position_mm"])[0] for a in CFG["aps"].values()]
ax.set_xlim(min(xs + [0]) - 60, max(xs + [img.size[0]]) + 60)
ax.set_ylim(img.size[1], 0)
ax.set_xticks([])
ax.set_yticks([])
ax.set_title("AP placement suggestion (model): red = spot A, blue = spot B, squares = current APs", fontsize=10)
fig.savefig(here / "output" / "ap_recommendations.png", dpi=100, bbox_inches="tight")
