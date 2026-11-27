# Wi-Fi site survey with a robot vacuum

Use a robot vacuum that exposes its live position in Home Assistant (built for a Dreame L60 Ultra
with the Dreame integration) as a mobile platform. An Android phone taped to it logs Wi-Fi signal,
and the results are drawn over the vacuum's own map to pick the best ceiling spots for access points.

Pieces: Home Assistant (robot position), `adb` (phone scans), optionally a UniFi controller
(per-client signal), Python 3.11+.

## How it works
1. `adb_scan_logger.py` asks the phone to scan about once a second (over wireless adb) and logs the RSSI of
   your APs' BSSIDs only.
2. `ha_logger.py` polls Home Assistant for the robot's live x/y position (mm) and its own Wi-Fi reading.
3. `build_map.py` joins them by timestamp (scan time = PC time minus the result's age; positions
   interpolated between fixes under 15 s apart), bins 400 mm cells (median RSSI) and draws heatmaps over the
   map. Every `data/survey_*.csv` and `data/scan_*.csv` is merged.
4. `model.py` fits a log-distance path-loss model to the cells, calibrates other devices (cameras, etc.) to
   their reported signal, and ranks ceiling spots for the APs. `plot_plan.py` draws the best pair.
5. `unifi_clients.py` (optional) pulls per-client RSSI and AP radio info from a UniFi controller (read-only).
6. `fetch_map.py` saves the vacuum's map image, room boxes and calibration from Home Assistant.

## Setup
    python -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    copy .env.example .env               # UNIFI_*, HA_URL, HA_TOKEN  (never commit)
    copy config.example.json config.json # your APs' BSSIDs/positions, devices, entity ids  (never commit)
    python fetch_map.py                  # then set map_calibration in config.json from dreame_map.json

`config.json` holds everything specific to your home (AP BSSIDs and positions, camera positions and
reported signal, vacuum entity ids, map calibration, overlay alignment points). `data/` and `output/` are
generated and gitignored, since they contain your floor plan and device locations.

## Running a survey
    adb tcpip 5555 ; adb connect <phone-ip>:5555     # phone on USB first, wireless debugging on
    python ha_logger.py                              # terminal 1
    python adb_scan_logger.py <phone-ip>:5555        # terminal 2
    # start the vacuum (e.g. dreame_vacuum.vacuum_clean_segment), stop both loggers when it docks
    python build_map.py                              # heatmaps, cells.csv, camera_report.txt
    python model.py                                  # model_report.txt, ap_candidates.csv, ap_plan.png
    python plot_plan.py                              # ap_recommendations.png

Positions are in the vacuum's millimetre frame; `map_calibration` converts them to image pixels.

## Caveats
- The phone measures AP-to-phone (downlink); a controller's client RSSI is device-to-AP (uplink).
- The robot measures at floor level; APs are ceiling mounted. The model assumes the heights set in `model.py`.
- Model error is about 4 dB: spots within ~5 dB of each other are ties. Verify a final spot by temporarily
  placing the AP there before drilling.
- The phone's scan results carry an age; stale cached rows are dropped by the time-bracketing logic.
