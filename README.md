# MuvLuv 网页助手

为《マブラヴ ガールズガーデンX》FANZA 网页版设计的跨平台 PC 助手，目标运行平台为 Windows、macOS 和 Linux。助手通过浏览器执行玩家选定的游戏任务，让桌面鼠标和前台窗口继续由玩家使用。游戏入口使用已验证的 [FANZA X 版页面](https://play.games.dmm.co.jp/game/muvluv_ggx_538269)。

浏览器扩展已提供剧情语音续播与当前游戏标签页静音。Python 助手支持迷宫周回和模拟训练。

[架构与功能设计](docs/design.md) · [迷宫周回与模板采集](docs/maze.md) · [剧情语音扩展](extension/README.md)

## 模拟训练

在已登录的本机 Chrome 中打开游戏，可以停在主页、「クエスト」或「バトルシミュレート」列表。在模拟训练关卡页或准备页重启时，脚本会先返回列表，再按指定顺序选择项目。命令在仓库根目录执行。

```powershell
.\.venv\Scripts\python.exe -m muvluv_assistant training
.\.venv\Scripts\python.exe -m muvluv_assistant training --types smart cute
```

默认按 `all → aggressive → smart → shy → cute` 执行。显式传入 `--types` 时按参数顺序执行，`--types all` 只打「全属性」。使用当前阵容，有可用的 `SKIP` 就点击。胜利后点「次へ」，留在当前项目继续挑战下一关。当前项目锁定或今日次数用尽时返回列表，败北时经「ホームへ」和「クエスト」返回列表，再选择下一项。

命令复用本机 Chrome 的现有游戏标签页和调试连接。如果未自动找到端点，可传 `--cdp-url`。识别模板默认读取 `.local/training-templates/manifest.toml`，可用 `--templates` 指定路径。识别超时会暂停，可用 `--failure-image artifacts/training-paused.png` 保存现场。
