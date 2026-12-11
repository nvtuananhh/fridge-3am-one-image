#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M.  (make.fun, FREE $2)

Pure-stdlib program: draws one 1024x1024 PNG of the inside of a fridge at
3 a.m. and writes it to $MAKEFUN_OUTPUT_DIR/entry.png (default /output).

The joke, readable in two seconds at thumbnail size:
  A big MILK carton in a night-guard cap stands on the middle shelf holding
  a flashlight. Its beam catches a little YOGURT cup mid-sneak -- one foot
  raised, clutching a stolen cookie, frozen in the light. Behind them the
  other food (eggs, pickles, leftovers, a sleeping ketchup bottle) watches
  from the top shelf. A wall clock reads 3:00. No words carry the joke:
  the cap + flashlight + beam + caught-in-the-act pose tell it.

Drawn with a tiny span-based rasterizer (rects, rounded rects, ellipses,
polygons, gradients, translucent beams) and a hand-written PNG encoder, so
the program runs on the grading machine with the standard library only.
No PIL, no network, no files read.
"""

import math
import os
import random
import struct
import sys
import zlib

W = 1024
H = 1024

# ---------------------------------------------------------------- palette
INK = (24, 28, 36)          # outlines / dark
BG_TOP = (26, 47, 71)
BG_MID = (18, 35, 58)
BG_BOT = (10, 21, 38)
WALL = (30, 53, 80)
WALL_HI = (58, 90, 125)
SHELF_LINE = (127, 168, 204)
SHELF_BAND = (42, 74, 107)
LIGHT_WARM = (255, 233, 184)
CREAM = (247, 243, 232)
MILK_SHADE = (217, 210, 189)
NAVY = (31, 58, 95)
GOLD = (232, 182, 76)
BLUE_BAND = (47, 111, 178)
PINK = (239, 127, 168)
CUP = (251, 250, 245)
COOKIE = (176, 122, 66)
COOKIE_CHIP = (94, 58, 28)
CLOCK_FACE = (245, 234, 208)
EGG = (250, 247, 238)
PICKLE = (122, 168, 74)
JAR_GLASS = (88, 128, 92)
KETCHUP = (198, 52, 44)
APPLE = (204, 64, 52)
CARROT = (232, 122, 44)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def blend(fg, bg, alpha):
    """alpha 0..255: fg over bg, pre-blended colour (bg assumed opaque)."""
    a = alpha / 255.0
    return tuple(int(fg[i] * a + bg[i] * (1.0 - a)) for i in range(3))


# ---------------------------------------------------------------- canvas
class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.buf = bytearray(w * h * 3)

    def span(self, x0, x1, y, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w - 1, int(x1))
        if x1 < x0:
            return
        i = (y * self.w + x0) * 3
        n = x1 - x0 + 1
        self.buf[i:i + n * 3] = bytes(color) * n

    def span_blend(self, x0, x1, y, color, alpha):
        """Blend a horizontal run over what is already there (slow path)."""
        if y < 0 or y >= self.h or alpha <= 0:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w - 1, int(x1))
        if x1 < x0:
            return
        a = alpha / 255.0
        buf = self.buf
        base = (y * self.w + x0) * 3
        r, g, b = color
        for k in range(x1 - x0 + 1):
            i = base + k * 3
            buf[i] = int(r * a + buf[i] * (1.0 - a))
            buf[i + 1] = int(g * a + buf[i + 1] * (1.0 - a))
            buf[i + 2] = int(b * a + buf[i + 2] * (1.0 - a))

    def rect(self, x0, y0, x1, y1, color):
        for y in range(max(0, int(y0)), min(self.h, int(y1) + 1)):
            self.span(x0, x1, y, color)

    def vgrad(self, x0, y0, x1, y1, top, bottom):
        n = max(1, int(y1) - int(y0))
        for k in range(n + 1):
            self.span(x0, x1, int(y0) + k, lerp(top, bottom, k / n))

    def ellipse(self, cx, cy, rx, ry, color):
        rx = float(rx)
        ry = float(ry)
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry
            if abs(dy) > 1:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self.span(cx - dx, cx + dx, y, color)

    def ellipse_blend(self, cx, cy, rx, ry, color, alpha):
        rx = float(rx)
        ry = float(ry)
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry
            if abs(dy) > 1:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self.span_blend(cx - dx, cx + dx, y, color, alpha)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def rrect(self, x0, y0, x1, y1, rad, color):
        rad = min(rad, (x1 - x0) / 2.0, (y1 - y0) / 2.0)
        for y in range(int(y0), int(y1) + 1):
            # horizontal extent of a rounded rect on this row
            if y < y0 + rad:
                dy = (y0 + rad) - y
                dx = rad - math.sqrt(max(0.0, rad * rad - dy * dy))
                self.span(x0 + dx, x1 - dx, y, color)
            elif y > y1 - rad:
                dy = y - (y1 - rad)
                dx = rad - math.sqrt(max(0.0, rad * rad - dy * dy))
                self.span(x0 + dx, x1 - dx, y, color)
            else:
                self.span(x0, x1, y, color)

    def poly(self, pts, color):
        """Scanline fill of a simple polygon (list of (x, y))."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        edges = []
        n = len(pts)
        for i in range(n):
            x0, yy0 = pts[i]
            x1, yy1 = pts[(i + 1) % n]
            if yy0 == yy1:
                continue
            edges.append((yy0, yy1, x0, x1))
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            xs = []
            for yy0, yy1, x0, x1 in edges:
                if min(yy0, yy1) <= y < max(yy0, yy1):
                    t = (y - yy0) / (yy1 - yy0)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.span(xs[k], xs[k + 1], y, color)

    def poly_blend(self, pts, color, alpha):
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        edges = []
        n = len(pts)
        for i in range(n):
            x0, yy0 = pts[i]
            x1, yy1 = pts[(i + 1) % n]
            if yy0 == yy1:
                continue
            edges.append((yy0, yy1, x0, x1))
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            xs = []
            for yy0, yy1, x0, x1 in edges:
                if min(yy0, yy1) <= y < max(yy0, yy1):
                    t = (y - yy0) / (yy1 - yy0)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.span_blend(xs[k], xs[k + 1], y, color, alpha)

    def thick_line(self, x0, y0, x1, y1, width, color):
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        r = width / 2.0
        for k in range(steps + 1):
            t = k / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, color)

    def outline_ellipse(self, cx, cy, rx, ry, color, ow):
        self.ellipse(cx, cy, rx + ow, ry + ow, color)


# ---------------------------------------------------------------- 5x7 font
FONT = {
    'M': ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    'I': ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"),
    'L': ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    'K': ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    'G': (".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."),
    'U': ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    'A': (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    'R': ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    'D': ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
}


def draw_text(cv, x, y, s, scale, color):
    cx = x
    for ch in s:
        glyph = FONT.get(ch)
        if glyph is None:
            cx += 6 * scale
            continue
        for row, line in enumerate(glyph):
            for col, c in enumerate(line):
                if c == '#':
                    cv.rect(cx + col * scale, y + row * scale,
                            cx + col * scale + scale - 1,
                            y + row * scale + scale - 1, color)
        cx += 6 * scale


def text_width(s, scale):
    return len(s) * 6 * scale - scale

# ---------------------------------------------------------------- scene
def draw_scene(cv):
    # ---- back wall: cold vertical gradient, darker at the floor
    cv.vgrad(0, 0, W - 1, H - 1, BG_TOP, BG_BOT)
    # faint horizontal cool band behind the main stage (light spill)
    for y in range(340, 660):
        t = 1.0 - abs(y - 500) / 320.0
        cv.span_blend(90, 934, y, (64, 100, 140), int(10 * t))

    # ---- side walls with inner edge highlight
    cv.rect(0, 0, 66, H - 1, WALL)
    cv.rect(958, 0, W - 1, H - 1, WALL)
    cv.rect(66, 0, 72, H - 1, WALL_HI)
    cv.rect(952, 0, 958, H - 1, WALL_HI)
    cv.rect(0, 0, W - 1, 14, (12, 24, 40))          # ceiling strip

    # ---- ceiling light fixture + glow (top centre)
    cv.ellipse_blend(512, 44, 300, 110, LIGHT_WARM, 26)
    cv.ellipse_blend(512, 42, 190, 70, LIGHT_WARM, 40)
    cv.rrect(392, 16, 632, 56, 14, (232, 226, 208))
    cv.rrect(404, 24, 620, 48, 9, LIGHT_WARM)
    cv.rrect(404, 24, 620, 34, 9, (255, 248, 224))
    # wide soft cone of fridge light falling onto the middle shelf
    cv.poly_blend([(410, 56), (614, 56), (800, 640), (224, 640)],
                  LIGHT_WARM, 8)
    cv.poly_blend([(440, 56), (584, 56), (700, 640), (324, 640)],
                  LIGHT_WARM, 8)

    # ---- wall clock, 3:00 (top right)
    cv.outline_ellipse(880, 112, 54, 54, INK, 5)
    cv.circle(880, 112, 54, CLOCK_FACE)
    cv.circle(880, 112, 46, (252, 244, 224))
    # tick marks (12 / 3 / 6 / 9) as small dots
    for ang in (0, 90, 180, 270):
        a = math.radians(ang - 90)
        cv.circle(880 + math.cos(a) * 38, 112 + math.sin(a) * 38, 3, INK)
    # hands: hour -> 3 (right), minute -> 12 (up): it is 3:00
    cv.thick_line(880, 112, 908, 112, 7, INK)    # hour hand
    cv.thick_line(880, 112, 880, 76, 5, INK)     # minute hand
    cv.circle(880, 112, 6, INK)

    # ---- top shelf (y=300): the watching crowd, dimmer + smaller
    shelf(300)
    # egg carton, eggs peeking with eyes
    cv.rrect(118, 236, 300, 300, 10, (96, 110, 128))
    cv.rrect(118, 236, 300, 258, 10, (120, 136, 154))
    for i, ex in enumerate((158, 208, 258)):
        cv.ellipse(ex, 232, 24, 30, EGG)
        cv.circle(ex - 8, 226, 4, INK)
        cv.circle(ex + 8, 226, 4, INK)
        cv.circle(ex - 7, 227, 1, (255, 255, 255))
        cv.circle(ex + 9, 227, 1, (255, 255, 255))
    # ketchup bottle, asleep (tilted, nightcap, closed eyes)
    cv.poly([(612, 296), (652, 296), (658, 224), (640, 206),
             (622, 206), (604, 224)], KETCHUP)
    cv.rect(620, 196, 644, 210, (240, 240, 240))
    cv.poly([(616, 198), (648, 198), (632, 172)], (58, 90, 160))  # nightcap
    cv.circle(632, 172, 5, (240, 240, 240))
    cv.thick_line(622, 248, 632, 252, 3, INK)   # closed eye arcs
    cv.thick_line(638, 248, 648, 252, 3, INK)
    # pickle jar, pickles watching
    cv.rrect(700, 208, 806, 300, 14, (52, 84, 62))
    cv.rrect(708, 216, 798, 292, 10, JAR_GLASS)
    cv.ellipse(736, 258, 18, 34, PICKLE)
    cv.ellipse(772, 258, 18, 34, PICKLE)
    cv.circle(730, 250, 4, INK)
    cv.circle(744, 250, 4, INK)
    cv.circle(766, 250, 4, INK)
    cv.circle(780, 250, 4, INK)
    cv.rrect(696, 196, 810, 214, 6, (180, 60, 50))
    # leftover tub, lid ajar, eyes inside
    cv.rrect(828, 244, 948, 300, 8, (168, 178, 190))
    cv.rrect(834, 250, 942, 294, 6, (120, 132, 148))
    cv.poly([(824, 240), (952, 232), (950, 244), (826, 250)], (200, 208, 218))
    cv.circle(868, 244, 5, INK)
    cv.circle(892, 244, 5, INK)
    cv.circle(870, 245, 1, (255, 255, 255))
    cv.circle(894, 245, 1, (255, 255, 255))

    # ---- middle shelf (y=640): the main stage
    shelf(640)
    # soft shadows on the shelf
    cv.ellipse_blend(430, 646, 160, 16, (4, 8, 16), 110)
    cv.ellipse_blend(772, 646, 100, 13, (4, 8, 16), 110)

    # ---- MILK carton, the night guard (hero, centre-left)
    # gable roof: outline then fill
    cv.poly([(292, 388), (568, 388), (516, 296), (344, 296)], INK)
    cv.poly([(300, 384), (560, 384), (512, 304), (348, 304)], CREAM)
    cv.poly([(430, 384), (560, 384), (512, 304), (448, 304)], MILK_SHADE)
    # body: outline then fill
    cv.rect(292, 380, 568, 648, INK)
    cv.rect(300, 388, 560, 640, CREAM)
    cv.rect(470, 388, 560, 640, MILK_SHADE)          # right-side shade
    cv.rect(300, 388, 312, 640, (255, 252, 244))     # left light edge
    # guard cap on the gable ridge
    cv.rrect(372, 256, 488, 300, 16, NAVY)
    cv.rrect(356, 288, 504, 306, 10, NAVY)           # brim
    cv.rrect(372, 256, 488, 272, 16, (44, 78, 128))
    # gold star badge on the cap
    star(cv, 430, 282, 13, GOLD)
    # face: stern eyes looking right, flat mouth
    cv.ellipse(366, 462, 22, 26, (255, 255, 255))
    cv.ellipse(478, 462, 22, 26, (255, 255, 255))
    cv.circle(372, 464, 10, INK)
    cv.circle(484, 464, 10, INK)
    cv.circle(375, 461, 3, (255, 255, 255))
    cv.circle(487, 461, 3, (255, 255, 255))
    cv.thick_line(342, 428, 392, 438, 6, INK)       # brows, angled down
    cv.thick_line(502, 428, 452, 438, 6, INK)
    cv.thick_line(404, 528, 452, 528, 6, INK)       # flat mouth
    # "MILK" label
    draw_text(cv, 430 - text_width("MILK", 6) // 2, 566, "MILK", 6, NAVY)
    # "GUARD" chest tag
    cv.rrect(452, 396, 544, 428, 6, GOLD)
    cv.rrect(456, 400, 540, 424, 4, (246, 214, 120))
    draw_text(cv, 452 + (92 - text_width("GUARD", 2)) // 2, 404,
              "GUARD", 2, NAVY)
    # right arm holding the flashlight
    cv.thick_line(556, 500, 606, 544, 26, CREAM)
    cv.circle(606, 544, 15, CREAM)               # hand
    cv.poly([(598, 524), (646, 570), (630, 594), (584, 548)], (40, 44, 52))
    cv.poly([(642, 566), (660, 584), (646, 604), (628, 588)], (90, 96, 106))
    cv.circle(652, 590, 9, LIGHT_WARM)          # bright lens
    cv.circle(652, 590, 4, (255, 252, 230))

    # ---- flashlight beam: three layered translucent cones to the yogurt
    cv.poly_blend([(658, 592), (842, 536), (862, 668), (676, 628)],
                  LIGHT_WARM, 105)
    cv.poly_blend([(658, 592), (828, 550), (848, 656), (676, 622)],
                  LIGHT_WARM, 135)
    cv.poly_blend([(658, 592), (812, 562), (832, 644), (676, 616)],
                  LIGHT_WARM, 165)
    # light pool around the caught yogurt
    cv.ellipse_blend(766, 624, 92, 46, LIGHT_WARM, 105)

    # ---- YOGURT cup, caught mid-sneak (right, inside the beam)
    # raised foot, attached to the cup's lower-right corner + motion ticks
    cv.outline_ellipse(816, 638, 17, 10, INK, 2)
    cv.ellipse(816, 638, 17, 10, (250, 250, 250))
    cv.thick_line(852, 606, 866, 598, 4, LIGHT_WARM)
    cv.thick_line(854, 626, 868, 624, 4, LIGHT_WARM)
    # cup body (trapezoid) + pink lid
    cv.poly([(696, 556), (834, 556), (824, 652), (706, 652)], INK)
    cv.poly([(702, 562), (828, 562), (818, 646), (712, 646)], CUP)
    cv.ellipse(765, 556, 70, 13, PINK)
    cv.ellipse(765, 552, 70, 11, (246, 158, 190))
    # stolen cookie in its left hand
    cv.thick_line(704, 598, 680, 612, 14, CUP)
    cv.circle(672, 616, 20, COOKIE)
    cv.circle(665, 609, 4, COOKIE_CHIP)
    cv.circle(679, 621, 4, COOKIE_CHIP)
    cv.circle(672, 624, 3, COOKIE_CHIP)
    # scared face: wide eyes, open mouth
    cv.ellipse(740, 590, 14, 17, (255, 255, 255))
    cv.ellipse(790, 590, 14, 17, (255, 255, 255))
    cv.circle(740, 592, 7, INK)
    cv.circle(790, 592, 7, INK)
    cv.circle(742, 589, 2, (255, 255, 255))
    cv.circle(792, 589, 2, (255, 255, 255))
    cv.thick_line(724, 566, 752, 562, 4, INK)       # raised brows
    cv.thick_line(806, 566, 778, 562, 4, INK)
    cv.ellipse(765, 622, 11, 14, INK)               # open mouth
    cv.ellipse(765, 625, 6, 8, (120, 40, 44))
    # sweat drop
    cv.poly([(840, 558), (851, 580), (829, 580)], (140, 190, 235))
    cv.circle(840, 582, 10, (140, 190, 235))

    # ---- third shelf (y=790): more sleepy food, fills the lower band
    shelf(790)
    # jam jar
    cv.rrect(150, 716, 232, 790, 10, (120, 40, 70))
    cv.rrect(156, 722, 226, 784, 8, (168, 52, 92))
    cv.rrect(146, 704, 236, 720, 6, (210, 200, 190))
    cv.circle(182, 752, 4, INK)
    cv.circle(206, 752, 4, INK)
    # butter dish, dozing
    cv.ellipse(360, 788, 66, 10, (210, 208, 214))
    cv.rrect(312, 742, 408, 788, 8, (238, 204, 92))
    cv.rrect(312, 742, 408, 756, 8, (246, 220, 130))
    cv.thick_line(338, 766, 350, 769, 3, INK)
    cv.thick_line(372, 766, 384, 769, 3, INK)
    # cheese wedge with eyes
    cv.poly([(620, 790), (730, 790), (724, 726), (700, 716)], (238, 196, 84))
    cv.circle(668, 762, 6, (200, 160, 50))
    cv.circle(700, 772, 5, (200, 160, 50))
    cv.circle(656, 748, 4, INK)
    cv.circle(678, 748, 4, INK)
    # soda can with straw
    cv.rrect(800, 716, 862, 790, 10, (178, 48, 48))
    cv.rrect(806, 722, 856, 784, 8, (198, 66, 60))
    cv.thick_line(836, 716, 852, 684, 6, (240, 240, 240))
    cv.circle(822, 752, 4, INK)
    cv.circle(844, 752, 4, INK)

    # ---- bottom: crisper drawer, food asleep
    cv.rrect(96, 820, 928, 972, 12, (58, 88, 122))
    cv.rrect(104, 828, 920, 964, 10, (30, 54, 84))
    # apple, asleep (closed eyes)
    cv.circle(258, 906, 36, APPLE)
    cv.ellipse(258, 906, 36, 32, APPLE)
    cv.thick_line(240, 902, 252, 906, 3, INK)
    cv.thick_line(264, 902, 276, 906, 3, INK)
    cv.thick_line(258, 870, 258, 884, 5, (90, 130, 70))
    cv.ellipse(272, 876, 12, 6, (110, 160, 80))
    # carrot, lying down
    cv.poly([(560, 914), (700, 900), (700, 926), (560, 926)], CARROT)
    cv.circle(700, 913, 13, CARROT)
    cv.poly([(560, 908), (520, 890), (528, 914), (516, 920)], (110, 160, 80))
    # drawer glass front (translucent over the sleepers)
    for y in range(828, 965):
        cv.span_blend(104, 920, y, (170, 200, 230), 26)
    cv.rect(430, 830, 594, 840, (200, 220, 240))     # drawer handle
    # floor shadow at the very bottom
    cv.vgrad(0, 980, W - 1, H - 1, (8, 16, 30), (4, 8, 16))

    # ---- subtle grain so flat areas are not dead plastic
    rnd = random.Random(304)
    for _ in range(9000):
        x = rnd.randrange(72, 952)
        y = rnd.randrange(16, 1010)
        if rnd.random() < 0.5:
            cv.span_blend(x, x, y, (255, 255, 255), 7)
        else:
            cv.span_blend(x, x, y, (0, 0, 0), 9)


def shelf(y):
    cv = shelf.cv
    cv.rect(72, y, 952, y + 8, SHELF_BAND)
    cv.rect(72, y, 952, y + 2, SHELF_LINE)
    cv.rect(72, y + 9, 952, y + 12, (10, 20, 34))


def star(cv, cx, cy, r, color):
    pts = []
    for k in range(10):
        ang = math.radians(-90 + k * 36)
        rr = r if k % 2 == 0 else r * 0.45
        pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
    cv.poly(pts, color)


# bind the canvas into shelf() without a global
def _bind(cv):
    shelf.cv = cv


# ---------------------------------------------------------------- PNG out
def write_png(cv, path):
    raw = bytearray()
    w, h = cv.w, cv.h
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += cv.buf[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(outdir, exist_ok=True)
    cv = Canvas(W, H)
    _bind(cv)
    draw_scene(cv)
    path = os.path.join(outdir, "entry.png")
    size = write_png(cv, path)
    print("wrote %s (%d bytes, %dx%d)" % (path, size, W, H))


if __name__ == "__main__":
    main()
