
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple, Optional


@dataclass
class PolarResult:
    mode: str
    tbs_kn: float
    polar_percent: Optional[float]
    actual_vmg_kn: float
    target_twa_deg: float
    target_speed_kn: float
    target_vmg_kn: float


class OrcPolar:
    """Reader and interpolation engine for simple ORC-style polar CSV files.

    Expected format:
        twa/tws;4;6;8;10;12;14;16;20;24
        52;4;5.45;6.51;...

    Sparse rows with one single non-zero cell are interpreted as ORC target rows:
      - TWA < 90  -> upwind target for that TWS
      - TWA > 90  -> downwind target for that TWS
    Dense rows are used for normal TBS interpolation.
    """

    def __init__(self, path: str, delimiter: str = ';'):
        self.path = Path(path)
        self.delimiter = delimiter
        self.tws_values: List[float] = []
        self.normal_rows: Dict[float, Dict[float, float]] = {}
        self.upwind_targets: Dict[float, Tuple[float, float]] = {}
        self.downwind_targets: Dict[float, Tuple[float, float]] = {}
        self.load()

    @staticmethod
    def _num(value: str) -> float:
        value = (value or '').strip().replace(',', '.')
        return float(value) if value else 0.0

    def load(self):
        with self.path.open(newline='', encoding='utf-8-sig') as f:
            rows = list(csv.reader(f, delimiter=self.delimiter))
        if not rows:
            raise ValueError(f'Polar file is empty: {self.path}')

        self.tws_values = [self._num(x) for x in rows[0][1:]]
        sparse_rows = []

        for row in rows[1:]:
            if not row or not row[0].strip():
                continue
            twa = self._num(row[0])
            speeds = [self._num(x) for x in row[1:]]
            # pad short rows
            speeds += [0.0] * max(0, len(self.tws_values) - len(speeds))
            non_zero = [(self.tws_values[i], speeds[i]) for i in range(len(self.tws_values)) if speeds[i] > 0.0]
            if len(non_zero) > 1:
                self.normal_rows[twa] = {self.tws_values[i]: speeds[i] for i in range(len(self.tws_values)) if speeds[i] > 0.0}
            elif len(non_zero) == 1:
                sparse_rows.append((twa, non_zero[0][0], non_zero[0][1]))

        for twa, tws, speed in sparse_rows:
            if twa < 90.0:
                self.upwind_targets[tws] = (twa, speed)
            else:
                self.downwind_targets[tws] = (twa, speed)

        if not self.normal_rows:
            raise ValueError('No dense polar rows found. Need rows with more than one non-zero speed value.')
        if not self.upwind_targets:
            raise ValueError('No upwind target rows found.')
        if not self.downwind_targets:
            raise ValueError('No downwind target rows found.')

    @staticmethod
    def _lerp(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
        if x1 == x0:
            return y0
        return y0 + (y1 - y0) * ((x - x0) / (x1 - x0))

    @staticmethod
    def _bounds(values: List[float], x: float) -> Tuple[float, float]:
        values = sorted(values)
        if x <= values[0]:
            return values[0], values[0]
        if x >= values[-1]:
            return values[-1], values[-1]
        for a, b in zip(values[:-1], values[1:]):
            if a <= x <= b:
                return a, b
        return values[-1], values[-1]

    def speed(self, tws_kn: float, twa_deg: float) -> float:
        """Bilinear interpolation of polar target boat speed in knots."""
        twa_abs = abs(float(twa_deg))
        twa_values = sorted(self.normal_rows.keys())
        twa0, twa1 = self._bounds(twa_values, twa_abs)

        def speed_at_tws(row_twa: float) -> float:
            row = self.normal_rows[row_twa]
            tws_available = sorted(row.keys())
            tws0, tws1 = self._bounds(tws_available, tws_kn)
            return self._lerp(tws_kn, tws0, tws1, row[tws0], row[tws1])

        s0 = speed_at_tws(twa0)
        s1 = speed_at_tws(twa1)
        return self._lerp(twa_abs, twa0, twa1, s0, s1)

    def target(self, tws_kn: float, downwind: bool) -> Tuple[float, float, float]:
        targets = self.downwind_targets if downwind else self.upwind_targets
        tws_values = sorted(targets.keys())
        tws0, tws1 = self._bounds(tws_values, tws_kn)
        twa0, speed0 = targets[tws0]
        twa1, speed1 = targets[tws1]
        target_twa = self._lerp(tws_kn, tws0, tws1, twa0, twa1)
        target_speed = self._lerp(tws_kn, tws0, tws1, speed0, speed1)
        target_vmg = abs(target_speed * math.cos(math.radians(target_twa)))
        return target_twa, target_speed, target_vmg

    def calculate(self, tws_kn: float, twa_deg: float, boat_speed_kn: float) -> PolarResult:
        twa_abs = abs(float(twa_deg))
        downwind = twa_abs > 90.0
        tbs = self.speed(tws_kn, twa_abs)
        polar_percent = (boat_speed_kn / tbs * 100.0) if tbs > 0.0 else None
        actual_vmg = abs(boat_speed_kn * math.cos(math.radians(twa_abs)))
        target_twa, target_speed, target_vmg = self.target(tws_kn, downwind=downwind)
        return PolarResult(
            mode='downwind' if downwind else 'upwind',
            tbs_kn=tbs,
            polar_percent=polar_percent,
            actual_vmg_kn=actual_vmg,
            target_twa_deg=target_twa,
            target_speed_kn=target_speed,
            target_vmg_kn=target_vmg,
        )
