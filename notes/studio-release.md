# ReCue 1.0 交付清单

| 材料 | 核对入口 |
|---|---|
| 独立源码和本机启动 | [安装及一键命令](../README.md) · [配置与接口](studio.md) |
| 三类信号与四种负载 | [输入说明](studio-streams.md) · [固定时间表](../results/studio-v1-fixed/input.json) |
| 工作台录屏 | [无声 MP4](../docs/recue-studio.mp4) · [录制方法](studio-video.md) |
| 失败和修正后的对照 | [首次](../results/studio-v1/report.md) · [复测](../results/studio-v1-fixed/report.md) · [协议](studio-benchmark.md) |
| 用量和回执 | [独立核对脚本](../tools/studio-check.py) · [评测驱动](../recue/studio/benchmark.py) |
| 回归测试 | [调度与回执](../tests/test_studio_engine.py) · [输入](../tests/test_studio_streams.py) · [模型](../tests/test_studio_model.py) · [规则](../tests/test_studio_rules.py) · [计分](../tests/test_studio_benchmark.py) |

## 贡献说明草稿

本项目围绕低并发下的信号处理与对话式规则修改展开。工作台将前台调度、按需读原文、规则版本、撤回和可核验的通知回执放在同一运行过程中。验证包括合成多源输入、逐项提醒匹配、两种并发上限的真实推理和首次超出用量线后的修正复测。沿用 ReCue 已有的本机 llama.cpp 启动参数、模型接口工具和异常词表。实现、测试、材料整理和复核使用了 AI 编程辅助。本说明描述项目工作内容，最终提交前由参与者核实各自贡献。

## 双平台材料

GitHub 交付分支为 [studio-v1](https://github.com/yzhai4/recue/tree/studio-v1)。模型和运行时由安装脚本按固定版本另行获取。仓库不含推理器、模型权重、用户聊天数据库和密钥。回放信号与录屏均使用合成数据。音频由 eSpeak NG 的 cmn 语音生成，仅用于模拟输入。

魔搭项目建议使用相同版本的源码和评测文件，名称可用「ReCue · 低并发事件驱动个人助理」。项目简介可写为「在本机以一到两个模型请求槽处理办公消息、语音样本与设备状态。通过聊天变更关注规则，查看即时提醒、延后汇总以及每次判断的证据和成本。附可复现的逐条推理对照与完整回执。」展示素材使用上述录屏，评测入口指向同一版本的复测报告和历史负结果。

当前尚未创建魔搭项目，也没有进行平台间的双向关联、正式赛事提交或向 Linger 提交合并请求。未附开源许可证。公开可读和已完成开源授权是两项不同的状态。同步发布前需按实际选择处理授权，并核对双向链接、项目版本及文件清单。
