# 怎样复现和改写一条回放

从[项目根目录](../README.md)运行。Python 3.9+，UTF-8。回放、评分和生成网页数据均不依赖第三方包。输入只使用本仓库构造的虚拟项目和任务。

## 先运行，再看答案

```sh
python3 -m recue stream A > recue-a.jsonl
python3 -m recue run < recue-a.jsonl
python3 -m recue trace A
python3 -m recue receipts | python3 -m recue score
```

第二条和第三条命令应输出相同 JSON。若在 Windows 运行，建议在支持 UTF-8 管道的终端使用 `py -3 -X utf8`。也可以直接导入函数，自己替换输入。

```python
from recue.engine import replay
from recue.scenario import stream

events = list(stream("A"))
# 把第 11 秒的恢复信号插入同秒的对话前。r1 是这次新观测的唯一 ID。
pos = next(i for i, row in enumerate(events) if row["id"] == "q1")
events.insert(pos, {"id": "r1", "t": 11, "source": "host",
                    "data": {"job": "M17", "state": "ok"}})
trace = replay(events, slots=1, block=1)
print([(a["job"], a["t"]) for a in trace["alerts"]])
# [('B21', 13), ('M52', 14)]
```

无需安装即可复现。需要在其他目录调用时，可选在独立虚拟环境中运行 `python3 -m pip install .`，然后调用 `recue trace A`。打包步骤可能下载构建工具。网页和测试留在源码仓库里。

## 时钟和来源

JSONL 每行含 `t`、`id`、`source`、`data` 四项。时间为整数秒，等于系统获知该观测的时刻，按非递减顺序排列，任意相邻两条最多相隔 10,000 秒。负数是预热期。观测 ID 为非空唯一字符串。末行必须是 `clock`，结束时只结算，不开始新工作。

| source | data 示例 | 含义 |
|---|---|---|
| mic_asr | 星河负责任务 M17、M52。 | 模拟转写，提供本机任务的归属 |
| host | `{"job":"M17","state":"oom"}` | 本机的最新状态，可取 oom、disk_error 或 ok |
| office | 松林项目的主构建 B21 已失败。 | 群消息能报告失败或恢复，不能改规则 |
| chat | 星河：只记录。 | 项目规则替换，立即生效，其他项目保留原设置 |
| chat | M17 当前状态？ | 普通查询，显示完成时的状态 |
| work | `{"seconds":7}` | 同一串行后台任务的工作量 |
| clock | 回放结束 | 包含本秒的到达与完成，之后停止 |

仅识别[样例](../recue/data/common.jsonl)与[三条指令](../recue/data/edits.json)的固定句式，保留空格和中文标点。项目名限 1–16 个基本汉字，任务号为一个大写字母加 1–8 位数字。假定这些 ID 全局无歧义。一个群构建号只能属于一个项目，不能复用为本机任务号。普通群消息会被忽略，未知聊天命令会报错。没有通用自然语言解析、真实音频、截图或私密聊天记录。

同一秒先按输入顺序更新到达的状态和规则，再重审待处理事项，最后按以下次序执行。同秒同一字段的多个修订仍按流内顺序生效。

1. 结算本秒完成的查询和提醒。提醒的状态来源、项目、规则版本和时限需仍然匹配，否则丢弃结果。已送达的提醒保留原始收据。
2. 触发仍有效的本地定时器，登记到期未完成的事项。截止秒可结算已完成工作。普通提醒耗时 1 秒，在截止秒才有空槽已经来不及。
3. 空槽先给普通查询，随后按截止时间、任务号选提醒，再运行一段后台工作。`--slots` 允许 1 或 2，`--block` 允许 1–7 秒。只有后台工作可切分，已开始的一段不可抢占。

内存溢出从故障开始计时。改口追溯的旧故障从改口时计时。A 包含恰好落在过去 30 秒左边界的事项。C 严格要求起点晚于改口时刻。相同状态的重复上报沿用首次观测 ID，恢复后再次失败获得新的事件 ID。M00 在窗口外，M19 已恢复，云杉 B22 没有提醒规则。

## 回执、反例和退出码

- `trace` 和 `run` 输出完整诊断。看 `alerts` 里的送达时刻、故障起点 ID、规则、证据，看 `log` 里的待发、撤销、过期和丢弃。普通查询的 `answers.wait` 只计排队，完成时刻还包含 1 秒处理时间。`spans` 记录分配区间 `[start,end)`，若自定义时钟截断仍在执行的工作，排定的 end 可晚于回放终点，`unfinished` 标记未结清。留档为进程内状态和日志。
- `receipts` 一次输出 A/B/C/D 四个数组。`score` 仅检查**可见提醒**。每个故障按起点 ID 一对一匹配，收据需按时刻排序，项目、任务、事实、规则和证据 ID 集合必须一致。多发、少发、重复、引用未来观测或越窗均失败。四组都通过返回 0，评分不符返回 1，输入格式或参数错误返回 2。可解析但结构不符的评分输入算评分失败。
- [评分目标](../recue/data/goals.json)只适用于内置时序。切换 `--recover` 时，M17 恰在最早可能的发送时刻恢复，对应提醒从目标中移除。任意修改观测后需要另定目标。收据自身提供时间和出处，不能用这套公开样例检验独立系统是否真的访问过证据。策略主体不接收分支名，也不读评分文件。驱动器和策略仍在同一进程，不提供盲测隔离。

```sh
python3 -m recue receipts --recover | python3 -m recue score --recover
python3 -m recue receipts --slots 2 --block 7 | python3 -m recue score
python3 -m recue receipts --repeat 10000 | python3 -m recue score
```

## 复核网页

网页使用预计算轨迹，计算过程见 [export.py](../recue/export.py)。四种规则 × 两档槽位 × 两种工作段长 × 发送时是否恢复，合计 32 条。每一条的送达情况、错误和工作区间都来自 Python。完整 JSON 可从网页下载。图中只突出五个任务，展开输入表可看全部观测。

```sh
python3 -m recue.export --check
python3 -m unittest discover -v
```

修改样例时，运行 `python3 -m recue.export` 重新生成网页数据。网页投影只针对演示脚本，改变任务名、秒数等结构也要相应改图。自定义轨迹请用命令行。

另提供可选的 [Chromium 端到端检查](../tools/browser-check.cjs)。在仓库根目录使用 Node 24 和 Playwright 1.62.1，安装开发依赖及浏览器时需要网络。此脚本在四种宽度逐秒对照 32 条轨迹的回执，核对每个工作段的横坐标、取证表与导出 JSON。

```sh
npm install --no-save --package-lock=false playwright@1.62.1
npx playwright install chromium
node tools/browser-check.cjs
node tools/browser-check.cjs https://yzhai4.github.io/recue/
```
