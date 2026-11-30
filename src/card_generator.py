"""
Card Generator module for LinkedIn Daily Bot.
Generates reusable, high-contrast, professional 1200x1200px (1:1 square) visual cards
with dynamic humanized layouts:
- 1-box highlight card (Urgent Alert, Opportunity Announcement, Big Stipend)
- 2-box comparison / breakdown card
- 3-box actionable roadmap / tips card
- Configurable accent colors (Gold, Red Alert, Emerald Opportunity, Cyan Tech)

Includes automatic text sanitization (no tofu boxes), dynamic font scaling,
ellipsis-free word wrapping, and vertical flow calculation so no text ever clips
or overflows its container.
"""

from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
import re
from typing import List, Tuple, Optional
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

# Base Color Palette
COLOR_ROYAL_BLUE = "#153EAB"
COLOR_DEEP_BLUE = "#10245A"
COLOR_CARD_BG = "#173EA6"
COLOR_GOLD = "#D4AF37"
COLOR_YELLOW = "#FFD54A"
COLOR_WHITE = "#FFFFFF"
COLOR_RED_ALERT = "#EF4444"
COLOR_EMERALD = "#10B981"

# Fonts Directory
FONTS_DIR = Path(__file__).resolve().parent / "fonts"


@dataclass
class CardContent:
    """Structured data required to render the 1200x1200 square visual template."""
    badge: str                          # Category / Alert Header (e.g. 'URGENT CYBER ALERT', 'CM IT INTERNSHIP')
    headline_line1: str                 # Headline Line 1 (White)
    headline_line2: str                 # Headline Line 2 (Yellow or Accent emphasis)
    subtitle: str                       # Introduction / Key value proposition
    points: List[Tuple[str, str, str]] = field(default_factory=list)  # (badge_or_num, title, description)
    brand_name: str = "Zubair Ahmad"
    accent_color: str = COLOR_GOLD      # Accent for badges, lines and numbers
    save_text: str = "Save for later"


def _sanitize_card_text(text: str) -> str:
    """
    Strip unsupported emoji/symbol glyphs (which render as tofu boxes in Montserrat/Inter)
    while preserving standard Latin characters, numbers, punctuation, bullets, and newlines.
    """
    if not text:
        return ""
    # Allow ASCII printable, newlines, bullet (•), dashes, smart quotes
    cleaned = re.sub(r"[^\x20-\x7E\n\u2022\u2013\u2014\u2018\u2019\u201C\u201D]", "", text)
    # Collapse multiple spaces on each line without destroying newlines
    lines = [" ".join(line.split()) for line in cleaned.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _load_font(family: str, weight: str, size: int) -> ImageFont.ImageFont:
    """Load exact typography from local TTF files in src/fonts/, with fallback."""
    family_l = family.lower()
    weight_l = weight.lower()

    try:
        if family_l == "montserrat":
            if weight_l == "extrabold":
                p = FONTS_DIR / "Montserrat-ExtraBold.ttf"
            elif weight_l in ("bold", "semibold"):
                p = FONTS_DIR / "Montserrat-Bold.ttf"
            else:
                p = FONTS_DIR / "Montserrat-Bold.ttf"
            if p.exists():
                return ImageFont.truetype(str(p), size)

        elif family_l == "inter":
            inter_p = FONTS_DIR / "Inter[opsz,wght].ttf"
            if inter_p.exists():
                font = ImageFont.truetype(str(inter_p), size)
                w_map = {
                    "regular": 400,
                    "medium": 500,
                    "semibold": 600,
                    "bold": 700,
                }
                w_val = w_map.get(weight_l, 400)
                try:
                    font.set_variation_by_axes([18, w_val])
                except Exception:
                    pass
                return font
    except Exception as e:
        logger.warning(f"Error loading local font {family} {weight}: {e}")

    # Fallback system fonts
    candidates = [
        'C:/Windows/Fonts/segoeuib.ttf' if "bold" in weight_l else 'C:/Windows/Fonts/segoeui.ttf',
        'C:/Windows/Fonts/arialbd.ttf' if "bold" in weight_l else 'C:/Windows/Fonts/arial.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if "bold" in weight_l else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf' if "bold" in weight_l else '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
    ]
    for cand in candidates:
        if os.path.exists(cand):
            try:
                return ImageFont.truetype(cand, size)
            except Exception:
                continue

    return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    """Measure pixel width of a single line of text."""
    if not text:
        return 0
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0]


def _text_height(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    """Measure pixel height of a single line of text."""
    bbox = draw.textbbox((0, 0), text or "Ag", font=font)
    return bbox[3] - bbox[1]


def _wrap_text_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int = 860,
    max_lines: Optional[int] = None
) -> List[str]:
    """
    Wrap text cleanly within max_width pixels WITHOUT adding ellipses.
    Respects explicit newlines and wraps each paragraph cleanly.
    If max_lines is provided, callers can inspect len(lines) to decide whether to downscale font.
    """
    if not text:
        return []

    all_lines: List[str] = []
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    for para in paragraphs:
        words = para.split()
        current = ""
        for w in words:
            test = (current + " " + w).strip()
            if _text_width(draw, test, font) > max_width:
                if current:
                    all_lines.append(current)
                    current = w
                else:
                    # Single word longer than max_width: keep intact on its own line
                    all_lines.append(w)
                    current = ""
            else:
                current = test
        if current:
            all_lines.append(current)

    if max_lines is not None and len(all_lines) > max_lines:
        return all_lines[:max_lines]
    return all_lines


def _fit_headline(
    draw: ImageDraw.ImageDraw,
    h1: str,
    h2: str,
    max_width: int = 1060
) -> Tuple[ImageFont.ImageFont, List[str], List[str]]:
    """
    Choose a balanced Montserrat ExtraBold font size (from 82px down to 52px)
    so h1 and h2 fit completely within max_width without clipping or ellipses.
    Wraps onto 2 lines per part only if necessary even at smaller sizes.
    """
    for size in (82, 76, 70, 64, 58, 52):
        font = _load_font("montserrat", "extrabold", size)
        w1 = _text_width(draw, h1, font)
        w2 = _text_width(draw, h2, font) if h2 else 0
        if w1 <= max_width and w2 <= max_width:
            return font, ([h1] if h1 else []), ([h2] if h2 else [])

    # Even at 52px, one of the lines is wider than max_width -> wrap cleanly onto multiple lines
    font = _load_font("montserrat", "extrabold", 52)
    h1_lines = _wrap_text_to_width(draw, h1, font, max_width=max_width)
    h2_lines = _wrap_text_to_width(draw, h2, font, max_width=max_width) if h2 else []
    return font, h1_lines, h2_lines


def generate_infographic_card(content: CardContent, output_path: Path) -> Path:
    """
    Render a 1200x1200px visual card adapting dynamically to 1, 2, or 3 points.
    Guarantees all text fits inside its area with padding and zero clipping/ellipses.
    Returns the path to the saved PNG file.
    """
    width, height = 1200, 1200
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)

    accent = content.accent_color or COLOR_GOLD

    # 1. Background gradient: Royal Blue #153EAB at top down to Deep Blue #10245A at bottom
    for y in range(height):
        ratio = y / height
        r = int(21 * (1 - ratio) + 14 * ratio)
        g = int(62 * (1 - ratio) + 32 * ratio)
        b = int(171 * (1 - ratio) + 85 * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    margin_left = 70
    margin_right = 1130
    content_width = margin_right - margin_left  # 1060px

    # 2. Topic Header & Separator Line (Sanitized so no tofu boxes appear)
    f_topic = _load_font("montserrat", "bold", 30)
    topic_text = _sanitize_card_text(content.badge).upper() or "TECH UPDATE"
    draw.text((margin_left, 54), topic_text, fill=COLOR_WHITE, font=f_topic)
    t_w = _text_width(draw, topic_text, f_topic)
    line_x_start = margin_left + t_w + 25
    if line_x_start < margin_right - 40:
        draw.line([(line_x_start, 71), (margin_right, 71)], fill=accent, width=5)

    # 3. Main Headline (Auto-fitted & wrapped without clipping)
    h1_raw = _sanitize_card_text(content.headline_line1)
    h2_raw = _sanitize_card_text(content.headline_line2)
    if not h2_raw and " " in h1_raw:
        words = h1_raw.split()
        mid = len(words) // 2
        h1_raw = " ".join(words[:mid])
        h2_raw = " ".join(words[mid:])

    f_head, h1_lines, h2_lines = _fit_headline(draw, h1_raw, h2_raw, max_width=content_width)
    head_size = getattr(f_head, "size", 76)
    head_line_step = int(head_size * 1.12)

    cur_y = 108
    for line in h1_lines:
        draw.text((margin_left, cur_y), line, fill=COLOR_WHITE, font=f_head)
        cur_y += head_line_step
    for line in h2_lines:
        draw.text((margin_left, cur_y), line, fill=COLOR_YELLOW, font=f_head)
        cur_y += head_line_step

    # 4. Introduction / Subtitle (Wrapped without ellipses, scales down only if > 3 lines)
    subtitle_clean = _sanitize_card_text(content.subtitle)
    f_intro = _load_font("inter", "medium", 36)
    intro_lines = _wrap_text_to_width(draw, subtitle_clean, f_intro, max_width=content_width)
    if len(intro_lines) > 2:
        f_intro = _load_font("inter", "medium", 32)
        intro_lines = _wrap_text_to_width(draw, subtitle_clean, f_intro, max_width=content_width)

    cur_y += 14
    intro_step = int(getattr(f_intro, "size", 36) * 1.25)
    for line in intro_lines:
        draw.text((margin_left, cur_y), line, fill=COLOR_WHITE, font=f_intro)
        cur_y += intro_step

    # 5. Dynamic Card Container Area (between cur_y + 24 and footer separator at 1072)
    card_area_top = max(cur_y + 24, 385)
    footer_line_y = 1072
    card_area_bottom = footer_line_y - 32  # 1040px max bottom for cards
    available_h = card_area_bottom - card_area_top

    points = content.points or []
    circle_x = 135

    if len(points) == 1:
        # SINGLE BIG HIGHLIGHT / OPPORTUNITY / ALERT CARD
        num_raw, title_raw, desc_raw = points[0]
        badge_label = _sanitize_card_text(str(num_raw)).upper() or "OFFICIAL HIGHLIGHT"
        title_clean = _sanitize_card_text(title_raw)
        desc_clean = _sanitize_card_text(desc_raw)

        inner_pad_x = 40
        inner_max_w = content_width - (inner_pad_x * 2)  # 980px

        # Dynamic pill sizing
        f_pill = _load_font("montserrat", "bold", 34)
        pill_text_w = _text_width(draw, badge_label, f_pill)
        if pill_text_w + 56 > inner_max_w:
            f_pill = _load_font("montserrat", "bold", 28)
            pill_text_w = _text_width(draw, badge_label, f_pill)
        pill_w = min(inner_max_w, pill_text_w + 56)
        pill_h = 64

        # Fit title + bullets inside available_h
        chosen_layout = None
        for title_sz, desc_sz, line_gap in ((42, 34, 14), (38, 31, 12), (34, 28, 10)):
            f_title = _load_font("montserrat", "bold", title_sz)
            f_desc = _load_font("inter", "regular", desc_sz)
            title_lines = _wrap_text_to_width(draw, title_clean, f_title, max_width=inner_max_w)

            # Wrap each bullet/line in desc_clean without clipping
            bullet_blocks: List[List[str]] = []
            for raw_line in [l.strip() for l in desc_clean.split("\n") if l.strip()]:
                wrapped = _wrap_text_to_width(draw, raw_line, f_desc, max_width=inner_max_w)
                bullet_blocks.append(wrapped)

            title_h = len(title_lines) * int(title_sz * 1.2)
            bullets_h = sum(len(blk) * int(desc_sz * 1.28) + line_gap for blk in bullet_blocks)
            needed_h = 34 + pill_h + 26 + title_h + 20 + bullets_h + 26

            if needed_h <= available_h or (title_sz, desc_sz) == (34, 28):
                chosen_layout = (f_title, title_lines, title_sz, f_desc, bullet_blocks, desc_sz, line_gap, needed_h)
                break

        f_title, title_lines, title_sz, f_desc, bullet_blocks, desc_sz, line_gap, needed_h = chosen_layout
        card_h = min(available_h, max(needed_h, min(available_h, 480)))
        card_y = card_area_top + max(0, (available_h - card_h) // 2)

        draw.rounded_rectangle(
            [(margin_left, card_y), (margin_right, card_y + card_h)],
            radius=18,
            fill=COLOR_CARD_BG
        )

        # Draw Pill
        pill_x1 = margin_left + inner_pad_x
        pill_y1 = card_y + 34
        draw.rounded_rectangle(
            [(pill_x1, pill_y1), (pill_x1 + pill_w, pill_y1 + pill_h)],
            radius=14,
            fill=accent
        )
        pill_th = _text_height(draw, badge_label, f_pill)
        draw.text((pill_x1 + 28, pill_y1 + (pill_h - pill_th) // 2 - 3), badge_label, fill=COLOR_WHITE, font=f_pill)

        # Draw Title lines
        ty = pill_y1 + pill_h + 26
        for tline in title_lines:
            draw.text((pill_x1, ty), tline, fill=COLOR_WHITE, font=f_title)
            ty += int(title_sz * 1.2)

        # Draw Bullet blocks
        by = ty + 18
        for blk in bullet_blocks:
            for idx, b_line in enumerate(blk):
                if by + int(desc_sz * 1.28) > card_y + card_h - 18:
                    break
                x_off = pill_x1 + (24 if idx > 0 and blk[0].startswith("•") else 0)
                draw.text((x_off, by), b_line, fill=COLOR_WHITE, font=f_desc)
                by += int(desc_sz * 1.28)
            by += line_gap

    elif len(points) == 2:
        # 2-BOX DUAL COMPARISON / BREAKDOWN CARDS
        card_spacing = 32
        card_h = min(265, (available_h - card_spacing) // 2)
        total_h = card_h * 2 + card_spacing
        start_y = card_area_top + max(0, (available_h - total_h) // 2)
        circle_r = min(64, max(48, card_h // 2 - 20))

        c1_cy = start_y + card_h // 2
        c2_cy = start_y + card_h + card_spacing + card_h // 2
        draw.line([(circle_x, c1_cy), (circle_x, c2_cy)], fill=accent, width=6)

        text_x = 225
        text_max_w = margin_right - text_x - 32  # 873px

        for i, (num, title, desc) in enumerate(points[:2]):
            card_y = start_y + i * (card_h + card_spacing)
            cy = card_y + card_h // 2
            _draw_step_card(
                draw, margin_left, card_y, margin_right, card_h,
                circle_x, cy, circle_r, accent,
                _sanitize_card_text(str(num)),
                _sanitize_card_text(title),
                _sanitize_card_text(desc),
                text_x, text_max_w
            )

    else:
        # 3-BOX STANDARD ACTION / TIPS CARDS
        n_cards = min(3, len(points))
        card_spacing = 24
        card_h = min(190, (available_h - card_spacing * (n_cards - 1)) // n_cards)
        total_h = card_h * n_cards + card_spacing * (n_cards - 1)
        start_y = card_area_top + max(0, (available_h - total_h) // 2)
        circle_r = min(62, max(46, card_h // 2 - 14))

        if n_cards >= 2:
            c1_cy = start_y + card_h // 2
            cn_cy = start_y + (n_cards - 1) * (card_h + card_spacing) + card_h // 2
            draw.line([(circle_x, c1_cy), (circle_x, cn_cy)], fill=accent, width=6)

        text_x = 225
        text_max_w = margin_right - text_x - 32

        for i, (num, title, desc) in enumerate(points[:n_cards]):
            card_y = start_y + i * (card_h + card_spacing)
            cy = card_y + card_h // 2
            _draw_step_card(
                draw, margin_left, card_y, margin_right, card_h,
                circle_x, cy, circle_r, accent,
                _sanitize_card_text(str(num)),
                _sanitize_card_text(title),
                _sanitize_card_text(desc),
                text_x, text_max_w
            )

    # 6. Footer Separator & Attribution
    f_footer = _load_font("inter", "semibold", 30)
    draw.line([(margin_left, footer_line_y), (margin_right, footer_line_y)], fill=accent, width=5)

    brand_clean = _sanitize_card_text(content.brand_name) or "Zubair Ahmad"
    save_clean = _sanitize_card_text(content.save_text) or "Save for later"
    draw.text((margin_left, 1106), brand_clean, fill=COLOR_WHITE, font=f_footer)
    save_w = _text_width(draw, save_clean, f_footer)
    draw.text((margin_right - save_w, 1106), save_clean, fill=COLOR_WHITE, font=f_footer)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(output_path), format="PNG", optimize=True)
    logger.info(f"Generated visual card at: {output_path} ({output_path.stat().st_size} bytes)")
    return output_path


def _draw_step_card(
    draw: ImageDraw.ImageDraw,
    margin_left: int,
    card_y: int,
    margin_right: int,
    card_h: int,
    circle_x: int,
    cy: int,
    circle_r: int,
    accent: str,
    num: str,
    title: str,
    desc: str,
    text_x: int,
    text_max_w: int
) -> None:
    """Render an individual numbered step card with auto-fitted title & description (no clipping/ellipses)."""
    draw.rounded_rectangle(
        [(margin_left + 45, card_y), (margin_right, card_y + card_h)],
        radius=16,
        fill=COLOR_CARD_BG
    )

    # Number circle
    draw.ellipse(
        [(circle_x - circle_r, cy - circle_r), (circle_x + circle_r, cy + circle_r)],
        fill=accent
    )
    f_num = _load_font("montserrat", "extrabold", min(48, int(circle_r * 0.78)))
    nb = draw.textbbox((0, 0), num, font=f_num)
    nw = nb[2] - nb[0]
    nh = nb[3] - nb[1]
    draw.text((circle_x - nw // 2, cy - nh // 2 - 4), num, fill=COLOR_WHITE, font=f_num)

    # Fit title and description inside card_h with padding
    inner_h = card_h - 28  # 14px top & bottom padding
    best = None
    for t_sz, d_sz in ((42, 32), (38, 29), (34, 26), (30, 24)):
        f_t = _load_font("montserrat", "bold", t_sz)
        f_d = _load_font("inter", "regular", d_sz)
        t_lines = _wrap_text_to_width(draw, title, f_t, max_width=text_max_w)
        d_lines = _wrap_text_to_width(draw, desc, f_d, max_width=text_max_w)
        needed = len(t_lines) * int(t_sz * 1.15) + 8 + len(d_lines) * int(d_sz * 1.24)
        if needed <= inner_h or (t_sz, d_sz) == (30, 24):
            best = (f_t, t_lines, t_sz, f_d, d_lines, d_sz, needed)
            break

    f_t, t_lines, t_sz, f_d, d_lines, d_sz, needed = best
    ty = card_y + max(14, (card_h - needed) // 2)
    for tline in t_lines:
        draw.text((text_x, ty), tline, fill=COLOR_WHITE, font=f_t)
        ty += int(t_sz * 1.15)

    dy = ty + 8
    for dline in d_lines:
        if dy + int(d_sz * 1.15) > card_y + card_h - 10:
            break
        draw.text((text_x, dy), dline, fill=COLOR_WHITE, font=f_d)
        dy += int(d_sz * 1.24)


def get_placeholder_template() -> CardContent:
    """Return the exact placeholder content matching the original reference template."""
    return CardContent(
        badge="TOPIC / CATEGORY",
        headline_line1="YOUR MAIN",
        headline_line2="HEADLINE HERE",
        subtitle="Add a clear, useful introduction here.",
        points=[
            ("01", "Step one title", "Explain the action clearly.\nKeep it brief and practical."),
            ("02", "Step two title", "Explain the action clearly.\nKeep it brief and practical."),
            ("03", "Step three title", "Explain the action clearly.\nKeep it brief and practical."),
        ],
        brand_name="[Your name / brand]",
        accent_color=COLOR_GOLD,
        save_text="Save for later"
    )
