<div align="center">

<img src="docs/images/banner.png" width="100%" alt="Muv-Luv 少女庭园助手：迷宫周回、模拟训练、通用推图" />

**让重复探索交给助手，把鼠标留给自己。**

《マブラヴ ガールズガーデン》PC 网页版助手 · FANZA / 普通版可切换

[下载 Release](https://github.com/ddddyyyy/muvluv-web-assistant/releases) · [快速开始](#快速开始) · [界面预览](#界面预览) · [使用文档](#使用文档) · [反馈问题](https://github.com/ddddyyyy/muvluv-web-assistant/issues)

![Checks](https://github.com/ddddyyyy/muvluv-web-assistant/actions/workflows/checks.yml/badge.svg)
![Release build](https://github.com/ddddyyyy/muvluv-web-assistant/actions/workflows/release.yml/badge.svg)

</div>

## 可以做什么

| 功能 | 助手负责的事 |
| --- | --- |
| **迷宫周回** | 可指定目标层并自动切换，留空沿用当前层与阵容；支持菜单进入及接管当前一轮。 |
| **路线与事件** | 调整休息、事件、普通、高危四类路线优先级；事件默认选第一项，中途商店跳过购物。 |
| **结算采购** | 按报告 II → 报告 I → 其他 Daily → 采掘等顺序处理，分别配置报告属性、装备和圣遗物页签优先级。 |
| **模拟训练** | 按指定属性顺序挑战，可用时跳过战斗；胜利继续下一关，战败、锁定或次数用尽后换下一个项目。 |
| **通用推图** | 在选好的主线或活动节点连续战斗，遇到剧情入口、战败或无法继续时停止。 |
| **方案与日志** | 保存不同任务方案，查看带时间戳的日志，暂停时保留现场截图和诊断记录。 |
| **截图与识别** | 采集游戏画面、裁剪模板、检查识别，方便适配游戏更新。 |
| **语音扩展** | 随包加载[剧情语音助手](https://github.com/ddddyyyy/muvluv-story-voice-extension)，支持语音续播、网页快捷按钮与标签页静音。 |

助手通过独立的专用浏览器窗口操作网页画布，运行时无需占用桌面鼠标。任务和 GUI 退出后，游戏窗口仍可保留供手动游玩。

## 界面预览

下面是实际 Qt 窗口的演示配置截图，不包含账号、登录状态或个人目录。

### 迷宫探索与路线优先级

![迷宫周回：独立继续按钮与路线优先级](docs/images/maze.png)

<table>
<tr>
<td width="50%"><strong>结算采购</strong><br/><img src="docs/images/shop.png" alt="结算采购，使用游戏原图的优先级卡片"/></td>
<td width="50%"><strong>模拟训练</strong><br/><img src="docs/images/training.png" alt="模拟训练属性选择和排序"/></td>
</tr>
</table>

<details>
<summary>查看游戏版本切换与设置</summary>

![FANZA 与普通版自由切换](docs/images/settings.png)

</details>

## 快速开始

### 方式一：免安装 Release

1. 在 [Releases](https://github.com/ddddyyyy/muvluv-web-assistant/releases) 下载对应系统的压缩包并**完整解压**。不要只复制其中的可执行文件。
2. 安装当前稳定版 **Google Chrome**。发布包包含 Python、Qt、Playwright 驱动、默认识别模板和语音扩展，**不包含浏览器**。
3. Windows 双击 `open-gui.cmd` 或 `muvluv-assistant-gui.exe`。Linux 在桌面会话中运行 `./open-gui.sh`。
4. 在「设置 → 游戏版本」选择 **FANZA（R18）** 或 **普通版（全年龄）**，点击「打开游戏」，首次登录专用浏览器。
5. 配好任务，点击底部运行按钮。接管进行中的迷宫请用「继续迷宫探索」。

| 发布包 | 使用环境 | 启动方式 |
| --- | --- | --- |
| `windows-x64.zip` | Windows x64 | `open-gui.cmd` |
| `linux-x64.tar.gz` | Linux x64，有桌面环境；以 Ubuntu 22.04 / 更新的兼容系统为构建基线 | `./open-gui.sh` |

Linux 需要系统 Qt 图形依赖及中文字体，安装命令见[部署与发布](docs/release.md#linux-运行依赖)。macOS 可以尝试源码启动，当前工作流不提供 macOS 二进制包，尚未完成实机验收。

### 方式二：从源码启动

需要 **Python 3.12、Git、Google Chrome**。必须拉取扩展子模块，GitHub 自动生成的源码 ZIP 不包含其完整内容。

```bash
git clone --recurse-submodules https://github.com/ddddyyyy/muvluv-web-assistant.git
cd muvluv-web-assistant
```

**Windows**

```powershell
.\setup.cmd
.\open-gui.cmd
```

**Linux / macOS**

```bash
bash setup.sh
./open-gui.sh
```

已经克隆过的仓库可运行 `git submodule update --init --recursive` 补齐扩展。默认模板随源码提供；`.local` 中的自定义模板会优先使用。

## 游戏版本与命令行

游戏版本是全局设置，切换方案不会把它改回去。切换后点击「打开游戏」进入对应入口；原版本标签页会保留，任务只选择所配置的版本。切换前先结束当前任务。两个入口的账号登录和游戏数据以官方实际行为为准，助手不会搬迁存档。

- [普通版（全年龄）](https://play.games.dmm.com/game/muvluv_gg_879524)
- [FANZA 版（R18）](https://play.games.dmm.co.jp/game/muvluv_ggx_538269)

源码命令行示例（Windows 将 `.venv/bin/python` 换为 `.venv\Scripts\python.exe`；免安装包直接使用 `muvluv-assistant` / `muvluv-assistant.exe`）：

```bash
# 打开普通版供手动游玩
.venv/bin/python -m muvluv_assistant browser --game-version general

# 自动进入当前区域并周回两次
.venv/bin/python -m muvluv_assistant maze --rounds 2 --auto-enter --game-version general

# 接管进行中的迷宫，当前这轮计入次数
.venv/bin/python -m muvluv_assistant maze --rounds 2 --resume --game-version general

# 只挑战指定训练属性
.venv/bin/python -m muvluv_assistant training --types smart cute --game-version general
```

省略 `--game-version` 时命令行沿用 FANZA 入口。游戏窗口与任务必须使用相同的 `--profile`。使用 Chromium 时，源码环境先运行 `.venv/bin/python -m playwright install chromium`，再指定 `--browser chromium`；免安装包推荐使用已安装的 Chrome。

## 使用边界与验证范围

- 迷宫层数留空时沿用当前区域，填写后会在周回前自动切到目标层；路线策略只比较当前可用节点。
- 无法识别、长时间无响应等情况会暂停并留下日志，游戏更新后可能需要更新模板。
- `.local/` 保存方案与专用浏览器登录数据，`artifacts/` 保存本地诊断。反馈问题时只提供必要日志和截图，不要上传浏览器用户目录。
- Windows、Linux 原生二进制构建及包内资源、GUI、子进程启动检查均已通过，见[构建记录](https://github.com/ddddyyyy/muvluv-web-assistant/actions/runs/48795290807)。Linux 真实桌面及游戏流程仍需实机验收。普通版已接入入口、版本隔离和状态检测，完整战斗与剧情仍待实机验收。

## 使用文档

[桌面界面](docs/desktop-ui.md) · [迷宫周回](docs/maze.md) · [模拟训练](docs/training.md) · [通用推图](docs/progress.md) · [诊断日志](docs/runtime-diagnostics.md) · [部署与发布](docs/release.md) · [架构设计](docs/design.md) · [贡献指南](https://github.com/ddddyyyy/muvluv-web-assistant/blob/main/CONTRIBUTING.md)

## 代码与素材授权

本项目原创程序代码采用 [PolyForm Noncommercial License 1.0.0](LICENSE)（`PolyForm-Noncommercial-1.0.0`）。允许个人非商业使用、学习和修改。商业用途请联系维护者另行取得授权。分发时请附上许可全文或其官方链接，并保留下列声明。

Required Notice: Copyright 2026 ddddyyyy (https://github.com/ddddyyyy/muvluv-web-assistant)

此许可不覆盖独立的语音扩展、第三方依赖、游戏素材及另有授权声明的文件。

助手头像是参考桃園める设计的 Q 版形象，也用于窗口图标与项目封面。游戏截图、角色与 UI 素材的权利属于各自权利人；本项目是非官方工具。模板来源、第三方组件和授权说明见 [素材与第三方说明](docs/credits.md)。
