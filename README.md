# NX2 Polar MVP

Minimal live test program for:

1. Sending the NX2 FDX request at 4800 baud.
2. Switching to 19200 baud.
3. Reading selected NX2/FDX values.
4. Calculating ORC polar values:
   - TBS in knots
   - Polar %
   - Actual VMG
   - Target VMG
   - Target TWA
5. Presenting values in the terminal.

## Setup Python environment

Use a local virtual environment (recommended on Debian/Ubuntu/Kali systems with externally managed Python):

```bash
/usr/bin/python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Run offline against captured log

```bash
.venv/bin/python live_polar.py --simulate-log /mnt/data/still_5.log --polar polar.csv --speed-source sog
```

## Run live against NX2

```bash
.venv/bin/python live_polar.py --port /dev/ttyUSB0 --polar polar.csv --speed-source bsp
```

## Run web dashboard (LAN-accessible)

Install dependencies:

```bash
.venv/bin/python -m pip install -r requirements.txt
```

Start the server (binds to all interfaces by default):

```bash
.venv/bin/python web_server.py --port /dev/ttyUSB0 --polar polar/polar.csv --host 0.0.0.0 --http-port 8000
```

Open from another network-connected device:

```text
http://<server-ip>:8000
```

Run web dashboard in simulation mode:

```bash
.venv/bin/python web_server.py --simulate-log still_5.log --polar polar/polar.csv --host 0.0.0.0 --http-port 8000
```

CSV logging of all decoded/derived values:

```bash
.venv/bin/python web_server.py --port /dev/ttyUSB0 --polar polar/polar.csv --csv-log logs/live_values.csv
```

Optional fixed log rate (Hz):

```bash
.venv/bin/python web_server.py --port /dev/ttyUSB0 --polar polar/polar.csv --csv-log logs/live_values.csv --log-rate 2
```

Notes:

1. `--csv-log` enables CSV logging.
2. Default logging mode (`--log-rate 0`) writes one row per completed bus cycle (after all core values have updated once).
3. GPS position/time are included in cycle completeness if those GPS frames are present on the bus.
4. Use `--log-rate <hz>` to log at a fixed periodic rate instead.

Dashboard behavior:

1. No authentication is enabled.
2. Default view is clean display mode (controls hidden).
3. Widget visibility and ordering are configurable in configure mode.
4. Open configure mode with `?controls=1`, for example `http://<server-ip>:8000/?controls=1`.
5. Force phone portrait rows with `?phone=1` (or `?layout=phone`) for fullscreen/kiosk browsers that do not report phone viewport/orientation correctly.
6. Dedicated fullscreen phone URL without query params: `http://<server-ip>:8000/phone`.
7. `/phone` uses the fullscreen-safe kiosk entrypoint.
8. Equivalent direct kiosk URL: `http://<server-ip>:8000/kiosk-phone`.
9. Dedicated fullscreen phone configure URL: `http://<server-ip>:8000/phone-controls`.
10. iPhone portrait mode supports a dedicated 1-4 row layout with one selected widget per row.
11. Configure phone rows in the `Phone Portrait Layout` section in configure mode.
12. View profiles (including phone row selections) are saved in `profiles.json`.
13. Runtime speed source, ORC TN factor, base damping tau, and per-value damping factors can be changed from the UI in configure mode.
14. CSV logging can be started/stopped from configure mode, and log file name can be set at runtime.
15. Polar file picker supports `.csv`, `.orc` (comma-separated ORC table), and `.nxp` files.

Additional identified values available as widgets in configure mode include:

1. AWS/TWS in both m/s and kn.
2. COG and depth.
3. Selected speed (the currently active speed source value).
4. Polar mode and speed source state.
5. TBS, target speed, target TWA, actual VMG, target VMG, and polar percent.
6. GPS position/time fields from FDX frames `20 08 28` and `24 07 23`:
   - `Latitude (deg)`, `Longitude (deg)`
   - `Latitude Raw`, `Longitude Raw`
   - `GPS Time`

The program sends:

```text
$PSILFDX,,R\r\n
```

at 4800 baud by default, then switches the serial port to 19200 baud.

## Important calibration note

The exact DST200/BSP scaling still needs live verification. The script exposes:

```bash
--bsp-scale
--bsp-offset
```

Default is:

```text
BSP = raw_byte * 0.1
```

If the displayed BSP differs from the NX2 instrument, adjust for test runs, e.g.:

```bash
.venv/bin/python live_polar.py --port /dev/ttyUSB0 --bsp-scale 0.06815
```

You can also test polar calculations using SOG first:

```bash
.venv/bin/python live_polar.py --port /dev/ttyUSB0 --speed-source sog
```
