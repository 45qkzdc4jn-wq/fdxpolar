#!/usr/bin/env python3
import argparse
from asyncio.log import logger
import re
import sys
import time
from pathlib import Path
from typing import Iterable, Optional
from unittest import result

from nx2_fdx_min import FdxMiniDecoder, FrameAssembler
from polar_engine import OrcPolar, Nx2Polar


from datetime import datetime
import re
import time

def fmt_angle(angle):
    if angle is None:
        return "-"

    side = "S <" if angle >= 0 else "> P"

    return f"{abs(angle):5.1f}° {side}"

def iter_log_bytes(path, direction='NX2->PC', playback_speed=1.0):

    rex_hex = re.compile(r'HEX: ([0-9A-Fa-f]{2})')
    rex_ts = re.compile(r'^([^|]+)\|')

    last_ts = None

    with open(path, 'r', encoding='utf-8', errors='replace') as f:

        for line in f:

            if direction and direction not in line:
                continue

            m_hex = rex_hex.search(line)
            if not m_hex:
                continue

            m_ts = rex_ts.search(line)

            if m_ts:
                ts_text = str(m_ts.group(1)).strip()

                try:
                    ts = datetime.fromisoformat(ts_text)

                    if last_ts is not None:
                        dt = (ts - last_ts).total_seconds()

                        if 0 < dt < 5:
                            time.sleep(dt / playback_speed)

                    last_ts = ts

                except Exception:
                    pass

            yield int(m_hex.group(1), 16)

"""
def iter_log_bytes(path: str, direction: str = 'NX2->PC') -> Iterable[int]:
    ""Read HEX bytes from the capture log for offline testing.""
    rex = re.compile(r'HEX: ([0-9A-Fa-f]{2})')
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if direction and direction not in line:
                continue
            m = rex.search(line)
            if m:
                yield int(m.group(1), 16)
"""

def iter_serial_bytes(
    port: str,
    initial_baud: int,
    fdx_baud: int,
    send_fdx_request: bool,
    wait_for_initial_stream: bool = True,
    initial_stream_timeout_s: float = 3.0,
    initial_stream_min_bytes: int = 12,
    yield_timeouts: bool = False,
    stop_event=None,
) -> Iterable[Optional[int]]:
    try:
        import serial
    except ImportError as exc:
        raise SystemExit('pyserial is missing. Install with: pip install pyserial') from exc

    ser = serial.Serial(port=port, baudrate=initial_baud, timeout=0.2)
    try:
        if wait_for_initial_stream and initial_stream_timeout_s > 0 and initial_stream_min_bytes > 0:
            deadline = time.time() + float(initial_stream_timeout_s)
            seen = 0
            while (
                time.time() < deadline
                and seen < int(initial_stream_min_bytes)
                and (stop_event is None or not stop_event.is_set())
            ):
                chunk = ser.read(1)

                if chunk:
                    seen += 1
        if stop_event is not None and stop_event.is_set():
            return

        if send_fdx_request:
            # Found in the existing libfdx interface as the NX2 FDX mode request.
            ser.write(b'$PSILFDX,,R\r\n')
            ser.flush()

            if stop_event is not None:
                if stop_event.wait(0.5):
                    return
                else:
                    time.sleep(0.5)

        if fdx_baud != initial_baud:
            ser.baudrate = fdx_baud
            if stop_event is not None:
                if stop_event.wait(0.5):
                    return
                else:
                    time.sleep(0.5)
        while stop_event is None or not stop_event.is_set():
            chunk = ser.read(1)

            if chunk:
                yield chunk[0]
            elif yield_timeouts:
                yield None

    finally:
        ser.close()


def fmt(v: Optional[float], unit: str = '', width: int = 6, decimals: int = 2) -> str:
    if v is None:
        return ' ' * (width - 1) + '-'
    return f'{v:{width}.{decimals}f}{unit}'


def print_status(values, result, speed_source: str, frame_counts: dict, clear: bool = True):
    if clear:
        print('\033[2J\033[H', end='')
    print('NX2 Polar MVP - live values')
    print('===========================')
    aws_kn = values.aws * 1.943844 if values.aws is not None else None
    tws_kn = values.tws * 1.943844 if values.tws is not None else None

    print(
    f'AWS: {fmt(values.aws, " m/s")} '
    f'({fmt(aws_kn, " kn")})    '
    f'AWA: {fmt_angle(values.awa)}')

    print(
    f'TWS: {fmt(values.tws, " m/s")} '
    f'({fmt(tws_kn, " kn")})    '
    f'TWA: {fmt_angle(values.twa)}')

    gwd_deg = compute_gwd_deg(values)
    
    print(
    f'BSP: {fmt(values.bsp, " kn")}    '
    f'SOG: {fmt(values.sog, " kn")}    '
    f'COG: {fmt(values.cog, " deg")}    '
    f'DST: {fmt(values.total_distance_nm, " nm", width=9)}')
    print(f'DEP: {fmt(values.dep, " m")}    TEMP: {fmt(values.temp_c, " C", decimals=0)}    GWD: {fmt(gwd_deg, " deg", decimals=0)}')

    print('')
    if result is None:
        print('Waiting for TWS, TWA and selected boat speed...')
    else:
        pct = '-' if result.polar_percent is None else f'{result.polar_percent:5.1f} %'
        vmg_pct = compute_vmg_percent(result)
        vmg_pct_text = '-' if vmg_pct is None else f'{vmg_pct:5.1f} %'
        print(f'Polar mode:       {result.mode}')
        print(f'Speed source:     {speed_source.upper()}')
        print(f'TBS:              {result.tbs_kn:5.2f} kn')
        print(f'Polar %:          {pct}')
        print(f'VMG %:            {vmg_pct_text}')
        print(f'Actual VMG:       {result.actual_vmg_kn:5.2f} kn')
        print(f'Target TWA:       {result.target_twa_deg:5.1f} deg')
        print(f'Target speed:     {result.target_speed_kn:5.2f} kn')
        print(f'Target VMG:       {result.target_vmg_kn:5.2f} kn')
    print('')
    if frame_counts:
        top = sorted(frame_counts.items(), key=lambda kv: kv[1], reverse=True)[:8]
        print('Frames:', '  '.join(f'{k}:{v}' for k, v in top))
    sys.stdout.flush()


def compute_gwd_deg(values) -> Optional[float]:
    if values.sog is None or values.sog <= 1.0:
        return None
    if values.cog is None or values.twa is None:
        return None
    return (values.cog + values.twa) % 360.0


def compute_vmg_percent(result) -> Optional[float]:
    if result is None:
        return None
    if result.target_vmg_kn is None or result.target_vmg_kn <= 0:
        return None
    if result.actual_vmg_kn is None:
        return None
    return result.actual_vmg_kn / result.target_vmg_kn * 100.0


def main():
    ap = argparse.ArgumentParser(description='NX2 live polar calculator MVP')
    ap.add_argument('--polar', default='polar.csv', help='ORC polar CSV file')
    ap.add_argument('--port', default='/dev/ttyUSB0', help='Serial port for live NX2')
    ap.add_argument('--initial-baud', type=int, default=4800)
    ap.add_argument('--fdx-baud', type=int, default=19200)
    ap.add_argument('--no-fdx-request', action='store_true', help='Do not send $PSILFDX,,R at startup')
    ap.add_argument('--no-initial-stream-wait', action='store_true', help='Do not wait for initial 4800 stream before sending $PSILFDX,,R')
    ap.add_argument('--initial-stream-timeout-s', type=float, default=3.0, help='Max time to wait for initial 4800 stream activity')
    ap.add_argument('--initial-stream-min-bytes', type=int, default=12, help='Initial 4800 bytes to observe before sending $PSILFDX,,R')
    ap.add_argument('--simulate-log', help='Use captured still_5.log instead of serial')
    ap.add_argument('--speed-source', choices=['bsp', 'sog'], default='bsp')
    ap.add_argument('--bsp-scale', type=float, default=0.1, help='BSP = raw_byte * scale + offset. Calibrate live.')
    ap.add_argument('--bsp-offset', type=float, default=0.0)
    ap.add_argument('--depth-scale', type=float, default=0.01)
    ap.add_argument('--update-rate', type=float, default=1.0, help='Screen update rate in Hz')
    ap.add_argument('--no-clear', action='store_true', help='Do not clear screen before each update')
    ap.add_argument('--playback-speed', type=float, default=1.0, help='Playback speed factor')
    args = ap.parse_args()

    if args.polar.lower().endswith((".nxp", ".txt")):
        polar = Nx2Polar(args.polar)
    else:
        polar = OrcPolar(args.polar)
    decoder = FdxMiniDecoder(bsp_scale=args.bsp_scale, bsp_offset=args.bsp_offset, depth_scale=args.depth_scale)
    assembler = FrameAssembler()

    if args.simulate_log:
        byte_iter = iter_log_bytes(args.simulate_log, direction='NX2->PC')
    else:
        byte_iter = iter_serial_bytes(
            port=args.port,
            initial_baud=args.initial_baud,
            fdx_baud=args.fdx_baud,
            send_fdx_request=not args.no_fdx_request,
            wait_for_initial_stream=not args.no_initial_stream_wait,
            initial_stream_timeout_s=args.initial_stream_timeout_s,
            initial_stream_min_bytes=args.initial_stream_min_bytes,
        )

    next_print = 0.0
    period = 1.0 / max(args.update_rate, 0.1)

    for byte in byte_iter:
        for frame in assembler.feed(byte):
            values = decoder.decode_frame(frame)

        now = time.time()
        if now >= next_print:
            values = decoder.values

            result = None

            speed = values.bsp if args.speed_source == 'bsp' else values.sog

            MS_TO_KNOTS = 1.943844

            if values.tws is not None and values.twa is not None and speed is not None:
                try:
                    tws_kn = values.tws * MS_TO_KNOTS

                    result = polar.calculate(tws_kn, values.twa, speed)
                    record = values.snapshot()

                    if result is not None:
                        record["polar_pct"] = result.polar_percent
                        record["tbs"] = result.tbs_kn
                        record["actual_vmg"] = result.actual_vmg_kn

                        record["target_twa"] = result.target_twa_deg
                        record["target_speed"] = result.target_speed_kn
                        record["target_vmg"] = result.target_vmg_kn
                        record["vmg_percent"] = compute_vmg_percent(result)
                    record["gwd_deg"] = compute_gwd_deg(values)
                    logger.log(record)
                    
                except Exception as exc:
                    print(f'Polar calculation error: {exc}', file=sys.stderr)
            print_status(values, result, args.speed_source, decoder.frames_seen, clear=not args.no_clear)
            next_print = now + period


if __name__ == '__main__':
    main()
