"""Join the survey position log and the phone's Wi-Fi scan log, then draw heatmaps
over the Dreame floor plan. Run with .venv\\Scripts\\python.exe build_map.py

Inputs : survey_*.csv (ha_logger), scan_*.csv (adb_scan_logger), dreame_map.json/png
Outputs: heatmap_per_ap.png, heatmap_coverage.png, cells.csv, camera_report.txt
"""
import csv
import glob
import json
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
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
OUT = here / "output"
OUT.mkdir(exist_ok=True)
dm = json.load(open(here / "data" / "dreame_map.json"))
img = Image.open(here / "data" / "dreame_map.png").convert("L")
W, H = img.size


def mm2px(x, y):
    return OX + K * x, OY - K * y


def px2mm(px, py):
    return (px - OX) / K, (OY - py) / K


# --- user's satellite overlay (px) -> map px, fitted on APs/switches + room labels ---
CFG = load()
OV = CFG["overlay"]
pairs = {k: (tuple(v[0]), tuple(v[1])) for k, v in OV["pairs"].items()}
labels = {k: tuple(v) for k, v in OV["room_labels"].items()}
for r in dm["rooms"].values():
    if r["name"] in labels:
        pairs[r["name"]] = (labels[r["name"]], mm2px(r["x"], r["y"]))
A = np.array([p[0] for p in pairs.values()], float)
B = np.array([p[1] for p in pairs.values()], float)
ma, mb = A.mean(0), B.mean(0)
U, D, Vt = np.linalg.svd((B - mb).T @ (A - ma))
R = U @ Vt
s = D.sum() / ((A - ma) ** 2).sum()


def overlay2mm(p):
    q = s * (R @ (np.array(p, float) - ma)) + mb
    return px2mm(*q)


points = {k: tuple(v) for k, v in OV["points"].items()}  # name: overlay px
pts_mm = {k: overlay2mm(v) for k, v in points.items()}

# --- position fixes ---
def parse(ts):
    return datetime.fromisoformat(ts).timestamp()


fixes, seen_upd = [], set()
for surv in sorted(glob.glob(str(here / "data" / "survey_*.csv"))):  # every run is merged
    for r in csv.DictReader(open(surv, encoding="utf-8")):
        if r["vac_state"] == "docked" or not r["x_mm"]:
            continue
        key = r["pos_updated_at"] or (r["x_mm"], r["y_mm"])
        if key in seen_upd:
            continue
        seen_upd.add(key)
        fixes.append((parse(r["utc_ts"]), float(r["x_mm"]), float(r["y_mm"])))
fixes.sort()
ft = [f[0] for f in fixes]
print("moving position fixes:", len(fixes))

# --- scans -> positions ---
series_of = {  # bssid -> series name, ordered 5 GHz first, then 2.4 GHz
    ap["bssids"][band].lower(): f"{ap['name']}, {band}"
    for band in ("5 GHz", "2.4 GHz") for ap in CFG["aps"].values()
}
samples = defaultdict(list)  # series -> [(x, y, rssi)]
kept = skipped = 0
for scan in sorted(glob.glob(str(here / "data" / "scan_*.csv"))):
    for r in csv.DictReader(open(scan, encoding="utf-8")):
        name = series_of.get(r["bssid"])
        if not name:
            continue
        t = parse(r["utc_ts"])
        i = bisect_right(ft, t)
        if i == 0 or i >= len(ft) or ft[i] - ft[i - 1] > 15:
            skipped += 1
            continue
        (t0, x0, y0), (t1, x1, y1) = fixes[i - 1], fixes[i]
        a = (t - t0) / (t1 - t0)
        samples[name].append((x0 + a * (x1 - x0), y0 + a * (y1 - y0), int(r["rssi"])))
        kept += 1
print("scan rows matched to a position:", kept, "skipped:", skipped)

# --- grid cells (median per cell) ---
CELL = 400.0
cells = {}
for name, v in samples.items():
    g = defaultdict(list)
    for x, y, rs in v:
        g[(int(x // CELL), int(y // CELL))].append(rs)
    cells[name] = {k: float(np.median(vs)) for k, vs in g.items()}
with open(OUT / "cells.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["series", "cell_x_mm", "cell_y_mm", "median_rssi", "n"])
    for name, g in cells.items():
        for (cx, cy), val in sorted(g.items()):
            w.writerow([name, int(cx * CELL + CELL / 2), int(cy * CELL + CELL / 2), val, ""])


def cell_to_px(c):
    cx, cy = c
    return mm2px(cx * CELL + CELL / 2, cy * CELL + CELL / 2)


bounds = [-1500, 7800, -12600, 3300]
x0p, y1p = mm2px(bounds[0], bounds[2])
x1p, y0p = mm2px(bounds[1], bounds[3])
cmap = plt.get_cmap("RdYlGn")
vmin, vmax = -85, -35
marks = {k: mm2px(*v) for k, v in pts_mm.items()}


def base(ax, title):
    ax.imshow(np.asarray(img), cmap="gray", alpha=0.35, vmin=0, vmax=255)
    ax.set_xlim(x0p, x1p)
    ax.set_ylim(y1p, y0p)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=10)
    for k, (px, py) in marks.items():
        ap = "AP" in k or "closet" in k
        ax.plot(px, py, "s" if ap else "o", ms=7, mfc="none" if not ap else "k", mec="k", mew=1.5)
        ax.annotate(k.replace("Cam ", ""), (px, py), xytext=(4, 4), textcoords="offset points", fontsize=6)


def draw(ax, grid, title, vlo=vmin, vhi=vmax):
    base(ax, title)
    xs = [cell_to_px(c)[0] for c in grid]
    ys = [cell_to_px(c)[1] for c in grid]
    sc = ax.scatter(xs, ys, c=list(grid.values()), cmap=cmap, vmin=vlo, vmax=vhi, s=48, marker="s", alpha=0.9)
    return sc


fig, axs = plt.subplots(1, 4, figsize=(20, 11))
for ax, name in zip(axs, series_of.values()):
    sc = draw(ax, cells[name], name)
fig.colorbar(sc, ax=axs, shrink=0.5, label="signal (dBm, phone on the vacuum)")
fig.savefig(OUT / "heatmap_per_ap.png", dpi=110, bbox_inches="tight")
plt.close(fig)

# best-of-two per band, and weak-area map
def best(*grids):
    keys = set().union(*grids)
    return {k: max(g.get(k, -120) for g in grids) for k in keys}


b5 = best(*[cells[f"{ap['name']}, 5 GHz"] for ap in CFG["aps"].values()])
b24 = best(*[cells[f"{ap['name']}, 2.4 GHz"] for ap in CFG["aps"].values()])
fig, axs = plt.subplots(1, 3, figsize=(15, 11))
draw(axs[0], b5, "Best AP, 5 GHz")
draw(axs[1], b24, "Best AP, 2.4 GHz")
weak = {k: (-80 if v < -67 else -45) for k, v in b5.items()}
draw(axs[2], weak, "5 GHz cells weaker than -67 dBm (red)")
fig.savefig(OUT / "heatmap_coverage.png", dpi=110, bbox_inches="tight")
plt.close(fig)

# camera report
ucg = OV.get("ucg_dbm", {})
lines = ["Camera position (mm), nearest survey cells (within 1.6 m), UCG-reported signal\n"]
for k, (x, y) in pts_mm.items():
    row = f"{k:22} x={x:7.0f} y={y:7.0f}"
    near = {}
    for name, g in cells.items():
        vs = [v for c, v in g.items() if np.hypot(c[0] * CELL + CELL / 2 - x, c[1] * CELL + CELL / 2 - y) < 1600]
        if vs:
            near[name] = (max(vs), len(vs))
    row += "".join(f" | {n.replace(' AP, ', ' ')}: {v[0]:.0f}" for n, v in near.items())
    if k in ucg:
        row += f" | UCG(client): {ucg[k]}"
    lines.append(row)
(OUT / "camera_report.txt").write_text("\n".join(lines), encoding="utf-8")
print("\n".join(lines))
print("cells per series:", {k: len(v) for k, v in cells.items()})
