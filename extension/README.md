# 剧情语音助手

当前版本为 Manifest V3 诊断原型。它在 FANZA X 版的游戏 iframe 中记录 Web Audio 的开始、停止、断开和自然或主动结束，以及媒体元素的播放、暂停和结束。探针在音频方法成功执行后记录事件，播放行为由游戏控制。

0.2.0 起，采样加入 `bufferId`、`graph` 和 `callSite`。同一个音频缓冲区即使换了播放节点，仍能用 `bufferId` 关联。`graph` 显示最多四层的可观察连接，方便比较音源是否经过同一混音节点，断开事件会保留断开前的路径。`callSite` 只保留 JavaScript 行列、脚本类别或 WASM 函数位置，完整网址、查询参数和音频内容均不出现在导出记录里。音频对象编号仅在本次采样内有效。 [Web Audio 连接规范](https://www.w3.org/TR/webaudio-1.1/#AudioNode) · [V8 调用栈](https://v8.dev/docs/stack-trace-api)

0.3.0 的导出格式为 `schemaVersion: 3`。`hooks.unityImports` 表示是否识别到游戏的 WASM 音频导入表。采样记录 `unity.play`、`unity.stop`、`unity.setPaused` 和 `unity.release`，保留对应的通道、音频资源或实例 ID。同一次同步 Unity 调用触发的 Web Audio 事件共享 `unityCallId`。异步事件仍可用播放节点 `id` 对照。调用位置最多保留 16 帧。

## 采样方式

1. 在桌面 Chrome 打开 `chrome://extensions`，开启开发者模式，使用「加载已解压的扩展程序」选择本目录。加载或更新扩展后，刷新游戏标签页。 [Chrome 本地加载说明](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world#load-unpacked)
2. 在进入有语音的剧情前打开扩展弹窗，点击「开始采样」，然后关闭弹窗进入剧情。Web Audio 节点需要在采样开始后播放，才会记录该节点之后的停止和结束事件。
3. 每次只录一组短操作。在上一句还在播时，给即将执行的操作加标记，关闭弹窗后立即翻到无语音台词、有语音台词，或者退出、跳过剧情。自然播完和普通按钮音效可以各录一组作对照。
4. 打开弹窗，点击「停止采样」和「复制采样 JSON」。最后 500 条事件保存在当前游戏 iframe 内存中，刷新游戏页会清除。采样包含时间、匿名节点编号和音频时长等元数据，结果由用户主动复制。

## 客户端实现的复用调查

原仓库 `anosu/MuvluvMod` 当前返回 404。公开分支保存的客户端补丁用 Harmony 拦截 `AudioManager.StopVoice`，并以 `ScenarioController.Refresh` 进入剧情状态、`ScenarioController.Leave` 清除该状态。可参考它只处理语音停止、用单独的剧情状态限定作用范围的做法。补丁依赖 Windows 客户端的 C# 游戏类型与 Harmony 入口，网页扩展无法直接调用。公开分支未找到可确认的复用许可证，扩展使用独立实现。 [客户端语音补丁快照](https://github.com/BrokenMyth/MuvluvMod/blob/73b95a1d0e4905782771b28eebba92748f432f2a/MuvluvMod/Patch.cs#L63-L83)

网页端要验证可区分语音与其他通道的信号，以及与推进、替换、退出、跳过对应的状态。如果实测能在 Unity 的 JavaScript 音频桥接层获得这些信息，优先在该处实现。只见到底层 `stop()` 或时长不足以启用续播。客户端补丁公开快照没有明确区分有声和无声下一句的条件，网页版需分别验收这两种行为。

## 本地验证

用 Node.js 22 或更新版本，在仓库根目录运行 `node --test tests/extension.test.cjs`。测试覆盖探针和消息桥接，浏览器中的实际剧情仍需按上述流程验证。
