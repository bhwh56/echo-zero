"""Core game state, Echo stalker AI, mirror hall synchronization, save/load, and horror events."""

from __future__ import annotations

import getpass
import json
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .story import (
    ECHO_NEAR_WHISPERS,
    ITEMS,
    LOW_SANITY_WHISPERS,
    MEMORY_FRAGMENTS,
    get_progressive_hint,
)
from .world import ROOM_H, ROOM_W, DoorDef, ObjDef, RoomDef, build_rooms, compute_visibility

SAVE_VERSION = 1


def detect_operator_name() -> str:
    """Return a clean diegetic operator identifier based on current shell username."""
    try:
        raw = getpass.getuser() or os.environ.get("USER", "")
    except Exception:
        raw = ""
    cleaned = "".join(ch for ch in raw if ch.isalnum() or ch in ("_", "-"))[:14]
    return cleaned.upper() if cleaned else "OBSERVER_07"


@dataclass
class LogEntry:
    text: str
    kind: str = "normal"  # 'normal', 'clue', 'horror', 'system', 'success'


@dataclass
class NoteEntry:
    id: str
    title: str
    body: str


@dataclass
class EchoEntity:
    """The Echo: 3-stage psychological stalker that learns and shadows the player."""

    active: bool = False
    room_id: str = "corridor"
    x: int = 24
    y: int = 7
    stage: int = 0  # 0=dormant, 1=brief apparition, 2=patrolling, 3=hunting
    patrol_index: int = 0
    alert_ticks: int = 0
    move_cooldown: int = 0
    waypoints: List[Tuple[int, int]] = field(
        default_factory=lambda: [(4, 7), (15, 7), (26, 7), (15, 5), (15, 11)]
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "active": self.active,
            "room_id": self.room_id,
            "x": self.x,
            "y": self.y,
            "stage": self.stage,
            "patrol_index": self.patrol_index,
            "alert_ticks": self.alert_ticks,
            "move_cooldown": self.move_cooldown,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EchoEntity":
        e = cls()
        for key in ("active", "room_id", "x", "y", "stage", "patrol_index", "alert_ticks", "move_cooldown"):
            if key in data:
                setattr(e, key, data[key])
        return e


class GameEngine:
    """Authoritative game state and rules engine, independent of UI frontend."""

    def __init__(self, base_dir: Optional[Path] = None, seed: Optional[int] = None) -> None:
        self.base_dir = base_dir or Path(__file__).resolve().parent.parent
        self.save_path = self.base_dir / ".save.json"
        self.meta_path = self.base_dir / ".meta.json"
        self.rng = random.Random(seed)
        self.rooms: Dict[str, RoomDef] = build_rooms()
        self.operator_name = detect_operator_name()
        self.unlocked_endings: Set[str] = self._load_meta_endings()
        self.reset()

    def reset(self) -> None:
        self.room_id: str = "duty_room"
        self.px: int = 15
        self.py: int = 8
        self.facing: Tuple[int, int] = (0, -1)

        # Player vitals & tools
        self.sanity: float = 100.0
        self.battery: float = 100.0
        self.max_battery: float = 100.0
        self.light_mode: str = "white"  # 'white', 'uv', 'off'
        self.holding_breath: bool = False
        self.breath_stamina: float = 100.0

        # Progression
        self.inventory: List[str] = ["flashlight", "broken_badge"]
        self.memories: List[str] = []
        self.notes: List[NoteEntry] = []
        self.visited_rooms: Set[str] = {"duty_room"}
        self.explored_tiles: Dict[str, Set[Tuple[int, int]]] = {rid: set() for rid in self.rooms}
        self.flags: Dict[str, Any] = {
            "power_restored": False,
            "archive_unlocked": False,
            "cctv_calibrated": False,
            "mirror_solved": False,
            "core_unlocked": False,
            "first_echo_seen": False,
            "spare_battery_taken": False,
            "code_p1": False,
            "code_p2": False,
            "code_p3": False,
            "core_phases_done": False,
        }

        # Mirror hall twin state
        self.mirror_tx: int = 23
        self.mirror_ty: int = 1

        # Stalker & atmosphere
        self.echo = EchoEntity()
        self.tick: int = 0
        self.steps_taken: int = 0
        self.glitch_ticks: int = 0
        self.pending_cutscene: Optional[str] = None  # 'eyes_flash', 'echo_catch', 'mirror_hand'
        self.pending_puzzle: Optional[str] = None    # 'breaker', 'archive_safe', 'cctv', 'core'
        self.active_ending: Optional[str] = None     # 'evac', 'purge', 'reconcile', 'assimilated'

        self.logs: List[LogEntry] = []
        self.add_log("你在冰冷的绿磷屏幕前醒来。电梯封死，应急供电中断。", "system")
        self.add_log("提示：WASD 移动，E 调查，F 开关手电，L 翻看笔记，H 获取直觉提示。", "normal")
        self.update_visibility()

    # ------------------------------------------------------------------
    # Meta & Persistence
    # ------------------------------------------------------------------
    def _load_meta_endings(self) -> Set[str]:
        if not self.meta_path.exists():
            return set()
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
            return set(data.get("unlocked_endings", []))
        except Exception:
            return set()

    def record_ending(self, ending_id: str) -> None:
        self.active_ending = ending_id
        self.unlocked_endings.add(ending_id)
        try:
            payload = {"unlocked_endings": sorted(self.unlocked_endings)}
            self.meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def has_save(self) -> bool:
        return self.save_path.exists()

    def save_game(self) -> Tuple[bool, str]:
        data = {
            "version": SAVE_VERSION,
            "room_id": self.room_id,
            "px": self.px,
            "py": self.py,
            "facing": list(self.facing),
            "sanity": self.sanity,
            "battery": self.battery,
            "max_battery": self.max_battery,
            "light_mode": self.light_mode,
            "inventory": self.inventory,
            "memories": self.memories,
            "notes": [{"id": n.id, "title": n.title, "body": n.body} for n in self.notes],
            "visited_rooms": sorted(self.visited_rooms),
            "explored_tiles": {rid: [list(pos) for pos in pts] for rid, pts in self.explored_tiles.items()},
            "flags": self.flags,
            "mirror_tx": self.mirror_tx,
            "mirror_ty": self.mirror_ty,
            "echo": self.echo.to_dict(),
            "tick": self.tick,
            "steps_taken": self.steps_taken,
        }
        try:
            self.save_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self.add_log("观测进度已写入本地磁带 (.save.json)。", "success")
            return True, "存档成功"
        except Exception as exc:
            return False, f"存档失败: {exc}"

    def load_game(self) -> Tuple[bool, str]:
        if not self.save_path.exists():
            return False, "未找到存档文件"
        try:
            data = json.loads(self.save_path.read_text(encoding="utf-8"))
            self.reset()
            self.room_id = data["room_id"]
            self.px = int(data["px"])
            self.py = int(data["py"])
            fx, fy = data.get("facing", [0, -1])
            self.facing = (int(fx), int(fy))
            self.sanity = float(data.get("sanity", 100.0))
            self.battery = float(data.get("battery", 100.0))
            self.max_battery = float(data.get("max_battery", 100.0))
            self.light_mode = str(data.get("light_mode", "white"))
            self.inventory = list(data.get("inventory", ["flashlight", "broken_badge"]))
            self.memories = list(data.get("memories", []))
            self.notes = [NoteEntry(n["id"], n["title"], n["body"]) for n in data.get("notes", [])]
            self.visited_rooms = set(data.get("visited_rooms", [self.room_id]))
            raw_exp = data.get("explored_tiles", {})
            for rid in self.rooms:
                self.explored_tiles[rid] = {(int(p[0]), int(p[1])) for p in raw_exp.get(rid, [])}
            self.flags.update(data.get("flags", {}))
            self.mirror_tx = int(data.get("mirror_tx", 23))
            self.mirror_ty = int(data.get("mirror_ty", 1))
            self.echo = EchoEntity.from_dict(data.get("echo", {}))
            self.tick = int(data.get("tick", 0))
            self.steps_taken = int(data.get("steps_taken", 0))
            self.logs = [LogEntry("已从本地磁带恢复上次观测记录。", "system")]
            self.update_visibility()
            return True, "读档成功"
        except Exception as exc:
            return False, f"读档失败: {exc}"

    # ------------------------------------------------------------------
    # Logging & Notes
    # ------------------------------------------------------------------
    @property
    def room(self) -> RoomDef:
        return self.rooms[self.room_id]

    def add_log(self, text: str, kind: str = "normal") -> None:
        self.logs.append(LogEntry(text, kind))
        if len(self.logs) > 80:
            self.logs = self.logs[-80:]

    def add_note(self, note_id: str, title: str, body: str) -> None:
        for existing in self.notes:
            if existing.id == note_id:
                existing.title = title
                existing.body = body
                return
        self.notes.append(NoteEntry(note_id, title, body))

    def has_item(self, item_id: str) -> bool:
        return item_id in self.inventory

    def give_item(self, item_id: str) -> None:
        if item_id not in self.inventory:
            self.inventory.append(item_id)
            name = ITEMS.get(item_id, (item_id, ""))[0]
            self.add_log(f"获得物品：【{name}】", "success")

    def collect_memory(self, mem_id: str) -> None:
        if mem_id in self.memories:
            title, body = MEMORY_FRAGMENTS[mem_id]
            self.add_log(f"[{title}] {body}", "clue")
            return
        self.memories.append(mem_id)
        title, body = MEMORY_FRAGMENTS[mem_id]
        self.add_note(mem_id, title, body)
        self.sanity = min(100.0, self.sanity + 6.0)
        self.add_log(f"收集到隐藏记忆 {title}！（已记入笔记 [L]）", "success")
        self.add_log(body, "clue")
        if mem_id == "mem_4":
            self.give_item("intact_badge")

    # ------------------------------------------------------------------
    # Lighting, Visibility, Hiding
    # ------------------------------------------------------------------
    def cycle_flashlight(self) -> None:
        has_uv = self.has_item("uv_filter")
        if self.battery <= 0.5 and self.light_mode == "off":
            self.add_log("手电电量耗尽了！先回零号值班室的充电座充一下电。", "horror")
            return

        if has_uv:
            order = ["white", "uv", "off"]
        else:
            order = ["white", "off"]
        idx = order.index(self.light_mode) if self.light_mode in order else 0
        self.light_mode = order[(idx + 1) % len(order)]

        if self.light_mode == "white":
            self.add_log("手电已切换为【白光照明】。", "normal")
        elif self.light_mode == "uv":
            self.add_log("手电已切换为【紫外滤镜模式】——隐痕与脚印开始显影。", "clue")
        else:
            self.add_log("你关掉了手电。视野骤暗，但某些磷光字迹浮现了出来...", "horror")
        self.update_visibility()

    def toggle_breath(self) -> None:
        self.holding_breath = not self.holding_breath
        if self.holding_breath:
            if self.is_player_hidden():
                self.add_log("你缩进暗格屏住呼吸，心跳声慢慢压低...", "system")
            else:
                self.add_log("你放缓脚步屏住呼吸（躲进走廊暗格并关灯效果最好）。", "system")
        else:
            self.add_log("你轻轻吐出一口气。", "normal")

    def is_in_alcove(self) -> bool:
        return self.room.tile_at(self.px, self.py) == "H"

    def is_player_hidden(self) -> bool:
        return self.is_in_alcove() and self.light_mode == "off" and self.holding_breath

    def object_visible(self, obj: ObjDef) -> bool:
        if obj.visibility == "always":
            if obj.id == "mirror_glass":
                return bool(self.flags.get("mirror_solved"))
            return True
        if obj.visibility == "dark_only":
            return self.light_mode == "off"
        if obj.visibility == "uv_only":
            return self.light_mode == "uv"
        return True

    def update_visibility(self) -> None:
        self.visibility = compute_visibility(
            self.room,
            self.px,
            self.py,
            self.facing,
            self.light_mode,
            bool(self.flags.get("power_restored")),
        )
        explored = self.explored_tiles[self.room_id]
        for pos, val in self.visibility.items():
            if val >= 0.25:
                explored.add(pos)

    # ------------------------------------------------------------------
    # Movement, Doors, Mirror Hall Synchronization
    # ------------------------------------------------------------------
    def door_is_unlocked(self, door: DoorDef) -> Tuple[bool, str]:
        key = door.lock_key
        if key is None:
            return True, ""
        if key == "power_restored":
            if self.flags.get("power_restored"):
                return True, ""
            return False, "电磁门指示灯全灭——需要先去西侧配电室恢复供电。"
        if key == "cctv_access":
            if not self.flags.get("power_restored"):
                return False, "监控室门禁断电，无法刷卡。"
            if not self.has_item("cracked_keycard"):
                return False, "门禁红灯闪烁：需要「裂纹磁卡 (B4-CCTV)」（试试东侧旧档案室）。"
            return True, ""
        if key == "cctv_calibrated":
            if self.flags.get("cctv_calibrated"):
                return True, ""
            return False, "气闸门被远程锁死：需要在北侧闭路监控室校准异常信号。"
        if key == "mirror_solved":
            if self.flags.get("mirror_solved"):
                return True, ""
            return False, "深层隔离门需要镜厅两侧的地板压力机关同时触发才会开启。"
        return False, "这扇门锁死了。"

    def is_passable(self, room: RoomDef, x: int, y: int, for_twin: bool = False) -> bool:
        if not (0 <= x < ROOM_W and 0 <= y < ROOM_H):
            return False
        tile = room.tile_at(x, y)
        if tile in ("#", "S", "=", "G"):
            return False
        if tile == "D" and for_twin:
            return False
        obj = room.object_at(x, y)
        if obj is not None and obj.solid and (not for_twin):
            return False
        return True

    def move_player(self, dx: int, dy: int) -> None:
        if self.active_ending is not None:
            return
        self.facing = (dx, dy)
        if self.holding_breath:
            self.holding_breath = False

        nx = self.px + dx
        ny = self.py + dy
        door = self.room.door_at(nx, ny)
        if door is not None:
            ok, reason = self.door_is_unlocked(door)
            if not ok:
                self.add_log(reason, "horror")
                self.update_visibility()
                return
            self._enter_room(door.target_room, door.target_x, door.target_y)
            return

        moved = False
        if self.is_passable(self.room, nx, ny, for_twin=False):
            self.px = nx
            self.py = ny
            moved = True
            self.steps_taken += 1

        # Mirror Hall live synchronization mechanic!
        # Even if the player bumps against a left-side pillar, attempting to move still signals the twin!
        if self.room_id == "mirror_hall" and not self.flags.get("mirror_solved"):
            t_nx = self.mirror_tx - dx  # horizontal mirror across x=15
            t_ny = self.mirror_ty + dy
            if self.is_passable(self.room, t_nx, t_ny, for_twin=True):
                self.mirror_tx = t_nx
                self.mirror_ty = t_ny
            self._check_mirror_puzzle()

        if moved and self.is_in_alcove():
            self.add_log("你踏进了走廊暗格。关灯(F)并按 [Space] 屏息即可隐蔽。", "system")

        self.update_visibility()
        self._check_echo_collision()

    def _enter_room(self, target_room: str, tx: int, ty: int) -> None:
        self.room_id = target_room
        self.px = tx
        self.py = ty
        self.visited_rooms.add(target_room)
        room = self.room
        self.add_log(f"进入【{room.name}】—— {room.subtitle}", "system")

        if target_room == "mirror_hall" and not self.flags.get("mirror_solved"):
            self.mirror_tx = 30 - self.px
            self.mirror_ty = self.py
            self.add_log("巨大的单向玻璃将大厅一分为二。对面，一个轮廓和你一模一样的影子同时停下了脚步。", "horror")

        if target_room == "corridor":
            # Stage 1 scripted first sighting right after power comes back on
            if self.flags.get("power_restored") and not self.flags.get("first_echo_seen"):
                self.flags["first_echo_seen"] = True
                self.echo.active = True
                self.echo.stage = 1
                self.echo.room_id = "corridor"
                self.echo.x = 22
                self.echo.y = 7
                self.glitch_ticks = 8
                self.add_log("走廊应急灯突然频闪——远端阴影里站着一个酷似你的轮廓！", "horror")
            # Stage 2/3 Echo patrol activation after Archive or CCTV
            elif self.flags.get("cctv_calibrated") and self.echo.stage < 2:
                self.echo.active = True
                self.echo.stage = 2
                self.echo.room_id = "corridor"
                self.echo.x = 25
                self.echo.y = 7
                self.add_log("[警告] 主走廊温度骤降！那个『回声』开始沿着走廊巡逻了。", "horror")

        if target_room == "core_room":
            self.add_log("主机柜的低频嗡鸣震动着地板。前方就是零号黑匣子主终端。", "system")

        self.update_visibility()

    def reset_mirror_hall(self) -> None:
        if self.room_id != "mirror_hall":
            return
        if self.flags.get("mirror_solved"):
            self.add_log("镜厅机关已经解锁，玻璃对面的影子不再随你移动了。", "horror")
            return
        self.px, self.py = 7, 2
        self.mirror_tx, self.mirror_ty = 23, 2
        self.add_log("复位台发出轻响，你与玻璃对面的影子重新回到对称起点。", "system")
        self.update_visibility()

    def _check_mirror_puzzle(self) -> None:
        # Left pressure plate at (4, 10), right pressure plate at (24, 7)
        if (self.px, self.py) == (4, 10) and (self.mirror_tx, self.mirror_ty) == (24, 7):
            self.flags["mirror_solved"] = True
            self.flags["code_p3"] = True
            # Creepy scripted break of sync: twin walks straight to glass at (16, 7)!
            self.mirror_tx, self.mirror_ty = 16, 7
            self.glitch_ticks = 12
            self.pending_cutscene = "mirror_hand"
            self.add_note(
                "code_p3",
                "核心校验码 [第 3 段]",
                "镜厅单向玻璃上留下的手印与血红磷光字：「你忘了带走我。」底部刻着最后两字符：9K。",
            )
            self.add_log("两块地板压力机关同时亮起！南侧通往「零号核心机房」的深层隔离门轰然开启！", "success")
            self.add_log("你停住了——但玻璃对面的它自己走到了玻璃前，贴上了手掌！去查看玻璃上的刻字。", "horror")

    # ------------------------------------------------------------------
    # Object Interaction
    # ------------------------------------------------------------------
    def find_interactable_object(self) -> Optional[ObjDef]:
        """Find visible object at player's tile, in front of player, or orthogonally adjacent."""
        candidates: List[Tuple[int, int]] = [
            (self.px, self.py),
            (self.px + self.facing[0], self.py + self.facing[1]),
        ]
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            pos = (self.px + dx, self.py + dy)
            if pos not in candidates:
                candidates.append(pos)

        for cx, cy in candidates:
            obj = self.room.object_at(cx, cy)
            if obj is not None and self.object_visible(obj):
                return obj
        return None

    def interact(self) -> None:
        if self.active_ending is not None:
            return
        # Check if facing a locked door first
        fx, fy = self.px + self.facing[0], self.py + self.facing[1]
        door = self.room.door_at(fx, fy)
        if door is not None:
            ok, reason = self.door_is_unlocked(door)
            if ok:
                self._enter_room(door.target_room, door.target_x, door.target_y)
            else:
                self.add_log(reason, "horror")
            return

        obj = self.find_interactable_object()
        if obj is None:
            self.add_log("这里什么也没有...（试试关掉手电 [F] 看看暗处）", "normal")
            return

        oid = obj.id
        if obj.kind == "memory":
            self.collect_memory(oid)
            return

        if obj.kind == "charger":
            self.battery = self.max_battery
            if self.sanity < 85.0:
                self.sanity = min(85.0, self.sanity + 12.0)
            self.add_log("手电筒已充满电 (100%)，应急座微弱的暖光让你稍稍镇定了些。", "success")
            return

        if obj.kind == "reset":
            self.reset_mirror_hall()
            return

        if obj.kind == "escape":
            if self.flags.get("core_unlocked"):
                self.add_log("逃生井的指令必须在最南端「零号核心机房」的黑匣子终端上确认执行。", "system")
            else:
                self.add_log("厚重的 B4 紧急逃生井被机械插销彻底锁死。铭牌写着：需由核心机房终端授权开启。", "horror")
            return

        if obj.kind == "puzzle":
            if oid == "breaker_panel":
                if self.flags.get("power_restored"):
                    self.add_log("主脉冲配电盘正在稳定输出 +12V，无需再调整。", "success")
                else:
                    self.pending_puzzle = "breaker"
                return
            if oid == "archive_safe":
                if self.flags.get("archive_unlocked"):
                    self.add_log("密码档案柜已经打开，里面的磁卡、紫外滤镜和磁带笔录都已拿走。", "normal")
                else:
                    self.pending_puzzle = "archive_safe"
                return
            if oid == "cctv_console":
                if self.flags.get("cctv_calibrated"):
                    self.add_log("监控台屏幕仍停留在 CAM-04 锁定画面，椅背后的噪点令你不敢久看。", "horror")
                else:
                    self.pending_puzzle = "cctv"
                return
            if oid == "core_mainframe":
                self.pending_puzzle = "core"
                return

        # Examine clues & story objects
        self._handle_examine(oid)

    def _handle_examine(self, oid: str) -> None:
        if oid == "duty_terminal":
            self.add_log(
                f"终端屏幕自动滚出一行字：[OPERATOR: {self.operator_name}] [CYCLE: 07] —— 你明明没碰键盘。",
                "horror",
            )
            self.add_log(
                "底部留着一份校验说明：档案柜 4 位锁码为 [北][东][南][西]，四位数字之和 = 22，南墙数 = 北墙数 - 1。",
                "clue",
            )
            self.add_note(
                "archive_spec",
                "旧档案柜密码校验规则",
                "顺序：北 -> 东 -> 南 -> 西。四位数字之和必须等于 22；南墙数字比北墙小 1。",
            )
        elif oid == "duty_note":
            self.add_log(
                "《供电检修单》：配电室稳压目标为精准 +12V，且至少闭合 3 路开关。注意关灯查看配电室南墙的防短路划痕！",
                "clue",
            )
            self.add_note(
                "power_spec",
                "配电室稳压检修单",
                "目标总压：+12V；至少闭合 3 路开关。关掉手电(F)在配电室南墙可看到防短路磷光划痕。",
            )
        elif oid == "duty_badge":
            self.add_log("一张被反复划烂姓名的旧工牌，背面印着 OBSERVER_07。边缘有和你指腹完全吻合的折痕。", "horror")
        elif oid == "duty_dark_hint":
            self.add_log("黑暗中墙面浮现出微绿的磷光字：「关掉光，墙才会说真话。」", "clue")
        elif oid == "corridor_glow":
            self.add_log("走廊地面浮现出夜光字：「它学着你的步子走路。灯亮时会引来它，缩进暗格屏息就能躲开。」", "clue")
        elif oid == "corridor_uv_note":
            self.add_log("紫外光显出一条湿漉漉的赤脚脚印，从旧档案室门口一路拖向北侧的闭路监控室...", "horror")
        elif oid == "power_glow_clue":
            self.add_log(
                "配电室南墙的磷光划痕写着：「B(+7V) 与 F(+8V) 同合必烧毁！D(+5V) 必须合闸才能给档案室供压。」",
                "clue",
            )
            self.add_note(
                "power_scratch",
                "配电室南墙磷光划痕",
                "禁止同时合上 B(+7V) 与 F(+8V)；必须合上 D(+5V) 给档案室供压；目标 +12V 且 >=3 路开关。",
            )
        elif oid == "power_nameplate":
            self.flags["code_p1"] = True
            self.add_log("高压母线铭牌背面刻着核心校验码第 1 段：【 E0 】（已自动记入笔记 [L]）。", "clue")
            self.add_note("code_p1", "核心校验码 [第 1 段]", "配电室母线铭牌刻字：E0")
        elif oid == "spare_battery":
            if self.flags.get("spare_battery_taken"):
                self.add_log("电池盒已经空了。", "normal")
            else:
                self.flags["spare_battery_taken"] = True
                self.max_battery = 120.0
                self.battery = self.max_battery
                self.add_log("你换上了配电室的高容量备用电池！手电续航提升至 120% 并已充满。", "success")
        elif oid == "archive_desk":
            self.add_log(
                "01 至 06 号值班员的失踪记录摊在桌上——令人毛骨悚然的是，六份手写签名竟是同一种笔迹！",
                "horror",
            )
            self.add_log("夹页写着：密码柜按「北->东->南->西」读取本室四面墙角的夜光数字（需关灯查看）。", "clue")
        elif oid == "arch_clue_n":
            self.add_log("旧档案室北墙夜光数字：【 7 】", "clue")
            self.add_note("arch_n", "旧档案室 · 北墙夜光", "北墙数字 = 7")
        elif oid == "arch_clue_e":
            self.add_log("旧档案室东墙夜光数字：【 4 】", "clue")
            self.add_note("arch_e", "旧档案室 · 东墙夜光", "东墙数字 = 4")
        elif oid == "arch_clue_s":
            self.add_log("旧档案室南墙数字被指甲刮花了...旁刻小字：「比北墙少 1。结合值班终端的四位校验和=22。」", "clue")
            self.add_note("arch_s", "旧档案室 · 南墙提示", "南墙数字 = 北墙 - 1（且四位之和 = 22）")
        elif oid == "arch_clue_w":
            self.add_log("旧档案室西墙夜光数字：【 5 】", "clue")
            self.add_note("arch_w", "旧档案室 · 西墙夜光", "西墙数字 = 5")
        elif oid == "cctv_manual":
            self.add_log(
                "《监控异常校准手册》：若某路画面的时间戳出现「逆向倒流」，选中该频道并调至其画面内闪烁的谐振频点，即可解开南侧镜厅气闸门。",
                "clue",
            )
        elif oid == "cctv_uv_prints":
            self.add_log("紫外光照出两只湿漉漉的脚印——正对着你的椅背方向，距离不到半步，仿佛刚才就有人站在这里看着你敲键盘...", "horror")
            self.sanity = max(10.0, self.sanity - 4.0)
        elif oid == "mirror_note":
            self.add_log(
                "观测镜厅铭牌：「左侧与右侧地板各有一块压力机关 [○]。玻璃对面的镜像会与你左右对称移动，利用两侧不对称的墙柱制造错位，令双方同时踩亮机关即可开启南侧核心机房。」",
                "clue",
            )
        elif oid == "mirror_glass":
            self.add_log("冰冷的玻璃内侧印着一只清晰的手印，下面用微弱磷光刻着：「你忘了带走我。」—— 校验码第 3 段：【 9K 】", "horror")
        elif oid == "core_plaque":
            self.add_log("核心机房地板在暗处透出一行极轻的字：「只有熄灭强光、找齐四段记忆的人，才能让回声回家。」", "clue")

    # ------------------------------------------------------------------
    # Puzzle Completion Callbacks
    # ------------------------------------------------------------------
    def on_breaker_solved(self) -> None:
        self.flags["power_restored"] = True
        self.glitch_ticks = 6
        self.add_log("整座地下四层发出沉闷的电流嗡鸣，主走廊与东侧【旧档案室】电磁门已通电解锁！", "success")
        self.add_log("远处走廊传来一声轻微的脚步回音...", "horror")
        self.update_visibility()

    def on_archive_safe_solved(self) -> None:
        self.flags["archive_unlocked"] = True
        self.flags["code_p2"] = True
        self.give_item("cracked_keycard")
        self.give_item("uv_filter")
        self.add_note(
            "code_p2",
            "核心校验码 [第 2 段]",
            "从档案柜 04 号事故磁带标签读取：7X。磁带记录称「回声」是站内恐惧记忆的字符投影。",
        )
        self.add_log("你把【紫外滤镜片】扣在手电前端！现在按 [F] 可切换「白光 / 紫外光 / 关灯」。", "success")
        self.add_log("同时发现核心校验码第 2 段：【 7X 】（已记入笔记 [L]）。现在可以用磁卡打开北侧监控室了！", "clue")

    def on_cctv_solved(self) -> None:
        self.flags["cctv_calibrated"] = True
        self.glitch_ticks = 14
        self.pending_cutscene = "eyes_flash"
        # Activate patrolling Echo in corridor!
        self.echo.active = True
        self.echo.stage = 2
        self.echo.room_id = "corridor"
        self.echo.x = 24
        self.echo.y = 7
        self.add_log("警报闪过一瞬：CAM-01 的画面里，你椅背后面突然多了一双盯着屏幕的眼睛！", "horror")
        self.add_log("南侧【观测镜厅】的气闸门已经解锁！注意：回声现在正在 B4 主走廊游荡。", "success")

    def on_core_unlocked(self) -> None:
        self.flags["core_unlocked"] = True
        self.flags["core_phases_done"] = True
        self.add_log("零号黑匣子已彻底解封！01~06 号值班员，全都是不同轮回里的你自己...", "horror")

    def can_reconcile(self) -> Tuple[bool, str]:
        if len(self.memories) < 4:
            return False, f"记忆残片不足 ({len(self.memories)}/4)！可按 ESC 退出终端，在各房间关灯或开紫外光找齐全部 4 份残片。"
        if self.light_mode != "off":
            return False, "强光正在排斥回声信号！请先按 ESC 退出终端，按 [F] 关闭手电筒后再执行 RECONCILE。"
        return True, "信号同步就绪"

    def choose_ending(self, ending_id: str) -> Tuple[bool, str]:
        if ending_id == "reconcile":
            ok, msg = self.can_reconcile()
            if not ok:
                return False, msg
        self.record_ending(ending_id)
        return True, ending_id

    # ------------------------------------------------------------------
    # Real-Time Tick: Battery, Sanity, Ambient Horror, Echo AI
    # ------------------------------------------------------------------
    def step_tick(self, paused: bool = False) -> None:
        if paused or self.active_ending is not None:
            return
        self.tick += 1
        if self.glitch_ticks > 0:
            self.glitch_ticks -= 1

        # 1. Flashlight battery drain (gentle, never frustrating; safe room doesn't drain!)
        if self.room_id != "duty_room":
            if self.light_mode == "white":
                self.battery = max(0.0, self.battery - 0.14)
            elif self.light_mode == "uv":
                self.battery = max(0.0, self.battery - 0.18)
            if self.battery <= 0.0 and self.light_mode != "off":
                self.light_mode = "off"
                self.glitch_ticks = 6
                self.add_log("手电筒闪烁两下熄灭了！回零号值班室充电座可以随时充满。", "horror")
                self.update_visibility()

        # 2. Holding breath stamina
        if self.holding_breath:
            self.breath_stamina = max(0.0, self.breath_stamina - 2.2)
            if self.breath_stamina <= 0.0:
                self.holding_breath = False
                self.add_log("你憋不住气了，猛地吸进一口冷空气！", "horror")
        else:
            self.breath_stamina = min(100.0, self.breath_stamina + 3.0)

        # 3. Sanity dynamics
        if self.room_id == "duty_room":
            # Safe room gently steadies sanity up to 75
            if self.sanity < 75.0:
                self.sanity = min(75.0, self.sanity + 0.12)
        else:
            if self.light_mode == "off" and not self.is_player_hidden():
                self.sanity = max(0.0, self.sanity - 0.08)

        # 4. Echo AI update
        self._update_echo()

        # 5. Subtle psychological whispers & micro-glitches
        if self.tick % 55 == 0 and self.room_id != "duty_room":
            if self.sanity < 72.0 and self.rng.random() < 0.45:
                msg = self.rng.choice(LOW_SANITY_WHISPERS).format(operator=self.operator_name)
                self.add_log(msg, "horror")
                if self.sanity < 45.0:
                    self.glitch_ticks = max(self.glitch_ticks, 3)

        # 6. Check SAN zero Bad Ending
        if self.sanity <= 0.0:
            self.record_ending("assimilated")

    def echo_distance(self) -> float:
        if not self.echo.active or self.echo.room_id != self.room_id:
            return 999.0
        return abs(self.echo.x - self.px) + abs(self.echo.y - self.py)

    def current_stress(self) -> float:
        """Compute heart-rate stress in [0.0, 1.0] for the live ECG wave."""
        san_stress = max(0.0, (100.0 - self.sanity) / 100.0) * 0.55
        dist = self.echo_distance()
        echo_stress = 0.0
        if dist < 14:
            echo_stress = max(0.0, (14.0 - dist) / 14.0) * 0.85
            if self.is_player_hidden():
                echo_stress *= 0.45
        dark_stress = 0.12 if (self.light_mode == "off" and self.room_id != "duty_room") else 0.0
        return min(1.0, max(san_stress, echo_stress) + dark_stress)

    def _update_echo(self) -> None:
        if not self.echo.active:
            return

        # Stage 1: brief eerie apparition in corridor — vanishes when illuminated!
        if self.echo.stage == 1:
            if self.room_id == "corridor":
                if self.visibility.get((self.echo.x, self.echo.y), 0.0) > 0.35 and self.light_mode != "off":
                    self.echo.active = False
                    self.glitch_ticks = 5
                    self.add_log("手电光扫过去的瞬间，那个身影化作一阵字符雪花消失了...", "horror")
            return

        # Stage 2+: patrols B4 corridor (never enters duty_room safe haven)
        if self.echo.room_id != "corridor":
            self.echo.room_id = "corridor"

        if self.echo.move_cooldown > 0:
            self.echo.move_cooldown -= 1
            return

        in_same_room = self.room_id == self.echo.room_id
        dist = self.echo_distance()

        # Detection logic: flashlight attracts Echo from afar; hidden in alcove with lights off makes you invisible!
        detect_range = 0
        if in_same_room and not self.is_player_hidden():
            if self.light_mode == "white":
                detect_range = 10
            elif self.light_mode == "uv":
                detect_range = 8
            else:
                detect_range = 4 if not self.holding_breath else 2

        if in_same_room and dist <= detect_range:
            if self.echo.alert_ticks == 0:
                self.add_log(self.rng.choice(ECHO_NEAR_WHISPERS), "horror")
            self.echo.alert_ticks = 14
            self.sanity = max(0.0, self.sanity - 0.35)
            target = (self.px, self.py)
            self.echo.move_cooldown = 4  # Chasing speed (fair, player can outmaneuver or hide!)
        else:
            if self.echo.alert_ticks > 0:
                self.echo.alert_ticks -= 1
            wp = self.echo.waypoints[self.echo.patrol_index % len(self.echo.waypoints)]
            if (self.echo.x, self.echo.y) == wp:
                self.echo.patrol_index = (self.echo.patrol_index + 1) % len(self.echo.waypoints)
                wp = self.echo.waypoints[self.echo.patrol_index]
            target = wp
            self.echo.move_cooldown = 7  # Slow stalking patrol

        self._step_echo_toward(target)
        self._check_echo_collision()

    def _step_echo_toward(self, target: Tuple[int, int]) -> None:
        tx, ty = target
        room = self.rooms[self.echo.room_id]
        candidates: List[Tuple[int, int]] = []
        dx = 0 if tx == self.echo.x else (1 if tx > self.echo.x else -1)
        dy = 0 if ty == self.echo.y else (1 if ty > self.echo.y else -1)
        if dx != 0:
            candidates.append((self.echo.x + dx, self.echo.y))
        if dy != 0:
            candidates.append((self.echo.x, self.echo.y + dy))
        # Fallback orthogonal detours around obstacles
        for odx, ody in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            pos = (self.echo.x + odx, self.echo.y + ody)
            if pos not in candidates:
                candidates.append(pos)

        for cx, cy in candidates:
            tile = room.tile_at(cx, cy)
            if tile not in ("#", "S", "=", "G", "D", "H"):
                self.echo.x, self.echo.y = cx, cy
                break

    def _check_echo_collision(self) -> None:
        if not self.echo.active or self.echo.stage < 2:
            return
        if self.room_id != self.echo.room_id:
            return
        if self.is_player_hidden():
            return
        if abs(self.echo.x - self.px) + abs(self.echo.y - self.py) <= 1:
            # Non-instant-kill psychological shock: drop SAN, play encounter flash, stagger back to safe room
            self.sanity = max(0.0, self.sanity - 34.0)
            self.glitch_ticks = 16
            if self.sanity <= 0.0:
                self.record_ending("assimilated")
                return
            self.pending_cutscene = "echo_catch"
            self.room_id = "duty_room"
            self.px, self.py = 15, 7
            self.facing = (0, -1)
            self.echo.x, self.echo.y = 25, 7
            self.echo.alert_ticks = 0
            self.add_log("[理智骤降 -34] 冰冷的字符影子穿过你的胸口！你踉跄退回了零号值班室...", "horror")
            self.update_visibility()

    def get_hint(self) -> str:
        return get_progressive_hint(self.flags, self.room_id, len(self.memories))
