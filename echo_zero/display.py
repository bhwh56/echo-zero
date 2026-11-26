"""Display-width aware terminal rendering helpers, color palette, CRT effects, and ECG wave."""

from __future__ import annotations

import ctypes
import curses
import locale
import math
import random
import unicodedata
from typing import List, Sequence, Tuple

# Ensure locale is initialized for accurate wcwidth calculation.
try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    pass

# Bind libc wcwidth if available so Python column counts match ncurses exactly.
_libc_wcwidth = None
try:
    _libc = ctypes.CDLL(None)
    _fn = _libc.wcwidth
    _fn.argtypes = [ctypes.c_wchar]
    _fn.restype = ctypes.c_int
    if _fn("中") == 2 and _fn("─") == 1:
        _libc_wcwidth = _fn
except Exception:
    _libc_wcwidth = None

# Color pair identifiers
C_DEFAULT = 1
C_DIM = 2
C_PHOSPHOR = 3      # Classic CRT green
C_BRIGHT_GREEN = 4  # Bright phosphor highlight
C_FLASHLIGHT = 5    # Cold white/cyan beam
C_UV = 6            # Ultraviolet purple/magenta
C_DANGER = 7        # Blood red / alarm / Echo
C_AMBER = 8         # Caution / power / interactable
C_CYAN = 9          # Glass / terminal / cold shadow
C_GLOW = 10         # Dark-mode phosphor graffiti
C_INVERT = 11       # Highlighted selection bar
C_SHADOW = 12       # Very faint fog-of-war memory

GLITCH_CHARS = list("#%&@?!/\\|=~^*:;[]{}01")


def char_width(ch: str) -> int:
    """Return terminal display cell width for a single character."""
    if not ch:
        return 0
    code = ord(ch)
    if code < 32 or code == 127:
        return 0
    if _libc_wcwidth is not None:
        try:
            w = _libc_wcwidth(ch)
            if w >= 0:
                return w
        except Exception:
            pass
    if unicodedata.combining(ch):
        return 0
    eaw = unicodedata.east_asian_width(ch)
    return 2 if eaw in ("W", "F") else 1


def display_width(text: str) -> int:
    """Compute exact terminal column width of a string."""
    return sum(char_width(ch) for ch in text)


def clip_width(text: str, max_width: int, ellipsis: str = "") -> str:
    """Clip a string so its display width never exceeds max_width."""
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    ell_w = display_width(ellipsis)
    limit = max(0, max_width - ell_w)
    out: List[str] = []
    cur = 0
    for ch in text:
        w = char_width(ch)
        if cur + w > limit:
            break
        out.append(ch)
        cur += w
    if ellipsis and cur + ell_w <= max_width:
        out.append(ellipsis)
    return "".join(out)


def pad_width(text: str, width: int, align: str = "left", fill: str = " ") -> str:
    """Pad or clip text to exact display width."""
    clipped = clip_width(text, width)
    cur = display_width(clipped)
    rem = max(0, width - cur)
    if align == "center":
        left = rem // 2
        right = rem - left
        return (fill * left) + clipped + (fill * right)
    if align == "right":
        return (fill * rem) + clipped
    return clipped + (fill * rem)


def wrap_width(text: str, max_width: int) -> List[str]:
    """Wrap mixed Chinese/ASCII text cleanly to max_width display columns."""
    if max_width <= 2:
        return [clip_width(text, max_width)]
    lines: List[str] = []
    for para in text.splitlines() or [""]:
        if not para:
            lines.append("")
            continue
        cur: List[str] = []
        cur_w = 0
        for ch in para:
            w = char_width(ch)
            if cur_w + w > max_width and cur:
                lines.append("".join(cur))
                cur = []
                cur_w = 0
                if ch == " ":
                    continue
            cur.append(ch)
            cur_w += w
        if cur:
            lines.append("".join(cur))
    return lines or [""]


def init_colors() -> bool:
    """Initialize terminal color pairs with graceful 256-color and 8-color fallback."""
    if not curses.has_colors():
        return False
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        bg = curses.COLOR_BLACK

    use_256 = curses.COLORS >= 256
    if use_256:
        curses.init_pair(C_DEFAULT, 252, bg)       # Soft ash white
        curses.init_pair(C_DIM, 240, bg)           # Cold charcoal gray
        curses.init_pair(C_PHOSPHOR, 71, bg)       # Muted CRT green
        curses.init_pair(C_BRIGHT_GREEN, 120, bg)  # Glowing phosphor green
        curses.init_pair(C_FLASHLIGHT, 231, bg)    # Stark flashlight white
        curses.init_pair(C_UV, 177, bg)            # Eerie UV violet
        curses.init_pair(C_DANGER, 196, bg)        # Crimson alert
        curses.init_pair(C_AMBER, 214, bg)         # Rusty amber
        curses.init_pair(C_CYAN, 81, bg)           # Cold glass cyan
        curses.init_pair(C_GLOW, 156, bg)          # Nocturnal phosphor text
        curses.init_pair(C_INVERT, 16, 120)        # Black on phosphor green
        curses.init_pair(C_SHADOW, 236, bg)        # Barely visible memory wall
    else:
        curses.init_pair(C_DEFAULT, curses.COLOR_WHITE, bg)
        curses.init_pair(C_DIM, curses.COLOR_WHITE, bg)
        curses.init_pair(C_PHOSPHOR, curses.COLOR_GREEN, bg)
        curses.init_pair(C_BRIGHT_GREEN, curses.COLOR_GREEN, bg)
        curses.init_pair(C_FLASHLIGHT, curses.COLOR_WHITE, bg)
        curses.init_pair(C_UV, curses.COLOR_MAGENTA, bg)
        curses.init_pair(C_DANGER, curses.COLOR_RED, bg)
        curses.init_pair(C_AMBER, curses.COLOR_YELLOW, bg)
        curses.init_pair(C_CYAN, curses.COLOR_CYAN, bg)
        curses.init_pair(C_GLOW, curses.COLOR_GREEN, bg)
        curses.init_pair(C_INVERT, curses.COLOR_BLACK, curses.COLOR_GREEN)
        curses.init_pair(C_SHADOW, curses.COLOR_BLUE, bg)
    return True


def color(pair_id: int, extra: int = 0) -> int:
    """Return curses attribute combining a color pair and extra flags."""
    if not curses.has_colors():
        return extra
    return curses.color_pair(pair_id) | extra


def safe_addstr(win: curses.window, y: int, x: int, text: str, attr: int = 0, max_w: int | None = None) -> None:
    """Safely draw text at (y, x) without ever throwing bottom-right curses errors."""
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    if x < 0:
        return
    avail = w - x
    if y == h - 1:
        avail = max(0, avail - 1)  # Avoid writing into bottom-right cell
    if max_w is not None:
        avail = min(avail, max_w)
    if avail <= 0:
        return
    clipped = clip_width(text, avail)
    if not clipped:
        return
    try:
        win.addstr(y, x, clipped, attr)
    except curses.error:
        pass


def draw_box(
    win: curses.window,
    y: int,
    x: int,
    h: int,
    w: int,
    title: str = "",
    border_attr: int = 0,
    title_attr: int = 0,
    double: bool = False,
) -> None:
    """Draw a cleanly aligned Unicode box with an optional CJK-aware title."""
    if h < 2 or w < 4:
        return
    tl, tr, bl, br, hz, vt = ("╔", "╗", "╚", "╝", "═", "║") if double else ("┌", "┐", "└", "┘", "─", "│")
    inner_w = w - 2

    if title:
        label = f" {clip_width(title, max(1, inner_w - 4))} "
        lw = display_width(label)
        right_dash = max(0, inner_w - 1 - lw)
        safe_addstr(win, y, x, tl + hz, border_attr)
        safe_addstr(win, y, x + 2, label, title_attr or border_attr)
        safe_addstr(win, y, x + 2 + lw, (hz * right_dash) + tr, border_attr)
    else:
        safe_addstr(win, y, x, tl + (hz * inner_w) + tr, border_attr)

    for row in range(y + 1, y + h - 1):
        safe_addstr(win, row, x, vt, border_attr)
        safe_addstr(win, row, x + w - 1, vt, border_attr)

    safe_addstr(win, y + h - 1, x, bl + (hz * inner_w) + br, border_attr)


def fill_rect(win: curses.window, y: int, x: int, h: int, w: int, ch: str = " ", attr: int = 0) -> None:
    """Clear/fill a rectangular region inside a curses window."""
    if h <= 0 or w <= 0:
        return
    line = ch * w
    for row in range(y, y + h):
        safe_addstr(win, row, x, line, attr, max_w=w)


def glitch_string(text: str, intensity: float, rng: random.Random) -> str:
    """Corrupt a fraction of ASCII characters in text while preserving display width."""
    if intensity <= 0.0:
        return text
    out: List[str] = []
    for ch in text:
        if ch != " " and char_width(ch) == 1 and rng.random() < intensity:
            out.append(rng.choice(GLITCH_CHARS))
        else:
            out.append(ch)
    return "".join(out)


def build_ecg_line(width: int, tick: int, stress: float) -> Tuple[str, int]:
    """Generate a live-scrolling single-line ASCII electrocardiogram wave.

    stress in [0.0, 1.0]:
      0.0 -> calm ~64 BPM
      1.0 -> panicked ~165 BPM
    Returns (wave_string, bpm).
    """
    stress = max(0.0, min(1.0, stress))
    bpm = int(64 + stress * 102)
    period = max(6, int(18 - stress * 11))
    chars: List[str] = []
    for i in range(width):
        phase = (i + tick) % period
        if phase == 0:
            chars.append("_")
        elif phase == 1:
            chars.append("/")
        elif phase == 2:
            chars.append("^" if stress < 0.7 else "!")
        elif phase == 3:
            chars.append("\\")
        elif phase == 4:
            chars.append("v" if stress > 0.35 else "_")
        else:
            chars.append("─")
    return "".join(chars), bpm


def render_bar(value: float, maximum: float, width: int) -> str:
    """Render a crisp block progress bar."""
    ratio = 0.0 if maximum <= 0 else max(0.0, min(1.0, value / maximum))
    filled = int(round(ratio * width))
    return ("█" * filled) + ("░" * max(0, width - filled))


def sine_wave_preview(width: int, phase_offset: float, target_offset: float) -> Tuple[str, str]:
    """Build two aligned ASCII wave rows for the core phase-locking puzzle."""
    ref_chars: List[str] = []
    cur_chars: List[str] = []
    glyphs = " _.-~^~-."
    for x in range(width):
        t_ref = math.sin((x * 0.42) + target_offset)
        t_cur = math.sin((x * 0.42) + phase_offset)
        idx_ref = int((t_ref + 1.0) * 0.5 * (len(glyphs) - 1))
        idx_cur = int((t_cur + 1.0) * 0.5 * (len(glyphs) - 1))
        ref_chars.append(glyphs[idx_ref])
        cur_chars.append(glyphs[idx_cur])
    return "".join(ref_chars), "".join(cur_chars)
