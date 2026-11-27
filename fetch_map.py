"""Download the Dreame map (room boxes, calibration, image) from Home Assistant.

Usage: python fetch_map.py [output-dir]      (default: ./data)
Reads HA_URL / HA_TOKEN from .env and the map camera entity from config.json.
Writes dreame_map.json and dreame_map.png.
"""
import json
import sys
import urllib.request
from pathlib import Path

from config import load

here = Path(__file__).parent
out = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "data"
out.mkdir(parents=True, exist_ok=True)
env = {}
for line in (here / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
base, entity = env["HA_URL"].rstrip("/"), load()["home_assistant"]["map_camera"]
hdr = {"Authorization": f"Bearer {env['HA_TOKEN']}"}


def get(path):
    with urllib.request.urlopen(urllib.request.Request(base + path, headers=hdr), timeout=20) as r:
        return r.read()


attrs = json.loads(get(f"/api/states/{entity}"))["attributes"]
keep = ("rooms", "calibration_points", "charger_position", "rotation", "router_position")
(out / "dreame_map.json").write_text(json.dumps({k: attrs.get(k) for k in keep}, indent=2), encoding="utf-8")
(out / "dreame_map.png").write_bytes(get(f"/api/camera_proxy/{entity}"))
print("saved dreame_map.json and dreame_map.png to", out)
