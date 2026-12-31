"""Generate CC0 icon candidates for the add-on and the store listing.

Run with any Python that has Pillow::

    python docs/store/generate_icons.py

Everything here is produced from geometry, so the result is our own work and
can be released as CC0 (the extension platform requires CC0 for binary assets).
Three styles are written under docs/store/icons/<style>/ with the same file
names the add-on loads at runtime.
"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 500
ROOT = Path(__file__).resolve().parent / "icons"

GREEN = (76, 175, 80, 255)
AMBER = (255, 179, 0, 255)
GREY = (140, 148, 156, 255)
DARK = (58, 63, 69, 255)
WHITE = (245, 247, 250, 255)
BLUE = (66, 133, 244, 255)


def canvas():
    return Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))


def disc(draw, center, radius, color):
    x, y = center
    draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=color)


def ring(draw, center, radius, color, width):
    x, y = center
    draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                 outline=color, width=width)


# --- style A: solid discs and simple pictograms ------------------------------

def a_status(color):
    image = canvas()
    draw = ImageDraw.Draw(image)
    disc(draw, (250, 250), 190, color)
    disc(draw, (250, 250), 74, (0, 0, 0, 0))
    return image


def a_status_waiting():
    image = a_status(AMBER)
    draw = ImageDraw.Draw(image)
    draw.rectangle([245, 150, 268, 270], fill=AMBER)
    return image


def a_status_offline():
    image = canvas()
    draw = ImageDraw.Draw(image)
    ring(draw, (250, 250), 190, GREY, 46)
    return image


def a_server(color):
    image = canvas()
    draw = ImageDraw.Draw(image)
    for top in (120, 280):
        draw.rounded_rectangle([120, top, 380, top + 100], radius=22,
                               fill=DARK)
        disc(draw, (160, top + 50), 18, color)
    return image


def a_push():
    image = canvas()
    draw = ImageDraw.Draw(image)
    # Dark plate keeps the white arrow visible on light backgrounds too.
    draw.rounded_rectangle([70, 70, 430, 430], radius=90, fill=DARK)
    draw.rectangle([228, 240, 272, 360], fill=WHITE)
    draw.polygon([(250, 120), (370, 260), (130, 260)], fill=WHITE)
    draw.rounded_rectangle([130, 370, 370, 400], radius=14, fill=BLUE)
    return image


def a_merge():
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([70, 70, 430, 430], radius=90, fill=DARK)
    draw.line([(155, 145), (250, 240), (250, 350)], fill=WHITE, width=38,
              joint="curve")
    draw.line([(345, 145), (250, 240)], fill=WHITE, width=38, joint="curve")
    draw.polygon([(185, 340), (315, 340), (250, 415)], fill=WHITE)
    return image


# --- style B: outline pictograms, one accent colour -------------------------

def b_status(color):
    image = canvas()
    draw = ImageDraw.Draw(image)
    ring(draw, (250, 250), 180, color, 44)
    disc(draw, (250, 250), 66, color)
    return image


def b_status_waiting():
    image = b_status(AMBER)
    draw = ImageDraw.Draw(image)
    draw.rectangle([240, 145, 262, 250], fill=AMBER)
    return image


def b_status_offline():
    image = canvas()
    draw = ImageDraw.Draw(image)
    ring(draw, (250, 250), 180, GREY, 44)
    draw.rectangle([150, 228, 350, 272], fill=GREY)
    return image


def b_server(color):
    image = canvas()
    draw = ImageDraw.Draw(image)
    for top in (110, 270):
        draw.rounded_rectangle([110, top, 390, top + 120], radius=26,
                               outline=DARK, width=26)
        ring(draw, (160, top + 60), 16, color, 14)
    return image


def b_push():
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.line([(250, 400), (250, 160)], fill=WHITE, width=42)
    draw.line([(150, 240), (250, 140), (350, 240)], fill=WHITE, width=42,
              joint="curve")
    draw.line([(140, 410), (360, 410)], fill=BLUE, width=36)
    return image


def b_merge():
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.line([(120, 260), (230, 260)], fill=WHITE, width=36)
    draw.line([(380, 260), (270, 260)], fill=WHITE, width=36)
    draw.line([(250, 260), (250, 400)], fill=BLUE, width=36)
    draw.line([(160, 170), (250, 250), (340, 170)], fill=WHITE, width=36,
              joint="curve")
    return image


# --- style C: rounded badges with a pictogram -------------------------------

def _badge(color):
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([60, 60, 440, 440], radius=110, fill=color)
    return image


def c_status(color):
    image = _badge(color)
    draw = ImageDraw.Draw(image)
    disc(draw, (250, 250), 92, WHITE)
    return image


def c_status_waiting():
    image = _badge(AMBER)
    draw = ImageDraw.Draw(image)
    draw.rectangle([238, 150, 262, 260], fill=WHITE)
    disc(draw, (250, 250), 20, WHITE)
    return image


def c_status_offline():
    image = _badge(GREY)
    draw = ImageDraw.Draw(image)
    draw.rectangle([140, 228, 360, 272], fill=WHITE)
    return image


def c_server(color):
    image = _badge(DARK)
    draw = ImageDraw.Draw(image)
    for top in (150, 270):
        draw.rounded_rectangle([150, top, 350, top + 80], radius=16,
                               fill=color)
    return image


def c_push():
    image = _badge(BLUE)
    draw = ImageDraw.Draw(image)
    draw.polygon([(250, 130), (360, 260), (140, 260)], fill=WHITE)
    draw.rectangle([228, 260, 272, 380], fill=WHITE)
    return image


def c_merge():
    image = _badge(BLUE)
    draw = ImageDraw.Draw(image)
    # Two branches converging into one stem. The earlier crossbar read as a
    # currency sign at small sizes.
    draw.line([(160, 150), (250, 245), (250, 370)], fill=WHITE, width=40,
              joint="curve")
    draw.line([(340, 150), (250, 245)], fill=WHITE, width=40, joint="curve")
    draw.polygon([(190, 360), (310, 360), (250, 430)], fill=WHITE)
    return image


# --- store card icon --------------------------------------------------------

# Classic pointer outline in unit coordinates (tip at 0,0).
CURSOR = [(0.00, 0.00), (0.00, 0.62), (0.16, 0.48), (0.27, 0.74),
          (0.38, 0.69), (0.27, 0.43), (0.45, 0.42)]


def _cursor_points(scale, origin, angle):
    import math
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    out = []
    for x, y in CURSOR:
        x, y = x * scale, y * scale
        out.append((origin[0] + x * cos_a - y * sin_a,
                    origin[1] + x * sin_a + y * cos_a))
    return out


def store_icon(style="a"):
    image = canvas()
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([30, 30, 470, 470], radius=96, fill=DARK)
    # Two cursors of a shared session, one per peer, plus a scribble they both
    # see. Flat shapes only: at 32 px the details are gone.
    draw.polygon(_cursor_points(360, (150, 120), 0.0), fill=WHITE)
    draw.polygon(_cursor_points(300, (330, 200), 0.25), fill=GREEN)
    draw.line([(120, 415), (185, 380), (250, 418), (315, 382), (385, 412)],
              fill=AMBER, width=16, joint="curve")
    return image


STYLES = {
    "a-flat": {
        "session_status_online.png": lambda: a_status(GREEN),
        "session_status_waiting.png": a_status_waiting,
        "session_status_offline.png": a_status_offline,
        "server_online.png": lambda: a_server(GREEN),
        "server_offline.png": lambda: a_server(GREY),
        "repository_push.png": a_push,
        "repository_merge.png": a_merge,
    },
    "b-outline": {
        "session_status_online.png": lambda: b_status(GREEN),
        "session_status_waiting.png": b_status_waiting,
        "session_status_offline.png": b_status_offline,
        "server_online.png": lambda: b_server(GREEN),
        "server_offline.png": lambda: b_server(GREY),
        "repository_push.png": b_push,
        "repository_merge.png": b_merge,
    },
    "c-badge": {
        "session_status_online.png": lambda: c_status(GREEN),
        "session_status_waiting.png": c_status_waiting,
        "session_status_offline.png": c_status_offline,
        "server_online.png": lambda: c_server(GREEN),
        "server_offline.png": lambda: c_server(GREY),
        "repository_push.png": c_push,
        "repository_merge.png": c_merge,
    },
}


def main():
    for style, icons in STYLES.items():
        folder = ROOT / style
        folder.mkdir(parents=True, exist_ok=True)
        for name, make in icons.items():
            make().save(folder / name)
        store_icon(style).save(folder / "store-icon.png")
        print(f"[icons] {style}: {len(icons) + 1} files")


if __name__ == "__main__":
    main()
