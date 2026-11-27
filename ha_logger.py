"""Log the Dreame's live position and its own Wi-Fi reading to CSV while it drives.

Reads HA_URL and HA_TOKEN from ./.env (never printed). Polls once per second,
writes survey_<start time>.csv next to this script. Ctrl+C to stop.
Rows are only written when the position or time-stamp changes.
"""
import csv
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

here = Path(__file__).parent
env = {}
for line in (here / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

base = env["HA_URL"].rstrip("/")
headers = {"Authorization": f"Bearer {env['HA_TOKEN']}"}
from config import load
HA = load()["home_assistant"]


def get(entity):
    req = urllib.request.Request(f"{base}/api/states/{entity}", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


(here / "data").mkdir(exist_ok=True)
out = here / "data" / f"survey_{datetime.now():%Y%m%d_%H%M%S}.csv"
last = None
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["utc_ts", "x_mm", "y_mm", "angle", "pos_updated_at", "vac_ap_bssid", "vac_ap_rssi", "vac_state"])
    print("logging to", out.name, "- Ctrl+C to stop")
    try:
        while True:
            try:
                cam = get(HA["map_camera"])["attributes"]
                vac = get(HA["vacuum"])
                pos = cam.get("vacuum_position") or {}
                ap = vac["attributes"].get("ap") or {}
                key = (pos.get("x"), pos.get("y"), cam.get("updated_at"), ap.get("rssi"))
                if key != last:
                    last = key
                    w.writerow([
                        datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                        pos.get("x"), pos.get("y"), pos.get("a"), cam.get("updated_at"),
                        ap.get("bssid"), ap.get("rssi"), vac["state"],
                    ])
                    f.flush()
            except Exception as e:
                print("poll error:", type(e).__name__)
            time.sleep(1)
    except KeyboardInterrupt:
        print("stopped")
