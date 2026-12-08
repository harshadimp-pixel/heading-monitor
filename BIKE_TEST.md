# Bike test: go-to-direction with the CAN-L4-3100 magnetometer

> **Status: not tested on hardware.** The app and the big turn arrow have only been checked with simulated
> data ([SIMULATED] screenshots in `reports/audit/raw/bike_turn_cue/`). A live DroneCAN link shows the
> **UNVERIFIED SOURCE** badge. Nothing here is verified hardware performance.

## What you need
- MATEKSYS **CAN-L4-3100** magnetometer (RM3100, DroneCAN).
- A **USB-CAN adapter** of the SLCAN / CANable type that supports **1 Mbit/s** (for example Vimdrones, or the
  MKS CANable). An MCP2515 board with an 8 MHz crystal is not suitable: it tops out at 500 kbit/s and does not
  plug into USB.
- A **JST-GH 4-pin (1.25 mm) cable**: 5V, CAN-H, CAN-L, GND. A JST-SM 2.54 mm plug does not fit.
  Check which wire goes to which pin before connecting power; 5V on the wrong pin can damage the sensor.
- A **laptop**, or a **Raspberry Pi with a power bank**, running this app.
- A **phone** as the screen, on the same Wi-Fi or hotspot as the laptop/Pi.

## Mounting
- Mount the sensor **flat** (level) and fixed to the bike so it turns with the bike. The arrow printed on the
  board must point to the front of the bike.
- Keep it **at least 10 cm from metal, wires, the battery and the engine**, as high and as far forward as is
  practical. A steel frame, the engine or the alternator can add a large heading error.
- Do not mount it near phone chargers, USB power banks or speakers (magnets).

## Steps (Linux laptop or Raspberry Pi)
```bash
git clone -b feat-dronecan-source https://github.com/harshadimp-pixel/heading-monitor
cd heading-monitor
pip install dronecan            # optional dependency, only for --source dronecan:...
ls /dev/ttyACM*                 # find the adapter (often /dev/ttyACM0)
```
1. **Calibrate** (bike upright, engine off). Turn the bike slowly through one full circle for 30 s:
   ```bash
   python3 -m app --source dronecan:/dev/ttyACM0,bitrate=1000000,node=125 --dronecan-calibrate-s 30
   ```
   It saves the offsets to `config/dronecan_mag.json` and exits. Calibrate on the bike, in the place where
   the sensor is mounted, so the bike's own iron is included.
2. **Run**, reachable from the phone:
   ```bash
   python3 -m app --source dronecan:/dev/ttyACM0,bitrate=1000000,node=125 --host 0.0.0.0
   ```
3. On the phone, open `http://<pi-or-laptop-ip>:8080` (find the IP with `hostname -I`).
4. In **Go to direction**, type the target bearing (for example `55` for NE) and press **Set target**, or
   point the bike where you want to go and press **Lock this direction**.

Windows laptop: same commands, with `python` and the adapter's COM port, e.g. `dronecan:COM5,bitrate=1000000`.

## What the screen shows
| Situation | Big cue |
|---|---|
| On course (green band, within ±5°) | ✔ check mark, **OK**, green |
| You are to the right of the target (positive error) | big **←** arrow, **+8°**, “go LEFT”, yellow (≤15°) or red |
| You are to the left of the target (negative error) | big **→** arrow, **−5°**, “go RIGHT”, yellow or red |
| Heading quality too low / no heading / no target | grey **?** with “direction unreliable” or “unknown” |

Error = current heading − target, wrapped to (−180°, +180°]. The arrow always points the way to turn.

## Honest limits
- **Level-only heading.** The DroneCAN path has no tilt compensation. Leaning the bike in a turn, or mounting the
  sensor tilted, adds error. At the Pune dip (27°) a 10° tilt gives up to about **6°** of heading error by
  geometry; at higher magnetic inclinations it is larger (about 9° at 40°, about 12.6° at 50° inclination). Treat “10° tilt ≈ 8°
  error” as a rough figure that depends on location.
- **Iron on the bike.** A steel frame, engine, alternator or wiring can shift the heading by many degrees, and the
  shift changes with engine/electrical load. The rotate-360 calibration removes only the constant part at the
  calibration spot.
- Before trusting it, compare the shown heading with a known direction (a phone compass or a map) while stopped.
- Display only: the app does not steer anything and does no GPS navigation. Headings are magnetic unless a
  declination is configured (Pune −0.14°).
- `--host 0.0.0.0` has no login. Use it only on your own hotspot or a trusted network.

## Safety
- **Do not look at the phone while riding.** Put it in a handlebar mount and glance only when stopped, or have a
  passenger read it out.
