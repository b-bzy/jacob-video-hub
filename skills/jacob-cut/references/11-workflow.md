# 剪辑工程使用说明

正式流程在粗剪前运行 `dialogue-scan source`，粗剪完成后运行 `dialogue-scan rough`，每版装配后运行 `dialogue-scan final`。各轮听完执行 `dialogue-finish`，再按[全段听审](27-dialogue-review.md)逐项处理。出现独立观点文字板时，在分镜和人声通过后运行 `text-cards --mix`，使用[手写轻键声](../modules/jacob-broll/references/handwriting.md)。

本分支新工程使用 schema 2。续剪先用 [版本定位、原片重连和口播导入](20-resume.md) 复核本期引擎、原片与待办。单镜试点、变更预演、工程锁和历史快照见 [P0.5 说明](12-pilot.md)。

新建语义口播或教程工程用 [12 三画幅交接](12-semantic.md) 的 --style 参数。启用时先登记 storyboard，再用 workflow.py 工程目录 layout 生成坐标，章节轨用 --semantic-layout。下表中的 layout_plan.py 和进度条人物要求仅适用于原固定版。

工作台负责排出待办、核对文件和登记证据。实际删留、听审、绘图、合成仍由执行者和相应工具完成。P0 不提交作品、发布或替代用户确认。

## 跨技能交接

新作品建项或剪后整理按[封面与本地交付](25-delivery.md)衔接 Publish 和 Cover。handoff 单独读取当前工程，缺少扩展不影响普通剪辑的 status 和续剪。

## 高清画面分流

新建工程默认 master。粗剪通过且本期版式已登记后，按[区域清晰度](26-enhance.md)读取 status 或 quality。Jacob-enhance 只处理低清建议，结果不改变阶段依赖与旧工程版本。

## 先确定范围

在 jacob-cut 目录执行。工程放在**本期作品的过程目录**内，和技能仓库分开。新建用空目录，已有 P0 工程从 status 继续。示例参数按实际片源和用户委托修改。

```sh
D="/本期作品/05_过程素材/剪辑工程"
python3 scripts/workflow.py "$D" init --name "本期作品" --source "/素材/原片.mp4" --fps 30 --visual-mode screen_plus --goal review
python3 scripts/workflow.py "$D" status --json
```

- 本版接一条带同步音轨的原片。多机位先完成同步、导出一条工作母版，保留来源表。帧率支持 30000/1001。录屏剪法选 screen_plus 或 board_rebuild，纯实拍选 camera。
- 默认三画幅。只做一版时加 `--canvas vertical`，多版可重复。横屏 horizontal、9:16 vertical、3:4 xiaohongshu。默认 master，试排加 `--profile preview`。预览不作高清定稿。
- `--goal roughcut` 只做剪辑底片，subtitle 到字幕，storyboard 到定剪分镜，compose 到各画幅内部审看，review 到逐画幅验收。缩小范围不代表原委托全部完成。只要原片初案、旧片诊断或单个动效时直接使用对应的 v8 方法，不强制建全片工程，不凭此进入正式装配。
- `--editing-mode` 默认 standard。conservative 优先保留表达，dense 进一步压缩重复信息。它记录剪辑偏好，不能据此自动删句。沿用已有风格时用 `--style 路径/style.json` 复制一份本期快照。

## 四份共同输入

| 文件 | 谁写、改什么 |
|---|---|
| project.json | 总控写入原片、交付范围、目标秒数、画幅、帧率、剪法、平台、语言和音轨编号。立项时补齐实际选择，保留未指定项的依据 |
| style.json | 记录名称和版本。字幕、声音、分镜、进度条、各画幅版式分别填 subtitle、audio、broll、progress、layouts。head 为 null 表示不用独立片头，启用时写入预设对象。默认空对象仅表示未提供专门覆盖项，仍按本片确认样帧和各步骤规范制作 |
| 正文.json | 延续 [v8 正文格式](04-subtitles.md)。粗剪先填 fps、frames 和 edits，source 写原片文件名或路径。锁时再补 words、chapters。不再复制第二份时间轴 |
| state.json | 程序保存已登记的证据、文件摘要、依赖版本、返工记录。不要手填通过。磁盘文件可能已变，续剪以 status 复算为准 |

## 每步怎样交接

按 status 中的 next 处理，多个可处理步骤可以分别推进。ready 表示可以开始，blocked 表示依赖未齐，awaiting_review 等待真实审核，stale 表示要重核，passed 只表示本步已登记且相关文件仍匹配。check 先做技术检查。complete 重做检查并登记，note 写可定位的实际依据。不可一键连过多步。

```sh
python3 scripts/workflow.py "$D" check roughcut
python3 scripts/workflow.py "$D" complete roughcut --note "替换成本片切口回听记录的位置、异常和处理结果"
python3 scripts/workflow.py "$D" status
```

| 阶段 | 必需产物与复核 |
|---|---|
| roughcut | 底片.mp4、正文剪辑记录、原片。核帧率、音轨、出入点、倍速和帧数。附删留与逐刀回听记录 |
| audio | 人声.wav，核时长，按 02、03 记录气口扫描与试听结果 |
| timeline | 补完整正文.json，核章点与原声词表 |
| subtitle | 正文零点的字幕.srt。按 04 校词，脚本核对时间和重叠 |
| layout:画幅 | 只确定坐标，按 01 将 layout_plan.py 单画幅完整输出保存到该画幅目录的版式.json，保留最外层画幅键。实际排版在 compose |
| progress:画幅 | 该画幅的进度条.mov 和进度条.json，由 progress_bar.py 读取同一正文文件生成。各画幅保持同一人物 |
| storyboard | 按 04 将 timeline 摘要放入任务.json，核实任务后用 `python3 scripts/workflow.py "$D" lock-task` 生成任务.lock。交分镜.json 和相对路径下的草图。改稿保留旧锁和旧确认，不把旧确认填给新版本 |
| approval | 候选工程先看 [approval-request](16-project-checks.md)。确认.json 的决定、版本与确认依据必须匹配。按 [05](05-broll.md) 核实审核主体和授权范围 |
| broll | 按批准分镜制作相应资产，脚本复用 --ready 预检，附出镜与动效试放记录 |
| head | 启用时提交片头.json，包含 in、out（正文绝对秒）、asset（工程内相对路径），实测本镜时长。[等长变焦](19-head-handoff.md)另核母版、音频包和本版复核 |
| mix | 混音.wav，核时长，附实测响度、真峰值和音效复听 |
| compose:画幅 | 该画幅的审看.mp4、实际.json。按 09 输出实际轨道。这里使用未加封面的正文 |
| review:画幅 | 该画幅的静止.json 存逐镜静止秒数数组，纯保留填 []。运行 check 生成核对.json，按 08 填实际依据。写验收.md，按 09 报告，真实通过后末行写「结论｜通过」。再 complete 登记 |

画幅示例为 `compose:vertical`。初次 check review:vertical 生成空核对表并以 2 退出，表示待复核。若旧表版本不符，归档旧表后再检查，不能覆盖旧证据。共用轨道的证据可以引用同份记录。预览和正式版不能共用实片结论。独立调用旧脚本不会自动登记完成。

## 退回和续剪

```sh
python3 scripts/workflow.py "$D" invalidate layout:vertical --note "真机预览中右侧按钮挡住人脸"
python3 scripts/workflow.py "$D" status
```

- 自动核对输入和产物摘要。字幕显示改字会影响各画幅装配及验收，原声词表不变时保留分镜。只换竖版布局只影响竖版进度轨、装配和验收。改剪辑记录会影响全部后续步骤。
- 同名替换也能检出。对未受程序跟踪的原稿、额外音效、字体、外部工程或创意取舍有改动，主动 invalidate 最早受影响的步骤。退回只更改登记状态，不删除素材。确认版本或语义变化时，必须重新审稿。
- check 和 complete 遇到缺依赖、错版本、缺证据时以 2 退出。先修正原因，原阶段通过后再登记相关下游。status 正常返回不代表验收通过，读取 goal 和 complete。
- 对比旧工程时使用单独目录，引用原片，复制需要的 v8 产物，逐阶段重新检查。P0 不自动搬迁旧作品，不导入旧报告的通过状态。
