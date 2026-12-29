# ReCue · 用户改口后，哪些旧故障该补报？

[**打开交互演示**](https://yzhai4.github.io/recue/)　·　[50 秒中文字幕录屏](https://yzhai4.github.io/recue/walkthrough.mp4)　·　[复现与输入格式](notes/replay.md)　·　[自动测试](https://github.com/yzhai4/recue/actions/workflows/replay.yml)

> “之前说失败先记着。现在我要用星河的结果，过去 30 秒还没恢复的内存溢出也告诉我。”

M17 已经失败了 7 秒，此前从未进入提醒队列。M19 也报过错，但已经恢复。M31 有一条即将发出的旧提醒。**只检查待发队列会漏掉 M17，重发全部历史又会误报 M19。** ReCue 用同一段观测回放四种指令，核对哪些提醒发出、哪些作废，以及另一项目的急件有没有被耽误。

这是面向[魔搭 AI 公开赛 2027](https://modelscope.cn/active/AIHT2027) 课题 5.1 的独立预研原型。输入为合成的麦克风转写、本机状态和群消息，采用固定中文指令与虚拟时钟。无需账号、模型、传感器或 API 密钥。

[![ReCue 的事件时间线。在第 10 秒改口，M17 在第 11 秒补报，M31 被撤销，B21 和 M52 照常送达。](assets/preview.png)](https://yzhai4.github.io/recue/)

## 在本机复现

需要 Python 3.9 或更高版本。下载后全程可离线，只用标准库。在 Windows 上可将 `python3` 换成 `py -3 -X utf8`。

```sh
git clone https://github.com/yzhai4/recue.git
cd recue
python3 -m recue
python3 -m unittest discover -v
python3 -m recue.export --check
```

第一条 Python 命令打印四组回执与拥塞对照。最后一条重新计算 **32 条轨迹和 16 行真值表**，逐字节比对网页使用的数据。直接双击 [docs/index.html](docs/index.html) 也能离线交互。录屏保存在 [docs/walkthrough.mp4](docs/walkthrough.mp4)。

## 试一　换一句话，其他信号不变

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

## 试二　对话优先，为什么仍然会等？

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

这里只测等待机制。每次普通提醒和对话都假定占槽 1 秒，规则更新和本地定时器不占槽，切分没有额外成本。真实推理能否中断、恢复开销和后端是否真能并行，需要另测。

## 试三　已有状态不够，先读哪两段原文？

上面的样例靠状态表就能做对。另设一个[独立的取证小实验](https://yzhai4.github.io/recue/#evidence)，只给两次读取机会。一个方法优先覆盖最多的未知字段，另一个优先找足以改变结论的条件组合。两者都先选材料，再读其内容。

```sh
python3 -m recue.evidence
```

穷举四个布尔条件的 16 种取值，双方各能定案 8 种，只有 4 种重合。试试 `1010` 和 `1100`，能给出确定答案的方法正好反过来。这个反例提示我们，评估时要记录究竟救回了哪些事项。详见[规则、材料与双向反例](notes/evidence.md)。

## 代码与边界

| 想核对什么 | 从哪里开始 |
|---|---|
| 换一条指令或插入信号 | [公共输入](recue/data/common.jsonl) · [三条改口指令](recue/data/edits.json) · [回放格式](notes/replay.md) |
| 什么情况会补报、撤销或过期 | [规则](recue/policy.py) · [状态与调度](recue/engine.py) |
| 哪些结果算错 | [离线目标](recue/data/goals.json) · [评分器](recue/scoring.py) · [反例测试](tests/test_replay.py) |
| 演示数字从哪里来 | [生成器](recue/export.py) · [浏览器核对脚本](tools/browser-check.cjs) |

阅读 Linger 的[多输入处理](https://github.com/simplexai-labs/linger/blob/5f282cb4338d380c9d0c31a7265b98c0e5287647/apps/node-services/src/agent/executor/run-loop.ts#L148-L160)、[优先级](https://github.com/simplexai-labs/linger/blob/5f282cb4338d380c9d0c31a7265b98c0e5287647/apps/node-services/src/model-tasks.ts#L32-L51)和[单槽测试](https://github.com/simplexai-labs/linger/blob/5f282cb4338d380c9d0c31a7265b98c0e5287647/apps/node-services/tests/agent/runner-gateway/model-queue.test.ts#L1493-L1519)启发了这组问题。ReCue 独立实现自己的调度规则，未接入 Linger，表中数据仅描述本仓库的合成场景。

下一步会用固定模型和同一批原始信号，对照逐条推理、去重合批的状态表和按需回读，同时核算总 Token、急件按时召回、误扰和对话延迟。**当前未测真实模型延迟或 Token 节省率。** 32 条预生成轨迹来自同一组脚本，不能视作 32 个独立测试场景。
