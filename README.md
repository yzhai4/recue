# ReCue · 用户改口后，哪些旧故障该补报？

[**本地模型实测**](https://yzhai4.github.io/recue/bench.html)　·　[六组对照 CSV](docs/measurements.csv)　·　[实验报告](notes/local.md)　·　[逐事项核对](notes/comparison.md)　·　[全部归档](results/)　·　[模拟回放](https://yzhai4.github.io/recue/)　·　[自动验证](https://github.com/yzhai4/recue/actions/workflows/replay.yml)

> “之前说失败先记着。现在我要用星河的结果，过去 30 秒还没恢复的内存溢出也告诉我。”

任务已经失败，用户刚刚才想知道。只检查待发队列，会漏掉先前静默的任务。重放所有旧消息，又可能把已恢复的任务报一遍。ReCue 保存来源、任务号、最近状态和规则版本。改口时重审仍相关的事项，发出前核对证据和时限。

这是面向[魔搭 AI 公开赛 2027 课题 5.1](https://yinchao-ms-aiht2027.ms.show/5.1.html) 的独立预研原型。可运行两种实验。**本地模型实测**用真实模型、真实时钟和合成输入。**原理回放**用虚拟秒演示改口、撤销和排队。公开记录可以不装模型直接复算。

## 本地实测 · 把节省和漏报放在一起看

**同一套初筛和复核，在原文案上省了八成 Token，改写故障描述后就没能守住这个结果。** 原文案单、双并发分别省 **80.42% 和 80.52%**。与逐条推理一样，每种并发都漏了 24 项，实发的 192 项都正确。换用未参与设计的文案后，分别省 **78.75% 和 78.62%**，且各新增 18 次漏报。全部新增漏报都发生在模型读到消息之前。

在 Apple M5 Max 上运行 Qwen3-4B-Instruct-2507 Q4_K_M。下表为原文案，每行 36 条合成流各跑两遍。时间为 P95 毫秒。总量包含聊天、改口、重试和复核。提醒延迟只算按时命中的项目。

| 并发 | 方法 | 总 Token | 节省 | 聊天首段 | 答完 | 误扰 / 实发 | 按时 / 应报 | 提醒 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 逐条 | 355,050 | 基线 | 101 | 251 | 0/192 | 192/216 | 2,444 |
| 1 | 初筛＋复核 | 69,521 | 80.42% | 96 | 234 | 0/192 | 192/216 | 401 |
| 2 | 逐条 | 355,050 | 基线 | 142 | 619 | 0/192 | 192/216 | 2,334 |
| 2 | 初筛＋复核 | 69,169 | 80.52% | 152 | 390 | 0/192 | 192/216 | 241 |

- **每种容量，72 对回放发出的提醒都与逐条逐项一致。** 相同的 24 次漏报对应 4 种故障说法。双槽答完更快，首段 P95 增加约 10 毫秒。这里按预设规则判断误扰，不能据此推断真人感受。
- **哪部分省得多？** 去掉重投组，单、双并发只省 75.76%、75.91%。[同筛选条件下逐个问](notes/comparison.md)已省 78.44%。合批再复核在此基础上多省约 2 个百分点。[查每步账单](notes/costs.md)
- **换文案后，[“亮了黄灯，产物栏空着”](https://yzhai4.github.io/recue/bench.html?study=fresh&slots=1&case=harbor&branch=B&rep=1#sample)漏在初筛。** 两种容量都从逐条的 216/216 降到 198/216，误扰为 0/198。18 次新增漏报来自 3 条不同的普通群消息，每条测了 3 种规则和 2 轮。[改变初筛的后续诊断](results/topic-probe/reading.md)在这批已知文字上补回 18 项，但只省 76.46%、75.75%。
- **每秒 20 条，持续一分钟。** [单独压力流](https://yzhai4.github.io/recue/bench.html?slots=1&round=1&window=12#minute)全部订阅、没有重投。两轮合计，单、双并发省 72.62%、72.64%。单并发挽回 10 次判对却超时的提醒，峰值积压从 149 项降到 4 项。双并发按时命中的事项与逐条相同。

[![ReCue 本地模型实测。切换并发和负载，查看总 Token、短答延迟、误打扰率和按时召回。](assets/bench.png)](https://yzhai4.github.io/recue/bench.html)

**19.54% 的估算准吗？** 同一段输入的首轮单槽实付 34,804 / 177,525，剩余 19.605%，多用 107 个 Token。[逐轮核算](notes/forecast.md)显示，合计两轮单槽剩 19.581%，双槽剩 19.481%。

**核对一次复核的收益和代价。** [三次复核](https://yzhai4.github.io/recue/bench.html?study=confirm&slots=1&case=receipt&branch=B&rep=1&against=recue&trace=1#trace)一共花了 284 个 Token，挡住两条误报，保留一条主线故障。[另一个例子](https://yzhai4.github.io/recue/bench.html?study=confirm&slots=1&case=bookshelf&branch=A&rep=1&against=recue#sample)中，合批找到了真故障，逐条基线与复核都错过了它。

**两条故障只换位置，会改变结果吗？** [交换两行](https://yzhai4.github.io/recue/context.html)，核对同一条消息排在另一条主线故障前后时的原答。原文案 36 条目标有 11 条改变判定，新文案有 5 条。固定提示重跑，504 对原答全部一致。

**为什么改提示？** [打开初版误报样例](https://yzhai4.github.io/recue/bench.html?study=initial&slots=1&profile=rush&case=notify&branch=B&rep=1#sample)。模型给六条消息返回了六个标签，却把第 2 行的故障错报在第 4 行。初版在单、双槽分别只省 47.39% 和 47.01%，误打扰率为 18.92% 和 11.43%。复验换用新的群聊文案，保留原方法，另测只返回失败行号、再加批内初筛的两步改动。

[实测页面录屏](https://yzhai4.github.io/recue/local-bench.mp4) · [按章节跳转与字幕](notes/video.md) · [初测协议](notes/protocol.md) · [换文案复验](notes/transfer-protocol.md) · [复核协议](notes/confirmation.md) · [双槽诊断](notes/chat-probe.md) · [压力实验](notes/pressure.md) · [逐次日志与账单](results/)

## 复现

**已有记录。** 需要 Python 3.9 或更高版本。下载后只用标准库。在 Windows 上可将 `python3` 换成 `py -3 -X utf8`。

```sh
git clone https://github.com/yzhai4/recue.git
cd recue
python3 tools/reproduce.py
```

脚本运行单元测试，核对原理回放的 32 条轨迹和 16 行真值表，再从压缩记录重建实测输入、模型账单、通知和分位数。它还运行独立复算脚本，比对服务器任务数与用量，检查数据表和网页是否与记录一致。离线可双击 [docs/bench.html](docs/bench.html) 或 [docs/index.html](docs/index.html)。

**试一条真实信号流。** Apple Silicon 用户可运行下列命令。第一条校验或下载固定版本的 llama.cpp 和约 2.5 GB 的 GGUF 模型。第二条依次启动单槽、双槽，在同一条合成流上实际执行逐条推理、原合批和单条初筛加复核，列出原答与账单。

```sh
sh tools/fetch-mac.sh
python3 -m recue.live example
```

**完整重新计时。** 预留数小时和一个新目录。也可以只复测最关心的两组。

```sh
python3 tools/reproduce.py --out runs/my-test
python3 tools/reproduce.py --out runs/two-studies --studies confirm-v1 fresh-v1
```

两条命令任选一条。详见[运行时与示例](notes/runtime.md)和[分步命令和其他平台说明](notes/local.md)。安装包可用 `python3 -m pip install .`，命令行入口为 `recue` 与 `recue-live`。网页、工具脚本和归档结果保留在仓库里。

## 原理演示 · 虚拟时钟

[打开演示](https://yzhai4.github.io/recue/) · [50 秒中文字幕录屏](https://yzhai4.github.io/recue/walkthrough.mp4) · [回放格式](notes/replay.md)

```sh
python3 -m recue
```

M17 已经失败了 7 秒，此前从未进入提醒队列。M19 报过错但已经恢复。M31 有一条即将发出的旧提醒。下方三个小实验均无模型调用，展示确定性行为和反例。

[![ReCue 的事件时间线。第 10 秒改口，M17 在第 11 秒补报，M31 被撤销，B21 和 M52 照常送达。](assets/preview.png)](https://yzhai4.github.io/recue/)

### 试一　换一句话，其他信号不变

第 10 秒，用户可以替换星河项目的整条规则。前三组都取消原定第 14 秒的磁盘提醒。D 保留原规则，用来检查系统是否真的会发出旧提醒。下表为单槽、后台每段 1 秒的回放结果。

| 第 10 秒的选择 | 送达的事项与虚拟时刻 | 检查重点 |
|---|---|---|
| [A　回看 30 秒](https://yzhai4.github.io/recue/?case=A-1-1-0) | M17 @ 11s、B21 @ 13s、M52 @ 14s | 补报未恢复的旧故障，继续报新增 |
| [B　只记录](https://yzhai4.github.io/recue/?case=B-1-1-0) | B21 @ 13s | 星河静默，松林仍有急件 |
| [C　只报新增](https://yzhai4.github.io/recue/?case=C-1-1-0) | B21 @ 13s、M52 @ 14s | 旧故障不追溯 |
| [D　不改口](https://yzhai4.github.io/recue/?case=D-1-1-0) | B21 @ 13s、M31 @ 14s | 磁盘提醒正常触发 |

再打开 [M17 在发送时恢复](https://yzhai4.github.io/recue/?case=A-1-1-1)。第 10 秒已开工，第 11 秒收到恢复信号，旧结果在提交前作废。已经花掉的 1 秒仍出现在槽位记录里。

```sh
python3 -m recue trace A --recover
python3 -m recue receipts --repeat 10000 | python3 -m recue score
```

第二条命令给每次回放增加一万条同状态心跳。评分器仍应输出 `PASS`，重复信号不能刷新故障起点，也不能产生新提醒。该检查不测实际吞吐量。

### 试二　对话优先，为什么仍然会等？

同一份后台工作在第 9 秒开始，总量 7 秒。第 11 秒对话和急件一起到达。优先级只能决定下一个空槽给谁，已经开始的工作段必须运行至结束。

| A 分支的配置 | 聊天排队 | 聊天完成时刻 | 按时送达 | 错过截止 |
|---|---:|---:|---:|---|
| [单槽，连续 7 秒](https://yzhai4.github.io/recue/?case=A-1-7-0#queue) | 5 秒 | 17s | 1/3 | B21、M17 |
| [单槽，每段 1 秒](https://yzhai4.github.io/recue/#queue) | 0 秒 | 12s | 3/3 | 无 |
| [双槽，连续 7 秒](https://yzhai4.github.io/recue/?case=A-2-7-0#queue) | 0 秒 | 12s | 3/3 | 无 |
| [双槽，每段 1 秒](https://yzhai4.github.io/recue/?case=A-2-1-0#queue) | 0 秒 | 12s | 3/3 | 无 |

可以故意让评分失败。以下命令应列出漏报并返回退出码 **1**。换成 `--block 1` 后应通过。

```sh
python3 -m recue receipts --slots 1 --block 7 | python3 -m recue score
```

这里只测等待机制。每次普通提醒和对话都假定占槽 1 秒，规则更新和本地定时器不占槽，切分没有额外成本。真实推理的并发与回答时间见[实测报告](notes/local.md)。本项目还没有测试中断与恢复生成。

### 试三　已有状态不够，先读哪两段原文？

上面的样例靠状态表就能做对。另设一个[独立的取证小实验](https://yzhai4.github.io/recue/#evidence)，只给两次读取机会。一个方法优先覆盖最多的未知字段，另一个优先找足以改变结论的条件组合。两者都先选材料，再读其内容。

```sh
python3 -m recue.evidence
```

穷举四个布尔条件的 16 种取值，双方各能定案 8 种，只有 4 种重合。试试 `1010` 和 `1100`，能给出确定答案的方法正好反过来。这个反例提示我们，评估时要记录究竟救回了哪些事项。再用 `python3 -m recue.adaptive` 穷举两步选择，先读一段再决定下一段，最好能定案 12 种。串行等待和额外提示可能抵消节省。详见[规则、材料与双向反例](notes/evidence.md)。

## 代码与边界

| 想核对什么 | 从哪里开始 |
|---|---|
| 本地模型怎样接入、收费和调度 | [流式调用](recue/live/client.py) · [实时调度](recue/live/runtime.py) · [批内筛选](recue/live/adapter.py) · [复核队列](recue/live/confirm_runtime.py) |
| 哪些判断依赖真实模型 | [初测协议](notes/protocol.md) · [复验协议](notes/transfer-protocol.md) · [独立核算](tools/recount.py) |
| 换一条指令或插入信号 | [公共输入](recue/data/common.jsonl) · [三条改口指令](recue/data/edits.json) · [回放格式](notes/replay.md) |
| 什么情况会补报、撤销或过期 | [规则](recue/policy.py) · [状态与调度](recue/engine.py) |
| 哪些结果算错 | [离线目标](recue/data/goals.json) · [评分器](recue/scoring.py) · [反例测试](tests/test_replay.py) |
| 演示数字从哪里来 | [生成器](recue/export.py) · [浏览器核对脚本](tools/browser-check.cjs) |

阅读 Linger 的[多输入处理](https://github.com/simplexai-labs/linger/blob/5f282cb4338d380c9d0c31a7265b98c0e5287647/apps/node-services/src/agent/executor/run-loop.ts#L148-L160)、[优先级](https://github.com/simplexai-labs/linger/blob/5f282cb4338d380c9d0c31a7265b98c0e5287647/apps/node-services/src/model-tasks.ts#L32-L51)和[单槽测试](https://github.com/simplexai-labs/linger/blob/5f282cb4338d380c9d0c31a7265b98c0e5287647/apps/node-services/tests/agent/runner-gateway/model-queue.test.ts#L1493-L1519)启发了这组问题。ReCue 独立实现自己的调度规则，未接入 Linger，表中数据仅描述本仓库的合成场景。

待验证的重点是原始音频和截图接入、长时运行中的聊天体验、偏好自由表达，以及状态不足时按需补查原文的收益。当前没有完整的四路处置、真人打扰评价或魔搭社区同步发布。仓库暂未附开源许可证。
