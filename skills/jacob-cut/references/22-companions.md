# 版式与开场的独立复现及联测

先锁本期素材，再核对时钟和原话，最后分别试排与选开场。总控保管工程、原片版本和确认记录。两项扩展各自在新目录运行，不能写审批或改动正文。整套命令面向候选工程。

| 环节 | 谁负责 | 交给下一环节 | 退回举例 |
| --- | --- | --- | --- |
| 对稿 | Cut | 原话、首末帧、观看任务、退出条件、实测人像比例 | 镜外触发词、漏限定语、用桌面宽高填人像 |
| 排版 | [Layout](../../jacob-layout/SKILL.md) | 分画幅、分档位的场景坐标和导航显隐 | 人像重复、字超出槽位、沿用别版坐标 |
| 开场 | [Head](../../jacob-head/SKILL.md) | 独立试映，或单独锁场核验过的等长窗口 | 变焦裁脸、标题消失、延迟开场覆盖正文 |
| 拼接复验 | Cut | 本次输入、来源、运行编号、原画对照、抽检区域和依据 | 旧确认、错音轨、换素材、跨画幅沿用取景意见 |

## 安装复验

Hub 的配套代码位于同级目录。进入 Cut 后运行 `python3 scripts/verify_install.py` 检查本地引擎与模块指纹。封面与交付使用[交接说明](25-delivery.md)。预览仅用合成示例，所有输出保存在包外。真实画面仍需逐项复核。

## 一次最小复跑

Python 3.11+。已有工程先按 [versions.lock 恢复](20-resume.md)。以下从 Cut 目录执行，OUT 是技能和工程以外的空目录。

~~~sh
python3 scripts/partner_trial.py layout version
python3 scripts/partner_trial.py head version
python3 ../jacob-layout/scripts/run.py bind ../jacob-layout/examples/semantic/demo.json "$OUT/demo.json" --case seven-scenes --reason "逐段核对构图与导航显隐" --view vertical --profile preview
python3 ../jacob-layout/scripts/run.py run "$OUT/demo.json" "$OUT/a"
python3 scripts/partner_trial.py layout run "$OUT/demo.json" "$OUT/b"
python3 scripts/partner_trial.py layout compare "$OUT/a" "$OUT/b"
python3 scripts/partner_trial.py layout replay "$OUT/b" "$OUT/c"
~~~
