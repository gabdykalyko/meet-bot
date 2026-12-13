"""Hokage Meet avatar: a calendar page wearing a ninja headband, one day ringed, a map pin. Our own drawing."""

import math
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

K = 4
W = 640 * K


def s(v):
    return int(round(v * K))


rad = Image.radial_gradient("L").resize((W, W))
img = Image.composite(Image.new("RGB", (W, W), (232, 84, 20)), Image.new("RGB", (W, W), (255, 168, 40)), rad)
d = ImageDraw.Draw(img, "RGBA")
cx, cy = 320, 330
for i in range(28):
    a0 = 2 * math.pi * i / 28
    a1 = a0 + 2 * math.pi / 28 * 0.45
    d.polygon([(s(cx), s(cy)), (s(cx + 700 * math.cos(a0)), s(cy + 700 * math.sin(a0))), (s(cx + 700 * math.cos(a1)), s(cy + 700 * math.sin(a1)))], fill=(255, 220, 120, 45))


def shuriken(x, y, r, rot, col=(52, 58, 72, 255)):
    pts = []
    for k in range(8):
        ang = rot + k * math.pi / 4
        rr = r if k % 2 == 0 else r * 0.32
        pts.append((s(x + rr * math.cos(ang)), s(y + rr * math.sin(ang))))
    d.polygon(pts, fill=col)
    d.ellipse([s(x - r * 0.12), s(y - r * 0.12), s(x + r * 0.12), s(y + r * 0.12)], fill=(255, 190, 80, 255))


random.seed(3)
for x, y, r in [(85, 120, 24), (560, 95, 20), (70, 470, 18), (575, 480, 22), (200, 60, 13)]:
    shuriken(x, y, r, random.uniform(0, math.pi))

sh = Image.new("RGBA", (W, W), (0, 0, 0, 0))
ImageDraw.Draw(sh).ellipse([s(140), s(540), s(500), s(585)], fill=(110, 30, 0, 110))
sh = sh.filter(ImageFilter.GaussianBlur(s(12)))
img.paste(sh, (0, 0), sh)
d = ImageDraw.Draw(img, "RGBA")

navy, navy_dark = (36, 44, 70), (24, 30, 52)
# calendar page
x0, y0, x1, y1 = 150, 150, 490, 555
d.rounded_rectangle([s(x0 + 8), s(y0 + 10), s(x1 + 8), s(y1 + 10)], radius=s(30), fill=(190, 70, 20, 120))
d.rounded_rectangle([s(x0), s(y0), s(x1), s(y1)], radius=s(30), fill=(255, 250, 242))
# header = headband with tails and a metal plate
d.rounded_rectangle([s(x0), s(y0), s(x1), s(y0 + 95)], radius=s(30), fill=navy)
d.rectangle([s(x0), s(y0 + 60), s(x1), s(y0 + 95)], fill=navy)
d.polygon([(s(x1 - 6), s(y0 + 30)), (s(x1 + 95), s(y0 - 10)), (s(x1 + 105), s(y0 + 20)), (s(x1 - 4), s(y0 + 60))], fill=navy_dark)
d.polygon([(s(x1 - 6), s(y0 + 50)), (s(x1 + 80), s(y0 + 70)), (s(x1 + 72), s(y0 + 98)), (s(x1 - 6), s(y0 + 80))], fill=(18, 24, 44))
px0, px1, py0, py1 = 245, 395, 168, 228
d.rounded_rectangle([s(px0), s(py0), s(px1), s(py1)], radius=s(10), fill=(196, 204, 214))
d.rounded_rectangle([s(px0 + 5), s(py0 + 5), s(px1 - 5), s(py0 + 16)], radius=s(6), fill=(232, 238, 244))
for bx in (px0 + 14, px1 - 14):
    for by in (py0 + 13, py1 - 13):
        d.ellipse([s(bx - 5), s(by - 5), s(bx + 5), s(by + 5)], fill=(140, 150, 162))
shuriken(320, 199, 20, math.pi / 8, col=(92, 102, 116, 255))
# binder rings
for rx in (205, 435):
    d.rounded_rectangle([s(rx - 9), s(y0 - 28), s(rx + 9), s(y0 + 22)], radius=s(9), fill=(150, 158, 170))

# day grid
gx0, gy0, cell = 182, 275, 46
for row in range(5):
    for col in range(6):
        x, y = gx0 + col * cell + 10, gy0 + row * cell
        d.rounded_rectangle([s(x), s(y), s(x + 26), s(y + 26)], radius=s(6), fill=(226, 220, 210))
# the chosen day, ringed
hx, hy = gx0 + 4 * cell + 23, gy0 + 2 * cell + 13
d.ellipse([s(hx - 30), s(hy - 30), s(hx + 30), s(hy + 30)], outline=(240, 100, 20), width=s(8))
d.rounded_rectangle([s(hx - 13), s(hy - 13), s(hx + 13), s(hy + 13)], radius=s(6), fill=(255, 140, 30))
# check marks on two days
for col, row in ((1, 1), (2, 3)):
    x, y = gx0 + col * cell + 10, gy0 + row * cell
    d.line([s(x + 5), s(y + 14), s(x + 11), s(y + 21), s(x + 23), s(y + 5)], fill=(40, 160, 90), width=s(5), joint="curve")

# map pin over the page corner
mx, my = 445, 470
d.ellipse([s(mx - 44), s(my - 70), s(mx + 44), s(my + 18)], fill=(220, 50, 40))
d.polygon([(s(mx - 38), s(my - 10)), (s(mx + 38), s(my - 10)), (s(mx), s(my + 60))], fill=(220, 50, 40))
d.ellipse([s(mx - 17), s(my - 43), s(mx + 17), s(my - 9)], fill=(255, 250, 242))

out = img.resize((640, 640), Image.LANCZOS)
out.save(sys.argv[1] if len(sys.argv) > 1 else "avatar.png")
