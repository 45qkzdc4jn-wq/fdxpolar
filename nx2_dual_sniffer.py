#!/usr/bin/env python3

import argparse
import datetime
import os
import select
import serial
import sys
import time


def now_wall():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def ascii_preview(data: bytes) -> str:
    out = []
    for b in data:
        if 32 <= b <= 126:
            out.append(chr(b))
        elif b == 13:
            out.append("\\r")
        elif b == 10:
            out.append("\\n")
        elif b == 9:
            out.append("\\t")
        else:
            out.append(".")
    return "".join(out)


def hex_preview(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def open_serial(port, baud):
    ser = serial.Serial(
        port=port,
        baudrate=baud,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0,
        xonxoff=False,
        rtscts=False,
        dsrdtr=False,
    )

    try:
        ser.setDTR(False)
        ser.setRTS(False)
    except Exception:
        pass

    return ser


def log_line(logfile, direction, data, baud):
    ts = now_wall()
    line = (
        f"{ts} | {direction:<16} | {baud:5d} baud | "
        f"{len(data):4d} bytes | HEX: {hex_preview(data)} | ASCII: {ascii_preview(data)}"
    )

    print(line, flush=True)
    logfile.write(line + "\n")
    logfile.flush()


def main():
    parser = argparse.ArgumentParser(
        description="Dual RS-232 sniffer for Nexus NX2 / FDX / NMEA traffic"
    )

    parser.add_argument(
        "--pc-to-nx",
        default="/dev/ttyUSB0",
        help="Sniffer port that sees PC/Nexus Race -> NX2 server",
    )

    parser.add_argument(
        "--nx-to-pc",
        default="/dev/ttyUSB1",
        help="Sniffer port that sees NX2 server -> PC/Nexus Race",
    )

    parser.add_argument(
        "--baud",
        type=int,
        default=4800,
        help="Initial baudrate, normally 4800",
    )

    parser.add_argument(
        "--fdx-baud",
        type=int,
        default=19200,
        help="Baudrate to switch to after $PSILFDX,,R, normally 19200",
    )

    parser.add_argument(
        "--auto-fdx-switch",
        action="store_true",
        help="Automatically switch both sniffer ports to --fdx-baud after seeing $PSILFDX,,R",
    )

    parser.add_argument(
        "--log",
        default="nx2_merged_sniff.log",
        help="Merged text log file",
    )

    parser.add_argument(
        "--raw-pc-to-nx",
        default="pc_to_nx.raw",
        help="Raw binary log for PC/Nexus Race -> NX2 server",
    )

    parser.add_argument(
        "--raw-nx-to-pc",
        default="nx_to_pc.raw",
        help="Raw binary log for NX2 server -> PC/Nexus Race",
    )

    args = parser.parse_args()

    current_baud = args.baud
    fdx_switched = False
    rolling_pc_to_nx = b""

    print()
    print("NX2 dual RS-232 sniffer")
    print("=======================")
    print(f"PC/Nexus Race -> NX2 : {args.pc_to_nx}")
    print(f"NX2 -> PC/Nexus Race : {args.nx_to_pc}")
    print(f"Initial baud         : {args.baud}")
    print(f"Auto FDX switch      : {args.auto_fdx_switch}")
    print(f"FDX baud             : {args.fdx_baud}")
    print(f"Text log             : {args.log}")
    print()

    ser_pc_to_nx = open_serial(args.pc_to_nx, current_baud)
    ser_nx_to_pc = open_serial(args.nx_to_pc, current_baud)

    with open(args.log, "a", buffering=1) as logfile, \
         open(args.raw_pc_to_nx, "ab") as raw_pc, \
         open(args.raw_nx_to_pc, "ab") as raw_nx:

        logfile.write("\n")
        logfile.write("===== New capture started =====\n")
        logfile.write(f"Start time: {now_wall()}\n")
        logfile.write(f"PC/Nexus Race -> NX2: {args.pc_to_nx}\n")
        logfile.write(f"NX2 -> PC/Nexus Race: {args.nx_to_pc}\n")
        logfile.write(f"Initial baud: {args.baud}\n")
        logfile.write(f"Auto FDX switch: {args.auto_fdx_switch}\n")
        logfile.write(f"FDX baud: {args.fdx_baud}\n")
        logfile.write("\n")
        logfile.flush()

        print("Listening. Press Ctrl-C to stop.")
        print()

        try:
            while True:
                readable, _, _ = select.select(
                    [ser_pc_to_nx.fileno(), ser_nx_to_pc.fileno()],
                    [],
                    [],
                    0.2,
                )

                for fd in readable:
                    if fd == ser_pc_to_nx.fileno():
                        data = ser_pc_to_nx.read(4096)
                        if not data:
                            continue

                        raw_pc.write(data)
                        raw_pc.flush()

                        log_line(logfile, "PC->NX2", data, current_baud)

                        rolling_pc_to_nx += data
                        rolling_pc_to_nx = rolling_pc_to_nx[-256:]

                        if (
                            args.auto_fdx_switch
                            and not fdx_switched
                            and b"$PSILFDX,,R" in rolling_pc_to_nx
                        ):
                            print()
                            print(
                                f"{now_wall()} | Detected $PSILFDX,,R, switching sniffers to {args.fdx_baud} baud"
                            )
                            logfile.write(
                                f"{now_wall()} | EVENT | Detected $PSILFDX,,R, switching sniffers to {args.fdx_baud} baud\n"
                            )
                            logfile.flush()

                            time.sleep(0.02)

                            ser_pc_to_nx.baudrate = args.fdx_baud
                            ser_nx_to_pc.baudrate = args.fdx_baud

                            current_baud = args.fdx_baud
                            fdx_switched = True

                    elif fd == ser_nx_to_pc.fileno():
                        data = ser_nx_to_pc.read(4096)
                        if not data:
                            continue

                        raw_nx.write(data)
                        raw_nx.flush()

                        log_line(logfile, "NX2->PC", data, current_baud)

        except KeyboardInterrupt:
            print()
            print("Stopping capture...")

        finally:
            logfile.write(f"\nStop time: {now_wall()}\n")
            logfile.write("===== Capture stopped =====\n")
            logfile.flush()

            ser_pc_to_nx.close()
            ser_nx_to_pc.close()

            print("Done.")


if __name__ == "__main__":
    main()