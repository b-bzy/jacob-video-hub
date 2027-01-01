# 三幅视频的本地制作与复核

本入口在独立解包的 Hub 0.3.0 中运行。输入为作者确认的开头、本期转写、剪辑方案和有权使用的媒体。输出为本地工程、横屏、竖屏、3∶4 三个正文视频和对应的核验资料。每次命令成功后输出 JSON，失败返回非零。不要把试听、自动检查或软件预览当作人工听审、真机验证或发布许可。

## 首次使用

使用 macOS 或 Linux、Python 3.11 以上、Pillow 10 以上、NumPy 1.24 以上、FFmpeg 与 FFprobe。FFmpeg 需支持 libx264、ALAC、AAC、mov_text、atempo 和逐帧时间戳输出。环境和项目都放在安装树外。公开包不附带这些运行依赖。测试图样用 Pillow 10.1 以上。

先用独立取得的发行摘要和可信的外部校验工具核对整个包，尤其是启动脚本。不要从待验副本自己生成信任依据。解压目录空白起步，目录模式 0755，根清单 0644，其余文件遵循清单的 100644 或 100755。不得加缓存、空目录、虚拟环境、Git 元数据或链接。命令要从实际路径启动，不通过软链接。以下变量由使用者按本次输入设置。HUB 是解压根，LOCK 是经核准的 modules.lock.json 字节 SHA-256，IN 是本期输入目录，P 是尚未占用的新工程路径。

```sh
video_hub() {
  python3 -I -B "$HUB/hub_v2/run.py" --lock-sha256 "$LOCK" "$@"
}
video_hub verify
video_hub init "$P" "$IN/source.json" --authorized "$SOURCE_SHA"
video_hub query "$P" "$IN/query.json"
video_hub pace "$P" "$IN/pace.json"
```

**审定要逐步进行。** 查看上条命令返回的 path 下的 result.json 和对应文件。每次将当前 receipt 和审查依据交由审定方确认，保存独立 JSON。下列 SHA 变量分别为审定方确认的对应文件原始字节摘要，不能使用单个通用确认值。该接口依赖调用者保护审核文件和摘要，不提供远端签名或身份认证。

```sh
video_hub cut "$P" --review "$IN/pace-review.json" --approved "$PACE_SHA"
video_hub story "$P" "$IN/story.json"
# 按幅查看关键帧、试听定剪和各源段，再继续
video_hub review "$P" "$IN/story-review.json" --approved "$STORY_SHA"
video_hub framing "$P" "$IN/framing.json"
# 逐幅审查放大、避让、数据与操作
video_hub render "$P" --review "$IN/framing-review.json" --approved "$FRAMING_SHA"
video_hub readback "$P"
# 先独立查看预览，再回填所见
video_hub readback "$P" --record "$IN/reading.json" --approved "$READING_SHA"
video_hub status "$P"
```

审定文件示例中 stage 依次取 pace、story、framing。receipt 取对应命令返回值。只能在实际审核后填写。

```json
{"schema":"review-v1","stage":"pace","receipt":"本轮回执","reviewer":"审定人","decision":"approve","evidence":"试听范围、接缝和采取本版的实际依据"}
```

工程目录按阶段新增记录，status 的 active 列出当前有效目录。更改上游输入后下游退出当前版本，旧文件保留。重复提交完全相同的有效输入会返回当前状态、reused 路径及 reused_receipt。只改一镜时重新提交完整 story，changes.json 列出差异，未改镜沿用原取景。改节奏要回 pace。更换媒体、许可、原料索引或引擎后新建独立工程。旧工程用原安装与原锁打开。不要在原目录覆盖、删改记录或用旧回执授权新内容。

## 输入文件

所有 JSON 均为 UTF-8，不接受重名键。时段从零开始，左闭右开。采样时钟从视频起点算，每帧 1600 个采样。画幅键为 horizontal、vertical、xiaohongshu。矩形依次是左、上、宽、高，单位像素。可以用文末图样生成完整、可查看的输入文件。

### 原片与授权库

source.json 采用 source-v1。填写 project、file、sha256、frames、fps、size、audio_track、audio_offset、opening、words、chapters、events、subjects、data、assets。file 及许可文件均相对于此 JSON 所在目录，不可越级或用链接。单路视频为 MP4 或 MOV，30 fps 恒帧率、方形像素、无需旋转。H.264 未声明像素比且无相冲突的显示比例时按 1∶1 处理，记录在 probe.json。显式非方形像素会被拒绝，size 是宽高。audio_track 从第零条音轨起数，48 kHz 单声道，audio_offset 是相对画面起点的非负采样偏移，原声连续覆盖余下全片。opening 是完整开头 [0,结束帧]。

- words 按序列出 text 和 samples 区间。保留原词，不能跨剪口切断。chapters 每项含 name 和原片 frame，首章从零开始。
- events 按原片时间交替列 click、result，逐项填写唯一 id、kind、frames、region。指明原片中点击和回显的真实区域，跨镜或换源仍要完整保留。没有操作才交空数组。
- subjects 每项含 frames 和 visible，覆盖整个媒体时钟。visible 列出一至两个可见主体名，嵌入的人像和录屏分开申报。原样黑场所在段可标注其原画轨。数量按交接声明校验，不能自动识别未申报的嵌入内容。
- data 逐段交 source_frames、region 和 fields。fields 四个字符串为 object、value、unit、constraint。空数组表示没有读值任务。原始数据窗不重叠，不拆散或变速。同镜多组不同读值需分镜。
- index 可选，列原片可查条目，每项有 subject、source_frames、region。query-v1 查询交 subject、view、source_frames、purpose、size。输出分别列原片索引和本期许可库的命中、排除原因及索引摘要。查询不自动换料。

仅用原片时 assets 交空数组，可以省略 --authorized。使用外部素材时交由授权方核实整个 source.json 的原始字节 SHA-256 作为 SOURCE_SHA。每个库件使用唯一 id，original 保留给原片。交 kind、subject、purposes、file、sha256、size、frames、subjects、source_frames、media_frames、original、views、permit。两个帧窗长度相同，按本片源时钟映射到素材局部时钟。purposes 是允许的用途字符串列表，须匹配查询和镜头的 purpose。views 列出获准画幅。

- screen 是同源录屏，original 标出它在原片内的完整矩形。实际像素、比例、窗口和逐帧对应均须通过比对。较小画面等比缩放可按最近整数取整，容差半像素。visual 是独立获准的外部视觉成片，original 设为 null，不能替代作者开头、实际操作、回显或数据证据。仅接收交接媒体，不运行外部设计代码，缺件或验证失败时停止。
- permit 含 file 和 sha256。指向 permit-v1 文件，scope 为 local-delivery，填写 project、source_sha256、asset、reviewer、expires、provider、handoff。expires 为带时区的 ISO 8601 时间。provider 分别为 recording 或 lemo-opuscar。handoff 记录真实许可依据。asset 是整个库件去掉 permit 字段后对规范 JSON 取 SHA-256，规范化采用 Python json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False) 的 UTF-8 字节。许可与本期源片、素材内容、用途、帧窗及画幅一起复核。

### 节奏、分镜和取景

pace-v1 的 mode 可选 original、trim、local 或 reorder。sections 逐段交 id、source_frames、purpose、speed 和 reason。首段 opening 固定原速，其余按 explanation、reading、operation 标明用途。original 按序全留，trim 只允许删经核实的空等。local 只在连续讲解中允许大于 1 且不超过 2 的速度，数字、否定、专名、强调、操作和数据要单独保护。reorder 仅允许开头后原速无遗漏重排。语义筛查不能替代复听。按 result.json 的 clips 和 audition 听原声、压空等与提案，检查相邻气口、换速接缝和实际词尾。无删隙时原声即为压空等参照。审定前不输出定剪视频。cut 交付 body.mp4、source.wav、voice.wav、subtitle.srt 与 clock.json。

story-v1 的 views 按三幅各列镜头数组，每镜有 id、body、asset、purpose。首镜只放完整开头。正文镜头可跨段、跨句，按定剪帧连续覆盖。每镜提供可回查的原区间、词窗、章节、事件、原声片段、定剪试听和关键帧。换料在申报且授权的素材 ID 中选择。

framing-v1 的 views 每幅含 size、avoid、items。画布为偶数像素，比例精确，最小分别为 640×360、360×640、360×480，单轴不超过 3840。avoid 是画布避让矩形数组。items 与镜头顺序一致，每项给出 shot、crop、box、regions、reason。crop 和非空的 regions 都在所选素材的原始坐标内，box 是最终显示框。可选 scales 列中间宽高，motion 依次给出正文 frame、crop、box，从该帧持续生效。开头完整居中等比适配，禁止添加运动。涉及读值时填与原片一致的 fields。操作与数据区域由源片独立映射，不可用无关清晰区域代替。

### 成片与读回

render 生成以画幅键命名的 MP4，逐帧核对取景、声轨和字幕时钟。H.264 画面使用单个已审构图，空白处填黑。AAC 原声与独立 mov_text 字幕随片交付，字幕显隐和位置由播放器控制。没有自动贴字、补画、音效或封面。过小、模糊、疑似错位或无可测操作变化时需复查素材和取景。

readback 首次运行时按实际观看尺寸输出 PNG 及无答案的 result.json。给观察者只看该目录。按 frames 的原顺序逐张填写 reading-v1 的 checks，保留 file 和 sha256，记录 seen、result、observation、fields。无数据帧的 fields 填 null，其余填写实际读出的四个值。任何缺项、误读或无法确认均停止。示例仅示字段结构。

```json
{"schema":"reading-v1","receipt":"本轮预览回执","reviewer":"观察者","role":"human","checks":[{"file":"对应图名.png","sha256":"对应文件摘要","seen":true,"result":"pass","observation":"实际观察说明","fields":null}]}
```

role 可以为 human 或 agent。只记录提交方声明的软件观察，device 始终单列。插值放大不登记为细节增强。输出不含编辑客户端草稿或外部平台交付。

## 离线自测

在已校验的解包根目录运行。图样命令只在指定的新目录生成几何图形、测试音和输入 JSON。它不生成发布、安装或人工验收凭据。仅可在隔离测试中使用图样许可与测试审查记录，不得用于真实项目。

```sh
python3 -B -m unittest discover -s hub_v2/tests -v
python3 -B -m hub_v2.tests.sample "$NEW_SAMPLE_DIR"
python3 -B -m hub_v2.tests.sample "$OTHER_SAMPLE_DIR" local
```
