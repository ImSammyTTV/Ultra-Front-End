"""The world map the app draws its country globes from (beside the languages in Settings > General > More languages): app/assets/globes/world.png and world.json.

world.png is a flat map, 4 pixels a degree, where each country's grey is its number (0 is sea);
world.json gives each country's two-letter code its number and the point a globe turns to ([number, longitude,
latitude]). The outlines are Natural Earth's 1:50m countries (public domain): ne_50m_admin_0_countries.geojson from
github.com/nvkelso/natural-earth-vector.
python tools/lang_globes.py <ne_50m_admin_0_countries.geojson>     (needs Pillow)"""
import json, os, sys
from PIL import Image, ImageDraw

W, H = 1440, 720
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# where a globe looks for a country whose label point is off to one side of where its people live
LOOK = {"RU": (60, 55), "US": (-97, 39), "CA": (-100, 55), "FR": (2, 46.5), "NO": (9, 61), "ES": (-3.7, 40), "PT": (-8, 39.5), "CL": (-71, -33),
        "NZ": (173, -41), "ID": (113, -2), "GB": (-2, 53), "NL": (5, 52), "DK": (10, 56), "AU": (134, -26), "JP": (138, 36)}


def iso2(p):
    for k in ("ISO_A2_EH", "ISO_A2", "WB_A2"):
        v = p.get(k)
        if isinstance(v, str) and len(v) == 2 and v.isalpha():
            return v.upper()
    return None


def draw_ring(d, ring, fill):
    """Longitudes are made continuous, so a ring that crosses the date line isn't filled inside out, and it's drawn again
    a turn to each side. A ring around a pole (it goes once round) is closed over the pole."""
    lon = [ring[0][0]]
    for x, _ in ring[1:]:
        dx = x - lon[-1]
        lon.append(lon[-1] + dx - 360 * round(dx / 360))
    pts = list(zip(lon, [y for _, y in ring]))
    if abs(lon[-1] - lon[0]) > 180:
        pole = -90 if sum(y for _, y in ring) < 0 else 90
        pts += [(lon[-1], pole), (lon[0], pole)]
    for off in (-360, 0, 360):
        d.polygon([((x + off + 180) / 360 * W, (90 - y) / 180 * H) for x, y in pts], fill=fill)


def main():
    feats = json.load(open(sys.argv[1], encoding="utf-8"))["features"]
    im = Image.new("L", (W, H))  # one channel: a country's number is its grey
    d = ImageDraw.Draw(im)
    places, n = {}, 0
    for f in sorted(feats, key=lambda f: -(f["properties"].get("LABELRANK") or 0)):  # small ones last, on top
        p = f["properties"]
        n += 1
        if n > 255:
            raise SystemExit("more countries than one grey holds")
        code = iso2(p)
        if code:  # territories share their country's code: the country itself (drawn after them, as it ranks higher) wins
            lon, lat = LOOK.get(code, (p.get("LABEL_X"), p.get("LABEL_Y")))
            places[code] = [n, round(lon, 1), round(lat, 1)]
        geo = f["geometry"]
        for poly in ([geo["coordinates"]] if geo["type"] == "Polygon" else geo["coordinates"]):
            for k, ring in enumerate(poly):
                draw_ring(d, ring, 0 if k else n)
    out = os.path.join(ROOT, "app", "assets", "globes")
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    im.save(os.path.join(out, "world.png"), optimize=True)
    with open(os.path.join(out, "world.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(dict(sorted(places.items())), fh, separators=(",", ":"))
    print(len(places), "countries;", os.path.getsize(os.path.join(out, "world.png")), "bytes")


if __name__ == "__main__":
    main()
