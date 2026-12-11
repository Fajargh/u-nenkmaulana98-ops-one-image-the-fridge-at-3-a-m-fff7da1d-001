#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M.

A tiny pure-stdlib rasterizer draws one cartoon frame: the leftovers are
holding an emergency meeting at 3 a.m. Cheese leads the meeting from
behind the table, carrot, tomato and egg look on, the milk carton stands
guard with a toothpick spear, and the cake -- one slice missing, crumbs
on its face, fork hidden behind its back -- sweats under the fridge
light like a suspect under an interrogation lamp.

Writes /output/entry.png (1024x1024). Deterministic, no dependencies.
"""
import math
import os
import struct
import zlib

W = H = 1024
INK = (24, 32, 48)          # near-black blue outline
PAPER = (255, 252, 240)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    """RGB canvas; every shape is drawn with distance-based anti-aliasing."""

    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def blend(self, x, y, color, alpha):
        if alpha <= 0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        i = (y * self.w + x) * 3
        if alpha >= 1:
            self.px[i:i + 3] = bytes(color)
        else:
            for c in range(3):
                self.px[i + c] = int(self.px[i + c] * (1 - alpha)
                                     + color[c] * alpha)

    def fill_all(self, top, bottom):
        for y in range(self.h):
            row = bytes(mix(top, bottom, y / self.h)) * self.w
            self.px[y * self.w * 3:(y + 1) * self.w * 3] = row

    def _paint(self, x0, y0, x1, y1, dist_fn, color, alpha=1.0):
        """Paint pixels whose signed distance (dist_fn) is <= ~0.5."""
        for y in range(max(0, int(y0)), min(self.h, int(y1) + 1)):
            for x in range(max(0, int(x0)), min(self.w, int(x1) + 1)):
                d = dist_fn(x + 0.5, y + 0.5)
                a = max(0.0, min(1.0, 0.5 - d)) * alpha
                if a > 0:
                    self.blend(x, y, color, a)

    def ellipse(self, cx, cy, rx, ry, color, outline=0, alpha=1.0):
        if outline:
            self.ellipse(cx, cy, rx + outline, ry + outline, INK)
        def dist(x, y):
            q = math.hypot((x - cx) / rx, (y - cy) / ry)
            return (q - 1.0) * min(rx, ry)
        self._paint(cx - rx - 1, cy - ry - 1, cx + rx + 1, cy + ry + 1,
                    dist, color, alpha)

    def circle(self, cx, cy, r, color, outline=0, alpha=1.0):
        self.ellipse(cx, cy, r, r, color, outline, alpha)

    def rrect(self, x0, y0, x1, y1, rad, color, outline=0, alpha=1.0):
        if outline:
            self.rrect(x0 - outline, y0 - outline, x1 + outline,
                       y1 + outline, rad + outline, INK)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hx, hy = (x1 - x0) / 2 - rad, (y1 - y0) / 2 - rad
        def dist(x, y):
            dx = abs(x - cx) - hx
            dy = abs(y - cy) - hy
            return (math.hypot(max(dx, 0), max(dy, 0))
                    + min(max(dx, dy), 0) - rad)
        self._paint(x0 - 1, y0 - 1, x1 + 1, y1 + 1, dist, color, alpha)

    def polygon(self, pts, color, outline=0, alpha=1.0):
        if outline:
            self.polyline(pts + [pts[0]], outline * 2, INK)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        def dist(x, y):
            # signed distance: min edge distance, sign from winding test
            best = 1e9
            inside = False
            n = len(pts)
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                best = min(best, seg_dist(x, y, ax, ay, bx, by))
                if (ay > y) != (by > y):
                    if x < (bx - ax) * (y - ay) / (by - ay) + ax:
                        inside = not inside
            return -best if inside else best
        self._paint(min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1,
                    dist, color, alpha)

    def line(self, ax, ay, bx, by, width, color, alpha=1.0):
        r = width / 2
        def dist(x, y):
            return seg_dist(x, y, ax, ay, bx, by) - r
        self._paint(min(ax, bx) - r - 1, min(ay, by) - r - 1,
                    max(ax, bx) + r + 1, max(ay, by) + r + 1,
                    dist, color, alpha)

    def polyline(self, pts, width, color, alpha=1.0):
        for i in range(len(pts) - 1):
            self.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                      width, color, alpha)
        for x, y in pts:
            self.circle(x, y, width / 2, color, alpha=alpha)

    def arc(self, cx, cy, r, a0, a1, width, color, ry=None):
        steps = 40
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + r * math.cos(a),
                        cy + (ry or r) * math.sin(a)))
        self.polyline(pts, width, color)

    def glow(self, cx, cy, r, color, strength=0.55):
        """Soft radial light: alpha falls off with distance."""
        for y in range(max(0, int(cy - r)), min(self.h, int(cy + r) + 1)):
            for x in range(max(0, int(cx - r)),
                           min(self.w, int(cx + r) + 1)):
                d = math.hypot(x - cx, y - cy) / r
                if d < 1:
                    self.blend(x, y, color, strength * (1 - d) ** 2)


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def save_png(canvas, path):
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        raw.append(0)
        raw += canvas.px[y * stride:(y + 1) * stride]
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", canvas.w, canvas.h,
                                        8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


# ---------------------------------------------------------------- faces

def eyes(c, cx, cy, gap, r, look=(0, 0), lid=0.0):
    """Two big cartoon eyes; `look` shifts pupils, `lid` = sleepy 0..1."""
    for s in (-1, 1):
        ex = cx + s * gap
        c.ellipse(ex, cy, r, r * 1.18, PAPER, outline=5)
        c.circle(ex + look[0] * r * 0.45, cy + look[1] * r * 0.45,
                 r * 0.42, INK)
        c.circle(ex + look[0] * r * 0.45 - r * 0.14,
                 cy + look[1] * r * 0.45 - r * 0.16, r * 0.13, PAPER)
        if lid:
            c.rrect(ex - r - 4, cy - r * 1.25, ex + r + 4,
                    cy - r * 1.25 + lid * r * 1.5, 6, (140, 175, 195))


def brows(c, cx, cy, gap, tilt, width=11):
    """Angry brows when tilt > 0 (inner ends down)."""
    for s in (-1, 1):
        c.line(cx + s * (gap - 26), cy + tilt, cx + s * (gap + 30),
               cy - tilt, width, INK)


def mouth_arc(c, cx, cy, r, smile=True, width=9):
    if smile:
        c.arc(cx, cy, r, math.radians(25), math.radians(155), width, INK,
              ry=r * 0.75)
    else:
        c.arc(cx, cy + r * 0.8, r, math.radians(205), math.radians(335),
              width, INK, ry=r * 0.75)


def arm(c, ax, ay, bx, by, color, width=17):
    c.line(ax, ay, bx, by, width + 9, INK)
    c.line(ax, ay, bx, by, width, color)
    c.circle(bx, by, width * 0.72, color, outline=5)


def feet(c, cx, cy, gap, color):
    for s in (-1, 1):
        c.ellipse(cx + s * gap, cy, 30, 13, color, outline=5)


def sweat(c, x, y, s=1.0):
    c.polygon([(x, y - 26 * s), (x + 15 * s, y + 8 * s),
               (x - 15 * s, y + 8 * s)], (110, 200, 245), outline=4)
    c.circle(x, y + 8 * s, 15 * s, (110, 200, 245), outline=4)


# ------------------------------------------------------------------ room

def draw_room(c):
    c.fill_all((10, 24, 44), (16, 42, 66))            # night around fridge
    c.rrect(36, 30, 988, 994, 46, (168, 205, 222), outline=10)
    c.rrect(66, 60, 958, 964, 34, (196, 226, 238))    # fridge interior
    # back-wall panel lines
    for x in (300, 540, 780):
        c.line(x, 78, x, 950, 5, (172, 206, 224))
    # top shelf with sleeping jars
    c.rrect(84, 288, 940, 314, 10, (226, 242, 248), outline=6)
    jar(c, 170, 288, (238, 150, 60), sleepy=True)     # jam, asleep
    jar(c, 300, 288, (120, 190, 90), sleepy=True)     # pickles, asleep
    bottle(c, 452, 288, (200, 70, 80))                # ketchup, awake-ish
    jar(c, 600, 288, (250, 215, 90), sleepy=True)     # mustard, asleep
    # main shelf everyone stands on
    c.rrect(84, 806, 940, 838, 10, (226, 242, 248), outline=6)
    c.rrect(84, 838, 940, 964, 8, (150, 190, 210))    # crisper drawer
    c.rrect(400, 872, 624, 892, 10, (196, 226, 238), outline=5)
    draw_clock(c, 842, 168, 82)
    draw_lamp(c)


def jar(c, cx, shelf_y, fill, sleepy=False):
    c.rrect(cx - 46, shelf_y - 118, cx + 46, shelf_y, 16, fill, outline=6)
    c.rrect(cx - 50, shelf_y - 140, cx + 50, shelf_y - 112, 9,
            (90, 110, 130), outline=6)
    if sleepy:                                        # closed happy eyes
        for s in (-1, 1):
            c.arc(cx + s * 20, shelf_y - 74, 11, math.radians(15),
                  math.radians(165), 6, INK, ry=8)
        c.circle(cx, shelf_y - 46, 6, INK)
    # "Z z" drifting up
    for i, (zx, zy, s) in enumerate([(58, -150, 13), (82, -182, 18)]):
        x, y = cx + zx, shelf_y + zy
        c.polyline([(x - s, y - s), (x + s, y - s), (x - s, y + s),
                    (x + s, y + s)], 6, (70, 110, 150))


def bottle(c, cx, shelf_y, fill):
    c.polygon([(cx - 34, shelf_y), (cx - 34, shelf_y - 96),
               (cx - 13, shelf_y - 140), (cx + 13, shelf_y - 140),
               (cx + 34, shelf_y - 96), (cx + 34, shelf_y)],
              fill, outline=6)
    c.rrect(cx - 16, shelf_y - 168, cx + 16, shelf_y - 138, 6,
            (250, 240, 220), outline=5)
    eyes(c, cx, shelf_y - 76, 15, 11, look=(0.7, 0.3))   # watching cake
    mouth_arc(c, cx, shelf_y - 44, 12, smile=False, width=6)


def draw_clock(c, cx, cy, r):
    """Wall clock reading exactly 3:00 -- no caption needed."""
    c.circle(cx, cy, r, PAPER, outline=9)
    for hour in range(12):
        a = hour * math.pi / 6
        big = hour % 3 == 0
        c.line(cx + (r - (20 if big else 13)) * math.sin(a),
               cy - (r - (20 if big else 13)) * math.cos(a),
               cx + (r - 7) * math.sin(a), cy - (r - 7) * math.cos(a),
               8 if big else 5, INK)
    c.line(cx, cy, cx, cy - r + 22, 11, INK)          # minute hand: 12
    c.line(cx, cy, cx + r - 34, cy, 14, (215, 60, 60))  # hour hand: 3
    c.circle(cx, cy, 10, INK)


def draw_lamp(c):
    """The fridge light, swung like an interrogation lamp over the cake."""
    c.glow(700, 470, 430, (255, 226, 150), strength=0.5)
    c.polygon([(648, 118), (716, 118), (952, 800), (560, 800)],
              (255, 232, 160), alpha=0.20)            # light cone
    c.line(682, 60, 682, 104, 10, INK)                # cord
    c.polygon([(622, 158), (742, 158), (712, 100), (652, 100)],
              (240, 170, 60), outline=7)              # shade
    c.circle(682, 166, 30, (255, 244, 190), outline=6)  # bulb
    c.glow(682, 166, 130, (255, 240, 180), strength=0.65)


# ------------------------------------------------------------ characters

def shadow(c, cx, cy, rx):
    c.ellipse(cx, cy, rx, 16, (90, 130, 155), alpha=0.45)


def draw_tomato(c, cx, base):
    shadow(c, cx, base + 4, 82)
    feet(c, cx, base - 4, 34, (70, 150, 70))
    c.circle(cx, base - 108, 84, (228, 62, 52), outline=7)
    c.ellipse(cx - 34, base - 150, 26, 15, (250, 130, 115))   # shine
    for s in (-1, 0, 1):                                     # leafy top
        c.ellipse(cx + s * 34, base - 190, 30, 13, (70, 160, 75),
                  outline=5)
    c.line(cx, base - 192, cx + 8, base - 222, 10, (50, 130, 60))
    brows(c, cx, base - 148, 32, 9)
    eyes(c, cx, base - 116, 32, 19, look=(0.85, 0.1))
    mouth_arc(c, cx + 6, base - 72, 20, smile=False, width=8)
    arm(c, cx + 72, base - 84, cx + 128, base - 128, (228, 62, 52))
    arm(c, cx - 72, base - 84, cx - 104, base - 34, (228, 62, 52))


def draw_cheese(c, cx, base):
    """Meeting leader: big wedge, shouting, pointing at the cake."""
    shadow(c, cx, base + 4, 118)
    feet(c, cx, base - 4, 52, (200, 130, 30))
    c.polygon([(cx, base - 372), (cx + 122, base - 26),
               (cx - 122, base - 26)], (250, 196, 52), outline=7)
    for hx, hy, hr in [(-58, -96, 24), (44, -70, 19), (-8, -196, 16),
                       (58, -150, 13), (-66, -160, 12)]:
        c.circle(cx + hx, base + hy, hr, (232, 164, 34), outline=4)
    brows(c, cx, base - 258, 36, 12, width=13)
    eyes(c, cx, base - 222, 36, 21, look=(0.9, 0.15))
    c.ellipse(cx + 14, base - 158, 24, 30, (120, 40, 40), outline=6)
    c.ellipse(cx + 14, base - 142, 15, 11, (235, 120, 120))  # tongue
    # accusing arm, stretched toward the cake
    arm(c, cx + 84, base - 176, cx + 216, base - 252, (250, 196, 52),
        width=20)
    arm(c, cx - 84, base - 140, cx - 138, base - 66, (250, 196, 52))


def draw_carrot(c, cx, base):
    shadow(c, cx, base + 4, 58)
    feet(c, cx, base - 4, 30, (190, 95, 25))
    for dx, tilt in [(-34, -30), (0, 0), (34, 30)]:           # leafy hair
        c.line(cx, base - 300, cx + dx, base - 372, 15, INK)
        c.line(cx, base - 300, cx + dx, base - 372, 8, (70, 170, 80))
        c.ellipse(cx + dx, base - 380, 17, 26, (80, 185, 90), outline=5)
    c.polygon([(cx - 56, base - 306), (cx + 56, base - 306),
               (cx, base - 18)], (246, 128, 36), outline=7)
    for yy, half in [(-252, 34), (-196, 26), (-138, 18)]:
        c.line(cx - half, base + yy, cx + half - 12, base + yy + 8, 7,
               (205, 96, 24))
    brows(c, cx, base - 272, 26, 8, width=10)
    eyes(c, cx, base - 242, 26, 16, look=(0.85, 0.1))
    mouth_arc(c, cx + 4, base - 202, 15, smile=False, width=7)
    arm(c, cx + 40, base - 196, cx + 104, base - 238, (246, 128, 36))
    arm(c, cx - 40, base - 196, cx - 88, base - 140, (246, 128, 36))


def draw_table(c, cx, top):
    """Meeting table: an upturned plate on a mug, evidence on top."""
    c.rrect(cx - 34, top + 26, cx + 34, top + 96, 10, (90, 140, 190),
            outline=6)                                        # mug stem
    c.ellipse(cx, top + 100, 74, 15, (70, 115, 165), outline=5)
    c.ellipse(cx, top, 198, 46, (240, 248, 252), outline=7)
    c.ellipse(cx, top - 4, 168, 34, (205, 230, 242))
    # the evidence: a drawing of the missing slice, crossed out
    c.polygon([(cx - 150, top - 12), (cx - 62, top - 34),
               (cx - 58, top + 16), (cx - 146, top + 26)],
              PAPER, outline=5)
    c.polygon([(cx - 128, top + 8), (cx - 84, top - 16),
               (cx - 80, top + 10)], (245, 160, 185), outline=4)
    c.line(cx - 134, top - 18, cx - 72, top + 16, 7, (215, 60, 60))
    c.line(cx - 134, top + 16, cx - 72, top - 18, 7, (215, 60, 60))
    # a tiny gavel (spoon) and a mug of something warm
    c.line(cx + 66, top - 8, cx + 128, top - 30, 11, (150, 100, 55))
    c.ellipse(cx + 140, top - 34, 24, 15, (175, 125, 75), outline=5)
    c.rrect(cx - 44, top - 40, cx - 2, top - 2, 8, (215, 80, 80),
            outline=5)
    c.arc(cx + 4, top - 22, 13, math.radians(-80), math.radians(80),
          7, INK)
    c.arc(cx - 26, top - 58, 10, math.radians(200), math.radians(330),
          5, (120, 160, 185), ry=13)                         # steam curl
    # egg, seated at the far end of the table, taking minutes
    ex, ey = cx + 158, top - 46
    c.ellipse(ex, ey, 29, 37, PAPER, outline=6)
    c.circle(ex, ey + 10, 15, (250, 190, 60), outline=4)
    eyes(c, ex, ey - 16, 11, 8, look=(0.8, 0.2))


def draw_milk_guard(c, cx, base):
    """Milk carton on guard duty: cap, stern face, toothpick spear."""
    shadow(c, cx, base + 4, 78)
    feet(c, cx, base - 4, 38, (60, 90, 160))
    # spear first, so the hand grips over it
    sx = cx + 104
    c.line(sx, base - 392, sx, base - 6, 11, (170, 125, 70))
    c.polygon([(sx, base - 452), (sx + 17, base - 388),
               (sx - 17, base - 388)], (205, 215, 225), outline=5)
    c.circle(sx, base - 372, 16, (110, 160, 70), outline=5)   # olive
    c.polygon([(cx - 68, base - 258), (cx, base - 348),
               (cx + 68, base - 258)], (245, 250, 252), outline=7)
    c.rrect(cx - 68, base - 262, cx + 68, base - 18, 10,
            (245, 250, 252), outline=7)
    c.rrect(cx - 68, base - 150, cx + 68, base - 92, 4, (70, 130, 210))
    c.circle(cx, base - 121, 21, PAPER)                       # label badge
    c.polygon([(cx - 13, base - 112), (cx, base - 134),
               (cx + 13, base - 112)], (70, 130, 210))
    # guard cap on the gable
    c.ellipse(cx, base - 330, 56, 30, (45, 80, 150), outline=6)
    c.rrect(cx - 62, base - 336, cx + 78, base - 316, 9, (35, 65, 125),
            outline=5)
    c.circle(cx, base - 344, 11, (250, 205, 70), outline=4)
    brows(c, cx, base - 238, 30, 10, width=11)
    eyes(c, cx, base - 206, 30, 18, look=(0.85, 0))
    c.line(cx - 16, base - 168, cx + 22, base - 168, 9, INK)  # flat mouth
    arm(c, cx + 62, base - 196, sx - 4, base - 238, (245, 250, 252))
    arm(c, cx - 62, base - 196, cx - 100, base - 168, (245, 250, 252))


def draw_cake(c, cx, base):
    """The suspect: one slice gone, crumbs on its face, fork behind back."""
    shadow(c, cx, base + 4, 122)
    feet(c, cx, base - 4, 56, (160, 80, 110))
    # fork hidden behind its back, tines peeking out
    fx = cx + 110
    c.line(fx - 26, base - 128, fx + 6, base - 238, 12, (170, 182, 195))
    for t in (-14, 0, 14):
        c.line(fx + 6 + t, base - 238, fx + 12 + t, base - 282, 8,
               (170, 182, 195))
    # sponge body with layers
    c.rrect(cx - 118, base - 196, cx + 118, base - 18, 18,
            (250, 222, 168), outline=7)
    c.rrect(cx - 118, base - 128, cx + 118, base - 104, 6, (245, 160, 185))
    c.rrect(cx - 118, base - 66, cx + 118, base - 44, 6, (245, 160, 185))
    # pink frosting top with drips
    c.ellipse(cx, base - 196, 122, 40, (248, 168, 198), outline=7)
    for dx, drip in [(-96, 34), (-58, 52), (-16, 36), (30, 54), (74, 38),
                     (104, 28)]:
        c.ellipse(cx + dx, base - 188 + drip / 2, 17, drip / 2 + 12,
                   (248, 168, 198))
    # one whole slice is gone: a wedge-shaped hole in the top-left,
    # fridge wall showing through, pale cut face along the lower edge
    c.polygon([(cx - 126, base - 240), (cx - 2, base - 196),
               (cx - 126, base - 148)], (205, 228, 232))
    c.polygon([(cx - 126, base - 148), (cx - 2, base - 196),
               (cx - 2, base - 174), (cx - 126, base - 122)],
              (255, 240, 205), outline=5)
    c.line(cx - 126, base - 240, cx - 2, base - 196, 7, INK)
    # lone cherry, pushed to the far side
    c.circle(cx + 66, base - 238, 24, (215, 45, 70), outline=6)
    c.ellipse(cx + 57, base - 247, 8, 6, (250, 150, 160))
    c.polyline([(cx + 66, base - 260), (cx + 76, base - 284),
                (cx + 94, base - 290)], 6, (90, 60, 40))
    # guilty face: eyes sliding sideways, wobbly mouth, crumbs
    eyes(c, cx + 8, base - 140, 34, 20, look=(-0.9, -0.25))
    pts = [(cx - 26 + i * 13, base - 88 + (7 if i % 2 else -7))
           for i in range(6)]
    c.polyline(pts, 8, INK)
    for dx, dy, r in [(-44, -104, 7), (-30, -82, 6), (52, -96, 6),
                      (40, -76, 5), (-58, -84, 5)]:
        c.circle(cx + dx, base + dy, r, (205, 150, 85), outline=3)
    sweat(c, cx + 130, base - 252, 0.9)
    arm(c, cx - 112, base - 110, cx - 156, base - 160, (250, 222, 168))
    arm(c, cx + 112, base - 110, fx - 22, base - 132, (250, 222, 168))


def draw_crumbs(c, base):
    """A crumb trail from the meeting table straight to the cake."""
    trail = [(586, 0, 7), (618, 10, 6), (652, -2, 8), (690, 12, 6),
             (724, 2, 7), (700, -16, 5), (640, -18, 5)]
    for dx, dy, r in trail:
        c.circle(dx, base + dy, r, (205, 150, 85), outline=3)


def render():
    c = Canvas()
    draw_room(c)
    base = 806                                    # main shelf surface
    draw_tomato(c, 158, base)
    draw_cheese(c, 356, base)
    draw_carrot(c, 540, base)
    draw_table(c, 366, 722)
    draw_cake(c, 852, base)
    draw_milk_guard(c, 672, base)
    draw_crumbs(c, base - 6)
    # vignette: dark door frame edges, like peeking into the fridge
    for i in range(26):
        a = 0.34 * (1 - i / 26)
        for x in range(W):
            c.blend(x, i, (6, 14, 28), a)
            c.blend(x, H - 1 - i, (6, 14, 28), a)
        for y in range(H):
            c.blend(i, y, (6, 14, 28), a)
            c.blend(W - 1 - i, y, (6, 14, 28), a)
    return c


def main():
    out = os.environ.get("ENTRY_PNG", "/output/entry.png")
    size = save_png(render(), out)
    print(f"wrote {out}: {W}x{H}, {size} bytes")


if __name__ == "__main__":
    main()
