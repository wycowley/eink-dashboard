# Case

A parametric 3D-printed enclosure written in [build123d](https://build123d.readthedocs.io). The layout is described in [docs/HARDWARE.md](../../docs/HARDWARE.md).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python case.py
```

This writes `out/*.stl`, already in print orientation, and `out/assembly.step`. The STEP file holds all parts in place plus rough blocks for the panel, Pi, HAT and encoder. Open it in Onshape or Fusion to look around, or install `ocp_vscode` for a live viewer in VS Code. The script also warns when a bought part clashes with a printed one or the case is too big for a 220 mm bed.

## Parts

| File | What | Print |
| --- | --- | --- |
| `tray` | Front bezel, walls, corner bosses, panel rim, knob hole, vents, mic opening, port and power notches | Face down, no supports |
| `back_cover` | Pi and HAT standoffs, zip-tie anchors, vents, keyholes for wall hanging | Outer face down |
| `backing_plate` | Clamps the panel to the bezel through foam tape | Flat |
| `mic_plug` / `mic_grille` | Friction-fit insert for the mic opening; the grille has a 3 mm LED hole | Flange down |
| `knob` | Push-on cap for a D-shaft encoder | Top face down |
| `stand` | Desk cradle tilted 15° | Flat |

## Hardware

- 4 × M3 heat-set inserts (4 mm hole) and 4 × M3×8 screws for the back cover
- 8 × M2.5×5 self-tapping screws for the Pi and HAT standoffs
- 4 × M2×4 self-tapping screws for the backing plate
- About 1 mm foam tape between the panel and the backing plate

## Before printing

Measure your parts and edit the constants at the top of `case.py`. Check these first:

- `ACTIVE_OFFSET_Y` and `FPC_X`: where the panel's active area and ribbon actually sit
- `ENC_TAB_OFFSET`: the encoder's anti-rotation tab (or set `ENC_TAB = False` and snip the tab)
- `HAT_STANDOFF_H`: must clear the HAT's 40-pin socket
- `PI_PARTS_H`: the tallest part on your Pi

Print a fit test first. Set `DEPTH` to about 6, print only the tray, and drop the panel and encoder in.
