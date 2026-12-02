# Case

A simple, tool-free, parametric 3D-printed enclosure written in [build123d](https://build123d.readthedocs.io). The hardware inside is described in [docs/HARDWARE.md](../../docs/HARDWARE.md).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python case.py
```

This writes `out/*.stl` (already oriented flat on the build plate, zero supports needed) and `out/assembly.step` (all printed parts plus rough placeholder blocks for the panel, Pi, HAT, KY-040 module, and cable plugs). Open `assembly.step` in Onshape or Fusion to inspect the fit.

## Design goals

- **No bought fasteners or adapters:** no M3 inserts, M2.5 screws, foam tape, or panel-mount USB-C extension cable. Everything snaps or pegs together using only the nut and washer included with the KY-040 module.
- **Playful rounded silhouette:** 13 mm corner radius with a 45° perimeter bevel on both the front and back edges, plus a smooth dial in the bottom-left with equal 8 mm left and bottom margins.
- **Cables inside & bottom-right power:** the Raspberry Pi mounts rotated 90° CCW in the bottom-right corner with its USB-C power port accessible directly through the lower-right side wall, and 27 mm of clearance above the Pi PCB for pre-attached GPIO DuPont jumper cables.

## Parts

| File | What | Print |
| --- | --- | --- |
| `tray` | Rounded bezel, window, panel pocket, bottom-left KY-040 bushing hole + anti-rotation ribs, lower-right Pi port notch, snap grooves | Face down, no supports |
| `backing_plate` | Drops behind the panel; tapered pegs + snap clips hold the Waveshare HAT | Flat front face down, no supports |
| `back_cover` | Snap-fit back with tapered pegs + snap clips for the Pi (bottom-right) and SoC vents | Outer face down, no supports |
| `knob` | Optional smooth 20 mm push-on dial with nut-hiding counterbore (D-shaft) | Top face down, no supports |
| `stand` | Optional 15° tilted desk cradle matching the rounded case corners | Flat, no supports |

## Assembly (no tools required)

1. Press the Waveshare HAT onto the `backing_plate` pegs until the three edge clips click, then connect the panel's FPC ribbon.
2. Lay the `tray` face down, drop the panel into its pocket, and lay the `backing_plate` + HAT on top.
3. Push the KY-040 encoder shaft through the bottom-left bezel hole (orienting the 5-pin header pointing right, between the two guide ribs) and hand-tighten its included washer and M7 nut on the front. Push on the `knob`.
4. Pre-attach the jumper wires (HAT 9-pin cable + KY-040 5-wire DuPont leads) to the Raspberry Pi GPIO header, then press the Pi onto the `back_cover` pegs until its three edge clips click.
5. Align the `back_cover` lip with the `tray` and press around the perimeter until the four snap tabs click into place. Plug USB-C power into the lower-right side port.

## Before printing

Measure your parts and check these constants at the top of `case.py`:

- `KNOB_SHAFT_TYPE`: `"d"` (flat-sided 6 mm D-shaft) or `"round"` (knurled 6 mm shaft)
- `KY040_*`: verify your KY-040 PCB width (`<= 20 mm`) and in-plane pin reach
- `ACTIVE_OFFSET_Y` and `FPC_X`: verify where your panel's active area and ribbon actually sit
- `GPIO_PLUG_H` and `KY040_RIGHT_PLUGS`: jumper plug heights/lengths vary slightly by brand
