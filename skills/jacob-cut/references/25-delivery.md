# 从建项到本地交付

交接提供四幅定稿。竖屏视频首帧只用本期 9:16 专图，上传封面继续用各平台要求的比例。缺图或不匹配时不能继续定稿。

本地交付需要[Cover](../../jacob-cover/SKILL.md)和[Publish](../../jacob-publish/SKILL.md)与 Cut 同级。使用[Layout](../../jacob-layout/SKILL.md)做三版排版。请在 Cut 目录运行 `python3 scripts/delivery_handoff.py` 检查程序摘要。用户内容应另放在 Hub 之外。仅本地交付不启用外部备份、账号操作或发布。

1. 由本人指定作品根目录。新建时从 Cut 运行 `python3 ../jacob-publish/scripts/jacob_publish.py --new "作品名" --root "$JACOB_CONTENT_ROOT"`。已有项目沿用原路径。
2. 按[工程说明](11-workflow.md)创建正文工程，锁定原片身份及版本。仅粗剪或过稿时按用户指定的目标停下。
3. 由 Cover 根据本期标题和已授权素材出图，16:9、4:3、3:4 和竖版 9:16 逐项复核。未确认的工作标题只用于审看。默认不使用私有形象。
4. 使用 `workflow.py 工程目录 handoff --work 本期作品目录` 只读核对。处理三版视频首帧时采用同画幅的本期封面，9:16 使用独立构图。执行 [pipeline-check](28-production.md) 核对三版文件、听审、首帧、标题与发布文案。由本人明确授权后才允许外部传输。
