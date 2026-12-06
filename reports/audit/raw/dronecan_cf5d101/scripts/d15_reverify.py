#!/usr/bin/env python3
"""Independent D15/D16 re-verification measurements. Virtual only. Does not modify product code."""
from __future__ import annotations
import json, math, os, sys, tempfile, traceback
from pathlib import Path

NEW = Path("/workspace/audit/dronecan_cf5d101/clone")
OLD = Path("/workspace/audit/wt_dronecan_qa")  # 39a9e47
OUT = Path("/workspace/audit/dronecan_cf5d101/out")
OUT.mkdir(parents=True, exist_ok=True)

# ---------- helpers used against a chosen tree ----------

def use(tree: Path):
    # isolate imports
    for k in list(sys.modules):
        if k == "app" or k.startswith("app.") or k == "heading_core" or k.startswith("heading_core."):
            del sys.modules[k]
    sys.path.insert(0, str(tree))
    # drop other tree if present
    while str(OLD) in sys.path:
        sys.path.remove(str(OLD))
    while str(NEW) in sys.path:
        sys.path.remove(str(NEW))
    sys.path.insert(0, str(tree))
    import heading_core, app  # noqa
    return tree

def pune_vector(heading_deg=10.0, scale=1.0, z=None):
    from app.dronecan_mag import PUNE_FIELD_UT, PUNE_INCLINATION_DEG
    inc = math.radians(PUNE_INCLINATION_DEG)
    field = PUNE_FIELD_UT * scale
    horiz = field * math.cos(inc)
    zz = field * math.sin(inc) if z is None else z
    a = math.radians(heading_deg)
    return [horiz * math.cos(a), -horiz * math.sin(a), zz]

def feed(hub, mag, n=8, source="hardware"):
    last = None
    for i in range(n):
        s = {"t": 1.0 + i * 0.05, "source": source, "mag_uT": list(mag),
             "meta": {"level_only": True, "heading_mode": "LEVEL-ONLY"}}
        last = hub.emit(s)
    return last, hub.latest, hub.status()

results = {}

# ======================== NEW TREE (cf5d101) ========================
use(NEW)
from app.hub import Hub
from app.dronecan_mag import (
    default_config, make_core_config, load_config, save_config,
    UNCALIBRATED_QUALITY_FACTOR, PUNE_FIELD_UT, PUNE_INCLINATION_DEG,
    level_only_calibration_dict, apply_hard_iron, minmax_offsets,
)
from heading_core.config import CoreConfig, NOMINAL_FIELD_UT
from heading_core.estimator import HeadingEstimator
from heading_core.calibration import Calibration
import json as _json
QUALITY_MIN = float(_json.loads((NEW / "config/target_heading.json").read_text())["quality_min"])

results["constants"] = {
    "UNCALIBRATED_QUALITY_FACTOR": UNCALIBRATED_QUALITY_FACTOR,
    "PUNE_FIELD_UT": PUNE_FIELD_UT,
    "PUNE_INCLINATION_DEG": PUNE_INCLINATION_DEG,
    "NOMINAL_FIELD_UT": NOMINAL_FIELD_UT,
    "quality_min": QUALITY_MIN,
}

cfg = default_config()
cc = make_core_config(cfg)
results["make_core_config"] = {
    "expected_field_uT": cc.expected_field_uT,
    "expected_dip_deg": cc.expected_dip_deg,
    "uncalibrated_quality_factor": cc.uncalibrated_quality_factor,
    "no_accel_quality_factor": cc.no_accel_quality_factor,
    "field_tolerance_frac": cc.field_tolerance_frac,
    "dip_tolerance_deg": cc.dip_tolerance_deg,
}

def run_case(label, calibrated, mag, decl=0.0, source_spec="dronecan:can0"):
    hub = Hub(source_spec, declination_deg=decl, stale_after_s=30,
              core_config=make_core_config(cfg) if source_spec.startswith("dronecan") else None)
    if calibrated:
        hub.apply_dronecan_hardiron_calibrated(cfg)
    hub.set_target(0.0)
    _, rec, st = feed(hub, mag)
    row = {
        "label": label,
        "quality": rec.get("quality") if rec else None,
        "heading_deg": rec.get("heading_deg") if rec else None,
        "field_uT": rec.get("field_uT") if rec else None,
        "calibrated": rec.get("calibrated") if rec else None,
        "warnings": list(rec.get("warnings") or []) if rec else None,
        "instruction": st.get("target_instruction"),
        "above_min": (rec.get("quality") or 0) > QUALITY_MIN if rec else False,
    }
    dbg = getattr(hub.core, "_real_est", None)
    if dbg and getattr(dbg, "last_debug", None):
        row["debug"] = {k: dbg.last_debug.get(k) for k in ("field_ref_uT", "dip_deg", "tilt_deg", "noise_deg")}
    return row

cases = []
# A: calibrated, perfect Pune field (dev 0.70)
cases.append(run_case("A_cal_inrange_perfectZ", True, pune_vector(10)))
# B: uncalibrated perfect (dev 0.28)
cases.append(run_case("B_uncal_inrange_perfectZ", False, pune_vector(10)))
# C: calibrated out of range ~10 uT (dev 0.026)
cases.append(run_case("C_cal_outrange_10uT", True, pune_vector(10, scale=10.0/43.451)))

# D: REALISTIC level yaw-360: apply biased Z offset, then identity cal, feed corrected-but-Z-stripped field
# Simulate: true field + true_off, collect level yaw, minmax, apply offsets, measure quality
import numpy as np
rng = np.random.default_rng(20261206)
true_off = np.array([12.0, -7.5, 4.0])
F, I = PUNE_FIELD_UT, PUNE_INCLINATION_DEG
Bh = F * math.cos(math.radians(I))
Bv = F * math.sin(math.radians(I))

def body_level(psi, off=true_off, noise=0.0):
    p = math.radians(psi)
    b = np.array([Bh * math.cos(p), -Bh * math.sin(p), Bv]) + off
    if noise:
        b = b + rng.normal(0, noise, 3)
    return b

ys = np.linspace(0, 360, 361)
level = np.array([body_level(p, noise=0.3) for p in ys])
est_off = np.array(minmax_offsets(level.min(0), level.max(0)))
# a live level sample at psi=10 after applying those offsets
raw = body_level(10.0, off=true_off, noise=0.0)
corrected = apply_hard_iron(raw.tolist(), est_off.tolist())
cases.append(run_case("D_cal_after_level_yaw360_Zbias", True, corrected))
# same stream uncalibrated? (if user applied offsets in source but forgot identity - actually offsets are applied in source always once saved)
# E: level-yaw corrected field but NOT marked heading_core calibrated
cases.append(run_case("E_uncal_after_level_yaw360_Zbias", False, corrected))
# F: perfect offsets recovered (tumble-like): apply true_off
perfect_corr = apply_hard_iron(body_level(10.0, off=true_off, noise=0.0).tolist(), true_off.tolist())
cases.append(run_case("F_cal_after_true_offsets", True, perfect_corr))

# G: identity cal + Z forced to 0 (pure illustration of dip hit)
v = pune_vector(10)
v_z0 = [v[0], v[1], 0.0]
cases.append(run_case("G_cal_perfectXY_Zzero", True, v_z0))

results["dronecan_cases"] = cases
results["level_yaw_offsets"] = {
    "true_off": true_off.tolist(),
    "recovered": est_off.tolist(),
    "error": (est_off - true_off).tolist(),
    "Bv": Bv,
    "corrected_sample": corrected,
    "corrected_norm": float(math.sqrt(sum(x*x for x in corrected))),
    "perfect_corr": perfect_corr,
}

# dip sign: level north, Bz should be +F sin I (down, FRD), heading_core dip = atan2(zv, horiz)
from heading_core.estimator import HeadingEstimator
est = HeadingEstimator(config=cc, declination_deg=0.0)
# one sample no cal
s = {"t": 1.0, "source": "hardware", "mag_uT": pune_vector(0.0)}
out = est.update(s)
results["dip_uncal_north"] = {
    "quality": out.get("quality"),
    "warnings": out.get("warnings"),
    "debug": {k: est.last_debug.get(k) for k in ("dip_deg", "field_ref_uT", "horizontal_uT")},
    "expected_I": PUNE_INCLINATION_DEG,
    "Bz": pune_vector(0.0)[2],
}

# Overclaim (a): when is identity cal applied?
over_a = {}
# shipped config
shipped = load_config(str(NEW / "config/dronecan_mag.json"))
over_a["shipped_hard_iron_calibrated"] = shipped.get("hard_iron_calibrated")
over_a["shipped_offsets"] = shipped.get("hard_iron_uT")

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    # missing file
    missing = load_config(str(td / "nope.json"))
    over_a["missing_file_flag"] = missing.get("hard_iron_calibrated")
    # empty object
    empty = td / "empty.json"
    empty.write_text("{}\n")
    emp = load_config(str(empty))
    over_a["empty_object_flag"] = emp.get("hard_iron_calibrated")
    over_a["empty_object_offsets"] = emp.get("hard_iron_uT")
    # malformed
    bad = td / "bad.json"
    bad.write_text("{not json")
    try:
        load_config(str(bad))
        over_a["malformed"] = "NO_RAISE"
    except Exception as e:
        over_a["malformed"] = f"{type(e).__name__}: {e}"
    # zeros, flag absent
    zf = td / "zeros.json"
    zf.write_text('{"hard_iron_uT": [0,0,0]}\n')
    z = load_config(str(zf))
    over_a["zeros_no_flag"] = {"flag": z.get("hard_iron_calibrated"), "offsets": z.get("hard_iron_uT")}
    # zeros, flag true (hand edit)
    zt = td / "zeros_true.json"
    zt.write_text('{"hard_iron_uT": [0,0,0], "hard_iron_calibrated": true}\n')
    zh = load_config(str(zt))
    over_a["zeros_flag_true"] = {"flag": zh.get("hard_iron_calibrated"), "offsets": zh.get("hard_iron_uT")}
    # would __main__ apply identity? we simulate the condition
    over_a["zeros_flag_true_would_apply"] = bool(zh.get("hard_iron_calibrated"))

# Is there a timestamp / age / location mismatch check?
import inspect, app.dronecan_mag as dm
src = inspect.getsource(dm)
over_a["has_cal_timestamp"] = any(s in src for s in ("calibrated_at", "cal_time", "saved_at", "timestamp", "age_s", "stale_cal"))
over_a["config_keys_default"] = list(default_config().keys())
over_a["shipped_keys"] = list(shipped.keys()) if isinstance(shipped, dict) else None
# grep-like
over_a["notes"] = "hard_iron_calibrated is a bare boolean; no calibrated_at, no location/field fingerprint on the offsets."
results["overclaim_a"] = over_a

# ======================== CROSS-SOURCE vs 39a9e47 ========================
# Same samples through Hub("sim") / replay-like emit / no core_config, on BOTH trees.

def source_quality(tree, source_spec, mag, source_field, accel=None, n=8):
    use(tree)
    from app.hub import Hub
    hub = Hub(source_spec, declination_deg=0.0, stale_after_s=30)
    last = None
    for i in range(n):
        s = {"t": 1.0 + i * 0.05, "source": source_field, "mag_uT": list(mag)}
        if accel is not None:
            s["accel_g"] = list(accel)
        last = hub.emit(s)
    rec = hub.latest or {}
    # core config actually in use
    cfg_used = getattr(hub.core, "config", None)
    info = {
        "tree": str(tree.name) if hasattr(tree, "name") else str(tree),
        "source_spec": source_spec,
        "quality": rec.get("quality"),
        "heading_deg": rec.get("heading_deg"),
        "field_uT": rec.get("field_uT"),
        "calibrated": rec.get("calibrated"),
        "warnings": list(rec.get("warnings") or []),
        "core_expected_field": None if cfg_used is None else getattr(cfg_used, "expected_field_uT", None),
        "core_expected_dip": None if cfg_used is None else getattr(cfg_used, "expected_dip_deg", None),
        "core_uncal_factor": None if cfg_used is None else getattr(cfg_used, "uncalibrated_quality_factor", None),
    }
    return info

cross = []
# Use a generic 50 uT level field AND a Pune field, with and without accel, on sim and ingest(serial-like)
mag50 = [50.0, 0.0, 0.0]
mag_pune = None
# pune_vector needs app from current tree; set after first use
use(NEW)
mag_pune = pune_vector(10)
accel = [0.0, 0.0, -1.0]  # specific force, level, if that's the convention

for tree, tag in ((OLD, "39a9e47"), (NEW, "cf5d101")):
    for spec, src in (("sim", "sim"), ("ingest", "hardware"), ("replay:x", "replay")):
        for mag, mname, acc in (
            (mag50, "50uT_x", None),
            (mag50, "50uT_x_accel", accel),
            (mag_pune, "pune_noaccel", None),
        ):
            try:
                info = source_quality(tree, spec, mag, src, accel=acc)
                info["tag"] = tag
                info["mag_name"] = mname
                cross.append(info)
            except Exception as e:
                cross.append({"tag": tag, "source_spec": spec, "mag_name": mname, "error": f"{type(e).__name__}: {e}"})

results["cross_source"] = cross

# compare pairs
pairs = []
for mname in ("50uT_x", "50uT_x_accel", "pune_noaccel"):
    for spec in ("sim", "ingest", "replay:x"):
        a = next((x for x in cross if x.get("tag")=="39a9e47" and x.get("source_spec")==spec and x.get("mag_name")==mname), None)
        b = next((x for x in cross if x.get("tag")=="cf5d101" and x.get("source_spec")==spec and x.get("mag_name")==mname), None)
        if not a or not b:
            pairs.append({"mag_name": mname, "source_spec": spec, "missing": True, "a": a, "b": b})
            continue
        same_q = (a.get("quality") is None and b.get("quality") is None) or (
            a.get("quality") is not None and b.get("quality") is not None and abs(a["quality"]-b["quality"]) < 1e-9
        )
        same_cfg = (a.get("core_expected_field")==b.get("core_expected_field")
                    and a.get("core_expected_dip")==b.get("core_expected_dip")
                    and a.get("core_uncal_factor")==b.get("core_uncal_factor"))
        pairs.append({
            "mag_name": mname, "source_spec": spec,
            "quality_old": a.get("quality"), "quality_new": b.get("quality"),
            "heading_old": a.get("heading_deg"), "heading_new": b.get("heading_deg"),
            "cfg_old": {k: a.get(k) for k in ("core_expected_field","core_expected_dip","core_uncal_factor")},
            "cfg_new": {k: b.get(k) for k in ("core_expected_field","core_expected_dip","core_uncal_factor")},
            "quality_unchanged": same_q,
            "config_unchanged": same_cfg,
            "warnings_old": a.get("warnings"), "warnings_new": b.get("warnings"),
            "error_old": a.get("error"), "error_new": b.get("error"),
        })
results["cross_pairs"] = pairs

(OUT / "d15_reverify.json").write_text(json.dumps(results, indent=2, default=str) + "\n")
# summary
lines = ["D15 re-verify summary", f"uncal factor={UNCALIBRATED_QUALITY_FACTOR} field={PUNE_FIELD_UT} I={PUNE_INCLINATION_DEG}"]
for c in cases:
    lines.append(f"  {c['label']}: q={c['quality']} >{QUALITY_MIN}? {c['above_min']} inst={c['instruction']!r} cal={c['calibrated']} B={c['field_uT']} warns={c['warnings']} dbg={c.get('debug')}")
lines.append(f"level-yaw recovered off={est_off.tolist()} err={(est_off-true_off).tolist()} corr={corrected} norm={math.sqrt(sum(x*x for x in corrected)):.3f}")
lines.append("cross-source pairs:")
for p in pairs:
    lines.append(f"  {p['source_spec']} {p['mag_name']}: q {p.get('quality_old')} -> {p.get('quality_new')} unchanged={p.get('quality_unchanged')} cfg_unchanged={p.get('config_unchanged')} err={p.get('error_old')}/{p.get('error_new')}")
text = "\n".join(lines) + "\n"
(OUT / "d15_reverify_summary.txt").write_text(text)
print(text)
