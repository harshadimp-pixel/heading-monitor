#!/usr/bin/env python3
"""Independent [HARDWARE LOG] check of MAG0 / COMPASS_DEV_ID in log1_00000009.bin.

FC-logged DataFlash. This is not the heading-monitor app reading a sensor,
and is not hardware verification of the app.
"""
from __future__ import annotations

import json
import math
import os
from collections import defaultdict
from pathlib import Path

OUT = Path("/workspace/audit/dronecan_1f12a1d/out")
OUT.mkdir(parents=True, exist_ok=True)
BIN = Path("/workspace/flightlog/log1_00000009.bin")

# Official AP_HAL::Device 24-bit layout (AP_HAL/Device.h DeviceId union):
# bits 0-2  bus_type (3), bits 3-7 bus (5), bits 8-15 address (8), bits 16-23 devtype (8).
BUS_TYPE = {
    0: "UNKNOWN",
    1: "I2C",
    2: "SPI",
    3: "UAVCAN",  # DroneCAN
    4: "SITL",
    5: "MSP",
    6: "SERIAL",
    7: "WSPI",
}

def decode_devid(raw: int) -> dict:
    raw = int(raw)
    bus_type = raw & 0x7
    bus = (raw >> 3) & 0x1F
    address = (raw >> 8) & 0xFF
    devtype = (raw >> 16) & 0xFF
    return {
        "raw": raw,
        "hex": hex(raw),
        "bus_type_id": bus_type,
        "bus_type": BUS_TYPE.get(bus_type, f"UNKNOWN_{bus_type}"),
        "bus": bus,
        "address": address,
        "devtype": devtype,
        "devtype_hex": f"0x{devtype:x}",
        "is_uavcan_dronecan": bus_type == 3,
    }

from pymavlink import mavutil

mlog = mavutil.mavlink_connection(str(BIN), dialect="ardupilotmega")

params = {}
mag = defaultdict(list)  # instance -> list of (t, x, y, z)
# also CURR / BAT if present for idle selection
curr = []
ctun = []
armed_times = []
mode_times = []

types_seen = set()
n = 0
while True:
    ev = mlog.recv_match(blocking=False)
    if ev is None:
        break
    n += 1
    typ = ev.get_type()
    types_seen.add(typ)
    if typ == "BAD_DATA" or typ == "FMT":
        continue
    t = getattr(ev, "_timestamp", None)
    if typ == "PARM":
        name = getattr(ev, "Name", None)
        val = getattr(ev, "Value", None)
        if name:
            params[name] = val
    elif typ in ("MAG", "MAG2", "MAG3"):
        inst = 0 if typ == "MAG" else (1 if typ == "MAG2" else 2)
        # Some logs use MAG.I for instance
        if hasattr(ev, "I"):
            inst = int(ev.I)
        x, y, z = getattr(ev, "MagX", None), getattr(ev, "MagY", None), getattr(ev, "MagZ", None)
        if x is None:
            continue
        mag[inst].append((t, float(x), float(y), float(z)))
    elif typ in ("CURR", "BAT", "BAT2"):
        # Curr in AMP, Volt
        c = getattr(ev, "Curr", None)
        if c is None:
            c = getattr(ev, "CTot", None)
        if c is not None and t is not None:
            curr.append((t, typ, float(c)))
    elif typ == "STAT":
        armed = getattr(ev, "Armed", None) or getattr(ev, "isArmed", None)
        if armed is not None and t is not None:
            armed_times.append((t, int(armed)))
    elif typ == "MODE":
        mode_times.append((t, getattr(ev, "Mode", None), getattr(ev, "ModeNum", None)))

def norms(rows):
    return [math.sqrt(x*x + y*y + z*z) for _, x, y, z in rows]

def stats(vals):
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = s[n//2] if n % 2 else 0.5*(s[n//2-1] + s[n//2])
    mean = sum(s)/n
    var = sum((v-mean)**2 for v in s)/n
    return {
        "n": n,
        "min": s[0],
        "max": s[-1],
        "mean": mean,
        "median": mid,
        "stdev": math.sqrt(var),
        "p05": s[int(0.05*(n-1))],
        "p95": s[int(0.95*(n-1))],
    }

# idle window: first 30 s of MAG0 if timestamps exist, else first 500 samples
out = {
    "file": str(BIN),
    "size_bytes": BIN.stat().st_size,
    "messages_read": n,
    "mag_instances": {str(k): len(v) for k, v in mag.items()},
    "params_of_interest": {},
}

interest = [
    "COMPASS_DEV_ID", "COMPASS_DEV_ID2", "COMPASS_DEV_ID3",
    "COMPASS_DEV_ID4", "COMPASS_PRIO_ID", "COMPASS_PRIO1_ID", "COMPASS_PRIO2_ID",
    "COMPASS_USE", "COMPASS_USE2", "COMPASS_USE3",
    "COMPASS_EXTERNAL", "COMPASS_EXTERN2", "COMPASS_EXTERN3",
    "COMPASS_ORIENT", "COMPASS_ORIENT2",
]
for k in interest:
    if k in params:
        val = params[k]
        rec = {"value": val}
        if "DEV_ID" in k or "PRIO" in k:
            try:
                rec["decoded"] = decode_devid(int(val))
            except Exception as e:
                rec["decode_error"] = str(e)
        out["params_of_interest"][k] = rec
    else:
        out["params_of_interest"][k] = None

# Also grab any COMPASS_* that mentions USE or DEV
out["all_compass_use_and_dev"] = {k: params[k] for k in sorted(params) if k.startswith("COMPASS_") and ("USE" in k or "DEV_ID" in k or "PRIO" in k)}

devid = params.get("COMPASS_DEV_ID")
out["compass_dev_id_97539_match"] = (devid is not None and int(devid) == 97539)
out["dev_id_decode"] = decode_devid(int(devid)) if devid is not None else None

use1 = params.get("COMPASS_USE")
use2 = params.get("COMPASS_USE2")
use3 = params.get("COMPASS_USE3")
out["only_compass_in_use"] = {
    "COMPASS_USE": use1,
    "COMPASS_USE2": use2,
    "COMPASS_USE3": use3,
    "use2_disabled": (use2 is None) or (float(use2) == 0),
    "use3_disabled": (use3 is None) or (float(use3) == 0),
    "use_primary": (use1 is None) or (float(use1) != 0),
}

# MAG0 stats
rows0 = mag.get(0, [])
# If MAG messages use instance field and all went to other keys, merge typ MAG
out["mag0_count"] = len(rows0)
if rows0:
    t0 = rows0[0][0]
    t1 = rows0[-1][0]
    out["mag0_time_span_s"] = None if t0 is None or t1 is None else (t1 - t0)
    alln = norms(rows0)
    out["mag0_all"] = stats(alln)
    # first 20 seconds
    if t0 is not None:
        first20 = [r for r in rows0 if r[0] is not None and r[0] <= t0 + 20]
        first30 = [r for r in rows0 if r[0] is not None and r[0] <= t0 + 30]
        out["mag0_first20s"] = {**stats(norms(first20)), "n_samples": len(first20)}
        out["mag0_first30s"] = {**stats(norms(first30)), "n_samples": len(first30)}
        # last 20s
        last20 = [r for r in rows0 if r[0] is not None and r[0] >= t1 - 20]
        out["mag0_last20s"] = {**stats(norms(last20)), "n_samples": len(last20)}
    else:
        out["mag0_first500"] = stats(norms(rows0[:500]))
    # If current available, low-current window (below 20th percentile or < 1 A)
    if curr:
        cs = [c for _, _, c in curr]
        # align: for each MAG0 sample, nearest current? expensive. Instead time-overlap
        # Use periods where current < 1.0 A if units are amps (ArduPilot CURR.Curr is amps)
        low_t = {round(t, 1) for t, typ, c in curr if c < 1.0}
        # broader: first stretch of curr < 2A
        idle_rows = []
        if t0 is not None:
            # map curr to a step function
            curr_sorted = sorted((t, c) for t, typ, c in curr if t is not None)
            # take MAG samples while a nearby curr is < 1.5 A
            j = 0
            for t, x, y, z in rows0:
                if t is None:
                    continue
                while j + 1 < len(curr_sorted) and curr_sorted[j + 1][0] <= t:
                    j += 1
                if curr_sorted and abs(curr_sorted[j][0] - t) < 1.0 and curr_sorted[j][1] < 1.5:
                    idle_rows.append((t, x, y, z))
        out["current_samples"] = len(curr)
        out["current_stats"] = stats([c for _, _, c in curr])
        if idle_rows:
            out["mag0_low_current"] = {**stats(norms(idle_rows)), "n_samples": len(idle_rows)}
        else:
            out["mag0_low_current"] = None

# Compare to WMM F
F_mG = 434.51
out["wmm_F_mG"] = F_mG
for key in ("mag0_all", "mag0_first20s", "mag0_first30s", "mag0_low_current"):
    block = out.get(key)
    if not block or "median" not in block:
        continue
    # MAG units in DataFlash are milligauss
    out[key]["median_minus_WMM_F_mG"] = block["median"] - F_mG
    out[key]["mean_minus_WMM_F_mG"] = block["mean"] - F_mG

out["units_note"] = (
    "ArduPilot DataFlash MAG.MagX/Y/Z are in milligauss (mG). "
    "WMM-2025 F at Pune is 43451 nT = 434.51 mG. "
    "This is FC-logged MAG0, not the heading-monitor app."
)

(OUT / "mag0_log.json").write_text(json.dumps(out, indent=2, default=str))
# summary
lines = [
    f"BIN {BIN} size={BIN.stat().st_size} msgs={n}",
    f"COMPASS_DEV_ID={devid} decode={out['dev_id_decode']}",
    f"USE={use1} USE2={use2} USE3={use3}",
    f"other DEV_IDs: " + ", ".join(f"{k}={params.get(k)}" for k in ("COMPASS_DEV_ID2","COMPASS_DEV_ID3")),
    f"MAG instances: {out['mag_instances']}",
]
for key in ("mag0_all", "mag0_first20s", "mag0_first30s", "mag0_low_current"):
    block = out.get(key)
    if not block or "median" not in block:
        lines.append(f"  {key}: {block}")
        continue
    lines.append(
        f"  {key}: n={block.get('n') or block.get('n_samples')} "
        f"median={block['median']:.3f} mean={block['mean']:.3f} "
        f"stdev={block['stdev']:.3f} min={block['min']:.3f} max={block['max']:.3f} "
        f"vs WMM F 434.51: median {block['median']-F_mG:+.3f} mG"
    )
text = "\n".join(lines)
(OUT / "mag0_log_summary.txt").write_text(text + "\n")
print(text)
