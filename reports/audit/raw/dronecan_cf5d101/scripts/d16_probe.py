"""Empirical D16 probe: missing SLCAN port + filter narrowness. [SIMULATED] / virtual."""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

OUT = Path(os.environ.get("D16_OUT", "/workspace/audit/dronecan_cf5d101/out"))
OUT.mkdir(parents=True, exist_ok=True)
CLONE = Path(os.environ.get("CLONE", "/workspace/audit/dronecan_cf5d101/clone"))
PY = sys.executable


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def filter_narrowness() -> dict:
    sys.path.insert(0, str(CLONE))
    from app.dronecan_source import _QuietAdapterOpenFilter, _install_open_filter, _remove_open_filter

    filt = _install_open_filter()
    captured: list[str] = []

    class Cap(logging.Handler):
        def emit(self, record):
            try:
                captured.append(f"{record.name}|{record.getMessage()}")
            except Exception as e:
                captured.append(f"{record.name}|HANDLER_ERR:{e}")

    cap = Cap()
    cap.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.addHandler(cap)
    old_level = root.level
    root.setLevel(logging.DEBUG)

    # 1) should be dropped: serial + exc_info + "could not open port"
    try:
        raise OSError(2, "No such file or directory")
    except OSError:
        logging.getLogger("serial.serialposix").exception(
            "could not open port /dev/ttyACM_DOES_NOT_EXIST_D16"
        )

    # 2) should be dropped: dronecan + exc_info + "io process failed"
    try:
        raise RuntimeError("io process failed")
    except RuntimeError:
        logging.getLogger("dronecan.driver.slcan").exception("SLCAN io process failed")

    # 3) should PASS THROUGH: serial + exc_info but different message
    try:
        raise OSError(13, "Permission denied")
    except OSError:
        logging.getLogger("serial.serialposix").exception(
            "write failed on /dev/ttyACM0"
        )

    # 4) should PASS THROUGH: app logger with could-not-open + exc_info
    try:
        raise OSError(2, "No such file or directory")
    except OSError:
        logging.getLogger("app.dronecan_source").exception(
            "could not open port /dev/ttyACM_DOES_NOT_EXIST_D16"
        )

    # 5) should PASS THROUGH: dronecan message match but NO exc_info
    logging.getLogger("dronecan.driver.slcan").error(
        "could not open port /dev/ttyACM_DOES_NOT_EXIST_D16"
    )

    # 6) should PASS THROUGH: unrelated error on root
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("app.hub").exception("unexpected hub failure")

    root.removeHandler(cap)
    root.setLevel(old_level)
    _remove_open_filter(filt)

    def seen(substr: str) -> bool:
        return any(substr in c for c in captured)

    result = {
        "captured": captured,
        "dropped_could_not_open_serial": not seen("serial.serialposix|could not open port"),
        "dropped_io_process_failed": not seen("dronecan.driver.slcan|SLCAN io process failed"),
        "kept_serial_write_failed": seen("serial.serialposix|write failed"),
        "kept_app_logger_could_not_open": seen("app.dronecan_source|could not open port"),
        "kept_dronecan_without_exc_info": any(
            c.startswith("dronecan.driver.slcan|could not open port") for c in captured
        ),
        "kept_unrelated_hub": seen("app.hub|unexpected hub failure"),
    }
    result["narrow"] = all(
        [
            result["dropped_could_not_open_serial"],
            result["dropped_io_process_failed"],
            result["kept_serial_write_failed"],
            result["kept_app_logger_could_not_open"],
            result["kept_dronecan_without_exc_info"],
            result["kept_unrelated_hub"],
        ]
    )
    return result


def run_cli(iface: str, tag: str, timeout: float = 6.0) -> dict:
    port = free_port()
    assert port != 8080
    log_path = OUT / f"d16_cli_{tag}.log"
    env = os.environ.copy()
    tmp = OUT.parent / "tmp"
    tmp.mkdir(exist_ok=True)
    env["TMPDIR"] = str(tmp)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [
        PY, "-m", "app",
        "--source", f"dronecan:{iface}",
        "--host", "127.0.0.1",
        "--port", str(port),
    ]
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(CLONE),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    buf = []
    status = None
    status_err = None
    deadline = time.monotonic() + timeout
    # give the server a moment, then poll API
    while time.monotonic() < deadline:
        line = ""
        if proc.stdout:
            # non-blocking-ish: use a short select? just read after wait later
            pass
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=0.4) as r:
                status = json.loads(r.read().decode())
                break
        except Exception as e:
            status_err = str(e)
        if proc.poll() is not None:
            break
        time.sleep(0.15)
    # collect remaining output
    try:
        rest, _ = proc.communicate(timeout=2.5)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            rest, _ = proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            rest, _ = proc.communicate(timeout=2)
    elapsed = time.monotonic() - t0
    text = (rest or "")
    log_path.write_text(text)
    low = text.lower()
    has_tb = "traceback (most recent call last)" in low
    has_serialexc = "serialexception" in low or "serial.serialutil" in low
    fault_lines = [ln for ln in text.splitlines() if "failed to open DroneCAN interface" in ln]
    # also capture /api after start
    result = {
        "tag": tag,
        "iface": iface,
        "port": port,
        "pid": proc.pid,
        "returncode": proc.returncode,
        "elapsed_s": elapsed,
        "log_path": str(log_path),
        "n_lines": len(text.splitlines()),
        "has_traceback": has_tb,
        "has_serialexception": has_serialexc,
        "fault_lines": fault_lines,
        "n_fault_lines": len(fault_lines),
        "status": status,
        "status_err": status_err,
        "log_excerpt": text[-4000:],
    }
    return result


def main():
    narrow = filter_narrowness()
    missing = run_cli("/dev/ttyACM_DOES_NOT_EXIST_D16", "missing_slcan")
    can99 = run_cli("can99", "can99")
    out = {"narrowness": narrow, "missing_slcan": missing, "can99": can99}
    (OUT / "d16_probe.json").write_text(json.dumps(out, indent=2, default=str))
    # human summary
    lines = [
        "D16 probe summary",
        f"  filter narrow={narrow['narrow']}",
        f"    dropped could-not-open serial={narrow['dropped_could_not_open_serial']}",
        f"    dropped io-process-failed={narrow['dropped_io_process_failed']}",
        f"    kept write-failed={narrow['kept_serial_write_failed']}",
        f"    kept app logger={narrow['kept_app_logger_could_not_open']}",
        f"    kept no-exc-info match={narrow['kept_dronecan_without_exc_info']}",
        f"    kept unrelated hub={narrow['kept_unrelated_hub']}",
        f"  missing SLCAN: tb={missing['has_traceback']} serialexc={missing['has_serialexception']} "
        f"fault_lines={missing['n_fault_lines']} status={missing.get('status')}",
        f"  can99: tb={can99['has_traceback']} serialexc={can99['has_serialexception']} "
        f"fault_lines={can99['n_fault_lines']} status={can99.get('status')}",
    ]
    text = "\n".join(lines)
    (OUT / "d16_probe_summary.txt").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
