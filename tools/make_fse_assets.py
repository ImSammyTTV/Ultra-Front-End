"""Makes the home app package's logos (fse/Assets) from the app's own icon, app/icon.png, at the sizes its manifest names.

Run from the project folder when the icon changes:  python tools/make_fse_assets.py
"""
import os

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = {"StoreLogo.png": 50, "Square44x44Logo.png": 44, "Square150x150Logo.png": 150}  # (fse/AppxManifest.xml)


def main():
    icon = Image.open(os.path.join(ROOT, "app", "icon.png")).convert("RGBA")
    out = os.path.join(ROOT, "fse", "Assets")
    os.makedirs(out, exist_ok=True)
    for name, size in SIZES.items():
        icon.resize((size, size), Image.LANCZOS).save(os.path.join(out, name), optimize=True)
        print(name, f"{size}x{size}")


if __name__ == "__main__":
    main()
