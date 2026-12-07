# cv-attest

[English](README.md) | [简体中文](README_ZH.md)

以 SHA-256 锁定简历原件，通过确定性控件填写、保存与提交门禁、重载回读校验，维护官网简历与岗位投递记录。支持 Python 3.10+，采用 MIT 许可。

引擎仓库只保留合成测试数据和公开站点机制。个人事实、简历、内推链接、凭据及浏览器产物应放入独立私有工作区。

## 安装与初始化

~~~bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/playwright install chromium
.venv/bin/cv-attest init ../career_workspace
~~~

初始化生成事实模板、偏好、台账和看板模板。配置 profile/resume_source.json 中 PDF、可选 TeX 路径及 SHA-256，核对 profile/facts.yaml。初始化路径与指纹为待替换占位符；教育、工作、项目、多版本自评和技能均从事实文件派生。

~~~bash
cv-attest --workspace ../career_workspace lint
cv-attest --workspace ../career_workspace packet
cv-attest --workspace ../career_workspace validate
cv-attest --workspace ../career_workspace plan bytedance_campus
cv-attest --workspace ../career_workspace sync bytedance_campus
cv-attest --workspace ../career_workspace dashboard
~~~

Lint 检查指纹、日期、数字溯源、禁用词和选中文案长度。普通 lint 与计划生成保留长度警告，计划同时记录阻断错误；sync 针对目标适配器严格检查，超限时在启动浏览器前停止。通过工作区适配器选择有事实依据的短版。Validate 离线检查偏好、岗位、投递与门户记录。Dashboard 验证台账并转义嵌入 JSON 与页面动态字符串。

## 表单探测与适配器生成

~~~bash
cv-attest --workspace ../career_workspace inspect example_portal \
  --url "https://jobs.example.invalid/profile/edit" --mode sync
cv-attest --workspace ../career_workspace adapter generate example_portal \
  --schema ../career_workspace/private/forms/example_portal.json
cv-attest --workspace ../career_workspace adapter validate example_portal \
  --schema ../career_workspace/private/forms/example_portal.json --strict
~~~

Inspect 使用 private/browser_profile/<portal_id> 持久化会话，交互模式等待人工登录。支持 --headless、--cdp-url、--mode sync|apply、--out。一次 DOM 求值抽取可见字段、隐藏文件框、标签、选择器、匹配数量、选项、按钮、板块及 SHA-256 结构指纹，排除字段预填值。默认写入 private/forms/<portal_id>.json，权限为 0600。

Adapter generate 默认输出 portal_adapters/<portal_id>.yaml，支持 --out 与 --mode。草稿状态为 unverified，apply 草稿保持投递动作关闭。检查 observed_notes 中的未映射字段、长度限制、保存/提交按钮、回执与回读规则。Adapter validate 拒绝未知键，要求 readback_verified 配有回读规则，并对可选探测结果中的缺失、多匹配选择器报警；--strict 将这些警告升级为错误。

## 同步、控件与回读

控件支持文本、textarea、React 原生 setter 与 input/change/blur 事件、月份输入与范围、精确日期、原生/自定义下拉框、复选框及上传。教育、工作与项目按索引更新已有记录。精确到日的日期需要事实提供具体日期。Required 字段缺失或失败会阻断保存。

上传会自动解析覆盖字段的网站应配置 upload_before_fill: true，先上传再填写，通过 parse_dismiss_selector 等待最多 1500 毫秒关闭解析提示。破坏性控件配置 never_click hazard，引擎检查选择器别名与嵌套目标。请求保存时必须配置 save_button 或 section_save_buttons；分段按钮按 YAML 顺序执行，最后执行全局保存。

回读支持 route: view|edit 与 value_source: inner_text|input_value，保存后重载对应路由。匹配模式为 exact、contains、regex_nonempty、timestamp_after、count_at_least。时间戳按日期/时间解析，与截断到分钟的运行开始时间比较；数量检查比较选择器匹配数量与填写包板块数量。路径支持 contact.*、education[i].*、employment[i].*、projects[i].*、self_evaluation.text、skills.text、attachment.filename、板块 .count 和 run_started_at。

报告状态为 verified、incomplete、blocked。Verified 要求实际保存、配置的回读全部通过、零错误、无必填跳过。只读适配器在启动浏览器前阻断同步。CLI 仅在验证成功，或交互中明确拒绝保存且零错误、无必填跳过时退出 0。无 --auto-save 的无头同步保持 incomplete，退出 1。

## 投递门禁与台账

为岗位建立已复核的工作区适配器：

~~~bash
cv-attest --workspace ../career_workspace inspect example_apply \
  --url "https://jobs.example.invalid/#/job/synthetic-job" --mode apply
cv-attest --workspace ../career_workspace adapter generate example_apply --mode apply \
  --schema ../career_workspace/private/forms/example_apply.json
# 复核选择器，配置 receipt_selector，显式开启投递门禁。
cv-attest --workspace ../career_workspace apply example_apply \
  --job-url "https://jobs.example.invalid/#/job/synthetic-job" --job-id synthetic-job --program routine
~~~

Apply 同时要求 scope: maintenance_and_apply、application_actions_enabled: true 和 apply 配置。实际提交还要求 profile/preferences.json 中 application_submission_enabled: true。初始化工作区默认关闭该偏好；已有最小工作区省略时兼容默认 true。--confirm-submit 显式请求提交，交互运行也可在提示处确认。必填字段、提交按钮与偏好均在点击前检查。

Apply answers 兼容平铺字典、common 公共回答和 routine/summer 分组，通过 --program 选择。回执可见、非空且区别于点击前文本才记录 submitted。已点击但缺少新回执时记录 submission_unknown 并退出 1。已提交、未确认、面试和 offer 记录阻止重复提交；显式 --allow-repeat-submission 可放行重试。

Data/applications.json 按 (company, official_job_id) 保留只追加的 attempts。后续草稿保留已提交、未确认、面试、offer 状态与既有回执及历史元数据。报告、截图与浏览器会话存放在 private/。

## 适配器与测试

内置模板覆盖字节、MiniMax、腾讯、阿里、百度、DeepSeek、小红书与 MokaHR。使用前对照当前登录态页面复核选择器及状态元数据。Deepseek 和 xiaohongshu 为只读适配器，禁止同步修改与投递。Adapters/*.yaml 与 src/cv_attest/builtin_adapters/*.yaml 必须逐字节一致。详见 [docs/ADAPTERS.md](docs/ADAPTERS.md)。

~~~bash
.venv/bin/python -m pytest -q -m "not local_http"
.venv/bin/python -m pytest -q -m local_http
.venv/bin/python -m compileall -q src tests
.venv/bin/cv-attest --help
~~~

第一组为离线单元与脚手架测试。第二组为 Playwright Chromium 本地 HTTP 模拟站点测试，需要 localhost 绑定、连接和浏览器进程权限。全部夹具使用合成数据；环境拒绝这些操作时测试保留失败结果。
