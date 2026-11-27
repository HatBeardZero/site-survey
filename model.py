"""Fit a path-loss model to the survey cells, then rank ceiling spots for the two APs.

Run after build_map.py (needs output/cells.csv):  .venv\\Scripts\\python.exe model.py
Outputs: output/model_report.txt, output/ap_candidates.csv, output/ap_plan.png

Model (per band):  rssi = a_ap - 10*n*log10(d3) - Lw*walls - Lr*rooms
  d3     3-D distance AP -> phone (AP at 2.2 m on its shelf, phone ~0.15 m off the floor)
  walls  number of times the straight line leaves the Dreame map (outside/thick wall gap)
  rooms  number of times the line crosses from one room colour to another
Exterior devices (cameras, bt-lights) are calibrated to the UCG's own reading at their
current AP, so only the *change* in predicted signal drives the ranking.
"""
import csv
import itertools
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
OUT = here / "output"
img = np.asarray(Image.open(here / "data" / "dreame_map.png").convert("RGBA"))
H, W = img.shape[:2]
CELL = 400.0
H_AP_NOW, H_AP_NEW, H_PHONE, H_DEV = 2.2, 2.4, 0.15, 2.4

# label image: 0 = transparent (outside), else a colour id (quantised to ignore shading)
rgb = (img[:, :, :3] // 24).astype(np.int32)
lab = (rgb[:, :, 0] * 100 + rgb[:, :, 1] * 10 + rgb[:, :, 2]) + 1
lab[img[:, :, 3] == 0] = 0


def mm2px(x, y):
    return OX + K * x, OY - K * y


def rays(src, dsts, step_mm=40.0):
    """For one source and many destinations return (walls, rooms) crossing counts."""
    walls = np.zeros(len(dsts))
    rooms = np.zeros(len(dsts))
    for i, d in enumerate(dsts):
        n = max(2, int(np.hypot(d[0] - src[0], d[1] - src[1]) / step_mm))
        t = np.linspace(0, 1, n)
        px, py = mm2px(src[0] + t * (d[0] - src[0]), src[1] + t * (d[1] - src[1]))
        ix = np.clip(px.astype(int), 0, W - 1)
        iy = np.clip(py.astype(int), 0, H - 1)
        s = lab[iy, ix]
        # debounce: drop label runs shorter than 3 samples (icons, thin lines)
        runs, start = [], 0
        for k in range(1, n + 1):
            if k == n or s[k] != s[start]:
                runs.append((s[start], k - start))
                start = k
        runs = [r for r in runs if r[1] >= 3]
        seq = [r[0] for r in runs]
        merged = [seq[0]] if seq else []
        for v in seq[1:]:
            if v != merged[-1]:
                merged.append(v)
        # ignore leading/trailing outside, count the rest
        while merged and merged[0] == 0:
            merged.pop(0)
        while merged and merged[-1] == 0:
            merged.pop()
        for a, b in zip(merged, merged[1:]):
            if a == 0 or b == 0:
                walls[i] += 0.5  # a gap is entered and left -> one wall in total
            else:
                rooms[i] += 1
    return walls, rooms


# ---------------- data ----------------
CFG = load()
AP = {k: tuple(map(float, v["position_mm"])) for k, v in CFG["aps"].items()}
AP_KEYS = list(AP)
CLOSET = tuple(map(float, CFG["closet_mm"]))
series_ap = {f"{v['name']}, {band}": (k, 5 if band == "5 GHz" else 2)
             for band in ("5 GHz", "2.4 GHz") for k, v in CFG["aps"].items()}
rows = {k: [] for k in series_ap}
for r in csv.DictReader(open(OUT / "cells.csv")):
    rows[r["series"]].append((float(r["cell_x_mm"]), float(r["cell_y_mm"]), float(r["median_rssi"])))

# devices: position, current AP, band, UCG signal (from config.json)
DEV = {k: (tuple(map(float, v["position_mm"])), v["ap"], v["band"], v["ucg_dbm"]) for k, v in CFG["devices"].items()}


def fit_band(band):
    X, y, groups = [], [], []
    feats = []
    for s, (ap, b) in series_ap.items():
        if b != band:
            continue
        pts = np.array([(a, c) for a, c, _ in rows[s]])
        w, ro = rays(AP[ap], pts)
        d = np.hypot(pts[:, 0] - AP[ap][0], pts[:, 1] - AP[ap][1]) / 1000.0
        d3 = np.sqrt(d ** 2 + (H_AP_NOW - H_PHONE) ** 2)
        for i in range(len(pts)):
            feats.append((ap, np.log10(d3[i]), w[i], ro[i], rows[s][i][2]))
    aps = sorted({f[0] for f in feats})
    A = np.array([[1.0 if f[0] == a else 0.0 for a in aps] + [-10 * f[1], -f[2], -f[3]] for f in feats])
    y = np.array([f[4] for f in feats])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    # non-negative walls/rooms: refit without a term if it came out negative
    cols = list(range(A.shape[1]))
    for _ in range(2):
        bad = [c for c in cols if c >= len(aps) + 1 and coef[c] < 0]
        if not bad:
            break
        cols = [c for c in cols if c not in bad]
        sub, *_ = np.linalg.lstsq(A[:, cols], y, rcond=None)
        coef = np.zeros(A.shape[1])
        coef[cols] = sub
    pred = A @ coef
    rmse = float(np.sqrt(np.mean((pred - y) ** 2)))
    # baseline: distance only
    A0 = A[:, : len(aps) + 1]
    c0, *_ = np.linalg.lstsq(A0, y, rcond=None)
    rmse0 = float(np.sqrt(np.mean((A0 @ c0 - y) ** 2)))
    return dict(aps=aps, a=dict(zip(aps, coef[: len(aps)])), n=coef[len(aps)], Lw=coef[len(aps) + 1],
                Lr=coef[len(aps) + 2], rmse=rmse, rmse_dist_only=rmse0, N=len(y))


models = {b: fit_band(b) for b in (5, 2)}


def predict(band, src, dsts, h_src=H_AP_NEW, h_dst=H_PHONE, a=None):
    m = models[band]
    dsts = np.asarray(dsts, float)
    w, ro = rays(src, dsts)
    d = np.hypot(dsts[:, 0] - src[0], dsts[:, 1] - src[1]) / 1000.0
    d3 = np.sqrt(d ** 2 + (h_src - h_dst) ** 2)
    a = np.mean(list(m["a"].values())) if a is None else a
    return a - 10 * m["n"] * np.log10(np.maximum(d3, 2.0)) - m["Lw"] * w - m["Lr"] * ro


# ---------------- candidates (ceiling points over the mapped floor) ----------------
floor = []
for gx in np.arange(-1400.0, 7800.0, CELL):
    for gy in np.arange(-12600.0, 3300.0, CELL):
        cx, cy = gx + CELL / 2, gy + CELL / 2
        px, py = mm2px(cx, cy)
        ix, iy = int(px), int(py)
        if 0 <= ix < W and 0 <= iy < H and lab[iy, ix] != 0:
            floor.append((cx, cy))
floor = np.array(floor)
# interior test points: every surveyed cell (any series)
test = np.array(sorted({(a, b) for rs in rows.values() for a, b, _ in rs}))
print("candidates:", len(floor), "interior test cells:", len(test))

dev_names = list(DEV)
dev_pts = np.array([DEV[k][0] for k in dev_names])
dev_band = [DEV[k][2] for k in dev_names]

# calibration offsets: UCG reading minus model prediction from the current AP
offset = {}
for k in dev_names:
    pos, ap, band, meas = DEV[k]
    pred = predict(band, AP[ap], [pos], h_src=H_AP_NOW, h_dst=H_DEV)[0]
    offset[k] = meas - pred

# precompute predicted signal from every candidate to test cells and devices
P5_t = np.array([predict(5, c, test) for c in floor])  # cand x cells
P5_d = np.array([[predict(5, c, [p], h_dst=H_DEV)[0] + offset[k] for k, p in zip(dev_names, dev_pts)] for c in floor])
P2_d = np.array([[predict(2, c, [p], h_dst=H_DEV)[0] + offset[k] for k, p in zip(dev_names, dev_pts)] for c in floor])
Pd = np.where(np.array(dev_band) == 5, P5_d, P2_d)  # cand x devices

# current layout
cur_t = np.maximum(*[predict(5, AP[a], test, h_src=H_AP_NOW) for a in AP_KEYS])
cur_d = np.array([[max(predict(DEV[k][2], AP[a], [DEV[k][0]], h_src=H_AP_NOW, h_dst=H_DEV)[0] + offset[k] for a in AP_KEYS) for k in dev_names]])[0]


def score(best_t, best_d):
    """lower is better: squared shortfall below -60 dBm for devices (heavy) and cells (light)."""
    dev_pen = np.sum(np.maximum(0, -60 - best_d) ** 2, axis=-1)
    cell_pen = np.mean(np.maximum(0, -62 - best_t) ** 2, axis=-1)
    return dev_pen + 4 * cell_pen


cur_score = float(score(cur_t, cur_d))

# all pairs at least 5 m apart
n = len(floor)
dist = np.hypot(floor[:, None, 0] - floor[None, :, 0], floor[:, None, 1] - floor[None, :, 1])
res = []
for i in range(n):
    js = np.where((np.arange(n) > i) & (dist[i] > 5000))[0]
    if len(js) == 0:
        continue
    bt = np.maximum(P5_t[i][None, :], P5_t[js])
    bd = np.maximum(Pd[i][None, :], Pd[js])
    sc = score(bt, bd)
    for jj, s_ in zip(js, sc):
        res.append((s_, i, jj))
res.sort()
top = res[:2000]


def describe(i, j):
    bt = np.maximum(P5_t[i], P5_t[j])
    bd = np.maximum(Pd[i], Pd[j])
    return bt, bd


def poe(c):
    return float(np.hypot(c[0] - CLOSET[0], c[1] - CLOSET[1]) / 1000.0)


lines = []
m5, m2 = models[5], models[2]
lines.append("PATH-LOSS MODEL (fit on survey cells at floor level)")
for b, m in ((5, m5), (2, m2)):
    lines.append(f"  {b} GHz: exponent n={m['n']:.2f}  wall(gap)={m['Lw']:.1f} dB  room-boundary={m['Lr']:.1f} dB  "
                 f"RMSE={m['rmse']:.1f} dB (distance-only {m['rmse_dist_only']:.1f})  cells={m['N']}")
lines.append("")
lines.append("DEVICE CALIBRATION (UCG reading at current AP vs model; offset applied to candidates)")
for k in dev_names:
    lines.append(f"  {k:20} UCG {DEV[k][3]:4d} dBm via {DEV[k][1]}  model offset {offset[k]:+.1f} dB")
lines.append("")
lines.append("CURRENT LAYOUT (model)")
lines.append("  devices: " + ", ".join(f"{k} {v:.0f}" for k, v in zip(dev_names, cur_d)))
lines.append(f"  interior best-AP 5 GHz: p10 {np.percentile(cur_t, 10):.0f}  median {np.median(cur_t):.0f}  "
             f"cells < -65: {100 * np.mean(cur_t < -65):.0f}%   score {cur_score:.0f}")
lines.append("")
lines.append("TOP AP PAIRS (both moved).  score = sum of squared shortfall below -60 dBm at devices + 4x interior shortfall below -62")
seen_pos = []
shown = 0
for s_, i, j in top:
    ci, cj = floor[i], floor[j]
    key = (round(ci[0] / 1200), round(ci[1] / 1200), round(cj[0] / 1200), round(cj[1] / 1200))
    if key in seen_pos:
        continue
    seen_pos.append(key)
    bt, bd = describe(i, j)
    lines.append(f"  #{shown + 1}: A=({ci[0]:.0f},{ci[1]:.0f}) PoE~{poe(ci):.1f} m   B=({cj[0]:.0f},{cj[1]:.0f}) PoE~{poe(cj):.1f} m   score {s_:.0f}")
    lines.append("      devices: " + ", ".join(f"{k} {v:.0f}" for k, v in zip(dev_names, bd))
                 + f" | interior p10 {np.percentile(bt, 10):.0f}, <-65: {100 * np.mean(bt < -65):.0f}%")
    shown += 1
    if shown >= 6:
        break

# single-AP moves (other AP stays)
for keep, mv in ((AP_KEYS[0], AP_KEYS[1]), (AP_KEYS[1], AP_KEYS[0])):
    kt = predict(5, AP[keep], test, h_src=H_AP_NOW)
    kd = np.array([predict(DEV[k][2], AP[keep], [DEV[k][0]], h_src=H_AP_NOW, h_dst=H_DEV)[0] + offset[k] for k in dev_names])
    bt = np.maximum(kt[None, :], P5_t)
    bd = np.maximum(kd[None, :], Pd)
    sc = score(bt, bd)
    order = np.argsort(sc)[:3]
    lines.append("")
    lines.append(f"KEEP {keep} AP where it is, MOVE {mv} AP (top 3)")
    for o in order:
        c = floor[o]
        lines.append(f"  ({c[0]:.0f},{c[1]:.0f}) PoE~{poe(c):.1f} m score {sc[o]:.0f}: "
                     + ", ".join(f"{k} {v:.0f}" for k, v in zip(dev_names, bd[o]))
                     + f" | p10 {np.percentile(bt[o], 10):.0f}")

# hallway-above-closet reference point
hall = np.argmin(np.hypot(floor[:, 0] - CFG["reference_spot_mm"][0], floor[:, 1] - CFG["reference_spot_mm"][1]))
lines.append("")
lines.append(f"REFERENCE: one AP at the reference spot in config.json ({floor[hall][0]:.0f},{floor[hall][1]:.0f}), the other as now:")
for keep in AP_KEYS:
    kt = predict(5, AP[keep], test, h_src=H_AP_NOW)
    kd = np.array([predict(DEV[k][2], AP[keep], [DEV[k][0]], h_src=H_AP_NOW, h_dst=H_DEV)[0] + offset[k] for k in dev_names])
    bt, bd = np.maximum(kt, P5_t[hall]), np.maximum(kd, Pd[hall])
    lines.append(f"  with {keep} kept: " + ", ".join(f"{k} {v:.0f}" for k, v in zip(dev_names, bd)) + f" | p10 {np.percentile(bt, 10):.0f}")

(OUT / "model_report.txt").write_text("\n".join(lines), encoding="utf-8")
with open(OUT / "ap_candidates.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["score", "a_x_mm", "a_y_mm", "b_x_mm", "b_y_mm"] + dev_names)
    for s_, i, j in top[:300]:
        bd = np.maximum(Pd[i], Pd[j])
        w.writerow([f"{s_:.1f}", *floor[i].astype(int), *floor[j].astype(int)] + [f"{v:.0f}" for v in bd])
print("\n".join(lines))

# ---------------- picture: current vs best pair ----------------
best = top[0]
fig, axs = plt.subplots(1, 2, figsize=(13, 10))
base = np.asarray(Image.fromarray(img).convert("L"))
for ax, (title, aps_mm, bt) in zip(axs, (("Current (model)", [AP[AP_KEYS[0]], AP[AP_KEYS[1]]], cur_t),
                                          ("Best pair (model)", [floor[best[1]], floor[best[2]]], np.maximum(P5_t[best[1]], P5_t[best[2]])))):
    ax.imshow(base, cmap="gray", alpha=0.35)
    xs, ys = zip(*[mm2px(*c) for c in test])
    sc = ax.scatter(xs, ys, c=bt, cmap="RdYlGn", vmin=-85, vmax=-35, s=40, marker="s")
    for c in aps_mm:
        ax.plot(*mm2px(*c), "ks", ms=11)
    for k, (p, *_r) in DEV.items():
        px, py = mm2px(*p)
        ax.plot(px, py, "o", mfc="none", mec="b", ms=8)
        ax.annotate(k, (px, py), xytext=(4, 4), textcoords="offset points", fontsize=7, color="b")
    ax.set_xlim(*sorted(mm2px(x, 0)[0] for x in (-3600, 10300)))
    ax.set_ylim(mm2px(0, -12800)[1], mm2px(0, 3300)[1])
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title)
fig.colorbar(sc, ax=axs, shrink=0.5, label="predicted best-AP 5 GHz (dBm)")
fig.savefig(OUT / "ap_plan.png", dpi=110, bbox_inches="tight")
