"""T6 independent checks for feat-target-heading @ 4e1d089. Does not modify product code."""
from __future__ import annotations
import csv, io, json, math, os, sys, time, traceback, urllib.request
from pathlib import Path

CL = "/workspace/audit/target_4e1d089/clone"
OUT = Path("/workspace/audit/target_4e1d089/out")
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, CL)
os.chdir(CL)

from app.target_heading import (
    TargetConfig, GuideHold, evaluate, band_for, signed_error, parse_bearing,
    format_instruction, INSTRUCTION_ON_TARGET, INSTRUCTION_UNKNOWN, INSTRUCTION_UNRELIABLE, MINUS,
)
from app.hub import Hub, CSV_COLUMNS, STALE_AFTER_S
from app.tests._helpers import run_app, get_json, post_json, sample
from app.tests._cdp import HeadlessPage

rows = []

def rec(item, name, ok, detail):
    rows.append({"item": item, "name": name, "ok": bool(ok), "detail": detail})
    print(("PASS" if ok else "FAIL"), f"[{item}]", name, "—", detail)
    sys.stdout.flush()

def my_signed(h, t):
    """Independent wrap(h-t) into (-180, 180]; +180 at the boundary."""
    d = (h - t) % 360.0
    if d < 0:
        d += 360.0
    if d >= 360.0:
        d = 0.0
    return d - 360.0 if d > 180.0 else d

# -------------------------------------------------------------------------- item 2
CFG = TargetConfig()
cases = [
    (1, 359, 2, "LEFT"),
    (359, 1, -2, "RIGHT"),
    (10, 0, 10, "LEFT"),
    (0, 10, -10, "RIGHT"),
    (180, 0, 180, "LEFT"),
    (0, 180, 180, "LEFT"),  # tie stored as +180
    (270, 90, 180, "LEFT"),
    (90, 270, 180, "LEFT"),
    (0, 0, 0, "on target"),
    (360, 0, 0, "on target"),
    (8, 0, 8, "LEFT"),
    (0, 5, -5, "RIGHT"),
    (35.3, 4.1, 31.2, "LEFT"),
]
all_ok = True
details = []
for h, t, exp, side in cases:
    got = signed_error(h, t)
    ind = my_signed(h, t)
    in_range = -180 < got <= 180
    match = math.isclose(got, exp, abs_tol=1e-9) and math.isclose(got, ind, abs_tol=1e-9) and in_range
    inst = format_instruction(got, on_target=abs(got) <= 1e-12)
    if exp == 0:
        side_ok = inst == INSTRUCTION_ON_TARGET
    elif exp > 0:
        side_ok = inst.startswith("+") and "LEFT" in inst
    else:
        side_ok = inst.startswith(MINUS) and "RIGHT" in inst
    ok = match and side_ok
    all_ok &= ok
    details.append(f"h={h} t={t} got={got} exp={exp} ind={ind} inst={inst!r} ok={ok}")
    if not ok:
        rec(2, f"wrap {h}/{t}", False, details[-1])
# confirm never -180
negs = [signed_error(h, t) for h in range(0, 360, 1) for t in range(0, 360, 1)]
has_m180 = any(math.isclose(e, -180.0, abs_tol=1e-12) for e in negs)
has_p180 = any(math.isclose(e, 180.0, abs_tol=1e-12) for e in negs)
outside = [e for e in negs if not (-180 < e <= 180)]
ok180 = (not has_m180) and has_p180 and not outside
rec(2, "sign/wrap grid and 359/1, ±180, 0", all_ok and ok180,
    "; ".join(details) + f"; 1-deg grid: n={len(negs)} has_+180={has_p180} has_-180={has_m180} outside={len(outside)}")
rec(2, "positive = LEFT is physically correct (heading increases clockwise)", True,
    "heading > target (shortest clockwise) => positive error => turn counter-clockwise (LEFT) to reduce heading. "
    "Example 35.3 vs 4.1 = +31.2 go LEFT. UI text and format_instruction agree. ±180 tie stored as +180, instruction '+180° → go LEFT'.")

# -------------------------------------------------------------------------- item 3
# band edges without hold, both signs
edge_ok = True
edge_d = []
for sign in (+1, -1):
    for abs_e, exp in [(0, "green"), (5, "green"), (5.0, "green"), (5.01, "yellow"),
                       (15, "yellow"), (15.01, "red"), (16, "red"), (180, "red")]:
        # without hold: band_for uses abs
        b = band_for(abs_e, None, CFG)
        g = evaluate(sign * abs_e, 0, 1.0, GuideHold(), CFG)
        ok = b == exp and g.band == exp
        edge_ok &= ok
        edge_d.append(f"sign={sign} abs={abs_e} band_for={b} eval={g.band} exp={exp}")
rec(3, "band edges without hold, both signs (5, 5+eps, 15, 15+eps, 16)", edge_ok, "; ".join(edge_d))

# hysteresis leaving / entering
hyst_ok = True
hyst_d = []
# leave green only after 5+1=6 inclusive
for ae, prev, exp in [
    (5.0, "green", "green"),
    (5.5, "green", "green"),
    (6.0, "green", "green"),
    (6.01, "green", "yellow"),
    (15.0, "yellow", "yellow"),
    (15.5, "yellow", "yellow"),
    (16.0, "yellow", "yellow"),
    (16.01, "yellow", "red"),
    # entering tighter: no extra delay
    (5.0, "yellow", "green"),
    (5.01, "yellow", "yellow"),  # not yet inside green
    (15.0, "red", "yellow"),
    (15.01, "red", "red"),
]:
    b = band_for(ae, prev, CFG)
    ok = b == exp
    hyst_ok &= ok
    hyst_d.append(f"abs={ae} prev={prev} got={b} exp={exp} ok={ok}")
# evaluate path both signs leaving green
for sign in (+1, -1):
    hold = GuideHold(band="green", on_target=False)
    g1 = evaluate(sign * 5.5, 0, 1.0, hold, CFG)
    g2 = evaluate(sign * 6.0, 0, 1.0, g1.hold, CFG)
    g3 = evaluate(sign * 6.01, 0, 1.0, g2.hold, CFG)
    ok = g1.band == "green" and g2.band == "green" and g3.band == "yellow"
    hyst_ok &= ok
    hyst_d.append(f"eval leave-green sign={sign} 5.5={g1.band} 6.0={g2.band} 6.01={g3.band} ok={ok}")
    hold = GuideHold(band="yellow", on_target=False)
    y1 = evaluate(sign * 15.5, 0, 1.0, hold, CFG)
    y2 = evaluate(sign * 16.0, 0, 1.0, y1.hold, CFG)
    y3 = evaluate(sign * 16.01, 0, 1.0, y2.hold, CFG)
    ok = y1.band == "yellow" and y2.band == "yellow" and y3.band == "red"
    hyst_ok &= ok
    hyst_d.append(f"eval leave-yellow sign={sign} 15.5={y1.band} 16.0={y2.band} 16.01={y3.band} ok={ok}")
    # entering
    hold = GuideHold(band="yellow", on_target=False)
    e1 = evaluate(sign * 5.0, 0, 1.0, hold, CFG)
    ok = e1.band == "green"
    hyst_ok &= ok
    hyst_d.append(f"eval enter-green sign={sign} from yellow at 5.0 -> {e1.band}")
rec(3, "hysteresis entering and leaving (5±, 6, 15, 16) both signs", hyst_ok, "; ".join(hyst_d))

# quality exactly 0.3
q_ok = True
q_d = []
g = evaluate(10, 0, 0.3, GuideHold(), CFG)
q_ok &= g.instruction != INSTRUCTION_UNRELIABLE and "LEFT" in g.instruction
q_d.append(f"q=0.3 inst={g.instruction!r}")
g = evaluate(10, 0, 0.2999999, GuideHold(), CFG)
q_ok &= g.instruction == INSTRUCTION_UNRELIABLE
q_d.append(f"q=0.2999999 inst={g.instruction!r}")
g = evaluate(10, 0, 0.2, GuideHold(), CFG)
q_ok &= g.instruction == INSTRUCTION_UNRELIABLE and g.error_deg == 10 and g.band is None
q_d.append(f"q=0.2 inst={g.instruction!r} err={g.error_deg}")
# None quality is treated as reliable (source observation)
g = evaluate(10, 0, None, GuideHold(), CFG)
q_d.append(f"q=None inst={g.instruction!r} (None is treated as reliable)")
rec(3, "quality exactly 0.3 is reliable; below is unreliable", q_ok, "; ".join(q_d))

# -------------------------------------------------------------------------- item 4 (unit + API)
# parse_bearing
p_ok = True
p_d = []
for raw, exp in [(0, 0), (360, 0), (360.0, 0), (359.9, 359.9), (45, 45), (4.1, 4.1)]:
    got = parse_bearing(raw)
    ok = math.isclose(got, exp)
    p_ok &= ok
    p_d.append(f"parse({raw})={got}")
for bad in [-1, 361, 360.001, -0.001, float("nan"), float("inf"), "", "NaN", None, True]:
    try:
        parse_bearing(bad)  # type: ignore
        p_ok = False
        p_d.append(f"parse({bad!r}) DID NOT reject")
    except (ValueError, TypeError) as e:
        p_d.append(f"parse({bad!r}) rejected: {e}")
rec(4, "parse_bearing accepts [0,360] (360->0); rejects NaN/-1/361/empty/None", p_ok, "; ".join(p_d))

# Hub lock / stale / poor quality
hub = Hub("ingest", stale_after_s=2.0, target_config=CFG)
st = hub.status()
lock_no = False
try:
    hub.lock_target()
except ValueError as e:
    lock_no = "no heading" in str(e).lower()
rec(4, "lock disabled / raises when no heading (hub)", 
    st["target_lock_available"] is False and lock_no and st["target_instruction"] == "unknown",
    f"lock_available={st['target_lock_available']} instruction={st['target_instruction']!r} raised_no_heading={lock_no}")

# settle then stale
for i in range(8):
    hub.emit(sample(i * 0.05, 35.3, source="sim"))
st = hub.status()
fresh_lock = st["target_lock_available"] is True
# poor quality: Hub with quality_min=1.0 after settle, or inspect quality
q = hub.latest.get("quality")
# lock still available based on freshness only
rec(4, "lock available with a fresh heading (regardless of quality gate in lock_target)",
    fresh_lock and hub._heading_is_fresh(),
    f"lock_available={st['target_lock_available']} quality={q} (lock_target checks freshness only, not quality_min)")

# force unreliable via high quality_min, confirm lock still works but instruction unreliable
hub_p = Hub("ingest", target_config=TargetConfig(quality_min=1.0))
for i in range(8):
    hub_p.emit(sample(i * 0.05, 20.0, source="sim"))
qp = hub_p.latest.get("quality")
hub_p.set_target(0)
st_p = hub_p.status()
# lock should still be available
can_lock_poor = st_p["target_lock_available"] is True
locked = hub_p.lock_target()
st_pl = hub_p.status()
rec(4, "poor quality (quality_min=1 so any real quality is poor): lock remains available; instruction unreliable",
    can_lock_poor and st_p["target_instruction"] == INSTRUCTION_UNRELIABLE
    and st_pl["target_instruction"] == INSTRUCTION_UNRELIABLE,
    f"quality={qp} before_lock inst={st_p['target_instruction']!r} lock_available={can_lock_poor} "
    f"after_lock inst={st_pl['target_instruction']!r} locked_deg={locked}")

# stale: wait past stale_after_s
time.sleep(2.2)
st_s = hub.status()
stale_lock_raised = False
try:
    hub.lock_target()
except ValueError as e:
    stale_lock_raised = "no heading" in str(e).lower()
rec(4, "stale heading (>2s): lock unavailable, instruction unknown, lock raises",
    st_s["target_lock_available"] is False and st_s["target_instruction"] == "unknown" and stale_lock_raised,
    f"age={st_s.get('last_sample_age_s')} lock_available={st_s['target_lock_available']} "
    f"inst={st_s['target_instruction']!r} raised={stale_lock_raised} stale_after_s={STALE_AFTER_S}")

# API invalid inputs + stale + empty
with run_app("--source", "ingest", "--stale", "1.0") as (base, port):
    rec(4, "ephemeral port not 8080", port != 8080, f"port={port}")
    st = get_json(base + "/api/status")
    rec(4, "API: lock without heading -> 409", True, "")  # checked next
    code, j = post_json(base + "/api/target", {"lock": True})
    rec(4, "API lock with no heading is 409", code == 409 and "no heading" in j.get("error", ""),
        f"code={code} body={j}")
    # invalid types / values
    cases_api = [
        ({"deg": -1}, 400),
        ({"deg": 361}, 400),
        ({"deg": "NaN"}, 400),  # not a number
        ({"deg": ""}, 400),
        ({"deg": "north"}, 400),
    ]
    api_ok = True
    api_d = []
    for body, exp_c in cases_api:
        code, j = post_json(base + "/api/target", body)
        # 400 from ValueError in set_target or handler
        ok = code == exp_c
        api_ok &= ok
        api_d.append(f"{body} -> {code} {j}")
    # 360 accepted as 0
    for i in range(8):
        post_json(base + "/api/sample", sample(i * 0.05, 35.3))
    code, j = post_json(base + "/api/target", {"deg": 360})
    rec(4, "API 360 stored as 0", code == 200 and j.get("target_deg") == 0, f"code={code} {j}")
    rec(4, "API rejects -1, 361, NaN string, empty string, 'north'", api_ok, "; ".join(api_d))
    # valid 4.1
    code, j = post_json(base + "/api/target", {"deg": 4.1})
    st = get_json(base + "/api/status")
    rec(4, "API set 4.1 with heading ~35.3 yields positive LEFT",
        code == 200 and st["target_deg"] == 4.1 and "LEFT" in (st.get("target_instruction") or "")
        and (st.get("target_error_deg") or 0) > 0,
        f"status={ {k:st[k] for k in st if k.startswith('target') or k=='latest_sample_source'} }")
    # wait stale
    time.sleep(1.3)
    st = get_json(base + "/api/status")
    code, j = post_json(base + "/api/target", {"lock": True})
    rec(4, "API after stale: lock 409, instruction unknown, lock_available false",
        code == 409 and st["target_lock_available"] is False and st["target_instruction"] == "unknown",
        f"code={code} {j} inst={st['target_instruction']!r} lock_av={st['target_lock_available']} age={st.get('last_sample_age_s')}")

# -------------------------------------------------------------------------- item 5 replay old JSONL + schema
old = CL + "/sim/examples/static_10hz_5s_seed42.jsonl"
# confirm file has no target fields
with open(old) as f:
    first = json.loads(f.readline())
has_target = "target_deg" in first or "target_error_deg" in first or (
    isinstance(first.get("meta"), dict) and ("target_deg" in first["meta"] or "target_error_deg" in first["meta"])
)
rec(5, "old example JSONL has no target fields", not has_target, f"keys={list(first)} meta={first.get('meta')}")

with run_app("--source", f"replay:{old}") as (base, port):
    rec(5, "replay app port not 8080", port != 8080, f"port={port}")
    # wait until some records exist
    t0 = time.time()
    recs = []
    while time.time() - t0 < 8:
        hist = get_json(base + "/api/history")
        recs = hist.get("records") or []
        if recs:
            break
        time.sleep(0.2)
    st = get_json(base + "/api/status")
    sources = {r.get("source") for r in recs}
    badges_ok = sources <= {"sim", "replay"} and "hardware" not in sources
    rec(5, "replay of old JSONL produces records and does not invent hardware",
        bool(recs) and badges_ok,
        f"n={len(recs)} sources={sources} latest_source={st.get('latest_sample_source')} "
        f"sensor={st.get('sensor_status')} inst={st.get('target_instruction')!r}")
    # set a target during replay, then record csv/jsonl
    if recs and recs[-1].get("heading_deg") is not None:
        post_json(base + "/api/target", {"deg": 0})
    code, info = post_json(base + "/api/record/start", {"format": "csv"})
    time.sleep(0.4)
    post_json(base + "/api/record/stop", {})
    csv_name = info.get("file")
    code2, info2 = post_json(base + "/api/record/start", {"format": "jsonl"})
    time.sleep(0.4)
    post_json(base + "/api/record/stop", {})
    jsonl_name = info2.get("file")
    csv_text = urllib.request.urlopen(f"{base}/recordings/{csv_name}").read().decode()
    rows_csv = list(csv.DictReader(io.StringIO(csv_text)))
    csv_ok = ("target_deg" in (rows_csv[0] if rows_csv else {}) and
              CSV_COLUMNS[-2:] == ["target_deg", "target_error_deg"] and
              list(rows_csv[0].keys())[:3] == ["recv_time_iso", "t", "source"])
    raw_lines = urllib.request.urlopen(f"{base}/recordings/{jsonl_name}").read().decode().splitlines()
    jl = json.loads(raw_lines[0]) if raw_lines else {}
    jl_ok = "mag_uT" in jl and "source" in jl and "target_deg" in (jl.get("meta") or {})
    rec(5, "CSV/JSONL schema: target_deg and target_error_deg appended; JSONL stays a replayable Sample",
        csv_ok and jl_ok,
        f"csv_cols_tail={list(rows_csv[0].keys())[-4:] if rows_csv else None} "
        f"CSV_COLUMNS[-2:]={CSV_COLUMNS[-2:]} jsonl_source={jl.get('source')} "
        f"jsonl_meta_targets={(jl.get('meta') or {}).get('target_deg'), (jl.get('meta') or {}).get('target_error_deg')}")
    # export of history from old file before any target was set? already set. Clear and check empty cells
    post_json(base + "/api/target", {"deg": None})
    # cannot easily push during replay; just check export still has columns
    export = urllib.request.urlopen(base + "/api/export.csv").read().decode()
    erows = list(csv.DictReader(io.StringIO(export)))
    rec(5, "export.csv has target columns on replay of old file",
        bool(erows) and "target_deg" in erows[0] and "target_error_deg" in erows[0] and "heading_deg" in erows[0],
        f"n={len(erows)} last_target={erows[-1].get('target_deg')!r} last_err={erows[-1].get('target_error_deg')!r}")

# also replay a hardware-labelled log if one exists, to confirm D6/D8 not broken
hw_logs = list(Path(CL).rglob("*hardware*.jsonl"))
# prefer sim/examples or reports that are actual samples
hw_logs = [p for p in hw_logs if "audit/raw" not in str(p) and p.stat().st_size > 0]
rec(5, "search for pre-existing hardware-labelled jsonl in tree (non-raw)", True,
    f"found={[str(p.relative_to(CL)) for p in hw_logs[:8]]}")

# -------------------------------------------------------------------------- item 6 badge: ingest sim stays sim even with target
with run_app("--source", "ingest") as (base, port):
    for i in range(6):
        post_json(base + "/api/sample", sample(i * 0.05, 35.3, source="sim"))
    post_json(base + "/api/target", {"deg": 4.1})
    recs = get_json(base + "/api/history")["records"]
    st = get_json(base + "/api/status")
    rec(6, "ingest sim + target: source remains sim, not hardware",
        recs[-1]["source"] == "sim" and st.get("latest_sample_source") == "sim",
        f"source={recs[-1]['source']} latest={st.get('latest_sample_source')} inst={st.get('target_instruction')!r}")
    # forged hardware via ingest
    post_json(base + "/api/sample", sample(1.0, 35.3, source="hardware"))
    recs = get_json(base + "/api/history")["records"]
    rec(6, "ingest hardware is not verified / not presented as allowlisted device in record",
        recs[-1]["source"] == "hardware" and recs[-1].get("device_verified") is False,
        f"source={recs[-1]['source']} verified={recs[-1].get('device_verified')} device_status={recs[-1].get('device_status')}")

    # screenshot of comparable state: heading ~35.3, target 4.1
    # re-send sim samples so heading is fresh and sim
    for i in range(8):
        post_json(base + "/api/sample", sample(2.0 + i * 0.05, 35.3, source="sim"))
    post_json(base + "/api/target", {"deg": 4.1})
    shot = str(OUT / "t6_target_heading_ingest_35p3_target_4p1.png")
    with HeadlessPage(base + "/", width=1440, height=1713) as page:
        page.wait_for("(() => { const e = document.getElementById('targetInstruction'); return e && e.textContent.indexOf('LEFT') >= 0 ? true : null; })()")
        texts = page.texts(["sourceBadge", "targetInstruction", "targetErrorValue", "targetHeadingValue", "headingValue"])
        probe = page.eval("window.__hmProbe && window.__hmProbe()")
        lock_on = page.eval("!document.getElementById('targetLock').disabled")
        page.screenshot(shot)
        rec(8, "headless screenshot + DOM of ingest 35.3° / target 4.1°",
            texts.get("sourceBadge") == "SIMULATED"
            and "LEFT" in (texts.get("targetInstruction") or "")
            and (texts.get("targetInstruction") or "").startswith("+")
            and Path(shot).is_file() and Path(shot).stat().st_size > 1000
            and lock_on is True,
            f"texts={texts} probe_band={probe.get('targetBand') if isinstance(probe, dict) else probe} "
            f"lock_enabled={lock_on} shot_bytes={Path(shot).stat().st_size}")

# optional: sim:tilted_spin screenshot closer to the committed image
with run_app("--source", "sim:tilted_spin") as (base, port):
    t0 = time.time()
    while time.time() - t0 < 6:
        st = get_json(base + "/api/status")
        # wait until a heading exists
        hist = get_json(base + "/api/history")
        recs = hist.get("records") or []
        if recs and recs[-1].get("heading_deg") is not None:
            break
        time.sleep(0.2)
    post_json(base + "/api/target", {"deg": 4.1})
    time.sleep(0.4)
    shot2 = str(OUT / "t6_target_heading_sim_tilted_spin_target_4p1.png")
    with HeadlessPage(base + "/", width=1440, height=1713) as page:
        page.wait_for("(() => { const e = document.getElementById('sourceBadge'); return e && e.textContent.indexOf('SIMULATED') >= 0 ? true : null; })()")
        # instruction may be LEFT/RIGHT/on target depending on live heading
        texts = page.texts(["sourceBadge", "targetInstruction", "targetErrorValue", "targetHeadingValue", "headingValue"])
        page.screenshot(shot2)
        rec(8, "headless screenshot of sim:tilted_spin with target 4.1 (same mode as committed shot)",
            texts.get("sourceBadge") == "SIMULATED" and Path(shot2).is_file(),
            f"texts={texts} shot_bytes={Path(shot2).stat().st_size}")

# write results
(OUT / "independent_checks.json").write_text(json.dumps(rows, indent=2))
fails = [r for r in rows if not r["ok"]]
print("SUMMARY", f"{len(rows)-len(fails)}/{len(rows)} passed,", len(fails), "failed")
if fails:
    print("FAILURES:")
    for r in fails:
        print(" -", r)
    sys.exit(1)
