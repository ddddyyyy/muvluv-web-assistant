# Event layout regression fixture

`maze-event-layout.png` retains the original header and Next button pixels from the reported `maze-1bd15c3574ac.png` pause frame. Other pixels are black to avoid coupling recognition to event art or narrative text. The original full frame remains in local ignored artifacts. Tests move the same real header to different heights and check negative layouts, choice-to-result confirmation, bounded retries and unchanged round counters.

These UI pixels originate from the game and retain their respective rights holders. No account details or browser-profile data are included.

- routes/risky-only-selected.png 保留动态路线的左侧地图区域。当前列只有已选高危节点，下一列普通和休息均不可选，用于防止将 RISKY_BATTLE 的后半段误认成 BATTLE。

- shop-max-buttons.png、shop-max-disabled-button.png 仅保留真实 MAX 可用/禁用按钮像素，其他区域清空，覆盖字样位移和禁用亮度判定。游戏 UI 权利归原权利人。

- maze-event-option-fade.png 仅保留真实竖穴淡入淡出时的左侧选项轮廓，用于确认暗淡过渡不触发点击。

- notice-item-detail.png 仅保留物品详情弹窗标题、关闭按钮和正文识别区域，屏蔽账号及物品数量区域。标题素材来自同一真实游戏截图，UI 权利归原权利人。

- maze-forced-exit.png 保留脱出结果的标题、正文、按钮轮廓，其余清空，用于区分脱出结果和可继续的事件选择。

- training-wide-victory.png 仅保留胜利标题局部、指挥官等级标题、下一步按钮，移除人物、账号等级和物品数量。游戏UI权利归原权利人。

- shop-artifact-scroll.png 保留圣遗物结算页的按钮列和滚动条，用于复现固定五格扫描漏掉第六格投入按钮。

- maze-event-boss-skip.png 保留真实事件 Boss 战的右上角战斗控制区域，用于验证 SKIP 与战斗等待期限。

- maze-event-battle-bright.png 保留事件战斗右上角 HUD，验证浅色背景上的 TURN 标题漏识别时可用双控件确认。

- maze-craft-skip.png 仅保留制作页标题及结束按钮的识别区域，用于回放路由到制作后跳过的流程。

- maze-forced-exit-next.png 仅保留强制脱出第二页识别所需的标题、正文及下一步按钮区域。

- maze-support-light.png 仅保留浅色助战页的标题和离开按钮，用于验证选路后跳过助战。

- maze-event-battle-locked.png 仅保留事件战斗右上角控制区，用于验证 SKIP 带锁时等待解锁。
