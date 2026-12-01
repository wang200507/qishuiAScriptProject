# -*- coding: utf-8 -*-
"""
恢复媒体音量（供电脑端「一键停止」脚本调用）
==========================================
背景：主脚本被 /api/model/stop 强制停止时不会执行 finally，
      媒体音量会停留在 0。本工程读取主脚本落盘的静音状态文件，
      按记录的档数连按「音量+」恢复，然后清除状态（幂等，可重复运行）。

注意：AScript 工程约定顶层直接执行，不要写 if __name__ == "__main__"。
"""
import os
import time

from ascript.ios import action  # type: ignore
from ascript.ios.system import R  # type: ignore

KEY_PRESS_INTERVAL = 0.08


def log(msg: str):
    print(f"[restore_volume] {msg}")


def _mute_state_path():
    """跨工程共享的状态文件：.../Documents/Projects/.qishui_mute_state"""
    try:
        p = R.img("_")
        # .../Projects/modules/<工程名>/res/img/_ → 上溯 4 级到 Projects
        for _ in range(4):
            p = os.path.dirname(p)
        return os.path.join(p, ".qishui_mute_state")
    except Exception as e:
        log(f"路径推导失败: {e}")
        return None


def _volume_up_key():
    for n in ("KEY_VOLUMEUP", "KEY_VOLUME_UP", "KEY_VOLUME_UP"):
        if hasattr(action, n):
            return getattr(action, n)
    return None


def main():
    state = _mute_state_path()
    if not state or not os.path.exists(state):
        log("无待恢复的静音状态，无需操作")
        return
    try:
        with open(state, "r", encoding="utf-8") as f:
            count = int((f.read() or "0").strip() or 0)
    except Exception as e:
        log(f"状态读取失败({e})，按默认 8 档恢复")
        count = 8

    if count <= 0:
        log("状态标记为 0，无需恢复")
        try:
            os.remove(state)
        except Exception:
            pass
        return

    key = _volume_up_key()
    if key is None:
        log("⚠️ 当前 AScript 版本无音量+ 按键，保留状态文件以便重试")
        return

    try:
        for _ in range(count):
            action.key_press(key)
            time.sleep(KEY_PRESS_INTERVAL)
    except Exception as e:
        log(f"⚠️ 音量+ 按键异常: {e}（状态保留，可再次运行本工程）")
        return

    try:
        os.remove(state)
    except Exception as e:
        log(f"⚠️ 清除状态文件失败: {e}")
    log(f"🔊 媒体音量已恢复（音量+ ×{count}），状态已清除")


main()
