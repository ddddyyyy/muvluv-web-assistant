# 素材与第三方说明

本项目是面向《マブラヴ ガールズガーデン》的非官方工具，与游戏运营方无隶属关系。

- 助手 Q 版头像参考游戏角色桃園める重新设计，用于窗口图标、扩展图标和 README 封面。角色及原始美术权利属于相应权利人。
- 路线、训练、采购、通用提示等识别图块来自游戏画面裁剪。优先级素材坐标见 `muvluv_assistant/assets/gui/attributes/SOURCES.md`。不包含完整游戏客户端或脚本资源。
- 默认迷宫模板中的 `BuyUpgrade.png`、`BuyInvest.png` 沿用 [LaunchLee/Assist_MuvLuv](https://github.com/LaunchLee/Assist_MuvLuv) 的界面识别素材，其上游声明为 GPL-3.0-or-later，版权说明见 [上游声明副本](licenses/Assist_MuvLuv.txt)。其余默认图块整理自本项目采集的游戏截图。上游文件的许可证不替代原游戏素材权利。
- GUI 依赖 PySide6 / Qt，浏览器操作依赖 Playwright，图像识别依赖 NumPy / OpenCV，进程状态依赖 psutil，层数 OCR 依赖 RapidOCR / ONNX Runtime。它们的许可证与版权由相应项目维护，PyInstaller 生成包保留依赖自带的元数据与许可证资源。
- 随包扩展来自独立的 [muvluv-story-voice-extension](https://github.com/ddddyyyy/muvluv-story-voice-extension) 子模块，版本与提交独立管理。

本项目原创程序代码适用 [PolyForm Noncommercial License 1.0.0](../LICENSE)。分发时请保留 [README 中的声明](../README.md#代码与素材授权)。该许可不改变上述素材、依赖及独立扩展的授权条件。
