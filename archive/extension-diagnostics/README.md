# 剧情语音诊断归档

Git 提交 `8538e4d` 保留了 0.4.6 的完整诊断版，包括采样、场景标记、JSON 导出、测试和历史实测说明。若需要再次采样，可以在仓库根目录从该提交检出一份独立副本。

```sh
git worktree add --detach ../muvluv-web-diagnostics 8538e4d
```

在 Chrome 的扩展管理页加载副本中的 `extension` 目录即可使用诊断版。使用诊断版时可暂时禁用正式版，避免在同一游戏页面重复接入音频。

历史文件可直接在 Git 中查看：

```sh
git show 8538e4d:extension/README.md
git show 8538e4d:docs/design.md
```
