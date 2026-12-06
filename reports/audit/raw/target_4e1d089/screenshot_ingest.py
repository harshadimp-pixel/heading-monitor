from __future__ import annotations
import json, os, sys, time, threading
from pathlib import Path
CL = "/workspace/audit/target_4e1d089/clone"
OUT = Path("/workspace/audit/target_4e1d089/out")
sys.path.insert(0, CL); os.chdir(CL)
from app.tests._helpers import run_app, get_json, post_json, sample
from app.tests._cdp import HeadlessPage

with run_app("--source", "ingest", "--stale", "60") as (base, port):
    assert port != 8080
    stop = threading.Event()
    def feeder():
        t = 0.0
        while not stop.is_set():
            post_json(base + "/api/sample", sample(t, 35.3, source="sim"))
            t += 0.2
            stop.wait(0.2)
    th = threading.Thread(target=feeder, daemon=True)
    th.start()
    time.sleep(1.0)
    post_json(base + "/api/target", {"deg": 4.1})
    st = get_json(base + "/api/status")
    print("API", {k: st[k] for k in st if k.startswith("target") or k in ("latest_sample_source",)})
    shot = str(OUT / "t6_target_heading_ingest_35p3_target_4p1.png")
    with HeadlessPage(base + "/", width=1440, height=1713) as page:
        page.wait_for("(() => { const e = document.getElementById('targetInstruction'); return e && e.textContent.indexOf('LEFT') >= 0 ? true : null; })()", timeout=20)
        texts = page.texts(["sourceBadge", "targetInstruction", "targetErrorValue", "targetHeadingValue", "headingValue"])
        probe = page.eval("window.__hmProbe && window.__hmProbe()")
        lock_on = page.eval("!document.getElementById('targetLock').disabled")
        tgt_input = page.eval("document.getElementById('targetNumber') && document.getElementById('targetNumber').value")
        page.screenshot(shot)
        out = dict(texts=texts, lock=lock_on, input=tgt_input, bytes=Path(shot).stat().st_size, port=port,
                   probe={k: probe[k] for k in probe if isinstance(probe, dict) and ("target" in k.lower() or k in ("sourceBadge",))})
        print(json.dumps(out, default=str))
        assert texts.get("sourceBadge") == "SIMULATED"
        assert "LEFT" in texts.get("targetInstruction", "")
        (OUT / "screenshot_ingest.json").write_text(json.dumps(out, indent=2, default=str))
    stop.set()
print("OK")
