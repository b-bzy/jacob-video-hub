---
name: jacob-pipeline
description: 多阶段本地制作的内部联动说明。独立单项可直接使用各自的 Skill。
---
# 联动顺序

首次直接进入时从本目录执行 `python3 -B ../../../scripts/hub.py check-update --quiet`，总控已检查时跳过。版本提醒不阻断本期。

新建 V2 工程请按[制作总控](../../jacob-video-production/SKILL.md)及[公开命令](../../../hub_v2/README.md)。先交导演判断，保留作者开头。各幅分镜、取景和读数逐一复核。只看方案或先审分镜时停在本人指定位置。下面是旧工程或明确单项工具的联动顺序。

1. [Publish](../../jacob-publish/SKILL.md) 以用户指定的作品根建项、收料。不要重复建项或读取未选择的目录。
2. [Cut](../../jacob-cut/SKILL.md) 处理原片内容保留、粗剪、人声、字幕、分镜和验收。按需调用 [Head](../../jacob-head/SKILL.md)、[Layout](../../jacob-layout/SKILL.md)。不能把程序校验当成人工听审或用户签收。
3. [Cover](../../jacob-cover/SKILL.md) 处理四幅图。标题未定时使用工作标题和试排标记。
4. [制作总控](../../jacob-video-production/SKILL.md) 复核本期封面与成片。Publish 用 `--local-only` 整理或 `--manifest-only` 刷新本地材料。外部动作单独按委托处理。

## 原流程与单项交付


通用版语义版式使用 slim 与 scene，固定版使用 line。画面连续铺满时保留可见的章节导航，用户明确关闭时才允许全片隐藏。 对照三版实际 MP4 的章点、位置及可见帧，首帧封面按实际偏移计入。

在 Cut 目录运行 `python3 -B scripts/workflow.py 工程目录 handwriting-all --scan-only`。合并分镜和新旧标题清单，逐章处理待定项。独立文字用手写白板逐字出现、轻键声与收笔划线，保留字幕和界面原字。分层工程用 `text-cards --mix`，直接合成时用 `handwriting-all 新目录`，两条路径只选一条。直接合成须在交付清单的 `title_batch` 指明批次目录。复验逐字、划线、键声与最终视频。三轮听审仍须逐窗确认原声、底片和各画幅实片。

核对四张本期封面。9:16 视频首帧取 `正式封面_9x16.png`，3:4 平台封面单独交接。完整交付最后运行 `pipeline-check`，沿用旧工程的版本锁。
