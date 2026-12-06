"""Laptop-side DroneCAN magnetometer processing (no flight controller).

The live source (`--source dronecan:<iface>...`) talks to a USB-CAN adapter
(SLCAN or SocketCAN) through the optional `dronecan` Python package
(PyDroneCAN). This module is deliberately importable *without* that package:
units, hard-iron, level heading, field-norm checks and sample building are
pure stdlib so they can be unit-tested with mocked messages.

Units (from the DroneCAN DSDL, not assumed):
  uavcan.equipment.ahrs.MagneticFieldStrength  (default ID 1001, deprecated)
  uavcan.equipment.ahrs.MagneticFieldStrength2 (default ID 1002)
  both declare `float16[3] magnetic_field_ga` as "Magnetic field readings,
  in Gauss, in body frame." SI tesla is avoided because of the float16 range.
  Conversion used here: 1 gauss = 100 microtesla (µT). The app contract
  (`contracts/sample.schema.json`) stores the field as `mag_uT`.

Body frame (ArduPilot / DroneCAN / FRD):
  X forward, Y right, Z down. For a LEVEL sensor (roll = pitch = 0) the
  magnetic heading, clockwise from magnetic north, is:

      heading_mag_deg = atan2(-By, Bx)     # wrapped to [0, 360)

  Checks at the four cardinals, horizontal component H > 0:
      North  0°:   B = (+H,  0, Z)  -> atan2( 0, +H) =   0
      East  90°:   B = ( 0, -H, Z)  -> atan2(+H,  0) =  90
      South 180°:  B = (-H,  0, Z)  -> atan2( 0, -H) = 180
      West  270°:  B = ( 0, +H, Z)  -> atan2(-H,  0) = 270

  This matches heading_core.heading_from_level and app._stubs.level_heading_deg.
  There is no tilt compensation: the result is only valid when the sensor is
  level. Samples are labelled LEVEL-ONLY.

True heading = wrap360(heading_mag + declination) with declination east-positive.

Nothing in this module has been run against a real CAN-L4-3100 or a real
USB-CAN adapter; tests use mocked messages only.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone

from ._stubs import level_heading_deg, wrap360

log = logging.getLogger("app.dronecan_mag")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "dronecan_mag.json")

# 1 G = 1e-4 T = 100 µT. Confirmed against the DSDL comment "in Gauss".
GAUSS_TO_UT = 100.0

# WMM-2025 at Pune, India. Evaluated independently with pygeomag 1.1.0
# (model WMM-2025, coefficients released 2024-11-13, valid 2025.0–2030.0)
# at 18.5204 N, 73.8567 E, height 0 m WGS84, date 2026-12-06
# (decimal year 2026.928767).
#   F = 43451.05 nT -> stored as 43451 nT = 43.451 µT
#   D = -0.1417°    -> stored as -0.14° (east-positive)
#   I = 27.16°
# Citation: Chulliat et al., 2025, The US/UK World Magnetic Model for
# 2025-2030, NOAA NCEI / British Geological Survey, doi:10.25923/prbc-s316.
# This is a model of the core field, not a local survey.
PUNE_LAT_DEG = 18.5204
PUNE_LON_DEG = 73.8567
PUNE_FIELD_NT = 43451.0
PUNE_FIELD_UT = 43.451
PUNE_DECLINATION_DEG = -0.14
PUNE_INCLINATION_DEG = 27.16
# Horizontal intensity H from the same pygeomag 1.1.0 WMM-2025 evaluation
# (result.h = 38660.68 nT), rounded like F (43451 nT -> 43.451 uT):
# 38661 nT = 38.661 uT. Equivalently F*cos(I) = 43.451*cos(27.16°) ≈ 38.657 uT.
# Used for the field-norm check when Z is not 3-D calibrated.
PUNE_HORIZONTAL_NT = 38661.0
PUNE_HORIZONTAL_UT = 38.661
PUNE_FIELD_SOURCE = (
    "WMM-2025 via pygeomag 1.1.0 at Pune 18.5204N, 73.8567E, height 0 m WGS84, "
    "2026-12-06 (decimal year 2026.9288). F=43451 nT (43.451 uT), "
    "H=38661 nT (38.661 uT, pygeomag h=38660.68 nT; equivalently "
    "F*cos(I)=43.451*cos(27.16 deg)~38.657 uT), D=-0.14 deg "
    "(east-positive), I=27.16 deg. Model released 2024-11-13, valid 2025.0-2030.0. "
    "Chulliat et al. 2025, NOAA NCEI / BGS, doi:10.25923/prbc-s316. Core-field "
    "model estimate, not a local survey."
)

CALIBRATION_TYPE_LEVEL_XY = "level_xy"
CALIBRATION_TYPE_3D = "3d"
KNOWN_CALIBRATION_TYPES = (CALIBRATION_TYPE_LEVEL_XY, CALIBRATION_TYPE_3D)

DEFAULT_TOLERANCE_FRAC = 0.20
DEFAULT_STALE_AFTER_S = 2.0
DEFAULT_BITRATE = 1_000_000
# For a level, no-accel stream, heading_core multiplies quality by
# no_accel_quality_factor (0.7). The default uncalibrated factor 0.5 would
# then give 0.35 after expected_field is set to the Pune WMM value, which is
# already above quality_min 0.3. 0.4 keeps an uncalibrated in-range sample
# at 0.28, below the gate. A saved level_xy calibration (X/Y only) is counted
# as calibrated; quality is then scored on horizontal intensity vs H, with
# the dip check skipped, and is limited by the no-accel factor 0.7.
UNCALIBRATED_QUALITY_FACTOR = 0.4
HEADING_MODE = "LEVEL-ONLY"
WARN_FIELD_NORM = "FIELD_NORM_OUT_OF_RANGE"

# Node-id 0 is the broadcast address; valid device IDs are 1..127.
NODE_ID_MIN, NODE_ID_MAX = 1, 127


class DroneCANUnavailable(RuntimeError):
    """Raised when the optional `dronecan` package is required but missing."""


def import_dronecan():
    """Import PyDroneCAN or raise a clear, actionable error.

    The rest of the app never imports this at module load, so sim / replay /
    serial / ingest keep working when the package is not installed.
    """
    try:
        import dronecan
    except ImportError as e:
        raise DroneCANUnavailable(
            "The Python package 'dronecan' (PyDroneCAN) is not installed, so "
            "the DroneCAN magnetometer source cannot be opened. Install it "
            "with:  pip install dronecan    Other sources (sim, replay, "
            "serial, ingest) are unaffected."
        ) from e
    return dronecan


def gauss_to_uT(ga) -> list[float]:
    """Convert a 3-axis field in gauss to microtesla."""
    vals = _as3(ga)
    return [v * GAUSS_TO_UT for v in vals]


def field_norm_uT(mag_uT) -> float:
    x, y, z = _as3(mag_uT)
    return math.sqrt(x * x + y * y + z * z)


def apply_hard_iron(mag_uT, offsets_uT) -> list[float]:
    """Subtract hard-iron offsets (same body frame, µT). Missing/short offsets are 0."""
    bx, by, bz = _as3(mag_uT)
    ox, oy, oz = _as3(offsets_uT, default=0.0)
    return [bx - ox, by - oy, bz - oz]


def true_heading_deg(mag_uT, declination_deg: float = 0.0) -> float:
    """Level-only true heading: atan2(-By, Bx) + east-positive declination."""
    return wrap360(level_heading_deg(mag_uT) + (declination_deg or 0.0))


def field_norm_ok(norm_uT: float, expected_uT: float, tolerance_frac: float) -> bool:
    if not (math.isfinite(norm_uT) and math.isfinite(expected_uT) and expected_uT > 0
            and math.isfinite(tolerance_frac) and tolerance_frac >= 0):
        return False
    return abs(norm_uT - expected_uT) <= expected_uT * tolerance_frac


def minmax_offsets(mins, maxs) -> list[float]:
    """Classic hard-iron estimate: offset = (min + max) / 2 per axis (µT)."""
    mn, mx = _as3(mins), _as3(maxs)
    for a, b in zip(mn, mx):
        if not (math.isfinite(a) and math.isfinite(b)):
            raise ValueError("min/max calibration needs a finite range on every axis")
        if b < a:
            raise ValueError("min/max calibration: a max is smaller than the corresponding min")
    return [(a + b) / 2.0 for a, b in zip(mn, mx)]


def minmax_level_xy_offsets(mins, maxs, z_offset_uT: float = 0.0) -> list[float]:
    """Level-yaw hard-iron: X/Y midpoints only; Z stays z_offset_uT (default 0).

    A level yaw does not move Bz, so (min_z+max_z)/2 absorbs the vertical
    Earth field. That is the D18 bug; this helper leaves Z alone.
    """
    ox, oy, _oz = minmax_offsets(mins, maxs)
    return [ox, oy, float(z_offset_uT)]


def horizontal_norm_uT(mag_uT) -> float:
    x, y, _z = _as3(mag_uT)
    return math.hypot(x, y)


def expected_horizontal_uT(cfg: dict | None = None) -> float:
    """Expected horizontal intensity H (µT). Prefer the config / pygeomag H."""
    cfg = cfg or {}
    if cfg.get("expected_horizontal_uT") is not None:
        return float(cfg["expected_horizontal_uT"])
    f = float(cfg.get("expected_field_uT") or PUNE_FIELD_UT)
    dip = cfg.get("expected_dip_deg")
    inc = PUNE_INCLINATION_DEG if dip is None else float(dip)
    return f * math.cos(math.radians(inc))


def iso_calibrated_at(now: datetime | None = None) -> str:
    """ISO-8601 timestamp with a timezone offset (UTC if none is given)."""
    ts = now or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.isoformat(timespec="seconds")


def calibration_type_of(cfg: dict | None) -> str | None:
    if not cfg:
        return None
    typ = cfg.get("calibration_type")
    if typ is None or typ == "":
        return None
    typ = str(typ)
    return typ if typ in KNOWN_CALIBRATION_TYPES else typ


def is_core_calibrated(cfg: dict | None) -> bool:
    """True only for a post-D18 saved calibration with a known type.

    Pre-D18 configs may have hard_iron_calibrated=true and no calibration_type
    (legacy Z-absorbing min/max). Those are treated as uncalibrated for
    heading_core / go-to-direction; the user should re-run a level-yaw cal.
    A hand-edited hard_iron_calibrated=true with no type is also not counted.
    """
    if not cfg or not cfg.get("hard_iron_calibrated"):
        return False
    return calibration_type_of(cfg) in KNOWN_CALIBRATION_TYPES


def uses_horizontal_field_norm(cfg: dict | None) -> bool:
    """Skip the 3-D dip check and score |B|h against H unless type is 3d."""
    return calibration_type_of(cfg) != CALIBRATION_TYPE_3D


def sample_for_heading_core(sample: dict, cfg: dict | None = None) -> dict:
    """Copy of sample for heading_core. For level_xy / uncalibrated, Z is zeroed
    so the public field-norm check is the horizontal intensity vs H.
    The original sample (and recordings) keep the 3-axis mag_uT.
    """
    if not uses_horizontal_field_norm(cfg):
        return sample
    mag = sample.get("mag_uT")
    if not mag or len(list(mag)) < 2:
        return sample
    out = dict(sample)
    seq = list(mag)
    z = 0.0
    out["mag_uT"] = [float(seq[0]), float(seq[1]), z]
    return out


# --------------------------------------------------------------------------- config

def default_config() -> dict:
    return {
        "hard_iron_uT": [0.0, 0.0, 0.0],
        "declination_deg": PUNE_DECLINATION_DEG,
        "expected_field_uT": PUNE_FIELD_UT,
        "expected_field_nT": PUNE_FIELD_NT,
        "expected_dip_deg": PUNE_INCLINATION_DEG,
        "expected_horizontal_uT": PUNE_HORIZONTAL_UT,
        "expected_horizontal_nT": PUNE_HORIZONTAL_NT,
        "expected_field_source": PUNE_FIELD_SOURCE,
        "field_tolerance_frac": DEFAULT_TOLERANCE_FRAC,
        "stale_after_s": DEFAULT_STALE_AFTER_S,
        "z_offset_uT": 0.0,
        "hard_iron_calibrated": False,
        "calibration_type": None,
        "calibrated_at": None,
        "location": {
            "name": "Pune, India",
            "lat_deg": PUNE_LAT_DEG,
            "lon_deg": PUNE_LON_DEG,
            "alt_m": 0.0,
            "date": "2026-12-06",
            "model": "WMM-2025",
        },
    }


def load_config(path: str | None = None) -> dict:
    """Load config JSON, filling any missing keys from the Pune / WMM-2025 defaults."""
    cfg = default_config()
    path = path or DEFAULT_CONFIG_PATH
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict):
            raise ValueError(f"dronecan config {path} must be a JSON object")
        _merge_config(cfg, doc)
    cfg["_path"] = os.path.abspath(path) if path else None
    return cfg


def save_config(cfg: dict, path: str | None = None) -> str:
    path = path or cfg.get("_path") or DEFAULT_CONFIG_PATH
    out = {k: v for k, v in cfg.items() if not str(k).startswith("_")}
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, sort_keys=False)
        f.write("\n")
    os.replace(tmp, path)
    return os.path.abspath(path)


def _merge_config(dst: dict, src: dict) -> None:
    if "hard_iron_uT" in src:
        dst["hard_iron_uT"] = _as3(src["hard_iron_uT"], default=0.0)
    for key, typ in (("declination_deg", float), ("expected_field_uT", float),
                     ("expected_field_nT", float), ("expected_dip_deg", float),
                     ("expected_horizontal_uT", float), ("expected_horizontal_nT", float),
                     ("field_tolerance_frac", float), ("stale_after_s", float),
                     ("z_offset_uT", float)):
        if key in src and src[key] is not None:
            dst[key] = typ(src[key])
    if "hard_iron_calibrated" in src:
        dst["hard_iron_calibrated"] = bool(src["hard_iron_calibrated"])
    if "calibration_type" in src:
        typ = src["calibration_type"]
        dst["calibration_type"] = None if typ in (None, "") else str(typ)
    if "calibrated_at" in src:
        ts = src["calibrated_at"]
        dst["calibrated_at"] = None if ts in (None, "") else str(ts)
    if "expected_field_source" in src and isinstance(src["expected_field_source"], str):
        dst["expected_field_source"] = src["expected_field_source"]
    if isinstance(src.get("location"), dict):
        loc = dict(dst.get("location") or {})
        loc.update(src["location"])
        dst["location"] = loc


# --------------------------------------------------------------------------- source spec

def parse_dronecan_spec(spec: str) -> dict:
    """Parse `dronecan:<iface>[,bitrate=1000000][,node=125][,baudrate=115200]`.

    `iface` is a SLCAN serial port (COM5, /dev/ttyACM0) or a SocketCAN name
    (can0). `node` is an optional publisher filter (default: accept any and
    log the node id seen). `bitrate` is the CAN bitrate (default 1 Mbps, the
    rate reported for the user's MatekL431-GPS v1.7). `baudrate` is optional
    and only applies to the USB-serial link of an SLCAN adapter.
    """
    if spec is None or not str(spec).strip():
        raise ValueError("dronecan needs an interface: dronecan:<iface>[,bitrate=1000000][,node=125]")
    text = str(spec).strip()
    kind, sep, rest = text.partition(":")
    if sep:
        if kind != "dronecan":
            raise ValueError(f"not a dronecan source: {spec!r}")
    else:
        rest = kind
    if not rest.strip():
        raise ValueError("dronecan needs an interface: dronecan:<iface>[,bitrate=1000000][,node=125]")
    parts = [p.strip() for p in rest.split(",")]
    iface = parts[0]
    if not iface or "=" in iface:
        raise ValueError("dronecan needs an interface: dronecan:<iface>[,bitrate=1000000][,node=125]")
    bitrate = DEFAULT_BITRATE
    node = None
    baudrate = None
    for p in parts[1:]:
        if not p:
            continue
        if "=" not in p:
            raise ValueError(f"unknown dronecan option {p!r}; use bitrate=, node= or baudrate=")
        k, _, v = p.partition("=")
        k, v = k.strip().lower(), v.strip()
        if k == "bitrate":
            try:
                bitrate = int(v, 10)
            except ValueError as e:
                raise ValueError(f"bitrate must be a positive integer, not {v!r}") from e
            if bitrate <= 0:
                raise ValueError("bitrate must be a positive integer")
        elif k == "node":
            try:
                node = int(v, 10)
            except ValueError as e:
                raise ValueError(f"node must be a DroneCAN node-id 1..127, not {v!r}") from e
            if not (NODE_ID_MIN <= node <= NODE_ID_MAX):
                raise ValueError("node must be a DroneCAN node-id in 1..127")
        elif k == "baudrate":
            try:
                baudrate = int(v, 10)
            except ValueError as e:
                raise ValueError(f"baudrate must be a positive integer, not {v!r}") from e
            if baudrate <= 0:
                raise ValueError("baudrate must be a positive integer")
        else:
            raise ValueError(f"unknown dronecan option {k!r}; use bitrate=, node= or baudrate=")
    return {"iface": iface, "bitrate": bitrate, "node": node, "baudrate": baudrate}


# --------------------------------------------------------------------------- message extraction (mocked or real)

def extract_mag_event(event) -> dict:
    """Pull (gauss field, node id, message name, sensor_id) out of a DroneCAN event or a mock.

    A mock may be:
      * an object with `.message.magnetic_field_ga` and `.transfer.source_node_id`
      * an object / mapping that itself has `magnetic_field_ga`
      * a 3-sequence of gauss values (node id unknown)
    """
    if event is None:
        raise ValueError("empty DroneCAN event")
    if isinstance(event, (list, tuple)) and len(event) == 3:
        return {"magnetic_field_ga": _as3(event), "node_id": None,
                "message": "MagneticFieldStrength", "sensor_id": None}
    msg = getattr(event, "message", None)
    transfer = getattr(event, "transfer", None)
    if msg is None:
        msg = event
    if isinstance(msg, dict):
        ga = msg.get("magnetic_field_ga")
        node_id = msg.get("node_id")
        sensor_id = msg.get("sensor_id")
        name = msg.get("message") or msg.get("type") or "MagneticFieldStrength"
    else:
        ga = getattr(msg, "magnetic_field_ga", None)
        node_id = getattr(transfer, "source_node_id", None) if transfer is not None else getattr(msg, "source_node_id", None)
        sensor_id = getattr(msg, "sensor_id", None) if hasattr(msg, "sensor_id") else None
        typ = getattr(msg, "_type", None)
        name = getattr(typ, "full_name", None) or type(msg).__name__
    if ga is None:
        raise ValueError("DroneCAN event has no magnetic_field_ga")
    if "MagneticFieldStrength2" in str(name):
        name = "MagneticFieldStrength2"
    elif "MagneticFieldStrength" in str(name):
        name = "MagneticFieldStrength"
    elif hasattr(msg, "sensor_id"):
        name = "MagneticFieldStrength2"
    return {
        "magnetic_field_ga": _as3(ga),
        "node_id": int(node_id) if node_id is not None else None,
        "message": name,
        "sensor_id": None if sensor_id is None else int(sensor_id),
    }


def build_sample(mag_uT, t=None, *, node_id=None, message="MagneticFieldStrength",
                 sensor_id=None, iface=None, field_ok=True, stale=False,
                 heading_magnetic_deg=None, heading_true_deg=None,
                 field_norm=None, offsets_applied=None, extra_meta=None) -> dict:
    """A contract Sample: source is always 'hardware'. Never claims to be verified."""
    now = time.time() if t is None else float(t)
    meta = {
        "level_only": True,
        "heading_mode": HEADING_MODE,
        "field_norm_uT": None if field_norm is None else float(field_norm),
        "field_norm_ok": bool(field_ok),
        "stale": bool(stale),
        "dronecan": {
            "node_id": node_id,
            "message": message,
            "sensor_id": sensor_id,
            "iface": iface,
        },
    }
    if heading_magnetic_deg is not None:
        meta["heading_magnetic_deg"] = float(heading_magnetic_deg)
    if heading_true_deg is not None:
        meta["heading_true_deg"] = float(heading_true_deg)
    if offsets_applied is not None:
        meta["hard_iron_uT"] = [float(v) for v in _as3(offsets_applied, default=0.0)]
    if not field_ok:
        meta["quality_flags"] = [WARN_FIELD_NORM]
    if extra_meta:
        meta.update(extra_meta)
    return {
        "t": now,
        "source": "hardware",
        "mag_uT": [float(v) for v in _as3(mag_uT)],
        # No accel_g: heading_core then assumes level and raises WARN_NO_ACCEL.
        # Inventing a gravity vector would pretend we have tilt compensation.
        "meta": meta,
    }


# --------------------------------------------------------------------------- processor (thread-safe, no I/O)

class DroneCANProcessor:
    """Hard-iron, heading, field-norm and stale checks plus optional min/max collection."""

    def __init__(self, cfg: dict | None = None, *, iface: None | str = None,
                 node_filter: int | None = None):
        self.cfg = dict(cfg or default_config())
        self.iface = iface
        self.node_filter = node_filter
        self._lock = threading.Lock()
        self.last_msg_mono: float | None = None
        self.last_node_id: int | None = None
        self.seen_nodes: set[int] = set()
        self.ignored_nodes: set[int] = set()
        self.n_accepted = 0
        self.n_ignored = 0
        self.cal = MinMaxCollector()

    def set_offsets(self, offsets_uT) -> None:
        with self._lock:
            self.cfg["hard_iron_uT"] = _as3(offsets_uT, default=0.0)

    @property
    def offsets(self) -> list[float]:
        return list(self.cfg.get("hard_iron_uT") or [0.0, 0.0, 0.0])

    @property
    def declination_deg(self) -> float:
        return float(self.cfg.get("declination_deg") or 0.0)

    def is_stale(self, now_mono: float | None = None, stale_after_s: float | None = None) -> bool:
        with self._lock:
            last = self.last_msg_mono
        if last is None:
            return True
        limit = self.cfg.get("stale_after_s", DEFAULT_STALE_AFTER_S) if stale_after_s is None else stale_after_s
        return (now_mono if now_mono is not None else time.monotonic()) - last > float(limit)

    def handle_event(self, event, *, t=None, now_mono=None) -> dict | None:
        """Process one (possibly mocked) MagneticFieldStrength[2] event.

        Returns a contract Sample, or None if the node-id filter rejected it.
        """
        ev = extract_mag_event(event)
        node_id = ev["node_id"]
        with self._lock:
            if node_id is not None:
                if node_id not in self.seen_nodes:
                    log.info("DroneCAN MagneticFieldStrength from node %s (%s)",
                             node_id, ev["message"])
                    self.seen_nodes.add(node_id)
                if self.node_filter is not None and node_id != self.node_filter:
                    if node_id not in self.ignored_nodes:
                        log.info("Ignoring DroneCAN node %s (filter is node=%s)",
                                 node_id, self.node_filter)
                        self.ignored_nodes.add(node_id)
                    self.n_ignored += 1
                    return None
            self.last_node_id = node_id
            self.last_msg_mono = time.monotonic() if now_mono is None else float(now_mono)
            self.n_accepted += 1
            offsets = list(self.cfg.get("hard_iron_uT") or [0.0, 0.0, 0.0])
            expected_f = float(self.cfg.get("expected_field_uT") or PUNE_FIELD_UT)
            expected_h = expected_horizontal_uT(self.cfg)
            tol = float(self.cfg.get("field_tolerance_frac", DEFAULT_TOLERANCE_FRAC))
            decl = float(self.cfg.get("declination_deg") or 0.0)
            collecting = self.cal.active
            cal_type = calibration_type_of(self.cfg)
            cal_at = self.cfg.get("calibrated_at")
            cal_flag = bool(self.cfg.get("hard_iron_calibrated"))

        raw_uT = gauss_to_uT(ev["magnetic_field_ga"])
        if collecting:
            self.cal.update(raw_uT)
        cal_uT = apply_hard_iron(raw_uT, offsets)
        norm3 = field_norm_uT(cal_uT)
        horiz = horizontal_norm_uT(cal_uT)
        if cal_type == CALIBRATION_TYPE_3D:
            ok = field_norm_ok(norm3, expected_f, tol)
        else:
            ok = field_norm_ok(horiz, expected_h, tol)
        h_mag = level_heading_deg(cal_uT)
        h_true = wrap360(h_mag + decl)
        stale = False
        extra = {
            "field_horizontal_uT": horiz,
            "hard_iron_calibrated": cal_flag,
        }
        if cal_type is not None:
            extra["calibration_type"] = cal_type
        if cal_at:
            extra["calibrated_at"] = cal_at
        return build_sample(
            cal_uT, t=t,
            node_id=node_id, message=ev["message"], sensor_id=ev["sensor_id"],
            iface=self.iface, field_ok=ok, stale=stale,
            heading_magnetic_deg=h_mag, heading_true_deg=h_true,
            field_norm=norm3, offsets_applied=offsets,
            extra_meta=extra,
        )

    def start_minmax(self) -> None:
        self.cal.start()

    def stop_minmax(self) -> dict:
        return self.cal.snapshot()

    def finish_minmax_and_save(self, path: str | None = None,
                               calibration_type: str = CALIBRATION_TYPE_LEVEL_XY) -> dict:
        """Compute offsets from the collected range, store them, write the config file.

        The documented UI / `--dronecan-calibrate-s` path is level_xy: X/Y
        midpoints only, Z = z_offset_uT (default 0). Pass calibration_type='3d'
        for a tumble / full three-axis min/max (Z included). A timestamp is
        stored in calibrated_at (ISO-8601 with timezone).
        """
        typ = calibration_type or CALIBRATION_TYPE_LEVEL_XY
        if typ not in KNOWN_CALIBRATION_TYPES:
            raise ValueError(
                f"calibration_type must be 'level_xy' or '3d', not {calibration_type!r}"
            )
        z_off = float(self.cfg.get("z_offset_uT") or 0.0)
        snap = self.cal.finish(calibration_type=typ, z_offset_uT=z_off)
        offsets = snap["offsets_uT"]
        stamped = iso_calibrated_at()
        with self._lock:
            self.cfg["hard_iron_uT"] = offsets
            self.cfg["hard_iron_calibrated"] = True
            self.cfg["calibration_type"] = typ
            self.cfg["calibrated_at"] = stamped
            written = save_config(self.cfg, path)
        snap["saved"] = written
        snap["hard_iron_uT"] = offsets
        snap["calibration_type"] = typ
        snap["calibrated_at"] = stamped
        return snap


class MinMaxCollector:
    def __init__(self):
        self._lock = threading.Lock()
        self.active = False
        self.n = 0
        self.mins = [math.inf, math.inf, math.inf]
        self.maxs = [-math.inf, -math.inf, -math.inf]

    def start(self) -> None:
        with self._lock:
            self.active = True
            self.n = 0
            self.mins = [math.inf, math.inf, math.inf]
            self.maxs = [-math.inf, -math.inf, -math.inf]

    def update(self, mag_uT) -> None:
        x, y, z = _as3(mag_uT)
        with self._lock:
            if not self.active:
                return
            for i, v in enumerate((x, y, z)):
                if v < self.mins[i]:
                    self.mins[i] = v
                if v > self.maxs[i]:
                    self.maxs[i] = v
            self.n += 1

    def snapshot(self) -> dict:
        with self._lock:
            return self._snap_unlocked()

    def finish(self, calibration_type: str = CALIBRATION_TYPE_LEVEL_XY,
               z_offset_uT: float = 0.0) -> dict:
        with self._lock:
            snap = self._snap_unlocked()
            if self.n < 2:
                raise ValueError("rotate-360 calibration needs at least two samples")
            typ = calibration_type or CALIBRATION_TYPE_LEVEL_XY
            if typ == CALIBRATION_TYPE_3D:
                offsets = minmax_offsets(self.mins, self.maxs)
            elif typ == CALIBRATION_TYPE_LEVEL_XY:
                offsets = minmax_level_xy_offsets(self.mins, self.maxs, z_offset_uT)
            else:
                raise ValueError(
                    f"calibration_type must be 'level_xy' or '3d', not {calibration_type!r}"
                )
            snap["offsets_uT"] = offsets
            snap["calibration_type"] = typ
            self.active = False
            return snap

    def _snap_unlocked(self) -> dict:
        ready = self.n >= 2 and all(math.isfinite(v) for v in self.mins + self.maxs)
        return {
            "active": self.active,
            "n": self.n,
            "mins_uT": [None if not math.isfinite(v) else v for v in self.mins],
            "maxs_uT": [None if not math.isfinite(v) else v for v in self.maxs],
            "offsets_uT": (minmax_offsets(self.mins, self.maxs) if ready else None),
        }


def _as3(values, default=None) -> list[float]:
    if values is None:
        if default is None:
            raise ValueError("expected 3 finite numbers")
        return [float(default), float(default), float(default)]
    try:
        seq = list(values)
    except TypeError as e:
        raise ValueError("expected 3 finite numbers") from e
    if len(seq) < 3:
        if default is None:
            raise ValueError("expected 3 finite numbers")
        seq = list(seq) + [default] * (3 - len(seq))
    out = []
    for v in seq[:3]:
        try:
            fv = float(v)
        except (TypeError, ValueError) as e:
            raise ValueError("expected 3 finite numbers") from e
        if not math.isfinite(fv):
            raise ValueError("expected 3 finite numbers")
        out.append(fv)
    return out


def make_core_config(cfg: dict | None = None):
    """Public heading_core.CoreConfig for a DroneCAN source, or None if heading_core is absent.

    Does not change heading_core itself. When calibration_type is '3d' (an
    explicit tumble / three-axis cal), expected_field_uT is the total field F
    and expected_dip_deg is set (WMM I, positive = field down). Otherwise
    (level_xy, uncalibrated, or a legacy config with no type) the dip check
    is skipped and expected_field_uT is the horizontal intensity H, used
    together with sample_for_heading_core() which zeros Z so heading_core's
    3-D |B| check is the horizontal-only norm vs H.
    """
    cfg = cfg or default_config()
    try:
        from heading_core import CoreConfig
    except Exception:
        return None
    if is_core_calibrated(cfg) and calibration_type_of(cfg) == CALIBRATION_TYPE_3D:
        field = float(cfg.get("expected_field_uT") or PUNE_FIELD_UT)
        dip = cfg.get("expected_dip_deg")
        dip = PUNE_INCLINATION_DEG if dip is None else float(dip)
        horizontal = False
    else:
        field = expected_horizontal_uT(cfg)
        dip = None
        horizontal = True
    obj = CoreConfig(
        expected_field_uT=field,
        expected_dip_deg=dip,
        uncalibrated_quality_factor=UNCALIBRATED_QUALITY_FACTOR,
    )
    # Extra attribute heading_core ignores; CoreAdapter uses it to zero Z.
    obj._hm_horizontal_norm = horizontal
    return obj


def level_only_calibration_dict(cfg: dict | None = None, n_samples: int = 0) -> dict:
    """Identity heading_core calibration: hard-iron was already applied in the source.

    Used so a completed level_xy or 3d hard-iron counts as calibrated
    (clears NOT_CALIBRATED) without subtracting the offsets a second time.
    field_uT matches the CoreConfig reference (H for level_xy, F for 3d)
    because heading_core prefers Calibration.field_uT when present.
    """
    cfg = cfg or default_config()
    if is_core_calibrated(cfg) and calibration_type_of(cfg) == CALIBRATION_TYPE_3D:
        field = float(cfg.get("expected_field_uT") or PUNE_FIELD_UT)
    else:
        field = expected_horizontal_uT(cfg)
    return {
        "version": 1,
        "method": "manual",
        "offset_uT": [0.0, 0.0, 0.0],
        "soft_iron": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        "field_uT": field,
        "residual_rms_uT": None,
        "n_samples": int(n_samples),
        "coverage": None,
    }

