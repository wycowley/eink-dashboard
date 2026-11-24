"""Parametric enclosure for the e-ink dashboard (build123d).

    python case.py          # writes out/*.stl (print orientation) and out/assembly.step

Assembly frame: x right and y up as seen from the front, front face at z=0,
back face at z=-DEPTH. Every size is in mm. Measure your parts and edit the
constants below; everything else is derived from them.
"""

from pathlib import Path

from build123d import (
    Align,
    Box,
    Circle,
    Compound,
    Cylinder,
    Part,
    Pos,
    Rectangle,
    RectangleRounded,
    Rot,
    SlotOverall,
    export_step,
    export_stl,
    extrude,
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

# Raspberry Pi 4/5, holes from the bottom-left corner in the standard top view
# (GPIO on top, USB/Ethernet on the right).
PI_W, PI_H, PI_PCB_T = 85.0, 56.0, 1.6
PI_HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]
PI_PARTS_H = 16.5  # tallest part above the PCB
PI_STANDOFF_H = 5.0

# Waveshare e-Paper driver HAT (Pi Zero footprint). Its 40-pin socket hangs
# below the board, so the standoffs must be taller than the socket.
HAT_W, HAT_H, HAT_PCB_T = 65.0, 30.2, 1.6
HAT_HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 26.7), (61.5, 26.7)]
HAT_PARTS_H = 4.0
HAT_STANDOFF_H = 10.0

# EC11 rotary encoder.
ENC_BUSHING_D = 7.0
ENC_BODY = 12.5  # square body width
ENC_BODY_H = 7.0  # body depth behind the bezel, pins excluded
ENC_TAB = True  # recess for the anti-rotation tab
ENC_TAB_OFFSET = 7.0  # tab center from shaft center (+y)
ENC_TAB_W, ENC_TAB_H = 1.6, 3.0
ENC_SHAFT_D = 6.0
ENC_SHAFT_FLAT = 4.5  # D-shaft: diameter across the flat

# --- Case ---------------------------------------------------------------------

WALL = 2.4
FRONT_T = 2.0
BACK_T = 2.5
DEPTH = 34.0
CORNER_R = 6.0
SIDE_MARGIN = 12.0  # outer edge to panel edge, left and right
TOP_MARGIN = 12.0
CHIN = 28.0  # outer bottom edge to panel bottom edge; holds the knob
CLEAR = 0.4  # fit clearance around printed-to-bought interfaces
FOAM_T = 1.0  # foam tape between panel and backing plate
PLATE_T = 2.0

# Heat-set inserts (M3) in the corner bosses, M3 screws through the back cover.
BOSS_D = 8.0
INSERT_D, INSERT_DEPTH = 4.0, 6.0
SCREW_CLEAR_D = 3.4
SCREW_HEAD_D, SCREW_HEAD_DEPTH = 6.2, 1.6

# Self-tapping screws: M2.5 into the Pi/HAT standoffs, M2 for the backing plate.
STANDOFF_D = 6.0
M25_PILOT_D = 2.2
PLATE_POST_D = 5.0
M2_PILOT_D = 1.7
M2_CLEAR_D = 2.4

KNOB_X = 60.0  # knob center, x; it sits centered vertically in the chin
PORT_NOTCH = True  # open the right wall at the Pi's USB/Ethernet end
POWER_NOTCH = True  # small cable exit in the right wall, below the Pi

MIC_X = -50.0  # mic pod opening in the top wall
MIC_W, MIC_H = 26.0, 14.0  # along x, along z
MIC_Z = -17.0  # opening center depth
MIC_HOLE_D = 1.6
LED_HOLE_D = 3.1

KEYHOLES = [(-60.0, 52.0), (60.0, 52.0)]
TIE_ANCHORS = [(-20.0, 20.0), (-80.0, 20.0), (10.0, -50.0)]

STAND_TILT = 15.0  # degrees back from vertical
STAND_W, STAND_L, STAND_H = 120.0, 70.0, 28.0

# --- Derived ------------------------------------------------------------------

W = PANEL_W + 2 * SIDE_MARGIN
H = PANEL_H + TOP_MARGIN + CHIN
RIM_Z = -(DEPTH - BACK_T)  # where the tray walls end and the back cover starts
PANEL_CY = -H / 2 + CHIN + PANEL_H / 2
PANEL_BACK_Z = -(FRONT_T + PANEL_T)
PLATE_FRONT_Z = PANEL_BACK_Z - FOAM_T
PLATE_BACK_Z = PLATE_FRONT_Z - PLATE_T
KNOB_Y = -H / 2 + CHIN / 2

IN_X, IN_Y = W / 2 - WALL, H / 2 - WALL  # inner wall faces
BOSSES = [(sx * (IN_X - 3.6), sy * (IN_Y - 3.6)) for sx in (-1, 1) for sy in (-1, 1)]
PLATE_POST_X = PANEL_W / 2 + CLEAR + 4.0
PLATE_POSTS = [(sx * PLATE_POST_X, PANEL_CY + dy) for sx in (-1, 1) for dy in (-35, 35)]

PI_X0 = IN_X - 4.0 - PI_W  # USB/Ethernet end faces the right wall
PI_Y0 = PANEL_CY - PI_H / 2 + 6.0
HAT_X0, HAT_Y0 = -HAT_W - 3.0, -IN_Y + 4.0


def box(x0, x1, y0, y1, z0, z1):
    """Axis-aligned box from min/max corners."""
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(
        abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)
    )


def slab(sketch, z_front, z_back):
    """Extrude a 2D sketch on XY between two z levels (z_back < z_front)."""
    return Pos(0, 0, z_back) * extrude(sketch, amount=z_front - z_back)


def cyl(x, y, d, z_front, z_back):
    return Pos(x, y, z_back) * Cylinder(d / 2, z_front - z_back, align=(C, C, MIN))


def union(parts):
    out = parts[0]
    for p in parts[1:]:
        out += p
    return out


# --- Parts --------------------------------------------------------------------


def tray() -> Part:
    """Front bezel and walls. Prints face down."""
    shell = slab(RectangleRounded(W, H, CORNER_R), 0, RIM_Z)
    cavity = slab(RectangleRounded(2 * IN_X, 2 * IN_Y, CORNER_R - WALL), -FRONT_T, RIM_Z - 1)
    t = shell - cavity

    t += union([cyl(x, y, BOSS_D, -FRONT_T + 0.01, RIM_Z) for x, y in BOSSES])
    for x, y in BOSSES:
        t -= cyl(x, y, INSERT_D, RIM_Z + INSERT_DEPTH, RIM_Z - 1)

    # Window, with a 45° chamfer on the front edge.
    win_w, win_h = ACTIVE_W + 1.0, ACTIVE_H + 1.0
    win_y = PANEL_CY + ACTIVE_OFFSET_Y
    t -= box(-win_w / 2, win_w / 2, win_y - win_h / 2, win_y + win_h / 2, 1, -FRONT_T - 0.5)
    ch = 1.2
    t -= Pos(0, win_y, 0.001) * extrude(
        Rectangle(win_w + 2 * ch, win_h + 2 * ch), amount=ch, dir=(0, 0, -1), taper=45
    )

    # Panel locating rim, open where the FPC leaves.
    pw, ph = PANEL_W + 2 * CLEAR, PANEL_H + 2 * CLEAR
    rim = slab(Pos(0, PANEL_CY) * Rectangle(pw + 2.4, ph + 2.4), -FRONT_T + 0.01, PANEL_BACK_Z)
    rim -= slab(Pos(0, PANEL_CY) * Rectangle(pw, ph), 0, PANEL_BACK_Z - 1)
    fpc_y = PANEL_CY - ph / 2
    rim -= box(FPC_X - FPC_W / 2 - 3, FPC_X + FPC_W / 2 + 3, fpc_y - 3, fpc_y + 1, 0, PANEL_BACK_Z - 1)
    t += rim

    # Backing-plate posts.
    t += union([cyl(x, y, PLATE_POST_D, -FRONT_T + 0.01, PLATE_FRONT_Z) for x, y in PLATE_POSTS])
    for x, y in PLATE_POSTS:
        t -= cyl(x, y, M2_PILOT_D, -0.6, PLATE_FRONT_Z - 1)

    # Encoder bushing hole and tab recess (blind, from inside).
    t -= cyl(KNOB_X, KNOB_Y, ENC_BUSHING_D + 0.3, 1, -FRONT_T - 1)
    if ENC_TAB:
        ty = KNOB_Y + ENC_TAB_OFFSET
        t -= box(
            KNOB_X - ENC_TAB_W / 2 - 0.15, KNOB_X + ENC_TAB_W / 2 + 0.15,
            ty - ENC_TAB_H / 2 - 0.15, ty + ENC_TAB_H / 2 + 0.15,
            -0.8, -FRONT_T - 1,
        )

    # Right wall: port notch and power-cable notch, both open to the rim.
    if PORT_NOTCH:
        top = RIM_Z + PI_STANDOFF_H + PI_PCB_T + PI_PARTS_H + 0.5
        t -= box(IN_X - 1, W / 2 + 1, PI_Y0 + 1, PI_Y0 + PI_H - 1, top, RIM_Z - 1)
    if POWER_NOTCH:
        py = PI_Y0 - 9
        t -= box(IN_X - 1, W / 2 + 1, py - 4, py + 4, RIM_Z + 7, RIM_Z - 1)

    # Top wall: vent slots above the Pi, running along z so they print without bridges.
    vx = PI_X0 + 10
    while vx < PI_X0 + PI_W - 5:
        t -= box(vx - 1, vx + 1, IN_Y - 1, H / 2 + 1, -8, -26)
        vx += 6

    # Top wall: mic pod opening.
    t -= box(MIC_X - MIC_W / 2, MIC_X + MIC_W / 2, IN_Y - 1, H / 2 + 1,
             MIC_Z + MIC_H / 2, MIC_Z - MIC_H / 2)
    return t


def backing_plate() -> Part:
    """Clamps the panel against the bezel through foam tape."""
    w = 2 * (PLATE_POST_X + PLATE_POST_D / 2 + 0.5)
    p = slab(Pos(0, PANEL_CY) * RectangleRounded(w, PANEL_H, 3), PLATE_FRONT_Z, PLATE_BACK_Z)
    for x, y in PLATE_POSTS:
        p -= cyl(x, y, M2_CLEAR_D, 0, PLATE_BACK_Z - 1)
    bottom = PANEL_CY - PANEL_H / 2
    p -= box(FPC_X - FPC_W / 2 - 3, FPC_X + FPC_W / 2 + 3, bottom - 1, bottom + 8, 0, PLATE_BACK_Z - 1)
    return p


def tie_anchor(x, y) -> Part:
    a = box(x - 3, x + 3, y - 4, y + 4, RIM_Z + 4.5, RIM_Z)
    return a - box(x - 4, x + 4, y - 2, y + 2, RIM_Z + 2.8, RIM_Z + 1.0)


def back_cover() -> Part:
    """Carries the Pi and HAT. Prints outer face down."""
    back = -DEPTH
    b = slab(RectangleRounded(W, H, CORNER_R), RIM_Z, back)

    for x, y in BOSSES:
        b -= cyl(x, y, SCREW_CLEAR_D, RIM_Z + 1, back - 1)
        b -= cyl(x, y, SCREW_HEAD_D, back + SCREW_HEAD_DEPTH, back - 1)

    for x0, y0, holes, h in (
        (PI_X0, PI_Y0, PI_HOLES, PI_STANDOFF_H),
        (HAT_X0, HAT_Y0, HAT_HOLES, HAT_STANDOFF_H),
    ):
        for hx, hy in holes:
            b += cyl(x0 + hx, y0 + hy, STANDOFF_D, RIM_Z + h, RIM_Z - 0.01)
            b -= cyl(x0 + hx, y0 + hy, M25_PILOT_D, RIM_Z + h + 1, back + 0.8)

    b += union([tie_anchor(x, y) for x, y in TIE_ANCHORS])

    # Vents over the Pi, avoiding its standoffs, plus an intake row lower down.
    for i in range(8):
        x = PI_X0 + 13 + i * 7.5
        b -= slab(Pos(x, PI_Y0 + PI_H / 2) * SlotOverall(36, 2.5, rotation=90), RIM_Z + 1, back - 1)
    for i in range(6):
        x = PI_X0 + 15 + i * 10
        b -= slab(Pos(x, -IN_Y + 14) * SlotOverall(16, 2.5, rotation=90), RIM_Z + 1, back - 1)

    for x, y in KEYHOLES:
        b -= cyl(x, y, 8.5, RIM_Z + 1, back - 1)
        b -= slab(Pos(x, y + 4) * SlotOverall(12.2, 4.2, rotation=90), RIM_Z + 1, back - 1)
    return b


def mic_insert(grille: bool) -> Part:
    """Friction-fit plug for the mic pod opening; the grille version has holes and an LED hole."""
    iw, ih = MIC_W - 0.3, MIC_H - 0.3
    m = box(-iw / 2 - 2, iw / 2 + 2, -ih / 2 - 2, ih / 2 + 2, 0, 1.0)
    m += box(-iw / 2, iw / 2, -ih / 2, ih / 2, 1.0, 1.0 + WALL)
    if grille:
        for gx in range(-4, 4):
            for gy in range(-1, 2):
                m -= cyl(gx * 2.6 + 1.3, gy * 3.0, MIC_HOLE_D, 10, -1)
        m -= cyl(iw / 2 - 3, 0, LED_HOLE_D, 10, -1)
    return m


def knob_cap() -> Part:
    """Push-on knob for a D-shaft. Prints top face down."""
    d, h = 26.0, 14.0
    k = Cylinder(d / 2, h, align=(C, C, MIN))
    for i in range(24):
        k -= Rot(0, 0, i * 15) * Pos(d / 2 + 0.4, 0, 2) * Cylinder(1.2, h, align=(C, C, MIN))
    flat_cut = ENC_SHAFT_FLAT - ENC_SHAFT_D / 2
    shaft = Circle(ENC_SHAFT_D / 2 + 0.1) & Pos((flat_cut - ENC_SHAFT_D / 2) / 2 + 0.05, 0) * Rectangle(
        ENC_SHAFT_D / 2 + flat_cut + 0.1, ENC_SHAFT_D + 1
    )
    k -= Pos(0, 0, 4) * extrude(shaft, amount=h)
    return k


def stand() -> Part:
    """Desk cradle; the case's bottom edge drops into the tilted slot."""
    s = Box(STAND_W, STAND_L, STAND_H, align=(C, MIN, MIN))
    s -= Pos(0, 24, 8) * Rot(-STAND_TILT, 0, 0) * Box(W + 1, DEPTH + 0.6, 80, align=(C, C, MIN))
    return s


# --- Checks -------------------------------------------------------------------


def component_proxies() -> dict[str, Part]:
    """Rough blocks for the bought parts, used for clash checks and the assembly view."""
    pi_back = RIM_Z + PI_STANDOFF_H
    hat_back = RIM_Z + HAT_STANDOFF_H
    return {
        "panel": box(-PANEL_W / 2, PANEL_W / 2, PANEL_CY - PANEL_H / 2, PANEL_CY + PANEL_H / 2,
                     -FRONT_T - 0.02, PANEL_BACK_Z),
        "pi": box(PI_X0, PI_X0 + PI_W, PI_Y0, PI_Y0 + PI_H, pi_back + 0.01,
                  pi_back + PI_PCB_T + PI_PARTS_H),
        "hat": box(HAT_X0, HAT_X0 + HAT_W, HAT_Y0, HAT_Y0 + HAT_H, hat_back + 0.01,
                   hat_back + HAT_PCB_T + HAT_PARTS_H),
        "encoder": box(KNOB_X - ENC_BODY / 2, KNOB_X + ENC_BODY / 2, KNOB_Y - ENC_BODY / 2,
                       KNOB_Y + ENC_BODY / 2, -FRONT_T - 0.02, -FRONT_T - ENC_BODY_H),
    }


def check(parts: dict[str, Part]) -> list[str]:
    problems = []
    if W > 220 or H > 220:
        problems.append(f"case {W:.0f}x{H:.0f} mm may not fit a 220 mm bed")
    pi_front = RIM_Z + PI_STANDOFF_H + PI_PCB_T + PI_PARTS_H
    if pi_front > PLATE_BACK_Z - 1:
        problems.append(f"Pi parts reach z={pi_front:.1f}, backing plate is at {PLATE_BACK_Z:.1f}")
    proxies = component_proxies()
    for pname, proxy in proxies.items():
        for name in ("tray", "back_cover", "backing_plate"):
            v = (proxy & parts[name]).volume
            if v > 0.5:
                problems.append(f"{pname} overlaps {name} by {v:.1f} mm³")
    names = list(proxies)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if (proxies[a] & proxies[b]).volume > 0.5:
                problems.append(f"{a} overlaps {b}")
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
        "backing_plate": Pos(0, 0, -PLATE_BACK_Z) * parts["backing_plate"],
        "mic_plug": mic_insert(grille=False),
        "mic_grille": mic_insert(grille=True),
        "knob": knob_cap(),
        "stand": stand(),
    }
    for name, part in printable.items():
        export_stl(part, str(OUT / f"{name}.stl"))
        print(f"{name:14s} {part.volume / 1000:7.1f} cm³")

    knob = Pos(KNOB_X, KNOB_Y, 2) * knob_cap()
    mic = Pos(MIC_X, H / 2 + 1, MIC_Z) * Rot(90, 0, 0) * mic_insert(grille=True)
    assembly = Compound(
        children=list(parts.values()) + [knob, mic] + list(component_proxies().values())
    )
    export_step(assembly, str(OUT / "assembly.step"))

    print(f"case {W:.1f} x {H:.1f} x {DEPTH:.1f} mm")
    for p in problems:
        print("WARNING:", p)
    if not problems:
        print("no clashes found")


if __name__ == "__main__":
    main()
