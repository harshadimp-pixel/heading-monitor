"""python -m app --source sim[:scenario] | replay:<file> | serial:<port> | dronecan:<iface> | ingest"""
from __future__ import annotations

import argparse
import logging
import signal
import sys

from .hub import Hub
from .server import serve
from .sources import make_source
from .target_heading import DEFAULT_CONFIG_PATH, load_config as load_target_config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app", description="Virtual heading monitor web UI (T5)")
    ap.add_argument("--source", default="sim",
                    help="sim[:scenario] | replay:<file.jsonl> | serial:<port> | "
                         "dronecan:<iface>[,bitrate=1000000][,node=125] | ingest (default: sim)")
    ap.add_argument("--host", default="127.0.0.1",
                    help="bind address (default 127.0.0.1 = this computer only). Use --host 0.0.0.0 so a phone "
                         "on the same trusted Wi-Fi/hotspot can open http://<computer-ip>:8080 (no login; see BIKE_TEST.md)")
    ap.add_argument("--port", type=int, default=8080, help="TCP port (default 8080; 0 = OS-assigned ephemeral port)")
    ap.add_argument("--rate", type=float, default=20.0, help="sim sample rate in Hz (default 20)")
    ap.add_argument("--seed", type=int, default=None, help="sim seed")
    ap.add_argument("--sim-duration", type=float, default=86400.0,
                    help="run length passed to `python -m sim --duration` (default 86400 s). Scenario profiles such as "
                         "motor_interference are scaled to this length; when it ends the data goes stale")
    ap.add_argument("--baud", type=int, default=115200, help="serial baud for firmware_bridge")
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed factor")
    ap.add_argument("--loop", action="store_true", help="loop replay file")
    ap.add_argument("--declination", type=float, default=None,
                    help="magnetic declination in deg (east +). Omit for 0 (magnetic headings), "
                         "or, with a dronecan source, the value in --dronecan-config "
                         "(Pune WMM-2025 default -0.14).")
    ap.add_argument("--dronecan-config", default=None,
                    help="JSON file with DroneCAN hard-iron offsets, declination and field-norm "
                         "range (default: config/dronecan_mag.json)")
    ap.add_argument("--dronecan-calibrate-s", type=float, default=None,
                    help="with --source dronecan:... : collect min/max for this many seconds, "
                         "save hard-iron offsets to the config file, and exit (no UI)")
    ap.add_argument("--stale", type=float, default=2.0,
                    help="seconds without samples before values show Unknown/STALE (default 2)")
    ap.add_argument("--calibration", default=None, help="calibration JSON file to load at start")
    ap.add_argument("--verified-devices", default=None,
                    help="allowlist of verified device UIDs (D8; default config/verified_devices.json, ships empty; "
                         "missing or malformed = empty). Only serial samples whose meta.device_identity.uid is listed "
                         "show the badge ALLOWLISTED DEVICE (identity not authenticated)")
    ap.add_argument("--target-config", default=DEFAULT_CONFIG_PATH,
                    help="JSON file with go-to-direction thresholds (default: config/target_heading.json)")
    ap.add_argument("--target-green", type=float, default=None,
                    help="override: |error| ≤ this many degrees is the green band (config default 5)")
    ap.add_argument("--target-yellow", type=float, default=None,
                    help="override: |error| ≤ this many degrees is the yellow band (config default 15)")
    ap.add_argument("--target-hysteresis", type=float, default=None,
                    help="override: extra degrees of hold before a colour/instruction band changes")
    ap.add_argument("--target-quality-min", type=float, default=None,
                    help="override: heading_core quality below this shows 'direction unreliable' (config default 0.3)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    if a.verified_devices is None:
        from .provenance import DEFAULT_ALLOWLIST
        a.verified_devices = DEFAULT_ALLOWLIST     # one file for the hub AND the bridge (D8)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from .dronecan_mag import (
        DEFAULT_CONFIG_PATH as DRONECAN_CFG, DroneCANUnavailable,
        load_config as load_dc_cfg, make_core_config, is_core_calibrated,
    )
    if a.dronecan_config is None:
        a.dronecan_config = DRONECAN_CFG
    decl = a.declination
    dc_cfg = None
    core_cfg = None
    if a.source.startswith("dronecan:"):
        dc_cfg = load_dc_cfg(a.dronecan_config)
        if decl is None:
            decl = float(dc_cfg.get("declination_deg") or 0.0)
        core_cfg = make_core_config(dc_cfg)
    elif decl is None:
        decl = 0.0

    target_cfg = load_target_config(a.target_config, overrides={
        "green_deg": a.target_green, "yellow_deg": a.target_yellow,
        "hysteresis_deg": a.target_hysteresis, "quality_min": a.target_quality_min,
    })
    hub = Hub(a.source, declination_deg=decl, stale_after_s=a.stale,
              verified_devices_path=a.verified_devices, target_config=target_cfg,
              core_config=core_cfg, dc_cfg=dc_cfg)
    if dc_cfg and is_core_calibrated(dc_cfg):
        hub.apply_dronecan_hardiron_calibrated(dc_cfg)
    if a.calibration:
        import json
        with open(a.calibration) as f:
            hub.load_calibration(doc=json.load(f))
    try:
        src = make_source(a.source, hub.source_emit, hub.on_source_status, rate=a.rate, seed=a.seed,
                          baud=a.baud, speed=a.speed, loop=a.loop,
                          sim_duration=a.sim_duration, verified_devices=a.verified_devices,
                          dronecan_config=a.dronecan_config)
    except (ValueError, DroneCANUnavailable) as e:
        ap.error(str(e))
    hub.active_source = src

    if a.dronecan_calibrate_s is not None:
        if not a.source.startswith("dronecan:"):
            ap.error("--dronecan-calibrate-s requires --source dronecan:<iface>...")
        if a.dronecan_calibrate_s <= 0:
            ap.error("--dronecan-calibrate-s must be a positive number of seconds")
        _run_dronecan_calibrate(src, a.dronecan_calibrate_s)
        return

    httpd = serve(hub, a.host, a.port)
    src.start()
    port = httpd.server_address[1]  # actual port (OS-assigned when --port 0)
    logging.info("Heading monitor UI on http://%s:%d  (source %s)", a.host, port, a.source)
    signal.signal(signal.SIGTERM, lambda *_: (src.stop(), sys.exit(0)))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        src.stop()
        httpd.server_close()
        if hub.recorder:
            hub.stop_recording()

def _run_dronecan_calibrate(src, seconds: float) -> None:
    """Collect min/max for `seconds`, write hard-iron offsets, then stop. No UI."""
    import sys
    import time
    log = logging.getLogger("app")
    src.start_minmax_cal()
    src.start()
    log.info("Rotate-360 calibration: turn the (level) sensor through a full yaw for %.1f s", seconds)
    try:
        time.sleep(seconds)
        snap = src.save_minmax_cal()
    except Exception as e:
        src.stop()
        logging.getLogger("app").error("calibration failed: %s", e)
        sys.exit(2)
    src.stop()
    offs = snap.get("offsets_uT")
    print(f"saved hard-iron offsets (uT) to {snap.get('saved')}: {offs}  (n={snap.get('n')})")



if __name__ == "__main__":
    main()
