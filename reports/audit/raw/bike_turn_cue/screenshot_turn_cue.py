import sys, time, json, threading
from pathlib import Path
sys.path.insert(0, "/workspace/wt_dronecan")
from app.tests._cdp import HeadlessPage
from app.tests._helpers import post_json, get_json, run_app
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
res = {}
def shot(page, name, w, h, mobile):
    if mobile:
        page.ws.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=2, mobile=True)
    else:
        page.ws.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
    time.sleep(0.5)
    page.eval("window.scrollTo(0,0)")
    page.screenshot(str(OUT / name))
cases = [
  ("left", ["--source", "sim:static"], 22),
  ("right", ["--source", "sim:static"], 55),
  ("ok", ["--source", "sim:static"], 30),
  ("unreliable", ["--source", "sim:static", "--target-quality-min", "0.99"], 55),
]
for name, args, target in cases:
    with run_app(*args, "--stale", "60") as (base, port):
        time.sleep(1.0)
        post_json(base + "/api/target", {"deg": target})
        time.sleep(0.5)
        st = get_json(base + "/api/status")
        with HeadlessPage(base + "/", width=390, height=844) as page:
            page.wait_for("window.__hmProbe && window.__hmProbe().connected")
            time.sleep(1.5)
            probe = page.eval("window.__hmProbe()")
            texts = page.texts(["sourceBadge", "targetInstruction", "turnDeg", "turnWord", "turnSub", "targetHeadingValue"])
            shot(page, f"phone_{name}_390x844.png", 390, 844, True)
            if name == "right":
                shot(page, "desktop_right_1440x1000.png", 1440, 1000, False)
            res[name] = {"target": target, "api_instruction": st.get("target_instruction"), "api_band": st.get("target_band"),
                         "api_error": st.get("target_error_deg"), "probe": {k: probe[k] for k in ("turnCue","turnDeg","turnWord")}, "texts": texts}
            print(name, json.dumps(res[name], ensure_ascii=False))
(OUT / "turn_cue_dom.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
