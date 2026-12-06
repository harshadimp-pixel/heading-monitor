#!/usr/bin/env python3
"""Independent virtual checks for feat-dronecan-source @ c6fae2b. T6 auditor.
Does not modify product code. Writes JSON + text evidence under out/.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import traceback
from pathlib import Path

CLONE = Path("/workspace/audit/dronecan_c6fae2b/clone")
OUT = Path("/workspace/audit/dronecan_c6fae2b/out")
sys.path.insert(0, str(CLONE))

import numpy as np

from app.dronecan_mag import (
    DEFAULT_CONFIG_PATH,
    GAUSS_TO_UT,
    PUNE_DECLINATION_DEG,
    PUNE_FIELD_UT,
    PUNE_INCLINATION_DEG,
    apply_hard_iron,
    build_sample,
    field_norm_ok,
    field_norm_uT,
    gauss_to_uT,
    level_heading_deg,
    load_config,
    minmax_offsets,
    parse_dronecan_spec,
    save_config,
    true_heading_deg,
    DroneCANProcessor,
    DroneCANUnavailable,
    import_dronecan,
)
from heading_core.config import CoreConfig, NOMINAL_FIELD_UT
from heading_core.estimator import HeadingEstimator
from heading_core.calibration import Calibration
from heading_core import WARN_NOT_CALIBRATED, WARN_NO_ACCEL

# target quality gate
import json as _json
tgt = _json.loads((CLONE / "config" / "target_heading.json").read_text())
QUALITY_MIN = float(tgt["quality_min"])

results = {"quality_min": QUALITY_MIN, "nominal_field_uT_core": NOMINAL_FIELD_UT}


def wrap360(d):
    return d % 360.0


def ang_err(a, b):
    return abs((a - b + 180) % 360 - 180)


# --------------------------------------------------------------------------- item 2: heading sign / frame
H = 38.661  # approx F*cos(I) horizontal, but for heading only ratio matters
# Body FRD, Earth field north, level: Bx=|H|cos(psi), By=-|H|sin(psi)
cardinals = {
    "N": 0.0,
    "E": 90.0,
    "S": 180.0,
    "W": 270.0,
}
heading_rows = []
for name, psi in list(cardinals.items()) + [("45", 45.0), ("359", 359.0), ("1", 1.0)]:
    psi = float(psi)
    bx = H * math.cos(math.radians(psi))
    by = -H * math.sin(math.radians(psi))
    bz = 19.83
    mag = [bx, by, bz]
    h_mag = level_heading_deg(mag)
    h_true0 = true_heading_deg(mag, 0.0)
    h_true_pune = true_heading_deg(mag, PUNE_DECLINATION_DEG)
    # atan2(-By, Bx)
    direct = wrap360(math.degrees(math.atan2(-by, bx)))
    heading_rows.append({
        "case": name, "psi": psi, "Bx": bx, "By": by, "Bz": bz,
        "level_heading_deg": h_mag, "atan2_minusBy_Bx": direct,
        "true_decl0": h_true0, "true_pune_decl": h_true_pune,
        "err_vs_psi": ang_err(h_mag, psi),
        "pass": ang_err(h_mag, psi) < 1e-9 or ang_err(h_mag, psi) < 1e-6,
    })
# East-positive declination: magnetic heading 0, D=-0.14 => true = 359.86
results["heading"] = heading_rows

# --------------------------------------------------------------------------- item 3: units and norm window
ga = [0.38661, 0.0, 0.1983]  # gauss
uT = gauss_to_uT(ga)
mG = [v * 10.0 for v in uT]  # 1 uT = 10 mG; also ga*1000 = mG
# identity: ga * 1000 mG = ga * 100 uT * 10
unit_ok = all(abs(a * 1000 - b * 10) < 1e-9 for a, b in zip(ga, uT))
exp, tol = PUNE_FIELD_UT, 0.20
lo, hi = exp * (1 - tol), exp * (1 + tol)
norm_cases = []
for label, n in [
    ("exact_Pune", 43.451),
    ("Dhayari_WMM", 43.4150),
    ("433mG_hypothetical_not_a_found_log", 43.3),
    ("434.51mG", 43.451),
    ("window_lo", lo),
    ("window_hi", hi),
    ("just_below_lo", lo - 0.001),
    ("just_above_hi", hi + 0.001),
    ("50uT_core_placeholder", 50.0),
]:
    norm_cases.append({
        "label": label, "norm_uT": n, "ok": field_norm_ok(n, exp, tol),
        "window_uT": [lo, hi], "window_mG": [lo * 10, hi * 10],
    })
results["units"] = {
    "GAUSS_TO_UT": GAUSS_TO_UT,
    "example_ga": ga, "example_uT": uT, "example_mG_from_uT": mG,
    "gauss_times_1000_equals_mG_identity": unit_ok,
    "norm_window": norm_cases,
}

# --------------------------------------------------------------------------- item 4: calibration maths
rng = np.random.default_rng(20261206)
true_off = np.array([12.0, -7.5, 4.0])  # uT
F = 43.451
I = PUNE_INCLINATION_DEG
# Earth field NED: (F cos I, 0, F sin I) for magnetic north, D=0 in this body exercise
Bh = F * math.cos(math.radians(I))
Bv = F * math.sin(math.radians(I))  # +Z down when level facing north... wait NED Z-down: +F sin I


def body_level(psi_deg):
    # Earth north in NED: [Bh, 0, Bv]
    # body FRD at yaw psi (heading clockwise from north):
    # Bx = Bh cos psi, By = -Bh sin psi, Bz = Bv
    psi = math.radians(psi_deg)
    return np.array([Bh * math.cos(psi), -Bh * math.sin(psi), Bv], dtype=float)


# level yaw spin + noise
ys = np.linspace(0, 360, 361, endpoint=True)
noise_std = 0.3
level_samples = []
for psi in ys:
    b = body_level(psi) + true_off + rng.normal(0, noise_std, 3)
    level_samples.append(b)
level_arr = np.array(level_samples)
mn, mx = level_arr.min(0), level_arr.max(0)
est_level = np.array(minmax_offsets(mn, mx))

# 3D tumble: random orientations covering the sphere
def rot_body(yaw, pitch, roll, Bned):
    # ZYX: b = Ryaw^T? Standard aerospace: body = R_bn * ned, R_bn = Rz(yaw) @ Ry(pitch) @ Rx(roll)? 
    # For FRD / NED, C_bn (ned to body) = R_x(roll) R_y(pitch) R_z(yaw) applied to NED? 
    # Common: v_body = R_z(yaw)^T? Let's use:
    # yaw psi: rotation about down from north to body x.
    # v_ned = R * v_body with R = yaw-pitch-roll (ZYX). v_body = R.T @ v_ned
    y, p, r = map(math.radians, (yaw, pitch, roll))
    cz, sz = math.cos(y), math.sin(y)
    cy, sy = math.cos(p), math.sin(p)
    cx, sx = math.cos(r), math.sin(r)
    # R_ned_from_body (ZYX):
    R = np.array([
        [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
        [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
        [-sy, cy * sx, cy * cx],
    ])
    return R.T @ Bned

Bned = np.array([Bh, 0.0, Bv])
tumble = []
for yaw in range(0, 360, 15):
    for pitch in range(-90, 91, 30):
        for roll in range(-180, 181, 45):
            b = rot_body(yaw, pitch, roll, Bned) + true_off + rng.normal(0, noise_std, 3)
            tumble.append(b)
tumble = np.array(tumble)
est_tumble = np.array(minmax_offsets(tumble.min(0), tumble.max(0)))

# empty / inverted should raise
cal_errors = {}
try:
    minmax_offsets([1, 0, 0], [0, 1, 1])
    cal_errors["inverted"] = "NO_RAISE"
except ValueError as e:
    cal_errors["inverted"] = str(e)
try:
    minmax_offsets([math.nan, 0, 0], [1, 1, 1])
    cal_errors["nan"] = "NO_RAISE"
except ValueError as e:
    cal_errors["nan"] = str(e)

# JSON round-trip + malformed in a temp dir (do not write repo config)
cfg_io = {}
with tempfile.TemporaryDirectory(prefix="dc-cfg-") as td:
    p = Path(td) / "dronecan_mag.json"
    cfg = load_config(str(CLONE / "config" / "dronecan_mag.json"))
    cfg["hard_iron_uT"] = est_level.tolist()
    saved = save_config(cfg, str(p))
    back = load_config(str(p))
    cfg_io["default_path"] = DEFAULT_CONFIG_PATH
    cfg_io["saved_path"] = saved
    cfg_io["roundtrip_offsets"] = back["hard_iron_uT"]
    cfg_io["roundtrip_match"] = all(abs(a - b) < 1e-12 for a, b in zip(back["hard_iron_uT"], est_level))
    # missing file -> defaults
    missing = load_config(str(Path(td) / "no_such.json"))
    cfg_io["missing_file_fills_defaults"] = missing["expected_field_uT"] == 43.451 and missing["hard_iron_uT"] == [0.0, 0.0, 0.0]
    # malformed
    bad = Path(td) / "bad.json"
    bad.write_text("{not json")
    try:
        load_config(str(bad))
        cfg_io["malformed"] = "NO_RAISE"
    except Exception as e:
        cfg_io["malformed"] = f"{type(e).__name__}: {e}"
    bad2 = Path(td) / "list.json"
    bad2.write_text("[1,2,3]\n")
    try:
        load_config(str(bad2))
        cfg_io["malformed_list"] = "NO_RAISE"
    except ValueError as e:
        cfg_io["malformed_list"] = str(e)
    # partial file fills defaults
    partial = Path(td) / "partial.json"
    partial.write_text('{"declination_deg": 1.5}\n')
    part = load_config(str(partial))
    cfg_io["partial_decl"] = part["declination_deg"]
    cfg_io["partial_keeps_expected_field"] = part["expected_field_uT"]

results["calibration"] = {
    "true_offsets_uT": true_off.tolist(),
    "noise_std_uT": noise_std,
    "earth_Bh_uT": Bh,
    "earth_Bv_uT": Bv,
    "level_yaw_minmax": est_level.tolist(),
    "level_yaw_error": (est_level - true_off).tolist(),
    "level_yaw_Z_expected_bias_approx_Bv": Bv,
    "tumble_minmax": est_tumble.tolist(),
    "tumble_error": (est_tumble - true_off).tolist(),
    "errors": cal_errors,
    "config_io": cfg_io,
}

# --------------------------------------------------------------------------- item 5: stale / missing-node (processor, virtual)
proc = DroneCANProcessor()
stale_before = proc.is_stale()  # no message yet
# feed a fake message via processor API if any; else use last_msg_mono
import time
# Look at process method
process = getattr(proc, "accept", None) or getattr(proc, "on_message", None) or getattr(proc, "process", None)

# We'll timestamp-manipulate is_stale
now = time.monotonic()
proc.last_msg_mono = now
stale_fresh = proc.is_stale(now_mono=now, stale_after_s=2.0)
stale_old = proc.is_stale(now_mono=now + 2.01, stale_after_s=2.0)
stale_exact = proc.is_stale(now_mono=now + 2.0, stale_after_s=2.0)

# node filter via parse + processor
spec = parse_dronecan_spec("dronecan:/dev/ttyACM0,bitrate=1000000,node=125")
proc2 = DroneCANProcessor(node_filter=125)
# inspect accept API
methods = [n for n in dir(proc2) if not n.startswith("_") ]
results["stale"] = {
    "no_message_is_stale": stale_before,
    "fresh_not_stale": stale_fresh is False,
    "after_2_01s_stale": stale_old is True,
    "at_exactly_2s": stale_exact,
    "spec_node_125": spec,
    "processor_public_methods": methods,
}

# Missing package: import_dronecan should work in this venv; we simulate ImportError by
# checking the exception type/message via a child later. Here record the message text from source.
try:
    import_dronecan()
    results["stale"]["import_dronecan_in_venv"] = "available"
except DroneCANUnavailable as e:
    results["stale"]["import_dronecan_in_venv"] = str(e)

# --------------------------------------------------------------------------- item 6: quality / usability
Fsite = 43.451
Ideg = 27.16
Bh_s = Fsite * math.cos(math.radians(Ideg))
Bv_s = Fsite * math.sin(math.radians(Ideg))


def sample_at(psi=0.0, field=None, accel=None, source="hardware", t=0.0, hard_iron=None):
    field = field if field is not None else Fsite
    # scale a unit Pune-direction vector at heading psi
    bh = field * math.cos(math.radians(Ideg))
    bv = field * math.sin(math.radians(Ideg))
    bx = bh * math.cos(math.radians(psi))
    by = -bh * math.sin(math.radians(psi))
    mag = [bx, by, bv]
    if hard_iron:
        mag = [mag[i] + hard_iron[i] for i in range(3)]
        mag = apply_hard_iron(mag, hard_iron)
    s = build_sample(mag, node_id=125, iface="can0", message="MagneticFieldStrength2")
    s["t"] = t
    if accel is not None:
        s["accel_g"] = accel
    return s


def run_estimator(samples, cfg=None, cal=None, decl=PUNE_DECLINATION_DEG):
    est = HeadingEstimator(declination_deg=decl, config=cfg or CoreConfig())
    if cal is not None:
        est.calibration = cal
    outs = []
    for s in samples:
        outs.append(est.update(s) if hasattr(est, "update") else est.process(s) if hasattr(est, "process") else None)
    return outs


# discover API
est = HeadingEstimator(declination_deg=0.0, config=CoreConfig())
api = [n for n in dir(est) if n in ("update", "process", "push", "feed", "handle", "estimate", "step")]
# also methods with sample
api += [n for n in dir(est) if "process" in n.lower() or "update" in n.lower() or "sample" in n.lower()]
results["estimator_api"] = sorted(set(api))

# We'll fill quality after discovering the method name in a small probe
method = 'update'

quality_cases = []


def feed(est, s):
    fn = getattr(est, method)
    return fn(s)


# Build a short stream so noise term is defined (need >=2 for RMS); keep identical heading to keep noise ~0
def stream(field, n=8, dt=0.1, accel=None, hard_iron=None):
    return [sample_at(psi=10.0, field=field, accel=accel, t=i * dt, hard_iron=hard_iron) for i in range(n)]


def summarize(out, label, cfg_note):
    last = out[-1]
    return {
        "label": label,
        "cfg_note": cfg_note,
        "quality": last.get("quality"),
        "heading_deg": last.get("heading_deg"),
        "field_uT": last.get("field_uT"),
        "calibrated": last.get("calibrated"),
        "warnings": last.get("warnings"),
        "above_quality_min": (last.get("quality") or 0) > QUALITY_MIN,
        "debug_field_ref": (getattr(est_holder.get("est"), "last_debug", {}) or {}).get("field_ref_uT") if False else last,
    }

est_holder = {}

def case(label, samples, cfg=None, cal=None, decl=PUNE_DECLINATION_DEG):
    cfg = cfg or CoreConfig()
    est = HeadingEstimator(declination_deg=decl, config=cfg)
    if cal is not None:
        # support various setters
        if hasattr(est, "set_calibration"):
            est.set_calibration(cal)
        else:
            est.calibration = cal
    outs = [feed(est, s) for s in samples]
    last = outs[-1]
    dbg = getattr(est, "last_debug", {}) or {}
    quality_cases.append({
        "label": label,
        "quality": last.get("quality"),
        "heading_deg": last.get("heading_deg"),
        "field_uT": last.get("field_uT"),
        "calibrated_flag": last.get("calibrated"),
        "warnings": list(last.get("warnings") or []),
        "field_ref_uT": dbg.get("field_ref_uT"),
        "dip_deg": dbg.get("dip_deg"),
        "above_quality_min": float(last.get("quality") or 0) > QUALITY_MIN,
        "quality_min": QUALITY_MIN,
    })
    return last

# A: rotate-360 applied (mag already hard-iron corrected), no heading_core cal, no accel, Pune field, default CoreConfig (50 uT)
case("A_hardiron_only_Pune_defaultCore", stream(43.451, accel=None))

# B: same, CoreConfig.expected_field_uT = 43.451 (suggested fix)
case("B_hardiron_only_Pune_coreExpectsWMM", stream(43.451), cfg=CoreConfig(expected_field_uT=43.451))

# C: heading_core Calibration, no accel, Pune field, default expected 50 unless cal.field_uT set
try:
    cal_with_F = Calibration(offset_uT=[0, 0, 0], field_uT=43.451)
except TypeError:
    try:
        cal_with_F = Calibration(offset=[0, 0, 0], field_uT=43.451)
    except Exception as e:
        cal_with_F = e

if isinstance(cal_with_F, Exception):
    quality_cases.append({"label": "C_cal_construct_error", "error": repr(cal_with_F)})
else:
    case("C_headingcore_cal_with_field_uT_no_accel", stream(43.451), cal=cal_with_F)

# D: heading_core cal offsets only, no field_uT (still refs 50)
try:
    cal_off_only = Calibration(offset_uT=[0, 0, 0])
except TypeError:
    try:
        cal_off_only = Calibration(offset=[0, 0, 0])
    except Exception as e:
        cal_off_only = e
if not isinstance(cal_off_only, Exception):
    case("D_headingcore_cal_no_field_uT_refs50", stream(43.451), cal=cal_off_only)

# E: in-range window edges, hard-iron only, default core
case("E_window_lo_hardiron_only", stream(lo))
case("E_window_hi_hardiron_only", stream(hi))
case("E_50uT_hardiron_only", stream(50.0))

# F: with a plausible laptop accel (1 g down, specific force +Z in FRD is +1? or -1?)
# Do not guess a fake accel for the "no accel" question; optional comparison only if convention is known.
# LEVEL-ONLY path deliberately omits accel.

# G: Dhayari WMM 43.415
case("G_Dhayari_43.415_hardiron_only", stream(43.415))

# Theoretical breakdown for A
dev = abs(43.451 / 50.0 - 1.0)
q_field = 1.0 / (1.0 + (dev / 0.15) ** 2)
q_theory = q_field * 0.5 * 0.7
results["quality_theory_A"] = {
    "field_dev": dev, "q_field": q_field,
    "uncalibrated_quality_factor": 0.5, "no_accel_quality_factor": 0.7,
    "q_product": q_theory, "quality_min": QUALITY_MIN,
}

results["quality_cases"] = quality_cases

# Hub path (uses default CoreConfig unless wired)
try:
    from app.hub import Hub
    from app.target_heading import evaluate as eval_target
except Exception as e:
    try:
        from app.hub import Hub
        eval_target = None
        results["hub_import_target"] = "no evaluate"
    except Exception as e2:
        Hub = None
        results["hub_import_error"] = repr(e2)

hub_rows = []
if Hub is not None:
    # Don't start a live source; inject samples
    hub = Hub("ingest", declination_deg=PUNE_DECLINATION_DEG, stale_after_s=60.0)
    for i, s in enumerate(stream(43.451, n=8, dt=0.1)):
        # source_emit or ingest
        hub.emit(s)
    snap = hub.status()
    # snapshot may be large; extract heading/quality/target
    if isinstance(snap, dict):
        def pick(d, keys):
            out = {}
            for k in keys:
                if k in d:
                    out[k] = d[k]
            # nested
            for nest in ("heading", "estimate", "target", "target_heading", "quality"):
                if nest in d and isinstance(d[nest], dict):
                    out[nest] = {k: d[nest][k] for k in list(d[nest])[:20]}
            return out
        hub_rows.append(pick(snap, [
            "heading_deg", "quality", "warnings", "calibrated", "field_uT",
            "source", "badge", "provenance", "heading_mode", "target_instruction",
            "target", "stale",
        ]))
        # full keys for debugging
        results["hub_snapshot_keys"] = list(snap.keys())
        # try a deeper dump of relevant bits
        for k, v in snap.items():
            if k in ("heading", "estimate", "latest", "current", "ui", "target_heading", "target", "badge", "source_badge", "quality"):
                results[f"hub_snap_{k}"] = v if not isinstance(v, dict) else {kk: v[kk] for kk in list(v)[:30]}
    else:
        results["hub_snapshot_type"] = type(snap).__name__
results["hub_rows"] = hub_rows

# badges / D8 on build_sample
s = build_sample([Bh_s, 0.0, Bv_s], node_id=125, iface="can0")
results["build_sample_source"] = s.get("source")
results["build_sample_meta"] = s.get("meta")
results["build_sample_has_accel"] = "accel_g" in s

# write
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "independent_checks.json").write_text(json.dumps(results, indent=2, default=str) + "\n")
# also a short text summary
lines = ["independent_checks summary", ""]
lines.append(f"heading cases: " + ", ".join(f"{r['case']}={r['level_heading_deg']:.4f} err={r['err_vs_psi']:.3g}" for r in heading_rows))
lines.append(f"units gauss*1000=mG identity: {unit_ok}; window [{lo:.4f},{hi:.4f}] uT")
lines.append(f"cal level-yaw est={est_level.tolist()} err={ (est_level-true_off).tolist() } (Z bias ~ {Bv:.3f})")
lines.append(f"cal tumble est={est_tumble.tolist()} err={(est_tumble-true_off).tolist()}")
lines.append(f"stale: no_msg={stale_before} fresh={stale_fresh} old={stale_old}")
lines.append("quality:")
for c in quality_cases:
    if "error" in c:
        lines.append(f"  {c['label']}: ERROR {c['error']}")
    else:
        lines.append(f"  {c['label']}: q={c['quality']:.4f} >{QUALITY_MIN}? {c['above_quality_min']}  cal={c['calibrated_flag']}  B={c['field_uT']:.3f} ref={c.get('field_ref_uT')}  warns={c['warnings']}")
lines.append(f"theory A q={q_theory:.4f}")
lines.append(f"build_sample source={s.get('source')} meta={s.get('meta')}")
(OUT / "independent_checks_summary.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
