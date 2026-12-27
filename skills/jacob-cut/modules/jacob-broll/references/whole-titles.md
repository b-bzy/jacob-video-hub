# 全片手写白板与轻键声

从完整工程或文字轨开始。独立调用 Cut 和 B-roll 共用同一份扫描、动效与上轨程序。只有明确要求某一处、单镜试样或仅检查时才收窄范围。用户问「加上了吗」时先核对真实 MP4 和当前版本，不能把样片、已保存的模板或扫描清单当成交付。

## 逐章确认显示文字

先核章节、分镜和已有画幅。盘点独立大字、提问、图解小标题、章节转场、关键观点和结论。按口播换字，保留原句与有效标点。只出现于普通字幕、软件界面、图内标注、导航章名里的字保持原样。编辑提示 question、镜头内部 name、落选方案和台词 words 不会上屏。演示内容优先保留光标、证据和操作结果。

脚本识别以下可编辑来源。

- 工程或装配子目录中的 正文.json、分镜.json、任务.json、已选方案、实轨标题、字效清单.json、文字轨.json、标题清单.json 和 titles.json。
- 标题字段 title、headline、display_title、lead_title、board_title、title_lines、已有 text_card。也可在 layers、text_layers 或 titles 中用 role 标记 title、question、point、conclusion、chapter_title、broll_title。已有语义构图的 labels 请求可直接作为输入，并配套同级画幅目录下的版式.json。
- 旧装配脚本中可解析的 DEFAULTS、LESSONS 常量与章节和区间。只读字面量，不执行项目代码。旧标题表缺乏准确信息时，对照全片画面和字幕补足实际原文。

如果用户只给了单层视频，先按原片或底稿核对画面，再逐章定位大字出现与退出的时间，整理成字效清单。仅凭字幕内容不判断屏幕上出现了大字。需要替换旧的静态字时先取未叠字、未混入本组键声的底稿，或在确认的纯色文字槽内按原底色覆盖。缺清洁画面时先处理底稿。掌握素材和版式后直接完成，不让用户逐条抄标题。没有合适文字时说明检查范围与结果。

## 两个入口

以下命令分别在对应技能根目录运行。两组是同一种处理方式，选择其中一个入口，避免在同一成片重复混音。D 是本期工程目录或含时间码的 JSON，OUT 为新输出目录。

```sh
python3 -B scripts/run.py handwriting-all "$D" --scan-only
python3 -B scripts/run.py handwriting-all "$D" "$OUT"
python3 -B scripts/run.py handwriting-all "$D" --verify "$OUT"
```

```sh
python3 -B scripts/workflow.py "$D" handwriting-all --scan-only
python3 -B scripts/workflow.py "$D" handwriting-all "$OUT"
python3 -B scripts/workflow.py "$D" handwriting-all --verify "$OUT"
```

也可把带本地交付核验记录的 MP4 路径作为输入，附上 `--scan-only`。工具比对真实文件、清单和实测记录。对没有匹配记录的成片会明确提示无法判定。该操作不改动成片。

## 建立全片清单和上轨位置

一处可跨越多个分镜，每个镜头内可有多处。时间基准是去掉额外封面帧的正文，开始包含，结束不含。start、frames、start_frame、end_frame 为帧号，range、span 为正文秒数。相同文字在同一位置跨镜延续时合并。不同内容相撞、缺时钟或来不及读完时，先调整文字、时间或版式，再重扫。不要为字效拉长台词。字效清单.json 示例使用两个不同位置，导出时保留原始工程。

```json
[
  {"id":"A","start":120,"frames":132,"header":"演示工作流","lines":["我的头像","挡住了我的脸"],"line_starts":[9,24]},
  {"id":"B","start":360,"frames":128,"lines":["眼睛和镜头","保持平齐"]}
]
```

单独输入清单文件且没有正文.json 时，用 `--fps 30 --frames 正文总帧` 传入真实时钟。字效可有 line_starts 或 char_frames，均为镜内局部帧。默认样式 classic 使用 85% → 108% → 100% 回弹、末行黄线，键声相对基础模板降低 8 dB，弱读继续压低。只有用户点名才用机械波。优先查找作品环境中的 Excalifont 与 Xiaolai。缺失时用同版附带的 OFL 字体。可用 `--fonts` 指向授权字体文件或字体目录。

### 合并旧静态字板

工程里有可解析的旧版 `装配.py` 时，默认按时间合并。新增标题可以跨镜。完整覆盖一个旧时段时采用新标题，其余旧时段保留。只盖住旧时段的一部分时，先核实 `pending` 中 `uncovered` 列出的缺口。直接扫描同一工程里的清单文件也会核对旧稿。

新标题合计覆盖全部旧时段时，逐段原文、起点、时长都相同的副本可以去重。若有改写或时段变化，扫描返回 `needs_review` 并暂停导出。查看 `pending` 中的 `legacy-all`，按 `count` 和 `affected` 核对旧段数量、编号、帧范围与已有镜号。未计划整表替换时，先更正新标题的起止帧。

只有明确确认用一份新表替换整张旧表时，才把这份清单写为带 `replace_all` 的对象。下例适用于全部旧标题恰好覆盖正文第 0 至 239 帧的情形。

```json
{
  "replace_all": true,
  "titles": [
    {"id":"A","start":0,"frames":120,"lines":["先看原图"]},
    {"id":"B","start":120,"frames":120,"lines":["再看结果"]}
  ]
}
```

请在清单顶层使用 JSON 布尔值。行内标记、数字或字符串均不能确认替换。也可将 `titles` 换成 `cards`、`title_cards`、`text_cards` 或 `字效清单` 之一。确认清单须单独覆盖旧表全部时段。缺帧、空表、多个确认来源或冲突标题仍需复核。复跑 `--scan-only` 确认无待核后再制作。

完整制作时自动寻找 手写装配.json 的 views 或各版的 无标题底稿.mp4。以下示意配置的路径相对配置文件，具体区域以本期画面实测为准。画布须为未旋转的恒定帧率、带一条单声道或立体声音轨的底稿。数字为实际画布的 x、y、宽、高。box 是仅供写字的区域，protected 包含人像、导航、字幕、录屏等保留区。槽位按镜头变化时，在每条卡的 boxes 中按画幅分别提供坐标。需要替换旧文字时可指定 paper 的十六进制底色。首帧额外插入一帧用 cover_frames=1，其他情况为 0。

```json
{
  "voice":"人声.wav",
  "views":{
    "horizontal":{"video":"horizontal/无标题底稿.mp4","box":[1040,220,800,480],"protected":[[0,0,960,1080]]},
    "vertical":{"video":"vertical/无标题底稿.mp4","box":[72,340,880,420]},
    "xiaohongshu":{"video":"xiaohongshu/无标题底稿.mp4","box":[64,220,900,400]}
  }
}
```

单画幅也可用 `--video 底稿.mp4 --canvas horizontal --box 1040 220 800 480`。多个画幅按统一的人声与字效时间表各混入一次。禁止将已带相同键声的混音作为底稿音轨。正式 Cut 在分镜和人声通过后运行 `text-cards --mix` 会自动识别相同清单，供全分层工程使用，装配时只用一份已混好的音轨。用 `handwriting-all` 直接带底稿合成时，由该命令完成键声混入。禁止把两次输出叠加。

## 实际交付

- planned 只完成定位。no_editable_titles 或 needs_review 需要排查原文、素材或时间。
- layers_only 表示输出了透明轨和独立键声。没有底稿或指定 --layers-only 就会得到这个状态。仍需把效果装入各版并核对，不能称作已加入成片。
- checked 表示已从成片逐帧核对文字区的落字、划线、退场和每次键声。verified_record 表示已有批次与当前媒体匹配且动态复测通过。两种情况都要区分程序检查与真实观看、复听。
- 标题结束帧不包含在显示区间内。从这帧开始检查约 0.2 秒，30 fps 时连续看 6 帧。仅排除下一张标题确实画上的笔迹。实际片尾不足 6 帧时只核对剩余帧。标题恰好在片尾结束时只校验最后一帧，不要求额外留白。旧 PNG 字轨也检查末帧和退场。
- 成片检查报告的 `exit_frame` 已计入封面偏移，帧号从 0 开始。查看 `exit_checked_frames` 确认实际检查长度，查看 `exit_ok` 判断是否通过。`exit_residues` 依次记录异常成片帧、文字与黄线各自的边缘保留比例。对明显转场、同位置相似图案仍需人工检查。
- 全量交付时核实每个目标画幅。打开 逐处时间.json 与 结果.json，在实际 MP4 上按封面偏移核对入场、首末字、黄线与退场。确认演示与人物无遮挡、声音没有叠加、章节与字幕未偏移。输出实际数量、时间和路径。保留旧片，不自动发布。
