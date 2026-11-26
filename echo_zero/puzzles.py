"""Interactive puzzle state machines (decoupled from curses for full automated testing)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class BreakerPuzzle:
    """Puzzle 1: Power Room voltage load balancing (+12V, >=3 switches, D ON, not B&F)."""

    labels: Tuple[str, ...] = ("A", "B", "C", "D", "E", "F")
    voltages: Tuple[int, ...] = (4, 7, -3, 5, 2, 8)
    states: List[bool] = field(default_factory=lambda: [False] * 6)
    cursor: int = 0
    feedback: str = "目标稳压：+12V。使用左右键移动，空格拨动开关，回车合闸校验。"
    solved: bool = False
    overload_flash: int = 0

    @property
    def current_voltage(self) -> int:
        return sum(v for on, v in zip(self.states, self.voltages) if on)

    @property
    def active_count(self) -> int:
        return sum(1 for on in self.states if on)

    def move(self, delta: int) -> None:
        self.cursor = (self.cursor + delta) % len(self.labels)

    def toggle(self, index: Optional[int] = None) -> None:
        idx = self.cursor if index is None else index
        if 0 <= idx < len(self.states):
            self.states[idx] = not self.states[idx]

    def submit(self) -> Tuple[bool, str]:
        # Check B (idx 1) and F (idx 5) short-circuit rule
        if self.states[1] and self.states[5]:
            self.states = [False] * 6
            self.overload_flash = 6
            self.feedback = "[短路跳闸] B(+7V) 与 F(+8V) 串联过载，保险丝熔断复位！"
            return False, self.feedback

        if self.active_count < 3:
            self.feedback = f"[电流不足] 仅合上 {self.active_count} 路开关，主干至少需要 3 路同时闭合。"
            return False, self.feedback

        if not self.states[3]:
            self.feedback = "[母线未通] D(+5V) 未闭合，无法向东侧旧档案室输电。"
            return False, self.feedback

        total = self.current_voltage
        if total != 12:
            self.feedback = f"[电压偏差] 当前输出 {total:+d}V，必须精准稳定在 +12V。"
            return False, self.feedback

        self.solved = True
        self.feedback = "[通电成功] 直流母线稳定输出 +12V！全站应急照明与东侧电磁门已激活。"
        return True, self.feedback


@dataclass
class ArchiveSafePuzzle:
    """Puzzle 2: 4-digit rotary dial safe in Old Archive Room (target: 7465)."""

    target: Tuple[int, int, int, int] = (7, 4, 6, 5)
    digits: List[int] = field(default_factory=lambda: [0, 0, 0, 0])
    cursor: int = 0
    feedback: str = "按「北 -> 东 -> 南 -> 西」输入四位密码。左右切换位，上下拨动，回车开锁。"
    solved: bool = False

    def move(self, delta: int) -> None:
        self.cursor = (self.cursor + delta) % 4

    def spin(self, delta: int) -> None:
        self.digits[self.cursor] = (self.digits[self.cursor] + delta) % 10

    def set_digit(self, value: int) -> None:
        if 0 <= value <= 9:
            self.digits[self.cursor] = value
            self.cursor = (self.cursor + 1) % 4

    def submit(self) -> Tuple[bool, str]:
        if tuple(self.digits) == self.target:
            self.solved = True
            self.feedback = "[咔哒] 四组机械锁芯同时咬合，沉重的档案柜门缓缓弹开！"
            return True, self.feedback
        digit_sum = sum(self.digits)
        if digit_sum != 22:
            self.feedback = f"[锁芯卡滞] 当前四位之和为 {digit_sum}，似乎不符合值班终端里的校验和规律..."
        else:
            self.feedback = "[未解锁] 校验和接近，但某一位数字的方位顺序不对。"
        return False, self.feedback


@dataclass
class CctvPuzzle:
    """Puzzle 3: 4-channel CRT surveillance anomaly detection (CAM-04 @ 307 MHz)."""

    target_cam: int = 4
    target_freq: int = 307
    selected_cam: int = 1
    freq: int = 300
    freq_buffer: str = ""
    feedback: str = "按 [1-4/上下] 切换频道，寻找时间倒流画面；按 [左右] 精调频点([ / ]粗调)，回车锁定。"
    solved: bool = False

    def select_cam(self, cam: int) -> None:
        if 1 <= cam <= 4:
            self.selected_cam = cam

    def adjust_freq(self, delta: int) -> None:
        self.freq_buffer = ""
        self.freq = max(100, min(999, self.freq + delta))

    def type_digit(self, ch: str) -> None:
        if ch.isdigit():
            self.freq_buffer = (self.freq_buffer + ch)[-3:]
            self.freq = int(self.freq_buffer)

    def backspace(self) -> None:
        if self.freq_buffer:
            self.freq_buffer = self.freq_buffer[:-1]
            self.freq = int(self.freq_buffer) if self.freq_buffer else 0

    def timestamp_for(self, cam_id: int, tick: int) -> str:
        """Normal cameras count forward; CAM-04 counts BACKWARDS!"""
        elapsed = (tick // 4) % 50
        if cam_id == self.target_cam:
            sec = 59 - elapsed
        else:
            sec = 10 + elapsed
        return f"02:14:{sec:02d}"

    def submit(self) -> Tuple[bool, str]:
        if self.selected_cam != self.target_cam:
            self.feedback = f"[校准无效] CAM-0{self.selected_cam} 的时间码正常递增，异常并不在这路频道。"
            return False, self.feedback
        if self.freq != self.target_freq:
            diff = abs(self.freq - self.target_freq)
            hint = "很接近谐振点了！" if diff <= 10 else "波形失真严重，留意画面里闪烁的谐振频点。"
            self.feedback = f"[失锁] 当前频点 {self.freq} MHz 未能锁住逆流信号。{hint}"
            return False, self.feedback

        self.solved = True
        self.feedback = "[锁定成功] 逆流频道已固定！南侧「观测镜厅」气闸门正在泄压开启..."
        return True, self.feedback


@dataclass
class CoreMainframePuzzle:
    """Puzzle 5: Core Mainframe 3-stage finale (code -> phase sync -> ending choice)."""

    target_code: str = "E07X9K"
    target_phases: Tuple[int, int, int] = (3, 6, 2)
    stage: str = "auth"  # 'auth' -> 'phase' -> 'choice'
    code_input: str = ""
    phases: List[int] = field(default_factory=lambda: [0, 1, 5])
    channel_cursor: int = 0
    choice_cursor: int = 0
    feedback: str = "请输入由 3 段组成的 6 位核心校验码（可按 ESC 退出并按 L 查阅笔记）。"

    def type_code_char(self, ch: str) -> None:
        if self.stage != "auth":
            return
        if ch.isalnum() and len(self.code_input) < 6:
            self.code_input += ch.upper()

    def backspace_code(self) -> None:
        if self.stage == "auth" and self.code_input:
            self.code_input = self.code_input[:-1]

    def submit_code(self) -> Tuple[bool, str]:
        if self.code_input.upper() == self.target_code:
            self.stage = "phase"
            self.feedback = "[验证通过] 进入阶段二：用上下选通道、左右移相位，把 3 条信号波完全对齐后按回车。"
            return True, self.feedback
        self.feedback = f"[校验拒绝] 输入「{self.code_input or '(空)'}」无效。三段码分别藏在配电室、旧档案室和镜厅玻璃上。"
        return False, self.feedback

    def move_channel(self, delta: int) -> None:
        if self.stage == "phase":
            self.channel_cursor = (self.channel_cursor + delta) % 3

    def shift_phase(self, delta: int) -> None:
        if self.stage == "phase":
            self.phases[self.channel_cursor] = (self.phases[self.channel_cursor] + delta) % 8

    def channel_locked(self, idx: int) -> bool:
        return self.phases[idx] == self.target_phases[idx]

    def all_phases_locked(self) -> bool:
        return all(self.channel_locked(i) for i in range(3))

    def submit_phases(self) -> Tuple[bool, str]:
        if self.all_phases_locked():
            self.stage = "choice"
            self.feedback = "[核心解锁] ECHO_ZERO 记忆缓冲区已敞开。请选择最终执行协议。"
            return True, self.feedback
        locked = sum(1 for i in range(3) if self.channel_locked(i))
        self.feedback = f"[相位未同步] 当前仅对齐 {locked}/3 路通道，请让下方波形与参考波完全重叠。"
        return False, self.feedback

    def move_choice(self, delta: int) -> None:
        if self.stage == "choice":
            self.choice_cursor = (self.choice_cursor + delta) % 3
