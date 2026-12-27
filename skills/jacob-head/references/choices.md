# 片头选款、重放与退回

## 确定本期范围

1. 只改开场时先取已选过音轨的本期画面和首句。准备取景、需要看到的标题、第一句话起点和画面接回点。整片交给 Cut。结合首句选款，无合适方案直接开讲。仅明确要求时用[等长变焦](delivery.md)。
2. 按[八款表](opening-tools.md)核对场景、观看目的、画幅和文字密度，再挑一到三款。真人口播 01–06 以首句为界，07 以日记式开幕为界，横版 Vlog 只出独立片段。记录为什么选本款以及舍弃的其它选择。各款不得叠加。原始样片只供参考。
3. 对照[取景方法](talking-head.md)和本期第一句话，量取人物、文字和接回点。

## 独立出样

从技能根目录运行。PYTHON 指向本地 Python 3.11+，安装 NumPy、Pillow、FFmpeg 和 ffprobe。01–06 还要 OpenCV，01、04、06 的真人抠像还要本地 U²-Net，静止图形可改用 --mask。默认 01–07 使用 macOS 冬青黑体和 Avenir Next，07 另用 Times New Roman。使用带字主图的 07 和横版不再加载标题字体。横版默认 Times New Roman 和 Arial Bold。01–06 可用 --font、--model 指向素材根内的对应文件。横版配置支持 serif 与 bold。字体或模型缺失只退回对应样式，不擅自换字。跨机需准备有使用权的相同版本。

ROOT 为本期获准的素材根，OUT 为外部空目录。输入 JSON 和素材都可迁移，生成的请求中的素材路径以 ROOT 为准。原始取景由本期素材决定。

~~~sh
"$PYTHON" scripts/choices.py bind 05 examples/choice/input/plan.json "$OUT/05.json" --root "$ROOT" --video "$VIDEO" --case choice-05 --reason "首句四段，先核对文字是否遮脸"
"$PYTHON" scripts/choices.py bind 07 "$PORTRAIT" "$OUT/07.json" --root "$ROOT" --case choice-07 --reason "先亮本周成果再接正片，单独复核延迟"
"$PYTHON" scripts/choices.py bind vlog-curtain "$LANDSCAPE" "$OUT/vlog.json" --root "$ROOT" --case landscape --reason "只试独立横片的开幕"
~~~

取其中一条已绑定的请求。01–06 的 --start 用秒数，--frames 用 30 fps 的 30 至 240 帧，默认 100。07 素材路径相对 ROOT，横版素材路径相对原配置，绑定后统一改写到 ROOT 下。三类均可在 bind 时给 --no-sfx。原声不会静音，横版不使用原声。

~~~sh
"$PYTHON" scripts/choices.py validate "$REQ" --root "$ROOT"
"$PYTHON" scripts/choices.py run "$REQ" "$OUT/a" --root "$ROOT"
"$PYTHON" scripts/choices.py verify "$OUT/a" --root "$ROOT"
"$PYTHON" scripts/choices.py replay "$OUT/a" "$OUT/b" --root "$ROOT"
"$PYTHON" scripts/choices.py compare "$OUT/a" "$OUT/b" --root "$ROOT"
"$PYTHON" scripts/choices.py check-review "$OUT/a" "$OPINION" --root "$ROOT"
~~~

## 查看证据

- request.json 固定单款参数、素材身份和选择理由。record.json 记录模块、环境、依赖、命令、父运行和产物摘要。预览在 preview.mp4，result.json 记录映射、检查帧与声效事件。重新渲染写入新目录。旧记录只读。移动同一批文件后用 --root 指新位置，内容变化请重新绑定。
- 01–06 的预览占原片同一段。去封面只补画面，不让人声提前。看第 0 帧、每次换字、眼睛与下巴、抠像边缘和末帧。确认最终接回时没有重说首句或出现双声。模拟音效和预览人声不可当作可用的整片音轨。
- 07 用 30 fps。0–35 帧快切，36–55 帧黑场，56 帧开幕起点。65、81、97 帧核遮幅。第 70 帧才播放原片第 0 帧的声音，延迟 112000 个 48 kHz 样点。第 202 帧接原片第 132 帧，第 209 帧脱离漏光接第 139 帧。默认 367 帧。另做整片会增加 70 帧，须先另建时间方案，不能接入已锁正文。
- 横版仅作 257 帧独立开场，核对九镜、黑场、三段开幕和换景。参考片不作为输出音轨。拟音是脚本模拟，需自行核对真实内容。
- 所有帧从 0 起，区间左闭右开。程序检查每帧显示时刻和多段声波。相关峰偏差超过 48 个样点或相关性低于 0.55 时退回。静音段记 quiet-review，周期音多峰需听审。07 另用缩小后的灰度逐帧核对 209 帧起的接回段，平均像素误差上限为 8。阈值只用于找错，还要看原图和听接缝。

复核按 [choice-review](../schemas/choice-review.json) 写在独立文件。run_id 用 record.json 的 id，result_sha256 用 outputs 中 result.json 的摘要。检查 framing、words、seam、sound，记录实际观察。退回要写复测方法。即使 reviewed 也不产生装配、发布或跨期标准资格。三类创意试样不生成可直接消费的片头.json。
