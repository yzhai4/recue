# ReCue 1.0 · 本机事件助理

在一个窗口里聊天、修改关注规则、观察后台信号和主动提醒。运行在本机的 Python 服务通过 llama.cpp 调用 Qwen3-4B，可替换为其他本机模型。独立安装，无需 Linger、云端账号或桌面 oMLX。

[51 秒实机录屏](docs/recue-studio.mp4) · [单、双并发对照](results/studio-v1-fixed/report.md) · [首次未过线的记录](results/studio-v1/report.md) · [架构和局限](notes/studio.md) · [课题 5.1](https://yinchao-ms-aiht2027.ms.show/5.1.html)

## 本机运行

在 Apple Silicon Mac 上，使用 Python 3.11。源码包及 wheel 均不包含模型。下载脚本会校验本机现有文件，仅在缺失时从发行方获取固定推理器和约 2.5 GB 权重。

```sh
git clone --branch studio-v1 --single-branch https://github.com/yzhai4/recue.git
cd recue
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
sh tools/fetch-mac.sh
recue-studio --open
```

打开 [本机工作台](http://127.0.0.1:28520/)。终端按 Ctrl+C 退出。也可以运行 `python -m recue.studio --slots 1 --idle 60 --home ./runs/workspace`。每个实例使用单独的工作目录。默认只监听本机地址，数据保存在 `~/.local/share/recue/studio.sqlite`，含聊天与信号原文。请用合成或脱敏信息，不要将服务转发到公网。

## 一分钟体验

1. 右侧点击「投递语音样本」。默认会议改期延后汇总。点「立即汇总」查看对应条目。
2. 左侧输入「以后也提醒我会议改期」。等规则版本更新后再投同一语音，观察新的主动提醒。点「查看依据」查看证据和版本。
3. 选择「多源混合」并播放，在消息到达期间提问「下午三点的评审提前半小时，改到了几点？」。留意主线受阻提醒、重复投递和后续恢复。
4. 在右边试投一条自己的消息。用相同事项编号表示更新。「急件」提高处理优先级，发不发提醒仍按规则决定。「读取本机状态」只读取负载与磁盘数值。其余回放不会读取真实工作消息。
5. 点击页顶 Token 查看调用明细。「停止」中止当前对话。「释放模型」卸载工作台启动且不再繁忙的推理器。默认空闲 60 秒自动释放，聊天和规则保留。

## 本次测量

两种并发上限都从 **13,536 降到 2,563 Token**，用量为逐条的 **18.93%**。每组 80 次投递，含 12 次重复、两次普通提问、一次明确改口和本地汇总。模型输入和输出均计入。每组的 7 个目标均按时收到，无额外立即提醒，目标汇总 1/1。样本中仍有 6 次「静默记录」和「忽略」分错，首个关键提醒在冷启动时更慢。

| 并发上限 | 方案 | 调用 | 聊天首段 / 完成 P95 | 关键提醒 P95 | 误打扰 |
|---|---|---:|---:|---:|---:|
| 1 | 逐条 | 82 | 125 / 160 ms | 347 ms | 0/7 |
| 1 | ReCue | 16 | 56 / 79 ms | 538 ms | 0/7 |
| 2 | 逐条 | 82 | 97 / 200 ms | 412 ms | 0/7 |
| 2 | ReCue | 16 | 55 / 89 ms | 752 ms | 0/7 |

这是同一套合成输入上的产品复测。每个容量、每个方案各一轮。双槽逐条的工作峰值为 2，ReCue 的峰值为 1。每组只有两个短问，P95 是其中较慢的一次。计时止于服务端回执，不含浏览器刷新。未见流、纯无重投流、任意自定义规则以及真实用户的打扰感均需另行验证。

## 复现

```sh
# 从仓库根目录执行。前两条不启动模型。
python -m unittest discover -q
python -m recue.studio.benchmark --out results/studio-v1-fixed --rescore
# 另选一个空目录，约一至数分钟，实际运行四组本机推理。
python -m recue.studio.benchmark --out runs/acceptance
```

[固定输入](results/studio-v1-fixed/input.json) · [测量协议](notes/studio-benchmark.md) · [输入适配器](notes/studio-streams.md) · [录屏复现](notes/studio-video.md) · [交付清单](notes/studio-release.md) · [历史研究与旧版回放](README-research.md)

仓库保留旧版 `recue` 和 `recue-live` 命令。旧版逐条分类、原理回放和本工作台使用不同的输入与成本口径。暂未附开源许可证，魔搭同步发布待完成。
