#!/usr/bin/env python3
"""Entrypoint for ECHO_ZERO (零号回声) terminal ASCII horror puzzle game."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from echo_zero import __cn_title__, __title__, __version__
from echo_zero.app import launch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="play.py",
        description=f"{__title__} ({__cn_title__}) v{__version__} — 终端字符心理恐怖解谜游戏",
    )
    parser.add_argument("--no-intro", action="store_true", help="跳过开机自检过场直接进入值班室")
    parser.add_argument("--seed", type=int, default=None, help="指定随机种子（便于复现测试）")
    parser.add_argument("--version", action="version", version=f"{__title__} v{__version__}")
    args = parser.parse_args(argv)

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(f"{__title__} ({__cn_title__}) 需要在交互式终端 (TTY) 中运行。请在 Terminal / iTerm2 中执行: python3 play.py")
        return 1

    try:
        launch(base_dir=Path(__file__).resolve().parent, skip_intro=args.no_intro, seed=args.seed)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
