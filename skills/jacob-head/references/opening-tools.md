# 八款开场和本期素材

## 先决定是否需要开场

先看本期第一句话与画面，用户指定的保留原片、点名款式或复现旧稿优先。首句要看清操作、手势或数据细节时直接从原片开始。没有合适素材也保留原画。不得为了凑模板把上一期的图片带到本期。旧变焦只在明确点名时走[等长替换](delivery.md)。

以下按画幅和首句意图筛选。多款都合适时，优先保证信息、原声和口型。试片只选一款，不叠加效果。

| 画幅与样式 | 首句及本期内容 | 取景与避免条件 | 示例配置 |
|---|---|---|---|
| 横屏三段开幕 | 回顾、作品集，有独立开场时间 | 9 个预告镜头、主图和下个镜头。直接演示操作时跳过 | [vlog-curtain](../examples/openings/vlog-curtain.json) |
| 竖屏 07 九镜快切 | 回顾，先展示一组成果再听讲述 | 一张主图、4 张代表图和 4 个插镜。开头 4.4 秒有关键动作时跳过 | [07](../examples/openings/07.json) |
| 06 闪现提示 | 短提醒，应尽快行动 | 四段文字，避开闪光敏感场景 | [06](../examples/openings/06.json) |
| 05 文字先行 | 数字、结论比人物更重要 | 四段短句，核实结果来源，避开遮挡关键数据 | [05](../examples/openings/05.json) |
| 04 背后标题 | 教程、测评，有短主题 | 三段文字与短标题，人物轮廓要清楚且头顶留白 | [04](../examples/openings/04.json) |
| 03 蒙版缩圈 | 介绍人物 | 两段文字与四字主题，圆形窗口内需完整露脸 | [03](../examples/openings/03.json) |
| 02 节奏变形 | 排比、对比、三处自然重音 | 三段文字与四字主题，别为卡点拆断原句 | [02](../examples/openings/02.json) |
| 01 缓慢放大 | 叙述故事，重点在第一句表情 | 三段文字。无匹配时直接开讲 | [01](../examples/openings/01.json) |

作者先确定意图。可用以下命令把已确定的意图映射到建议，脚本不分析原片，不签发交付。

~~~sh
python3 -B scripts/select_opening.py portrait demo
python3 -B scripts/select_opening.py portrait result
python3 -B scripts/select_opening.py portrait result --show-action
~~~

依次为首句要演示操作、首句先报结果、报结果同时要看清操作，建议分别为保留原画、05、保留原画。素材不足时加 `--missing-assets`。其余意图为 recap、alert、topic、person、rhythm、story 或 none。

## 本期主图和来源

~~~sh
python3 -B scripts/hero_candidates.py "$ROOT" --layout 07 --video edit.mp4 --cover vertical.png --step 0.5 -o "$OUT/portrait"
python3 -B scripts/hero_candidates.py "$ROOT" --layout wide --cover wide.png -o "$OUT/wide"
~~~

候选与换背景命令仅使用本地独立 MP4、MOV、M4V、MKV 或 WebM 影片。拒绝播放清单、符号链接和已有输出，请在工具包外指定全新目录。候选命令使用本期项目目录中的相对路径。可重复传封面，也可只给视频或封面。视频按间隔抽样，过滤极暗、极亮、过近及相似画面，最多选 5 个时间点。打开 candidates.jpg 核对主题、文字和开幕遮幅。sources.json 保留相对来源、摘要、抽样秒数及帧图摘要。色彩分只供排序。选图前核实与全期主题的关系，在 bind 的 --reason 写明来源与取舍。相对路径合规无法单独证明素材属于本期。

07 将主图写入 photo，横版以同一张图填写 shots 的第一项和 hero，next 独立填写。主图已有文字时设置 `"cover_has_title": true`，提供完整 9:16 或 16:9 静态图。字段省略时必须提供五项 text。已带字时不要额外放大和裁边，程序保留图上文字、原声与转场拟音，跳过题字、启动音和打字音。试片按已绑定主图逐帧核对首镜第 0–3 帧和完全揭幕后第 97–194 帧，共 102 帧。按长边 640 像素，在亮度和色度各自平面复核整面均差与 4×4 局部块。转场、遮幅和漏光另查。细微字形差异、低对比度笔画和颜色可能受编码影响，仍需人工核对文字、字边与裁切。原图同名替换须重新绑定。任何更改都需重跑 [choices.py](choices.md) 校验。不要用静音代替去重。

## 可选的人物背景处理

在绑定前单独处理。默认保留原片。全屏连续口播直接处理该段。固定窗必须先核对框位并确认固定帧率，移动、旋转或变形窗先分段。工具每次写全新目录。先看 preview.mp4 和 review.json，核实首中尾、发丝、眼镜、手势、字幕、原声与切镜后再决定是否用作本期输入。输出为试样。已锁工程仍需从原先流程重新绑定与复核。

~~~sh
python3 -B scripts/clean_presenter.py "$SOURCE" --wall "$PLATE" --model "$MODEL" -o "$OUT/shot"
python3 -B scripts/clean_presenter.py "$SOURCE" --wall "$PLATE" --matte "$MATTE" --box 16 16 48 48 --confirm-fixed --protect 0 0 16 12 --exclude 0 2 -o "$OUT/window"
~~~

- 第一种用本地 RVM FP32 ONNX 模型推理。请自备允许本次用途的背景和可信权重，先核对模型许可、Python 环境的 ONNX Runtime 与 OpenCV。程序不下载模型。仅接受带 src、downsample_ratio、四组循环状态及 pha 输出的模型。换景或排除区间后重置状态。
- 第二种使用已确认的灰度蒙版视频，白色保留人物，黑色换成背景。宽高对应窗口，帧数、时钟对应源片。两种来源互斥，都可选择全屏或固定窗。模型可能漏识别人物，未检出时保留原画，只统计合成后确实有像素变化的帧。同色背景或全部跳过时不会签发合成结果。无人物或需要保护的镜头应明确排除。
- 参数 --box 为母版绝对像素 x、y、宽、高。--protect 在人物窗内用相对窗原点的像素坐标保留局部字幕等区域。--exclude 用从零计数的帧区间，含起点不含终点，二者都可重复。--radius 为圆角半径占窗短边比例。上例是合成测试的尺寸，不用于实际项目。
- 输出重新编码画面，逐帧核对时间戳并比对音频包。额外媒体轨、音画错位或可变帧率需预先处理。检查被保护区域时考虑有损编码误差。

## 离线复现

~~~sh
python3 -B scripts/sample_openings.py "$OUT/eight"
python3 -B scripts/sample_openings.py "$OUT/previews" --render 07 vlog-curtain
python3 -B scripts/sample_openings.py "$OUT/all" --render all
~~~

先准备 [运行依赖](choices.md)。第一条生成合成图、图形视频、噪声、8 份配置和各自绑定请求并校验。第二条额外渲染并复核两个带字主图开场，第三条对八款全部复验。无系统字体时用 --font 指定授权字体的本机副本。仅技术验证，不代表真人选款效果。01、04、06 的合成静止剪影使用 mask 灰度正方形图，真实活动人物应移除 mask，另按正常流程提供分割模型。三种脚本只处理本地资料，不提交任何平台。
