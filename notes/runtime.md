# 从输入到通知

[快速开始](../README.md) · [读实测](local.md) · [实测与原理回放的区别](replay.md)

## 试一条真实推理

在 Apple Silicon 上从仓库根目录运行。只在第一步下载固定推理器和权重，已有文件会校验。后面的运行只访问回环地址。

```sh
sh tools/fetch-mac.sh
python3 -m recue.live example
```

默认取 L4 的第一个突发场景 `receipt`。先启动单槽服务，再启动双槽服务。每个服务都预热两次，先逐条，随后走原合批，最后对单条也初筛并独立复核多行中模型选中的消息。相同的 60 条外部信号里穿插 3 个短问和 1 次改口。每种方法排空后，终端列出模型原答、从提问到首段和完整答复的用时、写入通知队列的事项，以及漏报和误报。负的 Token 变化表示用量减少。此例没有换序、也不计算 P95。用[两轮完整对照](comparison.md)判断总体表现。

```sh
python3 -m recue.live example --study confirm --case receipt --branch B --slots 1
python3 -m recue.live example --study fresh --case harbor --branch C --slots 2
python3 -m recue.live example --study isolation --case meadow --branch A
```

A 包含过去 30 秒仍未恢复的内存溢出和新增故障，B 只记录，C 只报新增。改口只管星河项目。更换脚本时请同时指定所在组。最后一组比较逐条与先看话题和故障词再单问的 L3 方案。

| 负载 | confirm 原文案 | fresh 新文案 | isolation 单问 |
|---|---|---|---|
| 相对稀疏 | tiles、roster、turnstile | cobalt、maple、quartz | harbor、quartz、cobalt |
| 群聊突发 | receipt、bookshelf、parcel | harbor、summit、orchid | willow、meadow、cedar |
| 重复投递 | caption、cast、audio | willow、meadow、hazel | orbit、lark、mango |
| 急件插队 | greenhouse、palette、meter | granite、amber、delta | pepper、ferry、atlas |

在其他目录安装 Python 包后可用 `recue-live example`。本例与全量重测共用[服务启动配置](../recue/live/server.py)。`--model` 和 `--server` 分别指定本机的同版权重与推理服务程序。完整采集使用全新目录，短演示自动清理临时服务日志。

## 信号如何被处理

```mermaid
flowchart LR
    A[按预定时刻释放信号] --> B[最新状态与版本]
    B --> C{当前处理方式}
    C --> D[本地处理]
    C --> E[优先队列]
    E --> F[一或两个工作线程]
    F --> G[本地模型]
    F --> H[初筛后无需调用]
    G --> I[事件循环提交结果]
    D --> I
    H --> I
    I -->|多行选中需复核| E
    I --> J[重审规则与现状]
    J --> K[通知队列]
    J --> L[过期或撤销]
    I --> M[回答普通问答]
```

| 观察位置 | 行为和限制 |
|---|---|
| [信号](../recue/live/cases.py) | 单调时钟下的到达毫秒数 `t`，唯一投递号 `id`，可跨重投复用的修订号 `ref`，以及来源、正文、项目、对象、通道。真值只用于核对 |
| [运行时](../recue/live/runtime.py) | 用户改口和问答优先，其次是设备、转写和机器人，最后是普通群消息。已有推理不抢占。最早的普通批次等待至 60 毫秒或 6 条，繁忙时实际等待可以更长 |
| [改口](../recue/live/client.py) | 收到改口先冻结对应项目的发送。模型在三类许可范围内识别中文意图，只有最新规则返回才能生效。普通问答保留提问到达时的设备状态，不用未来事实回答 |
| [普通群批量判断](../recue/live/adapter.py) | 第二版使用失败行号，逐条模型也使用同一问题。越界、重复、空输出等无效批量结果会触发逐条重问 |
| [第三版筛查](../recue/live/eligibility.py) | 订阅内机器人保留推理，普通群消息同时出现相关话题与异常线索才问模型。合问和单问比较同一批候选。词表仍会漏掉未覆盖的说法 |
| [正候选复核](../recue/live/confirm_runtime.py) | L4 将原故障词表扩展到单条普通群消息。实际进入模型的普通群消息有至少两行时，模型选中的每条都回到队列逐条复核。复核占同一组槽位，只有再次命中才允许提交。|
| [决策与出口](../recue/policy.py) | 以实际到达顺序更新状态，用原故障起点判时限。发出前检查任务、事实修订、当前规则及已发集合。测试中每个新办公修订对应不同构建，未实现通用跨消息实体合并 |
| [审查](../recue/live/analysis.py) | 根据调用重建模型输入指纹、行号映射、状态和回执。计时从预定到达开始。首段记录在请求线程，不包含终端渲染。答完记录在主循环接收完整结果后 |

## 复现边界

这个程序把实时信号按时间释放，由本机模型做实际判断。数据来自合成文本、预先转写的交接信息和设备数值。尚未在麦克风、相机或操作系统通知服务上计时。普通问答彼此独立，没有带入整段消息历史。

短演示用于检查本机执行路径。用于方法比较的程序另外保存全量日志，锁定输入、模型版本、二进制构建号和评分规则。改变接入设备、上下文、模型、缓存策略或偏好范围后，需为新实验重新测量。阿拉伯数字编号、同一项目和固定诊断词在本批数据中重复出现，不能替代自然分布评测。
