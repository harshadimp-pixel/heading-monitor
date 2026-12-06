# Independent audit: `feat-dronecan-source` at `c6fae2b`

- Auditor: T6 (Testing & Technical Auditor)
- Date: 2026-12-06, about 16:02–16:19 IST (Asia/Calcutta, UTC+5:30)
- Branch under test: `feat-dronecan-source` at `c6fae2b18d11fa990f39f598bba96263cd1bedad`
- Parent: `f626fc1` (target-heading audit). Not pushed. Not on `main`.
- Method: read-only for product code. Fresh clone `/workspace/audit/dronecan_c6fae2b/clone` detached at `c6fae2b`. Verdict commit is on local branch `dronecan-qa` in worktree `/workspace/audit/wt_dronecan_qa`. Did not touch `main` (`/workspace/heading-monitor` still `93f26d5`), `/workspace/wt_dronecan`, `/workspace/wt_target`, or the remote. Private TMPDIR under `/workspace/audit/dronecan_c6fae2b/`. App instances used `--port 0` (observed 34995 and 41135; never 8080). Free tools only; no spend.
- Environments: system Python 3.13.5 (pytest + numpy; no `dronecan`, no `pyserial`); developer venv `/workspace/venvs/hm-dronecan` used **read-only** (Python 3.13.5, pytest 9.2.0, numpy 2.5.5, pyserial 3.5, dronecan 1.0.27, pygeomag 1.1.0); private venv `/workspace/audit/venv_dronecan_c6fae2b` (same plus jsonschema 4.26.0).
- Evidence: `reports/audit/raw/dronecan_c6fae2b/`.
- Labels: all results below are **[SIMULATED]** / virtual. Nothing is **[HARDWARE-VERIFIED]**. The `/workspace/hwsrc/RM3100-RM2100-Sensor-Suite-User-Manual.pdf` file is a captcha page and was not cited.

## Feature verdict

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
