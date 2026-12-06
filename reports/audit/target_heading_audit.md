# T6 audit: display-only go-to-direction (feat-target-heading @ 4e1d089)

Auditor: Testing & Technical Auditor (T6).  
Date: 2026-12-06, ~14:47–14:57 IST (Asia/Calcutta).  
Code under test: fresh `git clone` of `/workspace/heading-monitor`, detached at **4e1d089aa5b1ff1d3a0a8bdf34e990992a506b65** (UI commit on top of d14-qa2 `02ec277`). Porcelain-clean. The shared tree was left on `main` at `93f26d5`. `/workspace/wt_target` was not touched. Nothing was pushed.

Environment: private venv `/workspace/audit/venv_target_4e1d089` (Python 3.13.5, numpy 2.5.5, pytest 9.2.0, jsonschema 4.26.0, pyserial 3.5) and system Python 3.13.5 (pytest + numpy, **no pyserial**). Private TMPDIR under `/workspace/audit/target_4e1d089/`, never `/tmp/hm-venv`. App instances used `--port 0` (ephemeral; observed ports 41339, 45695, 42539, 40977, 42367 — never 8080). Google Chrome 156.0.8078.47 headless with the app's `_cdp.py` private launch dir. Free tools only; no spend.

Evidence: `reports/audit/raw/target_4e1d089/`.

**Feature verdict: PASS (virtual scope), pending independent Codex re-verification.** This is not unconditional. Nothing is hardware-verified. No new defect (no D15).

## Diff vs 02ec277

13 files, +746 / −26 (see `raw/target_4e1d089/diff_stat_02ec277_4e1d089.txt`):

- Product: `app/target_heading.py` (new), `app/__main__.py`, `app/hub.py`, `app/server.py`, `app/static/{app.js,index.html,style.css}`, `config/target_heading.json` (new).
- Tests: `app/tests/test_app_target_heading.py` (new), `app/tests/test_app_ui_headless.py`.
- Docs/tracker: `app/README.md` (LIMITATIONS 13), `TEAM_TRACKER.md`.
- Screenshot: `reports/screenshots/t5_target_heading_sim.png`.

gitleaks 8.28.0 on `02ec277..4e1d089`: **0 findings** (`gitleaks_diff_redacted.json` is `[]`).

## Item-by-item

### 1. Test counts — PASS

The UI figures refer to **`app/tests`** (baseline at 02ec277 / 68e8d13 was 92 passed / 3 skipped on system Python and 95 passed in the pyserial venv; 46 new tests in this commit).

| Run | Result | Evidence |
|---|---|---|
| `pytest app/tests`, system Python 3.13.5 (no pyserial) | **138 passed, 3 skipped, 0 failed** | `pytest_app_tests_sys.log`. The 3 skips are `app/tests/test_app_d8_serial_provenance.py` (pyserial not installed). |
| `pytest app/tests`, private venv with pyserial 3.5 | **141 passed, 0 skipped, 0 failed** | `pytest_app_tests_venv.log` |
| Full repo, private venv | **707 passed, 44 skipped, 0 failed** | `pytest_full_venv.log`, `junit_full_venv.xml`. 707 = 661 at 02ec277 + 46 new tests; same 44 N/A spec skips as before. |

T6 independently also counted, from the full-suite JUnit: `tests/test_t6_*` **173 passed / 0 skipped / 0 failed**; tests whose names include `d8` **138 / 0 / 0**; new `test_app_target_heading.py` 45 / 0 / 0; headless file 8 / 0 / 0 (was 7, plus one go-to-direction test).

### 2. Sign and wrap — PASS

Independent `signed_error` / `format_instruction` checks (and a 1°×1° grid of 129,600 heading/target pairs) agree with a separately written wrap into **(−180, 180]**:

| heading | target | error | instruction |
|---|---|---|---|
| 1 | 359 | **+2** | +2° → go LEFT |
| 359 | 1 | **−2** | −2° → go RIGHT |
| 0 | 0 | 0 | on target |
| 180 | 0 | **+180** (never −180) | +180° → go LEFT |
| 0 | 180 | **+180** | +180° → go LEFT |
| 35.3 | 4.1 | +31.2 | +31° → go LEFT |

The grid produced +180, never −180, and no values outside (−180, 180].

**Positive = LEFT is physically correct** for a compass heading that increases clockwise: if heading is clockwise of the target, the shortest turn back to the target is counter-clockwise (LEFT). The UI copy in `index.html` (“Positive error means the current heading is clockwise of the target: go LEFT”) and the instruction string agree with the arrow/text in the screenshots. The ±180 tie is a documented convention (stored as +180, “go LEFT”).

### 3. Hysteresis and band edges — PASS

Config is `config/target_heading.json`: green 5°, yellow 15°, hysteresis 1°, quality_min 0.3, on_target 0.5. Without hold: |error| ≤5 is green, ≤15 yellow, else red, at both signs, including 5.00 green, 5.01 yellow, 15.00 yellow, 15.01 red, 16 red.

Leaving a band uses threshold + hysteresis, inclusive: from green, 5.5 and **6.00 stay green**, 6.01 becomes yellow; from yellow, 15.5 and **16.00 stay yellow**, 16.01 becomes red. Entering a tighter band uses the inner threshold with no extra delay (5.00 from yellow → green; 15.00 from red → yellow). The same holds for negative errors (the band uses |error|).

Quality **exactly 0.3** is reliable (`quality < quality_min` is the poor-quality test). 0.2999999 and 0.2 show “direction unreliable”; the numeric error is still returned. Observation (not a defect): `quality is None` is treated as reliable.

### 4. Lock and invalid input — PASS

- No heading: `target_lock_available` is false, `lock_target()` raises “no heading available”, API `POST /api/target {"lock": true}` returns **409**. The Lock button starts disabled (`index.html`).
- Stale heading (default `stale_after_s` = 2.0 s; also checked via API with `--stale 1.0`): lock unavailable, instruction **unknown**, API lock 409.
- Poor-quality but fresh heading: lock **remains available** (lock checks freshness only, not `quality_min`). The instruction is “direction unreliable”. After lock, the instruction stays “direction unreliable”. This matches the written claim (“disabled when there’s no heading”) and is recorded as a limitation, not a defect.
- Typed input: 360 is stored as 0. 0 and 4.1 are accepted. **−1, 361, NaN, inf, empty string, `"NaN"`, `"north"`, `None`, `True`** are rejected by `parse_bearing`. The API returns **400** for −1, 361, and non-numeric values (`""`, `"NaN"`, `"north"`). The page does not POST an empty/NaN field (it alerts “Enter a target bearing in degrees (0–360).”). Out-of-range numbers are POSTed and the API error is alerted.

A live heading of ~35.3° with target 4.1 produced `target_error_deg` +31.2, instruction “+31° → go LEFT”, band red.

### 5. Replay of old JSONL and schema — PASS

`sim/examples/static_10hz_5s_seed42.jsonl` has no `target_deg` / `target_error_deg` (confirmed on the first record). `--source replay:<that file>` started, produced records, source stayed **sim**, no hardware label was invented, instruction was “unknown” until a target was set.

CSV recordings and `/api/export.csv` append `target_deg` and `target_error_deg` as the last two columns (`CSV_COLUMNS[-2:]`); existing columns stay first. After the target was cleared, those cells were empty. JSONL stores the fields under `meta.target_deg` / `meta.target_error_deg` and remains a contract Sample (`source` + `mag_uT` present), so it is still replayable. No pre-existing hardware-labelled JSONL was found outside audit raw logs; D6/D8 coverage is in item 6.

### 6. Simulated data is not labelled as hardware — PASS

Ingest of `source:"sim"` with a target set: record and `latest_sample_source` stayed **sim**; the headless badge was **SIMULATED**. Ingest of `source:"hardware"` (no allowlist / not serial) stayed `source:"hardware"` with `device_verified is False`. UI evidence banner: “[SIMULATED] Values come from the simulator. They are not hardware measurements.”

Full-suite D8 and T6 provenance tests all passed (item 1). The D8 badge path is unchanged by this feature.

### 7. README limitations and claims — PASS

`app/README.md` LIMITATIONS 13 states the mode is degrees only, display only, not hardware-verified; it does not compute cross-track distance, a ground track, or a waypoint. The on-page note and the feature section say the same, and that the D8 badge is unchanged. Config thresholds are described as defaults, “not a certified navigation tolerance.”

A keyword scan of the feature diff and of the docs (see `claims_grep.txt`, `claims_grep_tight.txt`) found **no new claim** of GPS-independent navigation, position, or distance measurement. Mentions of navigation, waypoint, cross-track, position and “hardware-verified” in the new text are disclaimers (“is not …”, “nothing here is hardware-verified”). Broader repo mentions are the same existing disclaimers T6 has already accepted (GPS availability only, dead-reckoning examples in docs/math as error analysis, N/A spec skips).

### 8. Screenshot vs behaviour — PASS

UI-committed image: `reports/screenshots/t5_target_heading_sim.png` (copied as `t5_target_heading_sim_committed.png`). It shows `--source sim:tilted_spin`, badge SIMULATED, heading **35.3° NE**, target **4.1**, deviation **+31.2°**, instruction **+31° → go LEFT** in the red band, quality 0.38, green target chevron near 4° and cyan needle near 35°. That arithmetic and LEFT convention are correct.

T6 headless captures (1440×1713, same viewport family):

- `t6_target_heading_ingest_35p3_target_4p1.png` — ingest of a 35.3° sim sample, target 4.1. DOM: badge SIMULATED, heading 35.3° NE, target input 4.1, error +31.2°, instruction “+31° → go LEFT”, band red, lock enabled. Layout, numbers, colours and disclaimer text match the committed shot. Expected differences: level sensor (roll/pitch 0, quality 0.50) and `transport: ingest`, because this run is a controlled ingest, not live `tilted_spin`.
- `t6_target_heading_sim_tilted_spin_target_4p1.png` — same `--source sim:tilted_spin` as the committed shot, target 4.1, taken at a later moment (heading 16.0° NNE, error +11.9°, instruction “+12° → go LEFT” in **yellow**, which is correct for |error| between 5° and 15°). Badge SIMULATED, quality 0.38, roll/pitch ~20.5° / −14.1° (committed shot: 20.9° / −14.4°). Layout and copy match.

A first ingest screenshot attempt failed because samples went stale (2 s) while Chrome started (and a feeder thread was mis-invoked). It was rerun with `--stale 60` and a working feeder; that run is the evidence above. Chrome and `/tmp/hm-r-*` were removed afterwards.

## Defects

None. No D15 opened.

## Limitations (this feature)

- Display-only, degrees only; no vehicle control, no cross-track metres, no waypoint, no position or distance. Nothing is hardware-verified.
- Lock is disabled when there is no heading and when the heading is stale. It stays enabled for a **fresh but poor-quality** heading; the instruction then reads “direction unreliable”.
- `quality is None` is treated as reliable.
- The ±180 wrap boundary is stored as +180 and shown as “go LEFT” (documented convention).
- Leaving a colour band happens only after threshold + hysteresis (6.00 stays green, 16.00 stays yellow).
- Pre-existing, not introduced here: F11 (spoofable UID), L-D3 (quantised frozen-mag gaps), D14 SIGKILL may leave a `/tmp/hm-r-*` dir, no hardware logs.

## Verdict

All eight requested items **PASS**. Overall feature verdict remains capped at **PASS (virtual scope), pending independent Codex re-verification**. Nothing is hardware-verified.
