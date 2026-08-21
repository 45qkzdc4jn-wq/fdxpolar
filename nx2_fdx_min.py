
from dataclasses import dataclass
from typing import Dict, Iterable, Optional
from dataclasses import asdict
from datetime import datetime

def snapshot(self):

    d = asdict(self)

    d["timestamp"] = datetime.utcnow().isoformat()

    return d

import json

class SailLogger:

    def __init__(self, filename):

        self.fp = open(
            filename,
            "a",
            encoding="utf-8"
        )

    def log(self, values):

        json.dump(
            values.snapshot(),
            self.fp
        )

        self.fp.write("\n")
        self.fp.flush()

    def close(self):

        self.fp.close()

def u16le(data: bytes, offset: int = 0) -> int:
    return data[offset] | (data[offset + 1] << 8)


@dataclass
class Nx2Values:

    #
    # Vind
    #

    aws: Optional[float] = None
    awa: Optional[float] = None

    tws: Optional[float] = None
    twa: Optional[float] = None

    #
    # Fart
    #

    bsp: Optional[float] = None
    bsp_raw: Optional[int] = None

    sog: Optional[float] = None

    #
    # Kurs
    #

    cog: Optional[float] = None
    hdc: Optional[float] = None

    #
    # GPS
    #

    lat: Optional[float] = None
    lon: Optional[float] = None

    gps_time: Optional[str] = None

    #
    # Miljö
    #

    dep: Optional[float] = None

    #
    # Diagnostik
    #

    raw_070304: Optional[str] = None


class FdxMiniDecoder:
    """Minimal NX2/FDX decoder for the values needed by the polar engine.

    This is deliberately small and conservative. It does not try to decode the
    whole FDX protocol. It only extracts the headers found in the analysis:
      01 04 05 -> AWS/AWA
      12 04 16 -> TWS/TWA
      21 04 25 -> SOG/COG
      00 02 02 -> BSP/STW
      21 04 25 -> SOG/COG
      07 03 04 -> DEPTH
    
    """

    def __init__(self, bsp_scale: float = 0.1, bsp_offset: float = 0.0, depth_scale: float = 0.01):
        self.values = Nx2Values()
        self.bsp_scale = bsp_scale
        self.bsp_offset = bsp_offset
        self.depth_scale = depth_scale
        self.frames_seen: Dict[str, int] = {}

    def decode_frame(self, frame: bytes) -> Nx2Values:
        if len(frame) < 6 or frame[-1] != 0x81:
            return self.values
        header = bytes(frame[:3])
        body = bytes(frame[3:-1])
        key = header.hex().upper()
        self.frames_seen[key] = self.frames_seen.get(key, 0) + 1

        if header == b'\x01\x04\x05' and len(body) >= 4:
            aws_raw = u16le(body, 0)
            awa_raw = u16le(body, 2)
            self.values.aws = aws_raw * 0.01
            awa = awa_raw * 360.0 / 65536.0
            if awa > 180.0:
                awa -= 360.0
            self.values.awa = awa        

        elif header == b'\x12\x04\x16' and len(body) >= 4:
            tws_raw = u16le(body, 0)
            twa_raw = u16le(body, 2)
            self.values.tws = tws_raw * 0.01
            twa = twa_raw * 360.0 / 65536.0
            if twa > 180.0:
                twa -= 360.0
            self.values.twa = twa

        elif header == b'\x21\x04\x25' and len(body) >= 5:
            sog_raw = u16le(body, 0)
            if sog_raw >= 0xFFFE:
                self.values.sog = None
                self.values.cog = None
            else:
                self.values.sog = sog_raw * 0.01
                cog_raw = body[3]
            if cog_raw == 0xFF:
                self.values.cog = None
            else:
                self.values.cog = cog_raw * 360.0 / 255.0

        elif header == b'\x00\x02\x02' and len(body) >= 3:
            bsp_raw = u16le(body, 0)
            self.values.bsp_raw = bsp_raw
            self.values.bsp = bsp_raw / 100.0

        elif header == b'\x07\x03\x04' and len(body) >= 4:
            self.values.raw_070304 = frame.hex(' ').upper()
            self.values.dep = u16le(body, 0) * self.depth_scale

        """
        elif header == b'\x07\x03\x04' and len(body) >= 4:
            self.values.raw_070304 = frame.hex(' ').upper()
            # Known from the existing decoder as a DST200 group. Field layout
            # needs final live calibration. These defaults are intentionally
            # exposed via command-line options in live_polar.py.
            self.values.dep = u16le(body, 0) * self.depth_scale
            self.values.bsp_raw = body[2]
            self.values.bsp = body[2] * self.bsp_scale + self.bsp_offset
        """
        return self.values


class FrameAssembler:
    """Assemble selected FDX frames from a byte stream.

    Rather than trusting whatever bytes appear before the next 0x81, this
    assembler synchronizes on known headers and expected frame lengths. That is
    much more stable for live serial data and for capture files that contain
    startup traffic or bytes in both directions.
    """

    KNOWN_LENGTHS = {
        b'\x01\x04\x05': 9,   # AWS/AWA
        b'\x12\x04\x16': 9,   # TWS/TWA
        b'\x21\x04\x25': 9,   # SOG/COG
        b'\x00\x02\x02': 7,   # BSP/STW
        b'\x07\x03\x04': 8,   # DST200 depth/STW group, as in libfdx
        b'\x20\x08\x28': 13,  # GPS position, not decoded in MVP
        b'\x24\x07\x23': 12,  # GPS time, not decoded in MVP
    }

    def __init__(self, max_len: int = 64):
        self.buf = bytearray()
        self.max_len = max_len

    def feed(self, b: int) -> Iterable[bytes]:
        if isinstance(b, bytes):
            b = b[0]
        self.buf.append(b)
        if len(self.buf) > self.max_len:
            # Keep the tail, so a partial header can still survive.
            self.buf = self.buf[-3:]

        out = []
        while True:
            # Find earliest known header in buffer.
            positions = []
            for hdr in self.KNOWN_LENGTHS:
                idx = self.buf.find(hdr)
                if idx >= 0:
                    positions.append((idx, hdr))
            if not positions:
                # Keep at most two bytes, enough to complete a 3-byte header.
                self.buf = self.buf[-2:]
                break

            idx, hdr = min(positions, key=lambda x: x[0])
            if idx > 0:
                del self.buf[:idx]

            expected_len = self.KNOWN_LENGTHS[hdr]
            if len(self.buf) < expected_len:
                break

            candidate = bytes(self.buf[:expected_len])
            del self.buf[:expected_len]
            if candidate[-1] == 0x81:
                out.append(candidate)
            # If the candidate did not end in 0x81, keep looking.

        return out
