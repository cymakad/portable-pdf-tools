"""Generate placeholder app icons from the suite palette.

These are placeholders pending Victor's UI/icons phase: a dark
rounded square (launcher bg #0c111d), a white document page with a
folded corner, and accent (#84caff) lines. Outputs icon.png
(1024), icon.ico (multi-size, Windows) and icon.icns (macOS)
beside this script in icons/. Requires Pillow only.
"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "icons")
BG = (12, 17, 29, 255)        # #0c111d launcher background
PANEL = (22, 27, 38, 255)     # #161b26
PAGE = (242, 244, 247, 255)   # #f2f4f7
ACCENT = (132, 202, 255, 255)  # #84caff
MUTED = (107, 116, 136, 255)  # #6b7488


def draw(size=1024):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 1024.0
    # rounded-square background
    d.rounded_rectangle([32 * s, 32 * s, 992 * s, 992 * s],
                        radius=180 * s, fill=BG, outline=MUTED,
                        width=max(2, int(6 * s)))
    # document page
    x0, y0, x1, y1 = 300 * s, 170 * s, 724 * s, 854 * s
    fold = 130 * s
    d.polygon([(x0, y0), (x1 - fold, y0), (x1, y0 + fold),
               (x1, y1), (x0, y1)], fill=PAGE)
    d.polygon([(x1 - fold, y0), (x1 - fold, y0 + fold),
               (x1, y0 + fold)], fill=MUTED)
    # text lines
    for i, w in enumerate((0.78, 0.92, 0.92, 0.60)):
        ly = (430 + i * 105) * s
        d.rounded_rectangle([x0 + 55 * s, ly,
                             x0 + 55 * s + (x1 - x0 - 110 * s) * w,
                             ly + 42 * s],
                            radius=21 * s,
                            fill=ACCENT if i == 0 else MUTED)
    return img


def main():
    os.makedirs(OUT, exist_ok=True)
    img = draw(1024)
    img.save(os.path.join(OUT, "icon.png"))
    img.save(os.path.join(OUT, "icon.ico"),
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                    (64, 64), (128, 128), (256, 256)])
    try:
        img.save(os.path.join(OUT, "icon.icns"),
                 sizes=[(16, 16), (32, 32), (64, 64), (128, 128),
                        (256, 256), (512, 512), (1024, 1024)])
    except Exception as exc:
        print("icns skipped: %s" % exc)
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
