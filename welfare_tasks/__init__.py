# -*- coding: utf-8 -*-
"""
汽水音乐 iOS — 福利中心多任务自动赚金币
=========================================
独立工程，与 qishuiAScriptProject（看广告领时长）互不影响。

确认过的福利中心结构（屏幕 1170x2532，坐标按比例换算）：
  底部 Tab: 发现(116) / 听抖音(351) / 音乐(582) / 福利(816) / 我的(1049), y≈2356
  金币收益 1432 / 现金收益 1.09 / 免费听时长 30天, y≈550
  做任务赚金币 (228,1158)
    1) 听歌赚金币: 「领金币」按钮 (996,1312)，进度格 待领取180(466) / 15分钟180(635) / 30分钟360(805) / 30分钟1200(1006), y≈1500
    2) 逛街赚金币: 「去逛街」按钮 (998,1842)，浏览低价商品30秒得3663金币，每日15次
       进入页顶部「逛街得金币 / 浏览30秒可领3663金币」，右下角倒计时圈，满30秒自动领
    3) 看广告赚金币: 卡片 (290,2067)「看广告赚金币2140」，点卡片进广告 → 复用等倒计时+两步领取
    4) 开宝箱得金币: 宝箱图标 (990,2129)
    5) 红包雨: 非固定入口（探测8次未见），做探测式：全屏+下滑扫描，出现就做

技术栈：AScript iOS (Ocr.paddleocr 精准识别 / action.click / action.slide_up)
静音：与看广告脚本共用跨工程状态文件，退出/强杀均可通过「一键停止」恢复
"""

import os
import time
import traceback

from ascript.ios import action, system  # type: ignore
from ascript.ios.system import R, app_start, screen_size, notify  # type: ignore
from ascript.ios.screen import Ocr, FindImages  # type: ignore

Ocr.set_engine("vision")

# ============== 配置 ==============
APP_NAME = "汽水音乐"
APP_BUNDLE_ID = "com.soda.music"

# 任务开关（按需改 True/False）
ENABLE_LISTEN = True        # 听歌赚金币：点「领金币」领取已满足的时长档位
ENABLE_SHOP = True          # 逛街赚金币：浏览30秒自动领，每日15次
ENABLE_WATCH_AD = True      # 看广告赚金币：点卡片进广告 → 等倒计时 → 两步领取
ENABLE_BOX = True           # 开宝箱得金币
ENABLE_REDPACKET = True     # 红包雨：探测式（出现才做）

# 循环与超时
SHOP_MAX_ROUNDS = 16        # 逛街最多轮次（每日15次，多留1次判定用尽）
SHOP_BROWSE_SEC = 36        # 逛街单次浏览等待（30秒倒计时 + 6秒缓冲）
WATCH_AD_MAX_ROUNDS = 30    # 看广告最多轮次
AD_WAIT_TIMEOUT = 40        # 广告倒计时等待上限
MAX_IDLE_ROUNDS = 3         # 连续N轮没领到就判定该类任务当日额度用完

# 静音配置（与 qishuiAScriptProject 保持一致）
MUTE_AD_AUDIO = True
MUTE_BY_SPEAKER = True          # 优先点广告页「广告」标签旁的喇叭按钮（只静音这条广告）
MUTE_VOLUME_FALLBACK = False    # 找不到喇叭时才用音量键兜底（会改系统媒体音量，需退出恢复）
AD_MUTE_TPL = "ad_mute_icon.png"  # 静音态喇叭图标模板（带斜线）
AD_MUTE_TPL_PATH = None
HAS_AD_MUTE_TPL = False
_TPL_CHECKED = False
MUTE_PRESS_COUNT = 16           # 音量键兜底时连按「音量-」次数
RESTORE_PRESS_COUNT = 8         # 音量键兜底后退出时恢复档数
RESTORE_ON_EXIT = True
KEY_PRESS_INTERVAL = 0.08
MUTE_REPEAT_INTERVAL = 20   # 复查间隔（秒）；每条广告开始时都会重新检测
MUTE_STATE_FILE = None
_MUTE_APPLIED = False
_LAST_MUTE_TS = 0.0

MAX_CLOSE_TRIES = 2         # 同一类落地页最多点几次关闭（第三方页会拦截模拟点击）
_CLOSE_TRIES = {}           # 落地页关闭尝试计数

WELFARE_ENTERED = False     # 是否已成功进入福利中心

w, h = 0, 0


# ============== 工具函数 ==============
def log(msg):
    ts = time.strftime("%H:%M:%S", time.localtime())
    print(f"[{ts}] {msg}")


def safe_click(x, y, desc=""):
    try:
        log(f"点击 [{desc}] -> ({x:.0f}, {y:.0f})")
        action.click(x, y)
        time.sleep(0.8)
        return True
    except Exception as e:
        log(f"点击失败 [{desc}]: {e}")
        return False


def find(kw, rect=None):
    """Ocr.find 找文字，返回带 center_x/center_y 的 dict 或 None"""
    try:
        if rect:
            return Ocr.find(kw, rect=rect)
        return Ocr.find(kw)
    except Exception:
        return None


def find_paddle(pattern, rect, label=""):
    """paddleocr 正则精准查找，返回第一个命中"""
    try:
        rs = Ocr.paddleocr(rect=rect, pattern=pattern)
        if rs:
            for it in rs:
                cx, cy = it.get("center_x", 0), it.get("center_y", 0)
                if cx > 0 and cy > 0:
                    if label:
                        log(f"  [{label}] '{pattern}' -> '{it.get('text','')}' ({cx:.0f},{cy:.0f})")
                    return it
    except Exception as e:
        log(f"  paddle_find '{pattern}' 异常: {e}")
    return None


def tap_hit(hit, desc, wait=0.8):
    if not hit:
        return False
    cx, cy = hit.get("center_x", 0), hit.get("center_y", 0)
    ok = safe_click(cx, cy, desc)
    if ok and wait:
        time.sleep(wait)
    return ok


def rel(x_ratio, y_ratio):
    """按屏幕比例换算坐标"""
    return int(w * x_ratio), int(h * y_ratio)


# ============== 静音（与看广告脚本共用状态文件） ==============
def _mute_state_path():
    try:
        p = R.img("_")
        for _ in range(4):
            p = os.path.dirname(p)
        return os.path.join(p, ".qishui_mute_state")
    except Exception:
        return None


def _volume_key(down=True):
    names = (("KEY_volumedown", "KEY_VOLUME_DOWN", "KEY_VOLUMEDOWN") if down
             else ("KEY_VOLUMEUP", "KEY_VOLUME_UP"))
    for n in names:
        if hasattr(action, n):
            return getattr(action, n)
    return None


def _read_mute_state():
    global MUTE_STATE_FILE
    try:
        if not MUTE_STATE_FILE:
            MUTE_STATE_FILE = _mute_state_path()
        if MUTE_STATE_FILE and os.path.exists(MUTE_STATE_FILE):
            with open(MUTE_STATE_FILE, "r", encoding="utf-8") as f:
                return int((f.read() or "0").strip() or 0)
    except Exception:
        pass
    return 0


def _write_mute_state(count):
    global MUTE_STATE_FILE
    try:
        if not MUTE_STATE_FILE:
            MUTE_STATE_FILE = _mute_state_path()
        if MUTE_STATE_FILE:
            with open(MUTE_STATE_FILE, "w", encoding="utf-8") as f:
                f.write(str(count))
            return True
    except Exception as e:
        log(f"⚠️ 写入静音状态失败: {e}")
    return False


def _clear_mute_state():
    try:
        if MUTE_STATE_FILE and os.path.exists(MUTE_STATE_FILE):
            os.remove(MUTE_STATE_FILE)
    except Exception:
        pass


def _mute_tpl_ready():
    """懒加载「静音态喇叭图标」模板，返回是否可用"""
    global AD_MUTE_TPL_PATH, HAS_AD_MUTE_TPL, _TPL_CHECKED
    if not _TPL_CHECKED:
        _TPL_CHECKED = True
        try:
            AD_MUTE_TPL_PATH = R.img(AD_MUTE_TPL)
            HAS_AD_MUTE_TPL = os.path.exists(AD_MUTE_TPL_PATH)
        except Exception:
            HAS_AD_MUTE_TPL = False
        log(f"广告静音图标模板: {'✅ 已加载' if HAS_AD_MUTE_TPL else '❌ 缺失（只能盲点喇叭位置）'}")
    return HAS_AD_MUTE_TPL


def is_ad_muted():
    """广告页喇叭图标是否已是静音态（图标带斜线）→ 说明这条广告当前无声"""
    if not _mute_tpl_ready():
        return False
    try:
        res = FindImages.find(AD_MUTE_TPL_PATH, rect=[0, 0, w, int(h * 0.18)])
        return bool(res)
    except Exception:
        return False


def mute_ad_by_speaker():
    """点广告页「广告」标签旁的喇叭按钮静音。

    只静音当前这条广告，**不改系统媒体音量/铃声**，因此退出时也无需恢复。
    返回 True 表示已确认处于静音态。
    """
    # 1) 已是静音态（图标带斜线）→ 不用点，避免把声音点回来
    if is_ad_muted():
        log("  🔇 广告已是静音态（喇叭图标带斜线），无需点击")
        return True
    # 2) 定位「广告」标签（广告页的明确标志），喇叭在它右侧
    tx = ty = None
    try:
        rs = Ocr.paddleocr(rect=[0, 0, int(w * 0.60), int(h * 0.14)], pattern="广告")
        if rs:
            it = rs[0]
            tx = int(it.get("center_x", 0)) + int(w * 0.052)
            ty = int(it.get("center_y", 0))
    except Exception:
        pass
    if tx is None:
        # 没有「广告」标签说明不是广告页，不盲点，避免误触播放页元素
        log("  ⚠️ 未识别到「广告」标签，判定当前不是广告页，跳过喇叭静音")
        return False
    log(f"  定位到「广告」标签，点击其右侧喇叭按钮 ({tx},{ty})")
    action.click(tx, ty)
    time.sleep(1.2)
    # 3) 复查图标状态：变成静音态才算成功
    if is_ad_muted():
        log("  🔇 广告声音已关闭（点击喇叭按钮，未改动系统音量）")
        return True
    log("  ⚠️ 点击后未检测到静音态图标，可能位置偏差或该广告无此按钮")
    return False


def mute_ad_audio(force=False):
    """静音当前广告：优先点广告自带的喇叭按钮；音量键仅作可选兜底。

    _MUTE_APPLIED 表示「已确认静音」；失败后按 MUTE_REPEAT_INTERVAL 节流重试，
    避免每轮循环都跑一次 OCR。
    """
    global _MUTE_APPLIED, _LAST_MUTE_TS
    if not MUTE_AD_AUDIO:
        return
    now = time.time()
    if _MUTE_APPLIED:
        if not force or (now - _LAST_MUTE_TS) < MUTE_REPEAT_INTERVAL:
            return
    elif _LAST_MUTE_TS and (now - _LAST_MUTE_TS) < MUTE_REPEAT_INTERVAL:
        return
    _LAST_MUTE_TS = now

    # ===== 1) 首选：广告页喇叭按钮（只静音这条广告）=====
    if MUTE_BY_SPEAKER and mute_ad_by_speaker():
        _MUTE_APPLIED = True
        _LAST_MUTE_TS = time.time()
        # 喇叭方案不改系统音量；若状态文件存在（说明此前用过音量键兜底），保留它以便退出恢复
        return

    # ===== 2) 兜底：音量键（会改系统媒体音量，需退出恢复）=====
    if not MUTE_VOLUME_FALLBACK:
        log("  未找到喇叭按钮；音量键兜底已关闭（MUTE_VOLUME_FALLBACK=False），本轮不静音")
        return
    key = _volume_key(down=True)
    if key is None:
        log("⚠️ 无音量- 按键，跳过静音")
        return
    if _read_mute_state() <= 0:
        if not _write_mute_state(RESTORE_PRESS_COUNT if RESTORE_ON_EXIT else 0):
            log("⚠️ 状态文件不可写，跳过静音以避免无法恢复音量")
            return
    _MUTE_APPLIED = True
    pressed = 0
    try:
        for _ in range(MUTE_PRESS_COUNT):
            action.key_press(key)
            pressed += 1
            time.sleep(KEY_PRESS_INTERVAL)
        _LAST_MUTE_TS = time.time()
        time.sleep(1.2)
        log(f"🔇 声音已关闭（音量键兜底 ×{MUTE_PRESS_COUNT}）")
    except Exception as e:
        log(f"⚠️ 静音按键异常: {e}，回补 {pressed} 档")
        up = _volume_key(down=False)
        if up and pressed:
            for _ in range(pressed):
                try:
                    action.key_press(up)
                    time.sleep(KEY_PRESS_INTERVAL)
                except Exception:
                    break
        _clear_mute_state()
        _MUTE_APPLIED = False


def reset_ad_mute_flag():
    """新一条广告开始时调用：重置静音标记，让下一条广告重新检测喇叭状态"""
    global _MUTE_APPLIED, _LAST_MUTE_TS
    _MUTE_APPLIED = False
    _LAST_MUTE_TS = 0.0


def restore_ad_audio():
    if not RESTORE_ON_EXIT:
        return
    count = _read_mute_state()
    if count <= 0:
        _clear_mute_state()
        return
    key = _volume_key(down=False)
    if key is None:
        log("⚠️ 无音量+ 按键，无法自动恢复音量")
        return
    try:
        for _ in range(count):
            action.key_press(key)
            time.sleep(KEY_PRESS_INTERVAL)
        _clear_mute_state()
        log(f"🔊 媒体音量已恢复（音量+ ×{count}）")
    except Exception as e:
        log(f"⚠️ 恢复音量异常: {e}")


# ============== 启动 + 进入福利中心 ==============
def launch_app():
    log("=" * 50)
    log("阶段一：启动汽水音乐 App")
    try:
        cur = system.app_current()
        bid = str(getattr(cur, "bundle_id", "") or "")
        if "soda" in bid.lower() and not system.is_locked():
            log(f"✅ 汽水音乐已在前台（{bid}），无需启动")
            return True
        ok = False
        try:
            ok = app_start(bundle_id=APP_BUNDLE_ID)
        except Exception:
            pass
        if not ok:
            try:
                ok = app_start(name=APP_NAME)
            except Exception:
                pass
        log(f"App 启动指令结果: {ok}")
        time.sleep(6)
        cur = system.app_current()
        bid = str(getattr(cur, "bundle_id", "") or "")
        if "soda" in bid.lower():
            return True
        log(f"⚠️ 当前前台: {bid}，等待用户手动打开（最多3分钟）...")
        deadline = time.time() + 180
        while time.time() < deadline:
            cur = system.app_current()
            if "soda" in str(getattr(cur, "bundle_id", "")).lower() and not system.is_locked():
                log("✅ 检测到汽水音乐已打开")
                time.sleep(2)
                return True
            time.sleep(5)
        return False
    except Exception as e:
        log(f"启动 App 异常: {e}")
        return False


def close_popups(max_rounds=4):
    """关闭启动后的弹窗：开屏跳过 / 免费解锁 / 续费会员"""
    for i in range(max_rounds):
        # 开屏跳过（右上角）
        skip = find_paddle(r"跳过|跳\s*\d+", rel(0.75, 0.04) + rel(1.0, 0.12), "开屏跳过")
        if skip:
            tap_hit(skip, "开屏跳过", 1.5)
            continue
        # 免费解锁弹窗的 ×（右上角，弹窗在 y≈64%~74%）
        x_hit = find_paddle(r"[×✕✖]", rel(0.82, 0.64) + rel(1.0, 0.74), "免费解锁×")
        if x_hit:
            tap_hit(x_hit, "关闭弹窗×", 1.5)
            continue
        # 底部"元开通"续费弹窗 → 点上方遮罩
        sub = find_paddle(r"元开通", rel(0.044, 0.877) + rel(0.953, 0.963), "续费弹窗")
        if sub:
            safe_click(*rel(0.5, 0.30), "弹窗遮罩关闭")
            time.sleep(1.2)
            continue
        break


def enter_welfare():
    """从任意页面进入福利中心（底部 Tab「福利」）"""
    global WELFARE_ENTERED
    close_popups()
    # 优先 OCR 找底部「福利」
    rect_bottom = [0, int(h * 0.90), w, h]
    hit = find("福利", rect_bottom)
    if hit and hit.get("center_y", 0) > h * 0.90:
        tap_hit(hit, "底部福利Tab", 3)
    else:
        # 兜底：经验坐标 (816,2357) @1170x2532 = (0.70, 0.93)
        safe_click(*rel(0.70, 0.93), "底部福利Tab(经验坐标)")
        time.sleep(3)
    # 验证是否进入福利中心
    for _ in range(3):
        if is_in_welfare():
            WELFARE_ENTERED = True
            _CLOSE_TRIES.clear()
            log("✅ 已进入福利中心")
            return True
        time.sleep(1)
    log("⚠️ 未能确认进入福利中心，任务仍将尝试 OCR 定位")
    return False


def is_in_welfare():
    """判断是否已在福利中心：底部「福利」Tab 或首屏特征词。"""
    # 底部导航含「福利」（全屏找，因为 Tab 位置固定 y≈93%）
    hit = find("福利")
    if hit and hit.get("center_y", 0) > h * 0.90:
        return True
    # 首屏特征词（paddleocr 单条正则，"|" 在此引擎可能不支持，分开查）
    for kw in ["金币收益", "做任务赚金币", "免费听时长"]:
        try:
            rs = Ocr.paddleocr(rect=[0, int(h*0.15), w, int(h*0.30)], pattern=kw)
            if rs:
                return True
        except Exception:
            pass
    return False


def close_live_room():
    """关闭落地页：直播间 / 第三方广告 / App Store 详情页。
    这些页都不属于汽水音乐内部导航，需点页面自带的 × 关闭。
    - App Store 详情页：× 在左上角 (0.08, 0.09)
    - 直播间/广告页：× 在右上角 (0.94, 0.048)

    第三方页面（广告 WebView / 应用商店）常拦截 WDA 模拟点击，点了没反应。
    因此对同一类落地页最多尝试 MAX_CLOSE_TRIES 次，避免反复空点、误触广告。
    """
    # App Store 详情页特征：左上角 × + "App 内购买"/"获取"
    is_appstore = False
    try:
        rs = Ocr.paddleocr(rect=[0, int(h*0.10), w, int(h*0.35)], pattern=r"App 内购买|获取|评分")
        is_appstore = bool(rs)
    except Exception:
        pass
    # 直播间/广告页：右上角 ×
    is_overlay = False
    if not is_appstore:
        try:
            rs = Ocr.paddleocr(rect=[0, 0, w, int(h*0.25)], pattern=r"直播|说点什么|广告|领取成功")
            is_overlay = bool(rs)
        except Exception:
            pass
    if not is_appstore and not is_overlay:
        return False

    sig = "appstore" if is_appstore else "overlay"
    tries = _CLOSE_TRIES.get(sig, 0) + 1
    _CLOSE_TRIES[sig] = tries
    if tries > MAX_CLOSE_TRIES:
        log(f"  ⚠️ 落地页（{sig}）已尝试关闭 {tries-1} 次仍无效，"
            f"第三方页面可能拦截模拟点击，停止重试")
        return False

    if is_appstore:
        safe_click(*rel(0.08, 0.095), "关闭AppStore页×")
        time.sleep(1.5)
        log("  已关闭 App Store 详情页")
        return True
    safe_click(*rel(0.94, 0.048), "关闭广告页×")
    time.sleep(1.5)
    # 可能的退出确认
    for kw in ["确认退出", "退出", "确定"]:
        h1 = find(kw, [int(w*0.3), int(h*0.4), int(w*0.7), int(h*0.7)])
        if h1:
            tap_hit(h1, f"退出确认-{kw}", 1.2)
            break
    log(f"  已点击关闭落地页（第 {tries} 次）")
    return True


def return_to_welfare():
    """确保在福利中心：处理直播间/全屏页 → 底部Tab → 返回键"""
    if is_in_welfare():
        log("  已在福利中心")
        _CLOSE_TRIES.clear()
        return True
    for attempt in range(4):
        # 1) 直播间/全屏页：右上角 ×
        if close_live_room():
            time.sleep(1)
            if is_in_welfare():
                _CLOSE_TRIES.clear()
                return True
            continue
        # 2) 底部福利 Tab
        hit = find("福利", [0, int(h*0.90), w, h])
        if hit:
            tap_hit(hit, "底部福利Tab", 2)
        else:
            safe_click(*rel(0.70, 0.93), "底部福利Tab(经验坐标)")
            time.sleep(2)
        if is_in_welfare():
            _CLOSE_TRIES.clear()
            return True
        # 3) 左上角返回
        safe_click(*rel(0.05, 0.04), "返回键")
        time.sleep(1.5)
        if is_in_welfare():
            _CLOSE_TRIES.clear()
            return True
    return False


# ============== 任务1：听歌赚金币 ==============
def task_listen():
    log("\n" + "=" * 55)
    log("🎵 任务1：听歌赚金币（领金币按钮）")
    try:
        if not return_to_welfare():
            enter_welfare()
        hit = find("领金币")
        if not hit:
            log("  未找到「领金币」按钮（可能当前无满足条件的档位），跳过")
            return 0
        tap_hit(hit, "听歌领金币", 2)
        # 领取后可能弹确认，找「领取」「确定」
        confirm = None
        for kw in ["领取", "确定", "立即领取"]:
            confirm = find(kw, [int(w*0.2), int(h*0.3), int(w*0.8), int(h*0.75)])
            if confirm:
                break
        if confirm:
            tap_hit(confirm, "听歌领金币-确认", 1.5)
        log("  ✅ 听歌金币已领取")
        return 1
    except Exception as e:
        log(f"  ⚠️ 听歌任务异常: {e}")
        return 0


# ============== 任务2：逛街赚金币 ==============
def task_shop():
    log("\n" + "=" * 55)
    log("🛍️ 任务2：逛街赚金币（浏览30秒自动领，每日15次）")
    success = 0
    idle = 0
    try:
        if not return_to_welfare():
            enter_welfare()
        for rnd in range(1, SHOP_MAX_ROUNDS + 1):
            log(f"  ---- 逛街第 {rnd}/{SHOP_MAX_ROUNDS} 轮 ----")
            hit = find("去逛街")
            if not hit:
                # 尝试短词
                hit = find("逛街")
            if not hit:
                log(f"  未找到「去逛街」入口（当日次数可能已用完）")
                idle += 1
                if idle >= 2:
                    break
                time.sleep(2)
                continue
            tap_hit(hit, "去逛街", 3)
            # 逛街机制（经截图确认）：顶部「浏览30秒可领3663金币」+ 右下角倒计时圈，
            # 浏览满 30 秒金币自动到账，**不需要点任何领取按钮**。
            # 注意：落地页可能出现「领取成功 ×」或「领取奖励」，那是第三方下载诱导，
            # 点了会跳 App Store（真机验证过），所以逛街任务严禁点击这类按钮。
            mute_ad_audio(force=True)
            log(f"  浏览低价商品，等待 {SHOP_BROWSE_SEC} 秒（金币自动到账，不点任何领取按钮）...")
            time.sleep(SHOP_BROWSE_SEC)
            # 关闭可能的落地页（直播间 / 广告页 / App Store 详情页），返回福利中心
            close_live_room()
            return_to_welfare()
            success += 1
            idle = 0
            log(f"  ✅ 逛街第 {rnd} 轮完成，累计 {success} 次")
            time.sleep(1)
        log(f"  逛街任务结束，共完成 {success} 次")
        return success
    except Exception as e:
        log(f"  ⚠️ 逛街任务异常: {e}")
        traceback.print_exc()
        return success


# ============== 任务3：看广告赚金币 ==============
def claim_ad_reward():
    """两步领取：点右上角'领取成功' → 点弹窗'领取奖励'"""
    rect_claim_top = [int(w * 0.55), int(h * 0.03), w, int(h * 0.14)]
    rect_reward_btn = [int(w * 0.13), int(h * 0.25), int(w * 0.87), int(h * 0.70)]
    # 第一步
    hit1 = None
    deadline = time.time() + 20
    while time.time() < deadline:
        hit1 = find_paddle(r"领取成功", rect_claim_top, "领取成功")
        if hit1:
            break
        time.sleep(0.35)
    if not hit1:
        log("  [看广告] 20s 内未等到'领取成功'")
        return 0
    tap_hit(hit1, "领取成功", 0.6)
    # 第二步
    time.sleep(0.6)
    hit2 = None
    deadline = time.time() + 15
    while time.time() < deadline:
        hit2 = find_paddle(r"领取奖励", rect_reward_btn, "领取奖励")
        if hit2:
            break
        time.sleep(0.35)
    if not hit2:
        log("  [看广告] 15s 内未等到'领取奖励'弹窗")
        return 0
    tap_hit(hit2, "领取奖励", 1.5)
    return 1


def task_watch_ad():
    log("\n" + "=" * 55)
    log("📺 任务3：看广告赚金币（点卡片 → 看广告 → 领金币）")
    success = 0
    idle = 0
    try:
        if not return_to_welfare():
            enter_welfare()
        for rnd in range(1, WATCH_AD_MAX_ROUNDS + 1):
            log(f"  ---- 看广告第 {rnd}/{WATCH_AD_MAX_ROUNDS} 轮 ----")
            # 回到福利中心找卡片
            if not (find("看广告赚金币") or find("本次得")):
                return_to_welfare()
            hit = find("看广告赚金币")
            if not hit:
                hit = find("本次得")
            if not hit:
                log("  未找到「看广告赚金币」卡片")
                idle += 1
                if idle >= MAX_IDLE_ROUNDS:
                    break
                time.sleep(2)
                continue
            tap_hit(hit, "看广告赚金币卡片", 3)
            # 等广告倒计时（找'秒后可领奖励'或'领取成功'）
            mute_ad_audio(force=True)
            log(f"  等待广告倒计时（最多 {AD_WAIT_TIMEOUT}s）...")
            deadline = time.time() + AD_WAIT_TIMEOUT
            ad_ready = False
            while time.time() < deadline:
                if find_paddle(r"领取成功", [int(w*0.55), int(h*0.03), w, int(h*0.14)]):
                    ad_ready = True
                    break
                cd = find_paddle(r"秒后可领奖励", rel(0.70, 0.02) + rel(1.0, 0.15))
                if cd:
                    log(f"    倒计时: {cd.get('text','')}")
                time.sleep(3)
            if not ad_ready:
                log("  广告倒计时超时，本轮放弃")
                idle += 1
                if idle >= MAX_IDLE_ROUNDS:
                    break
                return_to_welfare()
                continue
            res = claim_ad_reward()
            if res == 1:
                success += 1
                idle = 0
                log(f"  ✅ 看广告第 {rnd} 轮领奖成功，累计 {success} 次")
                reset_ad_mute_flag()   # 下一条广告是独立实例，重新检测喇叭状态
            else:
                idle += 1
                log(f"  ⚠️ 看广告第 {rnd} 轮领奖失败（连续 {idle}/{MAX_IDLE_ROUNDS}）")
                if idle >= MAX_IDLE_ROUNDS:
                    break
            time.sleep(1)
        log(f"  看广告任务结束，共成功 {success} 次")
        return success
    except Exception as e:
        log(f"  ⚠️ 看广告任务异常: {e}")
        traceback.print_exc()
        return success


# ============== 任务4：开宝箱 ==============
def task_box():
    log("\n" + "=" * 55)
    log("🎁 任务4：开宝箱得金币")
    try:
        if not return_to_welfare():
            enter_welfare()
        hit = find("开宝箱")
        if not hit:
            log("  未找到「开宝箱」入口，跳过")
            return 0
        tap_hit(hit, "开宝箱", 3)
        # 找领取/开启按钮
        confirm = None
        for kw in ["开启宝箱", "开宝箱", "领取", "立即领取"]:
            confirm = find(kw, [int(w*0.15), int(h*0.35), int(w*0.85), int(h*0.85)])
            if confirm:
                break
        if confirm:
            tap_hit(confirm, "开宝箱-确认", 2)
        # 可能有广告，等一下
        time.sleep(3)
        log("  ✅ 开宝箱流程已执行")
        return 1
    except Exception as e:
        log(f"  ⚠️ 开宝箱任务异常: {e}")
        return 0


# ============== 任务5：红包雨（探测式） ==============
def task_redpacket():
    log("\n" + "=" * 55)
    log("🧧 任务5：红包雨（探测式，出现才做）")
    try:
        if not return_to_welfare():
            enter_welfare()
        # 全屏找
        hit = find("红包雨")
        if not hit:
            # 下滑扫描（action.slide_up 已验证可用）
            for i in range(6):
                try:
                    action.slide_up()
                except Exception:
                    break
                time.sleep(1.2)
                hit = find("红包雨")
                if hit:
                    log(f"  下滑第{i+1}屏发现红包雨入口")
                    break
        if not hit:
            log("  未发现红包雨入口（非常驻/限时活动），本次跳过")
            return 0
        tap_hit(hit, "红包雨入口", 3)
        # 红包雨通常是限时点击掉落的红包，扫描「开」「领取」「金币」并连点
        log("  红包雨进行中，扫描可点红包（15秒）...")
        deadline = time.time() + 15
        taps = 0
        while time.time() < deadline:
            clicked = False
            for kw in ["开", "领取", "金币", "红包"]:
                h = find(kw, [int(w*0.1), int(h*0.2), int(w*0.9), int(h*0.9)])
                if h:
                    tap_hit(h, f"红包雨-{kw}", 0.3)
                    taps += 1
                    clicked = True
                    break
            if not clicked:
                time.sleep(0.5)
        log(f"  ✅ 红包雨完成，点击 {taps} 次")
        return 1
    except Exception as e:
        log(f"  ⚠️ 红包雨任务异常: {e}")
        return 0


# ============== 主流程 ==============
def main():
    log("#" * 60)
    log("🎵 汽水音乐福利中心多任务脚本 启动")
    log(f"   任务开关: 听歌={ENABLE_LISTEN} 逛街={ENABLE_SHOP} 看广告={ENABLE_WATCH_AD} "
        f"宝箱={ENABLE_BOX} 红包雨={ENABLE_REDPACKET}")
    log("#" * 60)
    stats = {}
    try:
        init_ok = screen_size()
        global w, h
        w, h = init_ok or (1170, 2532)
        log(f"屏幕尺寸: {w} x {h}")

        if not launch_app():
            log("❌ 无法启动/打开汽水音乐，脚本终止")
            return
        # 第一步：先处理声音 —— 若当前在广告页（如开屏广告），立刻点喇叭静音
        mute_ad_audio()
        close_popups()
        if not enter_welfare():
            log("⚠️ 未能确认进入福利中心，任务将尽力而为")

        # 各任务独立执行，互不阻塞
        if ENABLE_LISTEN:
            try:
                stats["听歌"] = task_listen()
            except Exception as e:
                log(f"听歌任务未捕获异常: {e}")
        if ENABLE_SHOP:
            try:
                stats["逛街"] = task_shop()
            except Exception as e:
                log(f"逛街任务未捕获异常: {e}")
        if ENABLE_WATCH_AD:
            try:
                stats["看广告"] = task_watch_ad()
            except Exception as e:
                log(f"看广告任务未捕获异常: {e}")
        if ENABLE_BOX:
            try:
                stats["宝箱"] = task_box()
            except Exception as e:
                log(f"宝箱任务未捕获异常: {e}")
        if ENABLE_REDPACKET:
            try:
                stats["红包雨"] = task_redpacket()
            except Exception as e:
                log(f"红包雨任务未捕获异常: {e}")

        log("=" * 60)
        log(f"✅ 福利任务全部结束，统计: {stats}")
        try:
            notify(f"汽水福利任务完成: {stats}")
        except Exception:
            pass
    except Exception as e:
        log(f"❌ 脚本主流程异常: {e}")
        traceback.print_exc()
    finally:
        try:
            restore_ad_audio()
        except Exception as e:
            log(f"⚠️ 退出恢复音量异常: {e}")
        log("脚本退出")


main()
