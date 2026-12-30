# 录制 ReCue 1.0 工作台

[录制脚本](../tools/record-studio.cjs) 用 Playwright 操作实际页面，录制单个 Chromium 标签页，保留 WebM，再由 FFmpeg 输出无声的 H.264 MP4。底部步骤提示、细橙框和点击光圈由脚本绘制。提醒、回复、规则、时间和 Token 来自运行中的工作台。视频保持原速，正常约一分钟，冷加载及排队会改变总时长。

## 准备

在仓库根目录使用两个终端。先按 [README](../README.md) 准备本地 Qwen3-4B 和 llama.cpp。录制另需 Node.js 20 或以上、可显示中文的字体、Playwright Chromium 与支持 libx264 的 FFmpeg。以下命令在独立临时目录安装录制依赖，不修改项目的 Python 依赖。

在终端一启动专用工作台，保留新建的数据目录，方便核对录制中的回执。

```sh
DEMO_HOME="$(mktemp -d)"
printf '录制数据保存在 %s\n' "$DEMO_HOME"
python3 -m recue.studio --home "$DEMO_HOME" --port 28523 --slots 2
```

在终端二运行录制。脚本需要一个尚不存在的输出目录。

```sh
TOOLS="$(mktemp -d)"
npm install --prefix "$TOOLS" playwright@1.61.1
"$TOOLS/node_modules/.bin/playwright" install chromium
NODE_PATH="$TOOLS/node_modules" node tools/record-studio.cjs runs/studio-video
ffprobe -v error -show_entries stream=codec_name,width,height:format=duration runs/studio-video/recue-studio.mp4
```

已安装 Playwright 时可复用本机依赖。环境变量 `RECUE_PLAYWRIGHT` 可指定 Node 模块名或绝对路径，默认值为 `playwright`。可用 `RECUE_CHROMIUM` 和 `FFMPEG` 指定已安装的可执行文件。成功后终端一按 Ctrl+C 停止专用工作台。

## 录制内容与核对

1. 查看默认规则。第一次投递内置麦克风模拟样本，等待「延后汇总」回执，再点「立即汇总」检查内容。样本使用 [校验过的配套转写](studio-streams.md)，视频不播放声音。
2. 在对话中发送「以后也提醒我会议改期」。等待规则版本变为 v2，再投递同一段语音。打开新的即时提醒核对来源、依据和实际用量。
3. 播放多源混合流。在合成办公消息、语音与系统数值到达期间提问。脚本检查提问确实位于回放期间、回答中出现 14:30，并检查 A-83 的实际提醒。
4. 打开逐次调用账单，确认用量齐全。释放模型，等待页面恢复为「按需加载」。

录制固定使用 `http://127.0.0.1:28523/`。脚本在启动浏览器前检查数据目录对应的工作台没有消息、调用和信号历史，拒绝连接常用的 28520 实例。录制期间请独占该演示实例。脚本只允许预定的页面资源和操作，不读取真实主机负载，不对接外部账号。视频仅用于演示交互，性能比较以[独立评测](studio-benchmark.md)为准。

如预期行为未出现，脚本会退出并保留已有的浏览器原始录像。重新录制请使用新的数据目录及输出目录，同时保留旧回执用于诊断。不要将工作台数据库或私人对话与视频一同发布。
