---
name: jacob-subtitle
description: 校对字幕、按定剪词表断行与输出 SRT，检查关键词、数字和时间偏移。
---

独立启动时，从本文件所在目录运行 `python3 ../../../../scripts/hub.py check-update --quiet`，只提醒，不修改源码。总控已检查则跳过。子流程继承 `JACOB_HUB_UPDATE_CHECKED=1`，离线用 `JACOB_HUB_OFFLINE=1`。无网络时继续本地工作，旧工程保留版本锁。

# 字幕校对

1. 触发条件为把原声词组与定剪字幕逐项对时，或检查已有 SRT。
2. 只改显示，不改正文时钟、声音或剪辑表。
3. 提供 fps、frames，cues 与 srt 只选其一。增加 words 才能比对语义和时间。
4. 可只检查排版、对词，或使用已核词库进行显示替换。
5. 先读[示例索引](examples/index.json)。只用同类案例校验技术，不沿用旧片的结论与确认。
6. 保留限定语、否定、数字、专名、单位和语境。不得从其他视频带入事实。
7. 从本目录按[独立运行](README.md)检查并执行。按原话核对 glossary 和 protect，输出逐句时差。先分语义，再确认手机行数与字形。
8. 核对首中尾、每个切口及章节边界。目标误差 1–2 帧，单点超过 0.2 秒阻断。
9. 交付字幕.srt、changes、timing_review、issues 与时间偏差。在 record.json 核对本次运行与文件身份。
10. 偏差持续增长时退回粗剪映射。单句错位查词界。词表缺失保持 needs_word_timing。 详细步骤见[制作与复核](references/process.md)。
