"""Generate the LocalKit app icon and per-project icons (development helper; assets are committed)."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "project_hub" / "assets"
SIZE = 1024
INK = (30, 27, 18, 255)
WHITE = (255, 253, 247, 255)


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))  # type: ignore[return-value]


def _tile(top: tuple[int, int, int], bottom: tuple[int, int, int], radius: int = 232) -> Image.Image:
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gradient = Image.new("RGBA", (SIZE, SIZE))
    draw = ImageDraw.Draw(gradient)
    for y in range(SIZE):
        draw.line([(0, y), (SIZE, y)], fill=_lerp(top, bottom, y / (SIZE - 1)) + (255,))
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, SIZE - 1, SIZE - 1], radius=radius, fill=255)
    canvas.paste(gradient, (0, 0), mask)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [10, 10, SIZE - 11, SIZE - 11], radius=radius - 10, outline=(255, 255, 255, 40), width=6
    )
    return canvas


def _composite_glyph(canvas: Image.Image, glyph: Image.Image) -> Image.Image:
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    shadow.paste((20, 16, 8, 55), (0, 22), glyph.getchannel("A"))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    canvas.alpha_composite(glyph)
    return canvas


def _glyph() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    return layer, ImageDraw.Draw(layer)


def _arrow_arc(draw: ImageDraw.ImageDraw, radius: float, width: float, start: float, end: float) -> None:
    """Draw a clockwise white arc from start to end degrees (Pillow angles) with a tangent head."""
    pad = SIZE / 2 - radius - width / 2
    box = [pad, pad, SIZE - pad, SIZE - pad]
    draw.arc(box, start=start, end=end, fill=WHITE, width=int(width))
    cx = cy = SIZE / 2
    inner_r = radius - width / 2
    angle = math.radians(end)
    px = cx + inner_r * math.cos(angle)
    py = cy + inner_r * math.sin(angle)
    tx, ty = -math.sin(angle), math.cos(angle)
    nx, ny = math.cos(angle), math.sin(angle)
    head, half = width * 1.45, width * 0.92
    draw.polygon(
        [
            (px + tx * head, py + ty * head),
            (px + nx * half, py + ny * half),
            (px - nx * half, py - ny * half),
        ],
        fill=WHITE,
    )


def build_app_icon() -> Image.Image:
    """Yellow tile with a dark ink toolbox and latch (the LocalKit mark)."""
    canvas = _tile((255, 216, 77), (232, 168, 0))
    glyph, draw = _glyph()
    draw.rounded_rectangle([398, 226, 626, 470], radius=104, outline=INK, width=58)
    draw.rounded_rectangle([176, 386, 848, 808], radius=96, fill=INK)
    draw.rounded_rectangle([452, 344, 572, 468], radius=30, fill=(255, 210, 60, 255))
    draw.ellipse([496, 388, 528, 420], fill=INK)
    draw.rounded_rectangle([296, 560, 728, 600], radius=20, fill=(255, 216, 77, 90))
    return _composite_glyph(canvas, glyph)


def build_files_organizer_icon() -> Image.Image:
    """Orange tile with a white folder and cards peeking out."""
    canvas = _tile((255, 178, 77), (235, 124, 26))
    glyph, draw = _glyph()
    draw.rounded_rectangle([330, 300, 462, 610], radius=44, fill=(255, 224, 138, 255))
    draw.rounded_rectangle([436, 248, 588, 610], radius=44, fill=(255, 248, 230, 255))
    draw.rounded_rectangle([562, 318, 694, 610], radius=44, fill=(255, 205, 190, 255))
    draw.rounded_rectangle([200, 356, 520, 560], radius=70, fill=WHITE)
    draw.rounded_rectangle([180, 444, 844, 800], radius=84, fill=WHITE)
    draw.rounded_rectangle([216, 488, 808, 512], radius=12, fill=(255, 236, 204, 170))
    draw.ellipse([700, 656, 772, 728], fill=(255, 178, 77, 255))
    draw.ellipse([720, 676, 752, 708], fill=WHITE)
    return _composite_glyph(canvas, glyph)


def build_notes_icon() -> Image.Image:
    """Rose tile with a white note page, lines, and a yellow ribbon."""
    canvas = _tile((246, 124, 150), (214, 62, 104))
    glyph, draw = _glyph()
    draw.rounded_rectangle([286, 206, 738, 818], radius=72, fill=WHITE)
    draw.rounded_rectangle([602, 206, 686, 372], radius=24, fill=(255, 214, 102, 255))
    for y in (392, 478, 564):
        right = 560 if y == 564 else 670
        draw.rounded_rectangle([350, y, right, y + 32], radius=16, fill=(226, 86, 122, 255))
    draw.rounded_rectangle([350, 662, 670, 694], radius=16, fill=(244, 176, 140, 255))
    return _composite_glyph(canvas, glyph)


def build_file_converter_icon() -> Image.Image:
    """Sky-blue tile with white circular conversion arrows."""
    canvas = _tile((86, 198, 244), (34, 132, 202))
    glyph, draw = _glyph()
    _arrow_arc(draw, radius=272, width=78, start=205, end=322)
    _arrow_arc(draw, radius=272, width=78, start=25, end=142)
    return _composite_glyph(canvas, glyph)


def build_archive_manager_icon() -> Image.Image:
    """Violet tile with a white archive box."""
    canvas = _tile((167, 139, 250), (118, 86, 224))
    glyph, draw = _glyph()
    draw.rounded_rectangle([188, 320, 836, 468], radius=46, fill=WHITE)
    draw.rounded_rectangle([462, 366, 562, 422], radius=20, fill=(132, 100, 234, 255))
    draw.rounded_rectangle([236, 502, 788, 800], radius=52, fill=WHITE)
    draw.rounded_rectangle([446, 560, 578, 648], radius=26, fill=(132, 100, 234, 255))
    return _composite_glyph(canvas, glyph)


def _star(draw: ImageDraw.ImageDraw, cx: float, cy: float, outer: float, inner: float) -> None:
    points = []
    for step in range(8):
        angle = math.radians(-90 + step * 45)
        radius = outer if step % 2 == 0 else inner
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    draw.polygon(points, fill=WHITE)


def build_cleaner_icon() -> Image.Image:
    """Green tile with white sparkles."""
    canvas = _tile((126, 210, 122), (45, 156, 86))
    glyph, draw = _glyph()
    _star(draw, 480, 520, 240, 82)
    _star(draw, 724, 288, 108, 38)
    _star(draw, 304, 748, 80, 28)
    draw.ellipse([696, 680, 752, 736], fill=WHITE)
    return _composite_glyph(canvas, glyph)


def build_optimizer_icon() -> Image.Image:
    """Blue tile with a white lightning bolt."""
    canvas = _tile((108, 140, 255), (57, 86, 214))
    glyph, draw = _glyph()
    draw.polygon(
        [(566, 164), (322, 548), (486, 548), (426, 860), (712, 432), (538, 432), (628, 164)],
        fill=WHITE,
    )
    return _composite_glyph(canvas, glyph)


def build_monitor_icon() -> Image.Image:
    """Teal tile with a white monitor showing a heartbeat line."""
    canvas = _tile((96, 214, 199), (32, 152, 148))
    glyph, draw = _glyph()
    draw.rounded_rectangle([188, 240, 836, 664], radius=84, fill=WHITE)
    draw.rounded_rectangle([250, 302, 774, 602], radius=40, fill=INK)
    draw.line(
        [(306, 474), (402, 474), (466, 366), (556, 560), (622, 474), (718, 474)],
        fill=(96, 214, 199, 255),
        width=34,
        joint="curve",
    )
    draw.rounded_rectangle([454, 684, 570, 766], radius=20, fill=WHITE)
    draw.rounded_rectangle([332, 762, 692, 824], radius=30, fill=WHITE)
    return _composite_glyph(canvas, glyph)


def build_bit_icon() -> Image.Image:
    """Yellow tile with a dark ink chat bubble and three yellow dots."""
    canvas = _tile((255, 224, 102), (240, 176, 16))
    glyph, draw = _glyph()
    draw.polygon([(306, 652), (482, 652), (300, 828)], fill=INK)
    draw.rounded_rectangle([208, 228, 816, 700], radius=116, fill=INK)
    for cx in (396, 512, 628):
        draw.ellipse([cx - 44, 436 - 44, cx + 44, 436 + 44], fill=(255, 208, 64, 255))
    return _composite_glyph(canvas, glyph)


def build_pdf_tools_icon() -> Image.Image:
    """Red tile with two stacked white pages."""
    canvas = _tile((250, 128, 114), (210, 62, 52))
    glyph, draw = _glyph()
    draw.rounded_rectangle([360, 190, 790, 740], radius=60, fill=(255, 214, 208, 255))
    draw.rounded_rectangle([234, 284, 664, 834], radius=60, fill=WHITE)
    for y in (452, 552, 652):
        draw.rounded_rectangle([312, y, 586, y + 40], radius=20, fill=(218, 72, 62, 255))
    return _composite_glyph(canvas, glyph)


def build_images_icon() -> Image.Image:
    """Magenta tile with a white picture frame: sun over hills."""
    canvas = _tile((214, 132, 240), (156, 68, 196))
    glyph, draw = _glyph()
    draw.rounded_rectangle([188, 250, 836, 774], radius=84, fill=WHITE)
    draw.ellipse([300, 344, 420, 464], fill=(244, 190, 60, 255))
    draw.polygon([(250, 700), (452, 470), (580, 614), (654, 540), (776, 700)], fill=(168, 80, 208, 255))
    return _composite_glyph(canvas, glyph)


def build_renamer_icon() -> Image.Image:
    """Slate tile with a white name field and text cursor."""
    canvas = _tile((132, 146, 178), (74, 86, 120))
    glyph, draw = _glyph()
    draw.rounded_rectangle([168, 370, 856, 654], radius=70, fill=WHITE)
    draw.rounded_rectangle([250, 486, 520, 538], radius=26, fill=(92, 106, 142, 255))
    draw.rounded_rectangle([596, 296, 636, 728], radius=20, fill=(255, 214, 102, 255))
    for y in (262, 724):
        draw.rounded_rectangle([540, y, 692, y + 40], radius=20, fill=(255, 214, 102, 255))
    return _composite_glyph(canvas, glyph)


def build_duplicates_icon() -> Image.Image:
    """Amber-brown tile with two identical white cards."""
    canvas = _tile((232, 160, 92), (180, 96, 40))
    glyph, draw = _glyph()
    draw.rounded_rectangle([212, 220, 622, 690], radius=70, fill=(255, 226, 190, 255))
    draw.rounded_rectangle([402, 334, 812, 804], radius=70, fill=WHITE)
    for y in (500, 606):
        draw.rounded_rectangle([486, y, 728, y + 44], radius=22, fill=(196, 112, 52, 255))
    return _composite_glyph(canvas, glyph)


def build_passwords_icon() -> Image.Image:
    """Dark ink tile with a yellow padlock."""
    canvas = _tile((70, 74, 108), (26, 28, 52))
    glyph, draw = _glyph()
    draw.rounded_rectangle([346, 190, 678, 560], radius=166, outline=WHITE, width=76)
    draw.rounded_rectangle([248, 444, 776, 830], radius=80, fill=(245, 197, 24, 255))
    draw.ellipse([462, 562, 562, 662], fill=INK)
    draw.rounded_rectangle([488, 630, 536, 732], radius=22, fill=INK)
    return _composite_glyph(canvas, glyph)


ICONS = {
    "pdf-tools": build_pdf_tools_icon,
    "images": build_images_icon,
    "renamer": build_renamer_icon,
    "duplicates": build_duplicates_icon,
    "passwords": build_passwords_icon,
    "app": build_app_icon,
    "files-organizer": build_files_organizer_icon,
    "notes": build_notes_icon,
    "file-converter": build_file_converter_icon,
    "archive-manager": build_archive_manager_icon,
    "cleaner": build_cleaner_icon,
    "optimizer": build_optimizer_icon,
    "monitor": build_monitor_icon,
    "bit": build_bit_icon,
}


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, build in ICONS.items():
        master = build()
        if name == "app":
            master.save(
                ASSETS / "app.ico",
                sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
            )
        master.resize((256, 256), Image.Resampling.LANCZOS).save(ASSETS / f"{name}.png")
    chevron = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    ImageDraw.Draw(chevron).line([(8, 12), (16, 20), (24, 12)], fill=(112, 102, 82, 255), width=4, joint="curve")
    chevron.resize((16, 16), Image.Resampling.LANCZOS).save(ASSETS / "chevron.png")
    check = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(check).line([(14, 34), (27, 47), (50, 19)], fill=(255, 255, 255, 255), width=9, joint="curve")
    check.resize((16, 16), Image.Resampling.LANCZOS).save(ASSETS / "check.png")
    print("Icons written to", ASSETS)


if __name__ == "__main__":
    main()
