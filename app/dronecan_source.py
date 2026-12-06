"""Live `--source dronecan:<iface>...` adapter.

Opens a PyDroneCAN node on a SLCAN serial device or a SocketCAN interface and
subscribes to MagneticFieldStrength and MagneticFieldStrength2. Processing
(units, hard-iron, level heading, quality flags) lives in `dronecan_mag` so
it can be tested with mocked messages and without the `dronecan` package.

A live DroneCAN link is not proof of verified hardware: samples are emitted
as source "hardware" with no device_verified / provenance claim. The D8 badge
path stays serial-allowlist only, so this transport shows UNVERIFIED SOURCE.
"""
from __future__ import annotations

import logging
import time

from .dronecan_mag import (
    DEFAULT_BITRATE, DroneCANProcessor, DroneCANUnavailable, import_dronecan,
    load_config, parse_dronecan_spec,
)
from .sources import Source

log = logging.getLogger("app.dronecan_source")


class _QuietAdapterOpenFilter(logging.Filter):
    """Drop PyDroneCAN / pyserial tracebacks about a missing adapter (D16).

    The SLCAN child process forwards logger.exception records through a queue;
    on Linux it may also inherit the parent's StreamHandler (fork). The app
    logs one clean line instead.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        name = record.name or ""
        if record.exc_info and (
            name.startswith("dronecan")
            or name.startswith("serial")
        ):
            low = msg.lower()
            if (
                "could not open port" in low
                or "could not open port" in msg
                or "io process failed" in low
            ):
                return False
        return True


def _install_open_filter() -> _QuietAdapterOpenFilter:
    filt = _QuietAdapterOpenFilter()
    for name in ("", "dronecan", "dronecan.driver.slcan", "serial", "serial.serialposix"):
        logging.getLogger(name).addFilter(filt)
    return filt


def _remove_open_filter(filt: _QuietAdapterOpenFilter) -> None:
    for name in ("", "dronecan", "dronecan.driver.slcan", "serial", "serial.serialposix"):
        try:
            logging.getLogger(name).removeFilter(filt)
        except Exception:
            pass


class DroneCANSource(Source):
    kind = "dronecan"

    def __init__(self, emit, on_status, spec_arg: str, config_path=None):
        # `spec_arg` is the part after "dronecan:" (iface plus optional key=value).
        super().__init__(emit, on_status)
        # Fail fast with a clear message if the optional library is missing,
        # before we try to open an adapter. Other sources never import this module
        # at startup, so they are unaffected.
        self._dronecan = import_dronecan()
        parsed = parse_dronecan_spec("dronecan:" + spec_arg if not str(spec_arg).startswith("dronecan:") else spec_arg)
        self.iface = parsed["iface"]
        self.bitrate = parsed["bitrate"]
        self.node_filter = parsed["node"]
        self.baudrate = parsed["baudrate"]
        self.config_path = config_path
        self.cfg = load_config(config_path)
        self.processor = DroneCANProcessor(self.cfg, iface=self.iface, node_filter=self.node_filter)
        self._node = None
        self.status.update({
            "transport": "dronecan",
            "iface": self.iface,
            "bitrate": self.bitrate,
            "node_filter": self.node_filter,
            "level_only": True,
            "heading_mode": "LEVEL-ONLY",
            "backend": f"pydronecan {getattr(self._dronecan, '__version__', '')}".strip(),
        })

    # -- rotate-360 calibration (CLI / UI) ---------------------------------
    def start_minmax_cal(self) -> dict:
        self.processor.start_minmax()
        self.set_status(cal="collecting", detail="rotate-360 calibration: turn the sensor through a full yaw")
        return self.processor.cal.snapshot()

    def minmax_status(self) -> dict:
        return self.processor.cal.snapshot()

    def save_minmax_cal(self, path=None) -> dict:
        snap = self.processor.finish_minmax_and_save(path or self.config_path)
        self.cfg = self.processor.cfg
        self.set_status(cal="saved", detail=f"hard-iron offsets saved to {snap['saved']}: {snap['offsets_uT']}")
        return snap

    def stop_minmax_cal(self) -> dict:
        snap = self.processor.stop_minmax()
        self.processor.cal.active = False
        self.set_status(cal="stopped")
        return snap

    # -- live listener -----------------------------------------------------
    def _on_mag(self, event, message_name: str):
        try:
            sample = self.processor.handle_event(event)
        except Exception:
            log.exception("DroneCAN magnetometer message rejected")
            return
        if sample is None:
            return
        # message_name is already recovered from the DSDL type; no rewrite needed.
        self.emit(sample)
        n = self.processor.n_accepted
        node = self.processor.last_node_id
        self.set_status(state="running", last_node_id=node, accepted=n,
                        cal=("collecting" if self.processor.cal.active else self.status.get("cal")),
                        detail=f"{self.iface} @ {self.bitrate} bit/s, last node {node}")

    def run(self):
        d = self._dronecan
        kw = {"bitrate": self.bitrate}
        if self.baudrate is not None:
            kw["baudrate"] = self.baudrate
        self.set_status(state="starting",
                        detail=f"opening {self.iface} (bitrate={self.bitrate}"
                               + (f", baudrate={self.baudrate}" if self.baudrate else "") + ")")
        filt = _install_open_filter()
        try:
            try:
                node = d.make_node(self.iface, **kw)
            except Exception as e:
                detail = f"failed to open DroneCAN interface {self.iface!r}: {e}"
                log.error("%s", detail)
                self.set_status(state="fault", backend=self.status.get("backend"), detail=detail)
                # The SLCAN log-proxy may still flush a queued record; keep the filter up briefly.
                time.sleep(0.6)
                return
        finally:
            _remove_open_filter(filt)
        self._node = node
        try:
            node.add_handler(d.uavcan.equipment.ahrs.MagneticFieldStrength,
                             lambda ev: self._on_mag(ev, "MagneticFieldStrength"))
            node.add_handler(d.uavcan.equipment.ahrs.MagneticFieldStrength2,
                             lambda ev: self._on_mag(ev, "MagneticFieldStrength2"))
        except Exception as e:
            self.set_status(state="fault", detail=f"failed to subscribe: {e}")
            self._close_node()
            return
        filt = f", filter node={self.node_filter}" if self.node_filter is not None else ", accepting any node"
        self.set_status(state="running",
                        detail=f"listening for MagneticFieldStrength[2] on {self.iface} "
                               f"@ {self.bitrate} bit/s{filt}. LEVEL-ONLY, not a verified device.")
        stale_after = float(self.cfg.get("stale_after_s") or 2.0)
        try:
            while not self.stop_event.is_set():
                try:
                    node.spin(0.1)
                except Exception as e:
                    if self.stop_event.is_set():
                        break
                    log.warning("dronecan spin: %s", e)
                    time.sleep(0.05)
                if (self.processor.last_msg_mono is not None
                        and self.processor.is_stale(stale_after_s=stale_after)
                        and self.status.get("state") == "running"):
                    age = time.monotonic() - self.processor.last_msg_mono
                    self.set_status(state="stale",
                                    detail=f"no MagneticFieldStrength for {age:.1f} s")
        finally:
            self._close_node()
            if not self.stop_event.is_set() and self.status.get("state") not in ("fault",):
                self.set_status(state="ended", detail="DroneCAN node closed")

    def stop(self):
        super().stop()
        self._close_node()

    def _close_node(self):
        node = self._node
        self._node = None
        if node is None:
            return
        try:
            node.close()
        except Exception:
            log.debug("dronecan node.close failed", exc_info=True)
