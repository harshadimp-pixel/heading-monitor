"""Take comparable headless screenshots; keep samples fresh so heading does not go stale."""
from __future__ import annotations
import json, os, sys, time, threading
from pathlib import Path

CL = "/workspace/audit/target_4e1d089/clone"
OUT = Path("/workspace/audit/target_4e1d089/out")
sys.path.insert(0, CL)
os.chdir(CL)

from app.tests._helpers import run_app, get_json, post_json, sample
from app.tests._cdp import HeadlessPage

results = []

def rec(name, ok, detail):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS" if ok else "FAIL"), name, "—", detail)
    sys.stdout.flush()

# 1) Controlled ingest matching the committed screenshot numbers: heading 35.3, target 4.1
with run_app("--source", "ingest", "--stale", "60") as (base, port):
    assert port != 8080
    def feeder(stop):
        t = 0.0
        while not stop.is_set():
            post_json(base + "/api/sample", sample(t, 35.3, source="sim"))
            t += 0.2
            stop.wait(0.2)
    stop = threading.Event()
    th = threading.Thread(target=feeder, args=(stop,), daemon=True)
    th.start()
    time.sleep(0.8)
    code, j = post_json(base + "/api/target", {"deg": 4.1})
    st = get_json(base + "/api/status")
    print("API status before chrome:", {k: st[k] for k in st if k.startswith("target") or k in ("latest_sample_source",)})
    shot = str(OUT / "t6_target_heading_ingest_35p3_target_4p1.png")
    with HeadlessPage(base + "/", width=1440, height=1713) as page:
        # wait until instruction shows LEFT or any target text
        try:
            page.wait_for("(() => { const e = document.getElementById('targetInstruction'); return e && e.textContent.indexOf('LEFT') >= 0 ? true : null; })()", timeout=20)
        except Exception as e:
            inst = page.eval("document.getElementById('targetInstruction') && document.getElementById('targetInstruction').textContent")
            rec("ingest screenshot wait LEFT", False, f"{e}; inst={inst!r}")
        texts = page.texts(["sourceBadge", "targetInstruction", "targetErrorValue", "targetHeadingValue", "headingValue"])
        probe = page.eval("window.__hmProbe && window.__hmProbe()")
        lock_on = page.eval("!document.getElementById('targetLock').disabled")
        tgt_input = page.eval("document.getElementById('targetNumber') && document.getElementById('targetNumber').value")
        page.screenshot(shot)
        rec("ingest 35.3 / target 4.1 screenshot and DOM",
            texts.get("sourceBadge") == "SIMULATED"
            and "LEFT" in (texts.get("targetInstruction") or "")
            and (texts.get("targetInstruction") or "").startswith("+")
            and Path(shot).stat().st_size > 1000
            and lock_on is True,
            f"texts={texts} probe={probe if not isinstance(probe, dict) else {k:probe[k] for k in probe if 'target' in k.lower() or k in ('sourceBadge',)}} "
            f"lock={lock_on} input={tgt_input!r} bytes={Path(shot).stat().st_size} port={port}")
    stop.set()

# 2) sim:tilted_spin with target 4.1, same scenario as the committed screenshot
with run_app("--source", "sim:tilted_spin", "--stale", "60") as (base, port):
    assert port != 8080
    t0 = time.time()
    heading = None
    while time.time() - t0 < 8:
        hist = get_json(base + "/api/history")
        recs = hist.get("records") or []
        if recs and recs[-1].get("heading_deg") is not None:
            heading = recs[-1]["heading_deg"]
            break
        time.sleep(0.2)
    post_json(base + "/api/target", {"deg": 4.1})
    time.sleep(0.3)
    st = get_json(base + "/api/status")
    shot = str(OUT / "t6_target_heading_sim_tilted_spin_target_4p1.png")
    with HeadlessPage(base + "/", width=1440, height=1713) as page:
        page.wait_for("(() => { const e = document.getElementById('sourceBadge'); return e && e.textContent.indexOf('SIMUL') >= 0 ? true : null; })()", timeout=20)
        # wait until a target instruction is not 'unknown' (heading is live)
        try:
            page.wait_for("(() => { const e = document.getElementById('targetInstruction'); return e && e.textContent && e.textContent !== 'unknown' ? true : null; })()", timeout=15)
        except Exception as e:
            print("wait inst:", e)
        texts = page.texts(["sourceBadge", "targetInstruction", "targetErrorValue", "targetHeadingValue", "headingValue"])
        probe = page.eval("window.__hmProbe && window.__hmProbe()")
        page.screenshot(shot)
        rec("sim:tilted_spin target 4.1 screenshot",
            texts.get("sourceBadge") == "SIMULATED" and Path(shot).stat().st_size > 1000
            and (texts.get("targetInstruction") or "unknown") != "unknown",
            f"texts={texts} api_inst={st.get('target_instruction')!r} api_err={st.get('target_error_deg')} "
            f"heading_when_set={heading} bytes={Path(shot).stat().st_size} port={port}")

(OUT / "screenshot_dom.json").write_text(json.dumps(results, indent=2, default=str))
fails = [r for r in results if not r["ok"]]
print("SUMMARY", f"{len(results)-len(fails)}/{len(results)} passed")
sys.exit(1 if fails else 0)
