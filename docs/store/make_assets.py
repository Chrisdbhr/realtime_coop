"""Build the store listing images from the chosen icon style.

    python docs/store/make_assets.py [style]

Writes into docs/store/assets/:
    icon-256.png          256x256 PNG, required for approval submission
    featured-1920x1080.png  16:9 card shown in listings, required
    preview-01.png        16:9 first preview image

Everything is drawn from geometry; the only external input is the icon set
produced by generate_icons.py.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ICONS = HERE / "icons"
OUT = HERE / "assets"
STYLE = sys.argv[1] if len(sys.argv) > 1 else "a-flat"

DARK = (38, 42, 48, 255)
DARKER = (26, 29, 34, 255)
WHITE = (245, 247, 250, 255)
MUTED = (170, 178, 188, 255)
GREEN = (76, 175, 80, 255)
AMBER = (255, 179, 0, 255)
BLUE = (66, 133, 244, 255)


def font(size):
    return ImageFont.load_default(size=size)


def gradient(size, top, bottom):
    image = Image.new("RGB", size, top)
    draw = ImageDraw.Draw(image)
    for y in range(size[1]):
        t = y / max(1, size[1] - 1)
        color = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (size[0], y)], fill=color)
    return image


def chip(draw, xy, text, color, size=34):
    x, y = xy
    f = font(size)
    width = draw.textlength(text, font=f)
    draw.rounded_rectangle([x, y, x + width + 100, y + size + 34], radius=26,
                           fill=(48, 52, 59), outline=color, width=3)
    draw.ellipse([x + 18, y + size // 2 + 10, x + 40, y + size // 2 + 32],
                 fill=color)
    draw.text((x + 52, y + 17), text, fill=WHITE, font=f)
    return x + width + 82


def icon(size=500):
    return Image.open(ICONS / STYLE / "store-icon.png").convert("RGBA").resize(
        (size, size), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    icon(size=500).resize((256, 256), Image.LANCZOS).save(OUT / "icon-256.png")

    # Featured image: 1920x1080, 16:9, dark so the icon and the text carry it.
    card = gradient((1920, 1080), (32, 36, 42), (18, 20, 24)).convert("RGBA")
    draw = ImageDraw.Draw(card)
    card.alpha_composite(icon(360), (150, 360))
    draw.text((590, 350), "Realtime Coop Creation", fill=WHITE,
              font=font(96))
    draw.text((596, 470), "Real-time collaboration in Blender, with shared",
              fill=MUTED, font=font(42))
    draw.text((596, 524), "viewport annotations", fill=MUTED, font=font(42))
    x = 596
    for text, color in (("scene sync", GREEN), ("notes", AMBER),
                        ("one layer per peer", BLUE)):
        x = chip(draw, (x, 630), text, color)
    card.convert("RGB").save(OUT / "featured-1920x1080.png")

    # Preview 1: what the session looks like, drawn as a diagram.
    prev = gradient((1920, 1080), (30, 33, 39), (16, 18, 21)).convert("RGBA")
    draw = ImageDraw.Draw(prev)
    draw.text((110, 90), "One host, any number of peers", fill=WHITE,
              font=font(72))

    def window(x, y, title, accent):
        draw.rounded_rectangle([x, y, x + 520, y + 360], radius=18,
                               fill=(44, 48, 55, 255), outline=accent, width=4)
        draw.rounded_rectangle([x, y, x + 520, y + 54], radius=18,
                               fill=(58, 63, 70, 255))
        draw.text((x + 26, y + 14), title, fill=WHITE, font=font(26))
        draw.line([(x + 60, y + 250), (x + 170, y + 190), (x + 280, y + 260),
                   (x + 390, y + 195), (x + 470, y + 240)], fill=accent,
                  width=10, joint="curve")

    window(110, 330, "peer A  ·  chris", GREEN)
    window(690, 330, "peer B  ·  coala", AMBER)
    draw.rounded_rectangle([1290, 330, 1810, 690], radius=18,
                           fill=(44, 48, 55, 255), outline=BLUE, width=4)
    draw.text((1320, 350), "session host", fill=WHITE, font=font(26))
    draw.text((1320, 400), "port 5577", fill=MUTED, font=font(24))
    for i in range(3):
        draw.rounded_rectangle([1320, 460 + i * 56, 1780, 500 + i * 56],
                               radius=10, fill=(58, 63, 70, 255))
        draw.ellipse([1740, 470 + i * 56, 1760, 490 + i * 56], fill=GREEN)
    draw.line([(630, 510), (690, 510)], fill=WHITE, width=6)
    draw.line([(1210, 510), (1290, 510)], fill=WHITE, width=6)
    draw.text((110, 760), "Both peers see the same scene and the same notes.",
              fill=MUTED, font=font(40))
    draw.text((110, 820), "Each draws into a layer named after them; the eye "
                          "toggle stays local.", fill=MUTED, font=font(40))
    prev.convert("RGB").save(OUT / "preview-01.png")

    for name in ("icon-256.png", "featured-1920x1080.png", "preview-01.png"):
        image = Image.open(OUT / name)
        print(f"[asset] {name} {image.size} {image.mode}")


if __name__ == "__main__":
    main()
