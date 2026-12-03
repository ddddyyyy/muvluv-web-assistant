# 迷宫周回

助手从迷宫准备页启动。确认整轮胜利或战败后计数，完成结算后按入口当前选中的区域继续。最终日志分别列出胜利和战败次数。

加固检查保留场景原有重试规则，点击按下保持 80 毫秒；通知弹窗最多关闭三次并受独立超时约束，避免持续遮挡时反复续等。商店标签可在连续确认仍可用时有限补点，不延长八秒切换截止时间；购买和余额规则保持不变。详见[自动任务加固检查](automation-hardening.md)。

## 安装与运行

使用 Python 3.12。以下命令在仓库根目录运行，`python` 指当前项目的虚拟环境解释器。

```text
python -m pip install -r requirements.txt
python -m muvluv_assistant capture
python -m muvluv_assistant maze --rounds 2
```

截图和所有迷宫模式都会连接或打开专用 Chrome，使用 `.local/browser-profile/`，并自动加载剧情语音扩展。首次需在独立窗口登录，之后使用同一目录复用会话。可用 `--profile` 指定其他专用目录，或安装 Playwright Chromium 后传入 `--browser chromium`。运行时按 `Ctrl+C` 取消任务，浏览器继续保留。GUI 或终端退出后也可再次接手同一窗口。关闭浏览器使用 Chrome 窗口关闭按钮，或 GUI 设置中的「关闭助手浏览器」。

`maze` 默认使用 `.local/maze-templates/manifest.toml`。通用配置用页面标题和可操作按钮确认入口、准备及结算，无需识别区域号。如果只有旧的分区配置，脚本会从 `area-*.toml` 中发现可用配置。`--templates` 可覆盖默认发现。需要诊断时可指定 `--failure-image artifacts/maze-paused.png`，截图文件不会覆盖已有文件。

自动进入可以从游戏主页或带全局导航的页面启动。接管在独立窗口里打开游戏已有的探索后继续。

```text
python -m muvluv_assistant maze --rounds 2 --auto-enter
python -m muvluv_assistant maze --rounds 2 --resume
```

- `--auto-enter` 优先点底部「クエスト」，再点「メイズ探索」。出现区域类型弹窗时，选择「通常エリア」。其他页面只显示右上角主页键时，先回主页。使用游戏当前选择的区域和阵容出战。
- `--resume` 从已经打开的迷宫路线、战斗或事件继续。先运行命令，在独立窗口打开挂起的探索，再回终端按 Enter。进行中的这一轮计入 `--rounds`。
- 手动模式在迷宫入口或出战准备页按 Enter。脚本识别到入口时会先点「探索準備」。自动进入会等待游戏画布，仍未加载时提示玩家登录或打开游戏。

运行中调整窗口大小时，脚本会重新截图并更新点击位置。如果窗口太小，无法显示完整游戏画布，脚本会等待最多 60 秒。期间把窗口调到能显示完整画布即可继续当前探索。

## 从网页版采集模板

1. 运行 `capture`。在浏览器里手动进入迷宫。每到一个关键页面，在终端按 Enter 保存一张 1280×720 画布截图。输入 `q` 退出。帧默认保存在 `artifacts/maze/`。
2. 采集准备页层号、出战、路线卡片与选中态、确认、助战、加载、可用跳过、胜利结算、结算退出、原层入口、战败和可能出现的确认框。分别裁剪按钮与场景锚点。例如 `python -m muvluv_assistant crop artifacts/maze/ready.png .local/maze-templates/start.png 1000 600 100 40`。坐标为示例，具体数值以原图为准。
3. 在模板清单里为各页面定义锚点和动作，搜索区域用归一化画布的 `[x, y, width, height]`。用 `python -m muvluv_assistant check --templates .local/maze-templates/manifest.toml artifacts/maze/ready.png` 核对场景和点击点，再验证整轮的关键帧。检查选层页时传入 `--floor`，值与配置里的原层标识一致。

下面是一条准备页规则示例，模板路径相对清单文件。完整清单需要准备页、胜利页、停止页和实际流程中的其它规则。

```toml
[templates.floor_01]
file = "floor-01.png"
region = [20, 10, 350, 100]

[templates.start]
file = "start.png"
region = [960, 510, 320, 200]
threshold = 0.92

[[scenes]]
id = "ready_01"
kind = "ready"
require = ["floor_01", "start"]
floor = "01"
click = "start"
next = ["route_options", "battle"]
timeout = 120
```

- `entry` 表示迷宫入口，`ready` 表示出战准备。通用配置通过页面标题和按钮识别这两种画面。
- `navigate` 用于自动进入迷宫。分别配置主页快捷键、任务按钮和迷宫入口卡片，并用 `next` 列出下一步。同一画面既匹配导航又匹配迷宫场景时，优先处理迷宫场景。
- `step` 是单轮内的动作。默认选路只需要同时匹配路线标题和可用的确认按钮。确认后等待下一张可操作画面。
- `wait` 只等待，例如加载。将下一张应出现的可操作画面写进前一动作的 `next`，中间的加载画面不用列入。
- `results` 识别「SEARCH RESULTS」和「次へ」。探索中首次到达结算时计为通关，已经在「DEFEAT」计过的战败沿同一结算页继续。旧配置可以继续使用区域专用的 `victory`。单场 `VICTORY` 属于 `step`。
- `defeat` 在确认 `DEFEAT` 后将本轮计为战败，继续结算或返回。最后一轮战败时，回到原层后停止。
- `return` 用于结算后重开。如果返回选层列表，给原层入口配置独立的 `floor` 和可唯一匹配的点击模板。看到其他层时不会点击它。
- `popup` 用于关闭已识别的提示。第 41 区域配置同时匹配「実績解除」标题和「閉じる」按钮，关闭后继续等待原层入口。
- `stop` 用于断线或消耗资源的确认框，优先于普通场景。结算商店退出时可能提示回收全部剩余矿石，默认在此暂停。只有确认重复点击没有额外影响的步骤才设置 `retry = true`。

当路线或遗物标题比卡片内容稳定，可以用 `click_offset = [dx, dy]` 从匹配中心偏移到已校准的点击位置。偏移坐标以归一化画布像素为单位。

默认选路直接确认游戏当前选中的节点，适用于沿用同一标题和确认按钮的路线界面。战斗、遗物和事件的后继画面须在前一步的 `next` 中声明。需要出战前核对层号时，用 `--templates` 选择含区域识别规则的分区配置。通用配置沿用游戏当时选中的区域。

使用通用事件界面的画面会选最上方的选项。途中遗物商店和助战选人页分别识别，直接点「立ち去る」并继续本轮。

## 结算商店

Daily 的技能报告 I 和 II 可以分别设置购买优先级。指定多个类型时从左到右购买，按钮确认不可用后才换下一个。未列出的类型按页面原顺序购买。两个 Tab 之间仍按 II → I 扫描。

```powershell
.\.venv\Scripts\python.exe -m muvluv_assistant maze --rounds 2 --auto-enter --daily-i-priority smart shy --daily-ii-priority aggressive cute
```

也可以把常用顺序写进本地的 `.local/maze-templates/manifest.toml`。命令行参数只覆盖指定的那一档。

```toml
[shop.daily_priority]
skill_i = ["smart", "shy"]
skill_ii = ["aggressive", "cute"]
```

类型与游戏里的名称依次对应 `aggressive`（アグレッシブ）、`smart`（スマート）、`shy`（シャイ）、`cute`（キュート）、`comical`（コミカル）、`clever`（クレバー）。自定义模板用插槽的 `material` 字段标明对应类型。

采购顺序由模板的 `[[shop.pages]]` 决定。第 41 区域的本地配置依次检查 Daily 的各个 Tab、采掘、类型装备和神器。识别到可点的购买、强化或投入按钮时，每次点一次，然后重拍。Daily 继续按禁用按钮和页签锁定状态判断。采掘、类型装备和神器页面可设 `allow_unmarked_slots = true`。当前页签已确认、没有按钮标记冲突且持续 3 秒找不到可点按钮时，扫描继续到下一页。退出前仍要确认右上角余额为零。若所有已配置页都无法继续购买且仍有余额，则留在商店等待人工处理。

用第 41 区域的实战截图回放，已验证 Daily 技能报告 II 的购买和额度用尽、切回技能报告 I、余额为零后点「完了」。磁盘和单位 Tab 的样本为锁定态，采掘与其他分类的活跃按钮仍需实测。识别不到当前 Tab 或按钮状态时会暂停。实验配置在 `.local/maze-templates/area-041.toml`。

商店场景配置为 `kind = "shop"`，用 `next` 指定结算后退出时的原层入口。`[shop]` 配置归零和退出按钮的模板名，采购页依次定义选中态、可打开态或锁定态，以及每个按钮位的可点击和不可点击模板。可用 `min_light` / `max_light` 区分图形相同、亮度不同的按钮。商店仅在整轮胜利结算后执行采购。

识图遇到未知画面或多个普通场景同时匹配时等待确认，超过截止时间就停。真实模板、原始截图和登录数据留在 Git 忽略目录。先验证一轮，再确认两次都从同一层出战且第二轮结算后停止。

## 实机验收记录

- 第 41 区的本地运行日志记录了单轮和三轮完成，均在结算商店关闭并回到该区后停止。
- 第 40 区的五轮验证日志记录到第 2 轮结算完成并回到入口，仍需验证完整五轮及达到上限后的停止。
- 通用模板在更多区域、战败后接续、不同商店分类的可购买状态，以及自定义 Daily 优先级，仍需补齐实机验收。

## 自动检查

```text
python -m unittest discover -s tests -p "test_maze*.py" -v
```

设置环境变量 `MUVLUV_TEST_BROWSER=1` 可在安装了 Chrome 的机器上运行浏览器集成用例。用例模拟嵌套 iframe，验证截图映射、画布移动和页面内遮挡。实际 FANZA X 页面与浏览器被其他窗口遮挡时的表现需要单独实测。

Daily 的磁盘与单位页签解锁后，旧配置中仅记录 selected 和 locked 的页签会自动补入程序内置的可点击模板，随后按原有商店流程扫描。自定义配置已提供 available 时优先使用其配置。用户暂停截图回放确认磁盘按钮位于 (554.5, 124)，旧锁定样本保持不可点击；解锁页的实际购物仍待验证。

版本 2026.12.4 将解锁的磁盘、单位页签作为 Daily 子页处理，兼容旧配置的单商品布局，并用各自选中态模板核对页签。顺序为报告 II、报告 I、磁盘、单位，再到采掘。两个子页的已购完截图回放已通过，实机验证单位页额度用尽后能切到采掘；本次未实测购买。
