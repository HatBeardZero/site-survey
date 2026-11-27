"""Pull per-client Wi-Fi signal and per-AP radio info from the UCG (read-only).

Reads credentials from ./.env (UNIFI_HOST, UNIFI_USER, UNIFI_PASS). Never prints them.
Writes clients.json next to this script and prints a summary table.
"""
import json
import ssl
import sys
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

here = Path(__file__).parent


def load_env():
    env = {}
    for line in (here / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


env = load_env()
host = env["UNIFI_HOST"]
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE  # UCG uses a self-signed cert on the LAN
opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(CookieJar()),
    urllib.request.HTTPSHandler(context=ctx),
)


def call(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"https://{host}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with opener.open(req, timeout=15) as r:
        return json.load(r)


try:
    call("/api/auth/login", {"username": env["UNIFI_USER"], "password": env["UNIFI_PASS"], "remember": False})
except Exception as e:  # do not echo request details
    sys.exit(f"login failed: {type(e).__name__} {getattr(e, 'code', '')}")

stas = call("/proxy/network/api/s/default/stat/sta")["data"]
devs = call("/proxy/network/api/s/default/stat/device")["data"]

ap_names = {d["mac"]: d.get("name", d["mac"]) for d in devs}
out = {"clients": [], "aps": []}

for d in devs:
    if d.get("type") != "uap":
        continue
    radios = [
        {"band": r.get("radio"), "channel": r.get("channel"), "tx_power": r.get("tx_power"), "width": r.get("ht")}
        for r in d.get("radio_table_stats", [])
    ]
    vaps = [
        {"essid": v.get("essid"), "bssid": v.get("bssid"), "radio": v.get("radio"), "channel": v.get("channel")}
        for v in d.get("vap_table", [])
    ]
    out["aps"].append({"name": d.get("name"), "mac": d["mac"], "radios": radios, "vaps": vaps})

for c in stas:
    if c.get("is_wired"):
        continue
    out["clients"].append({
        "name": c.get("name") or c.get("hostname") or c["mac"],
        "mac": c["mac"],
        "ssid": c.get("essid"),
        "ap": ap_names.get(c.get("ap_mac"), c.get("ap_mac")),
        "radio": c.get("radio"),
        "channel": c.get("channel"),
        "rssi": c.get("rssi"),
        "signal": c.get("signal"),
        "noise": c.get("noise"),
        "tx_rate_kbps": c.get("tx_rate"),
        "rx_rate_kbps": c.get("rx_rate"),
        "tx_retries": c.get("tx_retries"),
    })

(here / "data").mkdir(exist_ok=True)
(here / "data" / "clients.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

print("APs:")
for a in out["aps"]:
    print(" ", a["name"], [(r["band"], r["channel"]) for r in a["radios"]])
print(f"\nWireless clients: {len(out['clients'])}")
print(f"{'name':32} {'ap':16} {'radio':5} {'ch':>3} {'signal':>6}  ssid")
for c in sorted(out["clients"], key=lambda c: (c["signal"] is None, c["signal"] or 0)):
    print(f"{c['name'][:32]:32} {str(c['ap'])[:16]:16} {str(c['radio']):5} {str(c['channel']):>3} {str(c['signal']):>6}  {c['ssid']}")
