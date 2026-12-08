"""Go-to-direction (target-heading) guidance. Display only: no vehicle control, no geographic nav.

Signed error is wrap(heading - target) in (-180, 180], same convention as angle_diff_deg:
positive => current heading is clockwise of the target => go LEFT (counter-clockwise);
negative => go RIGHT. Exactly 180° is stored as +180, never -180.

Colour bands and the LEFT/RIGHT / on-target instruction use hysteresis so the display does not
flicker at the thresholds. Thresholds come from config/target_heading.json (repo config/ directory,
same place as verified_devices.json), overridable by CLI flags.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, replace

from ._stubs import angle_diff_deg, wrap360

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
DEFAULT_CONFIG_PATH = os.path.join(REPO_DIR, "config", "target_heading.json")

# Defaults match the product spec (green ≤5°, yellow ≤15°) if the config file is missing.
DEFAULTS = {
    "green_deg": 5.0,
    "yellow_deg": 15.0,
    "hysteresis_deg": 1.0,
    "quality_min": 0.3,       # below this, R5 quality is treated as poor
    "on_target_deg": 0.5,     # |error| at or under this is "on target"
}

INSTRUCTION_UNRELIABLE = "direction unreliable"
INSTRUCTION_UNKNOWN = "unknown"
INSTRUCTION_ON_TARGET = "on target"
MINUS = "\u2212"  # typographic minus, as in "−5° → go RIGHT"
# Turn arrows in the instruction point the way the rider should turn (they used to be a right-pointing "→").
ARROW_LEFT = "\u2190"   # ←
ARROW_RIGHT = "\u2192"  # →


@dataclass(frozen=True)
class TargetConfig:
    green_deg: float = DEFAULTS["green_deg"]
    yellow_deg: float = DEFAULTS["yellow_deg"]
    hysteresis_deg: float = DEFAULTS["hysteresis_deg"]
    quality_min: float = DEFAULTS["quality_min"]
    on_target_deg: float = DEFAULTS["on_target_deg"]

    def as_dict(self) -> dict:
        return {"green_deg": self.green_deg, "yellow_deg": self.yellow_deg,
                "hysteresis_deg": self.hysteresis_deg, "quality_min": self.quality_min,
                "on_target_deg": self.on_target_deg}


@dataclass
class GuideHold:
    """Hysteresis memory between samples. Reset when the target is changed or cleared."""
    band: str | None = None
    on_target: bool = False


@dataclass(frozen=True)
class Guidance:
    error_deg: float | None
    band: str | None          # "green" | "yellow" | "red" | None
    instruction: str
    hold: GuideHold


def parse_bearing(deg) -> float:
    """Accept a number in [0, 360]; 360 is stored as 0. Reject anything else (no silent wrap of 361)."""
    if isinstance(deg, bool) or not isinstance(deg, (int, float)) or not math.isfinite(deg):
        raise ValueError("target must be a finite number in [0, 360] degrees")
    if deg < 0 or deg > 360:
        raise ValueError("target must be in [0, 360] degrees (360 is stored as 0)")
    return 0.0 if float(deg) == 360.0 else wrap360(float(deg))


def signed_error(heading_deg: float, target_deg: float) -> float:
    """wrap(heading - target) into (-180, 180]. The ±180 boundary is +180."""
    return angle_diff_deg(heading_deg, target_deg)


def _validate_cfg(d: dict) -> TargetConfig:
    cfg = TargetConfig(**{k: float(d[k]) for k in DEFAULTS if k in d} | {
        k: DEFAULTS[k] for k in DEFAULTS if k not in d
    })
    if cfg.green_deg < 0 or cfg.yellow_deg < cfg.green_deg:
        raise ValueError("target bands must satisfy 0 ≤ green_deg ≤ yellow_deg")
    if cfg.hysteresis_deg < 0 or cfg.on_target_deg < 0:
        raise ValueError("hysteresis_deg and on_target_deg must be ≥ 0")
    if not 0.0 <= cfg.quality_min <= 1.0:
        raise ValueError("quality_min must be in [0, 1]")
    return cfg


def load_config(path: str | None = DEFAULT_CONFIG_PATH, overrides: dict | None = None) -> TargetConfig:
    data = dict(DEFAULTS)
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must be a JSON object")
        for k in DEFAULTS:
            if k in raw:
                data[k] = raw[k]
    if overrides:
        for k, v in overrides.items():
            if v is not None and k in DEFAULTS:
                data[k] = v
    return _validate_cfg(data)


def format_instruction(error_deg: float, on_target: bool) -> str:
    if on_target:
        return INSTRUCTION_ON_TARGET
    # Display as a whole degree; ±0 after rounding is treated as on target.
    shown = int(round(error_deg))
    if shown == 0:
        return INSTRUCTION_ON_TARGET
    if shown > 0:
        return f"+{shown}° {ARROW_LEFT} go LEFT"
    return f"{MINUS}{abs(shown)}° {ARROW_RIGHT} go RIGHT"


def band_for(abs_err: float, prev: str | None, cfg: TargetConfig) -> str:
    """green ≤ green_deg, yellow ≤ yellow_deg, else red. Leaving a band needs threshold + hysteresis."""
    if abs_err <= cfg.green_deg:
        raw = "green"
    elif abs_err <= cfg.yellow_deg:
        raw = "yellow"
    else:
        raw = "red"
    if prev is None or prev == raw:
        return raw
    rank = {"green": 0, "yellow": 1, "red": 2}
    if rank[raw] < rank[prev]:
        return raw  # tightening: already inside the inner threshold
    if prev == "green" and abs_err <= cfg.green_deg + cfg.hysteresis_deg:
        return "green"
    if prev == "yellow" and abs_err <= cfg.yellow_deg + cfg.hysteresis_deg:
        return "yellow"
    return raw


def evaluate(heading_deg, target_deg, quality, hold: GuideHold | None, cfg: TargetConfig,
             heading_available: bool = True) -> Guidance:
    """Compute error, colour band and instruction, updating hysteresis hold.

    heading_available is False when the UI would show the heading as unknown (no sample, or stale).
    Poor R5 quality (quality < quality_min) yields 'direction unreliable' and clears the hold.
    The numeric error is still returned when both heading and target are finite, so recordings can
    store it even when the instruction is unreliable.
    """
    hold = hold or GuideHold()
    have_h = heading_available and isinstance(heading_deg, (int, float)) and math.isfinite(heading_deg)
    have_t = isinstance(target_deg, (int, float)) and math.isfinite(target_deg)
    err = signed_error(heading_deg, target_deg) if have_h and have_t else None
    if not have_h or not have_t:
        return Guidance(error_deg=err, band=None, instruction=INSTRUCTION_UNKNOWN, hold=GuideHold())
    if quality is not None and (not isinstance(quality, (int, float)) or not math.isfinite(quality)
                                or quality < cfg.quality_min):
        return Guidance(error_deg=err, band=None, instruction=INSTRUCTION_UNRELIABLE, hold=GuideHold())
    band = band_for(abs(err), hold.band, cfg)
    if hold.on_target:
        on = abs(err) <= cfg.on_target_deg + cfg.hysteresis_deg
    else:
        on = abs(err) <= cfg.on_target_deg
    return Guidance(error_deg=err, band=band, instruction=format_instruction(err, on),
                    hold=GuideHold(band=band, on_target=on))
