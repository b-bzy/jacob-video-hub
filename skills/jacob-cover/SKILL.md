---
name: jacob-cover
description: 给本地口播或录屏制作三张平台封面和一张独立竖版首帧，按标题、内容板和风格素材分层排版。
---

# Jacob Cover

首次进入本次任务时，在本目录运行 `python3 ../../scripts/hub.py check-update --quiet`。若总控已检查，沿用本次结果。离线继续。仅提示可用版本，不自动更新代码或替换旧工程。

## 本地试跑

Python 3.11+ 与 Pillow 10+。选择**不存在**的演示输出目录，避免覆盖上次结果。

```sh
python3 tools/studio_demo.py "封面试排"
```

示例默认使用 Studio 的几何摄像机占位图、四张合成背景和开源字体。展示构图，不使用私人照片、商标或联网生图。若需测试总控的复算，在首次生成时再传 `--video "测试母版.mp4"`，示例会调用总控的 draft-render 生成试排记录。随后在本目录执行 `python3 ../jacob-video-production/scripts/cover_contract.py draft-verify "封面试排"`。

## 制作自己的封面

1. 先核对本期自有或获准使用的原片、可见内容和标题。用户还没有定稿标题时沿用作品名，标记 `title_source=project`、`draft=true`。只有本人确定原文才使用 `title_source=author` 和 `draft=false`。标题可断为两行，连读后逐字一致。
2. 在作品的封面过程目录另建版本目录，以 [示例配置](config.example.json) 为模板写入 `config.json`。设置本期 video 的绝对路径和 video_sha256。使用内置 Studio 或经下方授权导入的风格包，保留该包透明前景、背景、字体与配色。用户设置与真实素材放在个人环境，勿提交公共源码。轮播记录留在本机。已有工程以原版本和已选风格为准。
3. 采用两行标题、三点窗口栏、可读的内容板和右下前景。清单需要 2–6 行，每行包含编号、双字主词和不超过 12 字的说明。也可选择关系图或已获授权的本地图片。仅让背景铺满，标题、窗口和前景按各画幅重新布局。
4. 正式交付用 `python3 ../jacob-video-production/scripts/cover_contract.py render "本期封面目录"`，再改为 `verify` 复核。试排使用 `draft-render` 与 `draft-verify`。分别核对 16:9、4:3、3:4、9:16 的实际成图和缩略图，检查错字、遮挡、比例与标题来源。
5. 把四张同一版本的 PNG 交给 [Publish](../jacob-publish/SKILL.md)。横版、3:4、9:16 用各自 PNG 写入首帧，4:3 用于独立平台封面。核对第二帧和正文时间偏移，禁止用旧图冒充本期定稿。制作或验收封面不授权外部上传。

## 离线导入、选款与交付

从本 Skill 目录运行 [本机封面工具](tools/cover_workshop.py)。除 Python 和 Pillow，原片检查与取帧还要 FFmpeg、ffprobe。下文的 `VIDEO`、`WORK`、`PACK` 分别指已授权的本地原片、工具仓外的本期工作目录和待导入的授权素材目录。每个输出目录都要用新名字。在任何一步都不联网、不上传或调用生成服务。先询问用户这次的原片、标题是否定稿和是否已有可用风格。没有授权素材时使用内置 Studio。

### 体检和导入

风格目录需有 `style.json`、`portrait.png`（可见前景和透明区域）、`font.ttf`、`bg-4x3.png`、`bg-3x4.png`、`bg-16x9.png`。可加 `bg-9x16.png`、`font_board.ttf` 及 `icons/*.png`。主题见 [Studio 参考](styles/studio/style.json)。图标关键词可在 style.json 顶层写 `"icon_keywords":{"demo.png":["样片"]}`。图标需随对应风格一起授权。预检不读账号和密钥。缺项会一起列出。这里的两行标题仅用于检查准备情况。

~~~sh
python3 tools/cover_workshop.py preflight --video "$VIDEO" --from-pack "$PACK" --title 一起做 小样片
python3 tools/cover_workshop.py import "$PACK" --name local-a --authorized
python3 tools/cover_workshop.py preflight --video "$VIDEO" --style local-a --title 一起做 小样片
~~~

只识别内置的 studio。其他风格需通过 [授权导入工具](tools/authorized_packs.py) 的 import 流程导入，不直接复制到 styles，不接受目录链接。使用者确认有权使用整包素材后才能加 `--authorized`。仅导入上述文件，跳过原目录里的其他内容。包内图片、字体、图标和配置都按文件摘要核对。如有外部核准记录，加 `--manifest 对照表.json` 传入相对文件名到 SHA-256 的完整 JSON 字典。导入库位于本机状态目录的 `cover/packs`，可用 `JACOB_STATE_ROOT` 指向仓外的绝对目录。制作和复核用同一状态目录。导入生成本机清单，制稿时绑定它，渲染前及复核时对照。换图、改色或调整字体须另建新款。不复制旧作品的私人风格、账号、历史记录或特定品牌素材。

### 生成三版标题和选款

本机根据字幕片段或主题填入三个两行模板，供作者选择或另写。它不判断内容是否真实，作者确认前保持试排。用 `titles --subtitle 本期.srt` 可替换主题输入。内容板写在 `$WORK/board.json`，最小示例如下。只读 board，拒绝从分析文件设置标题、风格或原片。

~~~json
{"board":{"type":"list","header":"制作要点","rows":[["01","选段","留下关键操作"],["02","复看","检查衔接"]]}}
~~~

关系图也可以从分析文件生成。只使用真实的本期文字，禁止用空节点、空标签或默认示例填充。以下是一个合成示例。

~~~json
{"board":{"type":"diagram","header":"流程示意","shape":"loopline","content":{"nodes":["输入","操作","结果"]}}}
~~~

- loopline 的 nodes 是 2 至 6 个非空文本。有 5 至 6 个节点时可提供 loop，from、to 从零开始且前者大于后者。
- split 和 arrows3 需填写 root，lanes 分别为 2 个和 3 个含 label 的对象。
- balance 的 left、right 各给一个含 label 的对象。
- funnel 的 top 为两个入口文字，bands 为一至三层文字。可另给一个带 label 的 leak 和一到两个带 label 的 side 项。
- 所有图型可有一行 footer。制作前和复验时会拒绝多余字段、空关系、节点截断和内容板换图。

图标推荐只用于清单。出现同名候选须由作者确认具体文件，不自动取第一项。调色命令需用户允许生成衍生版，仅在新目录调整背景上部。它尝试让顶部 46% 区域按采样计算的大字明暗对比达到指定值，仍须目检实际字形、遮挡和缩略图。

~~~sh
python3 tools/cover_workshop.py titles --topic 一起做
python3 tools/cover_workshop.py icons --style local-a --title 一起做 小样片
python3 tools/cover_workshop.py tone --style local-a --name local-b --minimum 3 --authorized
python3 tools/cover_workshop.py compare --styles local-a local-b --video "$VIDEO" --analysis "$WORK/board.json" --title 一起做 小样片 --output "$WORK/试排"
~~~

并排对比可传两到三款，按命令顺序展示四幅缩略图。查看 `compare.png` 与各自目录的原图，试排不登记、不消耗款式。确认后用新目录制稿。不要直接改试排记录。

### 可选的原片证据板

~~~sh
python3 tools/cover_workshop.py evidence --video "$VIDEO" --output "$WORK/取帧"
python3 tools/cover_workshop.py evidence --video "$VIDEO" --at 0.4 --rect 12 16 160 80 --output "$WORK/选区"
~~~

自动模式按时长抽样，比较边缘、亮度和对比度，需人工判断是否贴题。手动参数依次是秒数、左上角横纵坐标、宽和高（像素）。核对生成的 `crop.png` 和 `evidence.json` 中的原片摘要、请求时间、裁区与图片摘要。需使用选区时，分析文件改为 `{"board":{"type":"evidence","header":"原片节选"}}`，在 compare 或 prepare 中附加 `--evidence "$WORK/选区"`，作者确认裁区后再给正式 prepare 加 `--confirm-crop`。正式证据板要求本次生成的 crop.png、同目录的 evidence.json 和明确确认。两份文件须成对保留，不能删去 PNG 里的选区记录或单独更改取帧秒数、坐标及尺寸。制作和复验时重新解码同一原片，并按记录重新裁切、逐像素比对。作者更改时间或范围请另建目录重新取帧确认。历史工程按原版本锁续剪。

### 确认后渲染

`prepare` 默认生成试排配置。只在作者已确认标题原文时使用 `--confirm-title`。需要图标才加 `--confirm-icon demo.png`，最多两次。用同款的实际推荐名。复验通过后才能登记，`--chosen` 表示作者亲选当前未使用的款式。已选过同一原片还要换款时另加 `--replace`。

~~~sh
python3 tools/cover_workshop.py prepare --style local-a --video "$VIDEO" --analysis "$WORK/board.json" --title 一起做 小样片 --confirm-title --output "$WORK/定稿"
python3 ../jacob-video-production/scripts/cover_contract.py render "$WORK/定稿"
python3 ../jacob-video-production/scripts/cover_contract.py verify "$WORK/定稿"
python3 ../jacob-video-production/scripts/cover_rotation.py "$VIDEO" --record local-a --covers "$WORK/定稿" --chosen
~~~
