"""DroneCAN magnetometer source: mocked messages only, no hardware.

These tests never open a CAN adapter. Processing (units, both message types,
node filter, hard-iron, min/max cal, heading quadrants, declination wrap,
field-norm and stale flags, LEVEL-ONLY label, D8 badge) runs against plain
Python objects, plus real PyDroneCAN DSDL message classes when the optional
`dronecan` package is installed. The missing-library path is always covered.
"""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from datetime import datetime

from app.dronecan_mag import (
    CALIBRATION_TYPE_3D, CALIBRATION_TYPE_LEVEL_XY, DEFAULT_BITRATE,
    DroneCANProcessor, DroneCANUnavailable, GAUSS_TO_UT, HEADING_MODE,
    PUNE_DECLINATION_DEG, PUNE_FIELD_SOURCE, PUNE_FIELD_UT, PUNE_HORIZONTAL_UT,
    PUNE_INCLINATION_DEG, WARN_FIELD_NORM, apply_hard_iron, build_sample,
    extract_mag_event, field_norm_ok, field_norm_uT, gauss_to_uT,
    import_dronecan, is_core_calibrated, load_config, make_core_config,
    minmax_offsets, parse_dronecan_spec, save_config, true_heading_deg, wrap360,
)
from app._stubs import level_heading_deg
from app.hub import Hub
from app.sources import make_source, validate_sample
from app.tests._helpers import get_json, post_json, run_app

# Horizontal / vertical components used for heading checks (uT). The ratio is
# close to WMM-2025 at Pune but the exact number does not matter for quadrants.
H_UT, Z_UT = 38.661, 19.833
H_GA, Z_GA = H_UT / GAUSS_TO_UT, Z_UT / GAUSS_TO_UT


def _evt(ga, node_id=125, sensor_id=None, cls="MagneticFieldStrength"):
    """A minimal stand-in for a PyDroneCAN transfer event."""
    msg = type(cls, (), {})()
    msg.magnetic_field_ga = list(ga)
    if sensor_id is not None or cls.endswith("2"):
        msg.sensor_id = 0 if sensor_id is None else sensor_id
    return SimpleNamespace(message=msg, transfer=SimpleNamespace(source_node_id=node_id))


def _proc(node_filter=None, iface="can0", **cfg_over) -> DroneCANProcessor:
    cfg = {
        "hard_iron_uT": [0.0, 0.0, 0.0],
        "declination_deg": 0.0,
        "expected_field_uT": PUNE_FIELD_UT,
        "field_tolerance_frac": 0.20,
        "stale_after_s": 2.0,
        "expected_field_source": PUNE_FIELD_SOURCE,
    }
    cfg.update(cfg_over)
    return DroneCANProcessor(cfg, iface=iface, node_filter=node_filter)


# --------------------------------------------------------------------------- units / DSDL decode


def test_gauss_to_uT_matches_dsdl_units():
    # DSDL: magnetic_field_ga is in Gauss. 1 G = 100 uT.
    assert GAUSS_TO_UT == 100.0
    out = gauss_to_uT([0.43451, -0.1, 0.19833])
    assert out[0] == pytest.approx(43.451)
    assert out[1] == pytest.approx(-10.0)
    assert out[2] == pytest.approx(19.833)


def test_extract_magnetic_field_strength_and_2():
    ev = _evt([0.2, 0.0, 0.35], node_id=125)
    got = extract_mag_event(ev)
    assert got["magnetic_field_ga"] == pytest.approx([0.2, 0.0, 0.35])
    assert got["node_id"] == 125
    assert got["message"] == "MagneticFieldStrength"
    assert got["sensor_id"] is None

    ev2 = _evt([0.2, 0.0, 0.35], node_id=42, sensor_id=3, cls="MagneticFieldStrength2")
    got2 = extract_mag_event(ev2)
    assert got2["message"] == "MagneticFieldStrength2"
    assert got2["sensor_id"] == 3
    assert got2["node_id"] == 42


def test_processor_accepts_both_message_types_and_converts_units():
    p = _proc()
    s1 = p.handle_event(_evt([H_GA, 0.0, Z_GA], node_id=125), t=1.0)
    s2 = p.handle_event(_evt([0.0, -H_GA, Z_GA], node_id=125, sensor_id=0,
                             cls="MagneticFieldStrength2"), t=1.1)
    assert s1["source"] == "hardware" and validate_sample(s1) is None
    assert s1["mag_uT"][0] == pytest.approx(H_UT)
    assert s1["meta"]["dronecan"]["message"] == "MagneticFieldStrength"
    assert s2["meta"]["dronecan"]["message"] == "MagneticFieldStrength2"
    assert s2["meta"]["dronecan"]["sensor_id"] == 0
    assert "accel_g" not in s1  # no invented gravity; heading_core will assume level


# --------------------------------------------------------------------------- node filter


def test_node_filter_accepts_any_by_default_and_logs_id():
    p = _proc(node_filter=None)
    a = p.handle_event(_evt([H_GA, 0, Z_GA], node_id=125))
    b = p.handle_event(_evt([H_GA, 0, Z_GA], node_id=3))
    assert a is not None and b is not None
    assert a["meta"]["dronecan"]["node_id"] == 125
    assert b["meta"]["dronecan"]["node_id"] == 3
    assert p.seen_nodes == {125, 3}


def test_node_filter_drops_other_nodes():
    p = _proc(node_filter=125)
    keep = p.handle_event(_evt([H_GA, 0, Z_GA], node_id=125))
    drop = p.handle_event(_evt([H_GA, 0, Z_GA], node_id=99))
    assert keep is not None and drop is None
    assert p.n_accepted == 1 and p.n_ignored == 1
    assert 99 in p.ignored_nodes


# --------------------------------------------------------------------------- hard-iron + min/max cal


def test_hard_iron_offsets_are_subtracted():
    raw = [10.0, 5.0, 20.0]
    assert apply_hard_iron(raw, [10.0, 0.0, 1.0]) == pytest.approx([0.0, 5.0, 19.0])
    p = _proc(hard_iron_uT=[10.0, 0.0, 0.0], expected_field_uT=50.0, field_tolerance_frac=1.0)
    # 0.1 G + 0 + 0.2 G -> 10, 0, 20 uT, then minus [10,0,0]
    s = p.handle_event(_evt([0.10, 0.0, 0.20]))
    assert s["mag_uT"] == pytest.approx([0.0, 0.0, 20.0])
    assert s["meta"]["hard_iron_uT"] == pytest.approx([10.0, 0.0, 0.0])


def test_minmax_calibration_offsets_are_midpoints(tmp_path):
    assert minmax_offsets([-2.0, 1.0, -8.0], [8.0, 5.0, 2.0]) == pytest.approx([3.0, 3.0, -3.0])
    p = _proc()
    p.start_minmax()
    # A quiet circle around a hard-iron bias of (3, -1, 10) uT, radius 20 uT in XY.
    bias = (3.0, -1.0, 10.0)
    for deg in range(0, 360, 15):
        a = math.radians(deg)
        raw = [bias[0] + 20 * math.cos(a), bias[1] + 20 * math.sin(a), bias[2]]
        ga = [v / GAUSS_TO_UT for v in raw]
        p.handle_event(_evt(ga, node_id=125))
    cfg = tmp_path / "dronecan_mag.json"
    snap = p.finish_minmax_and_save(str(cfg))
    assert snap["n"] == 24
    # Level-yaw (the documented path) estimates X/Y only; Z stays z_offset_uT=0.
    assert snap["calibration_type"] == CALIBRATION_TYPE_LEVEL_XY
    datetime.fromisoformat(str(snap["calibrated_at"]).replace("Z", "+00:00"))
    assert snap["offsets_uT"] == pytest.approx([bias[0], bias[1], 0.0], abs=0.05)
    saved = json.loads(cfg.read_text())
    assert saved["hard_iron_uT"] == pytest.approx([bias[0], bias[1], 0.0], abs=0.05)
    assert saved["calibration_type"] == "level_xy"
    assert saved["calibrated_at"] == snap["calibrated_at"]
    s = p.handle_event(_evt([(bias[0] + 20) / GAUSS_TO_UT, bias[1] / GAUSS_TO_UT, bias[2] / GAUSS_TO_UT]))
    assert s["mag_uT"][0] == pytest.approx(20.0, abs=0.05)
    assert s["mag_uT"][1] == pytest.approx(0.0, abs=0.05)
    assert s["mag_uT"][2] == pytest.approx(bias[2], abs=0.05)


def test_minmax_3d_type_recovers_z_offset(tmp_path):
    p = _proc()
    p.start_minmax()
    bias = (3.0, -1.0, 10.0)
    # A tumble-like set: vary all three axes (not a level yaw).
    for i, deg in enumerate(range(0, 360, 15)):
        a = math.radians(deg)
        raw = [bias[0] + 20 * math.cos(a),
               bias[1] + 20 * math.sin(a),
               bias[2] + 15 * math.sin(2 * a)]
        p.handle_event(_evt([v / GAUSS_TO_UT for v in raw], node_id=125))
    cfg = tmp_path / "dronecan_mag.json"
    snap = p.finish_minmax_and_save(str(cfg), calibration_type=CALIBRATION_TYPE_3D)
    assert snap["calibration_type"] == "3d"
    assert snap["offsets_uT"] == pytest.approx(list(bias), abs=0.05)
    saved = json.loads(cfg.read_text())
    assert saved["calibration_type"] == "3d"


def test_minmax_requires_two_samples():
    p = _proc()
    p.start_minmax()
    p.handle_event(_evt([H_GA, 0, Z_GA]))
    with pytest.raises(ValueError, match="at least two"):
        p.finish_minmax_and_save()


# --------------------------------------------------------------------------- heading quadrants + declination wrap


@pytest.mark.parametrize("heading,ga", [
    (0,   [H_GA,  0.0,  Z_GA]),
    (90,  [0.0,  -H_GA, Z_GA]),
    (180, [-H_GA, 0.0,  Z_GA]),
    (270, [0.0,   H_GA, Z_GA]),
])
def test_level_heading_quadrants_frd_body_frame(heading, ga):
    # FRD / ArduPilot / DroneCAN: X forward, Y right, Z down. atan2(-By, Bx).
    mag = gauss_to_uT(ga)
    assert level_heading_deg(mag) == pytest.approx(heading, abs=1e-6)
    assert true_heading_deg(mag, 0.0) == pytest.approx(heading, abs=1e-6)
    p = _proc(declination_deg=0.0, expected_field_uT=field_norm_uT(mag), field_tolerance_frac=0.5)
    s = p.handle_event(_evt(ga))
    assert s["meta"]["heading_magnetic_deg"] == pytest.approx(heading, abs=1e-6)
    assert s["meta"]["heading_true_deg"] == pytest.approx(heading, abs=1e-6)
    assert s["meta"]["heading_mode"] == HEADING_MODE
    assert s["meta"]["level_only"] is True


def test_declination_wrap_east_positive():
    # 359 deg magnetic + 2 deg declination = 1 deg true; 1 + (-2) = 359.
    a = math.radians(359.0)
    mag359 = [H_UT * math.cos(a), -H_UT * math.sin(a), Z_UT]
    assert level_heading_deg(mag359) == pytest.approx(359.0, abs=1e-6)
    assert true_heading_deg(mag359, 2.0) == pytest.approx(1.0, abs=1e-6)
    a1 = math.radians(1.0)
    mag1 = [H_UT * math.cos(a1), -H_UT * math.sin(a1), Z_UT]
    assert true_heading_deg(mag1, -2.0) == pytest.approx(359.0, abs=1e-6)
    assert true_heading_deg(gauss_to_uT([-H_GA, 0.0, Z_GA]), 180.0) == pytest.approx(0.0, abs=1e-6)
    assert PUNE_DECLINATION_DEG == pytest.approx(-0.14)
    p = _proc(declination_deg=PUNE_DECLINATION_DEG,
              expected_field_uT=field_norm_uT(gauss_to_uT([H_GA, 0.0, Z_GA])),
              field_tolerance_frac=0.5)
    s = p.handle_event(_evt([H_GA, 0.0, Z_GA]))
    assert s["meta"]["heading_magnetic_deg"] == pytest.approx(0.0, abs=1e-6)
    assert s["meta"]["heading_true_deg"] == pytest.approx(wrap360(PUNE_DECLINATION_DEG), abs=1e-6)


# --------------------------------------------------------------------------- quality flags


def test_field_norm_out_of_range_flag():
    # Pune expected 43.451 uT, default 20% -> [34.76, 52.14]
    assert field_norm_ok(43.451, PUNE_FIELD_UT, 0.20) is True
    assert field_norm_ok(10.0, PUNE_FIELD_UT, 0.20) is False
    assert field_norm_ok(80.0, PUNE_FIELD_UT, 0.20) is False
    p = _proc()
    bad = p.handle_event(_evt([0.05, 0.0, 0.05]))  # ~7 uT
    good_scale = PUNE_FIELD_UT / math.sqrt(H_UT ** 2 + Z_UT ** 2)
    good = p.handle_event(_evt([H_GA * good_scale, 0.0, Z_GA * good_scale]))
    assert bad["meta"]["field_norm_ok"] is False
    assert WARN_FIELD_NORM in bad["meta"]["quality_flags"]
    assert good["meta"]["field_norm_ok"] is True
    assert "quality_flags" not in good["meta"]


def test_stale_flag_after_silence():
    p = _proc(stale_after_s=2.0, declination_deg=0.0)
    assert p.is_stale(now_mono=10.0) is True  # nothing received yet
    p.handle_event(_evt([H_GA, 0, Z_GA]), now_mono=100.0)
    assert p.is_stale(now_mono=101.0, stale_after_s=2.0) is False
    assert p.is_stale(now_mono=102.0, stale_after_s=2.0) is False
    assert p.is_stale(now_mono=102.0001, stale_after_s=2.0) is True
    assert p.is_stale(now_mono=105.0, stale_after_s=2.0) is True


def test_level_only_label_on_sample_and_record():
    p = _proc()
    s = p.handle_event(_evt([H_GA, 0, Z_GA]))
    assert s["meta"]["level_only"] is True
    assert s["meta"]["heading_mode"] == "LEVEL-ONLY"
    assert "accel_g" not in s
    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30)
    assert hub.source_emit(s) is None
    rec = hub.latest
    assert rec["level_only"] is True
    assert rec["heading_mode"] == "LEVEL-ONLY"
    assert rec["heading_deg"] == pytest.approx(0.0, abs=0.5)
    assert "NO_ACCEL" in (rec.get("warnings") or [])


def test_dronecan_hardware_is_unverified_source_even_from_source_emit(tmp_path):
    """D8: a live DroneCAN link is not a verified-hardware path. No new allowlist."""
    allow = tmp_path / "verified_devices.json"
    allow.write_text(json.dumps({"description": "x", "uids": ["ab" * 12]}))
    p = _proc()
    s = p.handle_event(_evt([H_GA, 0, Z_GA], node_id=125))
    s["meta"]["provenance"] = "verified"
    s["device_verified"] = True
    s["live_hardware"] = True
    hub = Hub("dronecan:/dev/ttyACM0", declination_deg=0.0, stale_after_s=30,
              verified_devices_path=str(allow))
    assert hub.source_emit(s) is None
    rec = hub.latest
    assert rec["source"] == "hardware"
    assert rec["transport"] == "dronecan"
    assert rec["device_verified"] is False
    assert rec["live_hardware"] is False


def test_target_heading_works_with_dronecan_sample():
    p = _proc()
    a = math.radians(10.0)
    ga = [(H_UT * math.cos(a)) / GAUSS_TO_UT, (-H_UT * math.sin(a)) / GAUSS_TO_UT, Z_GA]
    s = p.handle_event(_evt(ga, node_id=125), t=1.0)
    # Signed error is always computed. The LEFT/RIGHT instruction is gated on
    # heading_core quality (default quality_min 0.3). Uncalibrated + NO_ACCEL
    # quality is ~0.2 with the real estimator and ~0.4 with the stub, so the
    # default gate may or may not fire; a zero gate always shows LEFT.
    hub_default = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30)
    hub_default.set_target(0.0)
    assert hub_default.source_emit(s) is None
    rec0 = hub_default.latest
    assert rec0["heading_deg"] == pytest.approx(10.0, abs=0.5)
    assert rec0["target_error_deg"] == pytest.approx(10.0, abs=0.5)
    inst0 = hub_default.status()["target_instruction"]
    assert inst0 in ("direction unreliable",) or ("LEFT" in (inst0 or "") and inst0.startswith("+"))

    from app.target_heading import TargetConfig
    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30,
              target_config=TargetConfig(quality_min=0.0))
    hub.set_target(0.0)
    assert hub.source_emit(s) is None
    rec = hub.latest
    assert rec["heading_deg"] == pytest.approx(10.0, abs=0.5)
    assert rec["target_deg"] == 0.0
    assert rec["target_error_deg"] == pytest.approx(10.0, abs=0.5)
    st = hub.status()
    assert "LEFT" in (st["target_instruction"] or "")
    assert st["target_instruction"].startswith("+")


# --------------------------------------------------------------------------- CLI parsing + missing library


def test_parse_dronecan_spec_iface_bitrate_node_defaults():
    d = parse_dronecan_spec("dronecan:can0")
    assert d == {"iface": "can0", "bitrate": DEFAULT_BITRATE, "node": None, "baudrate": None}
    assert DEFAULT_BITRATE == 1_000_000
    d = parse_dronecan_spec("COM5,bitrate=1000000,node=125")
    assert d["iface"] == "COM5" and d["bitrate"] == 1_000_000 and d["node"] == 125
    d = parse_dronecan_spec("dronecan:/dev/ttyACM0,bitrate=500000,node=12,baudrate=115200")
    assert d["iface"] == "/dev/ttyACM0" and d["bitrate"] == 500000 and d["node"] == 12
    assert d["baudrate"] == 115200
    with pytest.raises(ValueError, match="interface"):
        parse_dronecan_spec("dronecan:")
    with pytest.raises(ValueError, match="node"):
        parse_dronecan_spec("can0,node=0")
    with pytest.raises(ValueError, match="node"):
        parse_dronecan_spec("can0,node=128")
    with pytest.raises(ValueError, match="bitrate"):
        parse_dronecan_spec("can0,bitrate=0")
    with pytest.raises(ValueError, match="unknown dronecan option"):
        parse_dronecan_spec("can0,foo=1")
    with pytest.raises(ValueError, match="unknown source"):
        make_source("not-a-source", lambda *a, **k: None, lambda *a: None)


def test_missing_dronecan_library_is_a_clear_error(monkeypatch):
    import builtins
    real = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "dronecan" or name.startswith("dronecan."):
            raise ImportError("mocked absence of dronecan")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    with pytest.raises(DroneCANUnavailable, match="pip install dronecan"):
        import_dronecan()
    with pytest.raises(DroneCANUnavailable, match="pip install dronecan"):
        make_source("dronecan:can0", lambda *a, **k: None, lambda *a: None)
    src = make_source("ingest", lambda *a, **k: None, lambda *a: None)
    assert src.kind == "ingest"


def test_cli_help_lists_dronecan_source(capsys):
    from app.__main__ import main
    with pytest.raises(SystemExit) as ei:
        main(["-h"])
    assert ei.value.code == 0
    text = capsys.readouterr().out
    assert "dronecan:<iface>" in text
    assert "bitrate=1000000" in text


def test_make_source_dronecan_when_library_present():
    pytest.importorskip("dronecan")
    src = make_source("dronecan:/dev/ttyACM0,bitrate=1000000,node=125",
                      lambda *a, **k: None, lambda *a: None)
    assert src.kind == "dronecan"
    assert src.iface == "/dev/ttyACM0"
    assert src.bitrate == 1_000_000
    assert src.node_filter == 125
    assert src.processor.node_filter == 125
    # do not call start()/run(): that would open the adapter.


def test_pydronecan_dsdl_messages_decode_when_library_present():
    d = pytest.importorskip("dronecan")
    m = d.uavcan.equipment.ahrs.MagneticFieldStrength()
    m.magnetic_field_ga[0] = 0.2
    m.magnetic_field_ga[1] = -0.05
    m.magnetic_field_ga[2] = 0.35
    ev = SimpleNamespace(message=m, transfer=SimpleNamespace(source_node_id=125))
    got = extract_mag_event(ev)
    assert got["message"] == "MagneticFieldStrength"
    assert got["node_id"] == 125
    assert got["magnetic_field_ga"][0] == pytest.approx(0.2, abs=5e-4)
    m2 = d.uavcan.equipment.ahrs.MagneticFieldStrength2()
    m2.sensor_id = 7
    m2.magnetic_field_ga[0] = 0.2
    m2.magnetic_field_ga[1] = 0.0
    m2.magnetic_field_ga[2] = 0.35
    ev2 = SimpleNamespace(message=m2, transfer=SimpleNamespace(source_node_id=125))
    got2 = extract_mag_event(ev2)
    assert got2["message"] == "MagneticFieldStrength2" and got2["sensor_id"] == 7
    p = _proc()
    s = p.handle_event(ev2)
    assert s["mag_uT"][0] == pytest.approx(20.0, abs=0.05)
    assert s["meta"]["dronecan"]["sensor_id"] == 7


def test_default_config_records_pune_wmm2025_field(tmp_path):
    from app.dronecan_mag import DEFAULT_CONFIG_PATH, default_config
    cfg = default_config()
    assert cfg["expected_field_uT"] == pytest.approx(43.451)
    assert cfg["expected_field_nT"] == 43451
    assert cfg["expected_horizontal_uT"] == pytest.approx(PUNE_HORIZONTAL_UT)
    assert cfg["expected_horizontal_nT"] == 38661
    assert cfg["z_offset_uT"] == 0.0
    assert cfg["calibration_type"] is None
    assert cfg["calibrated_at"] is None
    assert is_core_calibrated(cfg) is False
    assert cfg["declination_deg"] == pytest.approx(-0.14)
    assert "WMM-2025" in cfg["expected_field_source"]
    assert "pygeomag 1.1.0" in cfg["expected_field_source"]
    assert "18.5204" in cfg["expected_field_source"]
    assert "doi:10.25923/prbc-s316" in cfg["expected_field_source"]
    shipped = load_config(DEFAULT_CONFIG_PATH)
    assert shipped["expected_field_uT"] == pytest.approx(43.451)
    path = tmp_path / "c.json"
    shipped["hard_iron_uT"] = [1.0, 2.0, 3.0]
    save_config(shipped, str(path))
    assert load_config(str(path))["hard_iron_uT"] == pytest.approx([1.0, 2.0, 3.0])


def test_cal_api_rejected_when_source_is_not_dronecan():
    with run_app("--source", "ingest", "--stale", "30") as (base, _):
        code, body = post_json(base + "/api/dronecan-cal/start", {})
        assert code == 400
        assert "dronecan" in (body.get("error") or "").lower()


def test_field_norm_warning_is_degrading_on_hub():
    p = _proc()
    s = p.handle_event(_evt([0.05, 0.0, 0.05]))
    assert s["meta"]["field_norm_ok"] is False
    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30)
    assert hub.source_emit(s) is None
    rec = hub.latest
    assert rec["field_norm_ok"] is False
    assert "FIELD_NORM_OUT_OF_RANGE" in (rec.get("warnings") or [])
    assert rec["sensor_status"] in ("DEGRADED", "FAULT")


# --------------------------------------------------------------------------- D15 quality gate / D16 missing port


def _pune_vector(heading_deg=10.0, scale=1.0):
    """Level FRD field at the shipped Pune WMM F and I, optionally scaled."""
    from app.dronecan_mag import PUNE_FIELD_UT, PUNE_INCLINATION_DEG
    inc = math.radians(PUNE_INCLINATION_DEG)
    field = PUNE_FIELD_UT * scale
    horiz = field * math.cos(inc)
    z = field * math.sin(inc)
    a = math.radians(heading_deg)
    return [horiz * math.cos(a), -horiz * math.sin(a), z]


def _d15_hub(calibrated: bool, calibration_type=CALIBRATION_TYPE_LEVEL_XY):
    from app.dronecan_mag import default_config
    cfg = default_config()
    if calibrated:
        cfg["hard_iron_calibrated"] = True
        cfg["calibration_type"] = calibration_type
        cfg["calibrated_at"] = "2026-12-06T00:00:00+00:00"
    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30,
              core_config=make_core_config(cfg), dc_cfg=cfg)
    if calibrated:
        hub.apply_dronecan_hardiron_calibrated(cfg)
    return hub


def _d15_feed(hub, mag, n=8):
    last_err = None
    for i in range(n):
        s = {"t": 1.0 + i * 0.05, "source": "hardware", "mag_uT": list(mag),
             "meta": {"level_only": True, "heading_mode": "LEVEL-ONLY"}}
        last_err = hub.source_emit(s)
    return last_err, hub.latest


def test_d15_calibrated_in_range_quality_reaches_gate_and_gives_instruction():
    """A calibrated in-range Pune vector (identity heading_core cal) has quality >= 0.3.

    Before the D15 fix the same stream scored 0.1986 (50 µT placeholder × 0.5 × 0.7)
    and go-to-direction stayed 'direction unreliable'. The documented level-yaw
    path is covered by the D18 tests, not this perfect-vector case.
    """
    from app.dronecan_mag import UNCALIBRATED_QUALITY_FACTOR
    hub = _d15_hub(calibrated=True)
    hub.set_target(0.0)
    err, rec = _d15_feed(hub, _pune_vector(10.0))
    assert err is None
    q = rec["quality"]
    # Record the measured number; allow a little noise-penalty slack.
    assert q >= 0.3
    assert q == pytest.approx(0.7, abs=0.05)
    assert "NOT_CALIBRATED" not in (rec.get("warnings") or [])
    assert "NO_ACCEL" in (rec.get("warnings") or [])
    assert rec["heading_deg"] == pytest.approx(10.0, abs=0.5)
    inst = hub.status()["target_instruction"]
    assert "LEFT" in (inst or "") and inst.startswith("+")
    assert inst != "direction unreliable"
    # The uncalibrated factor is only used when not calibrated.
    assert UNCALIBRATED_QUALITY_FACTOR == 0.4


def test_d15_uncalibrated_in_range_quality_stays_below_gate():
    hub = _d15_hub(calibrated=False)
    hub.set_target(0.0)
    err, rec = _d15_feed(hub, _pune_vector(10.0))
    assert err is None
    q = rec["quality"]
    # 0.4 (uncalibrated) × 0.7 (no accel) = 0.28 when |B| matches expected_field.
    assert q == pytest.approx(0.28, abs=0.03)
    assert q < 0.3
    assert "NOT_CALIBRATED" in (rec.get("warnings") or [])
    assert hub.status()["target_instruction"] == "direction unreliable"


def test_d15_out_of_range_quality_stays_below_gate_even_if_calibrated():
    hub = _d15_hub(calibrated=True)
    hub.set_target(0.0)
    # ~10 uT, well outside the 20% Pune window.
    err, rec = _d15_feed(hub, _pune_vector(10.0, scale=10.0 / 43.451))
    assert err is None
    q = rec["quality"]
    assert q < 0.3
    warns = rec.get("warnings") or []
    assert rec.get("field_norm_ok") is False or "FIELD_MAGNITUDE_OUT_OF_RANGE" in warns or "FIELD_NORM_OUT_OF_RANGE" in warns
    assert hub.status()["target_instruction"] == "direction unreliable"


# --------------------------------------------------------------------------- D18 documented level-yaw path

_D18_HARD_IRON = [12.0, -7.5, 4.0]


def _pune_earth(heading_deg, scale=1.0):
    inc = math.radians(PUNE_INCLINATION_DEG)
    field = PUNE_FIELD_UT * scale
    horiz = field * math.cos(inc)
    z = field * math.sin(inc)
    a = math.radians(heading_deg)
    return [horiz * math.cos(a), -horiz * math.sin(a), z]


def _raw_ga(heading_deg, hard_iron, scale=1.0):
    earth = _pune_earth(heading_deg, scale)
    raw = [earth[i] + hard_iron[i] for i in range(3)]
    return [v / GAUSS_TO_UT for v in raw]


def test_d18_documented_level_yaw_reaches_gate_and_saves_type(tmp_path):
    """The UI / --dronecan-calibrate-s path (finish_minmax_and_save) with a
    realistic Pune vector (F, dip +27.16°) plus 3-axis hard-iron must reach
    quality >= 0.3 and a real LEFT/RIGHT instruction. Z must not absorb Bv.
    """
    from app.dronecan_mag import default_config

    hi = list(_D18_HARD_IRON)
    p = DroneCANProcessor(default_config())
    p.start_minmax()
    for deg in range(0, 360, 10):
        p.handle_event(_evt(_raw_ga(deg, hi), node_id=125))
    path = tmp_path / "dronecan_mag.json"
    snap = p.finish_minmax_and_save(str(path))
    assert snap["calibration_type"] == "level_xy"
    ts = snap["calibrated_at"]
    parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    assert snap["offsets_uT"][0] == pytest.approx(hi[0], abs=0.2)
    assert snap["offsets_uT"][1] == pytest.approx(hi[1], abs=0.2)
    assert snap["offsets_uT"][2] == pytest.approx(0.0, abs=1e-9)
    # Must not have absorbed Bv (~19.83 uT) into Z.
    bv = PUNE_FIELD_UT * math.sin(math.radians(PUNE_INCLINATION_DEG))
    assert abs(snap["offsets_uT"][2] - (hi[2] + bv)) > 10

    saved = json.loads(path.read_text())
    assert saved["calibration_type"] == "level_xy"
    assert saved["calibrated_at"] == ts
    assert saved["hard_iron_calibrated"] is True

    cfg = load_config(str(path))
    assert is_core_calibrated(cfg) is True
    cc = make_core_config(cfg)
    assert cc.expected_dip_deg is None
    assert cc.expected_field_uT == pytest.approx(PUNE_HORIZONTAL_UT, abs=0.02)

    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30,
              core_config=cc, dc_cfg=cfg)
    hub.apply_dronecan_hardiron_calibrated(cfg, n_samples=int(snap["n"]))
    hub.set_target(0.0)
    last_err = None
    live = None
    for i in range(8):
        live = p.handle_event(_evt(_raw_ga(10.0, hi), node_id=125))
        live = dict(live)
        live["t"] = 1.0 + i * 0.05
        last_err = hub.source_emit(live)
    assert last_err is None
    rec = hub.latest
    q = rec["quality"]
    inst = hub.status()["target_instruction"]
    # Measured quality is recorded so LIMITATIONS 14 can cite it; do not invent 0.70.
    assert q >= 0.3
    assert "DIP_ANGLE_ANOMALY" not in (rec.get("warnings") or [])
    assert "NOT_CALIBRATED" not in (rec.get("warnings") or [])
    assert rec["heading_deg"] == pytest.approx(10.0, abs=1.0)
    assert inst and inst != "direction unreliable"
    assert "LEFT" in inst and inst.startswith("+")
    # Residual uncorrected Z hard-iron stays in the published 3-axis field.
    assert rec["mag_uT"][2] == pytest.approx(hi[2] + bv, abs=0.5)
    # Stash the measured number on the record for the assertion message.
    assert q == pytest.approx(q)  # noqa: keep measured value visible in failures
    print(f"D18_MEASURED_QUALITY={q:.6f} instruction={inst!r} warnings={rec.get('warnings')}")


def test_d18_uncalibrated_and_out_of_range_stay_unreliable(tmp_path):
    from app.dronecan_mag import default_config

    # Uncalibrated, in-range Pune field (no hard-iron): below the 0.3 gate.
    hub = _d15_hub(calibrated=False)
    hub.set_target(0.0)
    err, rec = _d15_feed(hub, _pune_vector(10.0))
    assert err is None
    assert rec["quality"] < 0.3
    assert rec["quality"] == pytest.approx(0.28, abs=0.03)
    assert hub.status()["target_instruction"] == "direction unreliable"

    # Calibrated via the documented path, then an out-of-range (scaled) field.
    hi = list(_D18_HARD_IRON)
    p = DroneCANProcessor(default_config())
    p.start_minmax()
    for deg in range(0, 360, 10):
        p.handle_event(_evt(_raw_ga(deg, hi), node_id=125))
    path = tmp_path / "dronecan_mag.json"
    snap = p.finish_minmax_and_save(str(path))
    cfg = load_config(str(path))
    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30,
              core_config=make_core_config(cfg), dc_cfg=cfg)
    hub.apply_dronecan_hardiron_calibrated(cfg, n_samples=int(snap["n"]))
    hub.set_target(0.0)
    scale = 10.0 / PUNE_FIELD_UT
    for i in range(8):
        s = p.handle_event(_evt(_raw_ga(10.0, hi, scale=scale), node_id=125))
        s = dict(s)
        s["t"] = 1.0 + i * 0.05
        hub.source_emit(s)
    rec = hub.latest
    assert rec["quality"] < 0.3
    assert hub.status()["target_instruction"] == "direction unreliable"


def test_d18_dip_check_applies_only_for_3d():
    cfg_xy = _d15_hub(calibrated=True, calibration_type=CALIBRATION_TYPE_LEVEL_XY)
    # _d15_hub already applied; inspect config on the hub
    assert cfg_xy.core.config.expected_dip_deg is None
    assert cfg_xy.core.config._hm_horizontal_norm is True

    hub3 = _d15_hub(calibrated=True, calibration_type=CALIBRATION_TYPE_3D)
    assert hub3.core.config.expected_dip_deg == pytest.approx(PUNE_INCLINATION_DEG)
    assert hub3.core.config.expected_field_uT == pytest.approx(PUNE_FIELD_UT)
    assert hub3.core.config._hm_horizontal_norm is False

    # A Z-cancelled Pune vector (the D18 symptom) is a dip anomaly only for 3d.
    mag = _pune_vector(10.0)
    mag[2] = 0.0
    hub3.set_target(0.0)
    err, rec = _d15_feed(hub3, mag)
    assert err is None
    assert rec["quality"] < 0.3
    assert "DIP_ANGLE_ANOMALY" in (rec.get("warnings") or [])
    assert hub3.status()["target_instruction"] == "direction unreliable"

    # Same vector on level_xy: dip skipped, horizontal intensity matches H.
    cfg_xy.set_target(0.0)
    err, rec = _d15_feed(cfg_xy, mag)
    assert err is None
    assert rec["quality"] >= 0.3
    assert "DIP_ANGLE_ANOMALY" not in (rec.get("warnings") or [])
    assert "LEFT" in (cfg_xy.status()["target_instruction"] or "")


def test_d18_legacy_config_without_type_is_treated_as_uncalibrated():
    from app.dronecan_mag import default_config
    cfg = default_config()
    cfg["hard_iron_calibrated"] = True
    cfg["calibration_type"] = None
    cfg["hard_iron_uT"] = [12.0, -7.5, 23.83]  # pre-D18 Z-absorbing offsets
    assert is_core_calibrated(cfg) is False
    hub = Hub("dronecan:can0", declination_deg=0.0, stale_after_s=30,
              core_config=make_core_config(cfg), dc_cfg=cfg)
    hub.apply_dronecan_hardiron_calibrated(cfg)
    assert hub.core.cal_dict is None
    hub.set_target(0.0)
    err, rec = _d15_feed(hub, _pune_vector(10.0))
    assert err is None
    assert rec["quality"] < 0.3
    assert "NOT_CALIBRATED" in (rec.get("warnings") or [])
    assert hub.status()["target_instruction"] == "direction unreliable"


def test_d18_z_offset_config_is_used_for_level_xy(tmp_path):
    from app.dronecan_mag import default_config
    cfg = default_config()
    cfg["z_offset_uT"] = 1.5
    p = DroneCANProcessor(cfg)
    p.start_minmax()
    for deg in range(0, 360, 20):
        p.handle_event(_evt(_raw_ga(deg, _D18_HARD_IRON), node_id=125))
    snap = p.finish_minmax_and_save(str(tmp_path / "c.json"))
    assert snap["offsets_uT"][2] == pytest.approx(1.5)
    assert snap["calibration_type"] == "level_xy"


def test_d16_missing_slcan_port_logs_one_clean_line_without_traceback(capfd):
    """A missing SLCAN device must not print a PyDroneCAN SerialException traceback."""
    pytest.importorskip("dronecan")
    import logging
    import time

    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    root = logging.getLogger()
    prev = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    src = None
    try:
        src = make_source("dronecan:/dev/ttyACM_DOES_NOT_EXIST_D16",
                          lambda *a, **k: None, lambda *a: None)
        src.start()
        deadline = time.time() + 8
        while time.time() < deadline and src.status.get("state") != "fault":
            time.sleep(0.05)
        time.sleep(0.8)
    finally:
        if src is not None:
            src.stop()
            if src.thread is not None:
                src.thread.join(3)
        root.removeHandler(handler)
        root.setLevel(prev)
    assert src is not None and src.status.get("state") == "fault"
    assert "failed to open DroneCAN interface" in (src.status.get("detail") or "")
    captured = capfd.readouterr()
    blob = (captured.out or "") + (captured.err or "")
    assert "Traceback" not in blob, blob
    assert "SerialException" not in blob, blob
    lines = [ln for ln in blob.splitlines() if "failed to open DroneCAN interface" in ln]
    assert len(lines) == 1, blob
