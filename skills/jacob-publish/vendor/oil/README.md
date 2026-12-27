# Oil Video Publisher 运行时

来源为 [oil-oil/video-publisher-skill 的固定版本](https://github.com/oil-oil/video-publisher-skill/tree/746ae32007d750d4998edff7ae28405b309b3993/video-publisher/scripts)，按 [MIT](LICENSE) 保留版权声明。仅取生产入口、校验器、依赖模块、四个平台适配器和离线测试替身。未安装上游 Skill，也不会自动拉取上游变更。

- 只从 `scripts/prepare_drafts.py` 进入。Jacob 在每个任务目录生成独立配置，不读取个人 Oil 默认平台。
- `lib/config.mjs`、`v2/lib/model.mjs` 和 `v2/ego/core.mjs` 限制可调度平台，删除小红书上传适配器和浏览器入口。共享字段解析保留上游兼容代码。B 站遇到陌生草稿时停止。抖音遇到旧上传弹窗不点放弃。
- `v2/run-platform.mjs` 提供必验项。新增 `v2/ego/page-api.mjs` 对接 Ego Lite 0.6.6.28 文档中的 TaskSpace 和 Page API，使用原任务的 p1 页面，核对任务名称、编号及来源。页面不提供程序解锁函数。保护生效即显示本人接管入口，需人工点击和确认。接管前屏蔽提交，接管后暂停自动写入。草稿是否就绪独立判断。
- 本地适配同时处理输入超时后的回读、单平台原窗口续接、抖音双封面比对、封面裁剪对话框定位、YouTube 同名作品检查及上传初始化状态。输入中断后保存原始失败，不再调度可能覆盖错误的额外复查。
- 升级时比较原始提交，复核平台白名单、任务空间、发布保护、外部依赖和日志。合并差异后执行 Python 测试、Node 测试和逐平台真人验收。禁止用上游文件直接覆盖整个目录。
