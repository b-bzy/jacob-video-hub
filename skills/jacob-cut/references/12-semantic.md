# 三画幅语义构图交接

适用于新口播、录屏和知识教程。保留 Jacob-cut 作为唯一剪辑入口。jacob-layout 同级安装后负责布局和风格。既有工程继续读取原 style.json。单独更新配置不构成确认、合成或发布授权。

## 01 选风格

在 jacob-cut 目录执行。新建语义工程时将下面的 --style 参数加入原有 init 命令。已有风格、片源、帧率、剪法、目标范围和画幅优先遵循本期指令。不要覆盖已有工程。

```sh
python3 scripts/workflow.py "$D" init --source "$SOURCE" --fps 30 --visual-mode board_rebuild --goal review --style ../jacob-layout/presets/style.json
```

- 语义配置在本期 style.json。增补 broll.presenter_size 为实测摄像头窗口宽高数组，如 [252,252]。录屏内嵌头像需先确认裁窗和可否分离，不能填整个桌面尺寸。无需人像的 P4、P5 可省略。原始素材选择随分镜复核。
- 三版的背景、壁纸、黄蓝或原色、字幕是否和方窗同排分别在 layouts 对应画幅下设置。见 [风格与背景板](../../jacob-layout/references/style.md)。通用版语义布局默认 `progress.style=slim` 和 `progress.visibility=scene`。可指定 `line` 为线稿和所有短章名保留独立区域，指定 `always` 让导航常驻。仅 `scene` 可在 P4、P5 局部收起，整片只有 P4、P5 时仍显示导航。只有明确要求无导航才设置 `progress.style=none`。先锁正文和章点，等分镜结构与版式确定后渲染[章节轨](10-progress-bar.md)。换款后重算版式。已指定固定版式或未安装同级扩展时沿用原流程。

## 04 写分镜

同一个问题从提问、对照走到结论时，在各镜 composition 内填同一个 group。保留逐镜 mode 和 exit。只有相邻的 point、compare 能共用，且至少有一镜 compare。位置由 [Layout 示例](../../jacob-layout/examples/semantic/group.json)里的规则确定，预留的 legend 区默认留空。未填 group 的旧稿保持原样。

同一段的图解按 [B-roll 动作规则](../modules/jacob-broll/references/production.md)定位。人物位置交给 Layout，画笔和结果色交给 B-roll。fill_at 采用本镜局部帧，等于正文触发帧减本镜起帧。若章节名提前透露结果，使用中性的 short_name，保留章点。

候选工程从本包的 modules/jacob-broll 读取图解，从本包同级的 jacob-layout、jacob-head 读取版式和开场。不要把另一份独立安装的历史版本混入同一次运行。


读 [台词与交接](../../jacob-layout/references/semantic.md)。任务.json 依旧按观看任务分段，连续操作跨多句可归入同一任务。每个分镜.json 条目在原有 id、pick、layout、options 等字段外加一个 composition。它随分镜版本审核，不能另建一套脱离正文的时钟。例如下面是条目中新增的字段。

```json
{"composition":{"mode":"P3D","exit":"鼠标放开且回弹结束，观众能看到最后位置","presenter_size":[252,252]}}
```

mode 和 exit 必填。span 从本镜任务取。保留任务 cue 作为原始引用，传给 Layout 的 cue 取正文词表与本镜相交的原话。presenter_size 仅在这一段需要覆盖本期尺寸时填。人物主讲、并列、上下、手机、桌面、独占、转章分别填 P1、P2R、P2S、P3M、P3D、P4、P5。

- “发给 ChatCut”只是分工，优先 P2R。“拖到这里”先给真实界面 P3D。操作完给一小段完整结果，回人只讲新增判断。P3M/P3D 让位于 P4 时保持原声。选择 A/B 主次与素材计时分开，不能借 P4 绕过 full 限制，也不把原屏裁窗申报为新增资产。
- 仍运行 check_plan.py，按工程流程登记 storyboard，初案到此停在待确认。语义项目还要用 workflow.py 检查 composition 与三版几何。确认前不制作正式资产，改变切点或原画选择要重新审稿。

## 05 生成坐标与章节轨

已完成分镜登记且有合成委托时，在对应工程运行。layout 命令保留分镜版本，只写缺少的文件，已有不同版本时先归档。旧的 layout_plan.py 和 --layout-json 用于固定版，不混入新流程。

```sh
python3 scripts/workflow.py "$D" layout
python3 scripts/workflow.py "$D" check layout:vertical
```

每个画幅的 版式复现 目录保留独立请求及结果，来源.json 保留整份分镜版本与逐镜引用、实际词组和帧段。按[复验说明](22-companions.md)核对后按 11-workflow 正常登记。单画幅重做可给 layout 加 --canvas vertical。下方为一版章节轨，FPS、DURATION、PROFILE、SOURCE_SIZE 依次来自正文帧率、正文帧数除以帧率、工程档位、源画布。语义路径不会用源画布替代人物尺寸。

```sh
python3 scripts/progress_bar.py "$D/正文.json" --canvas vertical --profile "$PROFILE" --aroll "$SOURCE_SIZE" --fps "$FPS" --duration "$DURATION" --semantic-layout "$D/vertical/版式.json" --output "$D/vertical/进度条.mov"
python3 ../jacob-layout/scripts/layout_preview.py "$D/vertical/版式.json" --canvas vertical --frame 0 --background-only --output "$D/vertical/首章底板.png"
```

按 backgrounds 的起始帧生成所需底板，每章可复用。layout_preview.py 不带 --background-only 时可传 --presenter、--content 和 --caption 验样。程序不提取素材，定位块不能作为实际内容。正式装配由剪辑器按 scenes 的帧区间逐段读取 presenter、content、subtitle。顶层 subtitle 是完整行参考，不能代替逐段坐标。按 progress_bar 放透明轨，原窗口自带的遮罩与比例保留。输出计划不会自动合成影片。

## 06 核验

原检查清单中的“固定人物和章名”在 slim 下按同一章节表、当前章名、细线与隐藏区间复核。校验字幕是否完整、数字单位是否看清、未重复画人像、关键操作没有被角窗盖住。核实际轨与审批版本、连续静止、全屏和覆盖率，三端真机仍须检查。只改一个画幅的背景或字幕位置就重验该版布局、章节轨、装配与审看。修改分镜后重核确认，改变原话、切点、composition 或人物比例时再重新生成受影响的版式。与坐标无关的图解颜色不触发版式重算。
