# 完整制作要交什么

点名 Jacob 视频剪辑 pipeline、调用视频制作系统或委托完整出片，默认做到本地成片、封面、文案和复核材料齐全。只做某一项、只试剪、先审稿、不需要封面等明确指令，以本次范围为准。外部备份、上传、登记发布和最终提交需要单独授权。

## 先对照原片，再动剪口

原片先留完整转写和原声。讲解类把个人经历、碰到的问题、原因、解决方法、治理结果和现场操作各自标到原片连续短句。没有谈及的项目写清原因。保留特殊条件、否定、数量、比较对象和结论。不要先删掉整段背景，再拿剩余的词表证明没有漏剪。用户未给时长时不靠删掉论证或提高全片语速凑时长。

如果后段有更能说明效果的真实操作，可在首句后展示案例，再自然回到起因。原片 cuts 保持按源时间排序，story_order 写零基索引的完整排列，详见[重排](../modules/jacob-roughcut/references/重排.md)。实际操作、画面响应和讲解要一起移动。原声、字幕、人物、画面、进度条、音效和返剪都基于同一正文帧号。大字观点可用手写字板，真实演示优先展示原屏、光标和结果。字幕单独简明呈现。

在工程目录写 内容保留.json。每个锚点对应一段连续短句，source 为原片秒，quote 是听到的原话子串，visual 描述真实对应的画面。kind 为 explainer 时应有 background、problem、cause、method、result 和 demo 六类。没有某项时写入 absent 并注明原片依据。其他题材用 custom 并列出本期 required。frontload 可选，仅要求精彩示范提前时写入时限与转场理由。下面仅示例结构，实际每一项用本期内容。

~~~json
{
  "kind": "custom",
  "required": ["demo", "background"],
  "frontload": {"by_second": 5, "transition": "首句接结果，再讲当时的经历"},
  "anchors": [
    {"role": "demo", "source": [60.4, 62.3], "quote": "可以点开看一下", "visual": "点击并展示封面库"},
    {"role": "background", "source": [5.3, 6.1], "quote": "准备阶段", "visual": "讲述过去准备阶段的经历"}
  ]
}
~~~

粗剪检查按源秒、正文词表和保留表交叉核对。每次改动后复核受影响项。听辨及实轨返工见[三轮听审](27-dialogue-review.md)。只交稿件、峰值或静音检测均不能抵全片复听。

## 封面不能留到交付后

1. 建项时确认标题来源和这期的原片指纹。读Hub 的 jacob-video-production 的轮播规则和项目版 jacob-cover/references/封面交付.md。按本期内容选背景、人像、窗口板和双行标题。每次都检查 16x9、4x3、3x4、9x16。
2. 准备含 config.json 的本期封面目录后运行下面的 pipeline-cover。它在Hub 中调用同版本 Cover。已有作者标题才走定稿检查。仅有作品名时使用 title_source=project、draft=true 及 --screening 自动生成四张试排，继续做本地视频，不能把工作标题写为作者批准。无论哪一条，缺少封面须补做。
3. 交由 Publish 处理首帧。选用匹配画幅的同版本 PNG，9x16 采用独立构图。首帧替换原帧时 cover_offset=0，片头插一帧时填 1。不要给已有首帧版本重复插帧。回读真正交付的 MP4，并实听当期混音。旧 handoff 只负责母版移交，不代表三版已交付。
4. 交付前执行 pipeline-check。缺原话、首帧错误、复核文件过期、漏版或缺发布材料时返回非零状态。术语“剪辑阶段通过”和“已获用户签收”必须分开。不得在工具验证失败后降级为声称通过。

~~~sh
python3 scripts/workflow.py "$D" pipeline-cover --workspace "$WORKSPACE" --covers "$COVERS" --screening
python3 scripts/workflow.py "$D" pipeline-check --screening
python3 scripts/workflow.py "$D" pipeline-check
~~~

## 本地制作清单

在 D 下保存 本地制作.json，可用 --manifest 指向别处。路径相对清单。固定项目原片、正式正文和粗剪前已对过的保留表摘要，不可为了通过重新删改保留表。source 为原片，clock 指向 正文.json，content 指向 内容保留.json。各文件键名后缀加 _sha256 即为对应文件摘要。另填 title、covers（本期封面目录）、copy（发布材料文档）、uhd（默认 true）。

videos 下有 horizontal、vertical、xiaohongshu 三项。各填 file（最终文件）、report（Cut-review 的 result.json）、cover_offset 和 listen_dir（本次实片听审目录）。listening 下给出 source_dir、track、source_words（有则提供）、rough、rough_dir。原声和底片的审核必须来自实际听辨。

若本画幅有任何应隐藏导航的帧，在 `videos` 的对应画幅对象里增加下列字段。文件相对清单所在目录。底片的 `cover_offset` 单独计算，0 为无额外封面帧，1 为插入一帧。摘要取自预先核对的无轨底片。仅按配置推断关闭、缺参照或摘要失配均不能通过正式检查。

~~~json
{
  "navigation_reference": {
    "file": "vertical/无导航底片.mp4",
    "sha256": "替换为经核对的无轨底片的64位SHA-256",
    "cover_offset": 0
  }
}
~~~

正式封面包交接由 Cut 复核验收记录和原图摘要。独立导入 PNG 时，`workflow.py 工程目录 handoff` 与 Publish 定稿入口均可传入 `--approved-vertical-sha256`，使用事先独立确认的 9:16 PNG 摘要。缺凭据时来源未核实，不能交定稿。完整制作的 `pipeline-check` 仍须包含正式图包及本期验收记录。

--screening 用于审看包，仍核内容、首帧、封面、实际文件和文案，但保留标题待定与技术预检状态。正式检查另核原声和当前三版听审、未决项及定稿素材。命令只校验，不修改发布状态、不代替作者批准。

## 新工程与完整交付


通用版语义版式使用 slim 与 scene，固定版使用 line。画面连续铺满时保留可见的章节导航，用户明确关闭时才允许全片隐藏。 对照三版实际 MP4 的章点、位置及可见帧，首帧封面按实际偏移计入。

在 Cut 目录运行 `python3 -B scripts/workflow.py 工程目录 handwriting-all --scan-only`。合并分镜和新旧标题清单，逐章处理待定项。独立文字用手写白板逐字出现、轻键声与收笔划线，保留字幕和界面原字。分层工程用 `text-cards --mix`，直接合成时用 `handwriting-all 新目录`，两条路径只选一条。直接合成须在交付清单的 `title_batch` 指明批次目录。复验逐字、划线、键声与最终视频。三轮听审仍须逐窗确认原声、底片和各画幅实片。

核对四张本期封面。9:16 视频首帧取 `正式封面_9x16.png`，3:4 平台封面单独交接。完整交付最后运行 `pipeline-check`，沿用旧工程的版本锁。

`clock` 填本期工程内的 正文.json，同目录保留 style.json、分镜与声音记录。各画幅保留 版式.json、进度条.json 和 进度条.mov。正式检查会重算素材绑定并逐帧核对实际 MP4。批次目录相对交付清单解析，可逐画幅指定。仅生成审看包时用 `--screening`，不能代替正式验收。
