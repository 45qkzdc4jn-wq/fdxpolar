#!/usr/bin/env python3
import argparse
import asyncio
from concurrent.futures import thread
import contextlib
import csv
import json
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from live_polar import iter_log_bytes, iter_serial_bytes
from nx2_fdx_min import FdxMiniDecoder, FrameAssembler
from polar_engine import Nx2Polar, OrcPolar

MS_TO_KNOTS = 1.943844


class CsvStateLogger:
    def __init__(self, path: str):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fp = self.path.open("a", newline="", encoding="utf-8")
        self.writer: Optional[csv.DictWriter] = None
        self.fieldnames: List[str] = []

    def write(self, row: Dict[str, Any]):
        if self.writer is None:
            self.fieldnames = list(row.keys())
            self.writer = csv.DictWriter(self.fp, fieldnames=self.fieldnames, extrasaction="ignore")
            if self.fp.tell() == 0:
                self.writer.writeheader()

        self.writer.writerow({key: row.get(key) for key in self.fieldnames})
        self.fp.flush()

    def close(self):
        self.fp.close()


class PT2Filter:
    def __init__(self):
        self._y1: Optional[float] = None
        self._y2: Optional[float] = None

    def reset(self):
        self._y1 = None
        self._y2 = None

    def apply(self, value: float, dt_s: float, tau_s: float) -> float:
        x = float(value)
        if self._y1 is None or self._y2 is None:
            self._y1 = x
            self._y2 = x
            return x

        if tau_s <= 0.0 or dt_s <= 0.0:
            self._y1 = x
            self._y2 = x
            return x

        alpha = dt_s / (tau_s + dt_s)
        alpha = max(0.0, min(1.0, alpha))
        self._y1 += alpha * (x - self._y1)
        self._y2 += alpha * (self._y1 - self._y2)
        return self._y2


class PolarLiveService:

    GPS_TIMEOUT_S = 3.0
    AUTO_LOG_FILTER_S = 5.0
    AUTO_LOG_STOP_IDLE_S = 10.0 * 60.0

    BASE_CYCLE_HEADERS = {
        b"\x01\x04\x05",  # AWS/AWA
        b"\x12\x04\x16",  # TWS/TWA
        b"\x00\x02\x02",  # BSP
        b"\x07\x03\x04",  # DEPTH
    }
    OPTIONAL_CYCLE_HEADERS = {
        b"\x21\x04\x25",  # SOG/COG
        b"\x20\x08\x28",  # GPS position
        b"\x24\x07\x23",  # GPS time
    }

    DEFAULT_DAMPING_FACTORS = {
        "tbs_kn": 1.0,
        "polar_percent": 1.0,
        "actual_vmg_kn": 1.0,
        "target_twa_deg": 0.0,
        "target_speed_kn": 0.0,
        "target_vmg_kn": 0.0,
    }

    MAX_VALUE_KEYS = (
        "tws",
        "sog",
        "bsp",
        "actual_vmg_kn",
    )

    LOG_SELECTABLE_FIELDS = (
        "updated_at",
        "aws",
        "aws_kn",
        "awa",
        "tws",
        "tws_kn",
        "twa",
        "bsp",
        "sog",
        "total_distance_nm",
        "total_distance_raw",
        "selected_speed_kn",
        "cog",
        "gwd_deg",
        "dep",
        "temp_c",
        "lat",
        "lon",
        "lat_raw",
        "lon_raw",
        "gps_time",
        "mode",
        "tbs_kn",
        "polar_percent",
        "vmg_percent",
        "actual_vmg_kn",
        "target_twa_deg",
        "target_speed_kn",
        "target_vmg_kn",
    )
    DEFAULT_LOG_FIELDS = LOG_SELECTABLE_FIELDS

    @classmethod
    def normalize_damping_factors(cls, raw: Any) -> Dict[str, float]:
        source = raw if isinstance(raw, dict) else {}
        out: Dict[str, float] = {}
        for key, default in cls.DEFAULT_DAMPING_FACTORS.items():
            try:
                value = float(source.get(key, default))
            except (TypeError, ValueError):
                value = float(default)
            out[key] = max(0.0, min(8.0, value))
        return out

    @classmethod
    def normalize_log_fields(cls, raw: Any) -> List[str]:
        allowed = set(cls.LOG_SELECTABLE_FIELDS)
        source = raw if isinstance(raw, list) else list(cls.DEFAULT_LOG_FIELDS)

        normalized: List[str] = []
        seen: set[str] = set()
        for item in source:
            key = str(item).strip()
            if key in allowed and key not in seen:
                normalized.append(key)
                seen.add(key)

        if not normalized:
            return list(cls.DEFAULT_LOG_FIELDS)
        return normalized

    def __init__(
        self,
        polar_dir: str,
        polar_path: str,
        source_mode: str,
        serial_port: str,
        initial_baud: int,
        fdx_baud: int,
        send_fdx_request: bool,
        wait_for_initial_stream: bool,
        initial_stream_timeout_s: float,
        initial_stream_min_bytes: int,
        post_switch_warmup_s: float,
        stream_stale_timeout_s: float,
        simulate_log: Optional[str],
        playback_speed: float,
        speed_source: str,
        bsp_scale: float,
        bsp_offset: float,
        depth_scale: float,
        update_rate: float,
        orc_tn_factor: float,
        damping_enabled: bool,
        damping_tau_s: float,
        gps_time_sync_enabled: bool,
        gps_time_sync_use_sudo: bool,
        gps_time_sync_method: str,
        gps_time_sync_threshold_s: float,
        gps_time_sync_cooldown_s: float,
        csv_log_path: Optional[str],
        log_rate: float,
        log_fields: Optional[List[str]] = None,
        auto_logging_enabled: bool = False,
        max_values_path: str = "defaults/max_values.json",
    ):
        self.polar_dir = Path(polar_dir).resolve()
        self.polar_dir.mkdir(parents=True, exist_ok=True)
        self.polar_file = ""
        self.polar = None
        self._set_polar_file_from_path(polar_path)

        self.source_mode = source_mode
        self.serial_port = serial_port
        self.initial_baud = initial_baud
        self.fdx_baud = fdx_baud
        self.send_fdx_request = send_fdx_request
        self.wait_for_initial_stream = bool(wait_for_initial_stream)
        self.initial_stream_timeout_s = max(float(initial_stream_timeout_s), 0.0)
        self.initial_stream_min_bytes = max(int(initial_stream_min_bytes), 0)
        self.post_switch_warmup_s = max(float(post_switch_warmup_s), 0.0)
        self.stream_stale_timeout_s = max(float(stream_stale_timeout_s), 0.5)
        self.simulate_log = simulate_log
        self.playback_speed = max(playback_speed, 0.1)

        self.speed_source = speed_source
        self.update_rate = max(update_rate, 0.2)
        self.orc_tn_factor = max(0.5, min(1.5, float(orc_tn_factor)))
        self.damping_enabled = bool(damping_enabled)
        self.damping_tau_s = max(float(damping_tau_s), 0.0)
        self.damping_factors = self.normalize_damping_factors(None)
        self.gps_time_sync_enabled = bool(gps_time_sync_enabled)
        self.gps_time_sync_use_sudo = bool(gps_time_sync_use_sudo)
        self.gps_time_sync_method = str(gps_time_sync_method).strip().lower()
        if self.gps_time_sync_method not in {"date", "timedatectl"}:
            self.gps_time_sync_method = "date"
        self.gps_time_sync_threshold_s = max(float(gps_time_sync_threshold_s), 0.5)
        self.gps_time_sync_cooldown_s = max(float(gps_time_sync_cooldown_s), 5.0)
        self.log_rate = float(log_rate)
        self.log_fields = self.normalize_log_fields(log_fields)
        self.auto_logging_enabled = bool(auto_logging_enabled)
        candidate_max_path = Path(max_values_path).expanduser().resolve()
        if candidate_max_path.exists() and candidate_max_path.is_dir():
            candidate_max_path = candidate_max_path / "max_values.json"

        parent_dir = candidate_max_path.parent
        if parent_dir.exists() and not parent_dir.is_dir():
            candidate_max_path = (Path.cwd() / "max_values.json").resolve()
            parent_dir = candidate_max_path.parent

        parent_dir.mkdir(parents=True, exist_ok=True)
        self.max_values_path = candidate_max_path
        self._max_values_ram = self._empty_max_values()
        self._max_values_persistent = self._load_persistent_max_values()

        self.decoder = FdxMiniDecoder(bsp_scale=bsp_scale, bsp_offset=bsp_offset, depth_scale=depth_scale)
        self.assembler = FrameAssembler()

        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.csv_logger = CsvStateLogger(csv_log_path) if csv_log_path else None
        self._cycle_seen_headers: set[bytes] = set()
        # self._cycle_required_headers: set[bytes] = set(self.BASE_CYCLE_HEADERS)
        self._damping_last_ts: Optional[float] = None
        self._warmup_until_monotonic: Optional[float] = None
        self._last_valid_frame_monotonic: Optional[float] = None
        self._serial_health = "warming" if self.source_mode == "serial" else "ok"
        self._seconds_since_valid_frame: Optional[float] = None
        self._pt2_filters = {
            "tbs_kn": PT2Filter(),
            "polar_percent": PT2Filter(),
            "actual_vmg_kn": PT2Filter(),
            "target_twa_deg": PT2Filter(),
            "target_speed_kn": PT2Filter(),
            "target_vmg_kn": PT2Filter(),
        }
        self._gps_sync_last_attempt_monotonic: Optional[float] = None
        self._gps_sync_last_attempt_at: Optional[str] = None
        self._gps_sync_last_success_at: Optional[str] = None
        self._gps_sync_last_status = "disabled" if not self.gps_time_sync_enabled else "idle"
        self._gps_sync_last_error: Optional[str] = None
        self._gps_sync_last_offset_s: Optional[float] = None
        self._auto_motion_state = False
        self._auto_motion_state_since = time.monotonic()
        self._auto_motion_candidate_state: Optional[bool] = None
        self._auto_motion_candidate_since: Optional[float] = None
        self._auto_logging_active_session = False

        self._seq = 0
        self._state: Dict[str, Any] = {
            "status": "starting",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "polar_file": self.polar_file,
            "speed_source": self.speed_source,
            "update_rate": self.update_rate,
            "orc_tn_factor": self.orc_tn_factor,
            "damping_enabled": self.damping_enabled,
            "damping_tau_s": self.damping_tau_s,
            "damping_factors": dict(self.damping_factors),
            "gps_time_sync_enabled": self.gps_time_sync_enabled,
            "gps_time_sync_use_sudo": self.gps_time_sync_use_sudo,
            "gps_time_sync_method": self.gps_time_sync_method,
            "gps_time_sync_threshold_s": self.gps_time_sync_threshold_s,
            "gps_time_sync_cooldown_s": self.gps_time_sync_cooldown_s,
            "gps_time_sync_last_attempt_at": self._gps_sync_last_attempt_at,
            "gps_time_sync_last_success_at": self._gps_sync_last_success_at,
            "gps_time_sync_last_status": self._gps_sync_last_status,
            "gps_time_sync_last_error": self._gps_sync_last_error,
            "gps_time_sync_last_offset_s": self._gps_sync_last_offset_s,
            "auto_logging_enabled": self.auto_logging_enabled,
            "auto_logging_active_session": self._auto_logging_active_session,
            "serial_health": self._serial_health,
            "seconds_since_valid_frame": self._seconds_since_valid_frame,
            "log_fields": list(self.log_fields),
            "max_values_ram": dict(self._max_values_ram),
            "max_values_persistent": dict(self._max_values_persistent),
            "frames_seen": {},
        }

    @classmethod
    def _empty_max_values(cls) -> Dict[str, Optional[float]]:
        return {key: None for key in cls.MAX_VALUE_KEYS}

    @classmethod
    def _normalize_max_values(cls, raw: Any) -> Dict[str, Optional[float]]:
        source = raw if isinstance(raw, dict) else {}
        out = cls._empty_max_values()
        for key in cls.MAX_VALUE_KEYS:
            value = source.get(key)
            if value is None:
                continue
            try:
                out[key] = float(value)
            except (TypeError, ValueError):
                out[key] = None
        return out

    def _load_persistent_max_values(self) -> Dict[str, Optional[float]]:
        try:
            raw = json.loads(self.max_values_path.read_text(encoding="utf-8"))
        except Exception:
            return self._empty_max_values()

        if isinstance(raw, dict) and isinstance(raw.get("values"), dict):
            return self._normalize_max_values(raw.get("values"))
        return self._normalize_max_values(raw)

    def _save_persistent_max_values(self, values: Dict[str, Optional[float]]):
        payload = {
            "values": values,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        tmp_path = self.max_values_path.with_suffix(self.max_values_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self.max_values_path)

    def _current_max_sources(self, result) -> Dict[str, Optional[float]]:
        values = self.decoder.values
        return {
            "tws": None if values.tws is None else float(values.tws),
            "sog": None if values.sog is None else float(values.sog),
            "bsp": None if values.bsp is None else float(values.bsp),
            "actual_vmg_kn": None if result is None or result.actual_vmg_kn is None else float(result.actual_vmg_kn),
        }

    def _update_max_values(self, result):
        current = self._current_max_sources(result)
        changed_persistent = False
        persistent_snapshot: Optional[Dict[str, Optional[float]]] = None

        with self._lock:
            for key, value in current.items():
                if value is None:
                    continue
                prev_ram = self._max_values_ram.get(key)
                if prev_ram is None or value > prev_ram:
                    self._max_values_ram[key] = value

                prev_persistent = self._max_values_persistent.get(key)
                if prev_persistent is None or value > prev_persistent:
                    self._max_values_persistent[key] = value
                    changed_persistent = True

            self._state["max_values_ram"] = dict(self._max_values_ram)
            self._state["max_values_persistent"] = dict(self._max_values_persistent)

            if changed_persistent:
                persistent_snapshot = dict(self._max_values_persistent)

        if changed_persistent and persistent_snapshot is not None:
            try:
                self._save_persistent_max_values(persistent_snapshot)
            except Exception:
                # Keep in-memory tracking running even if file persistence fails.
                pass

    def get_max_values_state(self) -> Dict[str, Dict[str, Optional[float]]]:
        with self._lock:
            return {
                "ram": dict(self._max_values_ram),
                "persistent": dict(self._max_values_persistent),
            }

    def reset_max_values_ram(self):
        with self._lock:
            self._max_values_ram = self._empty_max_values()
            self._state["max_values_ram"] = dict(self._max_values_ram)

    def reset_max_values_persistent(self):
        snapshot = self._empty_max_values()
        with self._lock:
            self._max_values_persistent = dict(snapshot)
            self._state["max_values_persistent"] = dict(self._max_values_persistent)
        try:
            self._save_persistent_max_values(snapshot)
        except Exception:
            pass

    @staticmethod
    def _parse_gps_time_to_utc(gps_time: str, now_utc: datetime) -> Optional[datetime]:
        try:
            hh, mm, ss = [int(part) for part in str(gps_time).split(":")]
        except Exception:
            return None

        if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
            return None

        candidate = now_utc.replace(hour=hh, minute=mm, second=ss, microsecond=0)
        delta = (candidate - now_utc).total_seconds()

        if delta > 12 * 3600:
            candidate -= timedelta(days=1)
        elif delta < -12 * 3600:
            candidate += timedelta(days=1)

        return candidate

    def _publish_gps_sync_state(self):
        self._state["gps_time_sync_enabled"] = self.gps_time_sync_enabled
        self._state["gps_time_sync_use_sudo"] = self.gps_time_sync_use_sudo
        self._state["gps_time_sync_method"] = self.gps_time_sync_method
        self._state["gps_time_sync_threshold_s"] = self.gps_time_sync_threshold_s
        self._state["gps_time_sync_cooldown_s"] = self.gps_time_sync_cooldown_s
        self._state["gps_time_sync_last_attempt_at"] = self._gps_sync_last_attempt_at
        self._state["gps_time_sync_last_success_at"] = self._gps_sync_last_success_at
        self._state["gps_time_sync_last_status"] = self._gps_sync_last_status
        self._state["gps_time_sync_last_error"] = self._gps_sync_last_error
        self._state["gps_time_sync_last_offset_s"] = self._gps_sync_last_offset_s

    def _maybe_sync_system_time_from_gps(self):
        with self._lock:
            enabled = self.gps_time_sync_enabled
            use_sudo = self.gps_time_sync_use_sudo
            method = self.gps_time_sync_method
            cooldown_s = self.gps_time_sync_cooldown_s
            threshold_s = self.gps_time_sync_threshold_s
            gps_time = self.decoder.values.gps_time
            gps_ts = self.decoder.values.gps_time_timestamp
            last_attempt = self._gps_sync_last_attempt_monotonic

        now_mono = time.monotonic()

        if not enabled:
            with self._lock:
                self._gps_sync_last_status = "disabled"
                self._publish_gps_sync_state()
            return

        if gps_time is None or gps_ts is None:
            return

        if now_mono - gps_ts > self.GPS_TIMEOUT_S:
            return

        if last_attempt is not None and (now_mono - last_attempt) < cooldown_s:
            return

        now_utc = datetime.now(timezone.utc)
        target_utc = self._parse_gps_time_to_utc(gps_time, now_utc)
        if target_utc is None:
            with self._lock:
                self._gps_sync_last_attempt_monotonic = now_mono
                self._gps_sync_last_attempt_at = now_utc.isoformat()
                self._gps_sync_last_status = "error"
                self._gps_sync_last_error = "Invalid GPS time format"
                self._gps_sync_last_offset_s = None
                self._publish_gps_sync_state()
            return

        offset_s = (target_utc - now_utc).total_seconds()
        if abs(offset_s) < threshold_s:
            with self._lock:
                self._gps_sync_last_attempt_monotonic = now_mono
                self._gps_sync_last_attempt_at = now_utc.isoformat()
                self._gps_sync_last_status = "skipped-within-threshold"
                self._gps_sync_last_error = None
                self._gps_sync_last_offset_s = round(offset_s, 3)
                self._publish_gps_sync_state()
            return

        date_bin = shutil.which("date") or "/usr/bin/date"
        timedatectl_bin = shutil.which("timedatectl") or "/usr/bin/timedatectl"
        sudo_bin = shutil.which("sudo") or "/usr/bin/sudo"

        if method == "timedatectl":
            base_cmd = [timedatectl_bin, "set-time", target_utc.strftime("%Y-%m-%d %H:%M:%S UTC")]
        else:
            base_cmd = [date_bin, "-u", "-s", target_utc.strftime("%Y-%m-%d %H:%M:%S")]

        attempted_cmds: List[List[str]] = []
        cmds_to_try: List[List[str]] = []
        if use_sudo:
            cmds_to_try.append([sudo_bin, "-n"] + base_cmd)
        else:
            cmds_to_try.append(base_cmd)
            # Auto-fallback for common setup mistakes: if direct set fails due permissions,
            # try non-interactive sudo once even when the toggle is currently off.
            cmds_to_try.append([sudo_bin, "-n"] + base_cmd)

        last_exc: Optional[Exception] = None
        synced = False
        for cmd in cmds_to_try:
            attempted_cmds.append(cmd)
            try:
                subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=8)
                synced = True
                break
            except Exception as exc:
                last_exc = exc
                if isinstance(exc, subprocess.CalledProcessError):
                    stderr = (exc.stderr or "").lower()
                    stdout = (exc.stdout or "").lower()
                    combined = f"{stderr} {stdout}"
                    # Retry only when failure looks permission-related.
                    if "permission denied" not in combined and "operation not permitted" not in combined and "not allowed" not in combined and "password is required" not in combined:
                        break

        try:
            if not synced:
                raise last_exc or RuntimeError("time sync command failed")
            with self._lock:
                self._gps_sync_last_attempt_monotonic = now_mono
                self._gps_sync_last_attempt_at = now_utc.isoformat()
                self._gps_sync_last_success_at = now_utc.isoformat()
                self._gps_sync_last_status = "synced"
                self._gps_sync_last_error = None
                self._gps_sync_last_offset_s = round(offset_s, 3)
                self._publish_gps_sync_state()
        except Exception as exc:
            err = str(exc)
            if isinstance(exc, subprocess.CalledProcessError):
                stderr = (exc.stderr or "").strip()
                stdout = (exc.stdout or "").strip()
                err = stderr or stdout or str(exc)
            attempted = " | ".join(" ".join(c) for c in attempted_cmds) if attempted_cmds else ""
            if attempted:
                err = f"{err} (attempted: {attempted})"
            with self._lock:
                self._gps_sync_last_attempt_monotonic = now_mono
                self._gps_sync_last_attempt_at = now_utc.isoformat()
                self._gps_sync_last_status = "error"
                self._gps_sync_last_error = err
                self._gps_sync_last_offset_s = round(offset_s, 3)
                self._publish_gps_sync_state()

    def _list_polar_files(self) -> List[str]:
        files: List[str] = []
        for path in self.polar_dir.iterdir():
            if not path.is_file():
                continue
            if path.suffix.lower() not in {".csv", ".nxp", ".orc"}:
                continue
            files.append(path.name)
        files.sort(key=lambda name: name.lower())
        return files

    def _load_polar_from_path(self, path: Path):
        if path.suffix.lower() == ".nxp":
            self.polar = Nx2Polar(str(path))
        else:
            self.polar = OrcPolar(str(path))

    def _set_polar_file_from_path(self, polar_path: str):
        candidate = Path(str(polar_path).strip())
        file_name = candidate.name if candidate.name else ""
        available = self._list_polar_files()

        if file_name and file_name in available:
            selected = file_name
        elif available:
            selected = available[0]
        else:
            raise ValueError(f"No .csv, .orc, or .nxp polar files found in {self.polar_dir}")

        path = self.polar_dir / selected
        self._load_polar_from_path(path)
        self.polar_file = selected

    def get_polar_files(self) -> Dict[str, Any]:
        with self._lock:
            files = self._list_polar_files()
            selected = self.polar_file if self.polar_file in files else (files[0] if files else "")
            return {
                "files": files,
                "selected": selected,
            }

    def _reset_damping_filters(self):
        self._damping_last_ts = None
        for flt in self._pt2_filters.values():
            flt.reset()

    def _iter_source(self):
        if self.source_mode == "simulate":
            if not self.simulate_log:
                raise RuntimeError("simulate mode requires --simulate-log")
            return iter_log_bytes(
                self.simulate_log,
                direction="NX2->PC",
                playback_speed=self.playback_speed,
            )

        return iter_serial_bytes(
            port=self.serial_port,
            initial_baud=self.initial_baud,
            fdx_baud=self.fdx_baud,
            send_fdx_request=self.send_fdx_request,
            wait_for_initial_stream=self.wait_for_initial_stream,
            initial_stream_timeout_s=self.initial_stream_timeout_s,
            initial_stream_min_bytes=self.initial_stream_min_bytes,
            yield_timeouts=True,
            stop_event=self._stop,
        )

    def _snapshot(self, result) -> Dict[str, Any]:
        values = self.decoder.values
        payload = asdict(values)
        payload["aws_kn"] = values.aws * MS_TO_KNOTS if values.aws is not None else None
        payload["tws_kn"] = values.tws * MS_TO_KNOTS if values.tws is not None else None
        payload["selected_speed_kn"] = values.bsp if self.speed_source == "bsp" else values.sog
        payload["gwd_deg"] = self._compute_gwd_deg(values)
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        payload["polar_file"] = self.polar_file
        payload["speed_source"] = self.speed_source
        payload["update_rate"] = self.update_rate
        payload["orc_tn_factor"] = self.orc_tn_factor
        payload["damping_enabled"] = self.damping_enabled
        payload["damping_tau_s"] = self.damping_tau_s
        payload["damping_factors"] = dict(self.damping_factors)
        payload["gps_time_sync_enabled"] = self.gps_time_sync_enabled
        payload["gps_time_sync_use_sudo"] = self.gps_time_sync_use_sudo
        payload["gps_time_sync_method"] = self.gps_time_sync_method
        payload["gps_time_sync_threshold_s"] = self.gps_time_sync_threshold_s
        payload["gps_time_sync_cooldown_s"] = self.gps_time_sync_cooldown_s
        payload["gps_time_sync_last_attempt_at"] = self._gps_sync_last_attempt_at
        payload["gps_time_sync_last_success_at"] = self._gps_sync_last_success_at
        payload["gps_time_sync_last_status"] = self._gps_sync_last_status
        payload["gps_time_sync_last_error"] = self._gps_sync_last_error
        payload["gps_time_sync_last_offset_s"] = self._gps_sync_last_offset_s
        payload["auto_logging_enabled"] = self.auto_logging_enabled
        payload["auto_logging_active_session"] = self._auto_logging_active_session
        payload["serial_health"] = self._serial_health
        payload["seconds_since_valid_frame"] = self._seconds_since_valid_frame
        payload["log_fields"] = list(self.log_fields)
        payload["max_values_ram"] = dict(self._max_values_ram)
        payload["max_values_persistent"] = dict(self._max_values_persistent)
        payload["frames_seen"] = dict(self.decoder.frames_seen)

        # Optional polar fields are always present to simplify client rendering.
        payload.update(
            {
                "mode": None,
                "tbs_kn": None,
                "polar_percent": None,
                "vmg_percent": None,
                "actual_vmg_kn": None,
                "target_twa_deg": None,
                "target_speed_kn": None,
                "target_vmg_kn": None,
            }
        )

        if result is not None:
            payload.update(
                {
                    "mode": result.mode,
                    "tbs_kn": result.tbs_kn,
                    "polar_percent": result.polar_percent,
                    "vmg_percent": self._compute_vmg_percent(result),
                    "actual_vmg_kn": result.actual_vmg_kn,
                    "target_twa_deg": result.target_twa_deg,
                    "target_speed_kn": result.target_speed_kn,
                    "target_vmg_kn": result.target_vmg_kn,
                }
            )
        return payload

    def _compute_gwd_deg(self, values) -> Optional[float]:
        if not self.sog_is_valid():
            return None
        if values.sog is None or values.sog <= 1.0:
            return None
        if values.cog is None or values.twa is None:
            return None
        return (values.cog + values.twa) % 360.0

    @staticmethod
    def _compute_vmg_percent(result) -> Optional[float]:
        if result is None:
            return None
        if result.target_vmg_kn is None or result.target_vmg_kn <= 0:
            return None
        if result.actual_vmg_kn is None:
            return None
        return result.actual_vmg_kn / result.target_vmg_kn * 100.0

    def _snapshot_for_log(self, result) -> Dict[str, Any]:
        payload = self._snapshot(result)
        return {key: payload.get(key) for key in self.log_fields}

    @staticmethod
    def _is_positive_speed(value: Any) -> bool:
        try:
            return float(value) > 0.0
        except (TypeError, ValueError):
            return False

    def _build_auto_log_file_name(self) -> str:
        logs_dir = (Path.cwd() / "logs").resolve()
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        candidate = logs_dir / f"auto_{stamp}.csv"
        suffix = 1
        while candidate.exists():
            candidate = logs_dir / f"auto_{stamp}_{suffix:02d}.csv"
            suffix += 1
        return str(candidate)

    def _process_auto_logging(self, now_mono: float):
        action_start = False
        action_stop = False
        auto_file_name: Optional[str] = None

        with self._lock:
            if not self.auto_logging_enabled:
                self._auto_motion_candidate_state = None
                self._auto_motion_candidate_since = None
                self._auto_logging_active_session = False
                self._state["auto_logging_enabled"] = self.auto_logging_enabled
                self._state["auto_logging_active_session"] = self._auto_logging_active_session
                return

            moving_raw = self._is_positive_speed(self.decoder.values.bsp) or self._is_positive_speed(self.decoder.values.sog)

            if moving_raw == self._auto_motion_state:
                self._auto_motion_candidate_state = None
                self._auto_motion_candidate_since = None
            else:
                if self._auto_motion_candidate_state != moving_raw:
                    self._auto_motion_candidate_state = moving_raw
                    self._auto_motion_candidate_since = now_mono
                elif (
                    self._auto_motion_candidate_since is not None
                    and (now_mono - self._auto_motion_candidate_since) >= self.AUTO_LOG_FILTER_S
                ):
                    self._auto_motion_state = moving_raw
                    self._auto_motion_state_since = now_mono
                    self._auto_motion_candidate_state = None
                    self._auto_motion_candidate_since = None

            logger_active = self.csv_logger is not None
            auto_session = self._auto_logging_active_session

            if self._auto_motion_state and not logger_active:
                action_start = True
                auto_file_name = self._build_auto_log_file_name()
            elif (
                (not self._auto_motion_state)
                and logger_active
                and auto_session
                and (now_mono - self._auto_motion_state_since) >= self.AUTO_LOG_STOP_IDLE_S
            ):
                action_stop = True

            self._state["auto_logging_enabled"] = self.auto_logging_enabled
            self._state["auto_logging_active_session"] = self._auto_logging_active_session

        if action_start and auto_file_name is not None:
            self.start_logging(auto_file_name, auto_started=True)
        elif action_stop:
            self.stop_logging(auto_request=True)
    
    def sog_is_valid(self):
        ts = self.decoder.values.sog_timestamp

        if ts is None:
            return False

        return (
        time.monotonic() - ts
        <= self.GPS_TIMEOUT_S)

    def _calculate_polar_result(self):
        values = self.decoder.values

        # speed = values.bsp if self.speed_source == "bsp" else values.sog
        if self.speed_source == "sog":

            if self.sog_is_valid():
                speed = values.sog
                active_source = "sog"

            else:
                speed = values.bsp
                active_source = "bsp"

        else:
            speed = values.bsp
            active_source = "bsp"

        if values.tws is None or values.twa is None or speed is None:
            return None

        tws_kn = values.tws * MS_TO_KNOTS
        try:
            result = self.polar.calculate(tws_kn, values.twa, speed)
            if isinstance(self.polar, OrcPolar):
                factor = self.orc_tn_factor
                if factor != 1.0:
                    scaled_tbs = result.tbs_kn * factor
                    scaled_target_speed = result.target_speed_kn * factor
                    scaled_target_vmg = result.target_vmg_kn * factor
                    scaled_polar_percent = None
                    if result.polar_percent is not None:
                        scaled_polar_percent = result.polar_percent / factor if factor != 0 else result.polar_percent
                    result = replace(
                        result,
                        tbs_kn=scaled_tbs,
                        target_speed_kn=scaled_target_speed,
                        target_vmg_kn=scaled_target_vmg,
                        polar_percent=scaled_polar_percent,
                    )
            return self._apply_damping(result)
        except Exception as exc:  # defensive runtime guard
            with self._lock:
                self._state["last_error"] = str(exc)
            return None

    def _apply_damping(self, result):
        with self._lock:
            if not self.damping_enabled:
                return result
            tau_s = self.damping_tau_s

            now = time.monotonic()
            dt_s = 0.0 if self._damping_last_ts is None else max(0.0, now - self._damping_last_ts)
            self._damping_last_ts = now

            def damp_value(filter_key: str, value: float) -> float:
                factor = self.damping_factors.get(filter_key, 1.0)
                effective_tau = tau_s * max(0.0, factor)
                if effective_tau <= 0.0:
                    return value
                return self._pt2_filters[filter_key].apply(value, dt_s, effective_tau)

            return replace(
                result,
                tbs_kn=damp_value("tbs_kn", result.tbs_kn),
                polar_percent=None if result.polar_percent is None else damp_value("polar_percent", result.polar_percent),
                actual_vmg_kn=damp_value("actual_vmg_kn", result.actual_vmg_kn),
                target_twa_deg=damp_value("target_twa_deg", result.target_twa_deg),
                target_speed_kn=damp_value("target_speed_kn", result.target_speed_kn),
                target_vmg_kn=damp_value("target_vmg_kn", result.target_vmg_kn),
            )

    def _set_serial_health(self, now_mono: float, saw_frame: bool) -> bool:
        prev_health = self._serial_health
        prev_secs = self._seconds_since_valid_frame

        if self.source_mode != "serial":
            self._serial_health = "ok"
            self._seconds_since_valid_frame = 0.0
            return self._serial_health != prev_health or self._seconds_since_valid_frame != prev_secs

        if saw_frame:
            self._last_valid_frame_monotonic = now_mono
            self._serial_health = "ok"
            self._seconds_since_valid_frame = 0.0
        elif self._warmup_until_monotonic is not None and now_mono < self._warmup_until_monotonic:
            self._serial_health = "warming"
            self._seconds_since_valid_frame = None
        elif self._last_valid_frame_monotonic is None:
            self._serial_health = "waiting"
            self._seconds_since_valid_frame = None
        else:
            delta = max(0.0, now_mono - self._last_valid_frame_monotonic)
            self._seconds_since_valid_frame = round(delta, 2)
            self._serial_health = "stale" if delta > self.stream_stale_timeout_s else "ok"

        return self._serial_health != prev_health or self._seconds_since_valid_frame != prev_secs

    def _run(self):
        period = 1.0 / self.update_rate
        log_period = (1.0 / self.log_rate) if self.log_rate > 0 else None
        next_emit = 0.0
        next_log = 0.0

        try:
            byte_iter = self._iter_source()
            if self.source_mode == "serial" and self.post_switch_warmup_s > 0:
                self._warmup_until_monotonic = time.monotonic() + self.post_switch_warmup_s
            else:
                self._warmup_until_monotonic = None

            with self._lock:
                self._state["status"] = "running"

            for byte in byte_iter:
                if self._stop.is_set():
                    break

                now_mono = time.monotonic()
                if byte is None:
                    health_changed = self._set_serial_health(now_mono, saw_frame=False)
                    if health_changed:
                        with self._lock:
                            self._seq += 1
                            self._state["seq"] = self._seq
                            self._state["serial_health"] = self._serial_health
                            self._state["seconds_since_valid_frame"] = self._seconds_since_valid_frame
                            self._state["updated_at"] = datetime.now(timezone.utc).isoformat()
                    continue

                if self._warmup_until_monotonic is not None and now_mono < self._warmup_until_monotonic:
                    health_changed = self._set_serial_health(now_mono, saw_frame=False)
                    if health_changed:
                        with self._lock:
                            self._seq += 1
                            self._state["seq"] = self._seq
                            self._state["serial_health"] = self._serial_health
                            self._state["seconds_since_valid_frame"] = self._seconds_since_valid_frame
                            self._state["updated_at"] = datetime.now(timezone.utc).isoformat()
                    continue

                saw_frame = False
                for frame in self.assembler.feed(byte):
                    saw_frame = True
                    hdr = bytes(frame[:3])
                    self.decoder.decode_frame(frame)
                    self._cycle_seen_headers.add(hdr)

                    # If optional data appears on this bus, include it in cycle completeness.
                    #if hdr in self.OPTIONAL_CYCLE_HEADERS:
                    #    self._cycle_required_headers.add(hdr)

                if not saw_frame:
                    health_changed = self._set_serial_health(now_mono, saw_frame=False)
                    if health_changed:
                        with self._lock:
                            self._seq += 1
                            self._state["seq"] = self._seq
                            self._state["serial_health"] = self._serial_health
                            self._state["seconds_since_valid_frame"] = self._seconds_since_valid_frame
                            self._state["updated_at"] = datetime.now(timezone.utc).isoformat()
                    continue

                self._set_serial_health(now_mono, saw_frame=True)
                self._maybe_sync_system_time_from_gps()
                self._process_auto_logging(now_mono)

                result = self._calculate_polar_result()
                self._update_max_values(result)

                with self._lock:
                    logger = self.csv_logger

                if logger is not None:
                    if log_period is None:
                        # Default mode: write one row when a full bus-value cycle has been observed.
                        should_log = self.BASE_CYCLE_HEADERS.issubset(self._cycle_seen_headers)
                        # should_log = self._cycle_required_headers.issubset(self._cycle_seen_headers) 
                    else:
                        should_log = time.time() >= next_log

                    if should_log:
                        # Keep write + cycle reset atomic with runtime start/stop logging controls.
                        with self._lock:
                            if self.csv_logger is logger:
                                logger.write(self._snapshot_for_log(result))
                                if log_period is None:
                                    self._cycle_seen_headers.clear()
                                else:
                                    next_log = time.time() + log_period

                now = time.time()
                if now < next_emit:
                    continue

                snapshot = self._snapshot(result)
                with self._lock:
                    self._seq += 1
                    snapshot["seq"] = self._seq
                    self._state = snapshot

                next_emit = now + period

        except Exception as exc:
            with self._lock:
                self._state["status"] = "error"
                self._state["last_error"] = str(exc)
        finally:
            old_logger = None
            with self._lock:
                old_logger = self.csv_logger
                self.csv_logger = None
            if old_logger is not None:
                old_logger.close()
            with self._lock:
                if self._state.get("status") != "error":
                    self._state["status"] = "stopped"

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        thread = self._thread

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=3.0)

        if thread is not None and thread.is_alive():
            with self._lock:
                self._state["shutdown_warning"] = (
                    "Reader thread did not stop within 3 seconds"
                )
        else:
            self._thread = None

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def get_seq(self) -> int:
        with self._lock:
            return self._seq

    def update_runtime(
        self,
        polar_file: Optional[str],
        speed_source: Optional[str],
        update_rate: Optional[float],
        orc_tn_factor: Optional[float],
        damping_enabled: Optional[bool],
        damping_tau_s: Optional[float],
        damping_factors: Optional[Dict[str, Any]],
        gps_time_sync_enabled: Optional[bool],
        gps_time_sync_use_sudo: Optional[bool],
        gps_time_sync_method: Optional[str],
        gps_time_sync_threshold_s: Optional[float],
        gps_time_sync_cooldown_s: Optional[float],
        log_fields: Optional[List[str]],
        auto_logging_enabled: Optional[bool],
    ):
        with self._lock:
            if polar_file is not None and str(polar_file).strip() != "":
                selected = Path(str(polar_file).strip()).name
                files = self._list_polar_files()
                if selected not in files:
                    raise ValueError(f"polar_file '{selected}' not found in {self.polar_dir}")
                if selected != self.polar_file:
                    self._load_polar_from_path(self.polar_dir / selected)
                    self.polar_file = selected
                    self._reset_damping_filters()

            if speed_source in {"bsp", "sog"}:
                self.speed_source = speed_source
            if update_rate is not None:
                self.update_rate = max(float(update_rate), 0.2)
            if orc_tn_factor is not None:
                self.orc_tn_factor = max(0.5, min(1.5, float(orc_tn_factor)))
            if damping_enabled is not None:
                self.damping_enabled = bool(damping_enabled)
                self._reset_damping_filters()
            if damping_tau_s is not None:
                self.damping_tau_s = max(float(damping_tau_s), 0.0)
                self._reset_damping_filters()
            if damping_factors is not None:
                self.damping_factors = self.normalize_damping_factors(damping_factors)
                self._reset_damping_filters()

            if gps_time_sync_enabled is not None:
                self.gps_time_sync_enabled = bool(gps_time_sync_enabled)
                if not self.gps_time_sync_enabled:
                    self._gps_sync_last_status = "disabled"
                    self._gps_sync_last_error = None
            if gps_time_sync_use_sudo is not None:
                self.gps_time_sync_use_sudo = bool(gps_time_sync_use_sudo)
            if gps_time_sync_method is not None:
                method = str(gps_time_sync_method).strip().lower()
                if method in {"date", "timedatectl"}:
                    self.gps_time_sync_method = method
            if gps_time_sync_threshold_s is not None:
                self.gps_time_sync_threshold_s = max(float(gps_time_sync_threshold_s), 0.5)
            if gps_time_sync_cooldown_s is not None:
                self.gps_time_sync_cooldown_s = max(float(gps_time_sync_cooldown_s), 5.0)
            if log_fields is not None:
                self.log_fields = self.normalize_log_fields(log_fields)
            if auto_logging_enabled is not None:
                self.auto_logging_enabled = bool(auto_logging_enabled)
                if not self.auto_logging_enabled:
                    self._auto_motion_candidate_state = None
                    self._auto_motion_candidate_since = None
                    self._auto_logging_active_session = False

            self._state["polar_file"] = self.polar_file
            self._state["speed_source"] = self.speed_source
            self._state["update_rate"] = self.update_rate
            self._state["orc_tn_factor"] = self.orc_tn_factor
            self._state["damping_enabled"] = self.damping_enabled
            self._state["damping_tau_s"] = self.damping_tau_s
            self._state["damping_factors"] = dict(self.damping_factors)
            self._state["log_fields"] = list(self.log_fields)
            self._state["auto_logging_enabled"] = self.auto_logging_enabled
            self._state["auto_logging_active_session"] = self._auto_logging_active_session
            self._publish_gps_sync_state()

    def get_logging_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.csv_logger is not None,
                "path": str(self.csv_logger.path) if self.csv_logger is not None else None,
                "log_rate": self.log_rate,
                "mode": "cycle" if self.log_rate <= 0 else "fixed-rate",
                "log_fields": list(self.log_fields),
                "available_log_fields": list(self.LOG_SELECTABLE_FIELDS),
                "auto_logging_enabled": self.auto_logging_enabled,
                "auto_logging_active_session": self._auto_logging_active_session,
            }

    def start_logging(self, file_name: str, log_fields: Optional[List[str]] = None, auto_started: bool = False):
        if not file_name or not str(file_name).strip():
            raise ValueError("file_name is required")

        selected_fields = self.normalize_log_fields(log_fields) if log_fields is not None else None
        new_logger = CsvStateLogger(str(file_name).strip())
        old_logger = None
        with self._lock:
            old_logger = self.csv_logger
            self.csv_logger = new_logger
            if selected_fields is not None:
                self.log_fields = selected_fields
            self._auto_logging_active_session = bool(auto_started)
            self._state["log_fields"] = list(self.log_fields)
            self._state["auto_logging_active_session"] = self._auto_logging_active_session
            self._cycle_seen_headers.clear()

        if old_logger is not None:
            old_logger.close()

    def stop_logging(self, auto_request: bool = False):
        old_logger = None
        with self._lock:
            if auto_request and not self._auto_logging_active_session:
                return
            old_logger = self.csv_logger
            self.csv_logger = None
            self._auto_logging_active_session = False
            self._state["auto_logging_active_session"] = self._auto_logging_active_session
            self._cycle_seen_headers.clear()

        if old_logger is not None:
            old_logger.close()


class ProfileStore:
    DEFAULT_DASHBOARD_LAYOUT = {
        "columns": 0,
        "rows": 0,
        "box_width": 320,
        "box_height": 190,
    }
    DEFAULT_RUNTIME_CONFIG = {
        "polar_file": "",
        "speed_source": "bsp",
        "update_rate": 1.0,
        "orc_tn_factor": 1.0,
        "damping_enabled": False,
        "damping_tau_s": 0.0,
        "damping_factors": dict(PolarLiveService.DEFAULT_DAMPING_FACTORS),
        "gps_time_sync_enabled": False,
        "gps_time_sync_use_sudo": False,
        "gps_time_sync_method": "date",
        "gps_time_sync_threshold_s": 2.0,
        "gps_time_sync_cooldown_s": 300.0,
        "auto_logging_enabled": False,
        "log_fields": list(PolarLiveService.DEFAULT_LOG_FIELDS),
    }
    DEFAULT_APPEARANCE_CONFIG = {
        "theme_mode": "day",
    }

    @staticmethod
    def _normalize_runtime_config(raw: Any) -> Dict[str, Any]:
        source = raw if isinstance(raw, dict) else {}
        polar_file = Path(str(source.get("polar_file", "")).strip()).name
        speed_source = str(source.get("speed_source", ProfileStore.DEFAULT_RUNTIME_CONFIG["speed_source"]))
        if speed_source not in {"bsp", "sog"}:
            speed_source = ProfileStore.DEFAULT_RUNTIME_CONFIG["speed_source"]
        gps_time_sync_method = str(source.get("gps_time_sync_method", ProfileStore.DEFAULT_RUNTIME_CONFIG["gps_time_sync_method"]))
        gps_time_sync_method = gps_time_sync_method.strip().lower()
        if gps_time_sync_method not in {"date", "timedatectl"}:
            gps_time_sync_method = ProfileStore.DEFAULT_RUNTIME_CONFIG["gps_time_sync_method"]
        return {
            "polar_file": polar_file,
            "speed_source": speed_source,
            "update_rate": max(float(source.get("update_rate", ProfileStore.DEFAULT_RUNTIME_CONFIG["update_rate"])), 0.2),
            "orc_tn_factor": max(0.5, min(1.5, float(source.get("orc_tn_factor", ProfileStore.DEFAULT_RUNTIME_CONFIG["orc_tn_factor"])))),
            "damping_enabled": bool(source.get("damping_enabled", ProfileStore.DEFAULT_RUNTIME_CONFIG["damping_enabled"])),
            "damping_tau_s": max(float(source.get("damping_tau_s", ProfileStore.DEFAULT_RUNTIME_CONFIG["damping_tau_s"])), 0.0),
            "damping_factors": PolarLiveService.normalize_damping_factors(source.get("damping_factors", ProfileStore.DEFAULT_RUNTIME_CONFIG["damping_factors"])),
            "gps_time_sync_enabled": bool(source.get("gps_time_sync_enabled", ProfileStore.DEFAULT_RUNTIME_CONFIG["gps_time_sync_enabled"])),
            "gps_time_sync_use_sudo": bool(source.get("gps_time_sync_use_sudo", ProfileStore.DEFAULT_RUNTIME_CONFIG["gps_time_sync_use_sudo"])),
            "gps_time_sync_method": gps_time_sync_method,
            "gps_time_sync_threshold_s": max(float(source.get("gps_time_sync_threshold_s", ProfileStore.DEFAULT_RUNTIME_CONFIG["gps_time_sync_threshold_s"])), 0.5),
            "gps_time_sync_cooldown_s": max(float(source.get("gps_time_sync_cooldown_s", ProfileStore.DEFAULT_RUNTIME_CONFIG["gps_time_sync_cooldown_s"])), 5.0),
            "auto_logging_enabled": bool(source.get("auto_logging_enabled", ProfileStore.DEFAULT_RUNTIME_CONFIG["auto_logging_enabled"])),
            "log_fields": PolarLiveService.normalize_log_fields(source.get("log_fields", ProfileStore.DEFAULT_RUNTIME_CONFIG["log_fields"])),
        }

    @staticmethod
    def _normalize_appearance_config(raw: Any) -> Dict[str, Any]:
        source = raw if isinstance(raw, dict) else {}
        theme_mode = str(source.get("theme_mode", ProfileStore.DEFAULT_APPEARANCE_CONFIG["theme_mode"]))
        if theme_mode not in {"day", "night"}:
            theme_mode = ProfileStore.DEFAULT_APPEARANCE_CONFIG["theme_mode"]
        return {
            "theme_mode": theme_mode,
        }

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text(json.dumps({"profiles": []}, indent=2), encoding="utf-8")

    def _read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if "profiles" not in data or not isinstance(data.get("profiles"), list):
                data["profiles"] = []
            if "active_profile_id" not in data:
                data["active_profile_id"] = None
            return data
        except Exception:
            return {"profiles": [], "active_profile_id": None}

    def _write(self, data: Dict[str, Any]):
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read()
            return [{"id": p["id"], "name": p.get("name", "Unnamed")} for p in data.get("profiles", [])]

    def get(self, profile_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read()
            for profile in data.get("profiles", []):
                if profile["id"] == profile_id:
                    return profile
            return None

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            dashboard_layout = payload.get("dashboard_layout", self.DEFAULT_DASHBOARD_LAYOUT)
            runtime_config = self._normalize_runtime_config(payload.get("runtime_config", self.DEFAULT_RUNTIME_CONFIG))
            appearance_config = self._normalize_appearance_config(payload.get("appearance_config", self.DEFAULT_APPEARANCE_CONFIG))
            profile = {
                "id": uuid.uuid4().hex[:10],
                "name": payload.get("name", "Unnamed"),
                "widgets": payload.get("widgets", []),
                "phone_rows": payload.get("phone_rows", ["tws", "twa", "polar_percent"]),
                "runtime_config": runtime_config,
                "appearance_config": appearance_config,
                "dashboard_layout": {
                    "columns": int(dashboard_layout.get("columns", self.DEFAULT_DASHBOARD_LAYOUT["columns"])),
                    "rows": int(dashboard_layout.get("rows", self.DEFAULT_DASHBOARD_LAYOUT["rows"])),
                    "box_width": int(dashboard_layout.get("box_width", self.DEFAULT_DASHBOARD_LAYOUT["box_width"])),
                    "box_height": int(dashboard_layout.get("box_height", self.DEFAULT_DASHBOARD_LAYOUT["box_height"])),
                },
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            data.setdefault("profiles", []).append(profile)
            if not data.get("active_profile_id"):
                data["active_profile_id"] = profile["id"]
            self._write(data)
            return profile

    def update(self, profile_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read()
            for profile in data.get("profiles", []):
                if profile["id"] == profile_id:
                    profile["name"] = payload.get("name", profile.get("name", "Unnamed"))
                    profile["widgets"] = payload.get("widgets", profile.get("widgets", []))
                    profile["phone_rows"] = payload.get("phone_rows", profile.get("phone_rows", ["tws", "twa", "polar_percent"]))
                    if "runtime_config" in payload:
                        profile["runtime_config"] = self._normalize_runtime_config(payload.get("runtime_config"))
                    elif "runtime_config" not in profile:
                        profile["runtime_config"] = dict(self.DEFAULT_RUNTIME_CONFIG)

                    if "appearance_config" in payload:
                        profile["appearance_config"] = self._normalize_appearance_config(payload.get("appearance_config"))
                    elif "appearance_config" not in profile:
                        profile["appearance_config"] = dict(self.DEFAULT_APPEARANCE_CONFIG)
                    current_layout = profile.get("dashboard_layout", self.DEFAULT_DASHBOARD_LAYOUT)
                    if "dashboard_layout" in payload and isinstance(payload.get("dashboard_layout"), dict):
                        new_layout = payload.get("dashboard_layout", {})
                        profile["dashboard_layout"] = {
                            "columns": int(new_layout.get("columns", current_layout.get("columns", self.DEFAULT_DASHBOARD_LAYOUT["columns"]))),
                            "rows": int(new_layout.get("rows", current_layout.get("rows", self.DEFAULT_DASHBOARD_LAYOUT["rows"]))),
                            "box_width": int(new_layout.get("box_width", current_layout.get("box_width", self.DEFAULT_DASHBOARD_LAYOUT["box_width"]))),
                            "box_height": int(new_layout.get("box_height", current_layout.get("box_height", self.DEFAULT_DASHBOARD_LAYOUT["box_height"]))),
                        }
                    elif "dashboard_layout" not in profile:
                        profile["dashboard_layout"] = dict(self.DEFAULT_DASHBOARD_LAYOUT)
                    profile["updated_at"] = datetime.now(timezone.utc).isoformat()
                    self._write(data)
                    return profile
            return None

    def delete(self, profile_id: str) -> bool:
        with self._lock:
            data = self._read()
            before = len(data.get("profiles", []))
            data["profiles"] = [p for p in data.get("profiles", []) if p["id"] != profile_id]
            if len(data["profiles"]) == before:
                return False

            if data.get("active_profile_id") == profile_id:
                data["active_profile_id"] = data["profiles"][0]["id"] if data["profiles"] else None
            self._write(data)
            return True

    def get_active_profile_id(self) -> Optional[str]:
        with self._lock:
            data = self._read()
            profile_id = data.get("active_profile_id")
            if not profile_id:
                return None
            if any(p.get("id") == profile_id for p in data.get("profiles", [])):
                return profile_id
            return None

    def set_active_profile_id(self, profile_id: str) -> bool:
        with self._lock:
            data = self._read()
            exists = any(p.get("id") == profile_id for p in data.get("profiles", []))
            if not exists:
                return False
            data["active_profile_id"] = profile_id
            self._write(data)
            return True


class WsHub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket):
        await ws.accept()

        async with self._lock:
            self.clients.add(ws)

    async def disconnect(self, ws: WebSocket):
        async with self._lock:
            self.clients.discard(ws)

    async def broadcast(self, payload: Dict[str, Any]):
        async with self._lock:
            clients = list(self.clients)

        dead = []

        for ws in clients:
            try:
                await ws.send_json(payload)
            except (
                WebSocketDisconnect,
                RuntimeError,
            ):
                dead.append(ws)
            except Exception:
                dead.append(ws)

        if dead:
            async with self._lock:
                for ws in dead:
                    self.clients.discard(ws)

    async def close_all(self):
        async with self._lock:
            clients = list(self.clients)
            self.clients.clear()

        for ws in clients:
            try:
                await ws.close(code=1001)
            except (
                WebSocketDisconnect,
                RuntimeError,
            ):
                pass
            except Exception:
                pass

    async def connect(self, ws: WebSocket):
        await ws.accept()
        async with self._lock:
            self.clients.add(ws)

    async def disconnect(self, ws: WebSocket):
        async with self._lock:
            if ws in self.clients:
                self.clients.discard(ws)

    async def broadcast(self, payload: Dict[str, Any]):
        dead = []
        async with self._lock:
            for ws in self.clients:
                try:
                    await ws.send_json(payload)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.clients.discard(ws)

def create_app(args):
    service = PolarLiveService(
        polar_dir=args.polar_dir,
        polar_path=args.polar,
        source_mode="simulate" if args.simulate_log else "serial",
        serial_port=args.port,
        initial_baud=args.initial_baud,
        fdx_baud=args.fdx_baud,
        send_fdx_request=not args.no_fdx_request,
        wait_for_initial_stream=not args.no_initial_stream_wait,
        initial_stream_timeout_s=args.initial_stream_timeout_s,
        initial_stream_min_bytes=args.initial_stream_min_bytes,
        post_switch_warmup_s=args.post_switch_warmup_s,
        stream_stale_timeout_s=args.stream_stale_timeout_s,
        simulate_log=args.simulate_log,
        playback_speed=args.playback_speed,
        speed_source=args.speed_source,
        bsp_scale=args.bsp_scale,
        bsp_offset=args.bsp_offset,
        depth_scale=args.depth_scale,
        update_rate=args.update_rate,
        orc_tn_factor=args.orc_tn_factor,
        damping_enabled=args.damping_enabled,
        damping_tau_s=args.damping_tau_s,
        gps_time_sync_enabled=args.gps_time_sync_enabled,
        gps_time_sync_use_sudo=args.gps_time_sync_use_sudo,
        gps_time_sync_method=args.gps_time_sync_method,
        gps_time_sync_threshold_s=args.gps_time_sync_threshold_s,
        gps_time_sync_cooldown_s=args.gps_time_sync_cooldown_s,
        csv_log_path=args.csv_log,
        log_rate=args.log_rate,
        max_values_path=args.max_values_file,
    )

    web_dir = Path(args.web_dir).resolve()
    profile_store = ProfileStore(Path(args.profile_store).resolve())
    ws_hub = WsHub()

    def apply_active_profile_runtime() -> None:
        active_profile_id = profile_store.get_active_profile_id()
        if not active_profile_id:
            profiles = profile_store.list()
            if profiles:
                active_profile_id = profiles[0].get("id")
                if active_profile_id:
                    profile_store.set_active_profile_id(active_profile_id)

        if not active_profile_id:
            return

        profile = profile_store.get(active_profile_id)
        if not profile:
            return

        runtime = ProfileStore._normalize_runtime_config(
            profile.get("runtime_config", ProfileStore.DEFAULT_RUNTIME_CONFIG)
        )

        try:
            service.update_runtime(
                runtime.get("polar_file"),
                runtime.get("speed_source"),
                runtime.get("update_rate"),
                runtime.get("orc_tn_factor"),
                runtime.get("damping_enabled"),
                runtime.get("damping_tau_s"),
                runtime.get("damping_factors"),
                runtime.get("gps_time_sync_enabled"),
                runtime.get("gps_time_sync_use_sudo"),
                runtime.get("gps_time_sync_method"),
                runtime.get("gps_time_sync_threshold_s"),
                runtime.get("gps_time_sync_cooldown_s"),
                runtime.get("log_fields"),
                runtime.get("auto_logging_enabled"),
            )
        except ValueError:
            # Fall back to the CLI-selected polar while still applying non-polar runtime values.
            service.update_runtime(
                None,
                runtime.get("speed_source"),
                runtime.get("update_rate"),
                runtime.get("orc_tn_factor"),
                runtime.get("damping_enabled"),
                runtime.get("damping_tau_s"),
                runtime.get("damping_factors"),
                runtime.get("gps_time_sync_enabled"),
                runtime.get("gps_time_sync_use_sudo"),
                runtime.get("gps_time_sync_method"),
                runtime.get("gps_time_sync_threshold_s"),
                runtime.get("gps_time_sync_cooldown_s"),
                runtime.get("log_fields"),
                runtime.get("auto_logging_enabled"),
            )
    
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not profile_store.list():
            profile_store.create(
                {
                    "name": "Default",
                    "widgets": [],
                }
            )

        apply_active_profile_runtime()
        service.start()

        async def publisher_loop():
            last_seq = -1

            try:
                while True:
                    await asyncio.sleep(0.1)

                    state = service.get_state()
                    seq = int(state.get("seq", 0))

                    if seq != last_seq:
                        await ws_hub.broadcast(state)
                        last_seq = seq

            except asyncio.CancelledError:
                pass

        app.state.publisher_task = asyncio.create_task(
            publisher_loop()
        )

        try:
            yield

        finally:

            task = getattr(
                app.state,
                "publisher_task",
                None,
            )

            if task is not None:

                task.cancel()

                try:
                    await task
                except asyncio.CancelledError:
                    pass

            await ws_hub.close_all()

            await asyncio.to_thread(
                service.stop
            )

    app = FastAPI(
        title="FDX Polar Dashboard",
        version="1.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def no_cache_ui_assets(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path in {"/", "/phone", "/controls", "/phone-controls", "/kiosk-phone", "/kiosk-phone-controls"} or path.startswith("/web/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.mount("/web", StaticFiles(directory=str(web_dir)), name="web")



    @app.get("/")
    async def root():
        return FileResponse(web_dir / "index.html")

    @app.get("/phone")
    async def phone_root():
        return FileResponse(web_dir / "kiosk-phone-20260907.html")

    @app.get("/controls")
    async def controls_root():
        return RedirectResponse(url="/?controls=1", status_code=307)

    @app.get("/phone-controls")
    async def phone_controls_root():
        return RedirectResponse(url="/kiosk-phone?controls=1", status_code=307)

    @app.get("/kiosk-phone")
    async def kiosk_phone_root():
        return FileResponse(web_dir / "kiosk-phone-20260907.html")

    @app.get("/kiosk-phone-controls")
    async def kiosk_phone_controls_root():
        return RedirectResponse(url="/kiosk-phone?controls=1", status_code=307)

    @app.get("/api/state")
    async def state():
        return service.get_state()

    @app.post("/api/config")
    async def config(payload: Dict[str, Any]):
        try:
            service.update_runtime(
                payload.get("polar_file"),
                payload.get("speed_source"),
                payload.get("update_rate"),
                payload.get("orc_tn_factor"),
                payload.get("damping_enabled"),
                payload.get("damping_tau_s"),
                payload.get("damping_factors"),
                payload.get("gps_time_sync_enabled"),
                payload.get("gps_time_sync_use_sudo"),
                payload.get("gps_time_sync_method"),
                payload.get("gps_time_sync_threshold_s"),
                payload.get("gps_time_sync_cooldown_s"),
                payload.get("log_fields"),
                payload.get("auto_logging_enabled"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "state": service.get_state()}

    @app.get("/api/polar-files")
    async def polar_files():
        return service.get_polar_files()

    @app.get("/api/logging")
    async def logging_state():
        return service.get_logging_state()

    @app.get("/api/max-values")
    async def max_values_state():
        return service.get_max_values_state()

    @app.post("/api/max-values/reset-ram")
    async def reset_max_values_ram():
        service.reset_max_values_ram()
        return {"ok": True, "max_values": service.get_max_values_state()}

    @app.post("/api/max-values/reset-persistent")
    async def reset_max_values_persistent():
        service.reset_max_values_persistent()
        return {"ok": True, "max_values": service.get_max_values_state()}

    @app.post("/api/logging/start")
    async def logging_start(payload: Dict[str, Any]):
        file_name = str(payload.get("file_name", "")).strip()
        if not file_name:
            raise HTTPException(status_code=400, detail="file_name is required")
        service.start_logging(file_name, payload.get("log_fields"))
        return {"ok": True, "logging": service.get_logging_state()}

    @app.post("/api/logging/stop")
    async def logging_stop():
        service.stop_logging()
        return {"ok": True, "logging": service.get_logging_state()}

    @app.get("/api/profiles")
    async def profiles():
        return profile_store.list()

    @app.get("/api/active-profile")
    async def active_profile():
        return {"profile_id": profile_store.get_active_profile_id()}

    @app.post("/api/active-profile")
    async def set_active_profile(payload: Dict[str, Any]):
        profile_id = str(payload.get("profile_id", "")).strip()
        if not profile_id:
            raise HTTPException(status_code=400, detail="profile_id is required")
        if not profile_store.set_active_profile_id(profile_id):
            raise HTTPException(status_code=404, detail="profile not found")
        return {"ok": True, "profile_id": profile_id}

    @app.get("/api/profiles/{profile_id}")
    async def get_profile(profile_id: str):
        profile = profile_store.get(profile_id)
        if not profile:
            raise HTTPException(status_code=404, detail="profile not found")
        return profile

    @app.post("/api/profiles")
    async def create_profile(payload: Dict[str, Any]):
        return profile_store.create(payload)

    @app.put("/api/profiles/{profile_id}")
    async def update_profile(profile_id: str, payload: Dict[str, Any]):
        profile = profile_store.update(profile_id, payload)
        if not profile:
            raise HTTPException(status_code=404, detail="profile not found")
        return profile

    @app.delete("/api/profiles/{profile_id}")
    async def delete_profile(profile_id: str):
        if not profile_store.delete(profile_id):
            raise HTTPException(status_code=404, detail="profile not found")
        return {"ok": True}

    @app.websocket("/ws/live")
    async def ws_live(ws: WebSocket):
        await ws_hub.connect(ws)

        try:
            await ws.send_json(service.get_state())

            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break

        except WebSocketDisconnect:
            pass

        except asyncio.CancelledError:
            pass

        finally:
            await ws_hub.disconnect(ws)

    return app


def parse_args():
    ap = argparse.ArgumentParser(description="FDX Polar web dashboard server")
    ap.add_argument("--polar", default="polar/polar.csv", help="ORC polar CSV file or NXP/TXT")
    ap.add_argument("--polar-dir", default="polar", help="Directory containing selectable .csv/.nxp polar files")
    ap.add_argument("--port", default="/dev/ttyUSB0", help="Serial port for live NX2")
    ap.add_argument("--initial-baud", type=int, default=4800)
    ap.add_argument("--fdx-baud", type=int, default=19200)
    ap.add_argument("--no-fdx-request", action="store_true", help="Do not send $PSILFDX,,R at startup")
    ap.add_argument("--no-initial-stream-wait", action="store_true", help="Do not wait for initial 4800 stream before sending $PSILFDX,,R")
    ap.add_argument("--initial-stream-timeout-s", type=float, default=3.0, help="Max time to wait for initial 4800 stream activity")
    ap.add_argument("--initial-stream-min-bytes", type=int, default=12, help="Initial 4800 bytes to observe before sending $PSILFDX,,R")
    ap.add_argument("--post-switch-warmup-s", type=float, default=0.8, help="Ignore serial bytes for this long after switching to FDX baud")
    ap.add_argument("--stream-stale-timeout-s", type=float, default=2.5, help="Mark stream stale after this many seconds without a valid frame")
    ap.add_argument("--simulate-log", help="Use captured log instead of serial")
    ap.add_argument("--speed-source", choices=["bsp", "sog"], default="bsp")
    ap.add_argument("--bsp-scale", type=float, default=0.1)
    ap.add_argument("--bsp-offset", type=float, default=0.0)
    ap.add_argument("--depth-scale", type=float, default=0.01)
    ap.add_argument("--update-rate", type=float, default=1.0, help="Dashboard update rate in Hz")
    ap.add_argument("--orc-tn-factor", type=float, default=1.0, help="Scale factor for ORC target speeds (0.5..1.5)")
    ap.add_argument("--damping-enabled", action="store_true", help="Enable PT2 damping for calculated polar values")
    ap.add_argument("--damping-tau-s", type=float, default=0.0, help="PT2 damping time constant in seconds")
    ap.add_argument("--gps-time-sync-enabled", action="store_true", help="Enable system time sync from GPS time when available")
    ap.add_argument("--gps-time-sync-use-sudo", action="store_true", help="Use non-interactive sudo for time sync command (requires sudoers NOPASSWD)")
    ap.add_argument("--gps-time-sync-method", choices=["date", "timedatectl"], default="date", help="System clock sync command")
    ap.add_argument("--gps-time-sync-threshold-s", type=float, default=2.0, help="Only sync clock if |GPS - system| exceeds this threshold")
    ap.add_argument("--gps-time-sync-cooldown-s", type=float, default=300.0, help="Minimum seconds between GPS time sync attempts")
    ap.add_argument("--csv-log", help="Path to CSV log file. If set, values are recorded continuously.")
    ap.add_argument("--log-rate", type=float, default=0.0, help="CSV log rate in Hz. Use 0 for bus/frame rate.")
    ap.add_argument("--playback-speed", type=float, default=1.0, help="Playback speed for simulation")
    ap.add_argument("--host", default="0.0.0.0", help="Bind host (0.0.0.0 for LAN access)")
    ap.add_argument("--http-port", type=int, default=8000, help="HTTP port")
    ap.add_argument("--web-dir", default="web", help="Directory with static frontend files")
    ap.add_argument("--profile-store", default="profiles.json", help="Path to profile JSON store")
    ap.add_argument("--max-values-file", default="defaults/max_values.json", help="Path to persistent max-values JSON file")
    return ap.parse_args()


def main():
    args = parse_args()
    app = create_app(args)
    uvicorn.run(app, host=args.host, port=args.http_port)


if __name__ == "__main__":
    main()
