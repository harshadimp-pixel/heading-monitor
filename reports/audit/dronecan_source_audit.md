# Independent audit: `feat-dronecan-source` at `c6fae2b`

- Auditor: T6 (Testing & Technical Auditor)
- Date: 2026-12-06, about 16:02–16:19 IST (Asia/Calcutta, UTC+5:30)
- Branch under test: `feat-dronecan-source` at `c6fae2b18d11fa990f39f598bba96263cd1bedad`
- Parent: `f626fc1` (target-heading audit). Not pushed. Not on `main`.
- Method: read-only for product code. Fresh clone `/workspace/audit/dronecan_c6fae2b/clone` detached at `c6fae2b`. Verdict commit is on local branch `dronecan-qa` in worktree `/workspace/audit/wt_dronecan_qa`. Did not touch `main` (`/workspace/heading-monitor` still `93f26d5`), `/workspace/wt_dronecan`, `/workspace/wt_target`, or the remote. Private TMPDIR under `/workspace/audit/dronecan_c6fae2b/`. App instances used `--port 0` (observed 34995 and 41135; never 8080). Free tools only; no spend.
- Environments: system Python 3.13.5 (pytest + numpy; no `dronecan`, no `pyserial`); developer venv `/workspace/venvs/hm-dronecan` used **read-only** (Python 3.13.5, pytest 9.2.0, numpy 2.5.5, pyserial 3.5, dronecan 1.0.27, pygeomag 1.1.0); private venv `/workspace/audit/venv_dronecan_c6fae2b` (same plus jsonschema 4.26.0).
- Evidence: `reports/audit/raw/dronecan_c6fae2b/`.
- Labels: all results below are **[SIMULATED]** / virtual. Nothing is **[HARDWARE-VERIFIED]**. The `/workspace/hwsrc/RM3100-RM2100-Sensor-Suite-User-Manual.pdf` file is a captcha page and was not cited.

> **Re-verification (2026-12-06, ~16:50–17:04 IST, Asia/Calcutta):** SHA `cf5d10132a0c6d70644188f5a7a0e5e3bcaf87b5` (parent `39a9e47`). D15 is **CLOSED (virtual scope)** for the original 50 µT / uncalibrated-factor mechanism. D16 is **CLOSED (virtual scope)**. **D18 MAJOR** is open: the documented level rotate-360 path still cannot reach quality 0.3 once `expected_dip_deg=+27.16` is set (measured q=0.0147, `DIP_ANGLE_ANOMALY`). Current feature verdict: **FAIL (virtual scope), pending independent Codex re-verification**. Evidence: `reports/audit/raw/dronecan_cf5d101/`. Details in the re-verification section at the end of this file.


> **Re-verification (2026-12-06, ~17:30–17:39 IST, Asia/Calcutta):** SHA `1f12a1d88318cdb2773851c51235adb95b9ebcb6` (parent `ca794b6`). D18 is **CLOSED (virtual scope)**. The documented level yaw-360 path now scores q=0.69993 (same noisy synthetic as the 0.0147 finding) / 0.70000 noiseless, and go-to-direction instructs. D15 and D16 remain CLOSED (virtual scope). No D19. Current feature verdict: **PASS (virtual scope), pending independent Codex re-verification**. 433 mG MAG0 idle is verified as **[HARDWARE LOG]** (not app hardware verification). Evidence: `reports/audit/raw/dronecan_1f12a1d/`. Details in the D18 re-verification section at the end of this file.


## Feature verdict (original, at `c6fae2b`)

**FAIL (virtual scope).** Item 6 is a blocking usability defect (D15, MAJOR). A rotate-360-calibrated, level, in-range DroneCAN sample with no accelerometer, at the shipped Pune WMM field of 43.451 µT, yields heading_core quality **0.1986**, which is below `quality_min` 0.3, so go-to-direction stays **"direction unreliable"**. The simple laptop magnetometer test of the target feature is therefore unusable at the user's site unless a heading_core calibration is applied or `quality_min` is lowered. LIMITATIONS 14 already warns about this, but the measured number confirms it, and rotate-360 hard-iron is **not** treated as heading_core calibration.

Items 1–5, 7 and 8 PASS, with the limitations and the MINOR defect D16 listed below. This is not an unconditional pass of anything, and nothing has been tested on real hardware. If D15 is fixed, the feature still needs independent Codex re-verification.

## Scorecard

| # | Check | Result |
|---|---|---|
| 1 | Test counts reproduce; no regressions vs 707/44/0 at the parent | **PASS**. D17 (the two `test_t6_claims` self-hits) is **CLOSED** on `dronecan-qa2`; full repo after the fix: **735 passed / 44 skipped / 0 failed**. |
| 2 | Heading sign and frame vs DSDL and ArduPilot | **PASS** (board orientation is a limitation) |
| 3 | Units and WMM field-norm; 433 mG log | **PASS** (the 433 mG DroneCAN idle log was **not found**) |
| 4 | Calibration maths and config I/O | **PASS** (level yaw-360 cannot recover the Z hard-iron; limitation) |
| 5 | Stale / missing-node / missing package / missing interface | **PASS** with D16 MINOR (SLCAN child prints a traceback; the API still reports FAULT) |
| 6 | Usability of go-to-direction quality gate | **FAIL** — **D15 MAJOR** |
| 7 | No hardware-verified or position/navigation claims; gitleaks | **PASS** |
| 8 | Windows and Linux run steps vs PyDroneCAN | **PASS** (one README nit about combining `slcand` with `ip link set type can`) |

## 1. Test counts — PASS

Dev claim: 163 passed / 5 skipped on system Python; 168 passed on the venv.

| Run | Result | Log |
|---|---|---|
| `pytest app/tests`, system Python 3.13.5 (no dronecan, no pyserial) | **163 passed, 5 skipped, 0 failed** in 37.79 s | `pytest_app_tests_sys.log`. The five skips are the three pyserial D8 serial-provenance tests plus two `importorskip("dronecan")` tests. |
| `pytest app/tests`, dev venv `/workspace/venvs/hm-dronecan` (read-only) | **168 passed, 0 skipped, 0 failed** in 44.97 s | `pytest_app_tests_devvenv.log` |
| `pytest app/tests`, private venv | **168 passed, 0 skipped, 0 failed** in 35.02 s | `pytest_app_tests_privvenv.log` |
| `pytest tests/` excluding `test_t6_claims.py` (those two cases already fail at the parent; see below), private venv | **169 passed, 0 failed** in 98.69 s | `pytest_tests_dir_noclaims.log` |
| Named T6 files including claims, private venv | 102 passed, 2 failed (the two claims tests) | `pytest_t6_named.log` |
| Full repo, private venv | **732 passed, 44 skipped, 2 failed** in 203.55 s | `pytest_full_privvenv.log`, `junit_full_privvenv.xml` |

Parent `f626fc1` was reported as **707 passed / 44 skipped / 0 failed** at the target-heading audit of `4e1d089`. **Correction:** that 707/44/0 figure was measured on the tree *before* the `f626fc1` evidence commit landed `reports/audit/raw/target_4e1d089/claims_grep*.txt`. Those files quote the hardware-tag and navigation keywords, so `test_Q1a_hardware_tag_applied_only_with_logs` and `test_Q1b_navigation_claims` already fail on a clean checkout of `f626fc1` (`pytest_t6_claims_parent_f626fc1.log`: 2 failed, 2 passed). They were **not** a regression of this DroneCAN feature and were not introduced in `c6fae2b`. Accounting at `c6fae2b` before the D17 fix: 707 + 27 new venv app tests − 2 claims self-hits = **732 passed / 44 skipped / 2 failed**.

**D17 CLOSED** on local branch `dronecan-qa2` (on top of `76a0226`): `tests/test_t6_claims.py` now excludes `reports/audit/raw/**`, with a comment explaining that raw audit evidence quotes the patterns on purpose. A negative test (`test_D17_raw_evidence_excluded_but_claims_outside_raw_are_flagged`) plants the same claim text in a temp `app/README.md` (flagged) and under `reports/audit/raw/` (ignored). Product code and docs outside `raw/` are still scanned. After the fix, private-venv rerun (2026-12-06, ~16:22–16:28 IST, Asia/Calcutta):

| Run | Result | Log |
|---|---|---|
| `pytest tests/test_t6_*.py` | **174 passed, 0 skipped, 0 failed** in 115.16 s | `d17/pytest_t6_star.log` |
| Full repo | **735 passed, 44 skipped, 0 failed** in 206.05 s | `d17/pytest_full.log`, `d17/junit_full.xml`. 735 = 732 + 2 formerly failing claims tests + 1 new D17 negative test. |

No new product-test failures. The 27 new DroneCAN tests all passed in the venv. Feature verdict is unchanged: **FAIL (virtual scope)** because of D15.

## 2. Heading sign and frame — PASS

Level-only heading is `atan2(-By, Bx)` in FRD, then east-positive declination, wrapped to [0, 360). Independent synthetic FRD vectors with the Earth field pointing north, `Bx = |H| cos(ψ)`, `By = −|H| sin(ψ)`:

| Case | ψ (°) | level_heading_deg | error |
|---|---:|---:|---:|
| N | 0 | 0.0000 | 0 |
| E | 90 | 90.0000 | 0 |
| S | 180 | 180.0000 | 0 |
| W | 270 | 270.0000 | 0 |
| 45 / 359 / 1 | 45 / 359 / 1 | exact | 0 |

Clockwise-positive, N=0, E=90. Adding Pune declination −0.14° shifts true heading by that amount. Evidence: `independent_checks.json`.

Primary sources (copies under `raw/dronecan_c6fae2b/primary/`):

- DroneCAN DSDL, official: [1001.MagneticFieldStrength.uavcan](https://raw.githubusercontent.com/DroneCAN/DSDL/master/uavcan/equipment/ahrs/1001.MagneticFieldStrength.uavcan) — deprecated; `float16[3] magnetic_field_ga`; “in Gauss, in body frame”. [1002.MagneticFieldStrength2.uavcan](https://raw.githubusercontent.com/DroneCAN/DSDL/master/uavcan/equipment/ahrs/1002.MagneticFieldStrength2.uavcan) — same field plus `uint8 sensor_id`. The app accepts both. MagneticFieldStrength has no sensor_id; MagneticFieldStrength2 uses `msg.sensor_id`. That matches ArduPilot.
- DroneCAN body frame (official conventions): X forward, Y right, Z down (FRD). https://dronecan.github.io/Specification/5._Application_level_conventions/
- ArduPilot `AP_Compass_DroneCAN::handle_mag_msg` (official master `AP_Compass_DroneCAN.cpp`): `raw_field = mag * 1000.0` (gauss → milligauss). `handle_magnetic_field` uses sensor_id 0; `handle_magnetic_field_2` uses `msg.sensor_id`. https://raw.githubusercontent.com/ArduPilot/ardupilot/master/libraries/AP_Compass/AP_Compass_DroneCAN.cpp
- ArduPilot `Compass::calculate_heading` (official master `AP_Compass.cpp`): `atan2f(-headY, headX)` then `+ _declination`. When level (roll = pitch = 0), `headX = Bx` and `headY = By`, so the heading is `atan2(-By, Bx)`. That is the same formula the app uses. Excerpt: `primary/ardupilot_calculate_heading.cpp.txt`.

**Limitation (not a defect by itself):** this app does **not** apply a board orientation or `COMPASS_ORIENT` / `set_rotation`. ArduPilot does, before `calculate_heading`. If the CAN-L4-3100 / AP_Periph already publishes in vehicle FRD, the app is consistent. If the board is mounted rotated and the peripheral is not told, headings will be wrong. Nothing in the feature rotates the vector.

## 3. Units and field-norm — PASS (433 mG log not found)

- Identity: 1 gauss = 1000 mG = 100 µT. The app uses `GAUSS_TO_UT = 100`. `gauss_to_uT` therefore matches ArduPilot’s gauss × 1000 → mG. Checked on a sample vector (`independent_checks.json`).
- Config `expected_field_uT = 43.451` with `field_tolerance_frac = 0.20` is a window of **[34.7608, 52.1412] µT = [347.61, 521.41] mG**. Edges inclusive; values just outside fail `field_norm_ok`.
- **Is 434.5 mG the total field F?** Yes. Independent WMM-2025 evaluation with pygeomag 1.1.0, model WMM-2025, coefficients released 2024-11-13, valid 2025.0–2030.0, height 0, date 2026-12-06 (decimal year 2026.928767). Log: `wmm_pune_dhayari.txt`.

| Site | Coordinates | F (nT) | F (µT) | F (mG) | D (°) | I (°) |
|---|---|---:|---:|---:|---:|---:|
| Config / Pune city | 18.5204°N, 73.8567°E | 43451.05 | 43.4510 | 434.5105 | −0.1417 | 27.1578 |
| Dhayari (PM) | 18.45°N, 73.80°E | 43415.03 | 43.4150 | 434.1503 | −0.1501 | 27.0127 |

The shipped 43.451 µT / 434.51 mG / D = −0.14° / I = 27.16° matches the Pune-city evaluation to the stated rounding. Citation in the config (Chulliat et al. 2025, NOAA NCEI / BGS, doi:10.25923/prbc-s316) is consistent with this model. Dhayari is 0.036 µT / 0.36 mG lower — negligible against a ±20% window. 434.5 mG is the **total intensity F**, not the horizontal component H (H at Pune city is 38660.7 nT ≈ 386.61 mG).

**The user’s real DroneCAN idle log with norm 433 mG was not found** in the repo or under `/workspace` (search: `search_433_log.txt`). README “user log: 125” is only a node-id remark. I did not invent a log or run a stand-in through the DroneCAN source as if it were that log. Nearby, ArduPilot dataflash MAG CSVs in `/workspace/flightlog` have norms around 430–454 mG (log1 MAG0, current < 0.2 A: median 433.186 mG). Those are a different artifact and are noted only so the 433 figure is not mistaken for a found CAN-L4-3100 USB-CAN log (`flightlog_mag_norm_note.txt`). A hypothetical 43.3 µT (433 mG) *would* pass the ±20% window; that is arithmetic, not a log replay.

## 4. Calibration maths — PASS, with a Z-axis limitation

Hard-iron is `(min + max) / 2` per axis (`minmax_offsets`). Synthetic truth offsets `[12.0, −7.5, 4.0]` µT, noise σ = 0.3 µT, Pune-like Earth field (Bh = 38.661 µT, Bv = 19.834 µT):

| Collection | Recovered offsets (µT) | Error (µT) |
|---|---|---|
| Level yaw-360 (the documented UI procedure) | [12.05, −7.56, 23.87] | [+0.05, −0.06, **+19.87**] |
| 3-axis tumble | [12.08, −7.22, 3.91] | [+0.08, +0.28, −0.09] |

On a level yaw spin, X and Y are recovered to better than 0.06 µT. Z is biased by about the vertical Earth field Bv, because a level rotation does not move Bz. Subtracting that “offset” would cancel the real Bz and shrink the field norm (still often inside ±20%). Level heading `atan2(-By, Bx)` is not affected if the sensor stays level. This is a method limitation of rotate-360 min/max, not a coding error, but it is only partly spelled out in LIMITATIONS 14 (“hard-iron estimate only”).

JSON write/read: atomic `.tmp` + `os.replace`, default path `config/dronecan_mag.json` in the repo. Round-trip of offsets in a temp directory succeeded. A missing file fills Pune defaults. Malformed JSON raises `json.JSONDecodeError`; a JSON array raises `ValueError` (“must be a JSON object”). A partial file keeps the other defaults. Inverted or NaN min/max raise `ValueError`. The repo config file was not written during this audit.

## 5. Stale, missing node, missing package, missing interface — PASS (D16 MINOR)

- No message yet: `is_stale()` is True. A fresh timestamp is not stale. Age 2.01 s with `stale_after_s=2.0` is stale. Age of exactly 2.0 s is **not** stale (comparison is `>`). Default timeout is 2.0 s.
- Node filter: `dronecan:/dev/ttyACM0,bitrate=1000000,node=125` parses to iface `/dev/ttyACM0`, bitrate 1_000_000, node 125. `handle_event`: node 125 is accepted (`source="hardware"`, `sensor_id=1` for MagneticFieldStrength2); node 10 is ignored (returns `None`, `n_ignored=1`). With no filter, both nodes are accepted.
- **Missing `dronecan` package** (system Python): `python3 -m app --source dronecan:can0 --port 0` exits 2 with a single argparse error and **no traceback**. Message tells the user to `pip install dronecan` and that other sources still work. `cli/cli_missing_package.stderr`.
- **Missing interface** (private venv, ephemeral ports):
  - `dronecan:/dev/ttyACM_DOES_NOT_EXIST` on port 34995: API `/api/status` is `sensor_status=FAULT`, detail `failed to open DroneCAN interface '/dev/ttyACM_DOES_NOT_EXIST': [Errno 2] could not open port ...`. The app catches the exception in the worker and does not crash.
  - `dronecan:can99` on port 41135: FAULT, detail `[Errno 97] Address family not supported by protocol` (this box has no SocketCAN). No traceback in the app log for can99.
  - **D16 MINOR (T5):** opening a missing SLCAN device causes the PyDroneCAN SLCAN I/O child to print `Traceback ... SerialException` to the console several times before the app records FAULT. The UI/API message itself is clean. Suggested fix: run the I/O process with stderr redirected, or mention in the README that a missing COM/`tty` device can print a library traceback while the UI shows FAULT.

## 6. Usability blocker (quality vs 0.3) — FAIL, D15 MAJOR

`config/target_heading.json` has `quality_min = 0.3`. heading_core quality is:

```
q = q_field * q_tilt * q_dip * q_noise
  * (0.5 if not heading_core-calibrated)
  * (0.7 if no accelerometer / attitude)
```

`q_field = 1 / (1 + (||B|/B0 − 1| / 0.15)²)`, with default `CoreConfig.expected_field_uT = NOMINAL_FIELD_UT = 50.0` (a placeholder, not the Pune WMM value). The DroneCAN source deliberately omits `accel_g`. Rotate-360 hard-iron lives in `dronecan_mag.json` and is already subtracted in `mag_uT`; heading_core still sees **NOT_CALIBRATED**.

Hub injection of eight level Pune-field samples (source `hardware`, no accel, no heading_core cal, target 0°):

- `quality = 0.198584`
- warnings: `NOT_CALIBRATED`, `NO_ACCEL`
- `field_uT = 43.451`, field reference 50.0
- heading 9.86° = 10° magnetic − 0.14° declination
- `sensor_status` is still **OK** (the heading is shown)
- `target_instruction` is **"direction unreliable"**
- `device_verified` is false, `transport` is `dronecan`, `source` is `hardware` → badge **UNVERIFIED SOURCE** (D8 unchanged)

Theory matches the run: field deviation `|43.451/50 − 1| = 0.13098`, `q_field = 0.5674`, times 0.5 × 0.7 = **0.1986**.

| Case | quality | > 0.3? | heading_core calibrated? |
|---|---:|---|---|
| A. Rotate-360 only, Pune 43.451 µT, default core 50 µT, no accel | **0.1986** | **no** | no |
| G. Same, Dhayari 43.415 µT | 0.1976 | no | no |
| E. Window low edge 34.761 µT vs core 50 | 0.0682 | no | no |
| E. Window high edge 52.141 µT vs core 50 | 0.3236 | yes | no |
| E. 50 µT vs core 50 (still inside the 20% WMM window) | 0.3500 | yes | no |
| B. Rotate-360 only, core `expected_field_uT=43.451` (suggested fix) | 0.3500 | yes | no |
| D. heading_core cal, no `field_uT` (still refs 50), no accel | 0.3972 | yes | yes |
| C. heading_core cal with `field_uT=43.451`, no accel | 0.7000 | yes | yes |

So “a calibrated, level, in-range sensor” reaches quality > 0.3 **only if “calibrated” means a heading_core calibration**. The calibration this feature itself provides (rotate-360 hard-iron) does **not**. A heading_core ellipsoid fit is also documented as rejecting a pure yaw spin (LIMITATIONS 5 / 14), so the documented workaround is not a simple laptop rotate-360.

**D15 MAJOR**, owner **T5 (UI)**. The simple laptop test (USB-CAN magnetometer, level rotate-360, no flight-controller accelerometer) leaves go-to-direction on “direction unreliable” at the user’s WMM field, even though the field-norm check against 43.451 µT ± 20% passes and the heading number is shown.

Suggested fix (preferred first): when the active source is DroneCAN, point `CoreConfig.expected_field_uT` (and optionally `expected_dip_deg`) at the values already in `config/dronecan_mag.json`. That alone raises quality to 0.35 at Pune without inventing tilt or double-counting offsets. Alternatives: a LEVEL-ONLY `quality_min`, or a clearly separate quality path that does not use the 50 µT placeholder. Lowering `quality_min` globally would also loosen the gate for other sources.

## 7. Claims and secrets — PASS

- `gitleaks` 8.28.0 on `f626fc1..c6fae2b`: **no leaks found** (`gitleaks.txt`).
- Diff of product and docs (14 files, +1442 / −14): no `[HARDWARE-VERIFIED]` or hardware-verified claims. Live DroneCAN is described as **UNVERIFIED SOURCE** / “not proof of verified hardware” / “not hardware-tested”. Position, coordinates, map, speed, course and distance are denied; go-to-direction is display-only, no vehicle control, no cross-track. Evidence: `claims_diff_grep.txt`, `claims_files_grep.txt`. Hits on “position” / “navigation” are CSS `position:sticky`, or existing heading-only disclaimers.
- `build_sample` always sets `source: "hardware"` and never claims `device_verified`. The D8 path then shows UNVERIFIED SOURCE. That is conservative and correct.

## 8. Windows and Linux run steps — PASS (doc nit)

Checked against official PyDroneCAN docs:

- Setup: https://dronecan.github.io/Implementations/Pydronecan/Tutorials/1._Setup/ — SLCAN needs pyserial; Linux names `/dev/ttyACM*` or `/dev/serial/by-id/*`; Windows is a COM port; SocketCAN is Linux-only (`can0`).
- Basic usage: https://dronecan.github.io/Implementations/Pydronecan/Tutorials/2._Basic_usage/ — `dronecan.make_node('/dev/ttyACM0')` or `'vcan0'`; the library picks SLCAN vs SocketCAN from the name; example `bitrate=1000000`. `make_driver` treats `COM*` and `/dev/...` as SLCAN, and `can0` as SocketCAN/PythonCAN. That matches `--source dronecan:COM5`, `dronecan:/dev/ttyACM0`, and `dronecan:can0`.
- Default CAN bitrate in the app is **1_000_000**. PyDroneCAN examples default to 1 Mbps as well. README says 1 Mbps is the rate reported for the user’s MatekL431-GPS v1.7. `slcand -s8` is the usual 1 Mbps SLCAN speed code.
- **Node ID:** DroneCAN node IDs are 1–127 (126–127 reserved for debug tools) — official conventions page above. The app does **not** set a local node ID on `make_node` (anonymous listener). `node=125` is an optional **publisher filter**, not the laptop’s ID. A node ID is not required to listen. 125 is a valid operational ID. Filter range 1–127 is enforced.

**README nit (not a fail):** the Linux example runs both `sudo slcand -o -c -s8 /dev/ttyACM0 can0` and `sudo ip link set can0 up type can bitrate 1000000`. After `slcand`, `can0` is typically already a slcan interface; `type can bitrate` is the native SocketCAN form. The alternative “pass `/dev/ttyACM0` straight to PyDroneCAN” is the path the official tutorial documents and is the cleaner one. Windows COM steps are plausible. The default UI URL `http://127.0.0.1:8080` is the app default; this audit used `--port 0`.

## Defects filed

| ID | Severity | Owner | Summary | Status |
|---|---|---|---|---|
| D15 | MAJOR (usability blocker for go-to-direction on the mag-only laptop path) | T5 | At the shipped Pune WMM field, a level, in-range, rotate-360-only, no-accel DroneCAN sample has quality 0.1986 < 0.3, so the instruction stays “direction unreliable”. heading_core still uses the 50 µT placeholder and treats the stream as NOT_CALIBRATED. | OPEN |
| D16 | MINOR | T5 | A missing SLCAN port prints PyDroneCAN `SerialException` tracebacks to the console; `/api/status` still shows a clean FAULT. | OPEN |
| D17 | MINOR, owner T6 | T6 | From `f626fc1` onwards, `test_t6_claims` Q1a/Q1b failed because they scanned T6 raw evidence (`reports/audit/raw/target_4e1d089/claims_grep*.txt`) that quotes the claim keywords. | **CLOSED** on `dronecan-qa2`: scanner excludes `reports/audit/raw/**`; negative test confirms a temp file outside `raw/` is still flagged. Full repo 735/44/0. |

## Limitations (this feature)

1. Nothing is hardware-verified. Tests and this audit used mocked frames / synthetic vectors only. No CAN-L4-3100, USB-CAN adapter, or CAN bus was used.
2. Level-only: no tilt compensation; `WARN_NO_ACCEL`; UI labelled LEVEL-ONLY.
3. No board-orientation / `COMPASS_ORIENT` rotation (see item 2).
4. Rotate-360 min/max does not recover Z hard-iron on a level yaw (see item 4). No soft-iron. Double-counting if a heading_core calibration is also applied (already in LIMITATIONS 14).
5. WMM value is a core-field model at Pune city coordinates, not a local survey and not exactly Dhayari (0.36 mG difference).
6. F11-style identity does not apply: live DroneCAN has no MSP UID allowlist path and is always UNVERIFIED SOURCE. The `source: "hardware"` field is not proof of hardware (D8).
7. The PM-described 433 mG DroneCAN idle log was not found.
8. Listener is anonymous (no local node ID).
9. ~~Pre-existing `test_t6_claims` self-scan of QA `claims_grep` artifacts~~ — filed as D17 and **CLOSED** on `dronecan-qa2` (exclude `reports/audit/raw/**`).
10. D14 SIGKILL leftover of `/tmp/hm-r-*` is unchanged. L-D3 and F11 on the serial path are unchanged.

## Shared tree

`/workspace/heading-monitor` was `main` at `93f26d5` before and after this work. Product code in this audit was not modified. The original audit report and evidence were committed on local branch `dronecan-qa` (`76a0226`) on top of `c6fae2b`. The D17 fix and this correction live on local branch `dronecan-qa2` on top of `76a0226`. Neither branch was pushed. Shared tree remained `main` at `93f26d5`.

---

## Re-verification of D15/D16 at `cf5d101`

- Date: 2026-12-06, about 16:50–17:04 IST (Asia/Calcutta, UTC+5:30)
- SHA under test: `cf5d10132a0c6d70644188f5a7a0e5e3bcaf87b5` on `feat-dronecan-source`
- Parent: `39a9e4776d7566114ecc4ebbee34bf30a5354012` (dronecan-qa2, D17 fix). One commit: `[ui] D15/D16: DroneCAN quality threshold and clean SLCAN open errors`. Not pushed.
- Method: read-only for product code. Fresh clone `/workspace/audit/dronecan_cf5d101/clone` detached at `cf5d101`. Verdict commit on local branch `dronecan-qa3` in `/workspace/audit/wt_dronecan_qa3`. Did not touch `main` (`/workspace/heading-monitor` still `93f26d5`), `/workspace/wt_dronecan`, `/workspace/wt_target`, `/workspace/audit/wt_dronecan_qa`, or the remote. Private TMPDIR under `/workspace/audit/dronecan_cf5d101/tmp`. App instances used ephemeral ports (42023, 57217, and pytest `--port 0`; never 8080). Free tools only; no spend.
- Environments: system Python 3.13.5 (pytest + numpy; no `dronecan`, no `pyserial`); developer venv `/workspace/venvs/hm-dronecan` used **read-only** (dronecan 1.0.27, pyserial 3.5); private venv `/workspace/audit/venv_dronecan_c6fae2b` (Python 3.13.5, pytest 9.2.0, numpy 2.5.5, jsonschema 4.26.0, pyserial 3.5, dronecan 1.0.27). Cross-source comparison used the existing 39a9e47 tree `/workspace/audit/wt_dronecan_qa` read-only.
- Evidence: `reports/audit/raw/dronecan_cf5d101/` (pytest logs and junit, `d15_reverify.json`, D16 CLI logs, gitleaks, skip explanation, scripts).
- Labels: all results below are **[SIMULATED]** / virtual. Nothing is **[HARDWARE-VERIFIED]**.

### Feature verdict (at `cf5d101`)

**FAIL (virtual scope), pending independent Codex re-verification.**

D15's original mechanism is fixed, and D16 is fixed. The feature still cannot be approved: the documented laptop procedure (keep the sensor level and yaw 360°, then save) produces quality **0.0147** and leaves go-to-direction on **"direction unreliable"** (D18, MAJOR). The developer's 0.70 figure is reproduced only for a field that is actually in-range on both norm and dip, which a level min/max does not deliver. This is not an unconditional fail of the maths, and nothing has been tested on real hardware. The project-level ceiling remains "PASS (virtual scope), pending independent Codex re-verification" and is not reached for this feature while D18 is open.

### Check 1 — Test counts — PASS

| Environment | Result | Time | Notes |
|---|---|---|---|
| system Python 3.13.5 | 669 passed, 54 skipped, 0 failed | 145 s | matches the developer |
| private venv | 739 passed, 44 skipped, 0 failed | 217 s | 1 DeprecationWarning from D16 `fork()` |
| `/workspace/venvs/hm-dronecan` (read-only) | 739 passed, 44 skipped, 0 failed | 227 s | matches the developer |
| `tests/test_t6_*.py` private venv | 174 passed, 0 failed | 110 s | |
| D8 tests (`test_t6_d8_*` + `test_app_d8_*`) | 93 passed, 0 failed | 68 s | |
| `app/tests` system / venvs | 166 passed, 6 skipped / 172 passed | ~37 s | |

No regression against **735 passed / 44 skipped / 0 failed at 39a9e47**. The venv suite gained 4 passed tests: `test_d15_calibrated_in_range_quality_reaches_gate_and_gives_instruction`, `test_d15_uncalibrated_in_range_quality_stays_below_gate`, `test_d15_out_of_range_quality_stays_below_gate_even_if_calibrated`, and `test_d16_missing_slcan_port_logs_one_clean_line_without_traceback`.

**54 vs 44 skips on system Python:** system Python has no `pyserial` and no `dronecan`. The extra 10 skips are dependency skips, not hidden failures: 5 pyserial (`test_t6_d8_bridge`, `test_t6_d8_provenance`, 3 in `test_app_d8_serial_provenance`), 3 dronecan `importorskip` (lines 352, 364, and 512 = D16), and 2 `firmware_bridge/tests/test_bridge_modes.py` serial imports. The other 44 are the documented sim/spec N/A keys, unchanged. Detail: `reports/audit/raw/dronecan_cf5d101/out/skip_explanation.txt`.

### Check 2 — D15 quality measurements — PASS for the claimed samples; FAIL for the documented rotate-360 path (D18)

`make_core_config()` at this SHA sets `expected_field_uT=43.451`, `expected_dip_deg=27.16`, `uncalibrated_quality_factor=0.4`, `no_accel_quality_factor=0.7`. Dip sign **+27.16° is north-hemisphere, field down**, the same convention as heading_core. A north-pointing Pune vector produced `debug.dip_deg=27.16` and `Bz=+19.83 µT`. A level-only stream still has no accelerometer (`NO_ACCEL` remains, factor 0.7). Dip **is used** once `expected_dip_deg` is set (at `c6fae2b` it was left `None` and `q_dip=1`).

Independent measurements (`reports/audit/raw/dronecan_cf5d101/scripts/d15_reverify.py`, private venv):

| Case | quality | >0.3? | instruction | warnings | notes |
|---|---|---|---|---|---|
| A calibrated, in-range, perfect Z (dev's 0.70 case) | **0.70** | yes | `+10° → go LEFT` | `NO_ACCEL` | matches the developer |
| B uncalibrated, in-range, perfect Z | **0.28** | no | `direction unreliable` | `NOT_CALIBRATED`, `NO_ACCEL` | 0.4 × 0.7; correctly stays unreliable |
| C calibrated, out of range (10 µT) | **0.0256** | no | `direction unreliable` | `NO_ACCEL`, `FIELD_MAGNITUDE_OUT_OF_RANGE` | close to the claimed 0.026 |
| D calibrated after **realistic level yaw-360** min/max | **0.0147** | no | `direction unreliable` | `NO_ACCEL`, `DIP_ANGLE_ANOMALY` | D18; dip≈−0.06°, \|B\|≈38.60 µT |
| E uncalibrated after the same level yaw | **0.0059** | no | `direction unreliable` | `NOT_CALIBRATED`, `NO_ACCEL`, `DIP_ANGLE_ANOMALY` | |
| F calibrated after **true 3-axis** offsets | **0.70** | yes | `+10° → go LEFT` | `NO_ACCEL` | a genuine 3-D hard-iron does reach the gate |
| G calibrated, perfect XY, Z forced to 0 | **0.0149** | no | `direction unreliable` | `NO_ACCEL`, `DIP_ANGLE_ANOMALY` | dip=0° |

Level-yaw recovered offsets for true hard-iron `[12.0, −7.5, 4.0] µT` were `[12.05, −7.56, 23.87] µT` (Z error **+19.87 µT ≈ Bv**). After those offsets the heading stayed ≈10° (Z is unused by `atan2(−By, Bx)`), but the norm and dip used by quality are wrong.

D15 as originally filed (placeholder 50 µT, so even a correct in-range Pune field scored 0.1986) is **CLOSED (virtual scope)**. The usability intent of D15 is not met for the procedure the UI still tells the user to run; that is D18.

### Check 3 — Overclaim checks

**(a) Identity calibration is applied only after a real saved flag — PASS, with limitation L-CAL-NO-AGE.**

`finish_minmax_and_save` sets `hard_iron_calibrated=true` and writes the JSON. `load_config`: missing file → flag false; empty `{}` → flag false, offsets `[0,0,0]`; malformed JSON raises `JSONDecodeError`; all-zero offsets with no flag → flag false. The shipped `config/dronecan_mag.json` has `hard_iron_calibrated: false` and zero offsets, so a default install does **not** apply the identity calibration.

A hand-edited `hard_iron_calibrated: true` with zero offsets **would** apply the identity heading_core calibration (`zeros_flag_true_would_apply=true`). There is no `calibrated_at`, age, or location/field fingerprint on the offsets. **`stale_after_s` (default 2.0) is sample freshness**, used by `DroneCANProcessor.is_stale` / the source listener; it is not a calibration-record age or a location-mismatch check. "Stale" in this config therefore does not mean a stale calibration. Filed as limitation **L-CAL-NO-AGE**, not a new defect.

**(b) Is 0.70 honest given the known Z bias? — NO for the documented path; severity MAJOR (D18).**

The 0.70 score in the developer's tests (and in case A) uses a perfect Pune vector whose Z is the correct Bv, plus an identity heading_core calibration that does not itself hide Z. The identity calibration is not a fake field: it only clears `NOT_CALIBRATED` after the source has already subtracted the saved min/max offsets. The dishonesty is elsewhere: LIMITATIONS 14 says "a saved rotate-360 hard-iron is counted as calibrated … so a calibrated, level, in-range stream reaches quality 0.70", and the UI still says "keep the sensor level and rotate through a full yaw" / "Laptop-side, level-only: rotate the sensor once through a full yaw turn". After that procedure the stream is **not** in-range on dip (`DIP_ANGLE_ANOMALY`, dip≈0° vs 27.16°, q=0.0147). The README does mention "A level yaw-spin min/max leaves the Z hard-iron biased; tumble the sensor for a full 3-D estimate", but that sentence does not retract the 0.70 claim for a saved rotate-360.

The Z bias does not affect the level-only heading (Bx, By only). It does affect the norm (\|B\|≈38.60 vs 43.451 µT) and the dip check. Adding `expected_dip_deg=27.16` is what knocks quality well below 0.3; had dip been left unset, the same level-yaw sample would have scored about 0.45 and passed the gate. A true 3-axis / tumble calibration does reach 0.70 (case F).

**(c) 0.4 factor and expected-field/dip override affect only the dronecan source — PASS.**

The same samples were run on both `39a9e47` (`/workspace/audit/wt_dronecan_qa`) and `cf5d101` for `sim`, ingest (stand-in for serial-style Hub without a dronecan `core_config`), and `replay:x`:

| sample | source | quality old → new | heading | core `expected_field` / `dip` / uncal factor |
|---|---|---|---|---|
| 50 µT X, no accel | sim, ingest, replay:x | 0.35 → 0.35 | 0° | all `None` on both commits |
| 50 µT X, with accel | sim, ingest, replay:x | 0.50 → 0.50 | 0° | all `None` |
| Pune, no accel | sim, ingest, replay:x | 0.1986 → 0.1986 | 10° | all `None` |

Nine pairs, all `quality_unchanged` and `config_unchanged`. The Pune no-accel quality on sim/replay/serial stays 0.1986, which is the pre-D15 number: those sources still use heading_core defaults (50 µT placeholder, no expected dip, uncal factor 0.5).

**(d) UI and README still disclose LEVEL-ONLY / not hardware-tested / UNVERIFIED SOURCE — PASS.**

`app/static/index.html` still has the `LEVEL-ONLY (no tilt compensation)` tag, the banner "Nothing here is hardware-verified.", and the DroneCAN cal panel "has **not been hardware-tested**". `app.js` still instructs "keep the sensor level and rotate through a full yaw." README LIMITATIONS 13–14 still say degrees-only, not hardware-verified, level-only, and not hardware-tested. Live DroneCAN remains UNVERIFIED SOURCE (D8 path unchanged; samples still use `source: "hardware"` without allowlisting). No `[HARDWARE-VERIFIED]` claims were found in the diff.

### Check 4 — D16 missing SLCAN port and filter scope — PASS; D16 CLOSED (virtual scope)

Empirical CLI, private venv, ephemeral ports:

- `--source dronecan:/dev/ttyACM_DOES_NOT_EXIST_D16` (port 42023): console has one `ERROR app.dronecan_source: failed to open DroneCAN interface '…'` line, no `Traceback`, no `SerialException`. API `sensor_status=FAULT` with the same reason. Two INFO lines about the SLCAN IO process starting / not adjusting priority are not a traceback. Log: `out/d16_cli_missing_slcan.log`.
- `--source dronecan:can99` (port 57217): one clean ERROR (`[Errno 97] Address family not supported by protocol`), no traceback, API FAULT. Log: `out/d16_cli_can99.log`.

The pytest `test_d16_missing_slcan_port_logs_one_clean_line_without_traceback` passed in both venvs.

Filter narrowness (`_QuietAdapterOpenFilter`): a record is dropped only when `exc_info` is set **and** the logger name starts with `dronecan` or `serial` **and** the message contains `could not open port` or `io process failed`. Measured: matching serial and slcan exception records were dropped; a serial "write failed" exception, an `app.dronecan_source` "could not open port" exception, a matching dronecan message **without** `exc_info`, and an unrelated `app.hub` exception were all kept (`narrow=True`). The filter is installed only around `make_node` and removed after a 0.6 s drain. D16 is **CLOSED (virtual scope)**.

### Check 5 — gitleaks and changed files — PASS (no leaks)

gitleaks 8.28.0 on `39a9e47..cf5d101`: 1 commit, ~16.57 KB scanned, **no leaks**. Report: `out/gitleaks.txt`, `out/gitleaks_report.json` (`[]`).

Files changed (10 files, +320/−40):

```
TEAM_TRACKER.md
app/README.md
app/__main__.py
app/core_adapter.py
app/dronecan_mag.py
app/dronecan_source.py
app/hub.py
app/server.py
app/tests/test_app_dronecan_source.py
config/dronecan_mag.json
```

Product code was not modified by T6.

### Defects and limitations from this re-verify

- **D15** — **CLOSED (virtual scope)**. Original 50 µT / uncalibrated-factor blocker is fixed for a correctly recovered, in-range field (q=0.70, instruction shown). Owner was T5.
- **D16** — **CLOSED (virtual scope)**. Missing SLCAN port is a clean FAULT. Owner was T5.
- **D18** — **OPEN, MAJOR, owner T5.** The documented level rotate-360 path still cannot reach quality 0.3 because a level yaw min/max leaves Z biased by ≈Bv and the new `expected_dip_deg=+27.16` then raises `DIP_ANGLE_ANOMALY` (measured q=0.0147, instruction "direction unreliable"). The 0.70 claim does not describe that path. Suggested directions (for T5, not implemented here): do not set `expected_dip_deg` for a level-only source until a 3-D / tumble calibration exists; or estimate only X/Y offsets on a level yaw and leave Z alone; and/or stop the UI and LIMITATIONS 14 from promising 0.70 after a level rotate-360, and require a tumble before go-to-direction is enabled.
- **L-CAL-NO-AGE** — `hard_iron_calibrated` has no timestamp, age, or location/field fingerprint; `stale_after_s` is sample freshness only; a hand-edited true flag with zero offsets would apply identity calibration.
- Previous limitations still apply: nothing hardware-verified; no 433 mG idle log found; F11 on the serial path; L-D3; D14 SIGKILL leftover `/tmp/hm-r-*`; board orientation not applied; WMM is a model at Pune city coordinates, not a local survey.

### Shared tree (after this re-verify)

`/workspace/heading-monitor` was `main` at `93f26d5` before and after this work. Product code in this audit was not modified. This report and evidence are committed on local branch `dronecan-qa3` on top of `cf5d101`. The branch was not pushed.

---

## Re-verification of D18 at `1f12a1d`

- Date: 2026-12-06, about 17:30–17:39 IST (Asia/Calcutta, UTC+5:30)
- SHA under test: `1f12a1d88318cdb2773851c51235adb95b9ebcb6` on `feat-dronecan-source`
- Parent: `ca794b65b50821cd7ae8ed64ab2298b292441076` (dronecan-qa3). One commit: `[ui] D18: level-yaw hard-iron is X/Y only; skip dip unless 3d`. Not pushed.
- Method: read-only for product code. Fresh clone `/workspace/audit/dronecan_1f12a1d/clone` detached at `1f12a1d`. Verdict commit on local branch `dronecan-qa4` in `/workspace/audit/wt_dronecan_qa4`. Did not touch `main` (`/workspace/heading-monitor` still `93f26d5`), `/workspace/wt_dronecan`, `/workspace/wt_target`, earlier audit worktrees, or the remote. Private TMPDIR; ephemeral ports (never 8080). Free tools only; no spend.
- Environments: system Python 3.13.5 (pytest + numpy; no `dronecan`, no `pyserial`); developer venv `/workspace/venvs/hm-dronecan` used **read-only**; private venv `/workspace/audit/venv_dronecan_c6fae2b`. Cross-source comparison used `/workspace/audit/wt_dronecan_qa3` (`ca794b6`) read-only. Flight-log parse used `/workspace/flightlog/venv` pymavlink 2.4.50 read-only.
- Evidence: `reports/audit/raw/dronecan_1f12a1d/`.
- Labels: measurements below are **[SIMULATED]** / virtual unless marked **[HARDWARE LOG]**. Nothing is **[HARDWARE-VERIFIED]**.

### Feature verdict (at `1f12a1d`)

**PASS (virtual scope), pending independent Codex re-verification.**

D18 is closed for the documented laptop path. D15 and D16 remain closed. There are no new defects. Uncaught Z-only disturbances, tilt heading error, and soft-iron residual error are classified as documented limitations (L-D18-HORIZ, L-D18-TILT, existing “no soft-iron”). This is not an unconditional pass, and nothing has been tested by this app on real hardware. The 433 mG figure is independently confirmed as FC-logged MAG0, which is not the same as the app reading the sensor.

### Check 1 — Test counts — PASS

| Environment | Result | Time |
|---|---|---|
| system Python 3.13.5 | 675 passed, 54 skipped, 0 failed | 158 s |
| private venv | 745 passed, 44 skipped, 0 failed | 219 s |
| `/workspace/venvs/hm-dronecan` (read-only) | 745 passed, 44 skipped, 0 failed | 217 s |
| `tests/test_t6_*.py` private venv | 174 passed | 118 s |
| D8 tests | 93 passed | 74 s |
| `app/tests` system / venvs | 172 passed, 6 skipped / 178 passed | ~40–50 s |

No regression against **739/44/0 at ca794b6** (venv suite +6 passed). Counts match the developer. The extra 10 system-Python skips are the same dependency skips as at cf5d101 (pyserial 5, dronecan 3 including D16, firmware_bridge serial 2). The other 44 are the documented sim/spec N/A keys.

### Check 2 — D18 on the realistic path — PASS; D18 CLOSED (virtual scope)

Same synthesis that produced q=0.0147 at cf5d101: Pune F=43.451 µT, I=+27.16°, hard-iron `[12.0, −7.5, 4.0]` µT, noise σ=0.3 µT, seed 20261206, 361 yaw samples, run through the actual `DroneCANProcessor.finish_minmax_and_save` (default `level_xy`).

| Item | Measured |
|---|---|
| Recovered offsets | `[12.0477, −7.5584, 0.0]` µT |
| Old 3-axis minmax on the same samples (cf5d101 bug) | `[12.0477, −7.5584, 23.8727]` µT |
| `calibration_type` / `calibrated_at` | `level_xy` / `2026-12-06T12:03:54+00:00` (timezone present) |
| CoreConfig | `expected_field_uT=38.661`, `expected_dip_deg=None`, horizontal-norm flag true |
| Quality at heading 10° | **0.69993** (>0.3) |
| Instruction | `+10° → go LEFT` |
| Warnings | `NO_ACCEL` only (no `DIP_ANGLE_ANOMALY`, no `NOT_CALIBRATED`) |
| Heading | 9.927° (residual from the noisy X/Y fit) |

Noiseless 10°-step path (the unit-test path): offsets `[12.0, −7.5, 0.0]`, q=**0.70000**, heading 10.000°, same instruction.

Other gates:

| Case | quality | instruction |
|---|---|---|
| Uncalibrated, in-range | **0.280** | `direction unreliable` |
| level_xy, out-of-range (scale 10/43.451) | **0.0255** | `direction unreliable` |
| Uncalibrated and out-of-range | **0.0102** | `direction unreliable` |

These match the developer's 0.70 / 0.28 / 0.026 / 0.010 figures.

### Check 3 — Can the horizontal-only check hide a bad field?

**(a) Z-only disturbance ±30 µT — not flagged; documented limitation L-D18-HORIZ.**

After a level_xy cal, adding +30, −30, ±20 or +10 µT to Z leaves quality **0.69993** and the instruction `+10° → go LEFT`. No field-norm or dip warning. This is the intended consequence of scoring `|B|h` against H and zeroing Z on the estimator input. README LIMITATIONS 14 and the calibration section state that the field-norm check is horizontal-only unless `calibration_type` is `3d`. Not filed as a defect. A `3d` cal does flag a Z-cancelled vector (`DIP_ANGLE_ANOMALY`, q=0.0147).

**(b) Sensor tilt — large heading error, often uncaught; documented limitation L-D18-TILT.**

Level-only heading after the realistic level_xy cal, 8 headings × pure pitch and pitch+roll:

| Tilt | max \|heading error\| | quality below 0.3 | caught on all headings? |
|---|---|---|---|
| 5° | 3.94° | 0/16 | no |
| 10° | 8.09° | 0/16 | no |
| 20° | 20.38° | 4/16 | no |
| 30° | 37.91° | 6/16 | no |

At 30° pitch+roll, heading error reached −37.9° at heading 0, while several other headings still scored q>0.4 and showed a LEFT/RIGHT instruction (e.g. heading 315°, error −25.7°, q=0.57). Horizontal-norm leakage flags some orientations at 20–30° and misses others. README already says there is no tilt compensation and the UI is labelled LEVEL-ONLY; it does not quote these magnitudes. Classified as a documented limitation, not a new defect.

**(c) Horizontal disturbance — quality-gate threshold between 15% and 20%.**

Fractional error of `|B|h` vs H=38.661 µT, after the same level_xy cal (heading 10°):

| \|ΔH/H\| | quality (approx.) | instruction |
|---|---|---|
| 5% | 0.63 | instructs |
| 10% | 0.48–0.49 | instructs |
| 15% | 0.35 | instructs (just above 0.3) |
| 20% | 0.25 | `direction unreliable` |
| 25% | 0.18 | unreliable |
| 30% | 0.14 | unreliable |

heading_core still uses `field_tolerance_frac=0.15` (make_core_config does not override it). The processor's own `field_norm_ok` uses the config default 0.20. The quality gate crosses 0.3 at about 17% (0.7 / (1+(x/0.15)²) = 0.3 ⇒ x≈17.3%). A 15% soft-iron or nearby-magnet change of the horizontal intensity is therefore **not** enough to hold go-to-direction. That band is consistent with the stated ±20% processor window and the 0.15 heading_core tolerance; not filed as a defect.

**(d) Soft-iron ellipse during calibration — centre fit is reasonable; heading error remains; already documented “no soft-iron”.**

| Soft-iron | recovered X/Y vs true | max \|heading error\| | min quality |
|---|---|---|---|
| axis-aligned 1.3 / 0.8 | +0.006 / −0.079 µT | 13.84° | 0.140 |
| rotated 30°, same stretch | −0.041 / +0.039 µT | 13.82° | 0.140 |
| mild 1.1 / 0.9 | +0.100 / +0.108 µT | 5.94° | 0.476 |

Min/max still finds a usable hard-iron centre. It does not correct the soft-iron heading error, and a strong ellipse can also drop quality below 0.3 at some headings because `|B|h` varies. README already says this laptop method has no soft-iron term. Limitation, not a defect.

### Check 4 — Heading unaffected — PASS

After the realistic level_xy cal, level heading vs truth over 0–359° (5° steps): max |error| **0.1118°**, rms **0.0791°** (the residual of the noisy X/Y fit).

On the same raw samples, ca794b6 recovered the same X/Y and Z=23.87 µT (the D18 bug). Level heading uses only Bx, By, so the heading delta between the two commits is **0.0000°**. PASS.

### Check 5 — Config handling — PASS; L-CAL-NO-AGE updated

- Pre-D18 `hard_iron_calibrated=true` with no `calibration_type` (and Z-absorbing offsets): `is_core_calibrated` is false, hub calibration stays `None`, quality 0.28, `NOT_CALIBRATED`, “direction unreliable”.
- `calibrated_at` includes a timezone (`2026-12-06T12:03:54+00:00` = 17:33:54 IST), parses with `datetime.fromisoformat`, and round-trips from the saved JSON.
- Unknown types (`foo`, `2d`, `LEVEL_XY`, `tumble`, numeric `3`) are not counted as calibrated. `finish_minmax_and_save` raises `ValueError: calibration_type must be 'level_xy' or '3d'`. `load_config` does not raise on an unknown string; it just refuses to treat it as calibrated.
- There is **still no age check**. `calibrated_at` is not read by `is_core_calibrated`. A hand-edited flag plus `calibration_type: level_xy` and a 2010 timestamp (zero offsets) is trusted and scores q=0.70. Flag alone is no longer enough. L-CAL-NO-AGE updated accordingly.
- A `3d` tumble (many pitch/roll/yaw orientations, σ=0.15 µT) recovered offsets `[12.089, −7.586, 3.994]` (Z error −0.006 µT), sets `expected_dip_deg=27.16` and F=43.451, quality **0.6997**, instruction `+10° → go LEFT`. The same cal with Z forced to 0 is `DIP_ANGLE_ANOMALY`, q=0.0147, “direction unreliable”.

### Check 6 — sim / replay / serial (ingest) unchanged vs ca794b6 — PASS

Nine pairs (`sim`, ingest, `replay:x` × 50 µT no-accel, 50 µT with accel, Pune no-accel): quality unchanged (0.35 / 0.50 / 0.1986), headings unchanged, CoreConfig expected field / dip / uncal factor all `None` on both commits.

### Check 7 — README / LIMITATIONS honesty — PASS

UI and README still say LEVEL-ONLY, not tilt-compensated, not hardware-tested, and “Nothing here is hardware-verified.” Live DroneCAN remains UNVERIFIED SOURCE. The cal panel now states that rotate-360 saves `level_xy`, Z stays at `z_offset_uT` (default 0), and a tumble / `3d` cal is required before the dip check. LIMITATIONS 14 cites the measured 0.700000 on the documented realistic path and does not promise 0.70 for a noisy or poorly covered yaw. The 0.70 claim matches what was measured (0.70000 noiseless; 0.69993 with the 0.3 µT noise used in this audit). Horizontal-only norm, no soft-iron, and pre-D18 configs treated as uncalibrated are stated. Z-only and tilt *magnitudes* are not in the README; they are recorded as L-D18-HORIZ and L-D18-TILT.

### Check 8 — 433 mG provenance — PASS as [HARDWARE LOG]

Independent parse of `/workspace/flightlog/log1_00000009.bin` (= `00000009.BIN`, 31,916,032 bytes) with pymavlink 2.4.50 (ArduPilot DataFlash). This is FC-logged data, **not** the heading-monitor app reading the sensor, and is **not** `[HARDWARE-VERIFIED]` of the app.

- `COMPASS_DEV_ID=97539` (`0x17d03`). Decoded with the AP_HAL::Device 24-bit layout (bus_type 3 bits, bus 5, address 8, devtype 8): **bus_type=3 UAVCAN/DroneCAN**, bus=0, **address/node=125**, devtype=1. Matches the claim that MAG0 is the DroneCAN node.
- `COMPASS_USE=1`, `COMPASS_USE2=0`, `COMPASS_USE3=0`. It is the only compass in use. `COMPASS_DEV_ID2=855305` is an I2C device (bus 1, addr 13) that is logged as MAG instance 1 (1000 samples) but is not enabled.
- MAG0 (instance 0) units are milligauss. Idle / quiet figures:
  - first 20 s: n=201, median **432.90 mG**, mean 432.95, stdev 0.48
  - first 30 s: n=301, median **433.00 mG**, mean 433.05, stdev 0.53
  - low current (<1.5 A): n=844, median **433.19 mG**, mean 432.78, stdev 3.22
  - whole log: median 433.40 mG, mean 442.40 (inflated by in-flight current; max 586.6 mG)
- The 433 mG claim is verified for idle MAG0. Versus WMM-2025 F=434.51 mG at Pune: idle median is about **1.3–1.6 mG (0.3%) low**. That is a plausible local / installation offset, not a unit error (434.5 vs 43.3 would have been a gauss/mG mistake; this is not that).

### Check 9 — gitleaks and changed files — PASS (no leaks)

gitleaks 8.28.0 on `ca794b6..1f12a1d`: 1 commit, ~31 KB scanned, **no leaks**.

Files changed (11 files, +579/−83):

```
TEAM_TRACKER.md
app/README.md
app/__main__.py
app/core_adapter.py
app/dronecan_mag.py
app/hub.py
app/server.py
app/static/app.js
app/static/index.html
app/tests/test_app_dronecan_source.py
config/dronecan_mag.json
```

Product code was not modified by T6.

### Defects and limitations from this re-verify

- **D15** — remains **CLOSED (virtual scope)**.
- **D16** — remains **CLOSED (virtual scope)**.
- **D18** — **CLOSED (virtual scope)**. The documented level rotate-360 path reaches quality ≈0.70 and a real go-to-direction instruction. Owner was T5.
- No D19 (or later) filed.
- **L-D18-HORIZ** — Z-only disturbances are not flagged by the horizontal-only check (measured ±30 µT, q stays 0.70). Documented.
- **L-D18-TILT** — tilt can introduce tens of degrees of level-only heading error without consistently dropping quality below 0.3. Documented as no tilt compensation; magnitudes recorded here.
- **L-CAL-NO-AGE** — updated: timezone-stamped `calibrated_at` now exists and round-trips; still no age/expiry or location fingerprint; hand-edited flag+known type is still trusted.
- Previous limitations still apply: nothing hardware-verified by the app; F11 on the serial path; L-D3; D14 SIGKILL leftover `/tmp/hm-r-*`; board orientation not applied; WMM is a core-field model at Pune city coordinates, not a local survey; no soft-iron on the laptop min/max.

### Shared tree (after this re-verify)

`/workspace/heading-monitor` was `main` at `93f26d5` before and after this work. Product code in this audit was not modified. This report and evidence are committed on local branch `dronecan-qa4` on top of `1f12a1d`. The branch was not pushed.
