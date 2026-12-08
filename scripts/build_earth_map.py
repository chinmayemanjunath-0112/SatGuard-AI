"""Render static/images/earth_map.png (equirectangular) from Natural Earth land data.

Source: world-atlas land-110m TopoJSON (Natural Earth, public domain).
No network access needed. Usage:  python scripts/build_earth_map.py
The PNG is used as the Three.js Earth texture and as the 2D ground-track map.
"""
import json
import pathlib
import sys

from PIL import Image, ImageDraw, ImageFilter

ROOT = pathlib.Path(__file__).resolve().parent.parent
W, H = 2048, 1024
OCEAN = (8, 22, 48)
LAND = (30, 86, 92)
LAND_EDGE = (70, 170, 170)
GRID = (22, 48, 84)


def decode_arcs(topo):
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)
    return arcs


def ring_points(arc_ids, arcs):
    pts = []
    for i in arc_ids:
        seg = arcs[i] if i >= 0 else list(reversed(arcs[~i]))
        pts.extend(seg if not pts else seg[1:])
    return pts


def unwrap_ring(pts):
    """Unwrap longitudes so a ring crossing the antimeridian is continuous.

    If the ring encircles a pole, the unwrapped end is 360 deg away from the
    start; close it along the pole so the fill is correct.
    """
    out = [pts[0]]
    for lon, lat in pts[1:]:
        prev = out[-1][0]
        while lon - prev > 180:
            lon -= 360
        while lon - prev < -180:
            lon += 360
        out.append((lon, lat))
    if abs(out[-1][0] - out[0][0]) > 180:
        pole = -90 if sum(p[1] for p in out) < 0 else 90
        out += [(out[-1][0], pole), (out[0][0], pole)]
    return out


def to_px(lon, lat):
    return ((lon + 180) / 360 * W, (90 - lat) / 180 * H)


def main():
    topo = json.loads((ROOT / "scripts/data/land-110m.json").read_text())
    arcs = decode_arcs(topo)
    img = Image.new("RGB", (W, H), OCEAN)
    d = ImageDraw.Draw(img)
    for lon in range(-180, 181, 30):
        d.line([to_px(lon, -90), to_px(lon, 90)], fill=GRID, width=1)
    for lat in range(-60, 61, 30):
        d.line([to_px(-180, lat), to_px(180, lat)], fill=GRID, width=1)
    geoms = topo["objects"]["land"]["geometries"]
    polys = []
    for g in geoms:
        if g["type"] == "Polygon":
            polys.append(g["arcs"])
        elif g["type"] == "MultiPolygon":
            polys.extend(g["arcs"])
    for rings in polys:
        for n, ring in enumerate(rings):
            raw = unwrap_ring(ring_points(ring, arcs))
            if len(raw) < 3:
                continue
            for shift in (-360, 0, 360):  # repeat so wrapped parts appear on both edges
                pts = [to_px(lon + shift, lat) for lon, lat in raw]
                d.polygon(pts, fill=LAND if n == 0 else OCEAN)
                d.line(pts + [pts[0]], fill=LAND_EDGE, width=1)
    img = img.filter(ImageFilter.SMOOTH)
    out = ROOT / "static/images/earth_map.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, optimize=True)
    print("wrote", out, out.stat().st_size, "bytes")


if __name__ == "__main__":
    sys.exit(main())
