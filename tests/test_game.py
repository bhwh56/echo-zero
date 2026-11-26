"""Comprehensive automated test suite for ECHO_ZERO (零号回声)."""

from __future__ import annotations

import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from echo_zero.art import render_cctv_feed
from echo_zero.display import build_ecg_line, clip_width, display_width, pad_width, wrap_width
from echo_zero.engine import GameEngine
from echo_zero.puzzles import ArchiveSafePuzzle, BreakerPuzzle, CctvPuzzle, CoreMainframePuzzle
from echo_zero.world import ROOM_H, ROOM_W, build_rooms, compute_visibility


class TestDisplayHelpers(unittest.TestCase):
    def test_cjk_width_alignment(self) -> None:
        self.assertEqual(display_width("ABC"), 3)
        self.assertEqual(display_width("零号回声"), 8)
        self.assertEqual(display_width("┌─┐"), 3)
        self.assertEqual(display_width(pad_width("零号回声", 12)), 12)
        self.assertEqual(display_width(pad_width("零号回声测试超长裁剪", 8)), 8)
        self.assertLessEqual(display_width(clip_width("中文ABC测试", 5)), 5)

    def test_wrap_width_respects_bounds(self) -> None:
        text = "你在冰冷的绿磷屏幕前醒来。走廊深处似乎有什么东西在学着你的节奏呼吸。"
        lines = wrap_width(text, 20)
        self.assertGreater(len(lines), 1)
        for ln in lines:
            self.assertLessEqual(display_width(ln), 20)

    def test_ecg_and_cctv_art_dimensions(self) -> None:
        wave, bpm = build_ecg_line(24, 5, 0.8)
        self.assertEqual(display_width(wave), 24)
        self.assertGreater(bpm, 120)
        for cam in range(1, 5):
            for tick in (0, 3, 6, 9, 12):
                lines = render_cctv_feed(cam, tick, anomaly_pulse=(tick % 2 == 0))
                self.assertEqual(len(lines), 10)
                widths = {display_width(ln) for ln in lines}
                self.assertEqual(widths, {34}, f"CAM-0{cam} tick={tick} ragged widths: {widths}")


class TestWorldTopology(unittest.TestCase):
    def test_all_doors_and_objects_valid_and_reachable(self) -> None:
        rooms = build_rooms()
        self.assertEqual(len(rooms), 7)
        for rid, room in rooms.items():
            # Verify every door points to a valid walkable landing cell in target room
            for door in room.doors:
                self.assertIn(door.target_room, rooms)
                target = rooms[door.target_room]
                landing_tile = target.tile_at(door.target_x, door.target_y)
                self.assertNotIn(landing_tile, ("#", "S", "=", "G"), f"Bad landing in {target.id}")

            # Verify every object sits inside room bounds and has at least one adjacent walkable cell (or is walkable itself)
            for obj in room.objects:
                self.assertTrue(0 < obj.x < ROOM_W - 1 and 0 < obj.y < ROOM_H - 1, f"Object {obj.id} out of bounds")
                tile = room.tile_at(obj.x, obj.y)
                if not obj.solid:
                    self.assertNotIn(tile, ("#", "S", "=", "G"), f"Non-solid object {obj.id} inside wall")
                adj_ok = any(
                    room.tile_at(obj.x + dx, obj.y + dy) not in ("#", "S", "=", "G")
                    for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))
                )
                self.assertTrue(adj_ok, f"Object {obj.id} in {rid} is unreachable!")

    def test_raycast_wall_occlusion(self) -> None:
        rooms = build_rooms()
        room = rooms["power_room"]
        # Transformer pillar sits at (14..16, 5..6)
        vis = compute_visibility(room, 10, 5, (1, 0), "white", False)
        self.assertGreater(vis.get((13, 5), 0.0), 0.3)
        # Far behind thick wall should be occluded
        self.assertEqual(vis.get((20, 5), 0.0), 0.0)


class TestPuzzlesAndMirrorBFS(unittest.TestCase):
    def test_breaker_puzzle_unique_solution(self) -> None:
        pz = BreakerPuzzle()
        # B + F triggers short circuit reset
        pz.toggle(1)  # B
        pz.toggle(5)  # F
        ok, msg = pz.submit()
        self.assertFalse(ok)
        self.assertIn("短路", msg)
        self.assertEqual(pz.active_count, 0)

        # D + B = 12 but only 2 switches -> fails
        pz.toggle(3)  # D (+5)
        pz.toggle(1)  # B (+7)
        ok, _ = pz.submit()
        self.assertFalse(ok)

        # Unique valid solution: C(-3), D(+5), E(+2), F(+8) = +12V
        pz = BreakerPuzzle()
        for idx in (2, 3, 4, 5):
            pz.toggle(idx)
        ok, _ = pz.submit()
        self.assertTrue(ok)
        self.assertTrue(pz.solved)

        # Brute-force verify uniqueness across all 64 switch states
        valid_solutions = []
        for mask in range(64):
            t = BreakerPuzzle()
            for i in range(6):
                if mask & (1 << i):
                    t.toggle(i)
            s_ok, _ = t.submit()
            if s_ok:
                valid_solutions.append([t.labels[i] for i in range(6) if mask & (1 << i)])
        self.assertEqual(valid_solutions, [["C", "D", "E", "F"]])

    def test_archive_safe_puzzle(self) -> None:
        pz = ArchiveSafePuzzle()
        for d in (1, 2, 3, 4):
            pz.set_digit(d)
        ok, msg = pz.submit()
        self.assertFalse(ok)
        self.assertIn("校验和", msg)

        for d in (7, 4, 6, 5):
            pz.set_digit(d)
        ok, _ = pz.submit()
        self.assertTrue(ok)

    def test_cctv_puzzle_reverse_clock(self) -> None:
        pz = CctvPuzzle()
        # CAM-01 ticks forward, CAM-04 ticks backward
        self.assertLess(pz.timestamp_for(1, 0), pz.timestamp_for(1, 20))
        self.assertGreater(pz.timestamp_for(4, 0), pz.timestamp_for(4, 20))

        pz.select_cam(4)
        pz.adjust_freq(7)  # 300 -> 307
        ok, _ = pz.submit()
        self.assertTrue(ok)

    def test_mirror_hall_bfs_solvable_and_replays(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            eng = GameEngine(base_dir=Path(td), seed=1)
            room = eng.rooms["mirror_hall"]
            start = (7, 1, 23, 1)
            goal = (4, 10, 24, 7)

            queue: deque[Tuple[int, int, int, int]] = deque([start])
            parent: Dict[Tuple[int, int, int, int], Optional[Tuple[Tuple[int, int, int, int], Tuple[int, int]]]] = {start: None}
            found = False

            while queue:
                px, py, tx, ty = queue.popleft()
                if (px, py, tx, ty) == goal:
                    found = True
                    break
                for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    npx, npy = px + dx, py + dy
                    if room.door_at(npx, npy) is not None:
                        continue
                    if not eng.is_passable(room, npx, npy, for_twin=False):
                        npx, npy = px, py
                    ntx, nty = tx - dx, ty + dy
                    if not eng.is_passable(room, ntx, nty, for_twin=True):
                        ntx, nty = tx, ty
                    nxt = (npx, npy, ntx, nty)
                    if nxt not in parent:
                        parent[nxt] = ((px, py, tx, ty), (dx, dy))
                        queue.append(nxt)

            self.assertTrue(found, "Mirror Hall puzzle must have a valid solution path!")

            # Reconstruct exact move sequence and replay in live engine
            moves: List[Tuple[int, int]] = []
            cur = goal
            while parent[cur] is not None:
                prev, mv = parent[cur]  # type: ignore[misc]
                moves.append(mv)
                cur = prev
            moves.reverse()
            self.assertGreater(len(moves), 8)
            self.assertLess(len(moves), 45)

            eng.flags["power_restored"] = True
            eng.flags["cctv_calibrated"] = True
            eng._enter_room("mirror_hall", 7, 1)
            for dx, dy in moves:
                eng.move_player(dx, dy)

            self.assertTrue(eng.flags["mirror_solved"])
            self.assertTrue(eng.flags["code_p3"])
            self.assertEqual(eng.pending_cutscene, "mirror_hand")
            self.assertEqual((eng.mirror_tx, eng.mirror_ty), (16, 7))


class TestEndToEndAllFourEndings(unittest.TestCase):
    def test_full_true_ending_and_save_reload_and_other_endings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            eng = GameEngine(base_dir=base, seed=7)

            # 1. Duty room: collect mem_1 in dark mode
            self.assertEqual(eng.light_mode, "white")
            eng.px, eng.py = 27, 12
            self.assertIsNone(eng.find_interactable_object())  # hidden in white light!
            eng.cycle_flashlight()  # -> off
            self.assertEqual(eng.light_mode, "off")
            eng.interact()  # collects mem_1!
            self.assertIn("mem_1", eng.memories)

            # 2. Power room: solve breaker + read nameplate (E0)
            eng.on_breaker_solved()
            eng._enter_room("power_room", 9, 1)
            eng.facing = (0, 1)
            eng.interact()  # power_nameplate -> code_p1
            self.assertTrue(eng.flags["code_p1"])

            # 3. Archive room: solve safe (7465 -> keycard + uv_filter + code_p2) + collect mem_2 under UV
            eng.on_archive_safe_solved()
            self.assertTrue(eng.has_item("uv_filter"))
            self.assertTrue(eng.has_item("cracked_keycard"))
            eng._enter_room("archive_room", 27, 13)
            eng.light_mode = "uv"
            eng.update_visibility()
            eng.interact()
            self.assertIn("mem_2", eng.memories)

            # 4. CCTV room: solve CCTV + collect mem_3 under UV
            eng.on_cctv_solved()
            self.assertTrue(eng.echo.active)
            eng._enter_room("cctv_room", 28, 1)
            eng.light_mode = "uv"
            eng.update_visibility()
            eng.interact()
            self.assertIn("mem_3", eng.memories)

            # 5. Mirror hall: solve + collect mem_4 under UV
            eng.flags["mirror_solved"] = True
            eng.flags["code_p3"] = True
            eng._enter_room("mirror_hall", 14, 12)
            eng.light_mode = "uv"
            eng.update_visibility()
            eng.interact()
            self.assertIn("mem_4", eng.memories)
            self.assertTrue(eng.has_item("intact_badge"))

            # 6. Test Save & Reload fidelity!
            ok, _ = eng.save_game()
            self.assertTrue(ok)
            eng2 = GameEngine(base_dir=base, seed=7)
            ok, _ = eng2.load_game()
            self.assertTrue(ok)
            self.assertEqual(len(eng2.memories), 4)
            self.assertTrue(eng2.flags["mirror_solved"])

            # 7. Core Mainframe Puzzle (code E07X9K + 3-channel phase alignment)
            core = CoreMainframePuzzle()
            for ch in "e07x9k":
                core.type_code_char(ch)
            ok, _ = core.submit_code()
            self.assertTrue(ok)
            self.assertEqual(core.stage, "phase")

            for i in range(3):
                core.channel_cursor = i
                while not core.channel_locked(i):
                    core.shift_phase(1)
            ok, _ = core.submit_phases()
            self.assertTrue(ok)
            self.assertEqual(core.stage, "choice")
            eng2.on_core_unlocked()

            # Reconcile requires flashlight OFF!
            eng2.light_mode = "white"
            ok, msg = eng2.choose_ending("reconcile")
            self.assertFalse(ok)
            self.assertIn("强光", msg)

            # Turn flashlight OFF -> True Ending C succeeds!
            eng2.light_mode = "off"
            ok, eid = eng2.choose_ending("reconcile")
            self.assertTrue(ok)
            self.assertEqual(eid, "reconcile")

            # Also test Endings A, B, and D (Sanity Zero)
            eng2.reset()
            ok, _ = eng2.choose_ending("evac")
            self.assertTrue(ok)
            eng2.reset()
            ok, _ = eng2.choose_ending("purge")
            self.assertTrue(ok)
            eng2.reset()
            eng2.room_id = "corridor"
            eng2.sanity = 0.05
            eng2.light_mode = "off"
            eng2.step_tick()
            self.assertEqual(eng2.active_ending, "assimilated")
            self.assertEqual(eng2.unlocked_endings, {"evac", "purge", "reconcile", "assimilated"})


class TestPtyTerminalSmoke(unittest.TestCase):
    def test_curses_renders_cleanly_in_real_pty(self) -> None:
        """Spawn play.py in a real 30x100 pseudo-terminal and exercise live UI screens."""
        master_fd, slave_fd = pty.openpty()
        # Set PTY window size to 30 rows x 100 cols
        winsize = struct.pack("HHHH", 30, 100, 0, 0)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)

        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["LANG"] = "en_US.UTF-8"

        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "play.py"), "--no-intro", "--seed", "42"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env=env,
            close_fds=True,
        )
        os.close(slave_fd)

        chunks: List[bytes] = []

        def drain(duration: float) -> None:
            end = time.monotonic() + duration
            while time.monotonic() < end:
                r, _, _ = select.select([master_fd], [], [], 0.05)
                if r:
                    try:
                        data = os.read(master_fd, 65536)
                        if data:
                            chunks.append(data)
                    except OSError:
                        break

        try:
            drain(0.45)
            # Sequence: Enter (start game), move W/W/W, E (examine terminal), F (dark mode), I (inv), ESC, L (notes), ESC, M (map), ESC, H (hint), Q (pause), Downx3, Enter (quit)
            inputs = [
                (b"\r", 0.30),
                (b"www", 0.25),
                (b"e", 0.20),
                (b"f", 0.20),
                (b"i", 0.20),
                (b"\x1b", 0.20),
                (b"l", 0.20),
                (b"\x1b", 0.20),
                (b"m", 0.20),
                (b"\x1b", 0.20),
                (b"h", 0.20),
                (b"q", 0.20),
                (b"sss", 0.20),
                (b"\r", 0.35),
            ]
            for seq, wait in inputs:
                os.write(master_fd, seq)
                drain(wait)

            proc.wait(timeout=4)
        finally:
            os.close(master_fd)
            if proc.poll() is None:
                proc.kill()
                proc.wait()

        output = b"".join(chunks).decode("utf-8", errors="ignore")
        self.assertEqual(proc.returncode, 0, f"Process exited with {proc.returncode}. Output tail:\n{output[-800:]}")
        self.assertNotIn("Traceback", output)
        self.assertIn("ECHO_ZERO", output)
        self.assertIn("零号值班室", output)

    def test_small_terminal_graceful_fallback_and_non_tty_guard(self) -> None:
        # 1. Non-TTY check returns exit 1 with friendly message
        res = subprocess.run(
            [sys.executable, str(ROOT / "play.py")],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("交互式终端", res.stdout)

        # 2. Too-small PTY (20x70) shows resize warning and exits cleanly on 'q'
        master_fd, slave_fd = pty.openpty()
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 70, 0, 0))
        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["LANG"] = "en_US.UTF-8"
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "play.py"), "--no-intro"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env=env,
            close_fds=True,
        )
        os.close(slave_fd)
        chunks: List[bytes] = []
        try:
            time.sleep(0.35)
            os.write(master_fd, b"q")
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                r, _, _ = select.select([master_fd], [], [], 0.05)
                if r:
                    try:
                        data = os.read(master_fd, 65536)
                        if not data:
                            break
                        chunks.append(data)
                    except OSError:
                        break
                if proc.poll() is not None:
                    break
            proc.wait(timeout=3)
        finally:
            os.close(master_fd)
            if proc.poll() is None:
                proc.kill()
                proc.wait()

        out = b"".join(chunks).decode("utf-8", errors="ignore")
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", out)
        self.assertIn("终端窗口过小", out)


if __name__ == "__main__":
    unittest.main()
