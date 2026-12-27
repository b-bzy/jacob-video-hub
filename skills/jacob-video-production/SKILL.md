---
name: jacob-video-production
description: Jacob-视频制作系统，也叫「Jacob 自媒体录制系统」。用于准备口播或录屏、从本期原片制作视频，或接着做已有工程。调用 Jacob 剪辑 pipeline 时默认包括剪辑、分镜、三画幅复核、封面与本地交付。
---

# Jacob-视频制作系统

## 启动与配置

独立启动时在本目录执行 `python3 ../../scripts/hub.py check-update --quiet`，同一次联动只检查一次，离线继续。发现更新只提示，禁止自动合并。初次制作按 [Hub 使用说明](../../README.md) 询问用户，配置只存在本机。

读取本包同级的 [联动说明](../Jacob风格库/jacob-pipeline/SKILL.md)。需要路径的命令先从本机配置或本期明确输入取得作品目录，用 Hub 根的 `python3 scripts/run.py skills/模块名/scripts/脚本.py` 执行，后续参数原样传入。优先本包内相对路径，未提供目录时不要扫描其他位置。以下规则均用于已委托的范围。原始素材、声音和个人资料不得上传到工具仓。

开场按本期画幅、素材和首句话选择，找不到适合款式就直接进入正片。要求立即看操作时保留原屏。主图只用已核对的本期画面。人物背景替换另需本人同意与本机模型。

## 叫我用 pipeline 剪这条时

“调用 Jacob 的剪辑 pipeline”“用视频制作系统剪一条”和“完整出片”默认都包含剪辑、配套封面、三版视频首帧和本地文案。用户明确只要粗剪、单项、预览或明确不要封面时才按其范围停。不要依据“剪辑”二字自行把 pipeline 缩成技术预览。没有作者标题时，先沿用本期作品名做工作标题和四种封面试排，完成本地审看，不代替作者定稿。

先按当前 Cut 的 references/28-production.md 建立原片内容保留表，覆盖背景、问题、原因、做法、结果与演示。后段效果精彩时，把操作和结果提前，再回到真实经历。屏录展示要保留点击和响应。重排用 story_order，防止重复和漏段。按三轮听审要求保护原话和弱读。按作品库 AGENTS.md 处理人物窗与开场。

完整制作使用当前 Cut 的 workflow.py 工程目录 pipeline-cover --covers 本期目录 生成或复核封面，交付前执行 pipeline-check。工作标题的审看包两步均加 --screening，标题来源用 project，draft 设为 true。定稿路径仍要求作者标题。原片、封面、首帧、文案任何一项未通过都要补做。保留独立旧工程的版本锁。外部发布与备份需要单独授权。


以用户指定的题目、原片或作品目录确定本期。只问流程、只做单项或只看试样时，做到指定步骤就停。

- 准备录制时，把本期稿件整理成能照着录的口播要点和对应画面，标出需要演示的操作或补拍的素材。只做准备时不启动录制。
- 明确要实际录屏时，沿用用户指定的工具。未指定时可调用本机的 `chatcut-auto-screen-recorder`，区分本人录制和代操作演示。已有原片直接使用。
- 续剪时先按 `jacob-cut` 的恢复说明核对工程版本和待办，沿用锁定版本。完整制作时再按下方流程联动。

### 口播与录屏的全段听审

粗剪前从所选人声音轨开始，每 20 秒一窗，两侧各带 1 秒上下文。先完整听每个窗口，再逐项复听词表漏掉的「嗯、啊、呃」、半句重启、重复、长气口和键响。无候选的段落也要听。把无语义的声音写进实际剪口，保留正常语气、数字、否定和限定词。弱读及连读要放慢检查，例如「呃，Skill」必须保住 /s/。回到正速听整句，检查口型与屏录操作。

新工程从本机 Cut 目录运行 `python3 scripts/workflow.py 工程目录 dialogue-scan source`。粗剪后用 `dialogue-scan rough` 复听完整底片，正式验收前用 `dialogue-scan final` 逐画幅复听实片。按 `references/27-dialogue-review.md` 逐窗填写真实听辨结果。每轮听完即执行 `dialogue-finish source`、`dialogue-finish rough` 或 `dialogue-finish final --canvas vertical`（替换为实际画幅）。听清的残留写入 fixes，安全切点自动从原片重剪到新目录。切口不清、字头重叠、限定词或操作有风险时先保留，重新定位。变更后重建时间轴、口型、字幕、章节、进度条、图解和声音，完整重听。三轮听审都属于正式交付检查。

旧工程或单条文件从本技能目录运行 `python3 scripts/dialogue_review.py scan 媒体 新目录 --stage source` 、`--stage rough` 或 `--stage final`。旧的 schema 1 听审表沿用 `scripts/dialogue_review_v1.py` 只核旧表。可加同时间基准的 `--words 词表.json`。带首帧的文件按实际时间偏移加 `--offset 秒数`。每一窗实听后在 review.json 写 reviewer、heard、result、note，候选写 decision 和依据。原声允许 keep 或 cut，成片有残留用 fix 退回重剪。以相同媒体和听审参数把 scan 换为 check 验证。

### 文字 B-roll 默认样式

先看本段有没有可用的实录。遮挡、操作、文件和样片对照优先使用原画，在讲到关键处才放大或标记。文字能单独讲清重点时再用字板。若本期点名机械波，按 `jacob-broll/examples/mechanical-wave/shot.json` 配置 `style=wave`、重点词 `mark`、可选逐字帧 `char_frames` 和末字稳定后的 `underline`。0.3、0.8、1.6、1.9 秒是样例时间，实片用实际原话对时。没有点名时沿用已选轻键声。

大字观点、问题引入、结论强调和章节标题采用作者确认的「手写白板 · 轻键声」。中文用小赖，英文用 Excalifont。蓝色眉题轻入，正文逐字按 85% → 108% → 100% 回弹，逐字配键声，末字落稳后从左到右画黄色重点线。默认键声相对基础模板再降 8 dB，按弱读继续压低。普通对白字幕沿用字幕样式。

读取本包 jacob-cut/modules/jacob-broll 的 `references/handwriting.md`。分镜行填写 `text_card`，按原话设各行入点和各画幅文字区。分镜和人声确认后在 Cut 运行 `python3 scripts/workflow.py 工程目录 text-cards --mix`。有其他音效时用 `--events 其他事件.json` 一并混入。每版使用对应透明轨，键声只混一次。已有混音会保留，按输出的 active 和 mix 检查实际采用的版本。独立出样从 jacob-broll 目录运行 `python3 scripts/run.py handwriting 请求.json 输出目录 --voice 人声.wav --voice-start 正文起秒`，样例见 `examples/handwriting/shot.json`。旧引擎续剪保留版本锁，单独生成新图层接入本期。

### 本作品库的封面轮播

通用示例使用 studio。只有用户已提供多个有权使用的风格包并要求轮换时才按历史选款。用 `python3 scripts/cover_rotation.py 原片路径` 读取本机和作品库的使用记录，按 Cover 的轮转顺序跳过用过的人像和背景风格。明确换款时加 `--replace`，同一期单纯改字、修复版式、换尺寸或重导时沿用已选款。将返回的具体风格名传给 Cover。核对新稿和首帧后用相同参数追加 `--record 风格名 --covers 本期封面目录` 登记。全部用完时采用新主题、新场景，保留旧记录。每次优先读取本期最新定稿配置。

**整屏、铺满、满版指背景覆盖画布。** 换款和改比例都保留 Jacob Cover 的固定构图。沿用选定包的透明原人物、背景、字体、配色。左上两行作者标题，下方是带三点窗口栏的内容板，右下是完整人物。禁止以人物作参考重画整张图、换姿势、替换场景、取消内容板或拿 B-roll 样式代替封面。优先复用已核实的本期文字和图标。仅当作者另有明确设计指令才修改对应项。

按 [Cover](../jacob-cover/SKILL.md) 的本期配置执行。在新目录写本期 config.json，运行 `python3 scripts/cover_contract.py render 本期封面目录`。分别查看 16:9、4:3、3:4 和 9:16。竖屏优先用本款原生背景，缺少时仅将同款 3:4 背景等比铺满裁边，标题、内容板、人物按 9:16 重新排版，不给成图补模糊带。

交接前运行 `python3 scripts/cover_contract.py verify 本期封面目录`，从本期图重新编码首帧。禁止复用固定目录里的旧封面帧。回读实际 MP4，确认每个首帧和对应 PNG 一致，第二帧已进入正文。仅换封时还要比对正文包、音乐或原声包、章节和帧数。验收后更新本期封面轮播.json 的 directory、style、title、source_sha256 和素材记录。

完整制作由 Publish 收料建项，Cut 组织正文、分镜和逐画幅验收，Cover 制作本期封面，Publish 核对首帧、文件名和平台材料后交付本地发布包。图文转换属于可选扩展。上传、对外备份、发布和登记已发布分别按当次授权执行。

## 新工程与完整交付


通用版语义版式使用 slim 与 scene，固定版使用 line。画面连续铺满时保留可见的章节导航，用户明确关闭时才允许全片隐藏。 对照三版实际 MP4 的章点、位置及可见帧，首帧封面按实际偏移计入。

在 Cut 目录运行 `python3 -B scripts/workflow.py 工程目录 handwriting-all --scan-only`。合并分镜和新旧标题清单，逐章处理待定项。独立文字用手写白板逐字出现、轻键声与收笔划线，保留字幕和界面原字。分层工程用 `text-cards --mix`，直接合成时用 `handwriting-all 新目录`，两条路径只选一条。直接合成须在交付清单的 `title_batch` 指明批次目录。复验逐字、划线、键声与最终视频。三轮听审仍须逐窗确认原声、底片和各画幅实片。

核对四张本期封面。9:16 视频首帧取 `正式封面_9x16.png`，3:4 平台封面单独交接。完整交付最后运行 `pipeline-check`，沿用旧工程的版本锁。
