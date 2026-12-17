from __future__ import annotations

import contextlib
import io
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from svglib.svglib import svg2rlg
from reportlab.graphics import renderPM

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageTk

STAR_DIFFICULTY_SPECTRUM = [
    (0.1, "#aaaaaa"),
    (0.1, "#4290fb"),
    (1.25, "#4fc0ff"),
    (2.0, "#4fffd5"),
    (2.5, "#7cff4f"),
    (3.3, "#f6f05c"),
    (4.2, "#ff8068"),
    (4.9, "#ff4e6f"),
    (5.8, "#c645b8"),
    (6.7, "#6563de"),
    (7.7, "#18158e"),
    (9.0, "#000000"),
    (10.0, "#000000"),
]

STAR_DIFFICULTY_TEXT_SPECTRUM = [
    (6.5, "#f6f05c"),
    (9.0, "#f6f05c"),
    (9.9, "#ff8068"),
    (10.6, "#ff4e6f"),
    (11.5, "#c645b8"),
    (12.4, "#6563de"),
]

RANK_ASSETS = {
    "SS": "GradeSmall-SS.png",
    "S": "GradeSmall-S.png",
    "A": "GradeSmall-A.png",
}

CARD_WIDTH = 700
CARD_HEIGHT = 350
SUPERSAMPLE = 3


# -----------------------------------------------------------------------------
# USER CONFIGURATION
# Edit these values, save the file, then run it.
# If OPEN_GUI is True, the GUI opens with these values pre-filled.
# If OPEN_GUI is False, the image is generated immediately using these values.
# -----------------------------------------------------------------------------
OPEN_GUI = True

MAP_NAME = "Map Name [Difficulty Name]"
NAME_SIZE = 24
OUTPUT_PATH = "OUTPUT.png"

STAR_RATING =      7.27
PP_100 =           727
PP_AT_ACCURACY_Y = 676
PP_AT_X_MISSES_Y = 555
MISSES_X =         1

RANK_100 = "SS"
ACCURACY_Y = 99.0
RANK_AT_ACCURACY_Y = "S"
MISS_ACCURACY_Y = 99.0
RANK_AT_X_MISSES_Y = "A"

# Optional background image. Use None for a transparent standalone card.
BACKGROUND_IMAGE = None

# Where to paste the card if BACKGROUND_IMAGE is set.
PASTE_X = 30
PASTE_Y = 30
CARD_SCALE = 1.0

@dataclass(slots=True)
class CardConfig:
    star_rating: float
    map_name: str
    pp_100: int
    accuracy: float
    pp_accuracy: int
    miss_count: int
    miss_accuracy: float
    pp_miss: int
    rank_100: str
    rank_accuracy: str
    rank_miss: str


def config_from_constants() -> CardConfig:
    return CardConfig(
        star_rating=float(STAR_RATING),
        map_name=str(MAP_NAME),
        pp_100=int(PP_100),
        accuracy=float(ACCURACY_Y),
        pp_accuracy=int(PP_AT_ACCURACY_Y),
        miss_count=int(MISSES_X),
        miss_accuracy=float(MISS_ACCURACY_Y),
        pp_miss=int(PP_AT_X_MISSES_Y),
        rank_100=str(RANK_100).upper(),
        rank_accuracy=str(RANK_AT_ACCURACY_Y).upper(),
        rank_miss=str(RANK_AT_X_MISSES_Y).upper(),
    )


def background_path_from_constants() -> Path | None:
    if BACKGROUND_IMAGE in (None, "", False):
        return None
    return Path(BACKGROUND_IMAGE)


# -----------------------------------------------------------------------------
# Colour and font helpers
# -----------------------------------------------------------------------------
def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def spectrum_colour(value: float, points: Iterable[tuple[float, str]]) -> tuple[int, int, int]:
    points = list(points)
    if not points:
        return 255, 255, 255

    # At a duplicated threshold, the later colour wins. This reproduces a hard step.
    if value < points[0][0]:
        return _hex_to_rgb(points[0][1])

    current_threshold, current_hex = points[0]
    current_colour = _hex_to_rgb(current_hex)

    i = 1
    while i < len(points):
        next_threshold, next_hex = points[i]
        next_colour = _hex_to_rgb(next_hex)

        if next_threshold == current_threshold:
            if value >= next_threshold:
                current_threshold = next_threshold
                current_colour = next_colour
                i += 1
                continue
            return current_colour

        if value <= next_threshold:
            t = (value - current_threshold) / (next_threshold - current_threshold)
            return _mix_rgb(current_colour, next_colour, t)

        current_threshold = next_threshold
        current_colour = next_colour
        i += 1

    return current_colour


def star_icon_colour(star_rating: float) -> tuple[int, int, int]:
    return spectrum_colour(star_rating, STAR_DIFFICULTY_SPECTRUM)


def star_text_colour(star_rating: float) -> tuple[int, int, int]:
    if star_rating < STAR_DIFFICULTY_TEXT_SPECTRUM[0][0]:
        return 242, 244, 243
    return spectrum_colour(star_rating, STAR_DIFFICULTY_TEXT_SPECTRUM)


def _torus_candidates(bold: bool) -> list[Path]:
    TORUS_FONT_FILENAME = f"Torus {'Bold' if bold else 'Regular'}.otf"
    here = Path(__file__).resolve().parent
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    return [
        here / TORUS_FONT_FILENAME,
        Path.cwd() / TORUS_FONT_FILENAME,
        Path("/mnt/data") / TORUS_FONT_FILENAME,
        windows / TORUS_FONT_FILENAME,
    ]


def _font_candidates(bold: bool) -> list[Path]:
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names: list[Path] = []
    names.extend(_torus_candidates(bold))
    if bold:
        names.extend([
            windows / "segoeuib.ttf",
            windows / "arialbd.ttf",
            Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        ])
    else:
        names.extend([
            windows / "segoeui.ttf",
            windows / "arial.ttf",
            Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        ])
    return names


def load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _font_candidates(bold):
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def load_star_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = [
        windows / "seguisym.ttf",
        windows / "segoeui.ttf",
        windows / "arial.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    ]
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return load_font(size, bold=False)


def centered_text_y(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, center_y: float, offset: float = 0) -> float:
    bbox = draw.textbbox((0, 0), text, font=font)
    return center_y - (bbox[3] - bbox[1]) / 2 - bbox[1] + offset


def ellipsize(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    suffix = "…"
    while text and draw.textlength(text + suffix, font=font) > max_width:
        text = text[:-1]
    return text + suffix


def accuracy_text(value: float) -> str:
    if abs(value - round(value)) < 0.001:
        return f"{int(round(value))}%"
    return f"{value:.2f}%"


# -----------------------------------------------------------------------------
# Drawing primitives
# -----------------------------------------------------------------------------
def rounded_gradient(
    size: tuple[int, int],
    top: tuple[int, int, int, int],
    bottom: tuple[int, int, int, int],
    radius: int,
) -> Image.Image:
    width, height = size
    gradient = Image.new("RGBA", size)
    pixels = gradient.load()
    for y in range(height):
        t = y / max(1, height - 1)
        colour = tuple(round(a + (b - a) * t) for a, b in zip(top, bottom))
        for x in range(width):
            pixels[x, y] = colour

    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
    gradient.putalpha(Image.composite(gradient.getchannel("A"), Image.new("L", size, 0), mask))
    return gradient


def linear_gradient(size: tuple[int, int], left: tuple[int, int, int, int], right: tuple[int, int, int, int]) -> Image.Image:
    width, height = size
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    for x in range(width):
        t = x / max(1, width - 1)
        colour = tuple(round(a + (b - a) * t) for a, b in zip(left, right))
        draw.line((x, 0, x, height), fill=colour)
    return image


def star_points(cx: float, cy: float, outer: float, inner: float, count: int = 5) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for i in range(count * 2):
        angle = -math.pi / 2 + i * math.pi / count
        radius = outer if i % 2 == 0 else inner
        points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return points


def draw_star_with_glow(
    layer: Image.Image,
    center: tuple[int, int],
    colour: tuple[int, int, int],
    size: int,
    glow_colour: tuple[int, int, int] | None = None,
) -> None:
    del glow_colour
    cx, cy = center
    text = "★"
    font = load_star_font(size)
    temp = ImageDraw.Draw(Image.new("RGBA", (8, 8), (0, 0, 0, 0)))
    bbox = temp.textbbox((0, 0), text, font=font)
    x = cx - (bbox[2] - bbox[0]) / 2 - bbox[0]
    y = cy - (bbox[3] - bbox[1]) / 2 - bbox[1]
    draw = ImageDraw.Draw(layer)
    draw.text((x, y), text, font=font, fill=(*colour, 255))


def render_rank_svg(rank: str, width: int, height: int, assets_dir: Path) -> Image.Image:
    """Render bundled rank SVGs using svglib + reportlab.

    This avoids Cairo native-library requirements while still using the original SVG assets.
    """
    rank = rank.upper()
    filename = {
        "SS": "GradeSmall-SS.svg",
        "S": "GradeSmall-S.svg",
        "A": "GradeSmall-A.svg",
    }.get(rank)
    if not filename:
        return render_rank_fallback(rank, width, height)

    source = assets_dir / filename
    if source.exists() and svg2rlg is not None and renderPM is not None:
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                drawing = svg2rlg(str(source))
                image = renderPM.drawToPIL(drawing).convert("RGBA")
            # renderPM returns an opaque white background; make near-white pixels transparent.
            data = []
            for r, g, b, a in image.getdata():
                if r >= 248 and g >= 248 and b >= 248:
                    data.append((255, 255, 255, 0))
                else:
                    data.append((r, g, b, a))
            image.putdata(data)
            return image.resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass

    # Optional PNG fallback if present.
    png_fallback = assets_dir / RANK_ASSETS.get(rank, "")
    if png_fallback.exists():
        try:
            image = Image.open(png_fallback).convert("RGBA")
            return image.resize((width, height), Image.Resampling.LANCZOS)
        except OSError:
            pass

    return render_rank_fallback(rank, width, height)


def render_rank_fallback(rank: str, width: int, height: int) -> Image.Image:
    colours = {"SS": "#CE1C9D", "S": "#00A8B5", "A": "#7CCE14"}
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=height // 2, fill=colours.get(rank, "#6a756e"))
    font = load_font(int(height * 0.58), bold=True)
    bbox = draw.textbbox((0, 0), rank, font=font)
    x = (width - (bbox[2] - bbox[0])) / 2
    y = (height - (bbox[3] - bbox[1])) / 2 - bbox[1]
    draw.text((x, y), rank, font=font, fill="#ffe7a8")
    return image


def draw_pp(draw: ImageDraw.ImageDraw, right_x: int, center_y: int, value: int, main_font, suffix_font) -> None:
    suffix = "pp"
    suffix_width = draw.textlength(suffix, font=suffix_font)
    value_text = f"{value:,}".replace(",", " ")
    value_width = draw.textlength(value_text, font=main_font)
    gap = 5
    start_x = right_x - value_width - suffix_width - gap

    main_bbox = draw.textbbox((0, 0), value_text, font=main_font)
    suffix_bbox = draw.textbbox((0, 0), suffix, font=suffix_font)
    main_y = center_y - (main_bbox[3] - main_bbox[1]) / 2 - main_bbox[1]
    suffix_y = center_y - (suffix_bbox[3] - suffix_bbox[1]) / 2 - suffix_bbox[1] + 4

    draw.text((start_x, main_y), value_text, font=main_font, fill=(244, 246, 245, 255))
    draw.text((start_x + value_width + gap, suffix_y), suffix, font=suffix_font, fill=(255, 118, 170, 255))


def _draw_score_row(
    card: Image.Image,
    y: int,
    rank: str,
    accuracy: float,
    pp: int,
    assets_dir: Path,
    *,
    misses: int | None = None,
) -> None:
    draw = ImageDraw.Draw(card)
    row_left = 34
    row_right = CARD_WIDTH - 34
    row_height = 60

    draw.rounded_rectangle(
        (row_left, y, row_right, y + row_height),
        radius=18,
        fill=(53, 65, 58, 242),
        outline=(91, 108, 98, 95),
        width=1,
    )
    # draw.rounded_rectangle(
    #     (row_left + 4, y + 4, row_left + 112, y + row_height - 4),
    #     radius=15,
    #     fill=(34, 43, 38, 190),
    # )

    rank_image = render_rank_svg(rank, 80, 40, assets_dir)
    card.alpha_composite(rank_image, (row_left + 18, y + 10))

    accuracy_font = load_font(31, bold=False)
    misses_font = load_font(24, bold=False)
    pp_font = load_font(32, bold=False)
    pp_suffix_font = load_font(19, bold=False)

    label_x = row_left + 118
    center_y = y + row_height // 2

    acc = accuracy_text(accuracy)
    acc_y = centered_text_y(draw, acc, accuracy_font, center_y)
    draw.text((label_x, acc_y), acc, font=accuracy_font, fill=(241, 244, 242, 255))

    if misses is not None:
        miss_text = f"{misses}x miss"
        pill_x = int(label_x + draw.textlength(acc, font=accuracy_font) + 18)
        pill_height = 36
        pill_y = int(center_y - pill_height / 2)
        pill_width = int(draw.textlength(miss_text, font=misses_font)) + 28
        max_pill_right = row_right - 170
        if pill_x + pill_width > max_pill_right:
            pill_width = max(70, max_pill_right - pill_x)

        draw.rounded_rectangle(
            (pill_x, pill_y, pill_x + pill_width, pill_y + pill_height),
            radius=18,
            fill=(92, 45, 62, 235),
            outline=(255, 104, 153, 105),
            width=1,
        )
        text_y = centered_text_y(draw, miss_text, misses_font, center_y)
        draw.text((pill_x + 14, text_y), miss_text, font=misses_font, fill=(255, 132, 171, 255))

    draw_pp(draw, row_right - 24, center_y, pp, pp_font, pp_suffix_font)

SHADOW_BLUR = 14
SHADOW_PADDING = SHADOW_BLUR * 3
SHADOW_COLOR = (0, 0, 0, 140)
SHADOW_OFFSET_X = 0
SHADOW_OFFSET_Y = 8

def add_shadow(card: Image.Image) -> Image.Image:
    pad = SHADOW_PADDING

    result_w = card.width + pad * 2
    result_h = card.height + pad * 2

    result = Image.new("RGBA", (result_w, result_h), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (result_w, result_h), (0, 0, 0, 0))

    # Draw the shadow shape INSIDE the larger shadow canvas.
    draw = ImageDraw.Draw(shadow)

    x0 = pad + SHADOW_OFFSET_X
    y0 = pad + SHADOW_OFFSET_Y
    x1 = x0 + card.width
    y1 = y0 + card.height

    # Use same rounded rect shape as the card body.
    draw.rounded_rectangle(
        (x0, y0, x1, y1),
        radius=25,
        fill=SHADOW_COLOR,
    )

    shadow = shadow.filter(ImageFilter.GaussianBlur(SHADOW_BLUR))

    result.alpha_composite(shadow, (0, 0))
    result.alpha_composite(card, (pad, pad))

    return result

def render_card(config: CardConfig, assets_dir: str | Path | None = None) -> Image.Image:
    assets_dir = Path(assets_dir) if assets_dir else Path(__file__).resolve().parent / "assets"
    scale = SUPERSAMPLE
    work_size = (CARD_WIDTH * scale, CARD_HEIGHT * scale)

    # Render at 3x then downsample for clean text and curves.
    card = Image.new("RGBA", work_size, (0, 0, 0, 0))

    def S(value: int | float) -> int:
        return round(value * scale)

    # Main body gradient.
    body = rounded_gradient(
        (S(CARD_WIDTH - 28), S(CARD_HEIGHT - 28)),
        (44, 55, 49, 250),
        (28, 36, 32, 250),
        S(25),
    )
    card.alpha_composite(body, (S(14), S(10)))

    # Subtle decorative circles / lazer-style depth.
    decorations = Image.new("RGBA", work_size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(decorations)
    for cx, cy, radius, alpha in [
        (690, 20, 128, 22),
        (735, 94, 92, 16),
        (655, 325, 118, 12),
    ]:
        dd.ellipse(
            (S(cx - radius), S(cy - radius), S(cx + radius), S(cy + radius)),
            fill=(255, 255, 255, alpha),
        )
    decorations = decorations.filter(ImageFilter.GaussianBlur(S(1.8)))
    body_clip = Image.new("L", work_size, 0)
    ImageDraw.Draw(body_clip).rounded_rectangle(
        (S(14), S(10), S(CARD_WIDTH - 14), S(CARD_HEIGHT - 18)),
        radius=S(25),
        fill=255,
    )
    decorations.putalpha(ImageChops.multiply(decorations.getchannel("A"), body_clip))
    card.alpha_composite(decorations)

    # Header accent strip.
    accent = linear_gradient(
        (S(CARD_WIDTH - 68), S(5)),
        (255, 98, 163, 235),
        (142, 102, 214, 180),
    )
    accent_mask = Image.new("L", accent.size, 0)
    ImageDraw.Draw(accent_mask).rounded_rectangle(
        (0, 0, accent.width - 1, accent.height - 1), radius=S(2.5), fill=255
    )
    accent.putalpha(accent_mask)
    card.alpha_composite(accent, (S(34), S(24)))

    # Draw header and rows on a temporary normal-resolution image, then upscale it.
    # This keeps font sizing and placement readable in the source code.
    logical = Image.new("RGBA", (CARD_WIDTH, CARD_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(logical)

    # Star pill.
    pill_x, pill_y, pill_w, pill_h = 34, 46, 149, 46
    draw.rounded_rectangle(
        (pill_x, pill_y, pill_x + pill_w, pill_y + pill_h),
        radius=23,
        fill=star_icon_colour(config.star_rating),
        outline=(67, 83, 76, 78),
        width=1,
    )
    draw_star_with_glow(
        logical,
        (pill_x + 28, pill_y + 22.5),
        star_text_colour(config.star_rating),
        28,
        None,
    )
    star_font = load_font(28, bold=True)
    star_value = f"{config.star_rating:.2f}".rstrip("0").rstrip(".")
    star_y = centered_text_y(draw, star_value, star_font, pill_y + pill_h / 2, offset=1)
    draw.text((pill_x + 52, star_y), star_value, font=star_font, fill=(*star_text_colour(config.star_rating), 255))

    # Map title.
    title_font = load_font(NAME_SIZE, bold=False)
    title = ellipsize(draw, config.map_name.strip() or "Untitled map", title_font, CARD_WIDTH - 236)
    title_y = centered_text_y(draw, title, title_font, pill_y + pill_h / 2, offset=3)
    draw.text((205, title_y), title, font=title_font, fill=(247, 249, 248, 255))

    _draw_score_row(logical, 114, config.rank_100, 100.0, config.pp_100, assets_dir)
    _draw_score_row(logical, 186, config.rank_accuracy, config.accuracy, config.pp_accuracy, assets_dir)
    _draw_score_row(
        logical,
        258,
        config.rank_miss,
        config.miss_accuracy,
        config.pp_miss,
        assets_dir,
        misses=max(0, int(config.miss_count)),
    )

    logical = logical.resize(work_size, Image.Resampling.LANCZOS)
    card.alpha_composite(logical)

    card = card.resize(
        (CARD_WIDTH, CARD_HEIGHT),
        Image.Resampling.LANCZOS,
    )

    return add_shadow(card)


def composite_card(
    card: Image.Image,
    background: Image.Image | str | Path | None,
    position: tuple[int, int] = (30, 30),
    scale: float = 1.0,
) -> Image.Image:
    """Paste the card onto a background, or return a scaled standalone card."""
    scale = max(0.1, float(scale))
    if abs(scale - 1.0) > 1e-6:
        card = card.resize(
            (max(1, round(card.width * scale)), max(1, round(card.height * scale))),
            Image.Resampling.LANCZOS,
        )

    if background is None:
        return card

    if isinstance(background, (str, Path)):
        base = Image.open(background).convert("RGBA")
    else:
        base = background.convert("RGBA")

    base.alpha_composite(card, (int(position[0]), int(position[1])))
    return base


def generate_image(
    config: CardConfig,
    output_path: str | Path,
    *,
    background_path: str | Path | None = None,
    position: tuple[int, int] = (30, 30),
    scale: float = 1.0,
    assets_dir: str | Path | None = None,
) -> Path:
    card = render_card(config, assets_dir)
    result = composite_card(card, background_path, position, scale)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output)
    return output


# -----------------------------------------------------------------------------
# Tkinter GUI
# -----------------------------------------------------------------------------
class GeneratorApp:
    def __init__(self, root) -> None:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk

        self.tk = tk
        self.filedialog = filedialog
        self.messagebox = messagebox
        self.root = root
        self.root.title("osu!lazer PP Card Generator")
        self.root.minsize(1080, 650)

        self.background_path: Path | None = background_path_from_constants()
        self.preview_photo = None

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#232b27")
        style.configure("Panel.TFrame", background="#303a34")
        style.configure("TLabel", background="#303a34", foreground="#eef1ef", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#232b27", foreground="#ffffff", font=("Segoe UI", 16, "bold"))
        style.configure("TButton", padding=(10, 7), font=("Segoe UI", 10, "bold"))
        style.configure("Accent.TButton", background="#e85d98", foreground="#ffffff")
        style.map("Accent.TButton", background=[("active", "#ff75ad")])
        style.configure("TEntry", fieldbackground="#1d2420", foreground="#ffffff")
        style.configure("TCombobox", fieldbackground="#1d2420", foreground="#ffffff")

        outer = ttk.Frame(root, padding=18)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="osu!lazer PP Card Generator", style="Title.TLabel").pack(anchor="w", pady=(0, 14))

        content = ttk.Frame(outer)
        content.pack(fill="both", expand=True)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)

        controls = ttk.Frame(content, style="Panel.TFrame", padding=16)
        controls.grid(row=0, column=0, sticky="ns", padx=(0, 16))
        preview_panel = ttk.Frame(content, style="Panel.TFrame", padding=12)
        preview_panel.grid(row=0, column=1, sticky="nsew")
        preview_panel.columnconfigure(0, weight=1)
        preview_panel.rowconfigure(1, weight=1)

        self.vars = {
            "star": tk.StringVar(value=str(STAR_RATING)),
            "map": tk.StringVar(value=str(MAP_NAME)),
            "pp100": tk.StringVar(value=str(PP_100)),
            "accuracy": tk.StringVar(value=str(ACCURACY_Y)),
            "pp_accuracy": tk.StringVar(value=str(PP_AT_ACCURACY_Y)),
            "misses": tk.StringVar(value=str(MISSES_X)),
            "miss_accuracy": tk.StringVar(value=str(MISS_ACCURACY_Y)),
            "pp_miss": tk.StringVar(value=str(PP_AT_X_MISSES_Y)),
            "rank100": tk.StringVar(value=str(RANK_100).upper()),
            "rank_accuracy": tk.StringVar(value=str(RANK_AT_ACCURACY_Y).upper()),
            "rank_miss": tk.StringVar(value=str(RANK_AT_X_MISSES_Y).upper()),
            "x": tk.StringVar(value=str(PASTE_X)),
            "y": tk.StringVar(value=str(PASTE_Y)),
            "scale": tk.StringVar(value=str(CARD_SCALE)),
            "background": tk.StringVar(value=self.background_path.name if self.background_path else "Transparent card"),
        }

        row = 0
        row = self._entry(controls, row, "Star rating", "star")
        row = self._entry(controls, row, "Map name", "map", width=28)
        row = self._ranked_entry(controls, row, "100% pp", "pp100", "rank100")
        row = self._entry(controls, row, "Accuracy Y%", "accuracy")
        row = self._ranked_entry(controls, row, "PP at Y%", "pp_accuracy", "rank_accuracy")
        row = self._entry(controls, row, "Miss count X", "misses")
        row = self._entry(controls, row, "Miss-play Y%", "miss_accuracy")
        row = self._ranked_entry(controls, row, "PP at X misses", "pp_miss", "rank_miss")

        ttk.Separator(controls).grid(row=row, column=0, columnspan=3, sticky="ew", pady=10)
        row += 1

        ttk.Label(controls, text="Background").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Label(controls, textvariable=self.vars["background"], width=20).grid(row=row, column=1, sticky="w", pady=4)
        ttk.Button(controls, text="Choose…", command=self.choose_background).grid(row=row, column=2, padx=(6, 0))
        row += 1

        row = self._entry(controls, row, "Paste X", "x")
        row = self._entry(controls, row, "Paste Y", "y")
        row = self._entry(controls, row, "Scale", "scale")

        button_bar = ttk.Frame(controls, style="Panel.TFrame")
        button_bar.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(14, 0))
        ttk.Button(button_bar, text="Refresh preview", command=self.refresh_preview).pack(side="left")
        ttk.Button(button_bar, text="Export PNG", style="Accent.TButton", command=self.export_png).pack(side="left", padx=(8, 0))
        row += 1

        ttk.Label(preview_panel, text="Preview").grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.canvas = tk.Canvas(preview_panel, bg="#18201c", highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda _event: self.refresh_preview())

        for var in self.vars.values():
            var.trace_add("write", self._schedule_preview)
        self._preview_job = None
        self.refresh_preview()

    def _entry(self, parent, row: int, label: str, key: str, width: int = 12) -> int:
        from tkinter import ttk

        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=self.vars[key], width=width).grid(row=row, column=1, columnspan=2, sticky="ew", pady=4)
        return row + 1

    def _ranked_entry(self, parent, row: int, label: str, value_key: str, rank_key: str) -> int:
        from tkinter import ttk

        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=self.vars[value_key], width=12).grid(row=row, column=1, sticky="ew", pady=4)
        ttk.Combobox(parent, textvariable=self.vars[rank_key], values=("SS", "S", "A"), width=4, state="readonly").grid(
            row=row, column=2, padx=(6, 0), pady=4
        )
        return row + 1

    def _schedule_preview(self, *_args) -> None:
        if self._preview_job is not None:
            self.root.after_cancel(self._preview_job)
        self._preview_job = self.root.after(180, self.refresh_preview)

    def read_config(self) -> CardConfig:
        return CardConfig(
            star_rating=float(self.vars["star"].get()),
            map_name=self.vars["map"].get(),
            pp_100=int(self.vars["pp100"].get()),
            accuracy=float(self.vars["accuracy"].get()),
            pp_accuracy=int(self.vars["pp_accuracy"].get()),
            miss_count=int(self.vars["misses"].get()),
            miss_accuracy=float(self.vars["miss_accuracy"].get()),
            pp_miss=int(self.vars["pp_miss"].get()),
            rank_100=self.vars["rank100"].get(),
            rank_accuracy=self.vars["rank_accuracy"].get(),
            rank_miss=self.vars["rank_miss"].get(),
        )

    def choose_background(self) -> None:
        filename = self.filedialog.askopenfilename(
            title="Choose background image",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if filename:
            self.background_path = Path(filename)
            self.vars["background"].set(self.background_path.name)
            self.refresh_preview()

    def create_result(self) -> Image.Image:
        config = self.read_config()
        card = render_card(config)
        scale = float(self.vars["scale"].get())
        x = int(self.vars["x"].get())
        y = int(self.vars["y"].get())
        return composite_card(card, self.background_path, (x, y), scale)

    def refresh_preview(self) -> None:
        self._preview_job = None
        try:
            image = self.create_result()
        except (ValueError, OSError):
            return

        max_w = max(200, self.canvas.winfo_width() - 24)
        max_h = max(200, self.canvas.winfo_height() - 24)
        ratio = min(max_w / image.width, max_h / image.height, 1.0)
        preview = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS)
        checker = Image.new("RGBA", preview.size, "#252f2a")
        checker.alpha_composite(preview)
        self.preview_photo = ImageTk.PhotoImage(checker)
        self.canvas.delete("all")
        self.canvas.create_image(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2, image=self.preview_photo, anchor="center")

    def export_png(self) -> None:
        try:
            image = self.create_result()
        except (ValueError, OSError) as exc:
            self.messagebox.showerror("Invalid input", str(exc))
            return

        filename = self.filedialog.asksaveasfilename(
            title="Export PNG",
            defaultextension=".png",
            filetypes=[("PNG image", "*.png")],
            initialfile="osu_pp_card.png",
        )
        if filename:
            image.save(filename)
            self.messagebox.showinfo("Saved", f"Saved to:\n{filename}")


def main() -> int:
    if not OPEN_GUI:
        output = generate_image(
            config_from_constants(),
            OUTPUT_PATH,
            background_path=background_path_from_constants(),
            position=(int(PASTE_X), int(PASTE_Y)),
            scale=float(CARD_SCALE),
        )
        print(output.resolve())
        return 0

    try:
        import tkinter as tk
    except ImportError:
        print("Tkinter is unavailable. Set OPEN_GUI = False to generate directly.", file=sys.stderr)
        return 1

    root = tk.Tk()
    GeneratorApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
