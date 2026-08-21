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

## Run offline against captured log

```bash
python3 live_polar.py --simulate-log /mnt/data/still_5.log --polar polar.csv --speed-source sog
```

## Run live against NX2

```bash
pip install -r requirements.txt
python3 live_polar.py --port /dev/ttyUSB0 --polar polar.csv --speed-source bsp
```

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
python3 live_polar.py --port /dev/ttyUSB0 --bsp-scale 0.06815
```

You can also test polar calculations using SOG first:

```bash
python3 live_polar.py --port /dev/ttyUSB0 --speed-source sog
```
