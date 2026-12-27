# 按区域交接

运行 `python3 scripts/run.py 请求.json`。请求只需区域元数据。可直接参考[三类区域示例](../examples/regions.json)。每项以 view、id、kind 三个字段联合标识，不能重复。独立运行不读取 Cut 工程，也不修改任何媒体。

```json
{
  "schema": 1,
  "items": [
    {"view":"vertical","id":"opening","kind":"presenter","source":[204,204],"target":[524,524]},
    {"view":"horizontal","id":"demo","kind":"screen","source":[1280,720],"target":[960,540]},
    {"view":"horizontal","id":"table","kind":"evidence","source":[1280,720],"target":[960,540],"observation":"small_text"}
  ]
}
```

- view 取 horizontal、vertical 或 xiaohongshu。默认高清画布依次为 3840×2160、2160×3840、2880×3840。target 仅填写区域实际占用的尺寸。
- kind 取 presenter、footage、screen、evidence 或 editable。源尺寸未知时省略 source，避免假设为整屏。可编辑层走原生重绘。
- observation 默认 auto。实看确认清楚填 clear，确有问题填 blur、noise、compression 或 small_text。未知且无尺寸时返回 inspect。单纯换大画布不等于画质提升。
- 可选 frames 取正文整数帧区间 [开始, 结束)，不含结束。保持原时间基准。

每项返回 keep、native、inspect 或 plan。只有 plan 表示需要处理建议。示例中的第一项需要考虑人像显示尺寸，第二项沿用原片，第三项优先补取真实清晰证据。rendered=false 表示没有输出媒体，approval=false 表示没有签收。
