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

    def load(self):
        rows=list(csv.reader(self.path.open(encoding='utf-8-sig'),delimiter=self.delimiter))
        self.tws_values=[self._num(x) for x in rows[0][1:]]
        sparse=[]
        for row in rows[1:]:
            if not row or not row[0].strip(): continue
            twa=self._num(row[0]); speeds=[self._num(x) for x in row[1:]]
            speeds += [0.0]*max(0,len(self.tws_values)-len(speeds))
            nz=[(self.tws_values[i],speeds[i]) for i in range(len(self.tws_values)) if speeds[i]>0]
            if len(nz)>1:
                self.normal_rows[twa]={self.tws_values[i]:speeds[i] for i in range(len(self.tws_values)) if speeds[i]>0}
            elif len(nz)==1:
                sparse.append((twa,nz[0][0],nz[0][1]))
        for twa,tws,speed in sparse:
            (self.upwind_targets if twa<90 else self.downwind_targets)[tws]=(twa,speed)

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
            tws=float(p[0])
            pts=[]
            vals=list(map(float,p[1:]))
            for i in range(0,len(vals),2):
                pts.append((vals[i+1],vals[i])) # (twa,tbs)
            self.rows[tws]=pts

    def speed(self, tws_kn, twa_deg):
        tws0, tws1 = self._bounds(
            self.tws_values,
            tws_kn
        )

        def interpolate_twa(grid_tws):
            points = []

            # Lägg till optimal krysspunkt.
            if grid_tws in self.upwind_targets:
                points.append(
                    self.upwind_targets[grid_tws]
                )

            # Lägg till de vanliga polarvärdena.
            for row_twa, row in self.normal_rows.items():
                if grid_tws in row:
                    points.append(
                        (row_twa, row[grid_tws])
                    )

            # Lägg till optimal undanvindspunkt.
            if grid_tws in self.downwind_targets:
                points.append(
                    self.downwind_targets[grid_tws]
                )

            if not points:
                return 0.0

            points.sort(key=lambda point: point[0])

            angles = [
                angle
                for angle, speed in points
            ]

            twa0, twa1 = self._bounds(
                angles,
                twa_deg
            )

            speed0 = next(
                speed
                for angle, speed in points
                if angle == twa0
            )

            speed1 = next(
                speed
                for angle, speed in points
                if angle == twa1
            )

            return self._lerp(
                twa_deg,
                twa0,
                twa1,
                speed0,
                speed1
            )

        speed0 = interpolate_twa(tws0)
        speed1 = interpolate_twa(tws1)

        return self._lerp(
            tws_kn,
            tws0,
            tws1,
            speed0,
            speed1
        )

    def target(self,tws_kn,downwind):
        t0,t1=self._bounds(sorted(self.rows.keys()),tws_kn)
        idx=8 if downwind else 0
        twa0,s0=self.rows[t0][idx]
        twa1,s1=self.rows[t1][idx]
        twa=self._lerp(tws_kn,t0,t1,twa0,twa1)
        speed=self._lerp(tws_kn,t0,t1,s0,s1)
        return twa,speed,abs(speed*math.cos(math.radians(twa)))
