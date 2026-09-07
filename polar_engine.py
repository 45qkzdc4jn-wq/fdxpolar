import csv, math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple, Optional

@dataclass
class PolarResult:
    mode:str
    tbs_kn:float
    polar_percent:Optional[float]
    actual_vmg_kn:float
    target_twa_deg:float
    target_speed_kn:float
    target_vmg_kn:float

class BasePolar:
    @staticmethod
    def _lerp(x,x0,x1,y0,y1):
        if x1==x0: return y0
        return y0+(y1-y0)*((x-x0)/(x1-x0))

    @staticmethod
    def _bounds(values,x):
        values=sorted(values)
        if x<=values[0]: return values[0],values[0]
        if x>=values[-1]: return values[-1],values[-1]
        for a,b in zip(values[:-1],values[1:]):
            if a<=x<=b: return a,b
        return values[-1],values[-1]

    def calculate(self,tws_kn,twa_deg,boat_speed_kn):
        twa_abs=abs(float(twa_deg))
        downwind=twa_abs>90.0
        tbs=self.speed(tws_kn,twa_abs)
        polar_percent=(boat_speed_kn/tbs*100.0) if tbs>0 else None
        actual_vmg=abs(boat_speed_kn*math.cos(math.radians(twa_abs)))
        target_twa,target_speed,target_vmg=self.target(tws_kn,downwind)
        return PolarResult(downwind and 'downwind' or 'upwind',tbs,polar_percent,actual_vmg,target_twa,target_speed,target_vmg)

class OrcPolar(BasePolar):
    def __init__(self,path:str,delimiter=';'):
        self.path=Path(path); self.delimiter=delimiter
        self.tws_values=[]; self.normal_rows={}; self.upwind_targets={}; self.downwind_targets={}
        self.load()

    def _num(self,v):
        v=(v or '').strip().replace(',','.')
        return float(v) if v else 0.0

    @staticmethod
    def _pick_delimiter(text:str, default:str=';') -> str:
        first_line = text.splitlines()[0] if text else ''
        if first_line.count(',') > first_line.count(';'):
            return ','
        return default

    @staticmethod
    def _label(value:str) -> str:
        return str(value or '').strip().lower()

    def _load_tabular_orc(self, rows):
        if not rows:
            return

        self.tws_values=[self._num(x) for x in rows[0][1:] if str(x).strip()]

        beat_angles=None
        beat_vmg=None
        run_vmg=None
        gybe_angles=None

        for row in rows[1:]:
            if not row:
                continue
            key = self._label(row[0])
            vals = [self._num(x) for x in row[1:len(self.tws_values)+1]]

            if key.startswith('beat angles'):
                beat_angles = vals
                continue
            if key.startswith('beat vmg'):
                beat_vmg = vals
                continue
            if key.startswith('run vmg'):
                run_vmg = vals
                continue
            if key.startswith('gybe angles'):
                gybe_angles = vals
                continue

            try:
                twa = self._num(row[0])
            except Exception:
                continue

            row_map = {}
            for i, tws in enumerate(self.tws_values):
                speed = vals[i] if i < len(vals) else 0.0
                if speed > 0:
                    row_map[tws] = speed
            if row_map:
                self.normal_rows[twa] = row_map

        if beat_angles and beat_vmg:
            for i, tws in enumerate(self.tws_values):
                if i >= len(beat_angles) or i >= len(beat_vmg):
                    continue
                twa = beat_angles[i]
                vmg = beat_vmg[i]
                c = math.cos(math.radians(twa))
                if abs(c) < 1e-9:
                    continue
                speed = vmg / abs(c)
                if speed > 0:
                    self.upwind_targets[tws] = (twa, speed)

        if gybe_angles and run_vmg:
            for i, tws in enumerate(self.tws_values):
                if i >= len(gybe_angles) or i >= len(run_vmg):
                    continue
                twa = gybe_angles[i]
                vmg = run_vmg[i]
                c = math.cos(math.radians(twa))
                if abs(c) < 1e-9:
                    continue
                speed = vmg / abs(c)
                if speed > 0:
                    self.downwind_targets[tws] = (twa, speed)

    def _load_legacy_sparse_orc(self, rows):
        self.tws_values=[self._num(x) for x in rows[0][1:]]
        sparse=[]
        for row in rows[1:]:
            if not row or not row[0].strip():
                continue
            twa=self._num(row[0]); speeds=[self._num(x) for x in row[1:]]
            speeds += [0.0]*max(0,len(self.tws_values)-len(speeds))
            nz=[(self.tws_values[i],speeds[i]) for i in range(len(self.tws_values)) if speeds[i]>0]
            if len(nz)>1:
                self.normal_rows[twa]={self.tws_values[i]:speeds[i] for i in range(len(self.tws_values)) if speeds[i]>0}
            elif len(nz)==1:
                sparse.append((twa,nz[0][0],nz[0][1]))
        for twa,tws,speed in sparse:
            (self.upwind_targets if twa<90 else self.downwind_targets)[tws]=(twa,speed)

    def load(self):
        text = self.path.read_text(encoding='utf-8-sig')
        delim = self._pick_delimiter(text, self.delimiter)
        rows = list(csv.reader(text.splitlines(), delimiter=delim))
        if not rows:
            return

        first_label = self._label(rows[0][0]) if rows[0] else ''
        if first_label.startswith('wind velocity'):
            self._load_tabular_orc(rows)
        else:
            self._load_legacy_sparse_orc(rows)

    def speed(self,tws_kn,twa_deg):
        twa0,twa1=self._bounds(sorted(self.normal_rows.keys()),twa_deg)
        def sat(row_twa):
            row=self.normal_rows[row_twa]
            t0,t1=self._bounds(sorted(row.keys()),tws_kn)
            return self._lerp(tws_kn,t0,t1,row[t0],row[t1])
        s0,s1=sat(twa0),sat(twa1)
        return self._lerp(twa_deg,twa0,twa1,s0,s1)

    def target(self,tws_kn,downwind):
        targets=self.downwind_targets if downwind else self.upwind_targets
        t0,t1=self._bounds(sorted(targets.keys()),tws_kn)
        twa0,s0=targets[t0]; twa1,s1=targets[t1]
        twa=self._lerp(tws_kn,t0,t1,twa0,twa1); speed=self._lerp(tws_kn,t0,t1,s0,s1)
        return twa,speed,abs(speed*math.cos(math.radians(twa)))

class Nx2Polar(BasePolar):
    def __init__(self,path:str):
        self.path=Path(path)
        self.rows={}
        self.load()

    def load(self):
        lines=[l.strip() for l in self.path.open(encoding='utf-8',errors='ignore') if l.strip()]
        for line in lines[1:]:
            p=line.split()
            if len(p) < 3:
                continue
            tws=float(p[0])
            pts=[]
            vals=list(map(float,p[1:]))
            # NX2 rows are TBS/TWA pairs.
            for i in range(0,len(vals)-1,2):
                tbs=vals[i]
                twa=vals[i+1]
                pts.append((twa,tbs))
            pts.sort(key=lambda point: point[0])
            if pts:
                self.rows[tws]=pts

    def speed(self, tws_kn, twa_deg):
        if not self.rows:
            return 0.0

        tws_values=sorted(self.rows.keys())
        tws0,tws1=self._bounds(tws_values,tws_kn)

        def speed_at_twa(row_points,twa):
            angles=[angle for angle,_ in row_points]
            a0,a1=self._bounds(angles,twa)
            s0=next(speed for angle,speed in row_points if angle==a0)
            s1=next(speed for angle,speed in row_points if angle==a1)
            return self._lerp(twa,a0,a1,s0,s1)

        s0=speed_at_twa(self.rows[tws0],twa_deg)
        s1=speed_at_twa(self.rows[tws1],twa_deg)
        return self._lerp(tws_kn,tws0,tws1,s0,s1)

    def target(self,tws_kn,downwind):
        if not self.rows:
            return 0.0,0.0,0.0

        tws_values=sorted(self.rows.keys())
        t0,t1=self._bounds(tws_values,tws_kn)

        row0=self.rows[t0]
        row1=self.rows[t1]
        twa0,s0=(row0[-1] if downwind else row0[0])
        twa1,s1=(row1[-1] if downwind else row1[0])
        twa=self._lerp(tws_kn,t0,t1,twa0,twa1)
        speed=self._lerp(tws_kn,t0,t1,s0,s1)
        return twa,speed,abs(speed*math.cos(math.radians(twa)))
