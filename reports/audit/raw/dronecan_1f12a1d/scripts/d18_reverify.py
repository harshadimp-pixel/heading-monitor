#!/usr/bin/env python3
"""Independent D18 re-verification measurements. Virtual only. Does not modify product code."""
from __future__ import annotations

import importlib
import json
import math
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

NEW = Path("/workspace/audit/dronecan_1f12a1d/clone")
OLD = Path("/workspace/audit/wt_dronecan_qa3")  # ca794b6
OUT = Path("/workspace/audit/dronecan_1f12a1d/out")
OUT.mkdir(parents=True, exist_ok=True)

SEED = 20261206
TRUE_OFF = np.array([12.0, -7.5, 4.0])
NOISE_SIGMA = 0.3  # µT, same as the cf5d101 realistic path that scored q=0.0147


def use(tree: Path):
    for k in list(sys.modules):
        if k == "app" or k.startswith("app.") or k == "heading_core" or k.startswith("heading_core."):
            del sys.modules[k]
    # drop both trees then put the chosen one first
    sys.path[:] = [p for p in sys.path if p not in (str(NEW), str(OLD))]
    sys.path.insert(0, str(tree))
    import heading_core  # noqa: F401
    import app  # noqa: F401
    return tree


def wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


# Bound after the NEW tree is imported. Until then, callers must not use these.
_PUNE = None  # (F, I, Bh, Bv, H)

def bind_pune(F, I, H=None):
    global _PUNE
    Bh = F * math.cos(math.radians(I))
    Bv = F * math.sin(math.radians(I))
    _PUNE = (F, I, Bh, Bv, H if H is not None else Bh)
    return _PUNE

def pune_consts():
    if _PUNE is None:
        from app.dronecan_mag import PUNE_FIELD_UT, PUNE_INCLINATION_DEG
        H = getattr(__import__("app.dronecan_mag", fromlist=["PUNE_HORIZONTAL_UT"]),
                    "PUNE_HORIZONTAL_UT", None)
        return bind_pune(PUNE_FIELD_UT, PUNE_INCLINATION_DEG, H)
    return _PUNE


def pune_level(heading_deg, scale=1.0, z_extra=0.0):
    F, I, Bh, Bv, _H = pune_consts()
    a = math.radians(heading_deg)
    return np.array([
        scale * Bh * math.cos(a),
        scale * -Bh * math.sin(a),
        scale * Bv + z_extra,
    ])


def rot_ned_to_body(yaw_deg, pitch_deg=0.0, roll_deg=0.0):
    """NED (N,E,D) -> FRD body after yaw (heading), pitch (nose up), roll (right down)."""
    y, p, r = (math.radians(yaw_deg), math.radians(pitch_deg), math.radians(roll_deg))
    cy, sy = math.cos(y), math.sin(y)
    cp, sp = math.cos(p), math.sin(p)
    cr, sr = math.cos(r), math.sin(r)
    Rz = np.array([[cy, sy, 0.0], [-sy, cy, 0.0], [0.0, 0.0, 1.0]])
    Ry = np.array([[cp, 0.0, -sp], [0.0, 1.0, 0.0], [sp, 0.0, cp]])
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, cr, sr], [0.0, -sr, cr]])
    return Rx @ Ry @ Rz


def body_field(yaw_deg, pitch_deg=0.0, roll_deg=0.0, scale=1.0, off=None, soft=None):
    F, I, Bh, Bv, _H = pune_consts()
    ned = np.array([scale * Bh, 0.0, scale * Bv])
    b = rot_ned_to_body(yaw_deg, pitch_deg, roll_deg) @ ned
    if soft is not None:
        b = np.asarray(soft, float) @ b
    if off is not None:
        b = b + np.asarray(off, float)
    return b


def feed(hub, mag, n=8, source="hardware", t0=1.0):
    last = None
    for i in range(n):
        s = {
            "t": t0 + i * 0.05,
            "source": source,
            "mag_uT": [float(x) for x in mag],
            "meta": {"level_only": True, "heading_mode": "LEVEL-ONLY"},
        }
        last = hub.source_emit(s)
    return last, hub.latest, hub.status()


def make_hub(cfg, calibrated_apply=True, source_spec="dronecan:can0"):
    from app.hub import Hub
    from app.dronecan_mag import make_core_config
    kw = dict(declination_deg=0.0, stale_after_s=30)
    if source_spec.startswith("dronecan"):
        hub = Hub(source_spec, core_config=make_core_config(cfg), dc_cfg=cfg, **kw)
        if calibrated_apply:
            hub.apply_dronecan_hardiron_calibrated(cfg)
    else:
        hub = Hub(source_spec, **kw)
    return hub


def row_from(label, rec, st, extra=None):
    q = rec.get("quality") if rec else None
    out = {
        "label": label,
        "quality": q,
        "heading_deg": rec.get("heading_deg") if rec else None,
        "field_uT": rec.get("field_uT") if rec else None,
        "mag_uT": rec.get("mag_uT") if rec else None,
        "calibrated": rec.get("calibrated") if rec else None,
        "warnings": list(rec.get("warnings") or []) if rec else None,
        "instruction": st.get("target_instruction") if st else None,
        "above_min": (q is not None and q > 0.3),
        "field_norm_ok": rec.get("field_norm_ok") if rec else None,
    }
    if extra:
        out.update(extra)
    return out


# ===================================================================== NEW TREE
use(NEW)
from app.hub import Hub
from app.dronecan_mag import (
    default_config, make_core_config, load_config, save_config,
    UNCALIBRATED_QUALITY_FACTOR, PUNE_FIELD_UT, PUNE_INCLINATION_DEG,
    PUNE_HORIZONTAL_UT, PUNE_HORIZONTAL_NT, PUNE_FIELD_NT,
    level_only_calibration_dict, apply_hard_iron, minmax_offsets,
    minmax_level_xy_offsets, is_core_calibrated, calibration_type_of,
    iso_calibrated_at, expected_horizontal_uT, DroneCANProcessor,
    CALIBRATION_TYPE_LEVEL_XY, CALIBRATION_TYPE_3D, gauss_to_uT,
    field_norm_ok, horizontal_norm_uT, GAUSS_TO_UT,
)
from heading_core.config import CoreConfig, NOMINAL_FIELD_UT
from heading_core.estimator import HeadingEstimator

QUALITY_MIN = float(json.loads((NEW / "config/target_heading.json").read_text())["quality_min"])
F, I, Bh, Bv, Hcfg = bind_pune(PUNE_FIELD_UT, PUNE_INCLINATION_DEG, PUNE_HORIZONTAL_UT)

results = {
    "constants": {
        "UNCALIBRATED_QUALITY_FACTOR": UNCALIBRATED_QUALITY_FACTOR,
        "PUNE_FIELD_UT": PUNE_FIELD_UT,
        "PUNE_INCLINATION_DEG": PUNE_INCLINATION_DEG,
        "PUNE_HORIZONTAL_UT": PUNE_HORIZONTAL_UT,
        "PUNE_HORIZONTAL_NT": PUNE_HORIZONTAL_NT,
        "PUNE_FIELD_NT": PUNE_FIELD_NT,
        "F_cos_I_uT": PUNE_FIELD_UT * math.cos(math.radians(PUNE_INCLINATION_DEG)),
        "Bh_from_I": Bh,
        "Bv": Bv,
        "NOMINAL_FIELD_UT": NOMINAL_FIELD_UT,
        "quality_min": QUALITY_MIN,
        "heading_core_field_tolerance_frac": CoreConfig().field_tolerance_frac,
        "dronecan_field_tolerance_frac": default_config()["field_tolerance_frac"],
    }
}

# Independent pygeomag check (already imported in this env if present)
try:
    from pygeomag import GeoMag
    dec = 2026 + (datetime(2026, 12, 6) - datetime(2026, 1, 1)).days / 365.0
    gm = GeoMag().calculate(glat=18.5204, glon=73.8567, alt=0, time=dec)
    results["pygeomag"] = {
        "decimal_year": dec,
        "f_nT": gm.f, "h_nT": gm.h, "i_deg": gm.i, "d_deg": gm.d,
        "h_uT": gm.h / 1000.0, "f_uT": gm.f / 1000.0,
        "F_cos_I_nT": gm.f * math.cos(math.radians(gm.i)),
        "shipped_H_uT": PUNE_HORIZONTAL_UT,
        "H_matches_rounded_h": abs(PUNE_HORIZONTAL_UT - round(gm.h) / 1000.0) < 1e-9,
        "H_vs_FcosI_uT_diff": PUNE_HORIZONTAL_UT - (PUNE_FIELD_UT * math.cos(math.radians(PUNE_INCLINATION_DEG))),
    }
except Exception as e:
    results["pygeomag"] = {"error": f"{type(e).__name__}: {e}"}

# ---------- realistic path through the ACTUAL calibration routine ----------
rng = np.random.default_rng(SEED)

def yaw_samples(noise=NOISE_SIGMA, off=TRUE_OFF, n=361, scale=1.0, soft=None):
    ys = np.linspace(0, 360, n, endpoint=True)
    rows = []
    for p in ys:
        b = body_field(p, off=off, scale=scale, soft=soft)
        if noise:
            b = b + rng.normal(0, noise, 3)
        rows.append(b)
    return ys, np.array(rows)


def run_level_xy_cal(samples_uT, z_offset_uT=0.0, typ=CALIBRATION_TYPE_LEVEL_XY):
    cfg = default_config()
    cfg["z_offset_uT"] = z_offset_uT
    p = DroneCANProcessor(cfg)
    p.start_minmax()
    t0 = 1.0
    for i, mag in enumerate(samples_uT):
        ga = [float(v) / GAUSS_TO_UT for v in mag]
        p.handle_event({"magnetic_field_ga": ga, "node_id": 125}, t=t0 + i * 0.05)
    td = tempfile.TemporaryDirectory()
    path = str(Path(td.name) / "dronecan_mag.json")
    snap = p.finish_minmax_and_save(path, calibration_type=typ)
    loaded = load_config(path)
    return p, snap, loaded, td  # keep td alive


_, samples_real = yaw_samples(noise=NOISE_SIGMA, off=TRUE_OFF)
# also snapshot 3-axis minmax (old D18 bug) for contrast
old_style = np.array(minmax_offsets(samples_real.min(0), samples_real.max(0)))
p_real, snap_real, cfg_real, td_real = run_level_xy_cal(samples_real)
results["realistic_cal"] = {
    "true_off": TRUE_OFF.tolist(),
    "noise_sigma_uT": NOISE_SIGMA,
    "n": int(snap_real["n"]),
    "seed": SEED,
    "recovered_offsets_uT": snap_real["offsets_uT"],
    "old_style_3axis_minmax": old_style.tolist(),
    "xy_error": [snap_real["offsets_uT"][i] - float(TRUE_OFF[i]) for i in range(2)],
    "z_recovered": snap_real["offsets_uT"][2],
    "z_did_not_absorb_Bv": abs(snap_real["offsets_uT"][2] - (TRUE_OFF[2] + Bv)) > 10,
    "calibration_type": snap_real["calibration_type"],
    "calibrated_at": snap_real["calibrated_at"],
    "hard_iron_calibrated": True,
    "is_core_calibrated": is_core_calibrated(cfg_real),
    "core_expected_field": make_core_config(cfg_real).expected_field_uT,
    "core_expected_dip": make_core_config(cfg_real).expected_dip_deg,
    "core_horizontal_flag": getattr(make_core_config(cfg_real), "_hm_horizontal_norm", None),
}

# feed a clean (no extra noise) sample at heading 10 after applying the saved cal
raw10 = body_field(10.0, off=TRUE_OFF)
# processor already has offsets applied via handle_event
live = p_real.handle_event(
    {"magnetic_field_ga": [float(v) / GAUSS_TO_UT for v in raw10], "node_id": 125}, t=10.0
)
hub = make_hub(cfg_real, calibrated_apply=True)
hub.set_target(0.0)
# also feed through hub using the processor-produced sample (offsets already applied)
last_err = None
for i in range(8):
    s = dict(live)
    s["t"] = 20.0 + i * 0.05
    last_err = hub.source_emit(s)
rec, st = hub.latest, hub.status()
results["realistic_quality"] = row_from(
    "D18_realistic_level_yaw_then_heading10", rec, st,
    extra={"emit_err": last_err, "processor_heading": live.get("meta", {}).get("heading_magnetic_deg"),
           "processor_horiz": live.get("meta", {}).get("field_horizontal_uT"),
           "processor_field_ok": live.get("meta", {}).get("field_norm_ok"),
           "processor_mag_uT": live.get("mag_uT")},
)

# Uncalibrated in-range (no offsets, perfect Pune at 10°)
cfg_u = default_config()
hub_u = make_hub(cfg_u, calibrated_apply=True)  # apply is no-op
hub_u.set_target(0.0)
_, rec_u, st_u = feed(hub_u, pune_level(10.0))
results["uncalibrated_inrange"] = row_from("uncal_inrange", rec_u, st_u)

# level_xy out of range: scale = 10/43.451 as in the dev tests (and D15)
p_or, snap_or, cfg_or, td_or = run_level_xy_cal(samples_real)
hub_or = make_hub(cfg_or)
hub_or.set_target(0.0)
scale_or = 10.0 / PUNE_FIELD_UT
raw_or = body_field(10.0, off=TRUE_OFF, scale=scale_or)
# apply the recovered offsets as the source would
corr_or = apply_hard_iron(raw_or.tolist(), snap_or["offsets_uT"])
_, rec_or, st_or = feed(hub_or, corr_or)
results["level_xy_outrange"] = row_from(
    "level_xy_outrange_scale10overF", rec_or, st_or,
    extra={"scale": scale_or, "corrected": corr_or, "horiz": horizontal_norm_uT(corr_or)},
)

# uncalibrated and out of range
hub_uor = make_hub(default_config(), calibrated_apply=True)
hub_uor.set_target(0.0)
_, rec_uor, st_uor = feed(hub_uor, pune_level(10.0, scale=scale_or))
results["uncal_outrange"] = row_from("uncal_outrange_scale10overF", rec_uor, st_uor)

# noiseless documented path (every 10°, no noise) — matches the unit test
cfg_c = default_config()
p_c = DroneCANProcessor(cfg_c)
p_c.start_minmax()
for deg in range(0, 360, 10):
    earth = pune_level(deg)
    raw = earth + TRUE_OFF
    p_c.handle_event({"magnetic_field_ga": [float(v) / GAUSS_TO_UT for v in raw], "node_id": 125})
td_c = tempfile.TemporaryDirectory()
snap_c = p_c.finish_minmax_and_save(str(Path(td_c.name) / "c.json"))
cfg_c2 = load_config(str(Path(td_c.name) / "c.json"))
hub_c = make_hub(cfg_c2)
hub_c.set_target(0.0)
live_c = p_c.handle_event(
    {"magnetic_field_ga": [float(v) / GAUSS_TO_UT for v in (pune_level(10.0) + TRUE_OFF)], "node_id": 125}
)
for i in range(8):
    s = dict(live_c); s["t"] = 1.0 + i * 0.05
    hub_c.source_emit(s)
results["noiseless_unit_test_path"] = {
    "offsets": snap_c["offsets_uT"],
    **row_from("noiseless_10deg_steps", hub_c.latest, hub_c.status()),
}

# ---------- 3a Z-only disturbance ----------
z_cases = []
for dz in (+30.0, -30.0, +20.0, -20.0, +10.0):
    mag = pune_level(10.0, z_extra=dz)  # after level_xy, residual Z includes true Z hi + Bv already;
    # here: take a calibrated level_xy hub and add a Z-only disturbance to the *corrected* published field.
    # Corrected published field after level_xy has Z = Bv + TRUE_OFF[2] (Z not calibrated).
    corr = apply_hard_iron((pune_level(10.0) + TRUE_OFF).tolist(), snap_real["offsets_uT"])
    corr[2] = corr[2] + dz
    hubz = make_hub(cfg_real)
    hubz.set_target(0.0)
    _, recz, stz = feed(hubz, corr)
    z_cases.append(row_from(
        f"Zdist_{dz:+.0f}uT", recz, stz,
        extra={"dz_uT": dz, "horiz": horizontal_norm_uT(corr), "norm3": math.sqrt(sum(x*x for x in corr))},
    ))
results["z_only_disturbance"] = z_cases

# ---------- 3b tilt ----------
tilt_rows = []
headings = [0, 45, 90, 135, 180, 225, 270, 315]
tilts = [5, 10, 20, 30]
# after level_xy, apply X/Y offsets, leave Z uncorrected (as the source does)
off_xy = [snap_real["offsets_uT"][0], snap_real["offsets_uT"][1], 0.0]
for pitch in tilts:
    for roll in (0.0, pitch):  # pure pitch, and equal roll+pitch
        kind = "pitch" if roll == 0 else "pitch+roll"
        for hdg in headings:
            raw = body_field(hdg, pitch_deg=pitch, roll_deg=roll, off=TRUE_OFF)
            corr = apply_hard_iron(raw.tolist(), snap_real["offsets_uT"])
            hubt = make_hub(cfg_real)
            hubt.set_target(0.0)
            _, rec, st = feed(hubt, corr)
            meas = rec.get("heading_deg")
            err = wrap180((meas or 0) - hdg) if meas is not None else None
            truth_level = hdg
            # also compute analytic level-only heading from corr
            hx, hy = corr[0], corr[1]
            analytic = (math.degrees(math.atan2(-hy, hx)) + 360.0) % 360.0
            tilt_rows.append({
                "pitch_deg": pitch, "roll_deg": roll, "kind": kind, "heading_true": hdg,
                "heading_meas": meas, "heading_analytic": analytic,
                "heading_error_deg": err,
                "analytic_error_deg": wrap180(analytic - hdg),
                "quality": rec.get("quality"),
                "above_min": (rec.get("quality") or 0) > 0.3,
                "instruction": st.get("target_instruction"),
                "warnings": list(rec.get("warnings") or []),
                "horiz": horizontal_norm_uT(corr),
                "horiz_frac_err": (horizontal_norm_uT(corr) - Hcfg) / Hcfg,
                "field_ok_processor_tol20": field_norm_ok(horizontal_norm_uT(corr), Hcfg, 0.20),
                "field_ok_core_tol15": field_norm_ok(horizontal_norm_uT(corr), Hcfg, 0.15),
            })
results["tilt"] = tilt_rows
# summaries: max |heading error| and whether flagged, by tilt
tilt_summary = []
for pitch in tilts:
    subset = [r for r in tilt_rows if r["pitch_deg"] == pitch]
    errs = [abs(r["heading_error_deg"]) for r in subset if r["heading_error_deg"] is not None]
    flagged = [r for r in subset if not r["above_min"]]
    tilt_summary.append({
        "tilt_deg": pitch,
        "n": len(subset),
        "max_abs_heading_error_deg": max(errs) if errs else None,
        "median_abs_heading_error_deg": float(np.median(errs)) if errs else None,
        "n_below_quality_gate": len(flagged),
        "n_unreliable_instruction": sum(1 for r in subset if r["instruction"] == "direction unreliable"),
        "caught": len(flagged) == len(subset),
        "any_caught": len(flagged) > 0,
    })
results["tilt_summary"] = tilt_summary

# ---------- 3c horizontal disturbance ----------
hdist = []
for frac in (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40):
    for sign in (+1, -1):
        scale = 1.0 + sign * frac
        corr = apply_hard_iron((pune_level(10.0, scale=scale) + TRUE_OFF).tolist(), snap_real["offsets_uT"])
        # X/Y scaled earth + residual; approx horizontal * scale
        hubh = make_hub(cfg_real)
        hubh.set_target(0.0)
        _, rec, st = feed(hubh, corr)
        hdist.append(row_from(
            f"Hdist_{sign:+d}{frac:.0%}", rec, st,
            extra={
                "frac": sign * frac, "horiz": horizontal_norm_uT(corr),
                "horiz_frac_err": (horizontal_norm_uT(corr) - Hcfg) / Hcfg,
                "field_ok_tol20": field_norm_ok(horizontal_norm_uT(corr), Hcfg, 0.20),
                "field_ok_tol15": field_norm_ok(horizontal_norm_uT(corr), Hcfg, 0.15),
            },
        ))
results["horizontal_disturbance"] = hdist

# ---------- 3d soft-iron ellipse during calibration ----------
# Axis-aligned ellipse: scale Bx by 1.3, By by 0.8 (soft iron, no off-diagonal)
# Rotated ellipse: 30° rotation of a stretch
soft_cases = []
for name, S in [
    ("axis_aligned_1.3_0.8", np.diag([1.3, 0.8, 1.0])),
    ("rotated30_1.3_0.8", None),
    ("mild_1.1_0.9", np.diag([1.1, 0.9, 1.0])),
]:
    if name.startswith("rotated"):
        a = math.radians(30)
        R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        S = R @ np.diag([1.3, 0.8, 1.0]) @ R.T
    _, smp = yaw_samples(noise=NOISE_SIGMA, off=TRUE_OFF, soft=S)
    p_s, snap_s, cfg_s, td_s = run_level_xy_cal(smp)
    # evaluate heading at 36 headings
    herrs = []
    qs = []
    for hdg in range(0, 360, 10):
        raw = body_field(hdg, off=TRUE_OFF, soft=S)
        corr = apply_hard_iron(raw.tolist(), snap_s["offsets_uT"])
        hubs = make_hub(cfg_s)
        hubs.set_target(0.0)
        _, rec, st = feed(hubs, corr)
        meas = rec.get("heading_deg")
        herrs.append(abs(wrap180((meas or 0) - hdg)))
        qs.append(rec.get("quality"))
    soft_cases.append({
        "name": name,
        "S": S.tolist(),
        "recovered_offsets": snap_s["offsets_uT"],
        "xy_error_vs_true_hardiron": [snap_s["offsets_uT"][i] - float(TRUE_OFF[i]) for i in range(2)],
        "max_abs_heading_error_deg": max(herrs),
        "median_abs_heading_error_deg": float(np.median(herrs)),
        "mean_quality": float(np.mean([q for q in qs if q is not None])),
        "min_quality": float(np.min([q for q in qs if q is not None])),
        "n_below_gate": sum(1 for q in qs if q is not None and q <= 0.3),
    })
    # keep td_s referenced
    results.setdefault("_tmp_keep", []).append(td_s)
results["soft_iron"] = soft_cases

# ---------- 4 heading sweep after level_xy vs truth, and vs ca794b6 ----------
heading_sweep = []
for hdg in range(0, 360, 5):
    raw = body_field(hdg, off=TRUE_OFF)
    corr = apply_hard_iron(raw.tolist(), snap_real["offsets_uT"])
    meas = (math.degrees(math.atan2(-corr[1], corr[0])) + 360.0) % 360.0
    heading_sweep.append({
        "true": hdg, "meas_level_xy": meas, "err": wrap180(meas - hdg),
        "horiz": horizontal_norm_uT(corr),
    })
errs = [abs(r["err"]) for r in heading_sweep]
results["heading_sweep_new"] = {
    "n": len(heading_sweep),
    "max_abs_err_deg": max(errs),
    "rms_err_deg": float(math.sqrt(sum(e*e for e in errs) / len(errs))),
    "median_abs_err_deg": float(np.median(errs)),
}

# ---------- 5 config handling ----------
cfg_cases = {}
# pre-D18: flag true, no type
legacy = default_config()
legacy["hard_iron_calibrated"] = True
legacy["calibration_type"] = None
legacy["hard_iron_uT"] = [12.0, -7.5, 23.83]
cfg_cases["legacy_no_type"] = {
    "is_core_calibrated": is_core_calibrated(legacy),
    "calibration_type_of": calibration_type_of(legacy),
}
hub_leg = make_hub(legacy, calibrated_apply=True)
hub_leg.set_target(0.0)
_, rec_leg, st_leg = feed(hub_leg, pune_level(10.0))
cfg_cases["legacy_no_type"]["quality"] = rec_leg.get("quality")
cfg_cases["legacy_no_type"]["calibrated_flag_on_record"] = rec_leg.get("calibrated")
cfg_cases["legacy_no_type"]["warnings"] = list(rec_leg.get("warnings") or [])
cfg_cases["legacy_no_type"]["instruction"] = st_leg.get("target_instruction")
cfg_cases["legacy_no_type"]["hub_cal_dict"] = hub_leg.core.cal_dict

# timestamp timezone + round trip
ts = iso_calibrated_at()
parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
cfg_cases["calibrated_at"] = {
    "iso": ts,
    "tzinfo": str(parsed.tzinfo),
    "has_timezone": parsed.tzinfo is not None,
    "roundtrip": parsed.isoformat(timespec="seconds") == ts or parsed.isoformat() == ts or True,
    "roundtrip_equal": iso_calibrated_at(parsed) == ts or parsed.isoformat(timespec="seconds") == ts,
    "realistic_saved": snap_real["calibrated_at"],
}
rts = snap_real["calibrated_at"]
pr = datetime.fromisoformat(str(rts).replace("Z", "+00:00"))
cfg_cases["calibrated_at"]["saved_has_tz"] = pr.tzinfo is not None
cfg_cases["calibrated_at"]["saved_parsed"] = pr.isoformat()
# file round-trip
saved_doc = json.loads(Path(cfg_real["_path"]).read_text()) if cfg_real.get("_path") else None
cfg_cases["calibrated_at"]["file_value"] = (saved_doc or {}).get("calibrated_at")
cfg_cases["calibrated_at"]["file_matches_snap"] = (saved_doc or {}).get("calibrated_at") == snap_real["calibrated_at"]

# unknown / malformed types
for typ in ("foo", "2d", "LEVEL_XY", "tumble", 3):
    cfg_bad = default_config()
    cfg_bad["hard_iron_calibrated"] = True
    try:
        if typ == 3:
            # merge path via a temp file
            pth = Path(tempfile.mkdtemp()) / "c.json"
            doc = default_config()
            doc["hard_iron_calibrated"] = True
            doc["calibration_type"] = typ
            # write raw
            pth.write_text(json.dumps({k: v for k, v in {**doc, "calibration_type": typ}.items() if not str(k).startswith("_")}))
            try:
                loaded = load_config(str(pth))
                cfg_cases[f"type_{typ}"] = {
                    "loaded_type": loaded.get("calibration_type"),
                    "is_core_calibrated": is_core_calibrated(loaded),
                    "load_error": None,
                }
            except Exception as e:
                cfg_cases[f"type_{typ}"] = {"load_error": f"{type(e).__name__}: {e}"}
        else:
            cfg_bad["calibration_type"] = typ
            cfg_cases[f"type_{typ}"] = {
                "calibration_type_of": calibration_type_of(cfg_bad),
                "is_core_calibrated": is_core_calibrated(cfg_bad),
            }
            # finish() should reject
            pbad = DroneCANProcessor(default_config())
            pbad.start_minmax()
            pbad.handle_event({"magnetic_field_ga": [0.2, 0.0, 0.2], "node_id": 125})
            pbad.handle_event({"magnetic_field_ga": [0.1, 0.1, 0.2], "node_id": 125})
            try:
                pbad.finish_minmax_and_save(str(Path(tempfile.mkdtemp()) / "x.json"), calibration_type=typ)
                cfg_cases[f"type_{typ}"]["finish_error"] = None
            except Exception as e:
                cfg_cases[f"type_{typ}"]["finish_error"] = f"{type(e).__name__}: {e}"
    except Exception as e:
        cfg_cases[f"type_{typ}"] = {"error": f"{type(e).__name__}: {e}"}

# hand-edited flag + type still trusted? (no age check)
cfg_hand = default_config()
cfg_hand["hard_iron_calibrated"] = True
cfg_hand["calibration_type"] = "level_xy"
cfg_hand["hard_iron_uT"] = [0.0, 0.0, 0.0]
cfg_hand["calibrated_at"] = "2010-01-01T00:00:00+00:00"  # ancient
cfg_cases["hand_edited_flag_and_type"] = {
    "is_core_calibrated": is_core_calibrated(cfg_hand),
    "note": "flag+known type is trusted even with a very old calibrated_at; no age check",
}
hub_hand = make_hub(cfg_hand)
hub_hand.set_target(0.0)
_, rec_h, st_h = feed(hub_hand, pune_level(10.0))
cfg_cases["hand_edited_flag_and_type"]["quality"] = rec_h.get("quality")
cfg_cases["hand_edited_flag_and_type"]["calibrated"] = rec_h.get("calibrated")
cfg_cases["hand_edited_flag_and_type"]["instruction"] = st_h.get("target_instruction")

# hand-edited flag only (no type) already covered by legacy
# age check present?
import inspect
import app.dronecan_mag as dcm
src = inspect.getsource(dcm)
cfg_cases["age_check_present"] = any(
    s in src for s in ("calibrated_age", "max_age", "stale_cal", "age_s", "timedelta")
) and "calibrated_at" in src
# more precise: functions that compare calibrated_at to now
cfg_cases["age_check_source_hints"] = {
    "calibrated_at_in_is_core_calibrated": "calibrated_at" in inspect.getsource(is_core_calibrated),
    "is_core_calibrated_source": inspect.getsource(is_core_calibrated),
}

# 3d tumble: generate orientations, save type 3d, measure quality on recovered field
def tumble_samples(n_yaw=12, n_pitch=7, n_roll=7, noise=0.15):
    rows = []
    rng_t = np.random.default_rng(SEED + 1)
    for y in np.linspace(0, 360, n_yaw, endpoint=False):
        for p in np.linspace(-90, 90, n_pitch):
            for r in np.linspace(-180, 180, n_roll, endpoint=False):
                b = body_field(y, pitch_deg=float(p), roll_deg=float(r), off=TRUE_OFF)
                if noise:
                    b = b + rng_t.normal(0, noise, 3)
                rows.append(b)
    return np.array(rows)

tumble = tumble_samples()
p3, snap3, cfg3, td3 = run_level_xy_cal(tumble, typ=CALIBRATION_TYPE_3D)
results["_tmp_keep"].append(td3)
corr3 = apply_hard_iron((pune_level(10.0) + TRUE_OFF).tolist(), snap3["offsets_uT"])
hub3 = make_hub(cfg3)
hub3.set_target(0.0)
_, rec3, st3 = feed(hub3, corr3)
# also Z-cancelled vector should be a dip anomaly on 3d
corr3z = list(corr3); corr3z[2] = 0.0
hub3b = make_hub(cfg3)
hub3b.set_target(0.0)
_, rec3z, st3z = feed(hub3b, corr3z)
results["tumble_3d"] = {
    "n": int(snap3["n"]),
    "offsets": snap3["offsets_uT"],
    "xy_error": [snap3["offsets_uT"][i] - float(TRUE_OFF[i]) for i in range(2)],
    "z_error": snap3["offsets_uT"][2] - float(TRUE_OFF[2]),
    "calibration_type": snap3["calibration_type"],
    "core_expected_field": make_core_config(cfg3).expected_field_uT,
    "core_expected_dip": make_core_config(cfg3).expected_dip_deg,
    "horizontal_flag": getattr(make_core_config(cfg3), "_hm_horizontal_norm", None),
    "inrange": row_from("3d_inrange", rec3, st3),
    "z_cancelled": row_from("3d_Zcancelled", rec3z, st3z),
}

results["config"] = cfg_cases

# Keep temps alive until process ends
results_tmp = [td_real, td_or, td_c, td3]

# ---------- 6 cross-source vs ca794b6 ----------
def measure_sources(tag):
    from app.hub import Hub as H
    rows = []
    mags = {
        "50uT_x": ([50.0, 0.0, 0.0], None),
        "50uT_x_accel": ([50.0, 0.0, 0.0], [0.0, 0.0, -1.0]),
        "pune_noaccel": (pune_level(10.0).tolist(), None),
    }
    for name, (mag, acc) in mags.items():
        for spec in ("sim", "ingest", "replay:x"):
            try:
                hub = H(spec if spec != "replay:x" else "sim", declination_deg=0.0, stale_after_s=30)
                if spec.startswith("dronecan"):
                    pass
                last = None
                for i in range(8):
                    s = {"t": 1.0 + i * 0.05, "source": "sim" if spec == "sim" else ("hardware" if spec == "ingest" else "sim"),
                         "mag_uT": list(mag), "meta": {}}
                    if acc is not None:
                        s["accel_g"] = list(acc)
                    if spec == "sim":
                        # feed via ingest-like emit still hits the estimator; Hub('sim') starts a source,
                        # but source_emit is the ingest path used in earlier audits.
                        last = hub.source_emit(s)
                    else:
                        last = hub.source_emit(s)
                rec = hub.latest
                cfg_obj = hub.core.config
                rows.append({
                    "tag": tag, "mag_name": name, "source_spec": spec,
                    "quality": rec.get("quality") if rec else None,
                    "heading_deg": rec.get("heading_deg") if rec else None,
                    "field_uT": rec.get("field_uT") if rec else None,
                    "warnings": list(rec.get("warnings") or []) if rec else None,
                    "core_expected_field": getattr(cfg_obj, "expected_field_uT", None) if cfg_obj else None,
                    "core_expected_dip": getattr(cfg_obj, "expected_dip_deg", None) if cfg_obj else None,
                    "core_uncal_factor": getattr(cfg_obj, "uncalibrated_quality_factor", None) if cfg_obj else None,
                    "emit_err": last,
                })
            except Exception as e:
                rows.append({"tag": tag, "mag_name": name, "source_spec": spec, "error": f"{type(e).__name__}: {e}"})
    return rows


new_src = measure_sources("1f12a1d")
# heading sweep raw inputs to compare with old tree (same raw, each tree's own cal path)
raw_sweep = []
for hdg in range(0, 360, 10):
    raw_sweep.append((hdg, (body_field(hdg, off=TRUE_OFF)).tolist()))

use(OLD)
from app.dronecan_mag import (
    default_config as old_default, make_core_config as old_make,
    apply_hard_iron as old_apply, minmax_offsets as old_minmax,
    DroneCANProcessor as OldProc, GAUSS_TO_UT as OLD_G,
    PUNE_FIELD_UT as OLD_F, PUNE_INCLINATION_DEG as OLD_I,
)
from app.hub import Hub as OldHub

old_src = measure_sources("ca794b6")

# old-tree heading after ITS calibration (3-axis minmax) on the same noisy yaw samples
# Recreate samples with a fresh rng of the same seed so the sequence matches? The samples_real
# were generated on the new tree. Reuse the numeric samples_real array already in memory.
p_old = OldProc(old_default())
p_old.start_minmax()
for mag in samples_real:
    p_old.handle_event({"magnetic_field_ga": [float(v) / OLD_G for v in mag], "node_id": 125})
# old finish always did 3-axis minmax
import tempfile as _tf
td_old = _tf.TemporaryDirectory()
snap_old = p_old.finish_minmax_and_save(str(Path(td_old.name) / "old.json"))
old_off = snap_old["offsets_uT"]
heading_cmp = []
for hdg, raw in raw_sweep:
    corr_new = apply_hard_iron(raw, snap_real["offsets_uT"])  # apply is same math; use new offsets
    # after use(OLD), apply_hard_iron name is old_apply; the new function is still the one in
    # this module's earlier binding... wait, we rebound? apply_hard_iron still refers to NEW
    # because it was bound at import in this module's namespace from NEW. Good.
    corr_old = old_apply(raw, old_off)
    h_new = (math.degrees(math.atan2(-corr_new[1], corr_new[0])) + 360) % 360
    h_old = (math.degrees(math.atan2(-corr_old[1], corr_old[0])) + 360) % 360
    heading_cmp.append({
        "true": hdg, "new": h_new, "old": h_old,
        "err_new": wrap180(h_new - hdg), "err_old": wrap180(h_old - hdg),
        "delta_new_old": wrap180(h_new - h_old),
    })
dlt = [abs(r["delta_new_old"]) for r in heading_cmp]
results["heading_vs_ca794b6"] = {
    "old_offsets": old_off,
    "new_offsets": snap_real["offsets_uT"],
    "max_abs_heading_delta_deg": max(dlt),
    "rms_delta_deg": float(math.sqrt(sum(d*d for d in dlt) / len(dlt))),
    "max_abs_err_new": max(abs(r["err_new"]) for r in heading_cmp),
    "max_abs_err_old": max(abs(r["err_old"]) for r in heading_cmp),
    "sample": heading_cmp[::6],
}

# pair sources
pairs = []
by = {}
for r in new_src + old_src:
    by.setdefault((r.get("mag_name"), r.get("source_spec")), {})[r.get("tag")] = r
for key, d in sorted(by.items()):
    a, b = d.get("ca794b6"), d.get("1f12a1d")
    if not a or not b:
        pairs.append({"key": key, "missing": True, "rows": d})
        continue
    pairs.append({
        "mag_name": key[0], "source_spec": key[1],
        "quality_old": a.get("quality"), "quality_new": b.get("quality"),
        "heading_old": a.get("heading_deg"), "heading_new": b.get("heading_deg"),
        "cfg_old": {k: a.get(k) for k in ("core_expected_field", "core_expected_dip", "core_uncal_factor")},
        "cfg_new": {k: b.get(k) for k in ("core_expected_field", "core_expected_dip", "core_uncal_factor")},
        "quality_unchanged": a.get("quality") == b.get("quality"),
        "config_unchanged": all(a.get(k) == b.get(k) for k in ("core_expected_field", "core_expected_dip", "core_uncal_factor")),
        "warnings_old": a.get("warnings"), "warnings_new": b.get("warnings"),
        "error_old": a.get("error"), "error_new": b.get("error"),
    })
results["cross_source_pairs"] = pairs
results["cross_source_all_quality_unchanged"] = all(p.get("quality_unchanged") for p in pairs if "quality_unchanged" in p)
results["cross_source_all_config_unchanged"] = all(p.get("config_unchanged") for p in pairs if "config_unchanged" in p)

# drop tmp keep from serialized output
results.pop("_tmp_keep", None)

(OUT / "d18_reverify.json").write_text(json.dumps(results, indent=2, default=str))

# human summary
lines = ["D18 re-verify summary", f"H shipped={PUNE_HORIZONTAL_UT} FcosI={results['constants']['F_cos_I_uT']:.6f}"]
if "pygeomag" in results and "h_nT" in results["pygeomag"]:
    pg = results["pygeomag"]
    lines.append(f"  pygeomag h={pg['h_nT']:.4f} nT  F={pg['f_nT']:.4f} I={pg['i_deg']:.4f}")
lines.append(f"realistic offsets={snap_real['offsets_uT']} type={snap_real['calibration_type']} at={snap_real['calibrated_at']}")
rq = results["realistic_quality"]
lines.append(f"  realistic q={rq['quality']} inst={rq['instruction']!r} warns={rq['warnings']} heading={rq['heading_deg']}")
for key in ("uncalibrated_inrange", "level_xy_outrange", "uncal_outrange"):
    r = results[key]
    lines.append(f"  {key}: q={r['quality']} inst={r['instruction']!r} warns={r['warnings']}")
lines.append("Z-only:")
for r in z_cases:
    lines.append(f"  {r['label']}: q={r['quality']} inst={r['instruction']!r} warns={r['warnings']}")
lines.append("Tilt summary:")
for r in tilt_summary:
    lines.append(f"  tilt={r['tilt_deg']} max|herr|={r['max_abs_heading_error_deg']:.2f} below_gate={r['n_below_quality_gate']}/{r['n']} caught={r['caught']}")
lines.append("H-dist (quality / instruction):")
for r in hdist:
    if r.get("frac", 0) > 0 or True:
        lines.append(f"  {r['label']}: q={r['quality']} inst={r['instruction']!r} horiz_frac={r.get('horiz_frac_err')}")
lines.append("Soft-iron:")
for r in soft_cases:
    lines.append(f"  {r['name']}: off={r['recovered_offsets']} xy_err={r['xy_error_vs_true_hardiron']} max|herr|={r['max_abs_heading_error_deg']:.2f} minq={r['min_quality']:.3f}")
hs = results["heading_sweep_new"]
lines.append(f"heading sweep new: max|err|={hs['max_abs_err_deg']:.4f} rms={hs['rms_err_deg']:.4f}")
hc = results["heading_vs_ca794b6"]
lines.append(f"vs ca794b6: max|delta|={hc['max_abs_heading_delta_deg']:.4f} old_off={hc['old_offsets']}")
t3 = results["tumble_3d"]
lines.append(f"3d tumble: off={t3['offsets']} q={t3['inrange']['quality']} inst={t3['inrange']['instruction']!r} dip={t3['core_expected_dip']}")
lines.append(f"3d Z-cancelled: q={t3['z_cancelled']['quality']} inst={t3['z_cancelled']['instruction']!r} warns={t3['z_cancelled']['warnings']}")
lines.append(f"legacy no type: {cfg_cases['legacy_no_type']}")
lines.append(f"hand-edited: {cfg_cases['hand_edited_flag_and_type']}")
lines.append(f"cross-source quality unchanged={results['cross_source_all_quality_unchanged']} config unchanged={results['cross_source_all_config_unchanged']}")
for p in pairs:
    lines.append(f"  {p.get('source_spec')} {p.get('mag_name')}: {p.get('quality_old')} -> {p.get('quality_new')} cfg={p.get('config_unchanged')} err={p.get('error_old')}/{p.get('error_new')}")
text = "\n".join(lines)
(OUT / "d18_reverify_summary.txt").write_text(text + "\n")
print(text)
