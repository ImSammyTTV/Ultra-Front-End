"""Draws the globe beside each language in Settings > General > More languages: app/assets/globes/<code>.png, a globe
turned to where the language is spoken, with that country lit up. The outlines are Natural Earth's 1:50m countries
(public domain): ne_50m_admin_0_countries.geojson from github.com/nvkelso/natural-earth-vector.
python tools/lang_globes.py <ne_50m_admin_0_countries.geojson>     (needs Pillow and numpy)"""
import json, os, sys
import numpy as np
from PIL import Image, ImageDraw

# The country each language is shown on (Natural Earth's ADM0_A3 code), and where the globe looks: [longitude, latitude].
# app/app.js (LANG_GLOBES) lists the codes that have a picture.
PLACES = {"it": ("ITA", 12, 42), "ja": ("JPN", 138, 36), "ru": ("RUS", 60, 55), "nl": ("NLD", 5, 52), "pl": ("POL", 19, 52), "uk": ("UKR", 31, 49),
          "tr": ("TUR", 33, 39), "cs": ("CZE", 15, 50), "sv": ("SWE", 16, 61), "da": ("DNK", 10, 56), "nb": ("NOR", 9, 61), "fi": ("FIN", 26, 63),
          "hu": ("HUN", 19, 47), "ro": ("ROU", 25, 46), "bg": ("BGR", 25, 43), "el": ("GRC", 22, 39), "pt-PT": ("PRT", -8, 39.5), "zh-CN": ("CHN", 105, 35),
          "zh-TW": ("TWN", 121, 23.7), "ko": ("KOR", 128, 36), "th": ("THA", 101, 15), "vi": ("VNM", 106, 16), "id": ("IDN", 113, -2),
          "sk": ("SVK", 19.5, 48.7), "hr": ("HRV", 16, 45), "ca": ("ESP", 1.5, 41.8), "hi": ("IND", 78, 22), "ms": ("MYS", 102, 4), "ar": ("SAU", 45, 24),
          "he": ("ISR", 35, 31.5), "es": ("ESP", -4, 40), "pt-BR": ("BRA", -52, -12), "fr": ("FRA", 2, 46.5), "de": ("DEU", 10, 51), "en": ("GBR", -2, 53)}
SIZE, SS = 96, 4      # the picture, and how many times larger it is drawn first (smooth edges)
MAP_W = 4320          # the flat map the globe is sampled from: 12 pixels a degree
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rings_of(feature):
    geo = feature["geometry"]
    for poly in ([geo["coordinates"]] if geo["type"] == "Polygon" else geo["coordinates"]):
        for k, ring in enumerate(poly):
            yield k, ring


def draw_ring(d, ring, fill, w, h):
    """A ring on the flat map. Longitudes are made continuous, so a ring that crosses the date line isn't filled inside
    out, and it's drawn again a turn to each side. A ring around a pole (it goes once round) is closed over the pole."""
    lon = [ring[0][0]]
    for x, _ in ring[1:]:
        dx = x - lon[-1]
        lon.append(lon[-1] + dx - 360 * round(dx / 360))
    pts = list(zip(lon, [y for _, y in ring]))
    turn = lon[-1] - lon[0]
    if abs(turn) > 180:
        pole = -90 if sum(y for _, y in ring) < 0 else 90
        pts += [(lon[-1], pole), (lon[0], pole)]
    for off in (-360, 0, 360):
        d.polygon([((x + off + 180) / 360 * w, (90 - y) / 180 * h) for x, y in pts], fill=fill)


def masks(path):
    w, h = MAP_W, MAP_W // 2
    feats = json.load(open(path, encoding="utf-8"))["features"]
    land = Image.new("L", (w, h))
    d = ImageDraw.Draw(land)
    for f in feats:
        for k, ring in rings_of(f):
            draw_ring(d, ring, 0 if k else 255, w, h)
    by = {}
    for f in feats:
        by.setdefault(f["properties"]["ADM0_A3"], []).append(f)
    return np.asarray(land) > 127, by


def country_mask(feats):
    w, h = MAP_W, MAP_W // 2
    im = Image.new("L", (w, h))
    d = ImageDraw.Draw(im)
    for f in feats:
        for k, ring in rings_of(f):
            draw_ring(d, ring, 0 if k else 255, w, h)
    return np.asarray(im) > 127


def globe(land, mine, lon0, lat0):
    n = SIZE * SS
    y, x = np.mgrid[0:n, 0:n]
    r = n / 2 - SS * 1.5
    u, v = (x - n / 2 + .5) / r, -(y - n / 2 + .5) / r
    rho = np.hypot(u, v)
    inside = rho <= 1
    c = np.arcsin(np.clip(rho, 0, 1))
    p0, l0 = np.radians(lat0), np.radians(lon0)
    with np.errstate(invalid="ignore", divide="ignore"):
        lat = np.arcsin(np.clip(np.cos(c) * np.sin(p0) + np.where(rho > 0, v * np.sin(c) * np.cos(p0) / rho, 0), -1, 1))
        lon = l0 + np.arctan2(u * np.sin(c), rho * np.cos(c) * np.cos(p0) - v * np.sin(c) * np.sin(p0))
    h, w = land.shape
    mx = (((np.degrees(lon) + 180) % 360) / 360 * w).astype(int).clip(0, w - 1)
    my = ((90 - np.degrees(lat)) / 180 * h).astype(int).clip(0, h - 1)
    is_land, is_mine = inside & land[my, mx], inside & mine[my, mx]
    # all white; how much shows says what it is: the country fully, other land half, the sea faintly, the far edge a little less
    edge = 1 - .3 * rho ** 6
    alpha = np.where(is_mine, 255, np.where(is_land, 120 * edge, np.where(inside, 34, 0)))
    rim = (rho > 1 - 1.6 * SS / r) & (rho <= 1 + .3 * SS / r)
    alpha = np.where(rim & ~is_mine, 150, alpha)
    rgba = np.dstack([np.full((n, n), 255)] * 3 + [alpha]).astype(np.uint8)
    im = Image.fromarray(rgba, "RGBA")
    # a small country gets a ring round it, so it can be found at the size of an icon
    area = is_mine.sum() / (SS * SS)
    if 0 < area < 60:
        cy, cx = np.argwhere(is_mine).mean(axis=0)
        rr = SS * 9
        ImageDraw.Draw(im).ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(255, 255, 255, 255), width=SS * 2)
    return im.resize((SIZE, SIZE), Image.LANCZOS), area


def main():
    land, by = masks(sys.argv[1])
    out = os.path.join(ROOT, "app", "assets", "globes")
    os.makedirs(out, exist_ok=True)
    for code, (a3, lon, lat) in PLACES.items():
        im, area = globe(land, country_mask(by[a3]), lon, lat)
        im.save(os.path.join(out, code + ".png"), optimize=True)
        print(f"{code:6} {a3} {area:7.0f} px")
    print(len(PLACES), "globes in", out)


if __name__ == "__main__":
    main()
