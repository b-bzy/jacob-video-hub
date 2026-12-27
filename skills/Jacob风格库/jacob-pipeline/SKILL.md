---
name: jacob-pipeline
description: 多阶段本地制作的内部联动说明。独立单项可直接使用各自的 Skill。
---
# 联动顺序

首次直接进入时从本目录执行 `python3 ../../../scripts/hub.py check-update --quiet`，总控已检查时跳过。版本提醒不阻断本期。

1. [Publish](../../jacob-publish/SKILL.md) 以用户指定的作品根建项、收料。不要重复建项或读取未选择的目录。
2. [Cut](../../jacob-cut/SKILL.md) 处理原片内容保留、粗剪、人声、字幕、分镜和验收。按需调用 [Head](../../jacob-head/SKILL.md)、[Layout](../../jacob-layout/SKILL.md)。不能把程序校验当成人工听审或用户签收。
3. [Cover](../../jacob-cover/SKILL.md) 处理四幅图。标题未定时使用工作标题和试排标记。
4. [制作总控](../../jacob-video-production/SKILL.md) 复核本期封面与成片。Publish 用 `--local-only` 整理或 `--manifest-only` 刷新本地材料。外部动作单独按委托处理。
