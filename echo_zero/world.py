"""7 interconnected station rooms, dynamic objects, doors, hidden clues, and 2D raycast FOV."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

ROOM_W = 31
ROOM_H = 15


@dataclass(frozen=True)
class DoorDef:
    x: int
    y: int
    target_room: str
    target_x: int
    target_y: int
    label: str
    lock_key: Optional[str] = None  # None = unlocked; otherwise condition name


@dataclass(frozen=True)
class ObjDef:
    id: str
    x: int
    y: int
    glyph: str          # 2-column ASCII/box glyph pair, e.g. "[]" or "T "
    name: str
    kind: str           # 'examine', 'puzzle', 'charger', 'memory', 'reset', 'escape'
    visibility: str = "always"   # 'always', 'dark_only', 'uv_only'
    solid: bool = True
    color_role: str = "amber"


@dataclass
class RoomDef:
    id: str
    name: str
    subtitle: str
    grid: List[str]
    doors: List[DoorDef] = field(default_factory=list)
    objects: List[ObjDef] = field(default_factory=list)
    ambient_darkness: float = 0.85

    def tile_at(self, x: int, y: int) -> str:
        if 0 <= y < len(self.grid) and 0 <= x < len(self.grid[y]):
            return self.grid[y][x]
        return "#"

    def door_at(self, x: int, y: int) -> Optional[DoorDef]:
        for d in self.doors:
            if d.x == x and d.y == y:
                return d
        return None

    def object_at(self, x: int, y: int) -> Optional[ObjDef]:
        for o in self.objects:
            if o.x == x and o.y == y:
                return o
        return None


def _validate_grid(room_id: str, grid: List[str]) -> List[str]:
    if len(grid) != ROOM_H:
        raise ValueError(f"Room {room_id} height {len(grid)} != {ROOM_H}")
    for idx, row in enumerate(grid):
        if len(row) != ROOM_W:
            raise ValueError(f"Room {room_id} row {idx} width {len(row)} != {ROOM_W}")
    return grid


def build_rooms() -> Dict[str, RoomDef]:
    """Construct all 7 rooms of Sector 00."""
    rooms: Dict[str, RoomDef] = {}

    # ------------------------------------------------------------------
    # 0. DUTY ROOM (零号值班室 — Safe Room)
    # ------------------------------------------------------------------
    rooms["duty_room"] = RoomDef(
        id="duty_room",
        name="零号值班室",
        subtitle="SECTOR_00 // 应急安全屋",
        ambient_darkness=0.55,
        grid=_validate_grid(
            "duty_room",
            [
                "###########GGG#D#GGG###########",
                "#.............................#",
                "#.............................#",
                "#.............................#",
                "#.........===========.........#",
                "#.........=.........=.........#",
                "#.............................#",
                "#.............................#",
                "#.............................#",
                "#.............................#",
                "#...SSS.................SSS...#",
                "#...SSS.................SSS...#",
                "#.............................#",
                "#.............................#",
                "###############################",
            ],
        ),
        doors=[
            DoorDef(15, 0, "corridor", 7, 13, "通往 B4 主走廊", None),
        ],
        objects=[
            ObjDef("duty_terminal", 15, 4, "[]", "零号值班终端", "examine", "always", True, "green"),
            ObjDef("duty_note", 11, 4, "??", "《供电检修单》", "examine", "always", True, "amber"),
            ObjDef("duty_charger", 19, 4, "++", "应急手电充电座", "charger", "always", True, "cyan"),
            ObjDef("duty_badge", 10, 8, "==", "被划花的工牌", "examine", "always", False, "amber"),
            ObjDef("duty_dark_hint", 2, 7, "**", "夜光涂鸦", "examine", "dark_only", False, "glow"),
            ObjDef("mem_1", 27, 12, "**", "暗处纸条 [残片1]", "memory", "dark_only", False, "glow"),
        ],
    )

    # ------------------------------------------------------------------
    # 1. B4 MAIN CORRIDOR (B4 主走廊 — Haunted Spine)
    # ------------------------------------------------------------------
    rooms["corridor"] = RoomDef(
        id="corridor",
        name="B4 主走廊",
        subtitle="CORRIDOR_B4 // 巡逻高危区",
        ambient_darkness=0.90,
        grid=_validate_grid(
            "corridor",
            [
                "###############D###############",
                "#..............U..............#",
                "#..............U..............#",
                "#.......###....U....###.......#",
                "#.......#H#....U....#H#.......#",
                "#..............U..............#",
                "#..............U..............#",
                "D..............UUUUUUUUUUUUUUUD",
                "#.............................#",
                "#.............................#",
                "#..........#.......#..........#",
                "#..........#.......#..........#",
                "#.............................#",
                "#.............................#",
                "#######D###############D#######",
            ],
        ),
        doors=[
            DoorDef(7, 14, "duty_room", 15, 1, "返回零号值班室", None),
            DoorDef(0, 7, "power_room", 29, 7, "西侧：配电室", None),
            DoorDef(30, 7, "archive_room", 1, 7, "东侧：旧档案室", "power_restored"),
            DoorDef(15, 0, "cctv_room", 15, 13, "北侧：闭路监控室", "cctv_access"),
            DoorDef(23, 14, "mirror_hall", 7, 1, "东南侧：观测镜厅", "cctv_calibrated"),
        ],
        objects=[
            ObjDef("escape_hatch", 3, 1, "!!", "B4 紧急逃生井", "escape", "always", True, "danger"),
            ObjDef("corridor_glow", 15, 10, "**", "走廊暗字", "examine", "dark_only", False, "glow"),
            ObjDef("corridor_uv_note", 22, 6, "~~", "紫外湿痕", "examine", "uv_only", False, "uv"),
        ],
    )

    # ------------------------------------------------------------------
    # 2. POWER ROOM (配电室 — Puzzle 1)
    # ------------------------------------------------------------------
    rooms["power_room"] = RoomDef(
        id="power_room",
        name="地下配电室",
        subtitle="POWER_BUS_04 // 高压直流区",
        ambient_darkness=0.92,
        grid=_validate_grid(
            "power_room",
            [
                "###############################",
                "#.............................#",
                "#....###...............###....#",
                "#....###...............###....#",
                "#.............................#",
                "#.............###.............#",
                "#.............###.............#",
                "#.............................D",
                "#.............###.............#",
                "#.............###.............#",
                "#.............................#",
                "#....###...............###....#",
                "#....###...............###....#",
                "#.............................#",
                "###############################",
            ],
        ),
        doors=[
            DoorDef(30, 7, "corridor", 1, 7, "返回 B4 主走廊", None),
        ],
        objects=[
            ObjDef("breaker_panel", 3, 7, "&&", "主脉冲配电盘", "puzzle", "always", True, "amber"),
            ObjDef("power_nameplate", 9, 2, "??", "配电母线铭牌", "examine", "always", True, "cyan"),
            ObjDef("power_glow_clue", 15, 13, "**", "南墙磷光划痕", "examine", "dark_only", False, "glow"),
            ObjDef("spare_battery", 24, 13, "++", "备用应急电池", "examine", "always", False, "green"),
        ],
    )

    # ------------------------------------------------------------------
    # 3. OLD ARCHIVE ROOM (旧档案室 — Puzzle 2)
    # ------------------------------------------------------------------
    rooms["archive_room"] = RoomDef(
        id="archive_room",
        name="旧档案室",
        subtitle="ARCHIVE_01-06 // 封存记录",
        ambient_darkness=0.88,
        grid=_validate_grid(
            "archive_room",
            [
                "###############################",
                "#.............................#",
                "#....SSSSS...........SSSSS....#",
                "#.............................#",
                "#....SSSSS...........SSSSS....#",
                "#.............................#",
                "#............=====............#",
                "D............=====............#",
                "#.............................#",
                "#....SSSSS...........SSSSS....#",
                "#.............................#",
                "#....SSSSS...........SSSSS....#",
                "#.............................#",
                "#.............................#",
                "###############################",
            ],
        ),
        doors=[
            DoorDef(0, 7, "corridor", 29, 7, "返回 B4 主走廊", None),
        ],
        objects=[
            ObjDef("archive_desk", 15, 6, "??", "01-06 号值班档案", "examine", "always", True, "amber"),
            ObjDef("archive_safe", 27, 3, "&&", "四位密码档案柜", "puzzle", "always", True, "amber"),
            ObjDef("arch_clue_n", 15, 1, "**", "北墙夜光标记", "examine", "dark_only", False, "glow"),
            ObjDef("arch_clue_e", 29, 7, "**", "东墙夜光标记", "examine", "dark_only", False, "glow"),
            ObjDef("arch_clue_s", 15, 13, "**", "南墙刮花标记", "examine", "dark_only", False, "glow"),
            ObjDef("arch_clue_w", 2, 3, "**", "西墙夜光标记", "examine", "dark_only", False, "glow"),
            ObjDef("mem_2", 27, 13, "**", "紫外残页 [残片2]", "memory", "uv_only", False, "uv"),
        ],
    )

    # ------------------------------------------------------------------
    # 4. CCTV ROOM (闭路监控室 — Puzzle 3)
    # ------------------------------------------------------------------
    rooms["cctv_room"] = RoomDef(
        id="cctv_room",
        name="闭路监控室",
        subtitle="SURVEILLANCE // 4-CH CRT",
        ambient_darkness=0.82,
        grid=_validate_grid(
            "cctv_room",
            [
                "###############################",
                "#.............................#",
                "#..SSS...................SSS..#",
                "#..SSS...................SSS..#",
                "#.........===========.........#",
                "#.........=.........=.........#",
                "#.............................#",
                "#..............U..............#",
                "#..............U..............#",
                "#..............U..............#",
                "#..SSS...................SSS..#",
                "#.............................#",
                "#.............................#",
                "#.............................#",
                "###############D###############",
            ],
        ),
        doors=[
            DoorDef(15, 14, "corridor", 15, 1, "返回 B4 主走廊", None),
        ],
        objects=[
            ObjDef("cctv_console", 15, 4, "&&", "四路闭路监控台", "puzzle", "always", True, "green"),
            ObjDef("cctv_manual", 11, 4, "??", "《监控异常校准手册》", "examine", "always", True, "amber"),
            ObjDef("cctv_uv_prints", 15, 8, "~~", "椅后湿脚印", "examine", "uv_only", False, "uv"),
            ObjDef("mem_3", 28, 1, "**", "隐藏录像帧 [残片3]", "memory", "uv_only", False, "uv"),
        ],
    )

    # ------------------------------------------------------------------
    # 5. MIRROR HALL (观测镜厅 — Puzzle 4 Spatial Mirror Sync!)
    # Left side: x = 1..14 (player)
    # Glass wall: x = 15 (G)
    # Right side: x = 16..29 (mirror twin)
    # Player starts at (7, 1), twin starts at (23, 1).
    # Left pressure plate P1: (4, 10)
    # Right pressure plate P2: (24, 7)
    # Asymmetric obstacles:
    #   Right barrier at (21, 5), (22, 5), (23, 5) -> catches twin moving south so ty = py - 3
    #   Left pillar at (10, 8), (10, 9) -> blocks player moving right so twin slides left (tx+px drops 30->28)
    # ------------------------------------------------------------------
    rooms["mirror_hall"] = RoomDef(
        id="mirror_hall",
        name="观测镜厅",
        subtitle="MIRROR_CHAMBER // 单向观测玻璃",
        ambient_darkness=0.80,
        grid=_validate_grid(
            "mirror_hall",
            [
                "#######D#######G###############",
                "#..............G..............#",
                "#..............G..............#",
                "#..............G..............#",
                "#..............G..............#",
                "#..............G.....###......#",
                "#..............G..............#",
                "#..............G........P.....#",
                "#.........#....G..............#",
                "#.........#....G..............#",
                "#...P..........G..............#",
                "#..............G..............#",
                "#..............G..............#",
                "#..............G..............#",
                "#######D#######G###############",
            ],
        ),
        doors=[
            DoorDef(7, 0, "corridor", 23, 13, "返回 B4 主走廊", None),
            DoorDef(7, 14, "core_room", 15, 1, "南侧：零号核心机房", "mirror_solved"),
        ],
        objects=[
            ObjDef("mirror_reset", 1, 1, "++", "镜像复位台", "reset", "always", True, "cyan"),
            ObjDef("mirror_note", 13, 1, "??", "观测厅操作铭牌", "examine", "always", True, "amber"),
            ObjDef("mirror_glass", 14, 7, "!!", "玻璃手印与刻字", "examine", "always", False, "danger"),
            ObjDef("mem_4", 14, 12, "**", "镜缝暗格 [残片4]", "memory", "uv_only", False, "uv"),
        ],
    )

    # ------------------------------------------------------------------
    # 6. CORE MAINFRAME ROOM (零号核心机房 — Puzzle 5 & Finale)
    # ------------------------------------------------------------------
    rooms["core_room"] = RoomDef(
        id="core_room",
        name="零号核心机房",
        subtitle="ECHO_ZERO MAINFRAME // 终极终端",
        ambient_darkness=0.72,
        grid=_validate_grid(
            "core_room",
            [
                "###############D###############",
                "#.............................#",
                "#..SSSSS...............SSSSS..#",
                "#..SSSSS...............SSSSS..#",
                "#.............................#",
                "#..SSSSS....=======....SSSSS..#",
                "#...........=.....=...........#",
                "#...........=.....=...........#",
                "#...........=======...........#",
                "#.............................#",
                "#..SSSSS...............SSSSS..#",
                "#..SSSSS...............SSSSS..#",
                "#.............................#",
                "#.............................#",
                "###############################",
            ],
        ),
        doors=[
            DoorDef(15, 0, "mirror_hall", 7, 13, "返回观测镜厅", None),
        ],
        objects=[
            ObjDef("core_mainframe", 15, 5, "&&", "零号黑匣子主终端", "puzzle", "always", True, "green"),
            ObjDef("core_plaque", 15, 12, "**", "地面磷光铭文", "examine", "dark_only", False, "glow"),
        ],
    )

    return rooms


def is_opaque(tile: str) -> bool:
    """Return True if a map tile blocks flashlight rays."""
    return tile in ("#", "S")


def compute_visibility(
    room: RoomDef,
    px: int,
    py: int,
    facing: Tuple[int, int],
    light_mode: str,
    power_restored: bool,
) -> Dict[Tuple[int, int], float]:
    """Compute per-tile illumination level in [0.0, 1.0] via 2D raycast FOV.

    light_mode:
      - 'white': long directional cone + medium close aura
      - 'uv': medium directional UV cone + subtle close aura
      - 'off': very tight nocturnal aura (reveals dark_only phosphor clues!)
    """
    vis: Dict[Tuple[int, int], float] = {(px, py): 1.0}
    fx, fy = facing
    if fx == 0 and fy == 0:
        fy = -1

    if light_mode == "white":
        max_r = 12.5
        ambient_r = 3.2 if power_restored else 2.4
        cone_cos = 0.42  # ~65 deg half-angle cone
    elif light_mode == "uv":
        max_r = 9.5
        ambient_r = 2.6
        cone_cos = 0.48
    else:
        max_r = 4.2 if power_restored else 3.4
        ambient_r = max_r
        cone_cos = -1.0  # omnidirectional faint night vision

    # Cast 180 rays around player for smooth, artifact-free shadows
    num_rays = 180
    step_size = 0.35
    for i in range(num_rays):
        angle = (2.0 * math.pi * i) / num_rays
        dx = math.cos(angle)
        dy = math.sin(angle)
        dot = dx * fx + dy * fy
        in_cone = dot >= cone_cos
        ray_limit = max_r if in_cone else ambient_r

        dist = 0.35
        while dist <= ray_limit:
            rx = int(round(px + dx * dist))
            ry = int(round(py + dy * dist))
            if not (0 <= rx < ROOM_W and 0 <= ry < ROOM_H):
                break
            intensity = max(0.12, 1.0 - (dist / (ray_limit + 0.8)))
            if not in_cone and light_mode != "off":
                intensity *= 0.65
            prev = vis.get((rx, ry), 0.0)
            if intensity > prev:
                vis[(rx, ry)] = intensity
            if is_opaque(room.tile_at(rx, ry)):
                break
            dist += step_size

    # Always make immediately adjacent tiles faintly perceptible
    for ny in range(max(0, py - 1), min(ROOM_H, py + 2)):
        for nx in range(max(0, px - 1), min(ROOM_W, px + 2)):
            vis[(nx, ny)] = max(vis.get((nx, ny), 0.0), 0.45)

    return vis
