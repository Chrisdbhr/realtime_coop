"""Compose the icon candidates into one labelled sheet for review.

    python docs/store/contact_sheet.py

Reads docs/store/icons/<style>/*.png and writes docs/store/icons/sheet.png.
Rows are styles, columns are the file names the add-on loads at runtime.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE / "icons"
CELL = 150
PAD = 16
HEAD = 30
STYLES = ["a-flat", "b-outline", "c-badge"]
NAMES = [
    "session_status_online.png",
    "session_status_waiting.png",
    "session_status_offline.png",
    "server_online.png",
    "server_offline.png",
    "repository_push.png",
    "repository_merge.png",
    "store-icon.png",
]


def font(size):
    for name in ("segoeuib.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main():
    width = PAD + len(NAMES) * (CELL + PAD)
    height = PAD + HEAD + len(STYLES) * (CELL + HEAD + PAD)
    sheet = Image.new("RGB", (width, height), (245, 246, 248))
    draw = ImageDraw.Draw(sheet)
    head = font(22)
    small = font(15)

    for col, name in enumerate(NAMES):
        x = PAD + col * (CELL + PAD)
        label = name.replace(".png", "").replace("session_status_", "status_")
        draw.text((x, PAD + 4), label, fill=(30, 33, 38), font=small)

    top = PAD + HEAD
    for row, style in enumerate(STYLES):
        y = top + row * (CELL + HEAD + PAD)
        draw.text((PAD, y), style, fill=(30, 33, 38), font=head)
        for col, name in enumerate(NAMES):
            path = ROOT / style / name
            if not path.exists():
                continue
            x = PAD + col * (CELL + PAD)
            icon = Image.open(path).convert("RGBA").resize((CELL, CELL))
            backdrop = Image.new("RGBA", (CELL, CELL), (255, 255, 255, 255))
            backdrop.alpha_composite(icon)
            sheet.paste(backdrop.convert("RGB"), (x, y + HEAD))
            draw.rectangle([x, y + HEAD, x + CELL - 1, y + HEAD + CELL - 1],
                           outline=(205, 210, 216))
    sheet.save(ROOT / "sheet.png")
    print(f"[sheet] {ROOT / 'sheet.png'} {sheet.size}")


if __name__ == "__main__":
    main()
