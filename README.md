# MuvLuv 网页助手

为《Muv-Luv 少女庭园》（マブラヴ ガールズガーデン）设计的跨平台 PC 助手，目标运行平台为 Windows、macOS 和 Linux。助手通过浏览器执行玩家选定的游戏任务，让桌面鼠标和前台窗口继续由玩家使用。[已验证的游戏入口](https://play.games.dmm.co.jp/game/muvluv_ggx_538269)

浏览器扩展支持剧情语音续播，以及一键静音或恢复当前游戏标签页的声音。Python 助手支持迷宫周回和模拟训练。

[架构与功能设计](docs/design.md) · [迷宫周回与模板采集](docs/maze.md) · [模拟训练](docs/training.md) · [剧情语音扩展](https://github.com/ddddyyyy/muvluv-story-voice-extension)

克隆后在项目根目录运行 `git submodule update --init --recursive`。迷宫、模拟训练和截图命令会启动独立 Chrome，并在打开游戏前自动加载 `extension` 子模块里的剧情语音扩展。独立窗口默认使用 `.local/browser-profile/`，首次在该窗口登录，以后复用该目录保存的登录状态和扩展设置。用 `--profile` 指定其他专用目录。扩展测试可运行 `node --test extension/tests/extension.test.cjs`。

## 图形界面

先运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` 安装依赖。Windows 双击 `open-gui.cmd`，即可在桌面窗口配置并启动所有现有任务。也可运行 `.\.venv\Scripts\python.exe -m muvluv_assistant.gui`。界面提供迷宫、模拟训练、通用推图、截图、框选裁图和识别检查，支持保存预设、查看日志与停止任务。[界面使用与实现](docs/desktop-ui.md)

## 手动游玩与脚本接手

迷宫、模拟训练和通用推图运行时自动保存[运行诊断日志](docs/runtime-diagnostics.md)，日志区显示本次目录路径。遇到内存不足或页面崩溃后保留整个目录，即可对齐崩溃前的进程内存、系统内存和任务进度。

Windows 可双击 `open-game.cmd`。也可在仓库根目录运行：

```powershell
.\.venv\Scripts\python.exe -m muvluv_assistant browser
```

游戏窗口自动加载语音扩展，可以手动游玩。启动命令结束后浏览器保持打开，需要脚本接手时运行所需任务：

```powershell
.\.venv\Scripts\python.exe -m muvluv_assistant maze --rounds 2 --auto-enter
.\.venv\Scripts\python.exe -m muvluv_assistant training --types smart cute
```

两个任务任选其一。任务复用同一专用窗口与当前页面，结束后可以继续手动玩。接管已经进行的迷宫用 `maze --rounds 2 --resume`，按提示确认画面后开始。自定义 `--profile` 时，游戏启动与任务使用相同路径。运行任务时让脚本操作游戏。GUI、任务或启动终端退出后，Chrome 保持打开。关闭所有助手浏览器窗口，或在 GUI 设置中点「关闭助手浏览器」，即可退出浏览器。

## 模拟训练

主线与活动也可在选好节点后运行 `.\.venv\Scripts\python.exe -m muvluv_assistant progress`，连续战斗至剧情入口、战败或无法继续识别的页面。[通用推图说明](docs/progress.md)

在仓库根目录运行命令。脚本在独立窗口识别游戏画面后启动，首次登录或登录过期时按终端提示操作。可从主页、「クエスト」或「バトルシミュレート」列表开始。从训练关卡页或准备页重启时，脚本先回列表，再按指定顺序选择项目。

```powershell
.\.venv\Scripts\python.exe -m muvluv_assistant training
.\.venv\Scripts\python.exe -m muvluv_assistant training --types smart cute
```

默认按 `all → aggressive → smart → shy → cute` 执行。显式传入 `--types` 时按参数顺序执行，`--types all` 只打「全属性」。使用当前阵容，有可用的 `SKIP` 就点击。胜利后点「次へ」，留在当前项目继续挑战下一关。当前项目锁定或今日次数用尽时返回列表，败北时经「ホームへ」和「クエスト」返回列表，再选择下一项。

识别模板默认读取 `.local/training-templates/manifest.toml`，可用 `--templates` 指定路径。识别超时会暂停，可用 `--failure-image artifacts/training-paused.png` 保存现场。
