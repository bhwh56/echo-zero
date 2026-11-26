"""Curses terminal UI for ECHO_ZERO (零号回声): layout, lighting renderer, modals, cutscenes, endings."""

from __future__ import annotations

import curses
import os
import time
from pathlib import Path
from typing import List, Optional, Tuple

from . import __cn_title__, __title__, __version__
from .art import (
    ECHO_ENCOUNTER_ART,
    ENDING_ART,
    EYES_FLASH,
    MAINFRAME_BANNER,
    MIRROR_HAND_ART,
    TITLE_LOGO,
    TITLE_SUBTITLE,
    render_cctv_feed,
)
from .display import (
    C_AMBER,
    C_BRIGHT_GREEN,
    C_CYAN,
    C_DANGER,
    C_DEFAULT,
    C_DIM,
    C_FLASHLIGHT,
    C_GLOW,
    C_INVERT,
    C_PHOSPHOR,
    C_SHADOW,
    C_UV,
    build_ecg_line,
    clip_width,
    color,
    display_width,
    draw_box,
    fill_rect,
    glitch_string,
    init_colors,
    pad_width,
    render_bar,
    safe_addstr,
    sine_wave_preview,
    wrap_width,
)
from .engine import GameEngine
from .puzzles import ArchiveSafePuzzle, BreakerPuzzle, CctvPuzzle, CoreMainframePuzzle
from .story import ENDINGS, INTRO_LINES, ITEMS, MEMORY_FRAGMENTS
from .world import ROOM_H, ROOM_W

MIN_COLS = 88
MIN_ROWS = 25


class TerminalApp:
    """Main interactive curses application controller."""

    def __init__(self, base_dir: Optional[Path] = None, skip_intro: bool = False, seed: Optional[int] = None) -> None:
        self.engine = GameEngine(base_dir=base_dir, seed=seed)
        self.skip_intro = skip_intro
        self.screen_mode: str = "title"  # 'title', 'intro', 'play', 'puzzle', 'modal', 'cutscene', 'ending'
        self.title_cursor: int = 0
        self.intro_step: int = 0
        self.modal_kind: Optional[str] = None  # 'inventory', 'notes', 'map', 'pause'
        self.modal_scroll: int = 0
        self.pause_cursor: int = 0

        # Active puzzle state
        self.breaker: Optional[BreakerPuzzle] = None
        self.archive_safe: Optional[ArchiveSafePuzzle] = None
        self.cctv: Optional[CctvPuzzle] = None
        self.core_puzzle: Optional[CoreMainframePuzzle] = None

        # Cutscene timer
        self.cutscene_id: Optional[str] = None
        self.cutscene_ticks: int = 0

        self.running: bool = True

    def run(self, stdscr: curses.window) -> None:
        init_colors()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.nodelay(False)
        stdscr.timeout(120)
        stdscr.keypad(True)

        while self.running:
            h, w = stdscr.getmaxyx()
            stdscr.erase()

            if h < MIN_ROWS or w < MIN_COLS:
                self._render_too_small(stdscr, h, w)
                stdscr.refresh()
                key = stdscr.getch()
                if key in (ord("q"), ord("Q"), 27):
                    self.running = False
                continue

            if self.screen_mode == "title":
                self._render_title(stdscr, h, w)
                stdscr.refresh()
                self._handle_title_input(stdscr.getch())
            elif self.screen_mode == "intro":
                self._render_intro(stdscr, h, w)
                stdscr.refresh()
                self._handle_intro_input(stdscr.getch())
            elif self.screen_mode == "cutscene":
                self._render_cutscene(stdscr, h, w)
                stdscr.refresh()
                self._handle_cutscene_input(stdscr.getch())
            elif self.screen_mode == "ending":
                self._render_ending(stdscr, h, w)
                stdscr.refresh()
                self._handle_ending_input(stdscr.getch())
            else:
                # Core gameplay + optional puzzle or modal overlay
                paused = self.screen_mode in ("puzzle", "modal")
                self.engine.step_tick(paused=paused)
                if self.engine.active_ending is not None:
                    self.screen_mode = "ending"
                    continue
                if self.engine.pending_cutscene is not None and self.screen_mode == "play":
                    self._start_cutscene(self.engine.pending_cutscene)
                    self.engine.pending_cutscene = None
                    continue
                if self.engine.pending_puzzle is not None and self.screen_mode == "play":
                    self._start_puzzle(self.engine.pending_puzzle)
                    self.engine.pending_puzzle = None
                    continue

                self._render_play(stdscr, h, w)
                if self.screen_mode == "puzzle":
                    self._render_puzzle_overlay(stdscr, h, w)
                elif self.screen_mode == "modal":
                    self._render_modal_overlay(stdscr, h, w)
                stdscr.refresh()

                key = stdscr.getch()
                if key != -1:
                    if self.screen_mode == "play":
                        self._handle_play_input(key)
                    elif self.screen_mode == "puzzle":
                        self._handle_puzzle_input(key)
                    elif self.screen_mode == "modal":
                        self._handle_modal_input(key)

    # ------------------------------------------------------------------
    # Too Small Notice
    # ------------------------------------------------------------------
    def _render_too_small(self, win: curses.window, h: int, w: int) -> None:
        msg1 = f"终端窗口过小 ({w}x{h})"
        msg2 = f"请将终端拉大至至少 {MIN_COLS}x{MIN_ROWS} 再继续游戏"
        msg3 = "按 [Q] 退出"
        mid = h // 2
        safe_addstr(win, max(0, mid - 1), max(0, (w - display_width(msg1)) // 2), msg1, color(C_AMBER, curses.A_BOLD))
        safe_addstr(win, mid, max(0, (w - display_width(msg2)) // 2), msg2, color(C_DEFAULT))
        safe_addstr(win, min(h - 1, mid + 2), max(0, (w - display_width(msg3)) // 2), msg3, color(C_DIM))

    # ------------------------------------------------------------------
    # Title Screen
    # ------------------------------------------------------------------
    def _title_options(self) -> List[Tuple[str, str]]:
        opts: List[Tuple[str, str]] = [("new", "开始新的值班 [NEW SESSION]")]
        if self.engine.has_save():
            opts.append(("load", "读取本地磁带存档 [CONTINUE]"))
        opts.append(("quit", "切断终端连接 [EXIT]"))
        return opts

    def _render_title(self, win: curses.window, h: int, w: int) -> None:
        self.engine.tick += 1
        draw_box(
            win,
            0,
            0,
            h,
            w,
            title=f"{__title__} v{__version__} // SECTOR_00",
            border_attr=color(C_PHOSPHOR),
            title_attr=color(C_BRIGHT_GREEN, curses.A_BOLD),
            double=True,
        )

        top = max(2, (h - 22) // 2)
        for idx, line in enumerate(TITLE_LOGO):
            shown = line
            if self.engine.tick % 37 == 0 and idx == (self.engine.tick // 37) % len(TITLE_LOGO):
                shown = glitch_string(line, 0.25, self.engine.rng)
            x = max(2, (w - display_width(shown)) // 2)
            attr = color(C_BRIGHT_GREEN, curses.A_BOLD) if idx < 4 else color(C_PHOSPHOR)
            safe_addstr(win, top + idx, x, shown, attr)

        sub_x = max(2, (w - display_width(TITLE_SUBTITLE)) // 2)
        safe_addstr(win, top + len(TITLE_LOGO) + 1, sub_x, TITLE_SUBTITLE, color(C_CYAN))

        # Meta horror status line
        unlocked = len(self.engine.unlocked_endings)
        if "reconcile" in self.engine.unlocked_endings:
            status_line = f"[ 信号已归零 // 欢迎回来, {self.engine.operator_name} // 已解锁结局 {unlocked}/4 ]"
            s_attr = color(C_BRIGHT_GREEN)
        elif "evac" in self.engine.unlocked_endings:
            status_line = f"[ OBSERVATION_CYCLE: 08 // {self.engine.operator_name} // 它还在等你 // 结局 {unlocked}/4 ]"
            s_attr = color(C_DANGER)
        else:
            status_line = f"[ 检测到未闭环值班记录: {self.engine.operator_name} // 已解锁结局 {unlocked}/4 ]"
            s_attr = color(C_AMBER)
        safe_addstr(win, top + len(TITLE_LOGO) + 3, max(2, (w - display_width(status_line)) // 2), status_line, s_attr)

        # Menu options
        opts = self._title_options()
        self.title_cursor = min(self.title_cursor, len(opts) - 1)
        menu_y = top + len(TITLE_LOGO) + 6
        box_w = 42
        box_x = max(2, (w - box_w) // 2)
        draw_box(win, menu_y - 1, box_x, len(opts) + 2, box_w, border_attr=color(C_DIM))
        for idx, (_, label) in enumerate(opts):
            is_sel = idx == self.title_cursor
            prefix = " > " if is_sel else "   "
            row_text = pad_width(prefix + label, box_w - 2)
            attr = color(C_INVERT, curses.A_BOLD) if is_sel else color(C_DEFAULT)
            safe_addstr(win, menu_y + idx, box_x + 1, row_text, attr)

        # Subtle flavor & controls footer
        note = "纯字符心理恐怖解谜 · 全程静音无突袭音效 · 上下键选择 / 回车确认"
        safe_addstr(win, h - 3, max(2, (w - display_width(note)) // 2), note, color(C_DIM))
        wave, bpm = build_ecg_line(26, self.engine.tick, 0.15)
        ecg_str = f"ECG {wave} {bpm:3d} BPM"
        safe_addstr(win, h - 2, max(2, (w - display_width(ecg_str)) // 2), ecg_str, color(C_PHOSPHOR))

    def _handle_title_input(self, key: int) -> None:
        if key == -1:
            return
        opts = self._title_options()
        if key in (curses.KEY_UP, ord("w"), ord("W")):
            self.title_cursor = (self.title_cursor - 1) % len(opts)
        elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
            self.title_cursor = (self.title_cursor + 1) % len(opts)
        elif key in (10, 13, curses.KEY_ENTER, ord(" ")):
            action = opts[self.title_cursor][0]
            if action == "new":
                self.engine.reset()
                if self.skip_intro:
                    self.screen_mode = "play"
                else:
                    self.intro_step = 0
                    self.screen_mode = "intro"
            elif action == "load":
                ok, _ = self.engine.load_game()
                if ok:
                    self.screen_mode = "play"
            elif action == "quit":
                self.running = False
        elif key in (ord("q"), ord("Q")):
            self.running = False

    # ------------------------------------------------------------------
    # Boot Intro Sequence
    # ------------------------------------------------------------------
    def _render_intro(self, win: curses.window, h: int, w: int) -> None:
        self.intro_step += 1
        draw_box(
            win,
            1,
            2,
            h - 2,
            w - 4,
            title="BOOT // SECTOR_00",
            border_attr=color(C_PHOSPHOR),
            title_attr=color(C_BRIGHT_GREEN, curses.A_BOLD),
        )
        lines = [ln.format(operator=self.engine.operator_name) for ln in INTRO_LINES]
        shown_count = min(len(lines), 1 + self.intro_step // 4)
        y = 4
        for idx in range(shown_count):
            ln = lines[idx]
            attr = color(C_BRIGHT_GREEN) if ln.startswith("[") else color(C_DEFAULT)
            if "WARN" in ln:
                attr = color(C_AMBER)
            for wrapped in wrap_width(ln, w - 12):
                safe_addstr(win, y, 6, wrapped, attr)
                y += 1
            if idx == 4:
                y += 1

        prompt = (
            "按 [回车 / 空格] 睁开眼睛进入第零观测站..."
            if shown_count >= len(lines)
            else "正在载入终端记忆缓冲区...（按任意键跳过）"
        )
        safe_addstr(win, h - 3, max(4, (w - display_width(prompt)) // 2), prompt, color(C_AMBER, curses.A_BOLD))

    def _handle_intro_input(self, key: int) -> None:
        if key == -1:
            return
        if key in (10, 13, curses.KEY_ENTER, ord(" "), 27, ord("e"), ord("E")):
            self.screen_mode = "play"

    # ------------------------------------------------------------------
    # Horror Cutscenes (Brief Atmospheric ASCII Flashes)
    # ------------------------------------------------------------------
    def _start_cutscene(self, cutscene_id: str) -> None:
        self.cutscene_id = cutscene_id
        self.cutscene_ticks = 0
        self.screen_mode = "cutscene"

    def _render_cutscene(self, win: curses.window, h: int, w: int) -> None:
        self.cutscene_ticks += 1
        if self.cutscene_id == "eyes_flash":
            art = EYES_FLASH
            title = "CAM-01 // SIGNAL HIJACK"
            main_color = C_DANGER if (self.cutscene_ticks % 2 == 0) else C_FLASHLIGHT
            caption = "你猛地回头——椅子后面空无一人，只多了一排湿漉漉的脚印。"
        elif self.cutscene_id == "mirror_hand":
            art = MIRROR_HAND_ART
            title = "MIRROR_CHAMBER // DESYNC"
            main_color = C_CYAN if self.cutscene_ticks % 3 != 0 else C_DANGER
            caption = "玻璃内侧浮现出一行微弱的磷光字：「你忘了带走我。」（校验码：9K）"
        else:
            art = ECHO_ENCOUNTER_ART
            title = "ECHO CONTACT // SANITY DROP"
            main_color = C_DANGER
            caption = "冰冷的噪点穿过你的视野，你踉跄着退回了零号值班室..."

        draw_box(win, 1, 2, h - 2, w - 4, title=title, border_attr=color(C_DANGER), title_attr=color(C_DANGER, curses.A_BOLD), double=True)
        top = max(3, (h - len(art) - 5) // 2)
        for i, row in enumerate(art):
            shown = glitch_string(row, 0.14 if self.cutscene_ticks < 6 else 0.03, self.engine.rng)
            x = max(4, (w - display_width(shown)) // 2)
            safe_addstr(win, top + i, x, shown, color(main_color, curses.A_BOLD))

        cap_y = min(h - 5, top + len(art) + 1)
        safe_addstr(win, cap_y, max(4, (w - display_width(caption)) // 2), caption, color(C_AMBER, curses.A_BOLD))
        if self.cutscene_ticks >= 5:
            hint = "按 [空格 / 回车] 继续"
            safe_addstr(win, h - 3, max(4, (w - display_width(hint)) // 2), hint, color(C_DIM))

    def _handle_cutscene_input(self, key: int) -> None:
        if key == -1:
            return
        if self.cutscene_ticks >= 3 and key in (10, 13, curses.KEY_ENTER, ord(" "), 27, ord("e"), ord("E")):
            self.cutscene_id = None
            self.screen_mode = "play"

    # ------------------------------------------------------------------
    # Main Gameplay Layout (Map + Right HUD + Bottom Log)
    # ------------------------------------------------------------------
    def _render_play(self, win: curses.window, h: int, w: int) -> None:
        eng = self.engine
        room = eng.room

        # Top header strip
        header_left = f" {__title__} // {room.name} ({room.subtitle}) "
        header_right = f" 操作员:{eng.operator_name} | 步数:{eng.steps_taken} "
        gap = max(1, w - display_width(header_left) - display_width(header_right) - 1)
        safe_addstr(win, 0, 0, header_left, color(C_BRIGHT_GREEN, curses.A_BOLD))
        safe_addstr(win, 0, display_width(header_left), "─" * gap, color(C_DIM))
        safe_addstr(win, 0, display_width(header_left) + gap, header_right, color(C_PHOSPHOR))

        # Geometry
        map_box_w = ROOM_W * 2 + 2  # 64 cols
        map_box_h = ROOM_H + 2      # 17 rows
        hud_x = map_box_w + 1
        hud_w = max(22, w - hud_x)
        log_y = 1 + map_box_h
        log_h = max(6, h - log_y - 1)

        # Draw Map Box
        border_col = C_DANGER if eng.glitch_ticks > 0 and eng.tick % 2 == 0 else C_PHOSPHOR
        map_title = f"{room.name}"
        if eng.room_id == "mirror_hall" and not eng.flags.get("mirror_solved"):
            map_title += " [同步机关: 左(4,10) 右(24,7)]"
        draw_box(
            win,
            1,
            0,
            map_box_h,
            map_box_w,
            title=map_title,
            border_attr=color(border_col),
            title_attr=color(C_BRIGHT_GREEN, curses.A_BOLD),
        )
        self._render_map_cells(win, 2, 1)

        # Draw Right HUD Box
        draw_box(
            win,
            1,
            hud_x,
            map_box_h,
            hud_w,
            title="生命体征与装备",
            border_attr=color(C_PHOSPHOR),
            title_attr=color(C_CYAN, curses.A_BOLD),
        )
        self._render_hud(win, 2, hud_x + 2, map_box_h - 2, hud_w - 4)

        # Draw Bottom Log Box
        draw_box(
            win,
            log_y,
            0,
            log_h,
            w,
            title="终端观测记录",
            border_attr=color(C_DIM),
            title_attr=color(C_PHOSPHOR),
        )
        self._render_logs(win, log_y + 1, 2, log_h - 2, w - 4)

        # Bottom-most quick action bar
        nearby = eng.find_interactable_object()
        if nearby is not None:
            action_hint = f" [E] 调查: {nearby.name} "
            a_col = C_AMBER
        else:
            fx, fy = eng.px + eng.facing[0], eng.py + eng.facing[1]
            door = room.door_at(fx, fy)
            if door is not None:
                action_hint = f" [E] 门: {door.label} "
                a_col = C_CYAN
            else:
                action_hint = " [WASD]移动 [E]调查 [F]手电 [Space]屏息 [I]物品 [L]笔记 [M]地图 [H]提示 [Shift+S]存档 [Q]菜单 "
                a_col = C_DIM
        safe_addstr(win, h - 1, 0, pad_width(action_hint, w - 1), color(a_col, curses.A_BOLD if nearby else 0))

    def _render_map_cells(self, win: curses.window, oy: int, ox: int) -> None:
        eng = self.engine
        room = eng.room
        vis = eng.visibility
        explored = eng.explored_tiles[eng.room_id]

        for y in range(ROOM_H):
            for x in range(ROOM_W):
                sx = ox + x * 2
                sy = oy + y

                # Priority 1: Player
                if x == eng.px and y == eng.py:
                    glyph = "<>" if eng.is_player_hidden() else "@@"
                    attr = color(C_CYAN, curses.A_BOLD) if eng.is_player_hidden() else color(C_BRIGHT_GREEN, curses.A_BOLD)
                    safe_addstr(win, sy, sx, glyph, attr)
                    continue

                # Priority 2: Echo Stalker (eerie visibility even in dimness)
                if eng.echo.active and eng.echo.room_id == eng.room_id and x == eng.echo.x and y == eng.echo.y:
                    v = vis.get((x, y), 0.0)
                    dist = abs(x - eng.px) + abs(y - eng.py)
                    if v > 0.15 or (eng.light_mode == "off" and dist <= 8):
                        eg = "EE" if eng.tick % 4 != 0 else "▓█"
                        safe_addstr(win, sy, sx, eg, color(C_DANGER, curses.A_BOLD))
                        continue

                # Priority 3: Mirror Twin in Mirror Hall (always visible through glass!)
                if eng.room_id == "mirror_hall" and x == eng.mirror_tx and y == eng.mirror_ty:
                    solved = bool(eng.flags.get("mirror_solved"))
                    tg = "EE" if solved else "&&"
                    t_attr = color(C_DANGER, curses.A_BOLD) if solved else color(C_CYAN, curses.A_BOLD)
                    safe_addstr(win, sy, sx, tg, t_attr)
                    continue

                v = vis.get((x, y), 0.0)
                tile = room.tile_at(x, y)

                # In Mirror Hall, let the right chamber be dimly visible across the glass so puzzle is readable!
                if eng.room_id == "mirror_hall" and x >= 15 and v < 0.35:
                    v = 0.35

                # Dark-only phosphor clues glow faintly across the whole room when flashlight is OFF!
                obj = room.object_at(x, y)
                if obj is not None and eng.object_visible(obj):
                    if obj.visibility == "dark_only" and eng.light_mode == "off":
                        v = max(v, 0.70)
                    elif obj.visibility == "uv_only" and eng.light_mode == "uv" and v > 0.12:
                        v = max(v, 0.80)

                # Glitch sprinkle during horror spikes
                if eng.glitch_ticks > 0 and eng.rng.random() < 0.035:
                    gch = eng.rng.choice(["▓░", "??", "//", "07", "!!"])
                    safe_addstr(win, sy, sx, gch, color(C_DANGER if eng.rng.random() < 0.5 else C_DIM))
                    continue

                if v <= 0.0:
                    # Fog of war: show explored static architecture dimly
                    if (x, y) in explored:
                        if tile in ("#", "S"):
                            safe_addstr(win, sy, sx, "░░", color(C_SHADOW))
                        elif tile == "G":
                            safe_addstr(win, sy, sx, "│ ", color(C_SHADOW))
                        elif tile == "D":
                            safe_addstr(win, sy, sx, "==", color(C_SHADOW))
                        elif tile == "=":
                            safe_addstr(win, sy, sx, "──", color(C_SHADOW))
                        elif tile == "H":
                            safe_addstr(win, sy, sx, "[]", color(C_SHADOW))
                    continue

                # Visible interactable object
                if obj is not None and eng.object_visible(obj):
                    role_map = {
                        "green": C_BRIGHT_GREEN,
                        "amber": C_AMBER,
                        "cyan": C_CYAN,
                        "glow": C_GLOW,
                        "uv": C_UV,
                        "danger": C_DANGER,
                    }
                    o_col = role_map.get(obj.color_role, C_AMBER)
                    blink = curses.A_BOLD if (eng.tick // 3) % 2 == 0 or obj.visibility == "always" else 0
                    safe_addstr(win, sy, sx, obj.glyph, color(o_col, blink))
                    continue

                # Visible doors
                door = room.door_at(x, y)
                if door is not None:
                    unlocked, _ = eng.door_is_unlocked(door)
                    d_glyph = "╬╬" if unlocked else "XX"
                    d_col = C_BRIGHT_GREEN if unlocked else C_DANGER
                    safe_addstr(win, sy, sx, d_glyph, color(d_col, curses.A_BOLD))
                    continue

                # Standard tiles shaded by light mode & intensity
                if tile == "#":
                    if eng.light_mode == "uv":
                        safe_addstr(win, sy, sx, "▓▓" if v > 0.5 else "▒▒", color(C_UV))
                    elif v > 0.65 and eng.light_mode == "white":
                        safe_addstr(win, sy, sx, "██", color(C_FLASHLIGHT))
                    elif v > 0.35:
                        safe_addstr(win, sy, sx, "▓▓", color(C_DEFAULT))
                    else:
                        safe_addstr(win, sy, sx, "▒▒", color(C_DIM))
                elif tile == "S":
                    safe_addstr(win, sy, sx, "▓▒", color(C_AMBER if v > 0.5 else C_DIM))
                elif tile == "=":
                    safe_addstr(win, sy, sx, "══", color(C_PHOSPHOR if v > 0.45 else C_DIM))
                elif tile == "G":
                    safe_addstr(win, sy, sx, "║ ", color(C_CYAN, curses.A_BOLD))
                elif tile == "H":
                    safe_addstr(win, sy, sx, "[H", color(C_CYAN))
                elif tile == "P":
                    # Mirror hall pressure plates!
                    lit = (x == eng.px and y == eng.py) or (
                        eng.room_id == "mirror_hall" and x == eng.mirror_tx and y == eng.mirror_ty
                    )
                    if eng.flags.get("mirror_solved"):
                        lit = True
                    pg = "██" if lit else "[]"
                    pc = C_BRIGHT_GREEN if lit else C_AMBER
                    safe_addstr(win, sy, sx, pg, color(pc, curses.A_BOLD))
                elif tile == "U":
                    if eng.light_mode == "uv":
                        safe_addstr(win, sy, sx, "::", color(C_UV, curses.A_BOLD))
                    else:
                        safe_addstr(win, sy, sx, "· " if v > 0.55 else "  ", color(C_DIM))
                else:
                    # Floor
                    if eng.light_mode == "white" and v > 0.60:
                        safe_addstr(win, sy, sx, "· ", color(C_DIM))
                    elif eng.light_mode == "uv" and v > 0.45:
                        safe_addstr(win, sy, sx, ". ", color(C_UV))
                    else:
                        safe_addstr(win, sy, sx, "  ", color(C_DIM))

    def _render_hud(self, win: curses.window, y: int, x: int, h: int, w: int) -> None:
        eng = self.engine
        bar_w = max(8, w - 12)

        # Sanity
        san_col = C_BRIGHT_GREEN if eng.sanity >= 60 else (C_AMBER if eng.sanity >= 30 else C_DANGER)
        safe_addstr(win, y, x, f"理智 {int(eng.sanity):3d}% {render_bar(eng.sanity, 100.0, bar_w)}", color(san_col, curses.A_BOLD), max_w=w)

        # Battery
        bat_col = C_CYAN if eng.battery >= 40 else (C_AMBER if eng.battery >= 15 else C_DANGER)
        safe_addstr(win, y + 1, x, f"电量 {int(eng.battery):3d}% {render_bar(eng.battery, eng.max_battery, bar_w)}", color(bat_col), max_w=w)

        # Light mode
        mode_map = {
            "white": ("白光照明 [F切换]", C_FLASHLIGHT),
            "uv": ("紫外隐痕 [F切换]", C_UV),
            "off": ("熄灯暗视 [可见隐字]", C_GLOW),
        }
        m_txt, m_col = mode_map.get(eng.light_mode, ("未知", C_DEFAULT))
        safe_addstr(win, y + 3, x, f"手电: {m_txt}", color(m_col, curses.A_BOLD), max_w=w)

        # Posture / Stealth status
        if eng.is_player_hidden():
            st_txt, st_col = f"暗格隐蔽 ({int(eng.breath_stamina)}%)", C_CYAN
        elif eng.holding_breath:
            st_txt, st_col = f"屏息潜行 ({int(eng.breath_stamina)}%)", C_AMBER
        elif eng.room_id == "duty_room":
            st_txt, st_col = "应急安全区", C_PHOSPHOR
        elif eng.echo_distance() <= 9:
            st_txt, st_col = "!! 回声逼近 !!", C_DANGER
        else:
            st_txt, st_col = "正常探索", C_DEFAULT
        safe_addstr(win, y + 4, x, f"状态: {st_txt}", color(st_col, curses.A_BOLD), max_w=w)

        # Live ECG waveform
        stress = eng.current_stress()
        wave_w = max(8, w - 9)
        wave, bpm = build_ecg_line(wave_w, eng.tick, stress)
        ecg_col = C_DANGER if stress >= 0.6 else (C_AMBER if stress >= 0.35 else C_PHOSPHOR)
        safe_addstr(win, y + 6, x, f"心率 {bpm:3d} BPM", color(ecg_col, curses.A_BOLD), max_w=w)
        safe_addstr(win, y + 7, x, wave, color(ecg_col), max_w=w)

        # Progress trackers
        safe_addstr(win, y + 9, x, f"记忆残片: {len(eng.memories)} / 4", color(C_GLOW if len(eng.memories) == 4 else C_DEFAULT), max_w=w)
        codes = [
            "E0" if eng.flags.get("code_p1") else "--",
            "7X" if eng.flags.get("code_p2") else "--",
            "9K" if eng.flags.get("code_p3") else "--",
        ]
        safe_addstr(win, y + 10, x, f"核心校验: {'-'.join(codes)}", color(C_CYAN), max_w=w)

        # Key summary
        safe_addstr(win, y + 12, x, "── 常用操作 ──", color(C_DIM), max_w=w)
        safe_addstr(win, y + 13, x, "E 调查  F 切光  Space 屏息", color(C_DIM), max_w=w)
        safe_addstr(win, y + 14, x, "I 背包  L 笔记  M 地图  H 提示", color(C_DIM), max_w=w)

    def _render_logs(self, win: curses.window, y: int, x: int, h: int, w: int) -> None:
        wrapped_rows: List[Tuple[str, int]] = []
        kind_colors = {
            "normal": C_DEFAULT,
            "clue": C_CYAN,
            "horror": C_DANGER,
            "system": C_PHOSPHOR,
            "success": C_BRIGHT_GREEN,
        }
        for entry in self.engine.logs[-24:]:
            c = kind_colors.get(entry.kind, C_DEFAULT)
            prefix = "> "
            for idx, ln in enumerate(wrap_width(entry.text, max(10, w - 2))):
                wrapped_rows.append(((prefix if idx == 0 else "  ") + ln, c))

        visible = wrapped_rows[-h:] if h > 0 else []
        for i, (text, c) in enumerate(visible):
            shown = text
            if self.engine.glitch_ticks > 0 and i == len(visible) - 1 and self.engine.tick % 2 == 0:
                shown = glitch_string(text, 0.12, self.engine.rng)
            safe_addstr(win, y + i, x, shown, color(c), max_w=w)

    def _handle_play_input(self, key: int) -> None:
        eng = self.engine
        if key in (curses.KEY_UP, ord("w"), ord("W")):
            eng.move_player(0, -1)
        elif key in (curses.KEY_DOWN, ord("s"), ord("S")) and key != ord("S"):
            # Lowercase 's' moves down; Shift+'S' quick-saves!
            eng.move_player(0, 1)
        elif key == ord("S"):
            eng.save_game()
        elif key in (curses.KEY_LEFT, ord("a"), ord("A")):
            eng.move_player(-1, 0)
        elif key in (curses.KEY_RIGHT, ord("d"), ord("D")):
            eng.move_player(1, 0)
        elif key in (ord("e"), ord("E"), 10, 13, curses.KEY_ENTER):
            eng.interact()
        elif key in (ord("f"), ord("F")):
            eng.cycle_flashlight()
        elif key == ord(" "):
            eng.toggle_breath()
        elif key in (ord("i"), ord("I")):
            self.modal_kind = "inventory"
            self.modal_scroll = 0
            self.screen_mode = "modal"
        elif key in (ord("l"), ord("L")):
            self.modal_kind = "notes"
            self.modal_scroll = 0
            self.screen_mode = "modal"
        elif key in (ord("m"), ord("M")):
            self.modal_kind = "map"
            self.modal_scroll = 0
            self.screen_mode = "modal"
        elif key in (ord("h"), ord("H")):
            eng.add_log(eng.get_hint(), "clue")
        elif key in (ord("r"), ord("R")) and eng.room_id == "mirror_hall":
            eng.reset_mirror_hall()
        elif key in (ord("q"), ord("Q"), 27):
            self.modal_kind = "pause"
            self.pause_cursor = 0
            self.screen_mode = "modal"

    # ------------------------------------------------------------------
    # Puzzles Overlay
    # ------------------------------------------------------------------
    def _start_puzzle(self, puzzle_id: str) -> None:
        self.screen_mode = "puzzle"
        self.breaker = None
        self.archive_safe = None
        self.cctv = None
        self.core_puzzle = None
        if puzzle_id == "breaker":
            self.breaker = BreakerPuzzle()
        elif puzzle_id == "archive_safe":
            self.archive_safe = ArchiveSafePuzzle()
        elif puzzle_id == "cctv":
            self.cctv = CctvPuzzle()
        elif puzzle_id == "core":
            self.core_puzzle = CoreMainframePuzzle()
            if self.engine.flags.get("core_unlocked"):
                self.core_puzzle.stage = "choice"
                self.core_puzzle.feedback = "零号核心已解锁。请选择最终执行协议（按 ESC 可先返回探索）。"

    def _render_puzzle_overlay(self, win: curses.window, h: int, w: int) -> None:
        if self.breaker is not None:
            self._render_breaker(win, h, w, self.breaker)
        elif self.archive_safe is not None:
            self._render_archive_safe(win, h, w, self.archive_safe)
        elif self.cctv is not None:
            self._render_cctv(win, h, w, self.cctv)
        elif self.core_puzzle is not None:
            self._render_core(win, h, w, self.core_puzzle)

    def _render_breaker(self, win: curses.window, h: int, w: int, pz: BreakerPuzzle) -> None:
        if pz.overload_flash > 0:
            pz.overload_flash -= 1
        bw, bh = min(74, w - 4), 19
        bx, by = (w - bw) // 2, (h - bh) // 2
        fill_rect(win, by, bx, bh, bw)
        b_col = C_DANGER if pz.overload_flash > 0 else C_AMBER
        draw_box(win, by, bx, bh, bw, title="地下配电室 // 主脉冲稳压配电盘", border_attr=color(b_col), title_attr=color(b_col, curses.A_BOLD), double=True)

        safe_addstr(win, by + 2, bx + 3, f"目标稳压: +12V   当前输出: {pz.current_voltage:+d}V   已闭合路数: {pz.active_count}/6 (需 >= 3)", color(C_BRIGHT_GREEN if pz.current_voltage == 12 else C_CYAN, curses.A_BOLD), max_w=bw - 6)
        safe_addstr(win, by + 3, bx + 3, "提示：关掉手电在配电室南墙能看到防短路磷光划痕。", color(C_DIM), max_w=bw - 6)

        # Draw 6 tactile switches
        start_x = bx + max(4, (bw - 6 * 10) // 2)
        for i in range(6):
            sx = start_x + i * 10
            on = pz.states[i]
            sel = i == pz.cursor
            box_attr = color(C_BRIGHT_GREEN, curses.A_BOLD) if sel else color(C_DIM)
            safe_addstr(win, by + 5, sx, "┌──────┐", box_attr)
            safe_addstr(win, by + 6, sx, f"│  {pz.labels[i]}   │", box_attr)
            v_str = f"{pz.voltages[i]:+d}V"
            safe_addstr(win, by + 7, sx, f"│ {v_str:>4} │", color(C_AMBER if on else C_DEFAULT))
            st_str = "[ ON ]" if on else "[OFF ]"
            st_col = C_BRIGHT_GREEN if on else C_DIM
            safe_addstr(win, by + 8, sx, f"│{st_str}│", color(st_col, curses.A_BOLD if on else 0))
            safe_addstr(win, by + 9, sx, "└──────┘", box_attr)
            if sel:
                safe_addstr(win, by + 10, sx + 2, "^^^^", color(C_BRIGHT_GREEN, curses.A_BOLD))

        # Voltage meter bar
        meter_w = bw - 14
        clamped = max(0, min(24, pz.current_voltage + 6))
        safe_addstr(win, by + 12, bx + 3, f"母线表 [{render_bar(clamped, 24, meter_w)}]", color(C_AMBER))

        for idx, ln in enumerate(wrap_width(pz.feedback, bw - 6)[:2]):
            f_col = C_BRIGHT_GREEN if pz.solved else (C_DANGER if "短路" in pz.feedback or "偏差" in pz.feedback or "不足" in pz.feedback or "未通" in pz.feedback else C_DEFAULT)
            safe_addstr(win, by + 14 + idx, bx + 3, ln, color(f_col, curses.A_BOLD))

        safe_addstr(win, by + bh - 2, bx + 3, "[左右/AD]选择开关  [空格]拨动开关  [回车]合闸通电  [ESC]离开", color(C_DIM), max_w=bw - 6)

    def _render_archive_safe(self, win: curses.window, h: int, w: int, pz: ArchiveSafePuzzle) -> None:
        bw, bh = min(68, w - 4), 17
        bx, by = (w - bw) // 2, (h - bh) // 2
        fill_rect(win, by, bx, bh, bw)
        draw_box(win, by, bx, bh, bw, title="旧档案室 // 四位转轮密码档案柜", border_attr=color(C_AMBER), title_attr=color(C_AMBER, curses.A_BOLD), double=True)

        safe_addstr(win, by + 2, bx + 3, "按墙面方位顺序输入密码：北 -> 东 -> 南 -> 西", color(C_CYAN), max_w=bw - 6)
        dirs = ("北(N)", "东(E)", "南(S)", "西(W)")
        start_x = bx + max(4, (bw - 4 * 12) // 2)
        for i in range(4):
            dx = start_x + i * 12
            sel = i == pz.cursor
            attr = color(C_BRIGHT_GREEN, curses.A_BOLD) if sel else color(C_DEFAULT)
            safe_addstr(win, by + 4, dx + 2, dirs[i], color(C_AMBER if sel else C_DIM))
            safe_addstr(win, by + 5, dx, "  ┌─────┐ ", attr)
            safe_addstr(win, by + 6, dx, f"  │  {pz.digits[i]}  │ ", color(C_INVERT, curses.A_BOLD) if sel else attr)
            safe_addstr(win, by + 7, dx, "  └─────┘ ", attr)
            if sel:
                safe_addstr(win, by + 8, dx + 3, "▲ / ▼", color(C_BRIGHT_GREEN))

        safe_addstr(win, by + 10, bx + 3, f"当前四位校验和: {sum(pz.digits)}", color(C_PHOSPHOR))
        for idx, ln in enumerate(wrap_width(pz.feedback, bw - 6)[:2]):
            f_col = C_BRIGHT_GREEN if pz.solved else (C_DANGER if "卡滞" in pz.feedback or "未解锁" in pz.feedback else C_DEFAULT)
            safe_addstr(win, by + 12 + idx, bx + 3, ln, color(f_col, curses.A_BOLD))
        safe_addstr(win, by + bh - 2, bx + 3, "[左右]切位  [上下/0-9]改数字  [回车]尝试开锁  [ESC]离开", color(C_DIM), max_w=bw - 6)

    def _render_cctv(self, win: curses.window, h: int, w: int, pz: CctvPuzzle) -> None:
        bw, bh = min(82, w - 2), min(23, h - 2)
        bx, by = (w - bw) // 2, (h - bh) // 2
        fill_rect(win, by, bx, bh, bw)
        draw_box(win, by, bx, bh, bw, title="闭路监控室 // 4-CH CRT 异常信号定位", border_attr=color(C_PHOSPHOR), title_attr=color(C_BRIGHT_GREEN, curses.A_BOLD), double=True)

        # Left side: live selected camera feed (34x10)
        pulse = (self.engine.tick // 6) % 3 == 0
        feed = render_cctv_feed(pz.selected_cam, self.engine.tick, anomaly_pulse=pulse)
        cam_names = {1: "CAM-01 监控室", 2: "CAM-02 主走廊", 3: "CAM-03 旧档案室", 4: "CAM-04 [未登记]"}
        ts = pz.timestamp_for(pz.selected_cam, self.engine.tick)
        head_col = C_DANGER if pz.selected_cam == 4 else C_BRIGHT_GREEN
        safe_addstr(win, by + 2, bx + 3, f"● REC  {cam_names[pz.selected_cam]}   TIME {ts}", color(head_col, curses.A_BOLD))
        for i, row in enumerate(feed):
            r_col = C_DANGER if (pz.selected_cam == 4 and i in (1, 7, 8)) else (C_AMBER if (pz.selected_cam == 1 and pulse and i == 3) else C_PHOSPHOR)
            safe_addstr(win, by + 3 + i, bx + 3, row, color(r_col))

        # Right side: 4-channel status table + frequency tuner
        rx = bx + 40
        rw = bw - 42
        safe_addstr(win, by + 2, rx, "── 4 路实时时间码监控 ──", color(C_CYAN, curses.A_BOLD), max_w=rw)
        for cid in range(1, 5):
            cts = pz.timestamp_for(cid, self.engine.tick)
            sel = cid == pz.selected_cam
            marker = ">" if sel else " "
            line = f"{marker}[{cid}] {cam_names[cid]}  {cts}"
            c_attr = color(C_INVERT, curses.A_BOLD) if sel else color(C_DANGER if cid == 4 else C_DEFAULT)
            safe_addstr(win, by + 3 + cid, rx, pad_width(line, rw), c_attr, max_w=rw)

        safe_addstr(win, by + 9, rx, "── 异常谐振频点校准 ──", color(C_AMBER, curses.A_BOLD), max_w=rw)
        freq_col = C_BRIGHT_GREEN if (pz.selected_cam == 4 and pz.freq == 307) else C_AMBER
        safe_addstr(win, by + 10, rx, f"目标频道: CAM-0{pz.selected_cam}   频点: [ {pz.freq:03d} MHz ]", color(freq_col, curses.A_BOLD), max_w=rw)
        # Signal stability bar based on closeness to 307 when on CAM-04
        closeness = max(0.0, 1.0 - abs(pz.freq - 307) / 40.0) if pz.selected_cam == 4 else 0.12
        safe_addstr(win, by + 11, rx, f"谐振度: {render_bar(closeness, 1.0, max(10, rw - 10))}", color(C_CYAN), max_w=rw)
        safe_addstr(win, by + 12, rx, "提示: 找出时间倒流的画面并对齐频点", color(C_DIM), max_w=rw)

        for idx, ln in enumerate(wrap_width(pz.feedback, bw - 6)[:2]):
            f_col = C_BRIGHT_GREEN if pz.solved else (C_DANGER if "无效" in pz.feedback or "失锁" in pz.feedback else C_DEFAULT)
            safe_addstr(win, by + 15 + idx, bx + 3, ln, color(f_col, curses.A_BOLD))
        safe_addstr(win, by + bh - 2, bx + 3, "[1-4/上下]切频道  [左右]精调频点  [[ / ]]粗调±10  [回车]锁定  [ESC]离开", color(C_DIM), max_w=bw - 6)

    def _render_core(self, win: curses.window, h: int, w: int, pz: CoreMainframePuzzle) -> None:
        bw, bh = min(78, w - 4), min(22, h - 2)
        bx, by = (w - bw) // 2, (h - bh) // 2
        fill_rect(win, by, bx, bh, bw)
        draw_box(win, by, bx, bh, bw, title="零号核心机房 // ECHO_ZERO MAINFRAME", border_attr=color(C_CYAN), title_attr=color(C_BRIGHT_GREEN, curses.A_BOLD), double=True)

        for idx, line in enumerate(MAINFRAME_BANNER):
            safe_addstr(win, by + 1 + idx, bx + max(2, (bw - display_width(line)) // 2), line, color(C_PHOSPHOR))

        cy = by + 7
        if pz.stage == "auth":
            safe_addstr(win, cy, bx + 4, "阶段一：身份校验 —— 输入 6 位核心校验码", color(C_AMBER, curses.A_BOLD))
            shown_code = pz.code_input.ljust(6, "_")
            spaced = "  ".join(shown_code)
            safe_addstr(win, cy + 2, bx + 4, f"校验码输入:   [  {spaced}  ]", color(C_BRIGHT_GREEN, curses.A_BOLD))
            hints = [
                f"第1段(配电室): {'E0' if self.engine.flags.get('code_p1') else '未记录'}",
                f"第2段(档案室): {'7X' if self.engine.flags.get('code_p2') else '未记录'}",
                f"第3段(观测镜厅): {'9K' if self.engine.flags.get('code_p3') else '未记录'}",
            ]
            safe_addstr(win, cy + 4, bx + 4, " | ".join(hints), color(C_CYAN), max_w=bw - 8)
            footer = "[键盘输入字母/数字]  [退格]删除  [回车]验证  [ESC]返回"
        elif pz.stage == "phase":
            safe_addstr(win, cy, bx + 4, "阶段二：脑波残响相位同步 —— 对齐全部 3 条信号波", color(C_AMBER, curses.A_BOLD))
            wave_w = min(38, bw - 28)
            for i in range(3):
                sel = i == pz.channel_cursor
                locked = pz.channel_locked(i)
                ref_w, cur_w = sine_wave_preview(wave_w, pz.phases[i] * 0.785, pz.target_phases[i] * 0.785)
                tag = "[LOCKED]" if locked else f"[相位 {pz.phases[i]}/7]"
                row_y = cy + 2 + i * 2
                prefix = ">" if sel else " "
                safe_addstr(win, row_y, bx + 4, f"{prefix}CH-{chr(65+i)} 参考: {ref_w} {tag}", color(C_BRIGHT_GREEN if locked else (C_CYAN if sel else C_DIM)))
                safe_addstr(win, row_y + 1, bx + 4, f"       当前: {cur_w}", color(C_BRIGHT_GREEN if locked else (C_AMBER if sel else C_DEFAULT)))
            footer = "[上下]选通道  [左右]移相位  [回车]确认解封核心  [ESC]返回"
        else:
            # Stage 3: Final Truth & 3 Endings Choice
            safe_addstr(win, cy, bx + 4, f"[真相解封] 01~06 号值班员全都是你在不同轮回里的残影 ({self.engine.operator_name})。", color(C_DANGER, curses.A_BOLD), max_w=bw - 8)
            safe_addstr(win, cy + 1, bx + 4, "身后门口，那个『回声』停住了脚步，安静地等待你的最后一条指令。", color(C_DEFAULT), max_w=bw - 8)
            ok_rec, _ = self.engine.can_reconcile()
            choices = [
                ("1. OVERRIDE_EVAC  — 强开紧急逃生井，甩开一切独自逃离地下四层", C_AMBER),
                ("2. PURGE_CORE     — 过载焚毁零号核心，彻底终结观测站的一切信号", C_DANGER),
                (
                    f"3. RECONCILE      — 关掉强光，收回回声 [记忆 {len(self.engine.memories)}/4 | 手电:{'已关' if self.engine.light_mode == 'off' else '未关'}]",
                    C_BRIGHT_GREEN if ok_rec else C_DIM,
                ),
            ]
            for i, (label, col) in enumerate(choices):
                sel = i == pz.choice_cursor
                pref = " > " if sel else "   "
                attr = color(C_INVERT, curses.A_BOLD) if sel else color(col, curses.A_BOLD if sel else 0)
                safe_addstr(win, cy + 3 + i, bx + 4, pad_width(pref + label, bw - 8), attr, max_w=bw - 8)
            footer = "[上下]选择协议  [回车]执行最终指令  [ESC]暂缓并返回探索"

        for idx, ln in enumerate(wrap_width(pz.feedback, bw - 8)[:2]):
            safe_addstr(win, by + bh - 4 + idx, bx + 4, ln, color(C_AMBER if "不足" in pz.feedback or "排斥" in pz.feedback or "拒绝" in pz.feedback else C_PHOSPHOR, curses.A_BOLD))
        safe_addstr(win, by + bh - 2, bx + 4, footer, color(C_DIM), max_w=bw - 8)

    def _handle_puzzle_input(self, key: int) -> None:
        if key == 27:  # ESC closes puzzle modal
            self.screen_mode = "play"
            return

        if self.breaker is not None:
            pz = self.breaker
            if key in (curses.KEY_LEFT, ord("a"), ord("A")):
                pz.move(-1)
            elif key in (curses.KEY_RIGHT, ord("d"), ord("D")):
                pz.move(1)
            elif key == ord(" "):
                pz.toggle()
            elif ord("1") <= key <= ord("6"):
                pz.cursor = key - ord("1")
                pz.toggle()
            elif key in (10, 13, curses.KEY_ENTER):
                ok, _ = pz.submit()
                if ok:
                    self.engine.on_breaker_solved()
                    self.screen_mode = "play"
            return

        if self.archive_safe is not None:
            pz = self.archive_safe
            if key in (curses.KEY_LEFT, ord("a"), ord("A")):
                pz.move(-1)
            elif key in (curses.KEY_RIGHT, ord("d"), ord("D")):
                pz.move(1)
            elif key in (curses.KEY_UP, ord("w"), ord("W")):
                pz.spin(1)
            elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
                pz.spin(-1)
            elif ord("0") <= key <= ord("9"):
                pz.set_digit(key - ord("0"))
            elif key in (10, 13, curses.KEY_ENTER):
                ok, _ = pz.submit()
                if ok:
                    self.engine.on_archive_safe_solved()
                    self.screen_mode = "play"
            return

        if self.cctv is not None:
            pz = self.cctv
            if ord("1") <= key <= ord("4"):
                pz.select_cam(key - ord("0"))
            elif key in (curses.KEY_UP, ord("w"), ord("W")):
                pz.select_cam(4 if pz.selected_cam == 1 else pz.selected_cam - 1)
            elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
                pz.select_cam(1 if pz.selected_cam == 4 else pz.selected_cam + 1)
            elif key in (curses.KEY_LEFT, ord("a"), ord("A"), ord("-")):
                pz.adjust_freq(-1)
            elif key in (curses.KEY_RIGHT, ord("d"), ord("D"), ord("+"), ord("=")):
                pz.adjust_freq(1)
            elif key == ord("["):
                pz.adjust_freq(-10)
            elif key == ord("]"):
                pz.adjust_freq(10)
            elif key in (10, 13, curses.KEY_ENTER):
                ok, _ = pz.submit()
                if ok:
                    self.engine.on_cctv_solved()
                    self.screen_mode = "play"
            return

        if self.core_puzzle is not None:
            pz = self.core_puzzle
            if pz.stage == "auth":
                if key in (curses.KEY_BACKSPACE, 127, 8):
                    pz.backspace_code()
                elif key in (10, 13, curses.KEY_ENTER):
                    pz.submit_code()
                elif 32 <= key <= 126:
                    pz.type_code_char(chr(key))
            elif pz.stage == "phase":
                if key in (curses.KEY_UP, ord("w"), ord("W")):
                    pz.move_channel(-1)
                elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
                    pz.move_channel(1)
                elif key in (curses.KEY_LEFT, ord("a"), ord("A")):
                    pz.shift_phase(-1)
                elif key in (curses.KEY_RIGHT, ord("d"), ord("D")):
                    pz.shift_phase(1)
                elif key in (10, 13, curses.KEY_ENTER):
                    ok, _ = pz.submit_phases()
                    if ok:
                        self.engine.on_core_unlocked()
            else:
                if key in (curses.KEY_UP, ord("w"), ord("W")):
                    pz.move_choice(-1)
                elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
                    pz.move_choice(1)
                elif key in (ord("1"), ord("2"), ord("3")):
                    pz.choice_cursor = key - ord("1")
                elif key in (10, 13, curses.KEY_ENTER):
                    mapping = ["evac", "purge", "reconcile"]
                    chosen = mapping[pz.choice_cursor]
                    ok, msg = self.engine.choose_ending(chosen)
                    if ok:
                        self.screen_mode = "ending"
                    else:
                        pz.feedback = msg

    # ------------------------------------------------------------------
    # Modals: Inventory, Notes, Map, Pause
    # ------------------------------------------------------------------
    def _render_modal_overlay(self, win: curses.window, h: int, w: int) -> None:
        bw, bh = min(74, w - 4), min(20, h - 4)
        bx, by = (w - bw) // 2, (h - bh) // 2
        fill_rect(win, by, bx, bh, bw)

        if self.modal_kind == "inventory":
            draw_box(win, by, bx, bh, bw, title="随身物品 [I]", border_attr=color(C_CYAN), title_attr=color(C_CYAN, curses.A_BOLD), double=True)
            lines: List[Tuple[str, int]] = []
            for iid in self.engine.inventory:
                name, desc = ITEMS.get(iid, (iid, ""))
                lines.append((f"◆ {name}", C_BRIGHT_GREEN))
                for ln in wrap_width(desc, bw - 8):
                    lines.append(("   " + ln, C_DEFAULT))
                lines.append(("", C_DIM))
            self._draw_scrolled(win, by + 2, bx + 3, bh - 4, bw - 6, lines)
            safe_addstr(win, by + bh - 2, bx + 3, "[上下]滚动  [I / ESC / 回车]关闭", color(C_DIM))

        elif self.modal_kind == "notes":
            draw_box(win, by, bx, bh, bw, title=f"观测笔记与记忆残片 ({len(self.engine.memories)}/4) [L]", border_attr=color(C_GLOW), title_attr=color(C_GLOW, curses.A_BOLD), double=True)
            lines = []
            if not self.engine.notes:
                lines.append(("还没有记录任何线索。多调查桌面、终端与关灯后的墙面吧。", C_DIM))
            else:
                for n in self.engine.notes:
                    lines.append((f"■ {n.title}", C_AMBER if "校验" in n.title else C_GLOW))
                    for ln in wrap_width(n.body, bw - 8):
                        lines.append(("   " + ln, C_DEFAULT))
                    lines.append(("", C_DIM))
            self._draw_scrolled(win, by + 2, bx + 3, bh - 4, bw - 6, lines)
            safe_addstr(win, by + bh - 2, bx + 3, "[上下]滚动  [L / ESC / 回车]关闭", color(C_DIM))

        elif self.modal_kind == "map":
            draw_box(win, by, bx, bh, bw, title="地下四层 · 第零观测站结构图 [M]", border_attr=color(C_PHOSPHOR), title_attr=color(C_BRIGHT_GREEN, curses.A_BOLD), double=True)
            cur = self.engine.room_id
            vis = self.engine.visited_rooms

            def tag(rid: str, label: str) -> str:
                if rid == cur:
                    return f"[{label}@]"
                if rid in vis:
                    return f"[{label} ]"
                return "[  未知  ]"

            diagram = [
                f"                      {tag('cctv_room', '闭路监控')}",
                "                            │",
                f"   {tag('power_room', '配电室')} ──── {tag('corridor', 'B4 主走廊')} ──── {tag('archive_room', '旧档案室')}",
                "                 │                    │",
                f"           {tag('duty_room', '零号值班')}          {tag('mirror_hall', '观测镜厅')}",
                "           (安全屋)                   │",
                f"                                {tag('core_room', '核心机房')}",
            ]
            for i, row in enumerate(diagram):
                col = C_BRIGHT_GREEN if "@" in row else C_PHOSPHOR
                safe_addstr(win, by + 3 + i, bx + 4, row, color(col, curses.A_BOLD if "@" in row else 0))

            safe_addstr(win, by + 12, bx + 4, f"当前房间: {self.engine.room.name}   记忆残片: {len(self.engine.memories)}/4", color(C_CYAN))
            safe_addstr(win, by + 14, bx + 4, "提示：按 [H] 可随时获得当前阶段的直觉提示。", color(C_DIM))
            safe_addstr(win, by + bh - 2, bx + 3, "[M / ESC / 回车]关闭地图", color(C_DIM))

        elif self.modal_kind == "pause":
            pbw, pbh = 40, 11
            pbx, pby = (w - pbw) // 2, (h - pbh) // 2
            fill_rect(win, pby, pbx, pbh, pbw)
            draw_box(win, pby, pbx, pbh, pbw, title="终端暂停菜单", border_attr=color(C_AMBER), title_attr=color(C_AMBER, curses.A_BOLD), double=True)
            items = [
                "继续观测 [RESUME]",
                "立即写入磁带存档 [SAVE]",
                "返回标题画面 [TITLE]",
                "断开并退出终端 [QUIT]",
            ]
            for i, text in enumerate(items):
                sel = i == self.pause_cursor
                pref = " > " if sel else "   "
                attr = color(C_INVERT, curses.A_BOLD) if sel else color(C_DEFAULT)
                safe_addstr(win, pby + 3 + i, pbx + 2, pad_width(pref + text, pbw - 4), attr)
            safe_addstr(win, pby + pbh - 2, pbx + 3, "[上下]选择  [回车]确认  [ESC]返回", color(C_DIM))

    def _draw_scrolled(self, win: curses.window, y: int, x: int, h: int, w: int, lines: List[Tuple[str, int]]) -> None:
        max_scroll = max(0, len(lines) - h)
        self.modal_scroll = max(0, min(self.modal_scroll, max_scroll))
        for i, (text, col) in enumerate(lines[self.modal_scroll : self.modal_scroll + h]):
            safe_addstr(win, y + i, x, text, color(col), max_w=w)

    def _handle_modal_input(self, key: int) -> None:
        if self.modal_kind == "pause":
            if key in (curses.KEY_UP, ord("w"), ord("W")):
                self.pause_cursor = (self.pause_cursor - 1) % 4
            elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
                self.pause_cursor = (self.pause_cursor + 1) % 4
            elif key == 27:
                self.screen_mode = "play"
            elif key in (10, 13, curses.KEY_ENTER):
                if self.pause_cursor == 0:
                    self.screen_mode = "play"
                elif self.pause_cursor == 1:
                    self.engine.save_game()
                    self.screen_mode = "play"
                elif self.pause_cursor == 2:
                    self.screen_mode = "title"
                elif self.pause_cursor == 3:
                    self.running = False
            return

        if key in (curses.KEY_UP, ord("w"), ord("W")):
            self.modal_scroll = max(0, self.modal_scroll - 1)
        elif key in (curses.KEY_DOWN, ord("s"), ord("S")):
            self.modal_scroll += 1
        elif key in (27, 10, 13, curses.KEY_ENTER, ord("i"), ord("I"), ord("l"), ord("L"), ord("m"), ord("M"), ord("q"), ord("Q")):
            self.screen_mode = "play"

    # ------------------------------------------------------------------
    # Ending Screen
    # ------------------------------------------------------------------
    def _render_ending(self, win: curses.window, h: int, w: int) -> None:
        eid = self.engine.active_ending or "evac"
        data = ENDINGS[eid]
        art = ENDING_ART[eid]
        border_c = C_BRIGHT_GREEN if eid == "reconcile" else (C_DANGER if eid == "assimilated" else C_AMBER)

        draw_box(
            win,
            0,
            0,
            h,
            w,
            title=f"{data['code']} // {data['title']}",
            border_attr=color(border_c),
            title_attr=color(border_c, curses.A_BOLD),
            double=True,
        )

        y = 2
        for line in art:
            x = max(2, (w - display_width(line)) // 2)
            safe_addstr(win, y, x, line, color(border_c, curses.A_BOLD))
            y += 1

        sub = str(data["subtitle"])
        safe_addstr(win, y + 1, max(2, (w - display_width(sub)) // 2), sub, color(C_CYAN, curses.A_BOLD))
        y += 3

        for para in data["paragraphs"]:
            formatted = str(para).format(operator=self.engine.operator_name)
            for wrapped in wrap_width(formatted, min(74, w - 8)):
                if y < h - 4:
                    safe_addstr(win, y, max(4, (w - display_width(wrapped)) // 2), wrapped, color(C_DEFAULT))
                    y += 1

        summary = f"本次步数: {self.engine.steps_taken} | 收集记忆残片: {len(self.engine.memories)}/4 | 已解锁全部结局: {len(self.engine.unlocked_endings)}/4"
        safe_addstr(win, h - 3, max(2, (w - display_width(summary)) // 2), summary, color(C_PHOSPHOR))
        prompt = "按 [R / 回车] 返回标题画面  |  按 [Q] 退出终端"
        safe_addstr(win, h - 2, max(2, (w - display_width(prompt)) // 2), prompt, color(C_DIM))

    def _handle_ending_input(self, key: int) -> None:
        if key in (ord("r"), ord("R"), 10, 13, curses.KEY_ENTER, ord(" ")):
            self.engine.reset()
            self.screen_mode = "title"
        elif key in (ord("q"), ord("Q"), 27):
            self.running = False


def launch(base_dir: Optional[Path] = None, skip_intro: bool = False, seed: Optional[int] = None) -> None:
    os.environ.setdefault("ESCDELAY", "25")
    app = TerminalApp(base_dir=base_dir, skip_intro=skip_intro, seed=seed)
    curses.wrapper(app.run)
