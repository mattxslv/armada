"""Trace the Odin 3 Portal render into an Armada device drawing.

Body lines come from the render's silhouette and its face-plate edge; the
controls are placed as primitives at positions measured from the render.
Output uses the Odin 3 drawing's coordinate frame (front view inside
viewBox 177 245 670 277) so DeviceDrawing's crop and animations apply.
"""
import sys
import cv2
import numpy as np

RENDER, OUT = sys.argv[1], sys.argv[2]
S = 0.48


def X(x):
    return 512 + (x - 871) * S


def Y(y):
    return 383.5 + (y - 388) * S


def f(v):
    return f"{v:.1f}".rstrip("0").rstrip(".")


def path_from_contour(c, smooth=16, n=1400, eps=0.25):
    # Resample evenly by arc length, then keep only low Fourier harmonics:
    # a smooth closed curve without pixel or antialias wobble.
    p = c[:, 0, :].astype(np.float64)
    p = np.vstack([p, p[:1]])
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    t = np.linspace(0, d[-1], n, endpoint=False)
    z = np.interp(t, d, p[:, 0]) + 1j * np.interp(t, d, p[:, 1])
    # Circular Gaussian along the arc: local, so corners do not ring.
    sig = smooth
    k = np.arange(-3 * sig, 3 * sig + 1)
    ker = np.exp(-k ** 2 / (2 * sig ** 2)); ker /= ker.sum()
    zp = np.concatenate([z[-len(k):], z, z[:len(k)]])
    z = np.convolve(zp, ker, mode="same")[len(k):-len(k)]
    pts = np.stack([X(z.real), Y(z.imag)], 1).astype(np.float32).reshape(-1, 1, 2)
    pts = cv2.approxPolyDP(pts, eps, True)[:, 0, :]
    return "M" + " L".join(f"{f(x)} {f(y)}" for x, y in pts) + "Z"


im = cv2.imread(RENDER, cv2.IMREAD_UNCHANGED)
alpha = im[:, :, 3]

# Outer silhouette, shoulders included.
cs, _ = cv2.findContours((alpha > 128).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
outer = max(cs, key=cv2.contourArea)

# Face-plate edge: the longest edge contour inside the silhouette.
g = cv2.cvtColor(im[:, :, :3], cv2.COLOR_BGR2GRAY).astype(np.float32)
g = (g * (alpha / 255.0)).astype(np.uint8)
e = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 1.5), 15, 40)
e = cv2.dilate(e, np.ones((2, 2), np.uint8))
# Fill the face plate from inside its edge so it traces as one loop.
fill = e.copy()
mask = np.zeros((e.shape[0] + 2, e.shape[1] + 2), np.uint8)
cv2.floodFill(fill, mask, (300, 400), 128)
plate = (fill == 128).astype(np.uint8)
plate = cv2.morphologyEx(plate, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
cs, _ = cv2.findContours(plate, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
face = max(cs, key=cv2.contourArea)
# The render's silhouette is ragged with edge shading; draw the shell as an
# even band around the face plate, its thickness measured on the render.
shell = cv2.dilate(plate, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29)))
cs, _ = cv2.findContours(shell, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
outer = max(cs, key=cv2.contourArea)
bx, by, bw, bh = cv2.boundingRect(outer)
# The screen is centred in the body; the render's sits a few pixels low.
SW, SH = 1281 - 462, 626 - 164
SX, SY = bx + (bw - SW) / 2, by + (bh - SH) / 2


def circle(cx, cy, r, extra=""):
    return f'<circle cx="{f(X(cx))}" cy="{f(Y(cy))}" r="{f(r * S)}"{extra}/>'


def rect(x0, y0, x1, y1, rx, extra=""):
    return (f'<rect x="{f(X(x0))}" y="{f(Y(y0))}" width="{f((x1 - x0) * S)}" '
            f'height="{f((y1 - y0) * S)}" rx="{f(rx * S)}"{extra}/>')


def label(cx, cy, size, inner):
    # Lucide icons are drawn on a 24-unit grid.
    sc = size / 24
    return (f'<g class="armada-label" transform="translate({f(X(cx) - size / 2)} {f(Y(cy) - size / 2)}) '
            f'scale({sc:.4f})" stroke-width="{f(1.5 / sc)}">{inner}</g>')


def stick(name, cx, cy):
    return (f'<g id="{name}">\n      {circle(cx, cy, 58)}\n      {circle(cx, cy, 40)}\n'
            f'      {circle(cx, cy, 28, " stroke-width=\"1.5\"")}\n    </g>')


def dpad(cx, cy):
    w, l = 22, 50  # half arm width, arm reach (render px)
    a, b, c = X(cx), Y(cy), w * S
    L, r = l * S, 3 * S

    def arm(dx, dy):
        # Arm from the centre point out to the reach, as a rounded box with a pointed root.
        if dy:
            s = -1 if dy < 0 else 1
            y0, y1 = b + s * c, b + s * L
            return (f"M{f(a - c)} {f(y0)}V{f(y1 - s * r)}Q{f(a - c)} {f(y1)} {f(a - c + r)} {f(y1)}"
                    f"H{f(a + c - r)}Q{f(a + c)} {f(y1)} {f(a + c)} {f(y1 - s * r)}V{f(y0)}L{f(a)} {f(b)}Z")
        s = -1 if dx < 0 else 1
        x0, x1 = a + s * c, a + s * L
        return (f"M{f(x0)} {f(b - c)}H{f(x1 - s * r)}Q{f(x1)} {f(b - c)} {f(x1)} {f(b - c + r)}"
                f"V{f(b + c - r)}Q{f(x1)} {f(b + c)} {f(x1 - s * r)} {f(b + c)}H{f(x0)}L{f(a)} {f(b)}Z")

    return (f'<g id="dpad">\n      {circle(cx, cy, 66, " stroke-width=\"1.5\"")}\n'
            f'      <path id="dpad-up" d="{arm(0, -1)}"/>\n'
            f'      <path id="dpad-right" d="{arm(1, 0)}"/>\n'
            f'      <path id="dpad-down" d="{arm(0, 1)}"/>\n'
            f'      <path id="dpad-left" d="{arm(-1, 0)}"/>\n    </g>')


def grille(x0, y, slant, n=4, gap=11, h=22):
    d = []
    for i in range(n):
        x = x0 + i * gap
        d.append(f"M{f(X(x))} {f(Y(y + h / 2))}L{f(X(x + slant))} {f(Y(y - h / 2))}")
    return f'<path d="{"".join(d)}"/>'


# Positions measured from the render (pixels).
ABXY = (1428, 273)
FACE = {"face-north": (0, -46), "face-east": (46, 0), "face-south": (0, 46), "face-west": (-46, 0)}
LETTERS = {"face-north": "Y", "face-east": "B", "face-south": "A", "face-west": "X"}

ICON_SQUARE = '<rect width="18" height="18" x="3" y="3" rx="2"/>'
ICON_PLAY = '<path d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"/>'
ICON_HOME = ('<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 '
             '2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>')
ICON_BACK = '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5 5.5 5.5 0 0 1-5.5 5.5H11"/>'

face_buttons = "\n    ".join(
    f'<circle id="{k}" cx="{f(X(ABXY[0] + dx))}" cy="{f(Y(ABXY[1] + dy))}" r="{f(24 * S)}"/>'
    for k, (dx, dy) in FACE.items())
face_letters = "\n      ".join(
    f'<text x="{f(X(ABXY[0] + dx))}" y="{f(Y(ABXY[1] + dy) + 5)}">{LETTERS[k]}</text>'
    for k, (dx, dy) in FACE.items())

# Top view reused from the Odin 3 drawing: the Portal shares its shoulder layout.
TOP_EDGE = '''  <g id="top-edge">
    <path id="l2" d="M193 210C193 184 211 165 240 165C266 167 283 185 292 210Z"/>
    <path id="r2" d="M830 210C830 184 812 165 783 165C757 167 740 185 731 210Z"/>
    <path d="M292 210Q294 202 302 202H721Q729 202 731 210"/>
    <path d="M189 228Q191 238 205 238H818Q832 238 834 228"/>
    <rect id="l1" x="189" y="212" width="108" height="16" rx="7"/>
    <rect id="r1" x="726" y="212" width="108" height="16" rx="7"/>
    <rect id="volume" x="546" y="214.5" width="65" height="11" rx="5.5"/>
    <rect id="power" x="631" y="211.5" width="42" height="17" rx="8.5"/>
  </g>
'''

# Shoulder edges seen from the front: the outline's top corners above the face plate.
FRONT_L1 = f"M{f(X(215))} {f(Y(200))}Q{f(X(250))} {f(Y(140))} {f(X(440))} {f(Y(134))}"
FRONT_R1 = f"M{f(X(1527))} {f(Y(200))}Q{f(X(1492))} {f(Y(140))} {f(X(1302))} {f(Y(134))}"

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="177 162 670 357" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round">
{TOP_EDGE}
  <g id="front">
    <path id="body" d="{path_from_contour(outer)}"/>
    {rect(SX, SY, SX + SW, SY + SH, 2).replace("<rect", '<rect id="screen"')}

    <g id="view">
      {circle(402, 208, 21)}
      {label(402, 208, 8.5, ICON_SQUARE)}
    </g>
    <g id="options">
      {circle(1338, 203, 21)}
      {label(1340, 203, 8.5, ICON_PLAY)}
    </g>
    {circle(1329, 256, 3, ' stroke-width="1.5"')}

    {stick("left-stick", 315, 280)}
    {stick("right-stick", 1378, 413)}

    {dpad(366, 424)}

    {circle(ABXY[0], ABXY[1], 78, ' stroke-width="1.5"')}
    {face_buttons}
    <g class="armada-label" fill="currentColor" stroke="none" font-family="Inter, sans-serif" font-size="13" font-weight="bold" text-anchor="middle">
      {face_letters}
    </g>

    <g id="left-speaker" stroke-width="1.5">
      {rect(300, 518, 423, 561, 21.5)}
      {grille(318, 540, 5)}
    </g>
    <g id="right-speaker" stroke-width="1.5">
      {rect(1323, 513, 1443, 555, 21)}
      {grille(1388, 534, 5)}
    </g>

    <g id="home">
      {circle(403, 540, 16)}
      {label(403, 540, 9, ICON_HOME)}
    </g>
    <g id="back">
      {circle(1345, 534, 16)}
      {label(1345, 534, 9, ICON_BACK)}
    </g>

    <g id="pointer" transform="translate(480 357) scale(2.5)" fill="currentColor" stroke="none">
      <path d="M4.037 4.688a.495.495 0 0 1 .651-.651l16 6.5a.5.5 0 0 1-.063.947l-6.124 1.58a2 2 0 0 0-1.438 1.435l-1.579 6.126a.5.5 0 0 1-.947.063z"/>
    </g>

    <g id="paddles" class="armada-back" stroke-dasharray="3 5">
      <ellipse id="paddle-left" cx="346" cy="398" rx="15" ry="24" transform="rotate(20 346 398)"/>
      <ellipse id="paddle-right" cx="678" cy="398" rx="15" ry="24" transform="rotate(-20 678 398)"/>
    </g>
    <g class="armada-back" fill="currentColor" stroke="none" font-family="Inter, sans-serif" font-size="11" text-anchor="middle">
      <text x="346" y="402">L4</text>
      <text x="678" y="402">R4</text>
    </g>
  </g>
</svg>
'''
open(OUT, "w", newline="\n").write(svg)
print(len(svg), "bytes")
