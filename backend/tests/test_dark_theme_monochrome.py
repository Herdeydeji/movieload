"""Guards for the dark theme: strictly neutral (black) surfaces, zero blue accents.

The dark theme used to render on blue-tinted Tailwind "slate" surfaces and to
carry indigo / sky / blue / purple accents (aurora wash, device-download banner
and CTA, "on device" badge, genre poster placeholders). These tests fail if any
of that creeps back in.

Champagne gold stays the brand accent and semantic status colors (emerald /
amber / rose) stay untouched on purpose: they report truth, they are not theme
decoration. Light mode is intentionally left alone.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
SRC = FRONTEND / "src"

BLUE_FAMILY = "indigo|sky|blue|cyan|violet|purple"
DARK_BLUE_CLASS = re.compile(
    rf"dark:(?:bg|text|border|from|to|via|ring|fill|stroke|shadow|divide|"
    rf"placeholder|accent|caret|outline|decoration)-({BLUE_FAMILY})-[0-9]"
)


def _tsx_sources():
    for path in sorted(SRC.rglob("*.tsx")):
        yield path, path.read_text(encoding="utf-8")


def test_no_dark_mode_blue_family_classes():
    offenders = []
    for path, source in _tsx_sources():
        for match in DARK_BLUE_CLASS.finditer(source):
            line = source[: match.start()].count("\n") + 1
            offenders.append(f"{path.relative_to(ROOT)}:{line} -> {match.group(0)}")
    assert not offenders, "blue-family dark: classes found:\n" + "\n".join(offenders)


def test_blue_classes_are_always_paired_with_a_dark_override():
    """A light-mode blue must carry an explicit dark: counterpart in the same file."""
    offenders = []
    for path, source in _tsx_sources():
        families = set(re.findall(rf"(?:bg|text|from|to|via|border)-({BLUE_FAMILY})-[0-9]+", source))
        if not families:
            continue
        # A neutral dark counterpart (neutral-*, white/*, black/*) counts as the
        # override for every blue family used by that file.
        has_neutral_dark = bool(
            re.search(r"dark:(?:bg|text|from|to|via|border)-(?:neutral|white|black|slate)", source)
        )
        if has_neutral_dark:
            continue
        for family in sorted(families):
            offenders.append(f"{path.relative_to(ROOT)} -> {family}")
    assert not offenders, "blue class without a dark: override:\n" + "\n".join(offenders)


def test_dark_palette_tokens_are_neutral_black():
    config = (FRONTEND / "tailwind.config.js").read_text(encoding="utf-8")
    assert "dark: '#000000'" in config, "canvas.dark must be pure black"
    assert "950: '#000000'" in config, "ink.950 must be pure black"
    assert "dark: '#0a0a0a'" in config, "surface.dark must be neutral"
    assert "#0b0d12" not in config, "blue-tinted ink token still present"
    assert "#11151d" not in config, "blue-tinted surface token still present"
    assert "#1e293b" not in config, "blue-tinted surface-muted token still present"
    assert "#334155" not in config, "blue-tinted surface-border token still present"
    # Light mode palette must stay exactly as it was.
    assert "light: '#f6f5f2'" in config


def test_dark_stylesheet_removes_blue_wash_and_blue_surfaces():
    css = (SRC / "index.css").read_text(encoding="utf-8")

    # The dark aurora override must carry no blue or green ambient wash.
    marker = ".dark .ml-aurora::before"
    assert marker in css
    dark_aurora = css.split(marker, 1)[1].split("}", 1)[0]
    assert "rgba(129, 140, 248" not in dark_aurora, "indigo aurora radial is back in dark mode"
    assert "rgba(16, 185, 129" not in dark_aurora, "emerald aurora radial is back in dark mode"
    assert "var(--ml-gold)" in dark_aurora, "champagne accent must stay in dark mode"

    # Pure black canvas.
    assert "linear-gradient(180deg, #000000 0%, #050505 55%, #000000 100%)" in css
    # Blue-family utilities collapse to grayscale.
    for rule in (
        ".dark .text-indigo-500",
        ".dark .text-sky-500",
        ".dark .text-blue-500",
        ".dark .text-purple-500",
        ".dark .dark\\:text-indigo-200",
        ".dark .dark\\:bg-indigo-950\\/40",
        ".dark .dark\\:border-indigo-800",
    ):
        assert rule in css, f"missing dark neutralization rule: {rule}"
    # Slate text/surfaces must be neutralized, not blue-tinted.
    assert "rgb(163 170 184)" not in css, "blue-tinted slate-400 override still present"
    assert "rgb(196 201 211)" not in css, "blue-tinted slate-300 override still present"


def test_theme_color_meta_is_black():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert '<meta name="theme-color" content="#000000" />' in html
    assert "#0b0d12" not in html


def test_dark_skeleton_shimmer_is_neutral():
    css = (SRC / "index.css").read_text(encoding="utf-8")
    assert ".dark .ml-skeleton" in css
    dark_skeleton = css.split(".dark .ml-skeleton", 1)[1].split("}", 1)[0]
    assert "255, 255, 255" in dark_skeleton, "dark skeleton shimmer must be neutral"
    assert "148, 163, 184" not in dark_skeleton, "slate-tinted shimmer is back in dark mode"


def test_dark_mode_card_label_stays_readable_on_black():
    """The active theme card must not render slate-900 text on a black card."""
    settings = (SRC / "components/SettingsView.tsx").read_text(encoding="utf-8")
    assert "text-slate-900 dark:text-white\">Dark Mode</p>" in settings
    assert "theme === 'dark' ? 'text-slate-900'" not in settings
