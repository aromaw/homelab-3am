#!/usr/bin/env python3
"""
HOMELAB 3AM // 凌晨一点的 Homelab 救火模拟器（代号 3AM，班次 01:00 -> 06:00）
零依赖 Python 终端实时整活游戏（仅使用标准库 curses）。

玩法：
  python3 homelab_3am.py            # 启动救火模拟器
  python3 homelab_3am.py --excuse   # 随机生成一条今晚的甩锅借口
"""

from __future__ import annotations

import curses
import math
import random
import sys
import time
import unicodedata
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# 宽字符排版工具（仅使用稳定宽度的 ASCII 框线与标记，杜绝终端宽度错位）
# ---------------------------------------------------------------------------

def char_width(ch: str) -> int:
    if ord(ch) < 32 or unicodedata.combining(ch):
        return 0
    ea = unicodedata.east_asian_width(ch)
    return 2 if ea in ("W", "F") else 1


def disp_width(s: str) -> int:
    return sum(char_width(ch) for ch in s)


def clip_width(s: str, max_w: int, ellipsis: bool = True) -> str:
    if max_w <= 0:
        return ""
    if disp_width(s) <= max_w:
        return s
    if ellipsis and max_w >= 3:
        limit = max_w - 2
        out = []
        w = 0
        for ch in s:
            cw = char_width(ch)
            if w + cw > limit:
                break
            out.append(ch)
            w += cw
        return "".join(out) + ".."
    out = []
    w = 0
    for ch in s:
        cw = char_width(ch)
        if w + cw > max_w:
            break
        out.append(ch)
        w += cw
    return "".join(out)


def pad_width(s: str, target_w: int, align: str = "left") -> str:
    clipped = clip_width(s, target_w)
    w = disp_width(clipped)
    gap = max(0, target_w - w)
    if align == "right":
        return " " * gap + clipped
    if align == "center":
        left = gap // 2
        right = gap - left
        return " " * left + clipped + " " * right
    return clipped + " " * gap


def safe_addstr(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    max_y, max_x = win.getmaxyx()
    if y < 0 or y >= max_y or x >= max_x:
        return
    if x < 0:
        skip = -x
        idx = 0
        w = 0
        while idx < len(text) and w < skip:
            w += char_width(text[idx])
            idx += 1
        text = text[idx:]
        x = w - skip
        if x >= max_x:
            return
    avail = max_x - x
    if y == max_y - 1:
        avail -= 1  # 避开 curses 右下角写入限制
    if avail <= 0:
        return
    clipped = clip_width(text, avail, ellipsis=False)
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
    fill_blank: bool = False,
) -> None:
    if h < 2 or w < 4:
        return
    top = "+" + "-" * (w - 2) + "+"
    bot = "+" + "-" * (w - 2) + "+"
    safe_addstr(win, y, x, top, border_attr)
    safe_addstr(win, y + h - 1, x, bot, border_attr)
    blank = " " * (w - 2)
    for row in range(y + 1, y + h - 1):
        safe_addstr(win, row, x, "|", border_attr)
        if fill_blank:
            safe_addstr(win, row, x + 1, blank, 0)
        safe_addstr(win, row, x + w - 1, "|", border_attr)
    if title:
        t = f" {clip_width(title, w - 6)} "
        safe_addstr(win, y, x + 2, t, title_attr or border_attr)


# ---------------------------------------------------------------------------
# 喜剧文案与事件池（全部避免 Ambiguous 宽度符号与 Emoji）
# ---------------------------------------------------------------------------

LOADING_TIPS = [
    "提示：90% 的故障重启能解决，剩下 10% 需要重启两次。",
    "提示：凌晨一点『顺手升个级』，等于提前预约通宵。",
    "提示：如果一切监控都绿了，那多半是监控自己挂了。",
    "提示：不可能是 DNS。绝对不是 DNS。...好吧就是 DNS。",
    "提示：chmod 777 不能解决人生问题，但能立刻让报错闭嘴。",
    "提示：认真排查 [F] 需要 2 秒读栈，同时着火时得先想清楚救谁。",
    "提示：冰美式连喝会上头手抖，药效过了困意还会反噬。",
]

EXCUSES = [
    "不是我改坏的，是宇宙射线刚好翻转了内存里那个 bit。",
    "本地跑得好好的，说明是机房风水有问题。",
    "我只是顺手更新了一个小版本，没想到作者重写了整个宇宙。",
    "DNS 缓存还没刷新，咱们先睡一觉明天再看。",
    "这是特性（Feature），不是故障：系统主动进入赛博休眠节能模式。",
    "刚才路过的猫精准踩中了 Ctrl+C，建议给猫开一张工单。",
    "上游云厂商刚刚打了个喷嚏，我的 Homelab 跟着感冒了。",
    "文档里写着『生产环境请勿使用』，但这是我家，算家庭环境。",
]

# 每条告警: (文案, 基础每秒掉血, 偏向处理方式: "F" | "R" | "D")
INCIDENTS: dict[str, list[tuple[str, float, str]]] = {
    "DNS": [
        ("解析突然失忆：全世界都成了 NXDOMAIN", 5.6, "D"),
        ("FakeIP 缓存把自己绕晕了，正在原地转圈", 5.1, "D"),
        ("上游 8.8.8.8 拒绝和你的路由器说话", 5.4, "D"),
        ("内网域名指向了邻居家的智能电饭煲", 4.8, "D"),
        ("永远是 DNS：连它自己都不知道为什么挂了", 6.0, "D"),
        ("systemd-resolved 和 dnsmasq 在 53 端口打起来了", 5.5, "D"),
        ("TTL 设成了 999999 秒，错误解析已经焊死在全家设备上", 5.0, "D"),
    ],
    "DOCKER": [
        ("某轻量博客容器正在吞噬 98% 内存并学会了自我怀疑", 5.8, "R"),
        ("Watchtower 半夜自动拉了 latest，炸得非常优雅", 6.2, "F"),
        ("容器陷入 CrashLoopBackOff，像极了你的作息", 5.3, "R"),
        ("overlay2 塞满了 400GB 日志，全在循环打印 'ok'", 5.6, "F"),
        ("compose.yaml 少了一个空格，整个集群开始哲学沉思", 5.0, "F"),
        ("容器内进程全部变成 defunct 僵尸，kill -9 都不理你", 5.7, "R"),
        ("docker0 网桥突然失联，容器们开始各自宣布独立", 5.4, "R"),
    ],
    "PROXY": [
        ("玄学隧道延迟飙到 9999ms，数据包改为徒步送信", 5.5, "R"),
        ("路由表把本地流量发去绕地球三圈再回来", 5.3, "F"),
        ("规则集更新后，把你自己的 SSH 一起拉黑了", 6.1, "F"),
        ("神秘断流：ping 得通但啥都打不开，主打一个薛定谔", 5.2, "R"),
        ("配置文件里多了一个中文全角分号，正在无声抗议", 5.7, "F"),
        ("分流规则把内网 NAS 判定成了海外流媒体", 5.1, "F"),
        ("守护进程卡死在半开连接上，CPU 占满 100% 装忙碌", 5.8, "R"),
    ],
    "NAS": [
        ("4 号硬盘发出清脆的『咔哒』声，像在给你打节拍", 6.1, "F"),
        ("自动追番脚本把 4K 原盘全下到了系统盘", 5.6, "F"),
        ("RAID 重建预计剩余时间：47 天 13 小时", 5.0, "F"),
        ("邻居连上 WiFi 开始疯狂备份 8K 婚礼录像", 5.2, "R"),
        ("Samba 拒绝挂载，理由是『你配吗』", 4.9, "R"),
        ("NFS 客户端集体卡成 D 状态，连 ls 都要等明年", 5.7, "R"),
        ("快照清理任务忘了跑，根分区剩余空间 0 字节", 5.9, "F"),
    ],
    "SSL": [
        ("证书还有 3 秒过期，Let's Encrypt 问你是不是机器人", 5.9, "F"),
        ("ACME 续期脚本静默失败了 89 天，今天给你一个惊喜", 5.6, "F"),
        ("浏览器弹出大红锁，建议你立刻逃离自己的网站", 5.3, "F"),
        ("时钟漂移到了 1970 年，证书认为你来自未来", 5.5, "R"),
        ("反代把 HTTP 重定向给了自己，形成永动机", 5.7, "F"),
        ("Nginx reload 之后忘了载入新私钥，开始疯狂 502", 5.4, "R"),
        ("HSTS 已经预加载，现在连跳过警告按钮都没了", 5.8, "F"),
    ],
    "UPS": [
        ("UPS 突然开始『滴滴滴』尖叫，吵醒了半栋楼", 6.2, "R"),
        ("负载 103%：因为你顺手把烧水壶也插在机柜排插上了", 6.4, "F"),
        ("电池健康度显示 -1%，正在靠信念供电", 5.4, "F"),
        ("市电闪断 0.2 秒，只有 UPS 自己重启了", 5.6, "R"),
        ("散热风扇起飞，机柜听起来像波音 737 准备滑跑", 5.1, "R"),
        ("NUT 监控守护进程失联，一直在群里刷屏『即将断电』", 5.5, "R"),
        ("温度传感器报 92C，其实是防尘网里长出了一只毛毡猫", 5.7, "F"),
    ],
}

HINT_LABEL = {
    "F": "[宜F]",
    "R": "[宜R]",
    "D": "[宜D]",
}

TEMPTATIONS = [
    ("内心弹幕：要不趁现在把整台机器重装成 NixOS？", "折腾之魂觉醒！你顺手开始写 flake.nix！"),
    ("内心弹幕：内核有个小版本更新，5 分钟搞定！", "你敲下了升级命令，祈祷别黑屏吧！"),
    ("内心弹幕：把 3 个 Docker 迁到 K8s 才显得专业吧？", "你启动了单节点 k3s，风扇瞬间起飞！"),
    ("内心弹幕：听说给路由器换个测试版固件能快 2ms！", "测试版固件刷入中，心脏跟着指示灯一起闪！"),
    ("内心弹幕：顺手把所有密码轮换一遍顺便改改防火墙？", "防火墙规则已重载 -- 等等，SSH 怎么卡住了？！"),
]

SO_OUTCOMES = [
    ("godmode", "远古神谕生效！2014 年高赞回答居然全机柜回血 +30%！"),
    ("matrix", "命令跑出了黑客帝国代码雨！虽然看不懂，但服务修好了！"),
    ("cat_dance", "终端里突然钻出一只跳舞的猫，理智 +20！"),
    ("deprecated", "报错：`command deprecated since 2016`。白敲了，理智 -6。"),
    ("miner", "服务确实好了，但后台多了一个叫 `totally-not-miner` 的进程（技术债 +28）。"),
    ("oops", "评论区第 47 楼说『千万别在生产环境跑这句』 -- 你刚跑完。"),
]

TYPO_COMMANDS = [
    "systmectl rsetart",
    "chmdo 777 /etcc",
    "dockre ps --plz",
    "tail -f /dev/null",
    "git push --focre",
]


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class ServiceNode:
    key: str
    name: str
    nickname: str
    hp: float = 100.0
    incident: str = ""
    preferred_action: str = ""  # "F" | "R" | "D" | ""
    last_incident: str = ""
    drain_rate: float = 0.0
    reboot_cd: float = 0.0
    blink_phase: float = 0.0

    @property
    def state(self) -> str:
        if self.hp <= 0:
            return "DEAD"
        if self.incident and self.hp < 50:
            return "FIRE"
        if self.incident or self.hp < 75:
            return "WARN"
        return "OK"


@dataclass
class GameState:
    nodes: list[ServiceNode] = field(default_factory=list)
    selected: int = 0

    # 游戏时钟：从 01:00 撑到 06:00（5 游戏小时 = 300 游戏分钟，现实约 100 秒）
    sim_minutes: float = 0.0
    target_minutes: float = 300.0

    # 玩家体征
    sanity: float = 100.0
    sleepiness: float = 12.0
    tech_debt: float = 0.0
    bpm: float = 74.0

    # 咖啡后劲与反噬
    coffee_crash_pending: float = 0.0  # 倒计时结束后进入反弹
    coffee_crash_timer: float = 0.0    # 正在经历困意反弹的剩余秒数
    jitter_slips: int = 0

    # F 认真排查读条状态（占用时间，期间无法处理其他节点，但可按 X 中断）
    debug_node_idx: int | None = None
    debug_remaining: float = 0.0
    debug_total: float = 0.0

    # 分数与彩蛋计时器
    score: int = 0
    overclock_timer: float = 0.0  # 折腾双倍积分
    matrix_timer: float = 0.0     # 黑客帝国彩蛋特效
    dance_cat_timer: float = 0.0  # 跳舞猫治愈彩蛋
    flash_msg: str = ""
    flash_timer: float = 0.0

    # 流浪电子猫事件
    cat_active: bool = False
    cat_x: float = 0.0
    cat_dir: int = 1
    cat_poke_cd: float = 0.0
    cat_pokes_this_visit: int = 0

    # 折腾之魂弹窗
    temptation_text: str = ""
    temptation_accept_log: str = ""
    temptation_timer: float = 0.0

    # 调度计时器与波次
    next_incident_cd: float = 2.0
    next_cat_cd: float = 18.0
    next_tempt_cd: float = 24.0
    dawn_surge_done: bool = False

    # 健康度与绿灯率统计
    total_ticks: int = 0
    all_green_ticks: int = 0
    health_sum: float = 0.0

    # 去重记录：每个节点本局已用过的告警文案
    used_incidents: dict[str, set[str]] = field(default_factory=dict)

    # 复盘行为统计
    total_actions: int = 0
    incidents_fixed: int = 0
    debug_fixes: int = 0
    debug_aborts: int = 0
    reboots: int = 0
    dead_revives: int = 0
    chmod_777s: int = 0
    dns_blames: int = 0
    dns_crits: int = 0
    coffees: int = 0
    so_rolls: int = 0
    cats_petted: int = 0
    cat_incidents_caused: int = 0
    temptations_accepted: int = 0
    temptations_resisted: int = 0
    debt_boomerangs: int = 0
    quit_early: bool = False

    # 日志流: (ts, text, color_id)
    logs: list[tuple[str, str, int]] = field(default_factory=list)

    # 结局状态
    game_over: bool = False
    victory: bool = False
    end_reason: str = ""

    def clock_str(self) -> str:
        total = int(60 + self.sim_minutes)  # 从 01:00 开始
        hh = (total // 60) % 24
        mm = total % 60
        return f"{hh:02d}:{mm:02d}"

    def avg_health_pct(self) -> float:
        if self.total_ticks <= 0:
            return 100.0
        return (self.health_sum / self.total_ticks) * 100.0

    def green_pct(self) -> float:
        if self.total_ticks <= 0:
            return 100.0
        return (self.all_green_ticks / self.total_ticks) * 100.0

    def add_log(self, msg: str, color: int = 7) -> None:
        ts = self.clock_str()
        self.logs.append((ts, msg, color))
        if len(self.logs) > 80:
            self.logs = self.logs[-80:]

    def notify(self, msg: str, duration: float = 2.8) -> None:
        self.flash_msg = msg
        self.flash_timer = duration


def create_initial_state() -> GameState:
    nodes = [
        ServiceNode("1", "DNS", "永远的背锅侠", blink_phase=0.1),
        ServiceNode("2", "DOCKER", "内存吞噬兽", blink_phase=0.8),
        ServiceNode("3", "PROXY", "玄学加密隧道", blink_phase=1.5),
        ServiceNode("4", "NAS", "47TB 学习资料", blink_phase=2.2),
        ServiceNode("5", "SSL", "3秒后过期", blink_phase=2.9),
        ServiceNode("6", "UPS", "半夜尖叫机", blink_phase=3.6),
    ]
    st = GameState(nodes=nodes)
    st.add_log("凌晨 01:00，你准备合上笔记本去睡觉...", 6)
    st.add_log("手机突然震动：Prometheus 发来 14 条未读告警。", 3)
    st.add_log("提示：按告警后的 [宜F/宜R/宜D] 选策，宕机只能 [R] 拉起，[Q] 提前收工复盘。", 7)
    return st


# ---------------------------------------------------------------------------
# 游戏核心逻辑
# ---------------------------------------------------------------------------

def pick_incident_for_node(st: GameState, node: ServiceNode) -> tuple[str, float, str]:
    pool = INCIDENTS[node.name]
    used = st.used_incidents.setdefault(node.name, set())
    unused = [item for item in pool if item[0] not in used]
    if unused:
        chosen = random.choice(unused)
    else:
        non_repeat = [item for item in pool if item[0] != node.last_incident]
        chosen = random.choice(non_repeat or pool)
    used.add(chosen[0])
    node.last_incident = chosen[0]
    return chosen


def trigger_incident(
    st: GameState,
    forced_idx: int | None = None,
    log_prefix: str = "[告警]",
) -> ServiceNode | None:
    candidates = [i for i, n in enumerate(st.nodes) if not n.incident and n.hp > 0]
    if forced_idx is not None and 0 <= forced_idx < len(st.nodes):
        idx = forced_idx
        if st.nodes[idx].hp <= 0:
            return None
    elif candidates:
        idx = random.choice(candidates)
    else:
        alive = [i for i, n in enumerate(st.nodes) if n.hp > 0]
        if not alive:
            return None
        idx = random.choice(alive)

    node = st.nodes[idx]
    msg, base_drain, pref = pick_incident_for_node(st, node)
    progress = min(1.4, st.sim_minutes / 260.0)
    node.incident = msg
    node.preferred_action = pref
    node.drain_rate = base_drain * (0.85 + 0.40 * progress)
    node.hp = max(14.0, node.hp - random.uniform(8, 15))
    st.add_log(f"{log_prefix} {node.name} {HINT_LABEL[pref]}: {msg}", 1)
    return node


def check_tech_debt_boomerang(st: GameState) -> None:
    if st.tech_debt < 100.0:
        return
    st.tech_debt = 32.0
    st.debt_boomerangs += 1
    st.sanity = max(0.0, st.sanity - 12.0)
    st.add_log("【历史回旋镖】你刚才 chmod 777 埋的雷全炸了！多个服务同时起火！", 1)
    st.notify("[!] 技术债爆雷！历史回旋镖击中了你的机柜！", 3.4)
    alive_idxs = [i for i, n in enumerate(st.nodes) if n.hp > 0]
    targets = random.sample(alive_idxs, k=min(3, len(alive_idxs)))
    for idx in targets:
        trigger_incident(st, forced_idx=idx, log_prefix="[回旋镖]")


def add_score(st: GameState, pts: int) -> int:
    mult = 2 if st.overclock_timer > 0 else 1
    gained = pts * mult
    st.score += gained
    return gained


def finish_debug_task(st: GameState) -> None:
    idx = st.debug_node_idx
    st.debug_node_idx = None
    st.debug_remaining = 0.0
    st.debug_total = 0.0
    if idx is None:
        return
    node = st.nodes[idx]
    if node.hp <= 0:
        st.add_log(f"[排查失败] 读完日志抬头一看，{node.name} 已经宕机躺平，只能按 R 重启了！", 1)
        return

    pref = node.preferred_action
    node.hp = min(100.0, node.hp + 54.0)
    st.tech_debt = max(0.0, st.tech_debt - 10.0)
    st.debug_fixes += 1

    if node.incident:
        node.incident = ""
        node.preferred_action = ""
        node.drain_rate = 0.0
        st.incidents_fixed += 1
        st.sanity = min(100.0, st.sanity + 5.0)
        if pref == "F":
            gained = add_score(st, 200)
            st.add_log(f"[排查完成] 看懂了 {node.name} 的 800 行报错栈并根治！(债务-10, +{gained}分)", 2)
        elif pref == "R":
            gained = add_score(st, 135)
            st.add_log(f"[排查完成] 翻完 {node.name} 日志发现是进程死锁，早知道直接 R 了！(债务-10, +{gained}分)", 6)
        else:
            gained = add_score(st, 150)
            st.add_log(f"[排查完成] 手动抓包修好了 {node.name}（其实按 D 甩锅更快）(债务-10, +{gained}分)", 6)
    else:
        gained = add_score(st, 45)
        st.add_log(f"[排查完成] 顺手清理了 {node.name} 的僵尸进程，技术债 -10 (+{gained}分)。", 6)


def abort_debug_task(st: GameState, reason: str) -> None:
    if st.debug_node_idx is None:
        return
    node = st.nodes[st.debug_node_idx]
    st.debug_node_idx = None
    st.debug_remaining = 0.0
    st.debug_total = 0.0
    st.debug_aborts += 1
    st.add_log(f"[中断排查] 你扔下了 {node.name} 的日志：{reason}", 3)


def trigger_early_quit(st: GameState) -> None:
    st.game_over = True
    st.victory = False
    st.quit_early = True
    st.end_reason = f"凌晨 {st.clock_str()} 你主动按下 Q 提前跑路：『爱咋咋地，我先睡了。』"


def _maybe_caffeine_slip(st: GameState, ch: int) -> tuple[bool, int]:
    """心率 > 165 时有 18% 概率真实滑键：要么按错到相邻节点，要么敲出胡话废掉本次按键。"""
    if st.bpm <= 165.0:
        return False, st.selected
    if random.random() >= 0.18:
        return False, st.selected

    st.jitter_slips += 1
    if random.random() < 0.5:
        typo = random.choice(TYPO_COMMANDS)
        st.sanity = max(0.0, st.sanity - 3.0)
        st.add_log(f"[手抖滑键] 心率 {int(st.bpm)} 手一哆嗦打出了 `{typo}`，白按一下！(理智-3)", 5)
        st.notify("[手抖] 咖啡因过载，敲错了命令！", 1.8)
        return True, st.selected

    offset = random.choice([-1, 1])
    orig_name = st.nodes[st.selected].name
    slipped_idx = (st.selected + offset) % len(st.nodes)
    st.selected = slipped_idx
    new_name = st.nodes[slipped_idx].name
    st.add_log(f"[手抖滑键] 心率 {int(st.bpm)} 手一滑，想操作 {orig_name} 结果按到了 {new_name}！", 5)
    return False, slipped_idx


def handle_action(st: GameState, ch: int) -> None:
    # 中途按 Q：进入复盘结算页，而不是直接退出 shell
    if ch in (ord("q"), ord("Q")):
        trigger_early_quit(st)
        return

    # 选节点始终可用（方便提前瞄准下一个火点）
    if ch in (ord("1"), ord("2"), ord("3"), ord("4"), ord("5"), ord("6")):
        st.selected = ch - ord("1")
        return
    if ch in (curses.KEY_UP, ord("k"), ord("K")):
        st.selected = (st.selected - 1) % len(st.nodes)
        return
    if ch in (curses.KEY_DOWN, ord("j"), ord("J")):
        st.selected = (st.selected + 1) % len(st.nodes)
        return

    # 按 X 中断正在进行的 F 排查
    if ch in (ord("x"), ord("X"), 27):
        if st.debug_node_idx is not None:
            st.total_actions += 1
            abort_debug_task(st, "紧急切去救别的火！")
        return

    # 撸猫送走（随时可按，不打断排查）
    if ch in (ord("p"), ord("P")):
        st.total_actions += 1
        if st.cat_active:
            st.cat_active = False
            st.cat_pokes_this_visit = 0
            st.cats_petted += 1
            st.sanity = min(100.0, st.sanity + 12.0)
            gained = add_score(st, 170)
            st.add_log(f"[撸猫] 你熟练地顺毛送走了电子猫（理智+12，得分+{gained}）", 2)
            st.notify("[CAT] 猫咪呼噜噜地离开了你的键盘！", 2.2)
        else:
            st.add_log("你对着空气撸了两下，困意稍微加重了一点。", 7)
        return

    # 处理折腾之魂弹窗（实时不暂停，随时可做决定）
    if st.temptation_timer > 0 and ch in (ord("y"), ord("Y"), ord("n"), ord("N")):
        st.total_actions += 1
        if ch in (ord("y"), ord("Y")):
            st.temptations_accepted += 1
            st.overclock_timer = 16.0
            st.sanity = min(100.0, st.sanity + 14.0)
            st.sleepiness = max(0.0, st.sleepiness - 10.0)
            st.tech_debt = min(100.0, st.tech_debt + 16.0)
            st.add_log(st.temptation_accept_log + " (16秒双倍积分，2个服务着火！)", 5)
            st.notify("[2x] 折腾模式启动！双倍积分 x2（后果自负）", 3.0)
            for _ in range(2):
                trigger_incident(st, log_prefix="[折腾]")
            check_tech_debt_boomerang(st)
        else:
            st.temptations_resisted += 1
            st.sanity = min(100.0, st.sanity + 6.0)
            gained = add_score(st, 90)
            st.add_log(f"[克制] 你按住了想折腾的手。成年人的克制！（+{gained}分）", 2)
            st.notify("[OK] 克制成功：今晚绝不碰新架构！", 2.0)
        st.temptation_timer = 0.0
        st.temptation_text = ""
        return

    # [C] 冰美式续命（连续喝或总量高会有心率飙升和困意反弹）
    if ch in (ord("c"), ord("C")):
        st.total_actions += 1
        st.coffees += 1
        relief = max(16.0, 32.0 - max(0, st.coffees - 3) * 3.5)
        st.sleepiness = max(0.0, st.sleepiness - relief)
        st.sanity = min(100.0, st.sanity + (6.0 if st.coffees <= 4 else 2.0))
        bpm_spike = 32.0 + min(26.0, max(0, st.coffees - 2) * 6.5)
        if st.bpm > 115.0:
            bpm_spike += 10.0  # 连续猛灌叠加心率
        st.bpm = min(210.0, st.bpm + bpm_spike)
        # 连续猛灌（心率已高）或总量 >= 4 杯起，药效结束后会有困意反弹
        if st.coffees >= 4 or st.bpm >= 145.0:
            st.coffee_crash_pending = max(st.coffee_crash_pending, 12.0)
        if st.coffee_crash_timer > 0:
            st.coffee_crash_timer = 0.0
            st.add_log("[硬扛] 你用新一杯冰美式强行压住了困意反弹（心率狂飙）！", 5)
        if st.bpm > 165.0:
            st.add_log(
                f"[咖啡因过载] 第 {st.coffees} 杯！心率 {int(st.bpm)} BPM，开始手抖滑键！",
                5,
            )
            st.notify("[手抖] 咖啡因过载！操作可能滑键！", 2.5)
        else:
            st.add_log(
                f"[续命] 第 {st.coffees} 杯冰美式：困意 -{int(relief)}%，心率升至 {int(st.bpm)} BPM。",
                6,
            )
        return

    # 仅处理节点操作键
    if ch not in (
        ord("r"), ord("R"),
        ord("f"), ord("F"),
        ord("g"), ord("G"),
        ord("d"), ord("D"),
        ord("s"), ord("S"),
    ):
        return

    st.total_actions += 1

    # 正在排查 F 时，不能同时处理其他节点（提示可按 X 中断）
    if st.debug_node_idx is not None:
        busy_name = st.nodes[st.debug_node_idx].name
        st.notify(
            f"正在排查 {busy_name} 日志 (剩 {st.debug_remaining:.1f}s)，按 [X] 可中断！",
            1.6,
        )
        return

    # 心率 > 165 触发真实手抖滑键
    wasted, target_idx = _maybe_caffeine_slip(st, ch)
    if wasted:
        return
    node = st.nodes[target_idx]

    # [R] 重启大法（宕机节点唯一复活手段；[宜R] 最划算；对 [宜F] 有少量债务；保留误伤风险）
    if ch in (ord("r"), ord("R")):
        if node.reboot_cd > 0:
            st.notify(f"{node.name} 正在 systemd 重启中，别催它！", 1.5)
            return
        st.reboots += 1
        node.reboot_cd = 1.5

        if node.state == "DEAD":
            node.hp = random.uniform(54.0, 68.0)
            node.incident = ""
            node.preferred_action = ""
            node.drain_rate = 0.0
            st.dead_revives += 1
            st.incidents_fixed += 1
            gained = add_score(st, 150)
            st.add_log(f"[重启复活] 把宕机的 {node.name} 从鬼门关拉回来了！(HP {int(node.hp)}%, +{gained}分)", 2)
        elif node.incident:
            pref = node.preferred_action
            node.incident = ""
            node.preferred_action = ""
            node.drain_rate = 0.0
            st.incidents_fixed += 1
            if pref == "R":
                node.hp = min(100.0, node.hp + random.uniform(48, 58))
                gained = add_score(st, 175)
                st.add_log(f"[重启对症] systemctl restart {node.name.lower()} -> 立刻恢复！(得分+{gained})", 2)
            else:
                node.hp = min(100.0, node.hp + random.uniform(34, 44))
                st.tech_debt = min(100.0, st.tech_debt + 6.0)
                gained = add_score(st, 105)
                st.add_log(f"[硬重启] 没看根因直接重启了 {node.name}，暂时稳住但留了点债 (+6债, +{gained}分)", 3)
                check_tech_debt_boomerang(st)
        elif node.hp < 95.0:
            node.hp = min(100.0, node.hp + 25.0)
            st.add_log(f"[重启] 顺手重启了 {node.name}，健康度回到 {int(node.hp)}%。", 6)
        else:
            st.add_log(f"[浪费重启] {node.name} 本来好好的，被你重启得有点懵。", 7)

        # 24% 概率误伤旁边节点
        if random.random() < 0.24:
            other = random.choice([n for n in st.nodes if n is not node])
            if other.hp > 0:
                other.hp = max(10.0, other.hp - 16.0)
                st.add_log(f"[玄学误伤] 重启完 {node.name}，旁边的 {other.name} 莫名其妙掉了 16% 血。", 3)
        return

    # 宕机规则严格一致：HP == 0 的节点只能由 R 拉起，F / G / D / S 全部无效
    if node.state == "DEAD":
        st.add_log(f"[无效操作] {node.name} 已彻底宕机，F/G/D/S 救不了尸体，请按 R 物理重启！", 1)
        st.notify(f"[!] {node.name} 已宕机，只能按 [R] 重启复活！", 2.2)
        return

    # [F] 认真排查日志（需要 2.0 ~ 2.9 秒读栈，期间其他节点继续掉血）
    if ch in (ord("f"), ord("F")):
        st.sleepiness = min(100.0, st.sleepiness + 4.5)
        if node.incident:
            duration = 2.1 if node.preferred_action == "F" else (2.9 if node.preferred_action == "R" else 2.4)
        else:
            duration = 1.6
        st.debug_node_idx = target_idx
        st.debug_total = duration
        st.debug_remaining = duration
        st.add_log(f"[开始排查] 正在翻 {node.name} 报错栈（需 {duration:.1f}s，期间无法顾及他处，[X] 可中断）", 6)
        return

    # [G] 糊弄大法 (chmod 777 / 静音告警)：瞬发止血，但技术债暴涨
    if ch in (ord("g"), ord("G")):
        st.chmod_777s += 1
        st.tech_debt = min(100.0, st.tech_debt + 24.0)
        node.hp = min(100.0, max(node.hp, 25.0) + 75.0)
        if node.incident:
            node.incident = ""
            node.preferred_action = ""
            node.drain_rate = 0.0
            st.incidents_fixed += 1
            gained = add_score(st, 95)
            st.add_log(f"[糊弄] `chmod -R 777` + 静音告警！{node.name} 立刻安静了！(债+24, +{gained}分)", 3)
        else:
            st.add_log(f"[糊弄] 你把 {node.name} 的日志全重定向到了 /dev/null。眼不见为净。", 3)
        check_tech_debt_boomerang(st)
        return

    # [D] 甩锅给 DNS：DNS 活着且有告警时极划算；否则 20% 神迹 / 80% DNS 生气反噬
    if ch in (ord("d"), ord("D")):
        st.dns_blames += 1
        dns_node = st.nodes[0]
        if dns_node.state == "DEAD":
            st.add_log("[甩锅失败] DNS 本身已经宕机了，甩锅叫不醒它，请切到 [1] DNS 按 R 重启！", 1)
            return
        if dns_node.incident:
            dns_node.incident = ""
            dns_node.preferred_action = ""
            dns_node.drain_rate = 0.0
            dns_node.hp = min(100.0, dns_node.hp + 82.0)
            st.dns_crits += 1
            st.incidents_fixed += 1
            st.sanity = min(100.0, st.sanity + 8.0)
            gained = add_score(st, 235)
            st.add_log(f"[暴击] 果然又是 DNS 的锅！秒修完毕！(理智+8, +{gained}分)", 2)
            st.notify("[DNS] 经典名言命中：永远都是 DNS！", 2.4)
        elif node.incident and random.random() < 0.20:
            node.incident = ""
            node.preferred_action = ""
            node.drain_rate = 0.0
            node.hp = min(100.0, node.hp + 55.0)
            st.incidents_fixed += 1
            gained = add_score(st, 160)
            st.add_log(f"[神迹] 刷新 DNS 缓存居然莫名修好了 {node.name}？！(科学无法解释)", 5)
        else:
            dns_node.hp = max(8.0, dns_node.hp - 18.0)
            st.sanity = max(0.0, st.sanity - 4.0)
            st.add_log("[甩锅失败] DNS 没坏！它表示这锅不背，报复性掉了 18% 血。", 1)
        return

    # [S] 盲抄 StackOverflow 2014 年神秘单行命令
    if ch in (ord("s"), ord("S")):
        st.so_rolls += 1
        kind, desc = random.choice(SO_OUTCOMES)
        if kind == "godmode":
            for n in st.nodes:
                if n.hp > 0:
                    n.hp = min(100.0, n.hp + 30.0)
                    if n.incident and random.random() < 0.6:
                        n.incident = ""
                        n.preferred_action = ""
                        n.drain_rate = 0.0
                        st.incidents_fixed += 1
            gained = add_score(st, 210)
            st.add_log(f"[盲盒] {desc} (+{gained}分)", 2)
            st.notify("[SO] 远古 StackOverflow 大神显灵！", 2.6)
        elif kind == "matrix":
            st.matrix_timer = 3.4
            if node.incident:
                node.incident = ""
                node.preferred_action = ""
                node.drain_rate = 0.0
                st.incidents_fixed += 1
            node.hp = min(100.0, node.hp + 60.0)
            gained = add_score(st, 175)
            st.add_log(f"[盲盒] {desc} (+{gained}分)", 2)
            st.notify("[MATRIX] ENTER THE MATRIX...", 2.8)
        elif kind == "cat_dance":
            st.dance_cat_timer = 3.8
            st.sanity = min(100.0, st.sanity + 20.0)
            gained = add_score(st, 140)
            st.add_log(f"[盲盒] {desc} (+{gained}分)", 5)
            st.notify("[CAT] 赛博跳舞猫前来治愈你的理智！", 2.8)
        elif kind == "deprecated":
            st.sanity = max(0.0, st.sanity - 6.0)
            st.add_log(f"[盲盒] {desc}", 3)
        elif kind == "miner":
            if node.incident:
                node.incident = ""
                node.preferred_action = ""
                node.drain_rate = 0.0
                st.incidents_fixed += 1
            node.hp = min(100.0, node.hp + 55.0)
            st.tech_debt = min(100.0, st.tech_debt + 28.0)
            st.add_log(f"[盲盒] {desc}", 3)
            check_tech_debt_boomerang(st)
        elif kind == "oops":
            node.hp = max(5.0, node.hp - 25.0)
            st.sanity = max(0.0, st.sanity - 8.0)
            st.add_log(f"[盲盒] {desc}", 1)
            st.notify("[!] 永远先看完评论区再粘贴命令！", 2.4)
        return


def update_state(st: GameState, dt: float) -> None:
    if st.game_over:
        return

    # 时间推进：现实 1 秒 = 游戏 3.0 分钟（01:00 -> 06:00 约 100 秒）
    st.sim_minutes += dt * 3.0
    if st.sim_minutes >= st.target_minutes:
        st.game_over = True
        st.victory = True
        st.end_reason = "06:00 太阳升起来了！你的 Homelab 奇迹般活过了今夜！"
        return

    # 计时器衰减
    if st.overclock_timer > 0:
        st.overclock_timer = max(0.0, st.overclock_timer - dt)
    if st.matrix_timer > 0:
        st.matrix_timer = max(0.0, st.matrix_timer - dt)
    if st.dance_cat_timer > 0:
        st.dance_cat_timer = max(0.0, st.dance_cat_timer - dt)
    if st.flash_timer > 0:
        st.flash_timer = max(0.0, st.flash_timer - dt)
    if st.temptation_timer > 0:
        st.temptation_timer = max(0.0, st.temptation_timer - dt)
        if st.temptation_timer <= 0:
            st.temptation_text = ""

    # 推进 F 认真排查读条
    if st.debug_node_idx is not None:
        st.debug_remaining -= dt
        if st.debug_remaining <= 0:
            finish_debug_task(st)

    # 咖啡后劲：喝得越多，心率回落越慢；药效退后触发困意反弹
    bpm_decay = max(1.1, 2.6 - max(0, st.coffees - 2) * 0.25)
    st.bpm = max(70.0, st.bpm - dt * bpm_decay)

    if st.coffee_crash_pending > 0:
        st.coffee_crash_pending -= dt
        if st.coffee_crash_pending <= 0:
            st.coffee_crash_timer = 7.5
            st.add_log("[咖啡反噬] 冰美式药效过了，困意双倍反扑！", 3)
            st.notify("[困意反弹] 咖啡因退潮，眼皮开始打架！", 2.6)
    if st.coffee_crash_timer > 0:
        st.coffee_crash_timer = max(0.0, st.coffee_crash_timer - dt)

    if st.coffee_crash_timer > 0:
        sleep_rate = 2.40
    else:
        sleep_rate = 1.15 if st.bpm < 150 else 0.65
    st.sleepiness = min(100.0, st.sleepiness + dt * sleep_rate)

    # 咖啡因过高持续消耗理智（手抖心慌）
    if st.bpm > 175.0:
        st.sanity = max(0.0, st.sanity - dt * 1.45)
    elif st.bpm > 165.0:
        st.sanity = max(0.0, st.sanity - dt * 0.55)

    # 更新每个机柜节点
    burning = 0
    dead = 0
    for n in st.nodes:
        n.blink_phase += dt * (7.0 if n.incident else 2.2)
        if n.reboot_cd > 0:
            n.reboot_cd = max(0.0, n.reboot_cd - dt)
        if n.hp <= 0:
            dead += 1
            continue
        if n.incident:
            burning += 1
            n.hp = max(0.0, n.hp - n.drain_rate * dt)
            if n.hp <= 0:
                n.incident = "已彻底宕机（仅可按 R 物理重启复活）"
                n.preferred_action = "R"
                st.sanity = max(0.0, st.sanity - 10.0)
                st.add_log(f"[宕机] {n.name} 彻底躺平了！F/G/D/S 无效，请按 R 重启！", 1)
        else:
            n.hp = min(100.0, n.hp + dt * 1.1)

    # 健康度与绿灯率统计（把技术债隐患也算进真实系统稳定度）
    st.total_ticks += 1
    avg_node_hp = sum(n.hp for n in st.nodes) / (len(st.nodes) * 100.0)
    debt_factor = max(0.55, 1.0 - 0.35 * (st.tech_debt / 100.0))
    fire_penalty = min(0.35, burning * 0.05 + dead * 0.12)
    st.health_sum += max(0.0, avg_node_hp * debt_factor - fire_penalty)
    if burning == 0 and dead == 0 and st.tech_debt < 40.0:
        st.all_green_ticks += 1
        if random.random() < dt * 2.0:
            add_score(st, 8)
    elif burning > 0 or dead > 0:
        st.sanity = max(0.0, st.sanity - dt * (burning * 1.15 + dead * 2.6))

    # 05:00 黎明前的一次集中故障（只触发一次，制造收官张力，但不过载全灭）
    if not st.dawn_surge_done and st.sim_minutes >= 240.0:
        st.dawn_surge_done = True
        st.add_log("【05:00 黎明前暗涌】定时任务与备份集体开跑，机柜同时响起多路警报！", 1)
        st.notify("[05:00] 黎明前最后一波集中故障！先救最危急的！", 3.4)
        need = max(1, min(2, 3 - burning))
        for _ in range(need):
            trigger_incident(st, log_prefix="[暗涌]")
        st.next_incident_cd = max(st.next_incident_cd, 4.5)

    # 随机生成新事故（04:00 之后偶尔同时点亮两个，但不一次点燃全部）
    st.next_incident_cd -= dt
    if st.next_incident_cd <= 0:
        if burning < 4:
            trigger_incident(st)
            if st.sim_minutes >= 180.0 and burning < 2 and random.random() < 0.36:
                trigger_incident(st, log_prefix="[连环告警]")
        progress = min(1.0, st.sim_minutes / 300.0)
        st.next_incident_cd = random.uniform(4.7 - 1.5 * progress, 7.2 - 2.0 * progress)

    # 流浪电子猫入侵（一直不按 P 会踩出具体后果：切节点/打断排查/触发新告警）
    if not st.cat_active:
        st.next_cat_cd -= dt
        if st.next_cat_cd <= 0:
            st.cat_active = True
            st.cat_pokes_this_visit = 0
            st.cat_dir = random.choice([-1, 1])
            st.cat_x = 0.0 if st.cat_dir == 1 else 52.0
            st.cat_poke_cd = 1.9
            st.next_cat_cd = random.uniform(22.0, 34.0)
            st.add_log("[入侵] 一只流浪电子猫跳上了你的键盘！快按 [P] 撸走！", 5)
            st.notify("[CAT] 流浪猫正在踩你的机械键盘！按 [P] 撸走！", 2.8)
    else:
        st.cat_x += st.cat_dir * dt * 13.0
        if st.cat_x > 52:
            st.cat_dir = -1
        elif st.cat_x < 0:
            st.cat_dir = 1
        st.cat_poke_cd -= dt
        if st.cat_poke_cd <= 0:
            st.cat_poke_cd = 2.6
            st.cat_pokes_this_visit += 1
            if st.cat_pokes_this_visit == 1:
                victim = random.choice(st.nodes)
                if victim.hp > 0:
                    victim.hp = max(5.0, victim.hp - 7.0)
                st.sanity = max(0.0, st.sanity - 3.0)
                garbage = random.choice(["asdfjkl;;;;;;", ":wq!wq!wq!", "rm -rf ./catnip", "sudo meow --force"])
                st.add_log(f"[猫咪按键] 猫在 {victim.name} 终端里踩出了 `{garbage}`", 5)
            else:
                st.cat_incidents_caused += 1
                healthy = [i for i, n in enumerate(st.nodes) if not n.incident and n.hp > 0]
                if healthy and random.random() < 0.55:
                    idx = random.choice(healthy)
                    trigger_incident(st, forced_idx=idx, log_prefix="[猫咪闯祸]")
                    st.add_log(f"[猫咪闯祸] 你一直没撸它，猫踩坏了 {st.nodes[idx].name}！", 5)
                else:
                    new_idx = random.choice([i for i in range(len(st.nodes)) if i != st.selected])
                    st.selected = new_idx
                    if st.debug_node_idx is not None:
                        abort_debug_task(st, f"猫一爪子切到了 {st.nodes[new_idx].name}！")
                    else:
                        st.add_log(f"[猫咪捣乱] 猫一爪踩中数字键，强行把焦点切到了 {st.nodes[new_idx].name}！", 5)

    # 凌晨折腾之魂弹窗（不暂停游戏，不遮挡血量）
    if st.temptation_timer <= 0:
        st.next_tempt_cd -= dt
        if st.next_tempt_cd <= 0:
            txt, acc = random.choice(TEMPTATIONS)
            st.temptation_text = txt
            st.temptation_accept_log = acc
            st.temptation_timer = 10.5
            st.next_tempt_cd = random.uniform(26.0, 38.0)

    # 检查失败条件
    if dead >= 4:
        st.game_over = True
        st.victory = False
        st.end_reason = "全机柜超过一半节点阵亡，客厅彻底陷入沉默与黑暗。"
    elif st.sanity <= 0:
        st.game_over = True
        st.victory = False
        st.end_reason = "理智归零：你拔掉了总闸，决定明天搬去深山种土豆。"
    elif st.sleepiness >= 100.0:
        st.game_over = True
        st.victory = False
        st.end_reason = "困意拉满：你一头睡死在键盘上，额头精准按下了未知组合键。"


# ---------------------------------------------------------------------------
# 复盘报告：称号、运维画像、动态根本原因与改进措施
# ---------------------------------------------------------------------------

def classify_ops_persona(st: GameState) -> str:
    if st.total_actions == 0:
        return "佛系挂机型（主打一个无为而治，监控爱咋叫咋叫）"
    if st.quit_early and st.total_actions <= 3:
        return "秒睡跑路型（发现不对劲立刻关机保平安）"

    buckets = [
        (st.chmod_777s * 2.2, "chmod 777 逃避现实型（先让告警闭嘴，债留给明天的自己）"),
        (st.coffees * 1.8, "冰美式永动型（困了就续杯，把碳基身体当散热器使）"),
        (st.reboots * 1.7, "物理重启派（坚信一切疑难杂症都能靠 restart 解决）"),
        (st.debug_fixes * 1.5, "老实读栈派（半夜两点还在老老实实逐行翻报错日志）"),
        (st.dns_blames * 2.1, "玄学甩锅 DNS 派（不管哪挂了，先怀疑 53 端口准没错）"),
        (st.so_rolls * 2.2, "StackOverflow 赌狗派（敢在生产环境盲粘 2014 年单行命令）"),
    ]
    best_score, best_desc = max(buckets, key=lambda x: x[0])
    if best_score <= 0:
        return "谨慎观望型（手放在键盘上，但还没决定按哪颗）"
    return best_desc


def evaluate_title(st: GameState) -> tuple[str, str]:
    if st.quit_early:
        return (
            "提前下班派值班员",
            f"熬到 {st.clock_str()} 决定及时止损，保护了睡眠，放弃了机柜。",
        )
    if st.total_actions == 0:
        return (
            "佛系旁观型值班员",
            "全程一动不动目送机柜升天，情绪稳定得令人发指。",
        )
    if st.victory and st.chmod_777s == 0 and st.debt_boomerangs == 0:
        # 保留最高称号，但评语与副标签如实反映最突出行为
        if st.coffees >= 5:
            return (
                "真正的熬夜战神（冰美式续命版）",
                f"零糊弄撑到天亮，但这局灌了 {st.coffees} 杯冰美式，心率表已经不敢看你了。",
            )
        if st.temptations_accepted >= 1:
            return (
                "真正的熬夜战神（边救火边折腾版）",
                "不仅没用 chmod 777，还在半夜手痒换架构并活着撑到了天亮。",
            )
        if st.reboots >= 6:
            return (
                "真正的熬夜战神（物理重启流）",
                f"零糊弄撑到 06:00，期间靠 {st.reboots} 次果断重启力挽狂澜。",
            )
        if st.dns_crits >= 3:
            return (
                "真正的熬夜战神（DNS 猎手版）",
                f"零糊弄守住全夜，精准识破并暴击修复 {st.dns_crits} 次 DNS 事故。",
            )
        return (
            "真正的熬夜战神（传说级 SRE）",
            "全程拒绝糊弄、冷静取舍并活着看到了六点的太阳，建议写进简历第一行。",
        )
    if st.chmod_777s >= 5:
        return (
            "chmod 777 邪教大祭司",
            f"一晚狂敲 {st.chmod_777s} 次糊弄大法，引爆 {st.debt_boomerangs} 次历史回旋镖。",
        )
    if st.reboots >= 7:
        return (
            "首席物理重启官",
            "没有任何问题是 systemctl restart 解决不了的，如果有就再按一次。",
        )
    if st.coffees >= 4:
        return (
            "冰美式驱动型碳基服务器",
            f"灌下 {st.coffees} 杯冰美式，血液里测不到血红蛋白，只有浓缩咖啡和日志。",
        )
    if st.dns_blames >= 4:
        return (
            "DNS 受害者协会终身会长",
            "不管硬盘响还是停电，你的第一反应永远是先冲 DNS 喊一嗓子。",
        )
    if st.temptations_accepted >= 2:
        return (
            "凌晨折腾狂魔",
            "本来能睡的，但你非要半夜换架构。敬你是条汉子。",
        )
    if st.cats_petted >= 2:
        return (
            "键盘猫奴运维师",
            "服务可以挂，但路过的电子猫必须撸到位。",
        )
    if st.victory:
        return (
            "勉强苟到天亮的守夜人",
            f"机柜冒着淡淡青烟（平均健康度 {st.avg_health_pct():.1f}%），但至少撑到了 06:00！",
        )
    return (
        "凌晨两点半的悲情救火队员",
        "今晚的事故证明：熬夜维护 Homelab 确实有害身心健康。",
    )


def build_postmortem_analysis(st: GameState) -> tuple[str, list[str]]:
    if st.quit_early:
        return (
            "面对深夜连环告警，值班人员果断选择了『物理关机去睡觉』。",
            [
                "1. 承认凌晨一点本来就不该打开监控面板（已达成共识）。",
                "2. 给告警通知加上 01:00-08:00 勿扰时段，眼不见心不烦。",
                "3. 明天睡醒后再看机柜还活着几台。",
            ],
        )
    if st.total_actions == 0:
        return (
            "值班人员全程挂机零操作，机柜在无人看管的情况下自然演化至崩溃。",
            [
                "1. 下次进值班室记得把手放在键盘上，不要只是围观日志滚动。",
                "2. 给 Prometheus 配一个叫醒服务，而不是只发静默推送。",
                "3. 建议把当前配置打包，作为『无人值守灾难演练』反面教材。",
            ],
        )

    # 根据最突出的实际行为生成根本原因和改进措施
    actions: list[str] = []
    if st.chmod_777s >= 4 or st.debt_boomerangs >= 1:
        root = f"频繁用 chmod 777 掩盖告警({st.chmod_777s}次)，技术债引爆 {st.debt_boomerangs} 次回旋镖。"
        actions.append("1. 禁止把 /dev/null 当作官方日志归档与告警消除方案。")
    elif st.coffees >= 5 or st.jitter_slips >= 2:
        if st.jitter_slips > 0:
            root = f"深夜连续灌入 {st.coffees} 杯冰美式，导致手抖滑键 {st.jitter_slips} 次并触发咖啡因反噬。"
        else:
            root = f"深夜硬灌了 {st.coffees} 杯冰美式，虽然没滑键，但药效退潮后困意反噬严重。"
        actions.append("1. 凌晨饮用冰美式上限设为 2 杯，超量自动锁定高危命令。")
    elif st.temptations_accepted >= 1:
        root = f"救火期间按捺不住折腾之魂（冲动 {st.temptations_accepted} 次），半夜改架构自造额外火点。"
        actions.append("1. 凌晨一点后锁死 NixOS / K8s / 内核升级权限（预计完成时间：永远不会）。")
    elif st.dns_blames >= 3 and st.dns_crits < st.dns_blames:
        root = f"甩锅 DNS {st.dns_blames} 次但仅命中 {st.dns_crits} 次，误伤无辜的 53 端口导致雪上加霜。"
        actions.append("1. 甩锅前先瞄一眼 [1] DNS 是否真的挂了，别见啥都怪解析。")
    elif st.cat_incidents_caused >= 1:
        root = f"长时间无视键盘上的流浪电子猫，放任猫咪踩出 {st.cat_incidents_caused} 次实质事故。"
        actions.append("1. 在机柜旁常备一包猫薄荷与假键盘，作为官方防猫降级预案。")
    elif st.victory:
        root = "尽管深夜多路故障与 05:00 暗涌接踵而至，但整体策略取舍得当，有惊无险。"
        actions.append("1. 把今晚的急救顺序写进 Runbook（虽然你知道自己明天多半会忘）。")
    else:
        root = "多节点同时起火时排查与止血节奏失衡，理智或困意先一步见底。"
        actions.append("1. 多处着火时优先对症处理（[宜R]/[宜D] 快修，[宜F] 再读栈）。")

    if st.cat_incidents_caused == 0 and st.cats_petted >= 1:
        actions.append(f"2. 表扬：及时撸走电子猫 {st.cats_petted} 次，避免了额外的键盘灾难。")
    elif st.cat_incidents_caused >= 1 and len(actions) < 2:
        actions.append("2. 见到猫跳上键盘第一时间按 [P]，别等它帮你敲快捷键。")
    else:
        actions.append("2. 给 Watchtower 关掉自动拉 latest，别让容器半夜给你制造惊喜。")

    if st.dead_revives >= 1:
        actions.append(f"3. 本晚共重启救活 {st.dead_revives} 次宕机节点，建议补齐告警阈值提前止血。")
    elif st.reboots >= 5:
        actions.append(f"3. 重启了 {st.reboots} 次，记得排查为什么重启一个会连带掉隔壁血。")
    else:
        actions.append("3. 睡前严禁顺手执行 `apt upgrade` 或查看 `docker stats`。")

    return root, actions[:3]


# ---------------------------------------------------------------------------
# 渲染层
# ---------------------------------------------------------------------------

def init_colors() -> None:
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        bg = curses.COLOR_BLACK
    curses.init_pair(1, curses.COLOR_RED, bg)       # 报错 / 着火
    curses.init_pair(2, curses.COLOR_GREEN, bg)     # 正常 / 修复
    curses.init_pair(3, curses.COLOR_YELLOW, bg)    # 警告 / 技术债
    curses.init_pair(4, curses.COLOR_BLUE, bg)      # 边框 / 辅助
    curses.init_pair(5, curses.COLOR_MAGENTA, bg)   # 猫咪 / 彩蛋 / 折腾
    curses.init_pair(6, curses.COLOR_CYAN, bg)      # 高亮 / 信息
    curses.init_pair(7, curses.COLOR_WHITE, bg)     # 正文
    curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_CYAN)    # 选中高亮
    curses.init_pair(9, curses.COLOR_WHITE, curses.COLOR_RED)     # 紧急横幅
    curses.init_pair(10, curses.COLOR_BLACK, curses.COLOR_YELLOW) # 弹窗横幅


def render_bar(val: float, max_val: float, width: int) -> str:
    if width <= 0:
        return ""
    ratio = max(0.0, min(1.0, val / max_val))
    filled = int(round(ratio * width))
    return "#" * filled + "-" * (width - filled)


def render_title_screen(stdscr: curses.window, tick: int) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    logo = [
        " _   _  ___  __  __ _____ _        _    ____    _____    _    __  __ ",
        "| | | |/ _ \\|  \\/  | ____| |      / \\  | __ )  |___ /   / \\  |  \\/  |",
        "| |_| | | | | |\\/| |  _| | |     / _ \\ |  _ \\    |_ \\  / _ \\ | |\\/| |",
        "|  _  | |_| | |  | | |___| |___ / ___ \\| |_) |  ___) |/ ___ \\| |  | |",
        "|_| |_|\\___/|_|  |_|_____|_____/_/   \\_\\____/  |____//_/   \\_\\_|  |_|",
    ]
    start_y = max(1, (h - 18) // 2)

    for i, line in enumerate(logo):
        x = max(0, (w - len(line)) // 2)
        c = curses.color_pair(6 if i % 2 == 0 else 2) | curses.A_BOLD
        safe_addstr(stdscr, start_y + i, x, line, c)

    sub = "--- 凌晨一点的 Homelab 救火模拟器（代号 3AM | 班次 01:00 -> 06:00）---"
    safe_addstr(
        stdscr,
        start_y + 6,
        max(0, (w - disp_width(sub)) // 2),
        sub,
        curses.color_pair(3) | curses.A_BOLD,
    )

    desc_lines = [
        "现在是凌晨 01:00，你只想睡觉，但机柜不同意。熬到 06:00 天亮就算赢！",
        "每条告警标有 [宜F/宜R/宜D] 提示；认真排查 [F] 需读栈 2 秒，宕机只能 [R] 拉起。",
        "",
        "[1-6 / 上下] 选节点   [R] 重启/复活   [F] 读栈排查(耗时)   [G] chmod 777糊弄",
        "[D] 甩锅给DNS         [C] 灌冰美式    [S] 抄SO 2014盲盒    [P] 撸猫   [X] 中断排查",
    ]
    for i, line in enumerate(desc_lines):
        safe_addstr(
            stdscr,
            start_y + 8 + i,
            max(0, (w - disp_width(line)) // 2),
            line,
            curses.color_pair(7 if i < 2 else 6),
        )

    prompt = ">>> 按 [空格] 或 [回车] 开始今夜值班（[Q] 直接退出） <<<"
    blink = curses.A_BOLD | (curses.color_pair(2) if (tick // 8) % 2 == 0 else curses.color_pair(3))
    safe_addstr(stdscr, start_y + 14, max(0, (w - disp_width(prompt)) // 2), prompt, blink)

    tip = LOADING_TIPS[(tick // 55) % len(LOADING_TIPS)]
    safe_addstr(stdscr, min(h - 2, start_y + 16), max(0, (w - disp_width(tip)) // 2), tip, curses.color_pair(5))
    stdscr.refresh()


def render_game(stdscr: curses.window, st: GameState, tick: int) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    if w < 76 or h < 22:
        msg = f"终端窗口太小（当前 {w}x{h}，建议至少 76x22），拉大一点继续救火！"
        safe_addstr(stdscr, h // 2, max(0, (w - disp_width(msg)) // 2), msg, curses.color_pair(3) | curses.A_BOLD)
        stdscr.refresh()
        return

    # 黑客帝国彩蛋背景（纯 ASCII 字符，零宽度漂移）
    if st.matrix_timer > 0:
        glyphs = "01$#@%&*+=:;<>[]{}"
        for row in range(1, h - 1):
            for col in range(1, w - 1, 5):
                if (row + tick + col) % 7 == 0:
                    safe_addstr(stdscr, row, col, glyphs[(row * 3 + col + tick) % len(glyphs)], curses.color_pair(2) | curses.A_DIM)

    # 1. 顶部状态栏（明确 01:00 -> 06:00，指标改为真实的「机柜健康度」）
    health_pct = st.avg_health_pct()
    mult_tag = " [折腾x2]" if st.overclock_timer > 0 else ""
    header_left = f" HOMELAB 3AM (01:00->06:00)  时钟 {st.clock_str()}{mult_tag}"
    header_right = f"健康度 {health_pct:5.1f}% | 得分 {st.score:05d} | [Q]结算 "
    pad = max(1, w - disp_width(header_left) - disp_width(header_right))
    top_line = header_left + " " * pad + header_right
    safe_addstr(stdscr, 0, 0, pad_width(top_line, w), curses.color_pair(8) | curses.A_BOLD)

    # 2. 玩家体征面板 (y=1..4) —— 精确列宽计算，左右至少空 2-3 列，心率状态永不截断
    draw_box(stdscr, 1, 0, 4, w, "运维生命体征", curses.color_pair(4), curses.color_pair(6) | curses.A_BOLD)
    inner_w = w - 4
    gap = 3 if w >= 84 else 2
    left_w = (inner_w - gap) // 2
    right_w = inner_w - gap - left_w
    left_x = 2
    right_x = 2 + left_w + gap

    # 左列固定头尾宽度: "理智 SANITY [" (13) + "] 100%" (6) = 19
    # 右列固定头尾宽度: "心率 HEART  [" (13) + "] 180 (手抖!)" (13) = 26
    left_bar_w = max(6, left_w - 19)
    right_bar_w = max(6, right_w - 26)

    san_c = curses.color_pair(2 if st.sanity > 50 else (3 if st.sanity > 25 else 1))
    slp_c = curses.color_pair(2 if st.sleepiness < 50 else (3 if st.sleepiness < 78 else 1))
    debt_c = curses.color_pair(2 if st.tech_debt < 45 else (3 if st.tech_debt < 78 else 1))
    bpm_c = curses.color_pair(6 if st.bpm < 140 else (3 if st.bpm <= 165 else 5))

    san_str = f"理智 SANITY [{render_bar(st.sanity, 100, left_bar_w)}] {int(st.sanity):3d}%"
    debt_str = f"技术债 DEBT [{render_bar(st.tech_debt, 100, left_bar_w)}] {int(st.tech_debt):3d}%"

    slp_tag = "反弹!" if st.coffee_crash_timer > 0 else "清醒" if st.sleepiness < 45 else "发困"
    slp_str = f"困意 SLEEP  [{render_bar(st.sleepiness, 100, right_bar_w)}] {int(st.sleepiness):3d}% ({slp_tag})"
    bpm_tag = "手抖!" if st.bpm > 165 else "偏高" if st.bpm >= 140 else "正常"
    bpm_str = f"心率 HEART  [{render_bar(st.bpm - 60, 150, right_bar_w)}] {int(st.bpm):3d} ({bpm_tag})"

    safe_addstr(stdscr, 2, left_x, pad_width(san_str, left_w), san_c)
    safe_addstr(stdscr, 2, right_x, pad_width(slp_str, right_w), slp_c)
    safe_addstr(stdscr, 3, left_x, pad_width(debt_str, left_w), debt_c)
    safe_addstr(stdscr, 3, right_x, pad_width(bpm_str, right_w), bpm_c)

    # 3. 突发事件 / 排查读条 / 彩蛋横幅 (y=5)
    banner_y = 5
    if st.temptation_timer > 0:
        msg = f" [折腾诱惑] {st.temptation_text} [Y]干了(x2分) / [N]忍住 ({int(st.temptation_timer)}s) "
        safe_addstr(stdscr, banner_y, 0, pad_width(msg, w, "center"), curses.color_pair(10) | curses.A_BOLD)
    elif st.cat_active:
        cat_sprite = "=^._.^= ~" if (tick // 4) % 2 == 0 else "=^o_o^= -"
        tail = " <-- 电子猫踩键盘中！按 [P] 撸走！"
        max_cx = max(1, w - disp_width(cat_sprite + tail) - 1)
        cx = int(st.cat_x) % max_cx
        safe_addstr(stdscr, banner_y, 0, " " * (w - 1), curses.color_pair(5))
        safe_addstr(stdscr, banner_y, cx, cat_sprite + tail, curses.color_pair(5) | curses.A_BOLD)
    elif st.debug_node_idx is not None:
        dn = st.nodes[st.debug_node_idx]
        done = max(0.0, st.debug_total - st.debug_remaining)
        pbar = render_bar(done, max(0.1, st.debug_total), 16)
        msg = f" [排查读栈] 正在分析 {dn.name} 日志 [{pbar}] 剩余 {st.debug_remaining:.1f}s (按 [X] 可中断) "
        safe_addstr(stdscr, banner_y, 0, pad_width(msg, w, "center"), curses.color_pair(6) | curses.A_BOLD)
    elif st.dance_cat_timer > 0:
        frames = [
            "  <(=^._.^=)>  <(=^._.^=)>  赛博跳舞猫为你补充理智中！ ",
            "  \\(=^o_o^=)/  \\(=^o_o^=)/  赛博跳舞猫为你补充理智中！ ",
        ]
        safe_addstr(stdscr, banner_y, 0, pad_width(frames[(tick // 5) % 2], w, "center"), curses.color_pair(5) | curses.A_BOLD)
    elif st.flash_timer > 0:
        safe_addstr(stdscr, banner_y, 0, pad_width(st.flash_msg, w, "center"), curses.color_pair(3) | curses.A_BOLD)
    else:
        prog_w = max(10, w - 28)
        prog = render_bar(st.sim_minutes, st.target_minutes, prog_w)
        pct = min(100, int(st.sim_minutes / st.target_minutes * 100))
        safe_addstr(stdscr, banner_y, 1, f"距离天亮 06:00 [{prog}] {pct:3d}%", curses.color_pair(6))

    # 4. 机柜服务列表 (y=6..13)
    rack_y = 6
    rack_h = 8
    draw_box(stdscr, rack_y, 0, rack_h, w, "HOMELAB 机柜监控（1-6/上下选节点 | 告警标注推荐策）", curses.color_pair(4), curses.color_pair(6) | curses.A_BOLD)

    for i, node in enumerate(st.nodes):
        row_y = rack_y + 1 + i
        is_sel = (i == st.selected)
        blink_on = math.sin(node.blink_phase) > 0
        if node.state == "DEAD":
            led = "XX"
            st_label = "DEAD"
            row_color = curses.color_pair(1) | curses.A_BOLD
        elif node.state == "FIRE":
            led = "!!" if blink_on else ".."
            st_label = "FIRE"
            row_color = curses.color_pair(1) | curses.A_BOLD
        elif node.state == "WARN":
            led = "*." if blink_on else ".*"
            st_label = "WARN"
            row_color = curses.color_pair(3) | curses.A_BOLD
        else:
            led = "o." if blink_on else ".o"
            st_label = " OK "
            row_color = curses.color_pair(2)

        hp_bar = render_bar(node.hp, 100, 10)
        sel_mark = ">" if is_sel else " "
        prefix = f"{sel_mark}[{node.key}] {led} {node.name:<6} [{hp_bar}] {int(node.hp):3d}% {st_label} | "
        desc_w = max(8, inner_w - disp_width(prefix))

        if st.debug_node_idx == i:
            desc = f"[排查中 {st.debug_remaining:.1f}s] {node.incident or '清理僵尸进程...'}"
        elif node.reboot_cd > 0:
            desc = f"正在重启中... ({node.reboot_cd:.1f}s)"
        elif node.state == "DEAD":
            desc = "[仅R复活] " + node.incident
        elif node.incident:
            hint = HINT_LABEL.get(node.preferred_action, "")
            desc = f"{hint} {node.incident}" if hint else node.incident
        else:
            desc = f"运行平稳（{node.nickname}）"

        line = prefix + clip_width(desc, desc_w)
        if is_sel:
            safe_addstr(stdscr, row_y, 2, pad_width(line, inner_w), curses.color_pair(8) | curses.A_BOLD)
        else:
            safe_addstr(stdscr, row_y, 2, pad_width(line, inner_w), row_color)

    # 5. 实时日志流 (y=14 .. h-4)
    log_y = rack_y + rack_h
    log_h = max(4, h - log_y - 3)
    draw_box(stdscr, log_y, 0, log_h, w, "实时生产日志 (journalctl -f --chaos)", curses.color_pair(4), curses.color_pair(6))
    visible_logs = st.logs[-(log_h - 2):]
    for idx, (ts, text, c_id) in enumerate(visible_logs):
        line = f"[{ts}] {text}"
        safe_addstr(stdscr, log_y + 1 + idx, 2, pad_width(clip_width(line, inner_w), inner_w), curses.color_pair(c_id))

    # 6. 底部操作栏 (最后 3 行)
    act_y = h - 3
    draw_box(stdscr, act_y, 0, 3, w, "应急指令", curses.color_pair(4), curses.color_pair(3))
    cmds = "[R]重启/复活  [F]排查(2s,-债)  [G]777糊弄(+债)  [D]甩锅DNS  [C]冰美式  [S]SO盲盒  [P]撸猫  [X]中断"
    safe_addstr(stdscr, act_y + 1, 2, pad_width(clip_width(cmds, inner_w), inner_w), curses.color_pair(7) | curses.A_BOLD)

    stdscr.refresh()


def render_postmortem(stdscr: curses.window, st: GameState) -> None:
    # 使用 clear() 强制清屏重绘，彻底杜绝跨界面残留字符
    stdscr.clear()
    h, w = stdscr.getmaxyx()

    box_w = min(w - 2, 78)
    box_h = min(h - 2, 22)
    bx = max(0, (w - box_w) // 2)
    by = max(0, (h - box_h) // 2)

    border_c = curses.color_pair(2 if st.victory else (3 if st.quit_early else 1)) | curses.A_BOLD
    if st.victory:
        title = "INCIDENT POSTMORTEM // 凌晨救火复盘报告（胜利）"
    elif st.quit_early:
        title = "INCIDENT POSTMORTEM // 凌晨救火复盘报告（提前跑路）"
    else:
        title = "INCIDENT POSTMORTEM // 凌晨事故复盘报告（团灭）"
    draw_box(stdscr, by, bx, box_h, box_w, title, border_c, border_c, fill_blank=True)

    rank_title, rank_comment = evaluate_title(st)
    persona = classify_ops_persona(st)
    root_cause, action_items = build_postmortem_analysis(st)
    health_pct = st.avg_health_pct()
    green_pct = st.green_pct()
    inner_w = box_w - 6

    lines = [
        ("结果摘要：", st.end_reason, 2 if st.victory else (3 if st.quit_early else 1)),
        ("获得称号：", rank_title, 5),
        ("官方评语：", rank_comment, 6),
        ("运维画像：", persona, 6),
        ("", "-" * inner_w, 4),
        ("关键指标：", f"最终时钟 {st.clock_str()} | 得分 {st.score} | 健康度 {health_pct:.1f}% | 绿灯率 {green_pct:.1f}%", 7),
        ("运维行为：", f"修复 {st.incidents_fixed} | 排查 {st.debug_fixes} | 重启 {st.reboots}(复活{st.dead_revives}) | 777 {st.chmod_777s} | 甩锅DNS {st.dns_blames}", 7),
        ("整活记录：", f"冰美式 {st.coffees}(手抖{st.jitter_slips}) | SO盲盒 {st.so_rolls} | 撸猫 {st.cats_petted} | 折腾 {st.temptations_accepted}", 7),
        ("", "-" * inner_w, 4),
        ("根本原因：", root_cause, 3),
        ("改进措施：", action_items[0], 7),
        ("          ", action_items[1], 7),
        ("          ", action_items[2], 7),
    ]

    for i, (k, v, c_id) in enumerate(lines):
        ry = by + 2 + i
        if ry >= by + box_h - 3:
            break
        full = f"{k}{v}"
        safe_addstr(stdscr, ry, bx + 3, pad_width(clip_width(full, inner_w), inner_w), curses.color_pair(c_id))

    footer = "按 [R] 再来一晚   |   按 [Q] 关灯睡觉"
    safe_addstr(
        stdscr,
        by + box_h - 2,
        bx + 1,
        pad_width(footer, box_w - 2, "center"),
        curses.color_pair(2) | curses.A_BOLD,
    )
    stdscr.refresh()


# ---------------------------------------------------------------------------
# 主循环
# ---------------------------------------------------------------------------

def run_tui(stdscr: curses.window) -> None:
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    init_colors()
    stdscr.nodelay(True)
    stdscr.keypad(True)

    # 阶段 1：标题画面
    tick = 0
    while True:
        render_title_screen(stdscr, tick)
        ch = stdscr.getch()
        if ch in (ord("q"), ord("Q"), 27):
            return
        if ch in (ord(" "), ord("\n"), ord("\r"), curses.KEY_ENTER):
            break
        tick += 1
        time.sleep(0.05)

    # 阶段 2：主游戏 & 复盘循环
    while True:
        st = create_initial_state()
        stdscr.clear()
        last_t = time.monotonic()
        tick = 0

        while not st.game_over:
            now = time.monotonic()
            dt = min(0.2, now - last_t)
            last_t = now

            while True:
                ch = stdscr.getch()
                if ch == -1:
                    break
                if ch == curses.KEY_RESIZE:
                    stdscr.clear()
                    continue
                handle_action(st, ch)
                if st.game_over:
                    break

            if not st.game_over:
                update_state(st, dt)
                if not st.game_over:
                    render_game(stdscr, st, tick)
                    tick += 1
                    time.sleep(0.05)

        # 阶段 3：复盘报告
        render_postmortem(stdscr, st)
        while True:
            ch = stdscr.getch()
            if ch == curses.KEY_RESIZE:
                render_postmortem(stdscr, st)
                continue
            if ch in (ord("q"), ord("Q"), 27):
                return
            if ch in (ord("r"), ord("R"), ord(" "), ord("\n")):
                break
            time.sleep(0.05)


def main() -> int:
    if "--excuse" in sys.argv:
        print(f"[!] 今晚官方甩锅借口：\n  「{random.choice(EXCUSES)}」")
        return 0
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__.strip())
        return 0
    if not sys.stdout.isatty():
        print("需要在交互式终端里运行哦！试试：python3 homelab_3am.py")
        print(f"顺手送你一条甩锅借口：「{random.choice(EXCUSES)}」")
        return 0
    try:
        curses.wrapper(run_tui)
    except KeyboardInterrupt:
        pass
    print("晚安！希望今晚你的真实 Homelab 一切绿灯。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
