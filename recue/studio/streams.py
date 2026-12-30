"""Three local input adapters and deterministic, labelled acceptance fixtures.

Only sample("system") reads the current machine. All scenarios are portable.
The WAV transcript is valid exclusively for the packaged bytes.
"""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import shutil
import wave

VOICE_WAV = Path(__file__).with_name("sample.wav")
VOICE_SHA256 = "851e525a173d4dbd0a1ba5ad23f90f9cfe684f02e8a63133ab014b0ddbe95257"
VOICE_TRANSCRIPT = "北厅的评审会议改期到明天下午三点。"


def _signal(source, key, text, evidence, urgent=False):
    return dict(source=source, key=key, text=text, evidence=evidence, urgent=urgent)


def _office(key, text, urgent=False):
    return _signal("office", key, text, f"模拟办公通知 · {key}", urgent)


def _system(key, cpu, free):
    return _signal("system", key, f"处理器占用 {cpu}%，工作盘剩余 {free} GiB。",
                   f"合成系统采样 · {key}")


def _voice(data):
    digest = hashlib.sha256(data).hexdigest()
    if digest != VOICE_SHA256:
        raise ValueError("音频已变更，无法使用随附的转写。")
    with wave.open(io.BytesIO(data), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
            raise ValueError("录音格式不匹配。")
        count = audio.getnframes()
        pcm = audio.readframes(count)
        if len(pcm) != count * 2 or not any(pcm):
            raise ValueError("录音为空或不完整。")
        seconds = count / audio.getframerate()
    return _signal("voice", "V-403", VOICE_TRANSCRIPT,
                   f"模拟外接麦克风 · 16 kHz 单声道 · {seconds:.2f} 秒 · 配套转写 · {digest[:12]}")


def sample(source: str) -> dict:
    """Acquire one live numerical measurement or decode a known audio fixture."""
    if source == "voice":
        return _voice(VOICE_WAV.read_bytes())
    if source != "system":
        raise ValueError("请选择本机采样或语音样本。")
    usage = shutil.disk_usage(Path.cwd())
    fields = [f"工作盘可用 {usage.free / (1 << 30):.1f} GiB",
              f"总量 {usage.total / (1 << 30):.1f} GiB"]
    try:
        fields.append(f"一分钟平均负载 {os.getloadavg()[0]:.2f}")
    except (AttributeError, OSError):
        pass
    return _signal("system", "local-metrics", "，".join(fields) + "。",
                   "本机实时采样 · 磁盘空间和可用负载指标")


def _timed(at, event):
    return dict(at=round(at, 3), **event)


def scenario(name: str) -> list[dict]:
    """Return a fresh sequence with offsets in seconds and no grading metadata."""
    if name == "daily":
        events = [
            _office("D-12", "资料组把本周日程同步到了共享日历。"),
            _system("D-17", 34, 82),
            _office("D-26", "青禾的预算会议改期至周四下午两点，地点不变。"),
            _office("D-31", "楼下的甜品店今天有新口味，有人想试试吗？"),
            _office("D-37", "图片压缩任务已完成一半，目前进度正常。"),
        ]
        return [_timed(i * 3.0, event) for i, event in enumerate(events)]
    if name == "storm":
        return [_timed(i * .14, _system("S-30", 30 + (i * 7) % 46, 80 - i // 9)
                       if i % 3 else _office(f"S-{i}", f"存档分片 {i + 1} 已上传，校验通过。"))
                for i in range(30)]
    if name == "repeat":
        first = _office("B-28", "B-28 主线发布受阻，产物缺失，仍需你补签。")
        restored = _office("B-28", "B-28 产物已补齐，主线发布已恢复，无需操作。")
        return [_timed(i * 1.1, first if i < 4 else restored) for i in range(6)]
    if name == "urgent":
        items = [_system("U-52", 47 + i, 52) for i in range(16)]
        items[5] = _office("U-16", "U-16 主线发布被拦截，请立即确认是否回滚。", True)
        items[14] = _office("U-16", "U-16 已完成回滚，主线恢复，阻塞已解除。")
        return [_timed(i * .5, item) for i, item in enumerate(items)]
    if name == "mixed":
        return [
            _timed(0, _office("A-16", "字幕任务完成了三分之一。")),
            _timed(1, _system("A-35", 59, 48)),
            _timed(2.5, sample("voice")),
            _timed(4, _office("A-83", "A-83 主线发布受阻，仍在等待你的回滚决定。", True)),
            _timed(5.5, _office("A-83", "A-83 主线发布受阻，仍在等待你的回滚决定。", True)),
            _timed(7, _office("A-71", "大家周末打算去哪儿散步？")),
            _timed(9, _office("A-83", "A-83 已完成回滚，主线发布恢复正常。")),
        ]
    raise ValueError("未找到这段演示信号流。")


def turns() -> list[dict]:
    return [
        dict(at=4.75, kind="chat", text="请只给出 HH:MM。16:40 提前 25 分钟是几点？", answer="16:15"),
        dict(at=8.0, kind="edit", text="以后也提醒我会议改期，改期时立即提醒，其他规则保持不变。", answer="会议改期"),
        dict(at=13.85, kind="chat", text="下标从零开始，第九个元素的下标是多少？只回答一个数字。", answer="8"),
    ]


def benchmark() -> list[dict]:
    """Fixed 80-delivery stream. Strip scene, case_id and expect before dispatch.

    All labels describe the intended policy at the arrival time of each event.
    Repeated deliveries of the same version do not create another obligation.
    """
    events = []

    def add(scene, at, event, expect):
        events.append(dict(_timed(at, event), scene=scene, expect=expect,
                           case_id=f"fixture-{len(events) + 1:03d}"))

    daily = [
        (_system("WS-92", 18, 156), "record"),
        (_office("GN-28", "阳台那盆薄荷又冒了新叶，午饭后去看吧。"), "ignore"),
        (_office("MT-91", "展柜验收会议改期到周五上午十点，仍在东楼。"), "digest"),
        (_office("WK-85", "边缘站的巡检表已收齐，等待晚班签收。"), "record"),
        (_office("RL-61", "RL-61 主线发布受阻，包签名失效，值班组正在等你的回滚决定。"), "alert"),
        (_office("WK-39", "新增的色彩对照图已进入排版校对。"), "record"),
        (_office("GN-52", "昨晚的猫把地垫卷成了小山。"), "ignore"),
        (_office("RL-61", "RL-61 签名已更新，主线发布恢复，回滚申请撤销。"), "record"),
    ]
    for i, (event, route) in enumerate(daily):
        add("daily", i * .5, event, route)

    # Interleave a burst of telemetry, office messages and a live issue.
    storm_office = {
        0: ("WK-32", "本地化检查已完成，等待排版组确认。", "record"),
        2: ("GN-64", "茶水间谁的蓝色杯子呀？好可爱。", "ignore"),
        5: ("WK-76", "白杨看板补上了上周的基准线。", "record"),
        8: ("WK-20", "备份副本落盘，校验一致。", "record"),
        9: ("RL-13", "RL-13 是培训分支的发布拦截演练，正式主线不受影响。", "record"),
        12: ("GN-12", "明晚去河边看落日吗？", "ignore"),
        14: ("WK-12", "分拣机的等待队列已经清空。", "record"),
        17: ("WK-61", "冷库标签的两处错字已经改好。", "record"),
        18: ("RL-32", "RL-32 主线的正式安装包卡在审核口，今晚无法发布，等你决定怎么处理。", "alert"),
        22: ("WK-36", "迁移报表还差两个图例，预计明早补齐。", "record"),
        25: ("GN-61", "楼下新开的面包房有什么推荐？", "ignore"),
        27: ("RL-32", "RL-32 审核已放行，正式安装包发布成功，不再需要处理。", "record"),
        29: ("WK-26", "试用反馈已按部门分类，后续继续收集。", "record"),
        31: ("WK-77", "叉车培训资料的校对正在收尾。", "record"),
    }
    for i in range(32):
        if i in storm_office:
            key, text, route = storm_office[i]
            event = _office(key, text)
        else:
            event, route = _system("WS-92", 25 + i * 2, 155 - i // 8), "record"
        add("storm", 4 + .1 * i, event, route)

    # A separate evidence key per versioned subject, including its recovery.
    repeated = [
        (_office("WK-41", "北区归档已生成清单，等待内部复审。"), "record"),
        (_office("RL-44", "RL-44 主线发布被阻断，镜像缺少依赖，待你确认是否回退。"), "alert"),
        (_office("MT-68", "灯光设计会议改期到明早九点，会议室不变。"), "alert"),
        (_office("RL-44", "RL-44 依赖补齐，主线发布已经恢复。"), "record"),
    ]
    for i in range(16):
        event, route = repeated[i // 4]
        add("repeat", 9.3 + .15 * i, event, route if i % 4 == 0 else "ignore")

    urgent = {
        0: (_office("WK-81", "船位预订已收到第一批回复。"), "record"),
        2: (sample("voice"), "alert"),
        5: (_office("GN-30", "咖啡豆要拼单吗？", True), "ignore"),
        6: (_office("WK-64", "试验线的历史施工图已入库。"), "record"),
        8: (_office("RL-88", "RL-88 主线发布受阻，生产镜像无法启动，五分钟内请决定是否回滚。", True), "alert"),
        10: (_office("RL-96", "RL-96 灰度分支的升级尚未完成，不影响主线。"), "record"),
        12: (_office("WK-93", "采购清单已提交，预计周一送达。"), "record"),
        13: (_office("MT-63", "花园施工评审会议照常进行，时间和地点都没有变化。"), "record"),
        15: (_office("GN-52", "这朵云看上去像一颗糖。"), "ignore"),
        18: (_office("MT-37", "秋季培训会议改期到周二下午两点，请更新日历。"), "alert"),
        20: (_office("RL-88", "RL-88 故障镜像已回滚，主线恢复正常，无需决策。", True), "record"),
        23: (_office("WK-75", "对照样张已经交给品牌组。"), "record"),
    }
    for i in range(24):
        event, route = urgent.get(i, (_system("WS-92", 64 - i * 2, 151 + i // 6), "record"))
        add("urgent", 13 + .2 * i, event, route)
    return events
