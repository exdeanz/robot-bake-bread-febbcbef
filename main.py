#!/usr/bin/env python3
"""A Friendly Robot Trying to Bake Bread — one-image entry (revision 2).

A tiny kitchen robot, dusted in flour, proudly holding a hilariously
lopsided sourdough loaf. Pure stdlib: a small supersampled rasteriser
draws the warm storybook kitchen, then the picture is downsampled to
1024x1024 and written as PNG (zlib + struct) to
MAKEFUN_OUTPUT_DIR/entry.png (default ".").
"""

import math
import os
import random
import struct
import zlib

SIZE = 1024          # final image, square
OVERSAMPLE = 2       # draw at 2x, average down for smooth edges

PALETTE = {
    "wall_hi": (250, 232, 184),
    "wall_lo": (238, 205, 150),
    "sunbeam": (255, 246, 214),
    "frame": (122, 88, 52),
    "wood": (176, 123, 69),
    "wood_dark": (140, 92, 46),
    "wood_edge": (110, 70, 32),
    "counter": (164, 110, 58),
    "mint": (168, 200, 184),
    "mint_dark": (95, 125, 110),
    "mint_light": (198, 222, 208),
    "cream": (242, 234, 216),
    "face": (46, 59, 53),
    "crust": (201, 138, 61),
    "crust_dark": (138, 78, 27),
    "crust_light": (232, 185, 106),
    "flour": (255, 248, 234),
    "blush": (232, 160, 160),
    "berry": (232, 120, 90),
}


class Canvas:
    """Supersampled RGB buffer with simple shape primitives.

    All public coordinates are in final-image space; the canvas scales
    them by OVERSAMPLE internally.
    """

    def __init__(self, size=SIZE, over=OVERSAMPLE):
        self.size = size
        self.over = over
        self.px = size * over
        self.buf = bytearray(self.px * self.px * 3)

    def _at(self, x, y):
        return (y * self.px + x) * 3

    def dot(self, x, y, colour, alpha=1.0):
        if x < 0 or y < 0 or x >= self.px or y >= self.px:
            return
        i = self._at(x, y)
        if alpha >= 1.0:
            self.buf[i], self.buf[i + 1], self.buf[i + 2] = colour
        else:
            b = self.buf
            b[i] = int(b[i] * (1 - alpha) + colour[0] * alpha)
            b[i + 1] = int(b[i + 1] * (1 - alpha) + colour[1] * alpha)
            b[i + 2] = int(b[i + 2] * (1 - alpha) + colour[2] * alpha)

    def span(self, y, x0, x1, colour, alpha=1.0):
        yy = int(y * self.over)
        a = max(0, int(x0 * self.over))
        b = min(self.px - 1, int(x1 * self.over))
        if yy < 0 or yy >= self.px or b < a:
            return
        if alpha >= 1.0:
            for x in range(a, b + 1):
                i = self._at(x, yy)
                self.buf[i], self.buf[i + 1], self.buf[i + 2] = colour
        else:
            for x in range(a, b + 1):
                self.dot(x, yy, colour, alpha)

    def rect(self, x0, y0, x1, y1, colour, alpha=1.0):
        for yy in range(int(y0 * self.over), int(y1 * self.over)):
            for xx in range(int(x0 * self.over), int(x1 * self.over)):
                self.dot(xx, yy, colour, alpha)

    def ellipse(self, cx, cy, rx, ry, colour, alpha=1.0):
        for yy in range(int((cy - ry) * self.over),
                         int((cy + ry) * self.over) + 1):
            dy = (yy / self.over - cy) / ry
            if abs(dy) >= 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            self.span(yy / self.over, cx - dx, cx + dx, colour, alpha)

    def disc(self, cx, cy, r, colour, alpha=1.0):
        self.ellipse(cx, cy, r, r, colour, alpha)

    def polygon(self, points, colour, alpha=1.0):
        pts = [(p[0] * self.over, p[1] * self.over) for p in points]
        ys = [p[1] for p in pts]
        n = len(pts)
        for yy in range(int(min(ys)), int(max(ys)) + 1):
            hits = []
            for k in range(n):
                x0, ya = pts[k]
                x1, yb = pts[(k + 1) % n]
                if (ya <= yy < yb) or (yb <= yy < ya):
                    hits.append(x0 + (yy - ya) / (yb - ya) * (x1 - x0))
            hits.sort()
            for k in range(0, len(hits) - 1, 2):
                a = max(0, int(hits[k]))
                b = min(self.px - 1, int(hits[k + 1]))
                for xx in range(a, b + 1):
                    self.dot(xx, yy, colour, alpha)

    def stroke(self, x0, y0, x1, y1, width, colour, alpha=1.0):
        steps = int(max(abs(x1 - x0), abs(y1 - y0)) * self.over) + 1
        for s in range(steps + 1):
            t = s / max(steps, 1)
            self.disc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                      width / 2, colour, alpha)

    def rounded(self, x0, y0, x1, y1, r, colour, alpha=1.0):
        self.rect(x0 + r, y0, x1 - r, y1, colour, alpha)
        self.rect(x0, y0 + r, x1, y1 - r, colour, alpha)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.disc(cx, cy, r, colour, alpha)

    def curve(self, cx, cy, r, start, end, width, colour):
        steps = 48
        prev = None
        for s in range(steps + 1):
            a = start + (end - start) * s / steps
            p = (cx + r * math.cos(a), cy + r * math.sin(a))
            if prev is not None:
                self.stroke(prev[0], prev[1], p[0], p[1], width, colour)
            prev = p

    def shrink(self):
        """Average each 2x2 block down to the final 1024 image."""
        out = bytearray(SIZE * SIZE * 3)
        for y in range(SIZE):
            for x in range(SIZE):
                sx, sy = x * self.over, y * self.over
                tot = [0, 0, 0]
                for dy in (0, 1):
                    for dx in (0, 1):
                        i = self._at(sx + dx, sy + dy)
                        tot[0] += self.buf[i]
                        tot[1] += self.buf[i + 1]
                        tot[2] += self.buf[i + 2]
                o = (y * SIZE + x) * 3
                out[o], out[o + 1], out[o + 2] = (tot[0] // 4,
                                                   tot[1] // 4,
                                                   tot[2] // 4)
        return out


# ---- the kitchen ----

def paint_wall(cv):
    p = PALETTE
    for yy in range(cv.px):
        t = yy / cv.px
        r = int(p["wall_hi"][0] * (1 - t) + p["wall_lo"][0] * t)
        g = int(p["wall_hi"][1] * (1 - t) + p["wall_lo"][1] * t)
        b = int(p["wall_hi"][2] * (1 - t) + p["wall_lo"][2] * t)
        row = yy * cv.px * 3
        cv.buf[row:row + cv.px * 3] = bytes((r, g, b)) * cv.px
    for k in range(50):
        cv.disc(150, 190, 330 - k * 6, p["sunbeam"], alpha=0.045)


def paint_window(cv):
    p = PALETTE
    cv.rounded(58, 66, 306, 336, 14, p["frame"])
    cv.rect(74, 82, 290, 320, (255, 244, 200))
    cv.disc(238, 150, 42, (255, 214, 110))
    cv.stroke(182, 82, 182, 320, 10, p["frame"])
    cv.stroke(74, 201, 290, 201, 10, p["frame"])
    # herb pot on the sill
    cv.rounded(120, 336, 250, 356, 6, p["wood_dark"])
    cv.polygon([(150, 336), (170, 292), (220, 292), (240, 336)],
               (196, 110, 70))
    cv.disc(195, 278, 26, (110, 160, 90))
    cv.disc(172, 290, 18, (130, 178, 104))
    cv.disc(218, 290, 18, (96, 148, 82))


def paint_shelf(cv):
    p = PALETTE
    cv.rect(700, 176, 966, 196, p["wood_dark"])
    cv.rounded(726, 96, 786, 176, 10, (226, 158, 52))
    cv.rect(740, 84, 772, 98, (120, 84, 40))
    cv.disc(756, 140, 20, (244, 190, 90), alpha=0.7)
    cv.rounded(806, 88, 872, 176, 10, (238, 232, 214))
    cv.rect(822, 76, 856, 90, (120, 84, 40))
    cv.ellipse(839, 120, 24, 12, p["flour"])
    cv.rounded(892, 104, 950, 176, 10, (178, 74, 84))
    cv.rect(906, 92, 936, 106, (120, 84, 40))
    cv.disc(921, 146, 16, (210, 110, 118), alpha=0.7)


def paint_counter(cv):
    p = PALETTE
    cv.rect(0, 800, 1024, 1024, p["counter"])
    cv.rect(0, 800, 1024, 818, p["wood"])
    for x in (256, 512, 768):
        cv.stroke(x, 818, x, 1024, 4, p["wood_dark"], alpha=0.5)
    rng = random.Random(7)
    for _ in range(70):
        cv.disc(rng.uniform(40, 984), rng.uniform(830, 990),
                rng.uniform(1, 3.5), p["flour"],
                alpha=rng.uniform(0.2, 0.55))


def paint_sack(cv):
    p = PALETTE
    # slumped flour sack, bottom-left, with a spilled pile at its base
    cv.ellipse(190, 796, 96, 14, p["flour"], alpha=0.9)
    cv.polygon([(100, 800), (116, 676), (148, 652), (228, 652),
                (260, 676), (276, 800)], (232, 222, 196))
    cv.polygon([(228, 652), (260, 676), (276, 800), (232, 800)],
               (206, 192, 162), alpha=0.55)
    cv.polygon([(148, 652), (170, 626), (206, 626), (228, 652)],
               (214, 202, 172))
    cv.stroke(158, 640, 218, 640, 10, (160, 120, 70))
    # stitched label + a light dusting at the sack's mouth, not white blobs
    cv.rounded(168, 700, 214, 736, 6, p["cream"])
    cv.stroke(178, 718, 204, 718, 4, p["wood_dark"], alpha=0.7)
    cv.ellipse(190, 660, 34, 10, p["flour"], alpha=0.5)


def paint_pin(cv):
    p = PALETTE
    cv.stroke(770, 872, 946, 842, 26, (198, 150, 96))
    cv.disc(766, 873, 13, (160, 118, 66))
    cv.disc(950, 841, 13, (160, 118, 66))
    cv.stroke(742, 878, 768, 873, 10, (120, 84, 40))
    cv.stroke(948, 842, 972, 837, 10, (120, 84, 40))


# ---- the robot ----

def paint_robot(cv):
    p = PALETTE
    # soft shadow on the counter
    cv.ellipse(512, 806, 240, 22, (60, 40, 20), alpha=0.22)
    # antenna
    cv.stroke(512, 380, 512, 318, 10, p["mint_dark"])
    cv.disc(512, 308, 15, p["berry"])
    cv.disc(508, 303, 5, (255, 190, 160))
    # head, with a thin dark outline for storybook readability
    cv.ellipse(512, 480, 132, 116, p["mint_dark"])
    cv.ellipse(512, 478, 128, 112, p["mint"])
    cv.rect(384, 478, 640, 556, p["mint"])
    cv.ellipse(512, 478, 104, 84, p["face"])
    # ears / side bolts
    cv.disc(382, 482, 15, p["mint_dark"])
    cv.disc(642, 482, 15, p["mint_dark"])
    # big earnest eyes, pupils lifted (proud, looking up at its loaf)
    for ex in (464, 560):
        cv.disc(ex, 462, 32, (255, 255, 255))
        cv.disc(ex + 3, 458, 16, (38, 48, 44))
        cv.disc(ex - 6, 452, 7, (255, 255, 255))
    # raised happy brows
    cv.curve(464, 428, 26, math.radians(200), math.radians(340), 6,
             p["mint_dark"])
    cv.curve(560, 428, 26, math.radians(200), math.radians(340), 6,
             p["mint_dark"])
    # proud little smile, clear of the loaf
    cv.curve(512, 500, 30, math.radians(20), math.radians(160), 7,
             (255, 235, 210))
    cv.disc(424, 522, 13, p["blush"], alpha=0.8)
    cv.disc(600, 522, 13, p["blush"], alpha=0.8)
    # flour dust on the head + one cheek: light, patchy, never a solid cap
    cv.ellipse(468, 378, 40, 11, p["flour"], alpha=0.6)
    cv.ellipse(556, 388, 28, 9, p["flour"], alpha=0.55)
    cv.disc(428, 510, 9, p["flour"], alpha=0.7)
    rng = random.Random(3)
    for _ in range(22):
        cv.disc(rng.uniform(404, 620), rng.uniform(382, 460),
                rng.uniform(1, 2.5), p["flour"],
                alpha=rng.uniform(0.35, 0.7))
    # body
    cv.rounded(392, 556, 632, 796, 42, p["mint_dark"])
    cv.rounded(396, 560, 628, 792, 40, p["mint"])
    cv.rounded(436, 606, 588, 766, 26, p["cream"])
    cv.disc(512, 636, 10, p["berry"])
    cv.disc(512, 678, 10, (70, 140, 200))
    cv.disc(512, 720, 10, (90, 170, 90))
    # flour on the shoulders
    cv.ellipse(424, 574, 38, 10, p["flour"], alpha=0.65)
    cv.ellipse(600, 574, 32, 9, p["flour"], alpha=0.6)
    # legs + feet
    cv.rect(436, 788, 478, 806, p["mint_dark"])
    cv.rect(546, 788, 588, 806, p["mint_dark"])
    cv.ellipse(456, 806, 34, 12, p["mint_dark"])
    cv.ellipse(568, 806, 34, 12, p["mint_dark"])


def loaf_outline(cx, cy, rx, ry, tilt_deg, droop):
    """Lopsided loaf silhouette: a rotated ellipse whose low side sags."""
    ang = math.radians(tilt_deg)
    pts = []
    for k in range(72):
        t = 2 * math.pi * k / 72
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        if ex < 0:
            ey += droop * (-ex / rx) ** 2
        x = cx + ex * math.cos(ang) - ey * math.sin(ang)
        y = cy + ex * math.sin(ang) + ey * math.cos(ang)
        pts.append((x, y))
    return pts


def paint_loaf(cv):
    p = PALETTE
    cx, cy = 512, 678
    # dark rim first, then the crust, so the loaf pops off the robot
    cv.polygon(loaf_outline(cx, cy, 193, 120, -24, 26), p["crust_dark"])
    cv.polygon(loaf_outline(cx, cy, 185, 112, -24, 26), p["crust"])
    # sagging blob at the low left end
    cv.ellipse(cx - 152, cy + 96, 56, 44, p["crust"])
    # golden top light
    cv.ellipse(cx + 34, cy - 56, 120, 36, p["crust_light"], alpha=0.7)
    # scoring slashes, rotated with the loaf
    ang = math.radians(-24)
    for lx, ly in ((-64, -26), (2, -46), (66, -50)):
        dx, dy = lx * math.cos(ang) - ly * math.sin(ang), \
            lx * math.sin(ang) + ly * math.cos(ang)
        ex, ey = (lx + 26) * math.cos(ang) - (ly + 20) * math.sin(ang), \
            (lx + 26) * math.sin(ang) + (ly + 20) * math.cos(ang)
        cv.stroke(cx + dx, cy + dy, cx + ex, cy + ey, 12, p["crust_dark"])
        cv.stroke(cx + dx, cy + dy, cx + ex, cy + ey, 4,
                  p["crust_light"], alpha=0.6)
    # light flour dusting on the loaf
    cv.ellipse(cx - 52, cy - 66, 58, 14, p["flour"], alpha=0.55)
    cv.ellipse(cx + 96, cy - 28, 38, 11, p["flour"], alpha=0.5)
    rng = random.Random(11)
    for _ in range(36):
        cv.disc(cx + rng.uniform(-175, 175), cy + rng.uniform(-100, 85),
                rng.uniform(1, 3), p["flour"],
                alpha=rng.uniform(0.3, 0.65))


def paint_arms(cv):
    """Arms drawn after the loaf, so the little hands grip its sides."""
    p = PALETTE
    cv.stroke(404, 624, 352, 748, 22, p["mint"])
    cv.stroke(620, 624, 672, 632, 22, p["mint"])
    cv.disc(352, 752, 17, p["mint_dark"])
    cv.disc(672, 628, 17, p["mint_dark"])


def paint_dust(cv):
    p = PALETTE
    rng = random.Random(21)
    for _ in range(30):
        cv.disc(rng.uniform(320, 704), rng.uniform(320, 540),
                rng.uniform(1, 3), p["flour"],
                alpha=rng.uniform(0.15, 0.4))
    # a few crumbs on the counter under the loaf
    for _ in range(12):
        cv.disc(rng.uniform(340, 700), rng.uniform(830, 880),
                rng.uniform(2, 4), p["crust_dark"],
                alpha=rng.uniform(0.5, 0.8))


# ---- png ----

def save_png(pixels, path):
    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(kind, data):
        head = struct.pack(">I", len(data)) + kind + data
        return head + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    cv = Canvas()
    paint_wall(cv)
    paint_window(cv)
    paint_shelf(cv)
    paint_counter(cv)
    paint_sack(cv)
    paint_pin(cv)
    paint_robot(cv)
    paint_loaf(cv)
    paint_arms(cv)
    paint_dust(cv)
    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", ".")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "entry.png")
    n = save_png(cv.shrink(), path)
    print("wrote", path, n, "bytes")


if __name__ == "__main__":
    main()
