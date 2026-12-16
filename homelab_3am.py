#!/usr/bin/env python3
"""
HOMELAB 3AM // 凌晨一点的 Homelab 救火模拟器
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
# 宽字符排版工具（保证中英文混排在 curses 下绝对对齐、永不越界报错）
# ---------------------------------------------------------------------------

def char_width(ch: str) -> int:
    if ord(ch) < 32:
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
        # 跳过左侧裁切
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
) -> None:
    if h < 2 or w < 4:
        return
    top = "┌" + "─" * (w - 2) + "┐"
    bot = "└" + "─" * (w - 2) + "┘"
    safe_addstr(win, y, x, top, border_attr)
    safe_addstr(win, y + h - 1, x, bot, border_attr)
    for row in range(y + 1, y + h - 1):
        safe_addstr(win, row, x, "│", border_attr)
        safe_addstr(win, row, x + w - 1, "│", border_attr)
    if title:
        t = f" {clip_width(title, w - 6)} "
        safe_addstr(win, y, x + 2, t, title_attr or border_attr)


# ---------------------------------------------------------------------------
# 喜剧文案与事件池
# ---------------------------------------------------------------------------

LOADING_TIPS = [
    "提示：90% 的故障重启能解决，剩下 10% 需要重启两次。",
    "提示：凌晨一点『顺手升个级』，等于提前预约通宵。",
    "提示：如果一切监控都绿了，那多半是监控自己挂了。",
    "提示：不可能是 DNS。绝对不是 DNS。……好吧就是 DNS。",
    "提示：chmod 777 不能解决人生问题，但能立刻让报错闭嘴。",
    "提示：千万不要在睡前看 `docker stats`，你会失去睡眠。",
    "提示：真正的高可用，是假装这个服务从来没上线过。",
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

INCIDENTS: dict[str, list[tuple[str, float]]] = {
    "DNS": [
        ("解析突然失忆：全世界都成了 NXDOMAIN", 5.8),
        ("FakeIP 缓存把自己绕晕了，正在原地转圈", 5.2),
        ("上游 8.8.8.8 拒绝和你的路由器说话", 5.5),
        ("内网域名指向了邻居家的智能电饭煲", 4.8),
        ("永远是 DNS：连它自己都不知道为什么挂了", 6.2),
    ],
    "DOCKER": [
        ("某轻量博客容器正在吞噬 98% 内存并学会了自我怀疑", 6.0),
        ("Watchtower 半夜自动拉了 latest，炸得非常优雅", 6.5),
        ("容器陷入 CrashLoopBackOff，像极了你的作息", 5.4),
        ("overlay2 塞满了 400GB 日志，全在循环打印 'ok'", 5.8),
        ("compose.yaml 少了一个空格，整个集群开始哲学沉思", 5.0),
    ],
    "PROXY": [
        ("玄学隧道延迟飙到 9999ms，数据包改为徒步送信", 5.6),
        ("路由表把本地流量发去绕地球三圈再回来", 5.4),
        ("规则集更新后，把你自己的 SSH 一起拉黑了", 6.3),
        ("神秘断流：ping 得通但啥都打不开，主打一个薛定谔", 5.2),
        ("配置文件里多了一个中文全角分号，正在无声抗议", 5.9),
    ],
    "NAS": [
        ("4 号硬盘发出清脆的『咔哒』声，像在给你打节拍", 6.4),
        ("自动追番脚本把 4K 原盘全下到了系统盘", 5.7),
        ("RAID 重建预计剩余时间：47 天 13 小时", 5.1),
        ("邻居连上 WiFi 开始疯狂备份 8K 婚礼录像", 5.3),
        ("Samba 拒绝挂载，理由是『你配吗』", 4.9),
    ],
    "SSL": [
        ("证书还有 3 秒过期，Let's Encrypt 问你是不是机器人", 6.1),
        ("ACME 续期脚本静默失败了 89 天，今天给你一个惊喜", 5.8),
        ("浏览器弹出大红锁，建议你立刻逃离自己的网站", 5.4),
        ("时钟漂移到了 1970 年，证书认为你来自未来", 5.6),
        ("反代把 HTTP 重定向给了自己，形成永动机", 5.9),
    ],
    "UPS": [
        ("UPS 突然开始『滴滴滴』尖叫，吵醒了半栋楼", 6.5),
        ("负载 103%：因为你顺手把烧水壶也插在机柜排插上了", 6.8),
        ("电池健康度显示 -1%，正在靠信念供电", 5.5),
        ("市电闪断 0.2 秒，只有 UPS 自己重启了", 5.8),
        ("散热风扇起飞，机柜听起来像波音 737 准备滑跑", 5.2),
    ],
}

TEMPTATIONS = [
    ("内心弹幕：要不趁现在把整台机器重装成 NixOS？", "折腾之魂觉醒！你顺手开始写 flake.nix！"),
    ("内心弹幕：内核有个小版本更新，5 分钟搞定！", "你敲下了升级命令，祈祷别黑屏吧！"),
    ("内心弹幕：把 3 个 Docker 迁到 K8s 才显得专业吧？", "你启动了单节点 k3s，风扇瞬间起飞！"),
    ("内心弹幕：听说给路由器换个测试版固件能快 2ms！", "测试版固件刷入中，心脏跟着指示灯一起闪！"),
    ("内心弹幕：顺手把所有密码轮换一遍顺便改改防火墙？", "防火墙规则已重载——等等，SSH 怎么卡住了？！"),
]

SO_OUTCOMES = [
    ("godmode", "远古神谕生效！2014 年高赞回答居然全机柜回血 +32%！"),
    ("matrix", "命令跑出了黑客帝国代码雨！虽然看不懂，但服务修好了！"),
    ("cat_dance", "终端里突然钻出一只跳舞的猫，理智 +22！"),
    ("deprecated", "报错：`command deprecated since 2016`。白敲了，理智 -6。"),
    ("miner", "服务确实好了，但后台多了一个叫 `totally-not-miner` 的进程（技术债 +28）。"),
    ("oops", "评论区第 47 楼说『千万别在生产环境跑这句』——你刚跑完。"),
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
    endless: bool = False

    # 玩家体征
    sanity: float = 100.0
    sleepiness: float = 12.0
    tech_debt: float = 0.0
    bpm: float = 74.0

    # 分数与倍率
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

    # 折腾之魂弹窗
    temptation_text: str = ""
    temptation_accept_log: str = ""
    temptation_timer: float = 0.0

    # 调度计时器
    next_incident_cd: float = 2.0
    next_cat_cd: float = 18.0
    next_tempt_cd: float = 24.0
    total_uptime_ticks: int = 0
    healthy_ticks: int = 0

    # 复盘统计
    incidents_fixed: int = 0
    reboots: int = 0
    chmod_777s: int = 0
    dns_blames: int = 0
    coffees: int = 0
    so_rolls: int = 0
    cats_petted: int = 0
    temptations_accepted: int = 0
    debt_boomerangs: int = 0

    # 日志流
    logs: list[tuple[str, str, int]] = field(default_factory=list)  # (ts, text, color_id)

    # 结局状态
    game_over: bool = False
    victory: bool = False
    end_reason: str = ""

    def clock_str(self) -> str:
        total = int(60 + self.sim_minutes)  # 从 01:00 开始
        hh = (total // 60) % 24
        mm = total % 60
        return f"{hh:02d}:{mm:02d}"

    def add_log(self, msg: str, color: int = 7) -> None:
        ts = self.clock_str()
        self.logs.append((ts, msg, color))
        if len(self.logs) > 60:
            self.logs = self.logs[-60:]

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
    st.add_log("凌晨 01:00，你准备合上笔记本去睡觉……", 6)
    st.add_log("手机突然震动：Prometheus 发来 14 条未读告警。", 3)
    st.add_log("提示：按 1-6 选节点，R重启 / F排查 / G糊弄 / D甩锅DNS / C冰美式 / S盲盒", 7)
    return st


# ---------------------------------------------------------------------------
# 游戏核心逻辑
# ---------------------------------------------------------------------------

def trigger_incident(st: GameState, forced_idx: int | None = None) -> None:
    candidates = [i for i, n in enumerate(st.nodes) if not n.incident and n.hp > 0]
    if forced_idx is not None and 0 <= forced_idx < len(st.nodes):
        idx = forced_idx
    elif candidates:
        idx = random.choice(candidates)
    else:
        # 全部都在着火，挑一个活着的雪上加霜
        alive = [i for i, n in enumerate(st.nodes) if n.hp > 0]
        if not alive:
            return
        idx = random.choice(alive)

    node = st.nodes[idx]
    msg, base_drain = random.choice(INCIDENTS[node.name])
    # 随着深夜推进，故障掉血略加快
    progress = min(1.5, st.sim_minutes / 260.0)
    node.incident = msg
    node.drain_rate = base_drain * (0.85 + 0.45 * progress)
    node.hp = max(12.0, node.hp - random.uniform(8, 16))
    st.add_log(f"[告警] {node.name}: {msg}", 1)


def check_tech_debt_boomerang(st: GameState) -> None:
    if st.tech_debt < 100.0:
        return
    st.tech_debt = 32.0
    st.debt_boomerangs += 1
    st.sanity = max(0.0, st.sanity - 12.0)
    st.add_log("【历史回旋镖】你刚才 chmod 777 埋的雷全炸了！多个服务同时起火！", 1)
    st.notify("💥 技术债爆雷！历史回旋镖击中了你的机柜！", 3.5)
    targets = random.sample(range(len(st.nodes)), k=min(3, len(st.nodes)))
    for idx in targets:
        if st.nodes[idx].hp > 0:
            trigger_incident(st, forced_idx=idx)


def add_score(st: GameState, pts: int) -> int:
    mult = 2 if st.overclock_timer > 0 else 1
    gained = pts * mult
    st.score += gained
    return gained


def handle_action(st: GameState, ch: int) -> None:
    if ch in (ord("1"), ord("2"), ord("3"), ord("4"), ord("5"), ord("6")):
        st.selected = ch - ord("1")
        return
    if ch in (curses.KEY_UP, ord("k"), ord("K")):
        st.selected = (st.selected - 1) % len(st.nodes)
        return
    if ch in (curses.KEY_DOWN, ord("j"), ord("J")):
        st.selected = (st.selected + 1) % len(st.nodes)
        return

    # 撸猫送走
    if ch in (ord("p"), ord("P")):
        if st.cat_active:
            st.cat_active = False
            st.cats_petted += 1
            st.sanity = min(100.0, st.sanity + 14.0)
            gained = add_score(st, 180)
            st.add_log(f"你熟练地顺毛撸走了电子猫（理智+14，得分+{gained}）", 2)
            st.notify("🐱 猫咪呼噜噜地离开了你的键盘！", 2.5)
        else:
            st.add_log("你对着空气撸了两下，困意稍微加重了一点。", 7)
        return

    # 处理折腾之魂弹窗
    if st.temptation_timer > 0 and ch in (ord("y"), ord("Y"), ord("n"), ord("N")):
        if ch in (ord("y"), ord("Y")):
            st.temptations_accepted += 1
            st.overclock_timer = 16.0
            st.sanity = min(100.0, st.sanity + 15.0)
            st.sleepiness = max(0.0, st.sleepiness - 12.0)
            st.tech_debt = min(100.0, st.tech_debt + 16.0)
            st.add_log(st.temptation_accept_log + " (16秒双倍积分，2个服务着火！)", 5)
            st.notify("🔥 折腾模式启动！双倍积分 x2（后果自负）", 3.2)
            for _ in range(2):
                trigger_incident(st)
            check_tech_debt_boomerang(st)
        else:
            st.sanity = min(100.0, st.sanity + 7.0)
            gained = add_score(st, 100)
            st.add_log(f"你深吸一口气按住了想折腾的手。成年人的克制！（+{gained}分）", 2)
            st.notify("🧘 克制成功：今晚绝不碰新架构！", 2.2)
        st.temptation_timer = 0.0
        st.temptation_text = ""
        return

    node = st.nodes[st.selected]

    # 咖啡因过载手抖彩蛋：心率 > 165 有 12% 概率滑键多打一句胡话
    jitter = st.bpm > 165.0

    # [R] 重启大法
    if ch in (ord("r"), ord("R")):
        if node.reboot_cd > 0:
            st.notify(f"{node.name} 正在 systemd 重启中，别催它！", 1.5)
            return
        st.reboots += 1
        node.reboot_cd = 1.6
        was_broken = bool(node.incident) or node.hp < 95
        node.hp = min(100.0, max(node.hp, 15.0) + random.uniform(38, 52))
        if node.incident:
            node.incident = ""
            node.drain_rate = 0.0
            st.incidents_fixed += 1
            gained = add_score(st, 120)
            st.add_log(f"[重启] systemctl restart {node.name.lower()} -> 玄学生效！(得分+{gained})", 2)
        elif was_broken:
            st.add_log(f"[重启] 顺手重启了 {node.name}，健康度回升至 {int(node.hp)}%。", 6)
        else:
            st.add_log(f"[重启] {node.name} 本来好好的，被你重启得有点懵。", 7)

        # 24% 概率顺带弄伤另一个节点（经典的连带翻车）
        if random.random() < 0.24:
            other = random.choice([n for n in st.nodes if n is not node])
            other.hp = max(10.0, other.hp - 16.0)
            st.add_log(f"[玄学] 重启完 {node.name}，旁边的 {other.name} 莫名其妙掉了 16% 血。", 3)
        return

    # [F] 认真排查日志
    if ch in (ord("f"), ord("F")):
        st.sleepiness = min(100.0, st.sleepiness + (6.5 if not jitter else 4.0))
        node.hp = min(100.0, node.hp + 58.0)
        st.tech_debt = max(0.0, st.tech_debt - 10.0)
        if node.incident:
            node.incident = ""
            node.drain_rate = 0.0
            st.incidents_fixed += 1
            st.sanity = min(100.0, st.sanity + 5.0)
            gained = add_score(st, 190)
            st.add_log(f"[排查] 你看懂了 {node.name} 的 800 行报错栈并根治了它！(债务-10, +{gained}分)", 2)
        else:
            gained = add_score(st, 45)
            st.add_log(f"[排查] 顺手清理了 {node.name} 的陈年僵尸进程，技术债 -10。", 6)
        return

    # [G] 糊弄大法 (chmod 777 / 屏蔽告警)
    if ch in (ord("g"), ord("G")):
        st.chmod_777s += 1
        st.tech_debt = min(100.0, st.tech_debt + 22.0)
        node.hp = min(100.0, max(node.hp, 25.0) + 75.0)
        if node.incident:
            node.incident = ""
            node.drain_rate = 0.0
            st.incidents_fixed += 1
            gained = add_score(st, 90)
            st.add_log(f"[糊弄] `chmod -R 777` + 静音告警！{node.name} 立刻安静了！(技术债+22, +{gained}分)", 3)
        else:
            st.add_log(f"[糊弄] 你把 {node.name} 的日志全重定向到了 /dev/null。眼不见为净。", 3)
        check_tech_debt_boomerang(st)
        return

    # [D] 甩锅给 DNS
    if ch in (ord("d"), ord("D")):
        st.dns_blames += 1
        dns_node = st.nodes[0]
        if dns_node.incident:
            dns_node.incident = ""
            dns_node.drain_rate = 0.0
            dns_node.hp = min(100.0, dns_node.hp + 85.0)
            st.incidents_fixed += 1
            st.sanity = min(100.0, st.sanity + 10.0)
            gained = add_score(st, 240)
            st.add_log(f"[暴击] 果然又是 DNS 的锅！你大喊一声并顺手修好了它！(理智+10, +{gained}分)", 2)
            st.notify("🎯 经典名言命中：永远都是 DNS！", 2.6)
        elif random.random() < 0.22:
            node.incident = ""
            node.drain_rate = 0.0
            node.hp = min(100.0, node.hp + 55.0)
            st.incidents_fixed += 1
            gained = add_score(st, 160)
            st.add_log(f"[神迹] 刷新 DNS 缓存居然莫名其妙修好了 {node.name}？！(科学无法解释)", 5)
        else:
            dns_node.hp = max(8.0, dns_node.hp - 18.0)
            st.sanity = max(0.0, st.sanity - 4.0)
            st.add_log("[甩锅失败] DNS 表示这锅我不背，并出于报复掉了 18% 血。", 1)
        return

    # [C] 冰美式续命
    if ch in (ord("c"), ord("C")):
        st.coffees += 1
        st.sleepiness = max(0.0, st.sleepiness - 32.0)
        st.sanity = min(100.0, st.sanity + 8.0)
        st.bpm = min(205.0, st.bpm + 28.0)
        if st.bpm >= 165.0:
            st.add_log(f"[咖啡因过载] 心率 {int(st.bpm)} BPM！你已经能听见 WiFi 信号的电磁波了！！", 5)
            st.notify("⚡ 咖啡因过载！手指自带高频抖动！", 2.5)
        else:
            st.add_log(f"[续命] 猛灌一口冰美式，困意 -32%，心率升至 {int(st.bpm)} BPM。", 6)
        return

    # [S] 盲抄 StackOverflow 2014 年神秘单行命令
    if ch in (ord("s"), ord("S")):
        st.so_rolls += 1
        kind, desc = random.choice(SO_OUTCOMES)
        if kind == "godmode":
            for n in st.nodes:
                if n.hp > 0:
                    n.hp = min(100.0, n.hp + 32.0)
                    if n.incident and random.random() < 0.6:
                        n.incident = ""
                        n.drain_rate = 0.0
                        st.incidents_fixed += 1
            gained = add_score(st, 220)
            st.add_log(f"[盲盒] {desc} (+{gained}分)", 2)
            st.notify("✨ 远古 StackOverflow 大神显灵！", 2.8)
        elif kind == "matrix":
            st.matrix_timer = 3.6
            node.incident = ""
            node.drain_rate = 0.0
            node.hp = min(100.0, node.hp + 65.0)
            st.incidents_fixed += 1
            gained = add_score(st, 180)
            st.add_log(f"[盲盒] {desc} (+{gained}分)", 2)
            st.notify("🟩 ENTER THE MATRIX...", 3.0)
        elif kind == "cat_dance":
            st.dance_cat_timer = 4.0
            st.sanity = min(100.0, st.sanity + 22.0)
            gained = add_score(st, 150)
            st.add_log(f"[盲盒] {desc} (+{gained}分)", 5)
            st.notify("🎶 赛博跳舞猫前来治愈你的理智！", 3.0)
        elif kind == "deprecated":
            st.sanity = max(0.0, st.sanity - 6.0)
            st.add_log(f"[盲盒] {desc}", 3)
        elif kind == "miner":
            node.incident = ""
            node.drain_rate = 0.0
            node.hp = min(100.0, node.hp + 55.0)
            st.tech_debt = min(100.0, st.tech_debt + 28.0)
            st.add_log(f"[盲盒] {desc}", 3)
            check_tech_debt_boomerang(st)
        elif kind == "oops":
            node.hp = max(5.0, node.hp - 25.0)
            st.sanity = max(0.0, st.sanity - 8.0)
            st.add_log(f"[盲盒] {desc}", 1)
            st.notify("💀 记住：永远先看完回复再粘贴命令！", 2.6)
        return


def update_state(st: GameState, dt: float) -> None:
    if st.game_over:
        return

    # 时间推进：现实 1 秒 ≈ 游戏 3.0 分钟（约 100 秒撑到 06:00 天亮）
    st.sim_minutes += dt * 3.0
    if not st.endless and st.sim_minutes >= st.target_minutes:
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

    # 心率自然回落 & 困意自然上升
    st.bpm = max(70.0, st.bpm - dt * 2.8)
    sleep_rate = 1.65 if st.bpm < 150 else 0.75
    st.sleepiness = min(100.0, st.sleepiness + dt * sleep_rate)

    # 咖啡因过高会轻微扣理智（手抖心慌）
    if st.bpm > 175.0:
        st.sanity = max(0.0, st.sanity - dt * 1.4)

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
                n.incident = "已彻底宕机（需要重启复活）"
                st.sanity = max(0.0, st.sanity - 10.0)
                st.add_log(f"[宕机] {n.name} 彻底躺平了！快按 R 物理重启！", 1)
        else:
            # 没着火时缓慢自我恢复
            n.hp = min(100.0, n.hp + dt * 1.2)

    # 在线率统计与得分
    st.total_uptime_ticks += 1
    if dead == 0:
        st.healthy_ticks += 1
    if burning == 0 and dead == 0:
        # 一片祥和奖励
        if random.random() < dt * 2.0:
            add_score(st, 8)
    else:
        # 服务着火会消耗理智
        st.sanity = max(0.0, st.sanity - dt * (burning * 1.15 + dead * 2.6))

    # 随机生成新事故
    st.next_incident_cd -= dt
    if st.next_incident_cd <= 0:
        trigger_incident(st)
        # 越接近黎明越混乱（黎明前最黑暗！）
        progress = min(1.0, st.sim_minutes / 300.0)
        st.next_incident_cd = random.uniform(4.8 - 1.7 * progress, 7.6 - 2.3 * progress)

    # 流浪电子猫入侵
    if not st.cat_active:
        st.next_cat_cd -= dt
        if st.next_cat_cd <= 0:
            st.cat_active = True
            st.cat_dir = random.choice([-1, 1])
            st.cat_x = 0.0 if st.cat_dir == 1 else 60.0
            st.cat_poke_cd = 1.6
            st.next_cat_cd = random.uniform(22.0, 34.0)
            st.add_log("[入侵] 一只流浪电子猫跳上了你的键盘！快按 [P] 撸走！", 5)
            st.notify("🐾 警告：猫咪正在踩踏你的机械键盘！按 [P] 撸走！", 3.0)
    else:
        st.cat_x += st.cat_dir * dt * 13.0
        if st.cat_x > 58:
            st.cat_dir = -1
        elif st.cat_x < 0:
            st.cat_dir = 1
        st.cat_poke_cd -= dt
        if st.cat_poke_cd <= 0:
            st.cat_poke_cd = 2.4
            victim = random.choice(st.nodes)
            victim.hp = max(5.0, victim.hp - 8.0)
            st.sanity = max(0.0, st.sanity - 3.5)
            garbage = random.choice(["asdfjkl;;;;;;", ":wq!wq!wq!", "rm -rf ./catnip", "sudo meow --force"])
            st.add_log(f"[猫咪按键] 猫在 {victim.name} 终端里踩出了 `{garbage}`", 5)

    # 凌晨折腾之魂弹窗
    if st.temptation_timer <= 0:
        st.next_tempt_cd -= dt
        if st.next_tempt_cd <= 0:
            txt, acc = random.choice(TEMPTATIONS)
            st.temptation_text = txt
            st.temptation_accept_log = acc
            st.temptation_timer = 11.0
            st.next_tempt_cd = random.uniform(25.0, 38.0)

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
# 复盘报告称号生成
# ---------------------------------------------------------------------------

def evaluate_title(st: GameState) -> tuple[str, str]:
    if st.victory and st.chmod_777s == 0 and st.debt_boomerangs == 0:
        return "真·熬夜战神（传说级 SRE）", "全程拒绝糊弄并活着看到了六点的太阳，建议写进简历第一行。"
    if st.chmod_777s >= 5:
        return "chmod 777 邪教大祭司", "你坚信世界和平的终极权限掩码就是 0777。"
    if st.reboots >= 8:
        return "首席物理重启官", "没有任何问题是 systemctl restart 解决不了的，如果有就拔插头。"
    if st.coffees >= 4:
        return "冰美式驱动型碳基服务器", "你的血液里已经测不到血红蛋白，只有浓缩咖啡和日志。"
    if st.dns_blames >= 4:
        return "DNS 受害者协会终身会长", "不管硬盘响还是停电，你的第一反应都是先查 DNS。"
    if st.temptations_accepted >= 2:
        return "凌晨三点折腾狂魔", "本来能睡的，但你非要半夜换架构。敬你是条汉子。"
    if st.cats_petted >= 2:
        return "键盘猫奴运维师", "服务可以挂，但路过的电子猫必须撸到位。"
    if st.victory:
        return "勉强苟到天亮的守夜人", "机柜冒着淡淡的青烟，但至少对外 ping 得通！"
    return "凌晨两点的悲情救火队员", "今晚的事故证明：熬夜折腾 Homelab 确实有害健康。"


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
    curses.init_pair(1, curses.COLOR_RED, bg)      # 报错 / 着火
    curses.init_pair(2, curses.COLOR_GREEN, bg)    # 正常 / 修复
    curses.init_pair(3, curses.COLOR_YELLOW, bg)   # 警告 / 技术债
    curses.init_pair(4, curses.COLOR_BLUE, bg)     # 边框 / 辅助
    curses.init_pair(5, curses.COLOR_MAGENTA, bg)  # 猫咪 / 彩蛋 / 折腾
    curses.init_pair(6, curses.COLOR_CYAN, bg)     # 高亮 / 信息
    curses.init_pair(7, curses.COLOR_WHITE, bg)    # 正文
    curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_CYAN)    # 选中高亮
    curses.init_pair(9, curses.COLOR_WHITE, curses.COLOR_RED)     # 紧急横幅
    curses.init_pair(10, curses.COLOR_BLACK, curses.COLOR_YELLOW) # 弹窗横幅


def render_bar(val: float, max_val: float, width: int) -> str:
    ratio = max(0.0, min(1.0, val / max_val))
    filled = int(round(ratio * width))
    return "█" * filled + "░" * (width - filled)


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
    start_y = max(1, (h - 17) // 2)

    for i, line in enumerate(logo):
        x = max(0, (w - len(line)) // 2)
        c = curses.color_pair(6 if i % 2 == 0 else 2) | curses.A_BOLD
        safe_addstr(stdscr, start_y + i, x, line, c)

    sub = "━━━  凌晨一点的 HOMELAB 救火模拟器  ━━━"
    safe_addstr(
        stdscr,
        start_y + 6,
        max(0, (w - disp_width(sub)) // 2),
        sub,
        curses.color_pair(3) | curses.A_BOLD,
    )

    desc_lines = [
        "现在是凌晨 01:00，你只想睡觉，但你的机柜显然不同意。",
        "在 06:00 天亮前稳住 6 个服务、保住理智、别睡死在键盘上！",
        "",
        "[1-6 / ↑↓] 选服务   [R] 玄学重启   [F] 认真排查   [G] chmod 777 糊弄",
        "[D] 甩锅给 DNS      [C] 灌冰美式   [S] 抄 2014 StackOverflow 盲盒   [P] 撸猫",
    ]
    for i, line in enumerate(desc_lines):
        safe_addstr(
            stdscr,
            start_y + 8 + i,
            max(0, (w - disp_width(line)) // 2),
            line,
            curses.color_pair(7 if i < 2 else 6),
        )

    prompt = ">>> 按 [空格] 或 [回车] 开始今夜值班（[Q] 提前逃跑） <<<"
    blink = curses.A_BOLD | (curses.color_pair(2) if (tick // 8) % 2 == 0 else curses.color_pair(3))
    safe_addstr(stdscr, start_y + 14, max(0, (w - disp_width(prompt)) // 2), prompt, blink)

    tip = LOADING_TIPS[(tick // 55) % len(LOADING_TIPS)]
    safe_addstr(stdscr, min(h - 2, start_y + 16), max(0, (w - disp_width(tip)) // 2), tip, curses.color_pair(5))
    stdscr.refresh()


def render_game(stdscr: curses.window, st: GameState, tick: int) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    if w < 74 or h < 22:
        msg = f"终端窗口太小啦（当前 {w}x{h}，建议至少 74x22），拉大一点继续救火！"
        safe_addstr(stdscr, h // 2, max(0, (w - disp_width(msg)) // 2), msg, curses.color_pair(3) | curses.A_BOLD)
        stdscr.refresh()
        return

    # 咖啡因过载抖动偏移
    jx = random.choice([-1, 0, 1]) if (st.bpm > 170 and tick % 3 == 0) else 0

    # 黑客帝国彩蛋背景（如果激活）
    if st.matrix_timer > 0:
        glyphs = "01アイウエオカキクケコ$#@%"
        for row in range(1, h - 1):
            for col in range(0, w - 1, 5):
                if (row + tick + col) % 7 == 0:
                    safe_addstr(stdscr, row, col, random.choice(glyphs), curses.color_pair(2) | curses.A_DIM)

    # 1. 顶部状态栏
    uptime_pct = (st.healthy_ticks / max(1, st.total_uptime_ticks)) * 100.0
    mult_tag = " [折腾双倍 x2!]" if st.overclock_timer > 0 else ""
    header_left = f" HOMELAB 3AM // 机柜救火台  时钟 {st.clock_str()} / 06:00{mult_tag}"
    header_right = f"在线率 {uptime_pct:5.1f}% │ 得分 {st.score:05d} │ [Q]退出 "
    pad = max(1, w - disp_width(header_left) - disp_width(header_right))
    top_line = header_left + " " * pad + header_right
    safe_addstr(stdscr, 0, 0, pad_width(top_line, w), curses.color_pair(8) | curses.A_BOLD)

    # 2. 玩家体征面板 (y=1..4)
    draw_box(stdscr, 1, 0, 4, w, "运维生命体征", curses.color_pair(4), curses.color_pair(6) | curses.A_BOLD)
    col_w = (w - 4) // 2
    bar_w = max(8, col_w - 20)

    # 左上：理智 / 右上：困意
    san_c = curses.color_pair(2 if st.sanity > 50 else (3 if st.sanity > 25 else 1))
    slp_c = curses.color_pair(2 if st.sleepiness < 50 else (3 if st.sleepiness < 78 else 1))
    debt_c = curses.color_pair(2 if st.tech_debt < 45 else (3 if st.tech_debt < 78 else 1))
    bpm_c = curses.color_pair(6 if st.bpm < 140 else (3 if st.bpm < 168 else 5))

    safe_addstr(stdscr, 2, 2 + jx, f"理智 SANITY  [{render_bar(st.sanity, 100, bar_w)}] {int(st.sanity):3d}%", san_c)
    safe_addstr(stdscr, 2, 2 + col_w, f"困意 SLEEP   [{render_bar(st.sleepiness, 100, bar_w)}] {int(st.sleepiness):3d}%", slp_c)
    safe_addstr(stdscr, 3, 2, f"技术债 DEBT  [{render_bar(st.tech_debt, 100, bar_w)}] {int(st.tech_debt):3d}%", debt_c)
    bpm_tag = "手抖!" if st.bpm > 165 else "正常"
    safe_addstr(stdscr, 3, 2 + col_w, f"心率 HEART   [{render_bar(st.bpm - 60, 145, bar_w)}] {int(st.bpm):3d} ({bpm_tag})", bpm_c)

    # 3. 突发事件 / 彩蛋横幅 (y=5)
    banner_y = 5
    if st.temptation_timer > 0:
        msg = f" 😈 {st.temptation_text}  [Y]干了!(双倍分) / [N]忍住 ({int(st.temptation_timer)}s) "
        safe_addstr(stdscr, banner_y, 0, pad_width(msg, w, "center"), curses.color_pair(10) | curses.A_BOLD)
    elif st.cat_active:
        cat_sprite = "=^._.^= ∫" if (tick // 4) % 2 == 0 else "=^o_o^= ~"
        cx = int(st.cat_x) % max(1, w - 34)
        safe_addstr(stdscr, banner_y, 0, " " * (w - 1), curses.color_pair(5))
        safe_addstr(stdscr, banner_y, cx, f"{cat_sprite}  <-- 电子猫踩键盘中！快按 [P] 撸走！", curses.color_pair(5) | curses.A_BOLD)
    elif st.dance_cat_timer > 0:
        frames = [
            "  ♪┏( ^._.^ )┛  ┏( ^._.^ )┓  ┗( ^._.^ )┓  赛博跳舞猫为你充电中！ ♪",
            "  ♫┗( ^o_o^ )┓  ┗( ^o_o^ )┛  ┏( ^o_o^ )┛  赛博跳舞猫为你充电中！ ♫",
        ]
        fstr = frames[(tick // 5) % 2]
        safe_addstr(stdscr, banner_y, 0, pad_width(fstr, w, "center"), curses.color_pair(5) | curses.A_BOLD)
    elif st.flash_timer > 0:
        safe_addstr(stdscr, banner_y, 0, pad_width(st.flash_msg, w, "center"), curses.color_pair(3) | curses.A_BOLD)
    else:
        prog = render_bar(st.sim_minutes, st.target_minutes, max(10, w - 26))
        safe_addstr(stdscr, banner_y, 1, f"距离天亮 06:00 [{prog}] {int(st.sim_minutes / st.target_minutes * 100):3d}%", curses.color_pair(6))

    # 4. 机柜服务列表 (y=6..14)
    rack_y = 6
    rack_h = 8
    draw_box(stdscr, rack_y, 0, rack_h, w, "HOMELAB 机柜监控（按 1-6 或 ↑↓ 选择目标）", curses.color_pair(4), curses.color_pair(6) | curses.A_BOLD)

    inner_w = w - 4
    for i, node in enumerate(st.nodes):
        row_y = rack_y + 1 + i
        is_sel = (i == st.selected)
        # 动态 LED 指示灯
        blink_on = math.sin(node.blink_phase) > 0
        if node.state == "DEAD":
            led = "✕✕"
            st_label = "DEAD"
            row_color = curses.color_pair(1) | curses.A_BOLD
        elif node.state == "FIRE":
            led = "●●" if blink_on else "○○"
            st_label = "FIRE"
            row_color = curses.color_pair(1) | curses.A_BOLD
        elif node.state == "WARN":
            led = "●○" if blink_on else "○●"
            st_label = "WARN"
            row_color = curses.color_pair(3) | curses.A_BOLD
        else:
            led = "●·" if blink_on else "·●"
            st_label = " OK "
            row_color = curses.color_pair(2)

        hp_bar = render_bar(node.hp, 100, 10)
        prefix = f"{'▶' if is_sel else ' '} [{node.key}] {led} {node.name:<6} [{hp_bar}] {int(node.hp):3d}% {st_label} │ "
        desc_w = max(8, inner_w - disp_width(prefix))
        if node.reboot_cd > 0:
            desc = f"正在重启中... ({node.reboot_cd:.1f}s)"
        elif node.incident:
            desc = node.incident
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
        safe_addstr(stdscr, log_y + 1 + idx, 2, clip_width(line, w - 4), curses.color_pair(c_id))

    # 6. 底部操作栏 (最后 3 行)
    act_y = h - 3
    draw_box(stdscr, act_y, 0, 3, w, "应急指令", curses.color_pair(4), curses.color_pair(3))
    cmds = "[R]重启大法  [F]认真排查(-债+困)  [G]chmod 777糊弄(+债)  [D]甩锅DNS  [C]冰美式  [S]抄SO盲盒  [P]撸猫"
    safe_addstr(stdscr, act_y + 1, 2, clip_width(cmds, w - 4), curses.color_pair(7) | curses.A_BOLD)

    stdscr.refresh()


def render_postmortem(stdscr: curses.window, st: GameState) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    box_w = min(w - 2, 76)
    box_h = min(h - 2, 22)
    bx = max(0, (w - box_w) // 2)
    by = max(0, (h - box_h) // 2)

    border_c = curses.color_pair(2 if st.victory else 1) | curses.A_BOLD
    title = "INCIDENT POSTMORTEM // 今夜运维复盘报告（胜利！）" if st.victory else "INCIDENT POSTMORTEM // 今夜事故复盘报告（团灭）"
    draw_box(stdscr, by, bx, box_h, box_w, title, border_c, border_c)

    rank_title, rank_comment = evaluate_title(st)
    uptime_pct = (st.healthy_ticks / max(1, st.total_uptime_ticks)) * 100.0

    lines = [
        ("结果摘要：", st.end_reason, 2 if st.victory else 1),
        ("获得称号：", rank_title, 5),
        ("官方评语：", rank_comment, 6),
        ("", "─" * (box_w - 6), 4),
        ("关键指标：", f"最终时钟 {st.clock_str()}  │  得分 {st.score}  │  机柜在线率 {uptime_pct:.1f}%", 7),
        ("运维行为：", f"修复告警 {st.incidents_fixed} 次 │ 重启 {st.reboots} 次 │ chmod 777 {st.chmod_777s} 次 │ 甩锅DNS {st.dns_blames} 次", 7),
        ("整活记录：", f"冰美式 {st.coffees} 杯 │ SO盲盒 {st.so_rolls} 次 │ 撸猫 {st.cats_petted} 次 │ 折腾冲动 {st.temptations_accepted} 次", 7),
        ("", "─" * (box_w - 6), 4),
        ("根本原因：", random.choice([
            "凌晨一点本该睡觉，却手贱点开了监控面板。",
            "过度自信地以为『只改一行配置不会出事』。",
            "历史技术债与玄学 DNS 形成了量子纠缠。",
        ]), 3),
        ("改进措施：", "1. 凌晨一点后锁死 sudo 权限（预计完成时间：永远不会）", 7),
        ("          ", "2. 给机柜买一包猫薄荷作为官方降级预案。", 7),
        ("          ", "3. 明天一定写文档（这句话你去年也说过）。", 7),
    ]

    for i, (k, v, c_id) in enumerate(lines):
        ry = by + 2 + i
        if ry >= by + box_h - 3:
            break
        full = f"{k}{v}"
        safe_addstr(stdscr, ry, bx + 3, clip_width(full, box_w - 6), curses.color_pair(c_id))

    footer = "按 [R] 再来一晚   │   按 [Q] 关灯睡觉"
    safe_addstr(
        stdscr,
        by + box_h - 2,
        bx + max(2, (box_w - disp_width(footer)) // 2),
        footer,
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
        last_t = time.monotonic()
        tick = 0

        while not st.game_over:
            now = time.monotonic()
            dt = min(0.2, now - last_t)
            last_t = now

            # 消费输入
            while True:
                ch = stdscr.getch()
                if ch == -1:
                    break
                if ch in (ord("q"), ord("Q")):
                    return
                handle_action(st, ch)

            update_state(st, dt)
            render_game(stdscr, st, tick)
            tick += 1
            time.sleep(0.05)

        # 阶段 3：复盘报告
        render_postmortem(stdscr, st)
        while True:
            ch = stdscr.getch()
            if ch in (ord("q"), ord("Q"), 27):
                return
            if ch in (ord("r"), ord("R"), ord(" "), ord("\n")):
                break
            time.sleep(0.05)


def main() -> int:
    if "--excuse" in sys.argv:
        print(f"🚨 今晚官方甩锅借口：\n  「{random.choice(EXCUSES)}」")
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
