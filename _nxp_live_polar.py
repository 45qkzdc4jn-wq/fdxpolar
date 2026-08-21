#!/usr/bin/env python3
import argparse
import re
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

from nx2_fdx_min import FdxMiniDecoder, FrameAssembler
from polar_engine import OrcPolar, Nx2Polar


def iter_log_bytes(path: str, direction: str = 'NX2->PC') -> Iterable[int]:
    """Read HEX bytes from the capture log for offline testing."""
    rex = re.compile(r'HEX: ([0-9A-Fa-f]{2})')
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if direction and direction not in line:
                continue
            m = rex.search(line)
            if m:
                yield int(m.group(1), 16)


def iter_serial_bytes(port: str, initial_baud: int, fdx_baud: int, send_fdx_request: bool) -> Iterable[int]:
    try:
        import serial
    except ImportError as exc:
        raise SystemExit('pyserial is missing. Install with: pip install pyserial') from exc

    ser = serial.Serial(port=port, baudrate=initial_baud, timeout=0.2)
    try:
        if send_fdx_request:
            # Found in the existing libfdx interface as the NX2 FDX mode request.
            ser.write(b'$PSILFDX,,R\r\n')
            ser.flush()
            time.sleep(0.5)
        if fdx_baud != initial_baud:
            ser.baudrate = fdx_baud
            time.sleep(0.2)
        while True:
            chunk = ser.read(1)
            if chunk:
                yield chunk[0]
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
    print(f'AWS: {fmt(values.aws, " kn")}    AWA: {fmt(values.awa, " deg")}')
    print(f'TWS: {fmt(values.tws, " kn")}    TWA: {fmt(values.twa, " deg")}')
    print(f'BSP: {fmt(values.bsp, " kn")}    SOG: {fmt(values.sog, " kn")}    COG: {fmt(values.cog, " deg")}')
    print(f'DEP: {fmt(values.dep, " m")}     BSP raw: {values.bsp_raw if values.bsp_raw is not None else "-"}')
    if values.raw_070304:
        print(f'07 03 04 raw: {values.raw_070304}')
    print('')
    if result is None:
        print('Waiting for TWS, TWA and selected boat speed...')
    else:
        pct = '-' if result.polar_percent is None else f'{result.polar_percent:5.1f} %'
        print(f'Polar mode:       {result.mode}')
        print(f'Speed source:     {speed_source.upper()}')
        print(f'TBS:              {result.tbs_kn:5.2f} kn')
        print(f'Polar %:          {pct}')
        print(f'Actual VMG:       {result.actual_vmg_kn:5.2f} kn')
        print(f'Target TWA:       {result.target_twa_deg:5.1f} deg')
        print(f'Target speed:     {result.target_speed_kn:5.2f} kn')
        print(f'Target VMG:       {result.target_vmg_kn:5.2f} kn')
    print('')
    if frame_counts:
        top = sorted(frame_counts.items(), key=lambda kv: kv[1], reverse=True)[:8]
        print('Frames:', '  '.join(f'{k}:{v}' for k, v in top))
    sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description='NX2 live polar calculator MVP')
    ap.add_argument('--polar', default='polar.csv', help='ORC polar CSV file')
    ap.add_argument('--port', default='/dev/ttyUSB0', help='Serial port for live NX2')
    ap.add_argument('--initial-baud', type=int, default=4800)
    ap.add_argument('--fdx-baud', type=int, default=19200)
    ap.add_argument('--no-fdx-request', action='store_true', help='Do not send $PSILFDX,,R at startup')
    ap.add_argument('--simulate-log', help='Use captured still_5.log instead of serial')
    ap.add_argument('--speed-source', choices=['bsp', 'sog'], default='bsp')
    ap.add_argument('--bsp-scale', type=float, default=0.1, help='BSP = raw_byte * scale + offset. Calibrate live.')
    ap.add_argument('--bsp-offset', type=float, default=0.0)
    ap.add_argument('--depth-scale', type=float, default=0.01)
    ap.add_argument('--update-rate', type=float, default=1.0, help='Screen update rate in Hz')
    ap.add_argument('--no-clear', action='store_true', help='Do not clear screen before each update')
    args = ap.parse_args()

    polar = Nx2Polar(args.polar) if args.polar.lower().endswith(('.nxp','.txt')) else OrcPolar(args.polar)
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
            if values.tws is not None and values.twa is not None and speed is not None:
                try:
                    result = polar.calculate(values.tws, values.twa, speed)
                except Exception as exc:
                    print(f'Polar calculation error: {exc}', file=sys.stderr)
            print_status(values, result, args.speed_source, decoder.frames_seen, clear=not args.no_clear)
            next_print = now + period


if __name__ == '__main__':
    main()
