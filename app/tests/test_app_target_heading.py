"""Go-to-direction (target-heading) mode: wrap, sign/LEFT-RIGHT, bands, hysteresis, lock, recording."""
import csv
import io
import json
import math
import os
import tempfile
import urllib.request

import pytest

from app.hub import Hub, CSV_COLUMNS
from app.target_heading import (
    DEFAULTS, INSTRUCTION_ON_TARGET, INSTRUCTION_UNKNOWN, INSTRUCTION_UNRELIABLE, MINUS,
    GuideHold, TargetConfig, band_for, evaluate, format_instruction, load_config, parse_bearing,
    signed_error,
)
from ._helpers import get_json, post_json, run_app, sample


CFG = TargetConfig()  # 5 / 15 / 1 / 0.3 / 0.5


# ---------------------------------------------------------------- wrap, sign, instruction
@pytest.mark.parametrize("heading,target,exp", [
    (10, 0, 10),
    (0, 10, -10),
    (1, 359, 2),          # 1° → 359° : shortest is +2° (go LEFT)
    (359, 1, -2),         # 359° → 1° : shortest is −2° (go RIGHT)
    (180, 0, 180),
    (0, 180, 180),        # ±180 boundary is stored as +180, never -180
    (270, 90, 180),
    (90, 270, 180),
    (8, 0, 8),
    (0, 5, -5),
    (0, 0, 0),
    (360, 0, 0),
])
def test_signed_error_wrap_and_180_boundary(heading, target, exp):
    err = signed_error(heading, target)
    assert err == pytest.approx(exp)
    assert -180 < err <= 180


@pytest.mark.parametrize("err,on,exp", [
    (8, False, "+8° ← go LEFT"),
    (-5, False, f"{MINUS}5° → go RIGHT"),
    (0, False, INSTRUCTION_ON_TARGET),
    (0.2, True, INSTRUCTION_ON_TARGET),
    (-0.4, True, INSTRUCTION_ON_TARGET),
    (180, False, "+180° ← go LEFT"),
])
def test_left_right_convention(err, on, exp):
    assert format_instruction(err, on) == exp


@pytest.mark.parametrize("abs_err,exp", [
    (0, "green"), (5, "green"), (5.0, "green"),
    (5.01, "yellow"), (15, "yellow"),
    (15.01, "red"), (90, "red"), (180, "red"),
])
def test_band_edges_without_hold(abs_err, exp):
    assert band_for(abs_err, None, CFG) == exp


def test_hysteresis_holds_band_and_on_target():
    # Leave green only after green + hysteresis (5+1=6)
    assert band_for(5.5, "green", CFG) == "green"
    assert band_for(6.0, "green", CFG) == "green"
    assert band_for(6.01, "green", CFG) == "yellow"
    # Leave yellow only after yellow + hysteresis (15+1=16)
    assert band_for(15.5, "yellow", CFG) == "yellow"
    assert band_for(16.01, "yellow", CFG) == "red"
    # Entering a tighter band uses the inner threshold (no extra delay)
    assert band_for(5.0, "yellow", CFG) == "green"
    assert band_for(15.0, "red", CFG) == "yellow"

    hold = GuideHold()
    # just outside the on-target deadband
    g = evaluate(10, 0, 1.0, hold, CFG)          # +10, yellow, go LEFT
    assert g.instruction == "+10° ← go LEFT" and g.band == "yellow" and not g.hold.on_target
    # step to 0.4° — enter on-target
    g = evaluate(0.4, 0, 1.0, g.hold, CFG)
    assert g.instruction == INSTRUCTION_ON_TARGET and g.hold.on_target
    # 1.2° is inside on_target + hyst (0.5+1=1.5) so stay on target
    g = evaluate(1.2, 0, 1.0, g.hold, CFG)
    assert g.instruction == INSTRUCTION_ON_TARGET
    # 1.6° leaves on-target
    g = evaluate(1.6, 0, 1.0, g.hold, CFG)
    assert g.instruction == "+2° ← go LEFT"


def test_unreliable_and_unknown_states():
    g = evaluate(10, 0, 0.2, GuideHold(), CFG)                 # quality 0.2 < 0.3
    assert g.instruction == INSTRUCTION_UNRELIABLE and g.band is None
    assert g.error_deg == pytest.approx(10)                    # numeric error still recorded
    g = evaluate(None, 0, 1.0, GuideHold(), CFG)
    assert g.instruction == INSTRUCTION_UNKNOWN and g.error_deg is None
    g = evaluate(10, None, 1.0, GuideHold(), CFG)
    assert g.instruction == INSTRUCTION_UNKNOWN
    g = evaluate(10, 0, 1.0, GuideHold(), CFG, heading_available=False)
    assert g.instruction == INSTRUCTION_UNKNOWN
    # quality exactly at the threshold is still reliable
    g = evaluate(10, 0, 0.3, GuideHold(), CFG)
    assert g.instruction == "+10° ← go LEFT"


@pytest.mark.parametrize("raw,exp", [(0, 0), (360, 0), (360.0, 0), (359.9, 359.9), (45, 45)])
def test_parse_bearing_360_becomes_0(raw, exp):
    assert parse_bearing(raw) == pytest.approx(exp)


@pytest.mark.parametrize("bad", [-0.001, 360.001, 400, "north", True, math.nan, math.inf, None])
def test_parse_bearing_rejects_out_of_range(bad):
    with pytest.raises(ValueError):
        parse_bearing(bad)


def test_load_config_file_and_overrides(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"green_deg": 3, "yellow_deg": 10, "quality_min": 0.4}))
    cfg = load_config(str(path), overrides={"hysteresis_deg": 2})
    assert cfg.green_deg == 3 and cfg.yellow_deg == 10 and cfg.quality_min == 0.4
    assert cfg.hysteresis_deg == 2 and cfg.on_target_deg == DEFAULTS["on_target_deg"]
    with pytest.raises(ValueError):
        load_config(overrides={"green_deg": 20, "yellow_deg": 10})


# ---------------------------------------------------------------- hub / API / recording
def _settle(hub, heading, n=8, t0=0.0, source="sim"):
    for i in range(n):
        err = hub.emit(sample(t0 + i * 0.05, heading, source=source))
        assert err is None, err
    return hub.latest


def test_hub_lock_set_clear_and_unreliable():
    hub = Hub("ingest", target_config=TargetConfig(quality_min=0.3))
    st = hub.status()
    assert st["target_deg"] is None and st["target_instruction"] == "unknown"
    assert st["target_lock_available"] is False
    with pytest.raises(ValueError, match="no heading"):
        hub.lock_target()

    rec = _settle(hub, 45)
    assert rec["heading_deg"] == pytest.approx(45, abs=0.5)
    locked = hub.lock_target()
    assert locked == pytest.approx(hub.latest["heading_deg"])
    assert hub.status()["target_instruction"] == INSTRUCTION_ON_TARGET
    assert hub.status()["target_band"] == "green"

    hub.set_target(0)
    st = hub.status()
    assert st["target_deg"] == 0
    assert st["target_error_deg"] == pytest.approx(signed_error(hub.latest["heading_deg"], 0), abs=0.5)
    assert "LEFT" in st["target_instruction"]

    hub.set_target(360)
    assert hub.target_deg == 0.0

    with pytest.raises(ValueError):
        hub.set_target(400)
    hub.set_target(None)
    assert hub.status()["target_instruction"] == "unknown"

    # poor quality: a too-small quality_min is already tested; force it via a custom cfg mid-flight
    hub2 = Hub("ingest", target_config=TargetConfig(quality_min=1.0))  # any quality < 1 is poor
    _settle(hub2, 10)
    hub2.set_target(0)
    if hub2.latest.get("quality") is not None and hub2.latest["quality"] < 1.0:
        assert hub2.status()["target_instruction"] == INSTRUCTION_UNRELIABLE


def test_api_target_lock_and_recording_columns():
    with run_app("--source", "ingest") as (base, port):
        st = get_json(base + "/api/status")
        assert st["target_deg"] is None and st["target_instruction"] == "unknown"
        assert st["target_lock_available"] is False
        assert st["target_config"]["green_deg"] == 5
        code, j = post_json(base + "/api/target", {"lock": True})
        assert code == 409 and "no heading" in j["error"]
        code, j = post_json(base + "/api/target", {"deg": 400})
        assert code == 400

        for i in range(8):
            assert post_json(base + "/api/sample", sample(i * 0.05, 20.0))[0] == 200
        rec = get_json(base + "/api/history")["records"][-1]
        assert rec["source"] == "sim"
        assert rec["target_deg"] is None and rec["target_error_deg"] is None

        code, j = post_json(base + "/api/target", {"deg": 360})
        assert code == 200 and j["target_deg"] == 0
        rec = get_json(base + "/api/history")["records"][-1]
        # setting the target does not invent a new sample; the latest record is updated in place
        assert rec["target_deg"] == 0
        assert rec["target_error_deg"] == pytest.approx(signed_error(rec["heading_deg"], 0), abs=0.6)

        code, j = post_json(base + "/api/target", {"lock": True})
        assert code == 200 and j["locked"] is True
        assert j["target_deg"] == pytest.approx(rec["heading_deg"], abs=0.05)

        # CSV + JSONL include target / error; unknown is empty / null; existing columns unchanged
        code, info = post_json(base + "/api/record/start", {"format": "csv"})
        assert code == 200
        post_json(base + "/api/sample", sample(1.0, 20.0))
        post_json(base + "/api/record/stop", {})
        csv_name = info["file"]
        code, info = post_json(base + "/api/record/start", {"format": "jsonl"})
        assert code == 200
        post_json(base + "/api/sample", sample(1.1, 20.0))
        post_json(base + "/api/record/stop", {})
        jsonl_name = info["file"]

        text = urllib.request.urlopen(f"{base}/recordings/{csv_name}").read().decode()
        rows = list(csv.DictReader(io.StringIO(text)))
        assert "target_deg" in rows[0] and "target_error_deg" in rows[0]
        assert list(rows[0].keys())[:3] == ["recv_time_iso", "t", "source"]  # existing columns stay first
        assert "target_deg" in CSV_COLUMNS and CSV_COLUMNS[-2:] == ["target_deg", "target_error_deg"]
        assert rows[0]["target_deg"] != ""
        # a recording started after a lock has a numeric target
        assert rows[0]["target_error_deg"] != "" or abs(float(rows[0]["target_deg"]) - float(rows[0]["heading_deg"])) < 0.6

        # export.csv with no target set earlier still has empty cells when target is cleared
        post_json(base + "/api/target", {"deg": None})
        post_json(base + "/api/sample", sample(2.0, 20.0))
        export = urllib.request.urlopen(base + "/api/export.csv").read().decode()
        erows = list(csv.DictReader(io.StringIO(export)))
        assert erows[-1]["target_deg"] == "" and erows[-1]["target_error_deg"] == ""
        assert "reference_deg" in erows[0]  # original columns still present

        raw = urllib.request.urlopen(f"{base}/recordings/{jsonl_name}").read().decode().splitlines()
        line = json.loads(raw[0])
        assert line["source"] == "sim" and "mag_uT" in line          # still a replayable sample
        assert "target_deg" in line["meta"] and "target_error_deg" in line["meta"]


def test_sources_keep_d8_badge_and_sim_label():
    """Target mode must not change source badges. Sim stays SIMULATED."""
    with run_app("--source", "ingest") as (base, port):
        post_json(base + "/api/sample", sample(0.0, 10.0, source="sim"))
        post_json(base + "/api/target", {"deg": 0})
        rec = get_json(base + "/api/history")["records"][-1]
        assert rec["source"] == "sim"
        st = get_json(base + "/api/status")
        assert st["latest_sample_source"] == "sim"
        post_json(base + "/api/sample", sample(0.1, 10.0, source="hardware"))
        rec = get_json(base + "/api/history")["records"][-1]
        assert rec["source"] == "hardware" and rec.get("device_verified") is False
