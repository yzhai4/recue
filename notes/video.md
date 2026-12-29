# 实测录屏 · 章节与字幕

[播放录屏](https://yzhai4.github.io/recue/local-bench.mp4) · [打开实测页面](https://yzhai4.github.io/recue/bench.html) · [交换两行](https://yzhai4.github.io/recue/context.html) · [完整报告](local.md)

本段共 101.4 秒，1440 × 900，中文画面字幕，无声。展示已归档的本地实际推理。播放和切换网页时不会访问模型。点时间跳转，播放器不支持定位时可手动拖动。

| 时间 | 操作 | 字幕 |
|---|---|---|
| [00:00](https://yzhai4.github.io/recue/local-bench.mp4#t=0) | ReCue | 在 Mac 上用本地 Qwen3-4B 处理合成信号。这里回看真实推理记录，先看单并发。 |
| [00:05](https://yzhai4.github.io/recue/local-bench.mp4#t=5) | 逐条对照 | 初筛和复核一共省下 80.42% 的 Token。应报 216 项，逐条命中 192 项，新方案命中 192 项。 |
| [00:10](https://yzhai4.github.io/recue/local-bench.mp4#t=10) | 双并发 | 总 Token 节省 80.52%。短答完成 P95 从 619 变为 390 毫秒。请同时核对误扰和漏报。 |
| [00:15](https://yzhai4.github.io/recue/local-bench.mp4#t=15) | 用户改口 | 用户只想记录星河的故障，松林的主构建失败仍要报。左侧是原合批，右侧加了单条初筛和复核。 |
| [00:20](https://yzhai4.github.io/recue/local-bench.mp4#t=20) | 复核要排队 | 同一时间刻度下，每条横线都对应一次实际请求。橙红色是把多行里选出的候选单独问一遍。 |
| [00:25](https://yzhai4.github.io/recue/local-bench.mp4#t=25) | 真的少打扰了吗 | 三次复核共花 284 个 Token。B145、B813 都不是主线故障。B263 仍然要报。 |
| [00:30](https://yzhai4.github.io/recue/local-bench.mp4#t=30) | 漏掉的 B925 | 原合批认出了主线编译故障。单问却返回了 0，这条真提醒也被挡住。逐条基线同样漏了它。 |
| [00:35](https://yzhai4.github.io/recue/local-bench.mp4#t=35) | 交换两行 | 单独做位置对照。把书架同步排到另一条主线故障后面，模型从只选第 2 行变为两条都选。 |
| [00:41](https://yzhai4.github.io/recue/local-bench.mp4#t=41) | 也可能误选 | 这次改动还没合进主线。它排在第二行时却被选中了。两轮相同提示的原答全部一致。 |
| [00:47](https://yzhai4.github.io/recue/local-bench.mp4#t=47) | 换文案再测 | 沿用原来的筛选条件。这次相对逐条有 18 项新增漏报。挽回别的事项不能抵消这笔损失。 |
| [00:52](https://yzhai4.github.io/recue/local-bench.mp4#t=52) | 读一条原文 | 比较同一事项的模型原答与初筛记录。跳过一条消息后，后续复核就再也看不到它。 |
| [00:57](https://yzhai4.github.io/recue/local-bench.mp4#t=57) | 放宽筛选 | 看过漏报以后，另跑一次对照。双并发下，改筛工程话题比筛故障词挽回 18 项，较逐条省 75.75%。 |
| [01:03](https://yzhai4.github.io/recue/local-bench.mp4#t=63) | 换文案 · 双槽 | 总 Token 节省 78.62%，短答完成 P95 为 364 毫秒。按时提醒 198 / 216。 |
| [01:07](https://yzhai4.github.io/recue/local-bench.mp4#t=67) | 连续一分钟 | 每秒 20 条办公消息，没有重投。单并发省 72.62%，积压峰值从 149 降到 4，挽回 10 次超时。 |
| [01:12](https://yzhai4.github.io/recue/local-bench.mp4#t=72) | 首轮最后 5 秒 | 逐条答完短问用了 138 毫秒，B2197 却等到 8.28 秒才判对。初筛加复核在 127 毫秒时发出提醒。 |
| [01:18](https://yzhai4.github.io/recue/local-bench.mp4#t=78) | 为什么要改合批 | 初版单并发省了 47.39%。六个标签的数量正确，模型却把第 2 行故障报到了第 4 行。 |
| [01:23](https://yzhai4.github.io/recue/local-bench.mp4#t=83) | 候选逐个问 | 另一批文案上，候选集合相同。分开问省 79.64%，合问省 81.90%，两者都没有误扰。 |
| [01:28](https://yzhai4.github.io/recue/local-bench.mp4#t=88) | 负载会改变结论 | 稀疏组只有 12 条外部信号。聊天和改口开销仍然存在，八成目标会更难。 |
| [01:32](https://yzhai4.github.io/recue/local-bench.mp4#t=92) | 重投很多时 | 60 条信号里有 48 条重投。只用这一组估计全天节省率会误导。 |
| [01:36](https://yzhai4.github.io/recue/local-bench.mp4#t=96) | 复算与试用 | 用仓库里的原始记录离线复算，或在本机执行 recue-live example。语音接入和真人打扰偏好仍待验证。 |

## 复录这段演示

仓库中的网页可直接离线使用。复录时另外需要 Node.js、Playwright 及其 Chromium 浏览器、含 libx264 的 FFmpeg 及 ffprobe。以下命令在仓库根目录运行，输出目录需未创建。实际时长随浏览器而变。

```sh
node tools/record-bench.cjs film
python3 tools/encode-bench.py film
```

若想亲自运行真实推理，见[本机运行说明](runtime.md)。只核对录屏里展示的数字与样例，可以在仓库根目录执行 `python3 tools/reproduce.py`，再按相同条件选择页面控件。
