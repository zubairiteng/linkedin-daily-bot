"""
Unit tests for card_generator module.
Verifies the 1200x1200 square tech infographic card generation and styling rules.
"""

from pathlib import Path
from PIL import Image
import pytest

from src.card_generator import (
    CardContent,
    generate_infographic_card,
    get_placeholder_template,
    _load_font,
    _wrap_text_to_width
)


def test_get_placeholder_template():
    """Verify placeholder template content matches user specifications."""
    tpl = get_placeholder_template()
    assert tpl.badge == "TOPIC / CATEGORY"
    assert tpl.headline_line1 == "YOUR MAIN"
    assert tpl.headline_line2 == "HEADLINE HERE"
    assert len(tpl.points) == 3
    assert tpl.brand_name == "[Your name / brand]"


def test_generate_infographic_card(tmp_path):
    """Verify card generator renders an exact 1200x1200px PNG image."""
    tpl = get_placeholder_template()
    out_path = tmp_path / "test_card.png"

    result_path = generate_infographic_card(tpl, out_path)
    assert result_path.exists()
    assert result_path.stat().st_size > 50000  # Should be high-res PNG

    with Image.open(result_path) as img:
        assert img.size == (1200, 1200)
        assert img.format == "PNG"
        assert img.mode == "RGB"


def test_wrap_text_to_width():
    """Verify text wrapping limits to max_lines and respects width."""
    from PIL import ImageDraw
    dummy = Image.new("RGB", (100, 100))
    draw = ImageDraw.Draw(dummy)
    font = _load_font("inter", "regular", 34)

    long_text = "This is a very long technical description explaining how developers should write clean code, avoid critical bugs, and verify their implementations thoroughly."
    lines = _wrap_text_to_width(draw, long_text, font, max_width=860, max_lines=2)
    assert len(lines) <= 2


def test_custom_content_card(tmp_path):
    """Verify card generation with dynamic custom technical content."""
    content = CardContent(
        badge="AI CODING TOOLS",
        headline_line1="MASTER CURSOR &",
        headline_line2="AI CODING TODAY",
        subtitle="Essential practices to write cleaner code and eliminate bugs.",
        points=[
            ("01", "Modular Prompts", "Break complex tasks into small functions.\nNever generate entire features at once."),
            ("02", "Feed Type Schemas", "Provide interface signatures and data models.\nEliminates hallucinated attributes completely."),
            ("03", "Unit Test Checks", "Treat AI output as an unreviewed pull request.\nAlways verify edge cases with tests.")
        ],
        brand_name="Zubair Ahmad"
    )
    out_path = tmp_path / "custom_tech_card.png"
    result = generate_infographic_card(content, out_path)
    assert result.exists()

    with Image.open(result) as img:
        assert img.size == (1200, 1200)


def test_single_box_opportunity_card(tmp_path):
    """Verify 1-box layout rendering for big opportunity announcements."""
    from src.card_generator import COLOR_EMERALD
    content = CardContent(
        badge="📢 CM IT INTERNSHIP",
        headline_line1="RS. 60,000/MONTH",
        headline_line2="PAID IT INTERNSHIPS",
        subtitle="Direct entry into top software houses for fresh CS & SE graduates.",
        points=[
            (
                "RS. 60,000 / MO",
                "Chief Minister Punjab Initiative",
                "• 6 Months paid placement at leading software houses\n• Hands-on enterprise code & live project experience\n• Direct full-time job offers for top performers\n• Apply online via the official Punjab IT portal"
            )
        ],
        brand_name="Zubair Ahmad",
        accent_color=COLOR_EMERALD,
        save_text="Save & apply today"
    )
    out_path = tmp_path / "single_box_card.png"
    result = generate_infographic_card(content, out_path)
    assert result.exists()

    with Image.open(result) as img:
        assert img.size == (1200, 1200)
        assert img.format == "PNG"


def test_dual_box_comparison_card(tmp_path):
    """Verify 2-box layout rendering for dual breakdowns/comparisons."""
    content = CardContent(
        badge="💡 CAREER DECISION",
        headline_line1="STARTUP VS",
        headline_line2="ENTERPRISE CORP",
        subtitle="Choosing the right engineering path for your first 3 years in tech.",
        points=[
            ("01", "Early-Stage Startup", "High ownership and end-to-end full-stack exposure.\nAccelerates practical problem-solving rapidly."),
            ("02", "Tier-1 Enterprise", "Structured mentorship, high-scale architecture & stability.\nLearn production reliability best practices.")
        ],
        brand_name="Zubair Ahmad",
        save_text="Save for your career"
    )
    out_path = tmp_path / "dual_box_card.png"
    result = generate_infographic_card(content, out_path)
    assert result.exists()

    with Image.open(result) as img:
        assert img.size == (1200, 1200)
        assert img.format == "PNG"


def test_cyber_security_alert_card(tmp_path):
    """Verify alert card rendering with alert red accent and safety points."""
    from src.card_generator import COLOR_RED_ALERT
    content = CardContent(
        badge="⚠️ URGENT CYBER ALERT",
        headline_line1="STOP WHATSAPP &",
        headline_line2="BANKING SCAMS NOW",
        subtitle="Take immediate action before scammers hijack your phone or empty your account.",
        points=[
            ("01", "Turn on 2FA PIN", "Open WhatsApp Settings > Account > Two-Step.\nNever allow phone takeover without a PIN."),
            ("02", "Never Share OTP", "Delivery couriers and banks never ask for OTP.\nAnyone asking for SMS code is an active scammer."),
            ("03", "Alert Your Family", "Scammers target parents and elderly relatives first.\nShare this safety rule in family groups today.")
        ],
        brand_name="Zubair Ahmad",
        accent_color=COLOR_RED_ALERT,
        save_text="Share to save someone"
    )
    out_path = tmp_path / "cyber_alert_card.png"
    result = generate_infographic_card(content, out_path)
    assert result.exists()

    with Image.open(result) as img:
        assert img.size == (1200, 1200)
        assert img.format == "PNG"


def test_no_ellipses_and_emoji_sanitization():
    """Verify long text wraps without ellipses and unsupported emojis are stripped."""
    from PIL import ImageDraw
    from src.card_generator import _sanitize_card_text, _fit_headline

    assert _sanitize_card_text("⚠️ URGENT CYBER ALERT") == "URGENT CYBER ALERT"
    assert "• Bullet item" in _sanitize_card_text("• Bullet item")

    dummy = Image.new("RGB", (1200, 1200))
    draw = ImageDraw.Draw(dummy)
    font = _load_font("inter", "regular", 34)

    long_text = "This is a very long technical description explaining how developers should write clean code, avoid critical bugs, and verify their implementations thoroughly."
    lines = _wrap_text_to_width(draw, long_text, font, max_width=860)
    assert all("..." not in line for line in lines)
    assert "thoroughly." in " ".join(lines)

    # Very long headline must fit within 1060px without clipping
    h_font, h1_lines, h2_lines = _fit_headline(
        draw,
        "MASSIVE WHATSAPP HIJACKING",
        "FOR CS TEACHERS & LECTURERS",
        max_width=1060
    )
    for line in h1_lines + h2_lines:
        bbox = draw.textbbox((0, 0), line, font=h_font)
        assert (bbox[2] - bbox[0]) <= 1060
