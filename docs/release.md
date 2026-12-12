# 部署与发布

## 支持范围

发布工作流原生构建 Windows x64 与 Linux x64（Ubuntu 22.04 基线）免安装目录包，不进行跨平台交叉编译。使用 Python 3.12；包内包含 Python、Qt、Playwright 驱动、项目资源、默认迷宫/训练/提示模板和扩展运行文件，不打包 Google Chrome、登录信息、开发虚拟环境、`.local` 或诊断记录。macOS 源码启动脚本可用，但暂不构建二进制或宣称已通过实机验证。

## Linux 运行依赖

在有图形桌面的 Ubuntu / Debian 系统中安装 Chrome，并安装 Qt 运行依赖与中文字体：

```bash
sudo apt-get update
sudo apt-get install -y libegl1 libopengl0 libxkbcommon0 libgl1 libxcb-cursor0 libxcb-xinerama0 fonts-noto-cjk
```

其他发行版使用等价软件包。首次解压后若启动脚本缺少执行权限，可运行 `chmod +x open-gui.sh open-game.sh muvluv-assistant`。不要以 root 身份运行游戏浏览器。无桌面的 CI 使用 Qt offscreen 只验收构建与控件，不代替真实桌面操作。

源码部署运行 `bash setup.sh`，使用已有 `PYTHON` 环境变量可指定解释器，例如 `PYTHON=python3.12 bash setup.sh`。它仅创建项目 `.venv`、安装 requirements 和初始化扩展子模块，不安装系统依赖或更改全局 Python。

## 本地构建

```bash
python -m pip install -r requirements-build.txt
python scripts/build_release.py
```

必须在目标系统上执行，构建输出在 `dist/`。Windows 包含窗口模式 GUI 和控制台 CLI；Linux 使用同一个可执行文件区分入口。冻结程序有独立 worker 和 browser-host 分发，保留 GUI 启动门、父进程退出检测和浏览器独立生命周期。可写数据在解压目录下的 `.local` 与 `artifacts`，因此应解压到当前用户可写目录，更新时可以保留这两个目录。

资源使用随包内部路径，用户配置与日志使用发布目录，不能把用户浏览器配置当作模板打包。默认模板打包在 `muvluv_assistant/assets/defaults`；源码/便携目录的 `.local` 模板优先。报告、路线、版本及其他方案数据沿用原格式，新增全局版本设置缺省为 FANZA，旧配置继续可用。

本地离线冒烟检查，不登录也不操作游戏：

```bash
# Linux
QT_QPA_PLATFORM=offscreen dist/muvluv-assistant/muvluv-assistant --smoke-test
```

```powershell
# Windows
$env:QT_QPA_PLATFORM = 'offscreen'
.\dist\muvluv-assistant\muvluv-assistant.exe --smoke-test
```

该检查加载默认模板、扩展清单并创建 GUI；不会证明游戏中所有按钮都能识别。资源归档采用显式构建输出目录，不从工作区递归打包；扩展也仅收集运行文件和说明，排除其 Git 数据及诊断。

## GitHub Actions

- `Checks`：推送 main 或提交 PR 时，在 Windows 和 Linux 执行测试；Linux 同时检查 Shell 语法。
- `Release` 手动执行：构建两个原生包和 SHA-256 校验文件，上传 Actions artifacts，不创建正式发布。
- 推送 `v<版本号>` 标签：要求标签与 `muvluv_assistant/__init__.py` 一致，通过两平台测试、构建及包内冒烟检查后，自动创建 **Draft Release**，附压缩包、校验文件及自动生成的变更说明。人工确认后发布草稿。

先确保扩展子模块提交已推送到其公开仓库，再推送父仓库引用，否则干净 checkout 无法取得子模块。发布示例：

```bash
git submodule update --init --recursive
# 核对版本，示例以当前代码版本为准
git tag v2026.12.20
git push origin main v2026.12.20
```

不要重复推送同一版本标签；此流程不会替换已经存在的 Release。构建依赖、PyInstaller 规则和工作流分别位于 requirements-build.txt、release.spec 和 .github/workflows/release.yml。

## 游戏版本切换验收

设置选择普通版或 FANZA 后，所有浏览器任务传入对应 `--game-version`。连接监控的身份包含版本，旧监控返回不会覆盖新版本就绪状态。只复用对应入口，保留其他版本标签。测试覆盖版本 URL 筛选、新页打开、全局设置保存和旧配置默认；普通版完整游戏任务待实机验证。

## 公开发布前检查

当前追踪内容不含 `.local`、`.venv`、`artifacts`、账号数据或个人绝对路径。发布物也不包含这些目录。Git 历史的作者和提交者保持 ddddyyyy；公开仓库仍应查看 GitHub 的可见性变更提示。问题报告不应附带完整浏览器 profile。

此项目尚未指定整库源代码许可证，公开可见不等于授予任意再分发权限；游戏素材与上游文件另见 credits.md。发布前应由维护者决定代码许可证。

本次本地验收：154 项 Python 测试运行完成（9 项依环境跳过），9 项扩展测试通过，Shell 语法与 README 相对链接检查通过。Windows 原生包通过实际 GUI 资源加载、Playwright 驱动和 worker 启动门/UTF-8 消息验收，归档检查未发现开发环境、浏览器用户目录或诊断数据。GitHub 两平台验收以对应 Actions 运行记录为准。

GitHub 原生验收已完成：[Checks](https://github.com/ddddyyyy/muvluv-web-assistant/actions/runs/48795269341) 与 [Release 手动构建](https://github.com/ddddyyyy/muvluv-web-assistant/actions/runs/48795290807) 均成功，代码提交 adc0aa9。Windows 运行 154 项 Python 测试（跳过 9 项），Linux 运行 154 项（跳过 10 项）；两个平台扩展 9 项均通过。两个原生包都通过资源、GUI、worker UTF-8 协议与 Playwright 驱动验收，Actions artifacts 提供压缩包与 SHA-256 校验文件。本次未创建版本标签或正式 Release。仓库可见性已核实为 public。

2026.12.23：发布包随带 RapidOCR 的 config、模型和 ONNX Runtime，原生包冒烟验证离线层数 OCR；层数留空时不加载模型。源码更新需要重新安装 requirements.txt。
