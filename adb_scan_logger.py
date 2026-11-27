"""Log Wi-Fi scan results from the Pixel (via adb) for the two UniFi APs.

Usage: python adb_scan_logger.py [adb-serial-or-ip:port]
Asks the phone to scan once a second, reads the latest results, and writes one row
per (BSSID, scan) to scan_<start time>.csv. The row time is the PC clock minus the
result's age, so it lines up with ha_logger.py. Only the BSSIDs listed in config.json
are kept; no other networks are saved. Ctrl+C to stop.
"""
import csv
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

here = Path(__file__).parent
from config import load
OURS = {b.lower() for ap in load()["aps"].values() for b in ap["bssids"].values()}
serial = sys.argv[1] if len(sys.argv) > 1 else None
base = ["adb"] + (["-s", serial] if serial else []) + ["shell", "cmd", "wifi"]


def sh(cmd):
    return subprocess.run(base + [cmd], capture_output=True, text=True, timeout=20).stdout


def ours(mac):
    return mac.lower() in OURS


(here / "data").mkdir(exist_ok=True)
out = here / "data" / f"scan_{datetime.now():%Y%m%d_%H%M%S}.csv"
seen = set()
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["utc_ts", "bssid", "freq_mhz", "rssi"])
    print("logging to", out.name, "- Ctrl+C to stop")
    try:
        while True:
            try:
                sh("start-scan")
                time.sleep(1.0)
                now = datetime.now(timezone.utc)
                for line in sh("list-scan-results").splitlines()[1:]:
                    p = line.split()
                    if len(p) < 4 or not ours(p[0]):
                        continue
                    age = float(p[3])
                    ts = now - timedelta(seconds=age)
                    key = (p[0], round(ts.timestamp() / 1.5))  # dedupe repeats of the same scan
                    if key in seen:
                        continue
                    seen.add(key)
                    rssi = int(p[2].split("(")[0])
                    w.writerow([ts.isoformat(timespec="milliseconds"), p[0], p[1], rssi])
                f.flush()
            except Exception as e:
                print("scan error:", type(e).__name__)
                time.sleep(2)
    except KeyboardInterrupt:
        print("stopped")
