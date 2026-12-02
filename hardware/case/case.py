"""Parametric tool-free enclosure for the e-ink dashboard (build123d).

    python case.py          # writes out/*.stl (print orientation) and out/assembly.step

Assembly frame: x right and y up as seen from the front, front face at z=0,
back face at z=-DEPTH. Every size is in mm. Measure your parts and edit the
constants below; everything else is derived from them.
"""

from pathlib import Path

from build123d import (
    Align,
    Box,
    BuildLine,
    BuildSketch,
    Circle,
    Compound,
    Cone,
    Cylinder,
    Line,
    Part,
    Plane,
    Pos,
    Rectangle,
    RectangleRounded,
    Rot,
    SlotOverall,
    export_step,
    export_stl,
    extrude,
    make_face,
)

OUT = Path(__file__).parent / "out"
C, MIN, MAX = Align.CENTER, Align.MIN, Align.MAX

# --- Bought parts (measure yours) -------------------------------------------

# Waveshare 7.5" V2 raw panel; the FPC leaves the bottom long edge.
PANEL_W, PANEL_H, PANEL_T = 170.2, 111.2, 1.18
ACTIVE_W, ACTIVE_H = 163.2, 97.92
ACTIVE_OFFSET_Y = 2.9  # active area center above panel center
FPC_W = 36.0
FPC_X = 0.0  # FPC center relative to panel center

# Raspberry Pi 4/5, holes from the bottom-left corner in its standard top view
# (GPIO on top, USB/Ethernet on the right, USB-C on the bottom).
# Mounted rotated 90° CCW in the bottom-right corner of the case so USB-C plugs
# into the lower-right side and GPIO faces left toward the HAT and KY-040.
PI_W, PI_H, PI_PCB_T = 85.0, 56.0, 1.6
PI_HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]
PI_HOLE_D = 2.7
PI_PARTS_H = 16.5  # tallest part above the PCB
PI_STANDOFF_H = 4.0
PI_USBC_X = 11.2  # USB-C center from the PCB's left edge
# GPIO header plus female DuPont jumper housings (~14.5 mm) and generous bend room.
GPIO_X0, GPIO_X1, GPIO_Y0, GPIO_Y1 = 7.0, 58.0, 49.5, 54.5
GPIO_PLUG_H = 25.0

# Waveshare e-Paper driver HAT (Pi Zero footprint), mounted on the back of the
# backing plate right above the FPC. Its 40-pin socket faces the plate.
HAT_W, HAT_H, HAT_PCB_T = 65.0, 30.2, 1.6
HAT_HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 26.7), (61.5, 26.7)]
HAT_HOLE_D = 3.0
HAT_PARTS_H = 9.0  # 9-pin cable plug and wire bend
HAT_STANDOFF_H = 10.0  # clears the ~8.5 mm underside 40-pin socket
HAT_FPC_GAP = 2.0  # HAT bottom edge above the panel bottom edge

# KY-040 rotary encoder breakout module, mounted horizontally in the bottom-left
# chin with its 5 in-plane pins pointing right (+x) toward the HAT and Pi.
ENC_BUSHING_D = 7.0  # M7 x 0.75 threaded bushing
KY040_W = 20.0  # PCB width along y (fits 18-19.5 mm modules)
KY040_LEFT_PCB = 12.0  # shaft center to non-pin (-x) PCB edge
KY040_RIGHT_PCB = 21.0  # shaft center to pin-side (+x) PCB edge
KY040_RIGHT_PLUGS = 46.0  # shaft center to end of pins + DuPont plugs + wire bend
KY040_DEPTH = 15.0  # depth behind the bezel's inner face
ENC_SHAFT_D = 6.0
ENC_SHAFT_FLAT = 4.5  # D-shaft: diameter across the flat

# --- Case ---------------------------------------------------------------------

WALL = 2.6
FRONT_T = 2.0
BACK_T = 2.4
CORNER_R = 13.0  # playful outer corner radius
EDGE_CHAMFER = 2.0  # 45° outer front/back bevel (prints support-free)
WINDOW_R = 5.0
WINDOW_CHAMFER = 1.2
SIDE_MARGIN = 7.5  # panel-to-outer-edge margin (keeps solid corners around CORNER_R)
CLEAR = 0.4  # fit clearance around printed-to-bought interfaces
PANEL_POCKET_D = 1.6  # > PANEL_T so the backing plate never pinches the glass
PLATE_T = 1.6
GAP = 2.0  # minimum internal air gap between stacked parts

KNOB_D, KNOB_H = 20.0, 14.0
KNOB_BEZEL = 8.0  # equal outer margin on both the left and bottom of the knob
KNOB_SHAFT_TYPE = "d"  # "d" for D-shaft, "round" for knurled/round 6 mm shaft

PORT_NOTCH = True  # open the lower-right wall for Pi USB-C & micro-HDMI

# Snap-fit cover tabs (top and bottom walls, well inside the straight edges).
SNAP_XS = (-45.0, 45.0)
LIP_H = 5.5
LIP_T = 2.0
LIP_CLEAR = 0.25

# Gentle retainer pillars on the back cover (stay 0.3 mm clear of backing plate).
PILLAR_D = 6.0
PILLAR_CLEAR = 0.3
PILLARS = [(-65.0, 48.0), (70.0, 54.0), (-65.0, -5.0), (-58.0, -32.0)]

STAND_TILT = 15.0  # degrees back from vertical
STAND_W, STAND_L = 80.0, 62.0
STAND_SLOT_Z = 8.0

# --- Derived ------------------------------------------------------------------

IN_R = CORNER_R - WALL
W = PANEL_W + 2 * (CLEAR + SIDE_MARGIN)
IN_X = W / 2 - WALL

KNOB_INSET = KNOB_BEZEL + KNOB_D / 2
# Inner chin fits the knob inset plus the upper half of KY-040 + top guide rib.
CHIN_INNER = (KNOB_INSET - WALL) + KY040_W / 2 + 0.3 + 1.7
CHIN = WALL + CHIN_INNER + CLEAR
H = SIDE_MARGIN + CLEAR + PANEL_H + CHIN
IN_Y = H / 2 - WALL

PANEL_TOP = H / 2 - SIDE_MARGIN - CLEAR
PANEL_BOTTOM = PANEL_TOP - PANEL_H
PANEL_CY = (PANEL_TOP + PANEL_BOTTOM) / 2
KNOB_X = -W / 2 + KNOB_INSET
KNOB_Y = -H / 2 + KNOB_INSET

PANEL_BACK_Z = -(FRONT_T + PANEL_T)
PLATE_FRONT_Z = -(FRONT_T + PANEL_POCKET_D)
PLATE_BACK_Z = PLATE_FRONT_Z - PLATE_T

PI_STACK = PI_STANDOFF_H + PI_PCB_T + max(PI_PARTS_H, GPIO_PLUG_H)
HAT_STACK = HAT_STANDOFF_H + HAT_PCB_T + HAT_PARTS_H
INNER_DEPTH = max(
    -PLATE_BACK_Z + GAP + PI_STACK,
    -PLATE_BACK_Z + HAT_STACK + GAP,
    FRONT_T + KY040_DEPTH + GAP,
)
DEPTH = round(INNER_DEPTH + BACK_T, 1)
RIM_Z = -(DEPTH - BACK_T)

# Rotated 90° CCW at bottom-right: footprint is PI_H (56) wide by PI_W (85) tall.
PI_X0 = IN_X - 1.5 - PI_H
PI_Y0 = -IN_Y + IN_R + 0.5  # clear of the rounded bottom-right corner
HAT_X0 = FPC_X - HAT_W / 2
HAT_Y0 = PANEL_BOTTOM + HAT_FPC_GAP


def pi_xy(u: float, v: float) -> tuple[float, float]:
    """Map Pi local coords (u along 85 mm length, v along 56 mm width) to case XY."""
    return PI_X0 + (PI_H - v), PI_Y0 + u


def box(x0, x1, y0, y1, z0, z1):
    """Axis-aligned box from min/max corners."""
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(
        abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)
    )


def slab(sketch, z_front, z_back):
    """Extrude a 2D sketch on XY between two z levels (z_back < z_front)."""
    return Pos(0, 0, z_back) * extrude(sketch, amount=z_front - z_back)


def cyl(x, y, d, z_front, z_back):
    """Vertical cylinder spanning between two z levels."""
    return Pos(x, y, min(z_front, z_back)) * Cylinder(
        d / 2, abs(z_front - z_back), align=(C, C, MIN)
    )


def union(parts):
    out = parts[0]
    for p in parts[1:]:
        out += p
    return out


def peg_standoff(x, y, z_base, standoff_h, peg_d, direction) -> Part:
    """Cylindrical standoff with a tapered tool-free locating peg."""
    z_top = z_base + direction * standoff_h
    z_peg = z_top + direction * 1.8
    s = cyl(x, y, 6.0, z_base, z_top)
    s += cyl(x, y, peg_d, z_top, z_peg)
    r_tip = max(peg_d / 2 - 0.4, 0.3)
    if direction > 0:
        s += Pos(x, y, z_peg) * Cone(peg_d / 2, r_tip, 0.4, align=(C, C, MIN))
    else:
        s += Pos(x, y, z_peg - 0.4) * Cone(r_tip, peg_d / 2, 0.4, align=(C, C, MIN))
    return s


def pcb_clip(cx, cy, axis, side, z_base, standoff_h, pcb_t, direction, width=5.0) -> Part:
    """Compliant PCB edge snap-clip. Prints support-free when `direction` points up.

    axis: 'x' if clip spans along x (retains a top/bottom PCB edge at cy);
          'y' if clip spans along y (retains a left/right PCB edge at cx).
    side: +1 if the clip stands on the + side of the PCB edge, -1 on the - side.
    """
    wall_t = 1.5
    gap = 0.3
    hook = 0.9

    with BuildSketch(Plane.XZ) as sk:
        with BuildLine():
            pts = [
                (0, 0),
                (-wall_t, 0),
                (-wall_t, direction * (standoff_h + pcb_t + 2 * hook)),
                (0, direction * (standoff_h + pcb_t + 2 * hook)),
                (hook, direction * (standoff_h + pcb_t + hook)),
                (0, direction * (standoff_h + pcb_t)),
                (0, 0),
            ]
            for a, b in zip(pts, pts[1:]):
                Line(a, b)
        make_face()

    clip_local = extrude(sk.sketch, amount=width / 2, both=True)
    if axis == "x":
        rot_z = -90 if side > 0 else 90
        return Pos(cx, cy + side * gap, z_base) * Rot(0, 0, rot_z) * clip_local
    rot_z = 180 if side > 0 else 0
    return Pos(cx + side * gap, cy, z_base) * Rot(0, 0, rot_z) * clip_local


# --- Parts --------------------------------------------------------------------


def tray() -> Part:
    """Front bezel, playful rounded walls, and snap grooves. Prints face down."""
    # Outer shell with 45° front bevel
    t = Pos(0, 0, -EDGE_CHAMFER) * extrude(
        RectangleRounded(W, H, CORNER_R), amount=EDGE_CHAMFER, dir=(0, 0, 1), taper=45
    )
    t += slab(RectangleRounded(W, H, CORNER_R), -EDGE_CHAMFER, RIM_Z)

    # Main inner cavity behind the backing plate
    t -= slab(RectangleRounded(2 * IN_X, 2 * IN_Y, IN_R), PLATE_FRONT_Z, RIM_Z - 1)

    # Panel locating pocket
    t -= box(
        -PANEL_W / 2 - CLEAR,
        PANEL_W / 2 + CLEAR,
        PANEL_BOTTOM - CLEAR,
        PANEL_TOP + CLEAR,
        -FRONT_T + 0.01,
        PLATE_FRONT_Z - 0.01,
    )

    # Chin cavity (leaves a 1.5 mm retaining rib under the panel on both sides of the FPC)
    chin_space = slab(
        RectangleRounded(2 * IN_X, 2 * IN_Y, IN_R), -FRONT_T + 0.01, PLATE_FRONT_Z - 0.01
    ) & box(-IN_X - 1, IN_X + 1, -IN_Y - 1, PANEL_BOTTOM - CLEAR - 1.5, 0, PLATE_FRONT_Z - 1)
    t -= chin_space

    # FPC fold slot connecting panel pocket to chin
    t -= box(
        FPC_X - FPC_W / 2 - 3.0,
        FPC_X + FPC_W / 2 + 3.0,
        PANEL_BOTTOM - 4.0,
        PANEL_BOTTOM + 1.0,
        -FRONT_T + 0.01,
        PLATE_FRONT_Z - 0.01,
    )

    # Display window with playful rounded corners and 45° front chamfer
    win_w, win_h = ACTIVE_W + 1.0, ACTIVE_H + 1.0
    win_y = PANEL_CY + ACTIVE_OFFSET_Y
    t -= slab(Pos(0, win_y) * RectangleRounded(win_w, win_h, WINDOW_R), 1, -FRONT_T - 0.5)
    ch = WINDOW_CHAMFER
    t -= Pos(0, win_y, 0.001) * extrude(
        RectangleRounded(win_w + 2 * ch, win_h + 2 * ch, WINDOW_R + ch),
        amount=ch,
        dir=(0, 0, -1),
        taper=45,
    )

    # KY-040 bushing hole and internal PCB anti-rotation guide ribs (pins point right)
    t -= cyl(KNOB_X, KNOB_Y, ENC_BUSHING_D + 0.4, 1, -FRONT_T - 1)
    guide_z0, guide_z1 = -FRONT_T + 0.01, -FRONT_T - 10.5
    t += box(KNOB_X - 4.0, KNOB_X + 12.0, -IN_Y - 0.1, KNOB_Y - KY040_W / 2 - 0.3, guide_z0, guide_z1)
    t += box(
        KNOB_X - 4.0,
        KNOB_X + 12.0,
        KNOB_Y + KY040_W / 2 + 0.3,
        PANEL_BOTTOM - CLEAR,
        guide_z0,
        guide_z1,
    )

    # Lower-right wall: notch for Pi's USB-C power & micro-HDMI ports, open to the rim
    if PORT_NOTCH:
        top = RIM_Z + PI_STANDOFF_H + PI_PCB_T + 10.5
        t -= box(IN_X - 1, W / 2 + 1, PI_Y0 + 3.0, PI_Y0 + 60.0, top, RIM_Z - 1)

    # Internal 45° V-grooves for tool-free snap-fit back cover
    for sx in SNAP_XS:
        for sy in (-1, 1):
            groove = (
                Pos(sx, sy * IN_Y, RIM_Z + 3.0)
                * Rot(45, 0, 0)
                * Box(16.0, 1.1, 1.1)
            )
            t -= groove

    return t


def backing_plate() -> Part:
    """Holds the panel lightly in its pocket and carries the HAT tool-free."""
    plate_sketch = RectangleRounded(2 * IN_X - 0.8, 2 * IN_Y - 0.8, IN_R - 0.4)
    p = slab(plate_sketch, PLATE_FRONT_Z, PLATE_BACK_Z) & box(
        -IN_X - 1, IN_X + 1, PANEL_BOTTOM, IN_Y + 1, PLATE_FRONT_Z + 1, PLATE_BACK_Z - 1
    )

    # Room for the FPC to fold back
    p -= box(
        FPC_X - FPC_W / 2 - 3.0,
        FPC_X + FPC_W / 2 + 3.0,
        PANEL_BOTTOM - 1.0,
        PANEL_BOTTOM + 2.0,
        PLATE_FRONT_Z + 1.0,
        PLATE_BACK_Z - 1.0,
    )

    # Tool-free HAT mount: 4 tapered locating pegs + 3 edge snap-clips
    for hx, hy in HAT_HOLES:
        p += peg_standoff(
            HAT_X0 + hx, HAT_Y0 + hy, PLATE_BACK_Z, HAT_STANDOFF_H, HAT_HOLE_D - 0.35, direction=-1
        )
    p += pcb_clip(HAT_X0 + 10.5, HAT_Y0, "x", -1, PLATE_BACK_Z, HAT_STANDOFF_H, HAT_PCB_T, -1)
    p += pcb_clip(HAT_X0 + 54.5, HAT_Y0, "x", -1, PLATE_BACK_Z, HAT_STANDOFF_H, HAT_PCB_T, -1)
    p += pcb_clip(HAT_X0 + 10.5, HAT_Y0 + HAT_H, "x", 1, PLATE_BACK_Z, HAT_STANDOFF_H, HAT_PCB_T, -1)
    return p


def back_cover() -> Part:
    """Tool-free snap-fit cover carrying the Pi at bottom-right. Prints outer face down."""
    back = -DEPTH
    # Outer cover slab with matching 45° back bevel
    b = Pos(0, 0, back + EDGE_CHAMFER) * extrude(
        RectangleRounded(W, H, CORNER_R), amount=EDGE_CHAMFER, dir=(0, 0, -1), taper=45
    )
    b += slab(RectangleRounded(W, H, CORNER_R), RIM_Z, back + EDGE_CHAMFER)

    # Stepped inner alignment lip
    lip_x = IN_X - LIP_CLEAR
    lip_y = IN_Y - LIP_CLEAR
    lip_r = max(IN_R - LIP_CLEAR, 1.0)
    lip = slab(RectangleRounded(2 * lip_x, 2 * lip_y, lip_r), RIM_Z + LIP_H, RIM_Z - 0.01)
    lip -= slab(
        RectangleRounded(2 * (lip_x - LIP_T), 2 * (lip_y - LIP_T), max(lip_r - LIP_T, 1.0)),
        RIM_Z + LIP_H + 1,
        RIM_Z - 1,
    )

    # Clear the lip along the Pi's right edge so it fits right up against the port wall
    if PORT_NOTCH:
        lip -= box(
            IN_X - 6.0, W / 2 + 1, PI_Y0, PI_Y0 + PI_W + 1.0, RIM_Z + LIP_H + 1, RIM_Z - 1
        )

    # Relief slots on either side of each snap tab so tabs flex cleanly
    for sx in SNAP_XS:
        for sy in (-1, 1):
            for dx in (-7.5, 7.5):
                lip -= box(
                    sx + dx - 0.6,
                    sx + dx + 0.6,
                    sy * (lip_y - LIP_T / 2) - LIP_T,
                    sy * (lip_y - LIP_T / 2) + LIP_T,
                    RIM_Z + LIP_H + 1,
                    RIM_Z + 0.6,
                )

    b += lip

    # 45° diamond detent bumps on the snap tabs
    for sx in SNAP_XS:
        for sy in (-1, 1):
            bump = (
                Pos(sx, sy * lip_y, RIM_Z + 3.0)
                * Rot(45, 0, 0)
                * Box(12.0, 0.9, 0.9)
            )
            b += bump

    # Subtle bottom-center thumbnail pry notch
    b -= box(-7.0, 7.0, -H / 2 - 1, -H / 2 + 1.2, RIM_Z + 0.01, RIM_Z - 1.8)

    # Tool-free Pi mount (rotated 90° CCW): 4 tapered locating pegs + 3 edge snap-clips
    for hx, hy in PI_HOLES:
        px, py = pi_xy(hx, hy)
        b += peg_standoff(px, py, RIM_Z, PI_STANDOFF_H, PI_HOLE_D - 0.35, direction=1)
    # Bottom edge clips clear of microSD slot (at x ≈ PI_X0 + 28)
    b += pcb_clip(PI_X0 + 11.0, PI_Y0, "x", -1, RIM_Z, PI_STANDOFF_H, PI_PCB_T, 1)
    b += pcb_clip(PI_X0 + 45.0, PI_Y0, "x", -1, RIM_Z, PI_STANDOFF_H, PI_PCB_T, 1)
    # Left edge clip clear of GPIO header (ends at y = PI_Y0 + 58)
    b += pcb_clip(PI_X0, PI_Y0 + 70.0, "y", -1, RIM_Z, PI_STANDOFF_H, PI_PCB_T, 1)

    # Gentle backing-plate retainer pillars (0.3 mm gap so glass is never loaded)
    b += union(
        [cyl(x, y, PILLAR_D, PLATE_BACK_Z - PILLAR_CLEAR, RIM_Z - 0.01) for x, y in PILLARS]
    )

    # Vents behind the rotated Pi's SoC
    for i in range(5):
        y = PI_Y0 + 16.0 + i * 7.0
        b -= slab(Pos(PI_X0 + 28.0, y) * SlotOverall(24, 2.5, rotation=0), RIM_Z + 1, back - 1)

    return b


def knob_cap() -> Part:
    """Smooth playful dial for the KY-040 shaft. Prints top face down."""
    bevel = 2.5
    k = Pos(0, 0, bevel) * extrude(
        Circle(KNOB_D / 2), amount=bevel, dir=(0, 0, -1), taper=45
    )
    k += Pos(0, 0, bevel) * Cylinder(KNOB_D / 2, KNOB_H - bevel, align=(C, C, MIN))

    # Counterbore on the underside to hide the KY-040's M7 hex nut
    k -= Pos(0, 0, KNOB_H - 3.5) * Cylinder(13.0 / 2, 4.0, align=(C, C, MIN))

    # 6 mm shaft bore (D-shaft or round)
    if KNOB_SHAFT_TYPE == "d":
        flat_cut = ENC_SHAFT_FLAT - ENC_SHAFT_D / 2
        shaft = Circle(ENC_SHAFT_D / 2 + 0.15) & Pos(
            (flat_cut - ENC_SHAFT_D / 2) / 2 + 0.05, 0
        ) * Rectangle(ENC_SHAFT_D / 2 + flat_cut + 0.2, ENC_SHAFT_D + 1)
        k -= Pos(0, 0, 3.0) * extrude(shaft, amount=KNOB_H)
    else:
        k -= Pos(0, 0, 3.0) * Cylinder(ENC_SHAFT_D / 2 + 0.15, KNOB_H, align=(C, C, MIN))
    return k


def stand() -> Part:
    """Low-profile rounded desk cradle centered under the case."""
    stand_h = STAND_SLOT_Z + 16.0
    s = extrude(RectangleRounded(STAND_W, STAND_L, 10.0), amount=stand_h)
    s -= (
        Pos(0, 2.0, STAND_SLOT_Z)
        * Rot(-STAND_TILT, 0, 0)
        * Box(W + 2, DEPTH + 0.8, 80, align=(C, C, MIN))
    )
    return s


# --- Checks -------------------------------------------------------------------


def component_proxies() -> dict[str, Part]:
    """Rough blocks for bought parts and cable plugs, used for clash checks and assembly view."""
    pi_back = RIM_Z + PI_STANDOFF_H
    hat_back = PLATE_BACK_Z - HAT_STANDOFF_H

    pi_pcb = box(PI_X0, PI_X0 + PI_H, PI_Y0, PI_Y0 + PI_W, pi_back + 0.01, pi_back + PI_PCB_T)
    for hx, hy in PI_HOLES:
        px, py = pi_xy(hx, hy)
        pi_pcb -= cyl(px, py, PI_HOLE_D + 0.4, pi_back + PI_PCB_T + 1, pi_back - 1)

    hat_pcb = box(HAT_X0, HAT_X0 + HAT_W, HAT_Y0, HAT_Y0 + HAT_H, hat_back - 0.01, hat_back - HAT_PCB_T)
    for hx, hy in HAT_HOLES:
        hat_pcb -= cyl(
            HAT_X0 + hx, HAT_Y0 + hy, HAT_HOLE_D + 0.4, hat_back + 1, hat_back - HAT_PCB_T - 1
        )

    pi_parts = box(
        PI_X0 + 2.0,
        PI_X0 + PI_H - 0.5,
        PI_Y0 + 2.0,
        PI_Y0 + PI_W - 0.5,
        pi_back + PI_PCB_T + 0.01,
        pi_back + PI_PCB_T + PI_PARTS_H,
    )
    for hx, hy in PI_HOLES:
        px, py = pi_xy(hx, hy)
        pi_parts -= cyl(px, py, 6.2, pi_back + PI_PCB_T + 5.0, pi_back + PI_PCB_T - 1.0)

    hat_parts = box(
        HAT_X0 + 2.0,
        HAT_X0 + HAT_W - 2.0,
        HAT_Y0 + 2.0,
        HAT_Y0 + HAT_H - 2.0,
        hat_back - HAT_PCB_T - 0.01,
        hat_back - HAT_PCB_T - HAT_PARTS_H,
    )
    for hx, hy in HAT_HOLES:
        hat_parts -= cyl(
            HAT_X0 + hx, HAT_Y0 + hy, 6.2, hat_back - HAT_PCB_T + 1.0, hat_back - HAT_PCB_T - 5.0
        )

    return {
        "panel": box(
            -PANEL_W / 2,
            PANEL_W / 2,
            PANEL_BOTTOM,
            PANEL_BOTTOM + PANEL_H,
            -FRONT_T - 0.02,
            PANEL_BACK_Z,
        ),
        "pi_pcb": pi_pcb,
        "pi_parts": pi_parts,
        "gpio_plugs": box(
            PI_X0 + (PI_H - GPIO_Y1),
            PI_X0 + (PI_H - GPIO_Y0),
            PI_Y0 + GPIO_X0,
            PI_Y0 + GPIO_X1,
            pi_back + PI_PCB_T + PI_PARTS_H + 0.01,
            pi_back + PI_PCB_T + GPIO_PLUG_H,
        ),
        "hat_pcb": hat_pcb,
        "hat_socket": box(
            HAT_X0 + 7.0,
            HAT_X0 + 58.0,
            HAT_Y0 + HAT_H - 7.0,
            HAT_Y0 + HAT_H - 1.5,
            PLATE_BACK_Z - 0.1,
            hat_back + 0.01,
        ),
        "hat_parts": hat_parts,
        "ky040_body": box(
            KNOB_X - 6.25,
            KNOB_X + 6.25,
            KNOB_Y - 6.25,
            KNOB_Y + 6.25,
            -FRONT_T - 0.02,
            -FRONT_T - 6.5,
        ),
        "ky040_pcb": box(
            KNOB_X - KY040_LEFT_PCB,
            KNOB_X + KY040_RIGHT_PCB,
            KNOB_Y - KY040_W / 2,
            KNOB_Y + KY040_W / 2,
            -FRONT_T - 6.51,
            -FRONT_T - 8.5,
        ),
        "ky040_plugs": box(
            KNOB_X + KY040_RIGHT_PCB + 0.02,
            KNOB_X + KY040_RIGHT_PLUGS,
            KNOB_Y - 7.5,
            KNOB_Y + 7.5,
            -FRONT_T - 6.5,
            -FRONT_T - KY040_DEPTH,
        ),
        "usbc_plug": box(
            PI_X0 + PI_H + 0.05,
            W / 2 + 12.0,
            PI_Y0 + PI_USBC_X - 6.0,
            PI_Y0 + PI_USBC_X + 6.0,
            pi_back + PI_PCB_T,
            pi_back + PI_PCB_T + 7.5,
        ),
    }


def check(parts: dict[str, Part]) -> list[str]:
    problems = []
    if W > 220 or H > 220:
        problems.append(f"case {W:.0f}x{H:.0f} mm may not fit a 220 mm bed")
    proxies = component_proxies()
    for pname, proxy in proxies.items():
        for name, part in parts.items():
            v = (proxy & part).volume
            if v > 0.5:
                problems.append(f"{pname} overlaps {name} by {v:.1f} mm³")
    names = list(proxies)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            v = (proxies[a] & proxies[b]).volume
            if v > 0.5:
                problems.append(f"{a} overlaps {b} by {v:.1f} mm³")
    return problems


def main():
    OUT.mkdir(exist_ok=True)
    parts = {
        "tray": tray(),
        "back_cover": back_cover(),
        "backing_plate": backing_plate(),
    }
    problems = check(parts)

    printable = {
        "tray": Rot(0, 180, 0) * parts["tray"],
        "back_cover": Pos(0, 0, DEPTH) * parts["back_cover"],
        "backing_plate": Pos(0, 0, PLATE_FRONT_Z) * Rot(0, 180, 0) * parts["backing_plate"],
        "knob": knob_cap(),
        "stand": stand(),
    }
    for name, part in printable.items():
        z_min = part.bounding_box().min.Z
        if abs(z_min) > 0.05:
            problems.append(f"{name}.stl is not flat on build plate (z_min={z_min:.2f} mm)")
        export_stl(part, str(OUT / f"{name}.stl"))
        print(f"{name:14s} {part.volume / 1000:7.1f} cm³  (z_min={z_min:.2f})")

    knob = Pos(KNOB_X, KNOB_Y, 1.5 + KNOB_H) * Rot(0, 180, 0) * knob_cap()
    assembly = Compound(
        children=list(parts.values()) + [knob] + list(component_proxies().values())
    )
    export_step(assembly, str(OUT / "assembly.step"))

    side = (W - ACTIVE_W) / 2
    top = H / 2 - (PANEL_CY + ACTIVE_OFFSET_Y + ACTIVE_H / 2)
    bottom = (PANEL_CY + ACTIVE_OFFSET_Y - ACTIVE_H / 2) + H / 2
    knob_left = (KNOB_X - KNOB_D / 2) + W / 2
    knob_bottom = (KNOB_Y - KNOB_D / 2) + H / 2
    gpio_clearance = PLATE_BACK_Z - (RIM_Z + PI_STANDOFF_H + PI_PCB_T)
    print(f"case {W:.1f} x {H:.1f} x {DEPTH:.1f} mm (corner R={CORNER_R:.1f})")
    print(f"visible bezel: sides {side:.1f}, top {top:.1f}, bottom {bottom:.1f} mm")
    print(f"knob outer bezel: left {knob_left:.1f} mm, bottom {knob_bottom:.1f} mm")
    print(f"GPIO cable clearance above Pi PCB: {gpio_clearance:.1f} mm")
    for p in problems:
        print("WARNING:", p)
    if not problems:
        print("no clashes found")


if __name__ == "__main__":
    main()
